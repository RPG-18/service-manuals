"""Read-only native image inventory and explicitly requested material generation.

Image bytes are evidence, not serializer inputs: previews retain their original
encoding. Local file URIs are preview-only and never become portable bindings.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import io
import json
import math
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from PIL import Image

from scripts.docling_manual import read_json
from scripts.manual_images import _metadata, _write_new

_FORMATS = {"image/png": ("PNG", ".png"), "image/jpeg": ("JPEG", ".jpg"),
            "image/webp": ("WEBP", ".webp")}
_DATA = re.compile(r"data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/]*={0,2})\Z")
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_path(run: Path, path: Path) -> Path:
    """Check every lexical component before resolving (including .. aliases)."""
    if not path.is_absolute():
        path = run / path
    try:
        parts = path.relative_to(run).parts
    except ValueError as exc:
        raise ValueError("Path is outside RUN") from exc
    current = run
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlink is not immutable image evidence")
        if not current.resolve().is_relative_to(run):
            raise ValueError("Path escapes RUN")
    return current.resolve()


def _uri_path(run: Path, logical_document_path: Path, uri: str) -> tuple[Path, bool]:
    if _BAD_ESCAPE.search(uri):
        raise ValueError("Malformed URI percent escape")
    parsed = urlsplit(uri)
    if parsed.query or parsed.fragment:
        raise ValueError("Image URI query/fragment is forbidden")
    decoded = unquote(parsed.path, encoding="utf-8", errors="strict")
    if "\x00" in decoded or "\\" in decoded:
        raise ValueError("Invalid image URI path")
    if parsed.scheme == "file":
        if parsed.netloc not in {"", "localhost"} or not Path(decoded).is_absolute():
            raise ValueError("Only absolute local file previews are supported")
        return _safe_path(run, Path(decoded)), False
    if parsed.scheme or parsed.netloc or not decoded or Path(decoded).is_absolute():
        raise ValueError("Nonportable image URI")
    return _safe_path(run, logical_document_path.parent / decoded), True


def local_file_preview(run: Path, uri: str) -> Path:
    """Resolve a local file URI for preview only, without widening publication IO."""
    run = Path(run).absolute()
    if run.resolve() != run or any(p.is_symlink() for p in (run, *run.parents)):
        raise ValueError("RUN must not contain symlinks")
    if urlsplit(uri).scheme != "file":
        raise ValueError("Expected a file URI")
    path, _ = _uri_path(run, run / "document.json", uri)
    if not path.is_file():
        raise FileNotFoundError("Missing local preview")
    return path


def _decode(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in {item[0] for item in _FORMATS.values()}:
            raise ValueError("Unsupported image format")
        _metadata(image)  # Includes static-frame, mode and metadata checks.
        return {"format": image.format, "width": image.width, "height": image.height}


def _walk(value, pointer="", owner=None, provenance=None):
    if isinstance(value, dict):
        owner = value.get("self_ref", owner)
        provenance = value.get("prov", provenance)
        if {"uri", "mimetype", "size"} <= value.keys():
            yield pointer, value, owner, provenance
        for key, child in value.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            yield from _walk(child, f"{pointer}/{token}", owner, provenance)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{pointer}/{index}", owner, provenance)


class ImageOperation:
    """Share immutable reads within one operation, never across freshness gates."""

    def __init__(self):
        self.uris = {}
        self.paths = {}
        self.digests = {}
        self.decoded = {}
        self.materialized = {}


def image_index(run: Path, payload: dict, logical_document_path: Path, *,
                output_dir: Path | None = None, role: str = "native",
                operation: ImageOperation | None = None) -> dict:
    """Inventory each recursive ImageRef; failure diagnostics never imply coverage.

    Resources resolve relative to the *future* native document, not a staging
    file. All caches are operation-local. Invalid bindings remain in the index
    so callers cannot accidentally approve only the successfully decoded subset.
    """
    run = Path(run).absolute()
    if run.resolve() != run or any(p.is_symlink() for p in (run, *run.parents)):
        raise ValueError("RUN must not contain symlinks")
    if not isinstance(payload, dict) or not isinstance(role, str) or not role:
        raise ValueError("Expected native object and nonempty role")
    logical = _safe_path(run, Path(logical_document_path))
    destination = _safe_path(run, Path(output_dir) if output_dir is not None else run / "materials/images")
    occurrences, images, files = [], {}, {}
    operation = ImageOperation() if operation is None else operation
    uri_cache, path_cache = operation.uris, operation.paths
    byte_cache, decode_cache = operation.digests, operation.decoded
    for pointer, ref, owner, provenance in _walk(payload):
        identity = json.dumps([logical.relative_to(run).as_posix(), role, pointer], ensure_ascii=False,
                              separators=(",", ":")).encode()
        occurrence = {"occurrence_id": "image-occurrence-" + _digest(identity),
                      "pointer": pointer, "self_ref": owner, "provenance": provenance,
                      "role": role, "image_id": None, "original_uri": ref["uri"],
                      "path": None, "sha256": None, "width": None, "height": None,
                      "resolved": False, "integrity_verified": False, "portable": False,
                      "diagnostics": []}
        occurrences.append(occurrence)
        try:
            uri = ref["uri"]
            if not isinstance(uri, str):
                raise ValueError("Image URI must be a string")
            cache_key = (None if uri.startswith("data:") else logical.parent, uri)
            if cache_key not in uri_cache:
                if uri.startswith("data:"):
                    match = _DATA.fullmatch(uri)
                    if match is None:
                        raise ValueError("Malformed image data URI")
                    try:
                        data = base64.b64decode(match[2], validate=True)
                    except binascii.Error as exc:
                        raise ValueError("Malformed image base64") from exc
                    if base64.b64encode(data).decode("ascii") != match[2]:
                        raise ValueError("Noncanonical image base64")
                    uri_cache[cache_key] = (data, None, True, match[1])
                else:
                    path, portable = _uri_path(run, logical, uri)
                    if path not in path_cache:
                        path_cache[path] = path.read_bytes()
                    uri_cache[cache_key] = (path_cache[path], path, portable, None)
            data, path, portable, data_mime = uri_cache[cache_key]
            occurrence["resolved"] = True
            occurrence["portable"] = portable
            if not portable:
                occurrence["diagnostics"].append("Local file URI is preview-only; normalize before admission")
            if data not in byte_cache:
                byte_cache[data] = _digest(data)
            digest = byte_cache[data]
            occurrence.update(image_id=digest, sha256=digest)
            if path is not None:
                relative = path.relative_to(run).as_posix()
                files[relative] = digest
                occurrence["path"] = relative
            if digest not in decode_cache:
                try:
                    decode_cache[digest] = _decode(data)
                except (ValueError, OSError, Image.DecompressionBombError) as exc:
                    decode_cache[digest] = str(exc)
            decoded = decode_cache[digest]
            if isinstance(decoded, str):
                raise ValueError(decoded)
            occurrence.update(width=decoded["width"], height=decoded["height"])
            images.setdefault(digest, {"image_id": digest, "sha256": digest, **decoded})
            mime = ref["mimetype"]
            expected = _FORMATS.get(mime) if isinstance(mime, str) else None
            if expected is None or expected[0] != decoded["format"] or (data_mime and data_mime != mime):
                raise ValueError("Image MIME and actual format differ")
            size = ref["size"]
            if not isinstance(size, dict) or set(size) != {"width", "height"}:
                raise ValueError("Invalid ImageRef size")
            for axis in ("width", "height"):
                number = size[axis]
                if type(number) not in {int, float} or not math.isfinite(number) or number <= 0 or number != decoded[axis]:
                    raise ValueError("Image dimensions differ from declared size")
            if path is None:
                path = _safe_path(run, operation.materialized.get(digest, destination / (digest + expected[1])))
                if path.exists():
                    if path not in path_cache:
                        path_cache[path] = path.read_bytes()
                    if path_cache[path] != data:
                        raise ValueError("Corrupt immutable image material")
                else:
                    _write_new(path, data)
                    path_cache[path] = data
                operation.materialized[digest] = path
                relative = path.relative_to(run).as_posix()
                files[relative] = digest
                occurrence["path"] = relative
            occurrence["integrity_verified"] = True
        except (ValueError, OSError, TypeError, Image.DecompressionBombError) as exc:
            occurrence["diagnostics"].append(f"{type(exc).__name__}: {exc}")
    return {"kind": "native-image-index", "schema_version": 1,
            "logical_document_path": logical.relative_to(run).as_posix(), "role": role,
            "occurrences": occurrences, "images": list(images.values()), "files": files}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    crop = sub.add_parser("crops")
    crop.add_argument("--run", required=True, type=Path)
    crop.add_argument("--requests", required=True, type=Path)
    crop.add_argument("--output-dir", required=True, type=Path)
    index = sub.add_parser("index")
    index.add_argument("--run", required=True, type=Path)
    index.add_argument("--document", required=True, type=Path)
    index.add_argument("--logical-document-path", required=True, type=Path)
    index.add_argument("--output-dir", type=Path)
    index.add_argument("--role", default="native")
    args = parser.parse_args(argv)
    if args.command == "crops":
        from scripts.manual_crop_geometry import crops
        result = crops(args.run, read_json(args.requests), args.output_dir)
    else:
        result = image_index(args.run, read_json(args.document), args.logical_document_path,
                             output_dir=args.output_dir, role=args.role)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
