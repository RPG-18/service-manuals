#!/usr/bin/env python3
"""Extract immutable native Docling page artifacts and verify reviewed derivatives.

Run as ``python -m scripts.docling_manual extract|verify --output RUN``.
Extraction success is structural, not a claim of visual or translation review.
Only this runner (and the review coordinator) owns the root manifest; translation
helpers never update it. Interrupted attempts are retained on explicit resume.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import io
import json
import logging
import math
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from PIL import Image
import pypdfium2 as pdfium
from docling.datamodel.backend_options import ThreadedDoclingParseBackendOptions
from docling.datamodel.base_models import InputFormat, Page
from docling.datamodel.pipeline_options import OcrMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DoclingDocument, ImageRef
from docling_core.types.doc.page import SegmentedPdfPage
from docling_parse.pdf_parser import (
    ContentConfig,
    ContentLevel,
    DecodeConfig,
    DoclingThreadedPdfParser,
    PdfAnnotations,
    PdfMarkedContentTag,
    ThreadedPdfParserConfig,
)

from scripts.manual_images import image_encoding, save_webp, source_raster_name, webp_payload
from scripts.manual_context import (
    MANIFEST_KIND, MANIFEST_VERSION,
    check_source, manifest_page_count, source_identity,
)
from scripts.manual_presentation import page_size, top_box
from scripts.manual_review import DEFAULT_RULES, check_rules, rules_identity, save_rules_snapshot, review_errors

from scripts.docling_complex_pages import (
    exception_record,
    pipeline_options,
    provenance_pages,
)

PACKAGES = ("docling", "docling-core", "docling-parse", "rapidocr", "torch", "pypdfium2", "Pillow")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_bytes(path: Path, payload: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def atomic_json(path: Path, payload: Any) -> None:
    atomic_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path: Path) -> Any:
    def invalid_constant(value: str) -> None:
        raise ValueError(f"Non-finite JSON constant: {value}")

    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_object,
                      parse_constant=invalid_constant)


def parse_pages(spec: str | None, page_count: int) -> list[int]:
    if type(page_count) is not int or page_count < 1:
        raise ValueError("Page count must be a positive integer")
    if spec is None:
        return list(range(1, page_count + 1))
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("Page specification must not be empty")
    selected: set[int] = set()
    for part in spec.split(","):
        match = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", part)
        if not match:
            raise ValueError(f"Invalid page range: {part!r}")
        first = int(match[1])
        last = int(match[2]) if match[2] else first
        if not 1 <= first <= last <= page_count:
            raise ValueError(f"Page range must be ascending within 1..{page_count}: {part!r}")
        values = set(range(first, last + 1))
        if selected & values:
            raise ValueError(f"Repeated physical page in specification: {part!r}")
        selected.update(values)
    return sorted(selected)


def next_attempt(page_dir: Path) -> Path:
    raw = Path(page_dir) / "raw"
    numbers = []
    if raw.exists():
        for child in raw.iterdir():
            match = re.fullmatch(r"attempt-([0-9]{4,})", child.name)
            if match:
                numbers.append(int(match[1]))
    return raw / f"attempt-{max(numbers, default=0) + 1:04d}"


def _inside(run: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(run.resolve()):
        raise ValueError(f"Path escapes RUN: {path}")
    return resolved


def _relative_file(run: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError(f"Expected RUN-relative path: {relative!r}")
    candidate = run / relative
    _inside(run, candidate)
    # A symlink can change after validation; never accept one as immutable evidence.
    current = candidate
    while current != run:
        if current.is_symlink():
            raise ValueError(f"Symlink is not immutable evidence: {current}")
        if current.parent == current:
            raise ValueError(f"Invalid RUN-relative path: {relative!r}")
        current = current.parent
    return candidate


def _walk(value: Any, pointer: str = ""):
    yield pointer, value
    if isinstance(value, dict):
        for key, child in value.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            yield from _walk(child, f"{pointer}/{token}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{pointer}/{index}")


def _pointer(payload: Any, pointer: str) -> Any:
    if pointer == "#":
        return payload
    if not pointer.startswith("#/"):
        raise ValueError(f"Non-local reference: {pointer!r}")
    value = payload
    for token in pointer[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def _image_bytes(uri: str, document_path: Path, run: Path) -> bytes | Path:
    if uri.startswith("data:"):
        header, encoded = uri.split(",", 1)
        if not header.startswith("data:image/") or not header.endswith(";base64"):
            raise ValueError("Image must be a base64 image data URI")
        return base64.b64decode(encoded, validate=True)
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError(f"Nonportable image URI: {uri!r}")
    if re.search(r"%(?![0-9a-fA-F]{2})", parsed.path):
        raise ValueError("Malformed image URI escape")
    decoded = unquote(parsed.path, encoding="utf-8", errors="strict")
    if "\x00" in decoded or "\\" in decoded:
        raise ValueError("Invalid image URI path")
    relative = Path(decoded)
    if relative.is_absolute():
        raise ValueError(f"Absolute image URI: {uri!r}")
    run = Path(run)
    document_path = Path(document_path)
    if not document_path.is_absolute():
        document_path = run.resolve() / document_path.relative_to(run)
    run = run.resolve()
    candidate = document_path.parent / relative
    image_path = _relative_file(run, candidate.relative_to(run).as_posix())
    if not image_path.is_file():
        raise FileNotFoundError(f"Missing image: {image_path}")
    return image_path


def _run_image_encoding(run: Path) -> dict | None:
    path = Path(run) / "manifest.json"
    try:
        manifest = read_json(path)
    except FileNotFoundError:
        if os.path.lexists(path):
            raise
        return None
    source_raster_name(manifest)
    return manifest.get("image_encoding")


def _check_images(payload: Any, path: Path, run: Path, *, image_encoding: dict | None = None,
                  external_only: bool = False) -> list[str]:
    errors = []
    for pointer, value in _walk(payload):
        if not isinstance(value, dict) or not {"mimetype", "uri", "size"} <= value.keys():
            continue
        if external_only and str(value["uri"]).startswith("data:"):
            continue
        try:
            ImageRef.model_validate(value)
            uri = str(value["uri"])
            source = _image_bytes(uri, path, run)
            if image_encoding is not None:
                source_raster_name({"image_encoding": image_encoding})
                if value["mimetype"] != "image/webp":
                    raise ValueError("WebP RUN requires image/webp MIME")
                if isinstance(source, bytes):
                    if not uri.startswith("data:image/webp;base64,"):
                        raise ValueError("WebP RUN requires a WebP data URI")
                elif source.suffix.lower() != ".webp":
                    raise ValueError("WebP RUN requires .webp image files")
            with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
                image.load()
                if image_encoding is not None and image.format != "WEBP":
                    raise ValueError("WebP RUN contains non-WebP image bytes")
                if Image.MIME.get(image.format) != value["mimetype"]:
                    raise ValueError("Image MIME disagrees with decoded format")
                if isinstance(source, Path) and Image.registered_extensions().get(source.suffix.lower()) != image.format:
                    raise ValueError("Image suffix disagrees with decoded format")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Animated image is not a page raster")
                if image.width <= 0 or image.height <= 0:
                    raise ValueError("Zero-sized image")
                size = value["size"]
                if image.width != size["width"] or image.height != size["height"]:
                    raise ValueError(f"Image dimensions {image.size} != declared {size}")
        except Exception as exc:
            errors.append(f"{pointer}: {type(exc).__name__}: {exc}")
    return errors


def validate_document(path: Path, page_no: int, run: Path, *, manifest: dict | None = None,
                      image_base: Path | None = None) -> dict:
    """Validate native bytes, optionally resolving images at their future path."""
    errors: list[str] = []
    findings: list[str] = []
    try:
        if image_base is not None and not Path(image_base).is_absolute():
            image_base = Path(run).resolve() / Path(image_base).relative_to(Path(run))
        run = Path(run).resolve()
        if manifest is None:
            encoding = _run_image_encoding(run)
        else:
            source_raster_name(manifest)
            encoding = manifest.get("image_encoding")
        path = _inside(run, Path(path))
        logical_path = path if image_base is None else _relative_file(
            run, Path(image_base).absolute().relative_to(run).as_posix())
        payload = read_json(path)
        document = DoclingDocument.model_validate(payload)
    except Exception as exc:
        return {"errors": [f"Native document: {type(exc).__name__}: {exc}"], "findings": []}
    if set(document.pages) != {page_no}:
        errors.append(f"Expected physical pages [{page_no}], found {sorted(document.pages)}")
    if any(page.page_no != page_no for page in document.pages.values()):
        errors.append("Page dictionary keys and native page_no disagree")
    try:
        prov_pages = set(provenance_pages(payload))
        if prov_pages - {page_no}:
            errors.append(f"Unexpected provenance pages: {sorted(prov_pages)}")
    except (TypeError, KeyError) as exc:
        errors.append(f"Malformed provenance: {exc}")
    seen_refs: set[str] = set()
    for pointer, value in _walk(payload):
        if not isinstance(value, dict):
            continue
        for key in ("self_ref", "$ref"):
            if key not in value:
                continue
            try:
                target = _pointer(payload, value[key])
                if key == "self_ref":
                    if value[key] in seen_refs:
                        raise ValueError("Duplicate self_ref")
                    seen_refs.add(value[key])
                    if target is not value:
                        raise ValueError("self_ref resolves to another object")
                elif not isinstance(target, dict) or target.get("self_ref") != value[key]:
                    raise ValueError("Reference does not resolve to a native item")
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                errors.append(f"{pointer}/{key}: {exc}")
        if "prov" in value and value.get("self_ref") and not value["prov"]:
            findings.append(f"{pointer}: no source provenance")
        if {"l", "t", "r", "b", "coord_origin"} <= value.keys():
            coords = [value[k] for k in ("l", "t", "r", "b")]
            if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in coords):
                errors.append(f"{pointer}: nonfinite bounding box")
            elif value["r"] < value["l"]:
                errors.append(f"{pointer}: reversed horizontal bounding box")
    errors.extend(_check_images(payload, logical_path, run, image_encoding=encoding))
    for key, page in document.pages.items():
        if page.image is None:
            errors.append(f"/pages/{key}: missing page image")
    for table_index, table in enumerate(document.tables):
        occupied: dict[tuple[int, int], int] = {}
        data = table.data
        for index, cell in enumerate(data.table_cells):
            pointer = f"/tables/{table_index}/data/table_cells/{index}"
            sr, er = cell.start_row_offset_idx, cell.end_row_offset_idx
            sc, ec = cell.start_col_offset_idx, cell.end_col_offset_idx
            if not (0 <= sr < er <= data.num_rows and 0 <= sc < ec <= data.num_cols):
                findings.append(f"{pointer}: offsets outside table bounds")
                continue
            if cell.row_span != er - sr or cell.col_span != ec - sc or cell.row_span <= 0 or cell.col_span <= 0:
                findings.append(f"{pointer}: spans disagree with half-open offsets")
            overlaps = set()
            for row in range(sr, er):
                for col in range(sc, ec):
                    if (row, col) in occupied:
                        overlaps.add(occupied[row, col])
                    else:
                        occupied[row, col] = index
            if overlaps:
                findings.append(f"{pointer}: overlaps table cells {sorted(overlaps)}")
        # grid is computed by the SDK; a stored stale grid must not masquerade as native data.
        stored = payload["tables"][table_index]["data"].get("grid")
        if stored is not None:
            canonical = table.model_dump(mode="json", by_alias=True, exclude_none=True)["data"]["grid"]
            if stored != canonical:
                findings.append(f"/tables/{table_index}/data/grid: stale computed grid")
    return {"errors": errors, "findings": findings}


def _hash_errors(run: Path, files: Any) -> list[str]:
    if not isinstance(files, dict) or not files:
        return ["Missing immutable file hash inventory"]
    errors = []
    for relative, expected in files.items():
        try:
            path = _relative_file(run, relative)
            if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise ValueError("Invalid SHA-256")
            if sha256(path) != expected:
                raise ValueError("SHA-256 mismatch")
        except Exception as exc:
            errors.append(f"{relative}: {type(exc).__name__}: {exc}")
    return errors


def verify_raw_entry(run: Path, entry: dict) -> list[str]:
    errors = _hash_errors(run, entry.get("files"))
    try:
        encoding = _run_image_encoding(run)
        raster_name = source_raster_name({} if encoding is None else {"image_encoding": encoding})
        page_no = entry["page_no"]
        if type(page_no) is not int or page_no < 1:
            raise ValueError("Invalid physical page number")
        manifest_path = Path(run) / "manifest.json"
        if manifest_path.exists() and page_no > manifest_page_count(read_json(manifest_path)):
            raise ValueError("Physical page exceeds the RUN page count")
        attempt = _relative_file(run, entry["raw_attempt"])
        expected_parent = run / "pages" / f"page-{page_no:04d}" / "raw"
        if attempt.parent.resolve() != expected_parent.resolve() or not re.fullmatch(r"attempt-[0-9]{4,}", attempt.name):
            raise ValueError("Attempt does not belong to the physical page")
        required = [attempt / name for name in ("document.json", "page.json", "source-page.json", "marked-content.json", "result.json", "conversion.log")]
        required.append(expected_parent.parent / raster_name)
        for path in required:
            if str(path.relative_to(run)) not in entry.get("files", {}):
                errors.append(f"Missing hash inventory member: {path.relative_to(run)}")
        actual = {str(path.relative_to(run)) for path in attempt.rglob("*") if path.is_file()}
        if actual - entry.get("files", {}).keys():
            errors.append(f"Untracked attempt files: {sorted(actual - entry.get('files', {}).keys())}")
        if entry.get("conversion_status") not in ("success", "partial_success"):
            errors.append(f"Conversion is {entry.get('conversion_status')}")
        if entry.get("source_parse_status") != "success":
            errors.append(f"Full source parser is {entry.get('source_parse_status')}")
        if errors:
            return errors
        document_checks = validate_document(attempt / "document.json", page_no, run)
        errors.extend(document_checks["errors"])
        payload = read_json(attempt / "page.json")
        page = Page.model_validate(payload)
        if page.page_no != page_no:
            errors.append("Native pipeline Page has wrong physical page_no")
        if page.parsed_page is None:
            errors.append("Native pipeline Page lacks parsed_page")
        errors.extend(_check_images(payload, attempt / "page.json", run, image_encoding=encoding))
        source_payload = read_json(attempt / "source-page.json")
        SegmentedPdfPage.model_validate(source_payload)
        errors.extend(_check_images(source_payload, attempt / "source-page.json", run, image_encoding=encoding))
        marked = read_json(attempt / "marked-content.json")
        if not isinstance(marked, list):
            errors.append("Marked content must be a native tag array")
        else:
            for tag in marked:
                PdfMarkedContentTag.model_validate(tag)
        result = read_json(attempt / "result.json")
        if result.get("page_no") != page_no:
            errors.append("Attempt result has wrong physical page_no")
        for field in ("conversion_status", "source_parse_status"):
            if result.get(field) != entry.get(field):
                errors.append(f"Result/manifest disagree on {field}")
        errors.extend(f"Recorded structural error: {error}"
                      for error in result.get("checks", {}).get("errors", []))
        for asset in result.get("assets", []):
            relative = asset.get("path")
            if relative is not None and entry["files"].get(relative) != asset.get("sha256"):
                errors.append(f"Asset hash missing or inconsistent: {relative}")
        for relative in entry["files"]:
            suffix = Path(relative).suffix.lower()
            expected_format = Image.registered_extensions().get(suffix)
            if expected_format is not None:
                if encoding is not None and suffix != ".webp":
                    raise ValueError(f"WebP RUN contains non-WebP raster: {relative}")
                with Image.open(_relative_file(run, relative)) as image:
                    image.load()
                    if image.format != expected_format:
                        raise ValueError(f"Raster suffix/format mismatch: {relative}")
                    if getattr(image, "n_frames", 1) != 1 or min(image.size) <= 0:
                        raise ValueError(f"Invalid raster: {relative}")
    except Exception as exc:
        errors.append(f"Raw validation: {type(exc).__name__}: {exc}")
    return errors


def resume_action(run: Path, entry: dict) -> str:
    completed = entry.get("extraction_status") == "complete" or (
        "extraction_status" not in entry and entry.get("conversion_status") in ("success", "partial_success")
        and entry.get("source_parse_status") == "success"
    )
    if completed:
        errors = verify_raw_entry(run, entry)
        if errors:
            raise ValueError(f"Completed page {entry.get('page_no')} is damaged: {'; '.join(errors)}")
        return "skip"
    return "extract"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _native(value: Any) -> Any:
    """Use native JSON serializers (not lossy rounding or invented confidence)."""
    if hasattr(value, "model_dump_json"):
        return json.loads(value.model_dump_json(serialize_as_any=True))
    if isinstance(value, dict):
        return {str(key): _native(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(child) for child in value]
    return value


def _configuration(schematic_pages=(), *, do_ocr: bool = True) -> tuple[dict, dict, ThreadedDoclingParseBackendOptions, ThreadedPdfParserConfig, DecodeConfig]:
    options = {}
    for name, mode in (("standard", OcrMode.PDF_AWARE_LAYOUT_REGIONS), ("schematic", OcrMode.FULL_PAGE)):
        opts = pipeline_options(mode, do_ocr=do_ocr)
        opts.generate_parsed_pages = True
        opts.use_embedded_picture_images = True
        options[name] = opts
    backend = ThreadedDoclingParseBackendOptions(include_bitmap_images=True, parser_threads=4, max_concurrent_results=2)
    content = ContentConfig(
        char_cells_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        word_cells_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        line_cells_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        shapes_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        bitmaps_content_level=ContentLevel.COMPUTE_AND_MATERIALIZE,
        include_bitmap_bytes=True,
    )
    parser = ThreadedPdfParserConfig(threads=4, max_concurrent_results=2, render_config=None, page_content_config=content)
    decode = DecodeConfig()
    configuration = {
        "image_encoding": image_encoding(),
        "versions": {name: version(name) for name in PACKAGES},
        "profiles": {name: _native(opts) for name, opts in options.items()},
        "profile_serialization": "complete-native-v1",
        "profile_assignment": {"schematic": list(schematic_pages), "otherwise": "standard"},
        "backend_options": _native(backend),
        "parser_config": _native(parser),
        "decode_config": _native(decode),
    }
    return configuration, options, backend, parser, decode


def _profiles_equal(saved: dict, current: dict) -> bool:
    """Compare every recorded field without dropping subtype settings.

    The SDK's supported_engines collection is a set. force_full_page_ocr is
    a computed compatibility field; mode is authoritative. Missing fields
    otherwise remain missing, so partial legacy snapshots cannot approve a
    new complete profile through SDK defaults.
    """
    def canonical(value, key=None):
        if isinstance(value, dict):
            return {name: canonical(child, name) for name, child in value.items()
                    if not (key == "ocr_options" and name == "force_full_page_ocr" and "mode" in value)}
        if isinstance(value, list):
            children = [canonical(child) for child in value]
            return sorted(children) if key == "supported_engines" else children
        return value

    return canonical(saved) == canonical(current)


def _empty_entry(page_no: int, schematic_pages=()) -> dict:
    return {
        "page_no": page_no, "raw_attempt": None, "files": {}, "attempts": [],
        "profile": "schematic" if page_no in schematic_pages else "standard",
        "extraction_status": "pending", "conversion_status": "pending", "source_parse_status": "pending",
        "extraction_review": "pending", "translation_status": "pending", "translation_review": "pending",
        "reviewed_en_sha256": None, "reviewed_ru_sha256": None, "review_report_sha256": None,
        "review_method": None, "critical_open": None, "major_open": None,
        "source_blocked_pointers": {}, "errors": [], "findings": [],
    }


def _manifest_shape(manifest: dict) -> None:
    count = manifest_page_count(manifest)
    assignment = manifest.get("profile_assignment")
    if not isinstance(assignment, dict) or assignment.get("otherwise") != "standard":
        raise ValueError("Missing or unsupported profile assignment")
    schematic = _page_selection(assignment.get("schematic"), count, allow_empty=True)
    if schematic != assignment.get("schematic"):
        raise ValueError("Profile assignment must contain ordered unique physical pages")
    for entry in manifest["pages"].values():
        expected = "schematic" if entry["page_no"] in schematic else "standard"
        if entry.get("profile") != expected:
            raise ValueError(f"Page {entry['page_no']} profile differs from assignment")


def _page_selection(pages, page_count: int, *, allow_empty: bool = False) -> list[int]:
    if pages is None or isinstance(pages, str):
        return parse_pages(pages, page_count)
    if (not isinstance(pages, list) or (not pages and not allow_empty)
            or any(type(n) is not int or not 1 <= n <= page_count for n in pages)
            or len(set(pages)) != len(pages)):
        raise ValueError(f"Expected unique physical pages within 1..{page_count}")
    return sorted(pages)


def _annotations_errors(run: Path, manifest: dict) -> list[str]:
    record = manifest.get("source_annotations")
    if not isinstance(record, dict) or record.get("source_sha256") != manifest.get("source_sha256"):
        return ["Missing annotations/source identity"]
    errors = _hash_errors(run, {record.get("path", ""): record.get("sha256")})
    if errors:
        return errors
    try:
        payload = read_json(_relative_file(run, record["path"]))
        if payload is None:
            if record.get("status") != "absent" or not record.get("reason"):
                errors.append("Missing annotations without explicit native absence reason")
        else:
            PdfAnnotations.model_validate(payload)
            if record.get("status") != "success":
                errors.append("Annotations status is not success")
    except Exception as exc:
        errors.append(f"Annotations: {type(exc).__name__}: {exc}")
    return errors


def _history_errors(run: Path, manifest: dict) -> list[str]:
    errors = []
    for entry in manifest["pages"].values():
        for attempt in entry.get("attempts", []):
            if attempt.get("empty_interrupted_attempt") and not attempt.get("files"):
                path = _relative_file(run, attempt["raw_attempt"])
                if any(path.rglob("*")):
                    errors.append(f"Formerly empty interrupted attempt changed: {path}")
            else:
                errors.extend(_hash_errors(run, attempt.get("files")))
                directory = _relative_file(run, attempt["raw_attempt"])
                actual = {str(path.relative_to(run)) for path in directory.rglob("*") if path.is_file()}
                added = actual - attempt.get("files", {}).keys()
                if added:
                    errors.append(f"Historical attempt has untracked files: {sorted(added)}")
        if entry.get("files"):
            errors.extend(_hash_errors(run, entry["files"]))
    return errors


def _preflight(run: Path, pages, resume: bool, *, source: Path | None = None, schematic_pages=None,
               do_ocr: bool | None = None):
    run = Path(run)
    if resume:
        if run.is_symlink() or not run.is_dir():
            raise ValueError("Resume requires an existing nonsymlink RUN directory")
        manifest = read_json(run / "manifest.json")
        _manifest_shape(manifest)
        source = check_source(manifest, source)
        count = manifest["page_count"]
        if "image_encoding" not in manifest:
            raise ValueError("Legacy PNG RUN is read-only; start a new WebP RUN")
        if manifest.get("profile_serialization") != "complete-native-v1":
            raise ValueError("Legacy extraction profile is incomplete; start a new RUN (read-only verification remains available)")
        source_raster_name(manifest)
        selected_schematics = manifest["profile_assignment"]["schematic"]
        if schematic_pages is not None:
            requested = _page_selection(schematic_pages, count, allow_empty=True)
            if requested != selected_schematics:
                raise ValueError("Resume identity/settings mismatch: profile_assignment")
        rule_errors = check_rules(run, manifest, require=True)
        if rule_errors:
            raise ValueError("Translation rules: " + "; ".join(rule_errors))
    else:
        if os.path.lexists(run):
            raise FileExistsError(f"Output must be new (choose another timestamp): {run}")
        if source is None:
            raise ValueError("New extraction requires an explicit --source PDF")
        identity = source_identity(source)
        source = Path(identity["source"])
        count = identity["page_count"]
        selected_schematics = ([] if schematic_pages is None
                               else _page_selection(schematic_pages, count, allow_empty=True))
    pages = _page_selection(pages, count)
    if do_ocr is None:
        if resume:
            saved_ocr = [profile.get("do_ocr") for profile in manifest["profiles"].values()]
            if not saved_ocr or any(type(value) is not bool for value in saved_ocr) or len(set(saved_ocr)) != 1:
                raise ValueError("Resume OCR setting is missing or differs between profiles")
            do_ocr = saved_ocr[0]
        else:
            do_ocr = True
    configuration, options, backend, parser, decode = _configuration(selected_schematics, do_ocr=do_ocr)
    if resume:
        for key, value in configuration.items():
            matches = (_profiles_equal(manifest.get(key, {}), value)
                       if key == "profiles" else manifest.get(key) == value)
            if not matches:
                raise ValueError(f"Resume identity/settings mismatch: {key}")
        annotations_missing = manifest.get("source_annotations") is None and not os.path.lexists(run / "source-annotations.json")
        errors = _history_errors(run, manifest)
        if not annotations_missing:
            errors.extend(_annotations_errors(run, manifest))
        if errors:
            raise ValueError("Immutable artifact mismatch: " + "; ".join(errors))
        pending = [n for n in pages if resume_action(run, manifest["pages"][str(n)]) == "extract"]
    else:
        manifest = {
            "kind": MANIFEST_KIND, "schema_version": MANIFEST_VERSION,
            "created_at": _now(), "updated_at": _now(), **identity,
            "target_pages": list(range(1, count + 1)), **configuration,
            **rules_identity(DEFAULT_RULES),
            "source_annotations": None,
            "pages": {str(n): _empty_entry(n, selected_schematics) for n in range(1, count + 1)},
        }
        pending = pages
    return source, manifest, pending, options, backend, parser, decode


def _save_manifest(run: Path, manifest: dict) -> None:
    manifest["updated_at"] = _now()
    atomic_json(run / "manifest.json", manifest)


def _asset(run: Path, path: Path | None, kind: str, **metadata) -> dict:
    return {"path": str(path.relative_to(run)) if path else None,
            "sha256": sha256(path) if path else None, "kind": kind, **metadata}


def _archive_current(run: Path, entry: dict) -> None:
    if entry.get("raw_attempt"):
        history = entry.setdefault("attempts", [])
        if not any(item["raw_attempt"] == entry["raw_attempt"] for item in history):
            attempt = _relative_file(run, entry["raw_attempt"])
            # An interrupted write can leave files not yet committed to the manifest.
            # Snapshot them now, without changing or deleting any former attempt.
            files = {str(path.relative_to(run)): sha256(path)
                     for path in sorted(attempt.rglob("*")) if path.is_file()}
            files.update(entry.get("files", {}))
            history.append({
                "raw_attempt": entry["raw_attempt"], "files": files,
                "conversion_status": entry["conversion_status"],
                "source_parse_status": entry["source_parse_status"],
                "extraction_status": entry["extraction_status"],
                "empty_interrupted_attempt": not files,
            })


def _prepare_attempts(run: Path, manifest: dict, pending: list[int]) -> None:
    for n in pending:
        entry = manifest["pages"][str(n)]
        _archive_current(run, entry)
        directory = run / "pages" / f"page-{n:04d}"
        attempt = next_attempt(directory)
        _relative_file(run, str(attempt.relative_to(run)))
        attempt.mkdir(parents=True, exist_ok=False)
        entry.update({
            "raw_attempt": str(attempt.relative_to(run)), "files": {},
            "extraction_status": "interrupted", "conversion_status": "pending", "source_parse_status": "pending",
            "errors": [], "findings": [], "started_at": _now(),
            "extraction_review": "pending", "translation_status": "pending", "translation_review": "pending",
            "reviewed_en_sha256": None, "reviewed_ru_sha256": None, "review_report_sha256": None,
            "review_method": None, "critical_open": None, "major_open": None, "source_blocked_pointers": {},
        })
    _save_manifest(run, manifest)


def _source_pass(run: Path, source: Path, manifest: dict, pending: list[int], parser_config, decode_config) -> dict[int, dict]:
    diagnostics = {n: {"assets": [], "timings": None, "error": None} for n in pending}
    parser = DoclingThreadedPdfParser(parser_config, decode_config)
    key = None
    seen: set[int] = set()
    annotation_error = None
    try:
        key = parser.load(source, page_numbers=pending)
        if manifest.get("source_annotations") is None:
            try:
                annotations = parser.get_annotations(key)
                destination = run / "source-annotations.json"
                if os.path.lexists(destination):
                    raise FileExistsError(f"Untracked annotations already exist: {destination}")
                atomic_json(destination, _native(annotations))
                manifest["source_annotations"] = {
                    "path": "source-annotations.json", "sha256": sha256(destination),
                    "source_sha256": manifest["source_sha256"],
                    "status": "success" if annotations is not None else "absent",
                    "reason": None if annotations is not None else "Native parser returned no annotations",
                }
                _save_manifest(run, manifest)
            except Exception as exc:
                annotation_error = exception_record(exc)
        # Do not abort this iterator on a page serialization/export error: drain workers
        # before unloading, and retain independent page results immediately on disk.
        for result in parser.iterate_results():
            n = result.page_number
            if n not in diagnostics or n in seen:
                annotation_error = {"type": "UnexpectedPage", "message": f"Unexpected/duplicate source page {n}"}
                continue
            seen.add(n)
            entry = manifest["pages"][str(n)]
            attempt = run / entry["raw_attempt"]
            diag = diagnostics[n]
            try:
                diag["timings"] = _native(result.timings)
                if not result.success:
                    entry["source_parse_status"] = "failure"
                    diag["error"] = {"type": "SourceParseFailure", "message": result.error_message}
                else:
                    page = result.get_page()
                    payload = webp_payload(page, images_dir=attempt / "images")
                    atomic_json(attempt / "source-page.json", payload)
                    atomic_json(attempt / "marked-content.json", [_native(tag) for tag in result.get_marked_content()])
                    for index, bitmap in enumerate(page.bitmap_resources):
                        metadata = {"index": index, "native_index": bitmap.index, "provenance": _native(bitmap.rect), "page_no": n}
                        if bitmap.image is None or bitmap.image.pil_image is None:
                            diag["assets"].append(_asset(run, None, "source_bitmap", reason="Native bitmap has no image bytes", **metadata))
                            entry["findings"].append(f"Source bitmap {index} has no image bytes")
                        else:
                            exported_image = payload["bitmap_resources"][index]["image"]
                            target = _image_bytes(str(exported_image["uri"]), attempt / "source-page.json", run)
                            if not isinstance(target, Path):
                                raise ValueError("Source bitmap must have a referenced WebP image")
                            diag["assets"].append(_asset(run, target, "source_bitmap", **metadata))
                    entry["source_parse_status"] = "success"
                    del page
            except Exception as exc:
                entry["source_parse_status"] = "exception"
                diag["error"] = exception_record(exc)
            if diag["error"]:
                entry["errors"].append({"stage": "source_parser", **diag["error"]})
            entry["files"] = {str(p.relative_to(run)): sha256(p) for p in sorted(attempt.rglob("*")) if p.is_file()}
            _save_manifest(run, manifest)
    except Exception as exc:
        for n in pending:
            if n not in seen:
                entry = manifest["pages"][str(n)]
                entry["source_parse_status"] = "exception"
                diagnostics[n]["error"] = exception_record(exc)
                entry["errors"].append({"stage": "source_parser", **exception_record(exc)})
    finally:
        if key is not None:
            # Drain even after an iterator/export failure; never unload live workers.
            # Any failure here is retained, not allowed to discard earlier diagnostics.
            try:
                for unused in parser.iterate_results():
                    del unused
            except Exception as exc:
                annotation_error = {"stage": "source_parser_drain", **exception_record(exc)}
            finally:
                try:
                    parser.unload(key)
                except Exception as exc:
                    annotation_error = {"stage": "source_parser_unload", **exception_record(exc)}
    for n in pending:
        entry = manifest["pages"][str(n)]
        if entry["source_parse_status"] == "pending":
            entry["source_parse_status"] = "failure"
            entry["errors"].append({"stage": "source_parser", "type": "MissingPage", "message": "Parser returned no result"})
        if annotation_error:
            entry["errors"].append({"stage": "annotations", **annotation_error})
            diagnostics[n]["control_errors"] = [annotation_error]
        attempt = run / entry["raw_attempt"]
        atomic_json(attempt / "source-result.json", {
            "page_no": n, "source_sha256": manifest["source_sha256"],
            "source_parse_status": entry["source_parse_status"],
            "timings": diagnostics[n]["timings"], "error": diagnostics[n]["error"],
            "assets": diagnostics[n]["assets"], "errors": entry["errors"],
        })
        entry["files"] = {str(p.relative_to(run)): sha256(p)
                          for p in sorted(attempt.rglob("*")) if p.is_file()}
    _save_manifest(run, manifest)
    return diagnostics


def _render_source(pdf, n: int, path: Path) -> None:
    if path.is_symlink():
        raise ValueError(f"Source raster must not be a symlink: {path}")
    page = pdf[n - 1]
    bitmap = None
    try:
        bitmap = page.render(scale=2.0)
        image = bitmap.to_pil()
        try:
            if path.exists():
                with Image.open(path) as existing:
                    existing.load()
                    if (existing.format != "WEBP" or getattr(existing, "n_frames", 1) != 1
                            or existing.size != image.size
                            or existing.convert("RGBA").tobytes() != image.convert("RGBA").tobytes()):
                        raise ValueError(f"Existing source raster differs from fresh PDF render: {path}")
            else:
                save_webp(path, image)
        finally:
            image.close()
    finally:
        if bitmap is not None:
            bitmap.close()
        page.close()


def _save_document(document: DoclingDocument, path: Path) -> None:
    if os.path.lexists(path):
        raise FileExistsError(f"Native raw document already exists: {path}")
    atomic_json(path, webp_payload(document, images_dir=path.parent / "images"))


def _conversion_page(run: Path, source: Path, pdf, entry: dict, converter, source_hash: str, diag: dict, profile_options) -> None:
    n = entry["page_no"]
    attempt = run / entry["raw_attempt"]
    page_dir = attempt.parent.parent
    started = time.monotonic()
    record = {
        "page_no": n, "source": str(source), "source_sha256": source_hash, "profile": entry["profile"],
        "pipeline_options": _native(profile_options),
        "started_at": _now(), "conversion_status": "pending", "source_parse_status": entry["source_parse_status"],
        "source_parser_timings": diag["timings"], "source_parser_error": diag["error"],
        "errors": [], "timings": None, "confidence": None, "diagnostics_unavailable_reason": None,
        "checks": {
            "errors": [f"Source pass control failure: {error}" for error in diag.get("control_errors", [])],
            "findings": [],
        },
        "assets": diag["assets"],
        "confidence_note": "Native null confidence values mean unavailable/not measured, not zero or a quality verdict",
    }
    handler = logging.FileHandler(attempt / "conversion.log", mode="x", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger = logging.getLogger()
    logger.addHandler(handler)
    try:
        _render_source(pdf, n, page_dir / "source.webp")
        record["assets"].append(_asset(run, page_dir / "source.webp", "source_page_raster", page_no=n, scale=2.0))
        result = converter.convert(source, page_range=(n, n), raises_on_error=False)
        entry["conversion_status"] = result.status.value
        record["errors"] = [_native(error) for error in result.errors]
        record["timings"] = _native(result.timings)
        record["confidence"] = _native(result.confidence)
        matching = [page for page in result.pages if page.page_no == n]
        if len(matching) == 1:
            atomic_json(attempt / "page.json", webp_payload(matching[0], images_dir=attempt / "images"))
        else:
            record["checks"]["errors"].append(f"Expected one native pipeline Page {n}, found {len(matching)}")
        if result.status.value in ("success", "partial_success"):
            document = result.document
            _save_document(document, attempt / "document.json")
            exported = read_json(attempt / "document.json")
            for index, item in enumerate(document.pictures):
                metadata = {"index": index, "self_ref": item.self_ref, "provenance": _native(item.prov), "page_no": n}
                try:
                    image = item.get_image(document)
                    if image is None:
                        record["assets"].append(_asset(run, None, "picture_crop", reason="Native get_image returned None", **metadata))
                        record["checks"]["findings"].append(f"{item.self_ref}: missing picture image")
                        continue
                    native_image = exported["pictures"][index].get("image")
                    if native_image and not str(native_image["uri"]).startswith("data:"):
                        resolved = _image_bytes(str(native_image["uri"]), attempt / "document.json", run)
                        target = resolved if isinstance(resolved, Path) else None
                    else:
                        target = None
                    if target is None:
                        target = attempt / "images" / f"picture-{index:04d}.webp"
                        save_webp(target, image)
                    kind = "picture_embedded_bitmap" if item.image is not None and item.image.dpi == 72 else "picture_crop"
                    record["assets"].append(_asset(
                        run, target, kind,
                        derivation="Installed standard pipeline emits dpi=72 for embedded images; dpi=144 or get_image fallback is a page crop",
                        **metadata,
                    ))
                except Exception as exc:
                    record["checks"]["errors"].append(f"{item.self_ref}: image export failed: {exc}")
            for index, item in enumerate(document.tables):
                metadata = {"index": index, "self_ref": item.self_ref, "provenance": _native(item.prov), "page_no": n}
                try:
                    image = item.get_image(document)
                    if image is None:
                        record["assets"].append(_asset(run, None, "table_crop", reason="Native get_image returned None", **metadata))
                        record["checks"]["findings"].append(f"{item.self_ref}: missing table crop")
                    else:
                        target = attempt / "images" / f"table-{index:04d}.webp"
                        save_webp(target, image)
                        record["assets"].append(_asset(run, target, "table_crop", **metadata))
                except Exception as exc:
                    record["checks"]["errors"].append(f"{item.self_ref}: table crop failed: {exc}")
            page_image = exported.get("pages", {}).get(str(n), {}).get("image")
            if page_image:
                source_image = _image_bytes(str(page_image["uri"]), attempt / "document.json", run)
                if isinstance(source_image, Path):
                    record["assets"].append(_asset(run, source_image, "docling_page_raster", page_no=n, scale=2.0))
            checks = validate_document(attempt / "document.json", n, run)
            for category in ("errors", "findings"):
                record["checks"][category].extend(checks[category])
        else:
            record["diagnostics_unavailable_reason"] = "No native document exported for unsuccessful conversion"
    except Exception as exc:
        entry["conversion_status"] = "exception"
        record["errors"].append(exception_record(exc))
        record["diagnostics_unavailable_reason"] = str(exc)
        logger.exception("Physical page %s conversion/export failed", n)
    finally:
        logger.removeHandler(handler)
        handler.flush()
        handler.close()
    record["conversion_status"] = entry["conversion_status"]
    record["elapsed_seconds"] = time.monotonic() - started
    record["finished_at"] = _now()
    for filename, kind in (
        ("document.json", "native_document"), ("page.json", "native_pipeline_page"),
        ("source-page.json", "native_source_page"), ("marked-content.json", "native_marked_content"),
        ("source-result.json", "source_parser_diagnostics"), ("conversion.log", "conversion_log"),
    ):
        path = attempt / filename
        record["assets"].append(_asset(
            run, path if path.is_file() else None, kind, page_no=n,
            reason=None if path.is_file() else "Not available for this attempt; see statuses/errors",
        ))
    entry["errors"].extend(record["errors"])
    entry["errors"].extend({"stage": "structure", "message": error} for error in record["checks"]["errors"])
    entry["findings"].extend(record["checks"]["findings"])
    atomic_json(attempt / "result.json", record)
    entry["files"] = {str(path.relative_to(run)): sha256(path) for path in sorted(attempt.rglob("*")) if path.is_file()}
    if (page_dir / "source.webp").is_file():
        entry["files"][str((page_dir / "source.webp").relative_to(run))] = sha256(page_dir / "source.webp")
    errors = verify_raw_entry(run, entry)
    entry["errors"].extend({"stage": "raw_validation", "message": error} for error in errors)
    entry["extraction_status"] = "complete" if not errors and not record["checks"]["errors"] else "failed"
    entry["finished_at"] = record["finished_at"]


def extract(run: Path, pages=None, resume: bool = False, *, source: Path | None = None, schematic_pages=None,
            do_ocr: bool | None = None) -> int:
    run = Path(run).absolute()
    source, manifest, pending, options, backend, parser, decode = _preflight(
        run, pages, resume, source=source, schematic_pages=schematic_pages, do_ocr=do_ocr)
    pages = _page_selection(pages, manifest["page_count"])
    if not resume:
        run.mkdir(parents=True, exist_ok=False)
        save_rules_snapshot(run, DEFAULT_RULES, manifest)
        _save_manifest(run, manifest)
    if pending:
        _prepare_attempts(run, manifest, pending)
        diagnostics = _source_pass(run, source, manifest, pending, parser, decode)
        converters = {}
        pdf = pdfium.PdfDocument(source)
        try:
            for n in pending:
                entry = manifest["pages"][str(n)]
                profile = entry["profile"]
                try:
                    if profile not in converters:
                        converters[profile] = DocumentConverter(format_options={
                            InputFormat.PDF: PdfFormatOption(pipeline_options=options[profile], backend_options=backend)
                        })
                    _conversion_page(run, source, pdf, entry, converters[profile], manifest["source_sha256"], diagnostics[n], options[profile])
                except Exception as exc:
                    # Disk/converter initialization failures remain explicitly incomplete;
                    # never create an empty native document to stand in for the failure.
                    entry["extraction_status"] = "failed"
                    entry["conversion_status"] = "exception"
                    entry["errors"].append({"stage": "page", **exception_record(exc)})
                    attempt = run / entry["raw_attempt"]
                    result_path = attempt / "result.json"
                    if not result_path.exists():
                        atomic_json(result_path, {
                            "page_no": n, "source_sha256": manifest["source_sha256"],
                            "profile": profile, "pipeline_options": _native(options[profile]),
                            "conversion_status": "exception", "source_parse_status": entry["source_parse_status"],
                            "errors": entry["errors"], "assets": diagnostics[n]["assets"],
                            "timings": None, "confidence": None,
                            "diagnostics_unavailable_reason": str(exc),
                        })
                    log_path = attempt / "conversion.log"
                    if not log_path.exists():
                        atomic_bytes(log_path, (f"{type(exc).__name__}: {exc}\n").encode("utf-8"))
                    entry["files"] = {str(p.relative_to(run)): sha256(p) for p in sorted(attempt.rglob("*")) if p.is_file()}
                _save_manifest(run, manifest)
                print(json.dumps({"page_no": n, "conversion_status": entry["conversion_status"],
                                  "source_parse_status": entry["source_parse_status"],
                                  "extraction_status": entry["extraction_status"], "findings": len(entry["findings"])}, ensure_ascii=False), flush=True)
        finally:
            pdf.close()
    annotation_errors = _annotations_errors(run, manifest)
    failed = [n for n in pages if manifest["pages"][str(n)]["extraction_status"] != "complete"
              or manifest["pages"][str(n)]["conversion_status"] != "success"]
    print(json.dumps({"run": str(run), "requested_pages": pages, "failed_or_partial_pages": failed,
                      "annotation_errors": annotation_errors, "scope": "Requested pages only; visual review remains separate"}, ensure_ascii=False))
    return int(bool(failed or annotation_errors))


def _review_errors(run: Path, entry: dict, stage: str) -> list[str]:
    n = entry["page_no"]
    page_dir = run / "pages" / f"page-{n:04d}"
    errors = []
    expected = [("en.json", "reviewed_en_sha256"), ("review.md", "review_report_sha256")]
    if stage in ("ru", "all"):
        expected.append(("ru.json", "reviewed_ru_sha256"))
    for filename, field in expected:
        try:
            if not entry.get(field) or sha256(page_dir / filename) != entry[field]:
                errors.append(f"{filename}: missing or stale {field}")
        except OSError as exc:
            errors.append(f"{filename}: {exc}")
    if entry.get("extraction_review") != "verified":
        errors.append(f"Extraction review is {entry.get('extraction_review')}")
    if entry.get("review_method") not in ("independent", "self"):
        errors.append("Missing review method")
    for field in ("critical_open", "major_open"):
        if type(entry.get(field)) is not int or entry[field] != 0:
            errors.append(f"Unresolved/unreviewed {field}: {entry.get(field)}")
    if entry.get("source_blocked_pointers"):
        errors.append("Unresolved source-blocked pointers")
    if stage in ("ru", "all"):
        for field in ("translation_status", "translation_review"):
            if entry.get(field) != "verified":
                errors.append(f"{field} is {entry.get(field)}")
    if not (page_dir / "corrections.md").is_file():
        errors.append("Missing corrections.md (including explicit no-corrections record)")
    return errors


def verify(run: Path, stage: str = "all", pages_spec: str | None = None) -> int:
    run = Path(run).absolute()
    manifest = read_json(run / "manifest.json")
    _manifest_shape(manifest)
    errors = _annotations_errors(run, manifest) + _history_errors(run, manifest)
    try:
        check_source(manifest)
    except (OSError, ValueError, pdfium.PdfiumError) as exc:
        errors.append(f"Original PDF: {exc}")
    if stage != "raw":
        errors.extend(f"Translation rules: {error}" for error in check_rules(run, manifest, require=True))
    pages = parse_pages(pages_spec, manifest_page_count(manifest)) if pages_spec is not None else manifest["target_pages"]
    reports = []
    for n in pages:
        entry = manifest["pages"][str(n)]
        page_errors = verify_raw_entry(run, entry)
        findings = []
        attempt_relative = entry.get("raw_attempt")
        if attempt_relative and not page_errors:
            attempt = _relative_file(run, attempt_relative)
            findings = validate_document(attempt / "document.json", n, run)["findings"]
            result = read_json(attempt / "result.json")
            if result.get("source_sha256") != manifest.get("source_sha256"):
                page_errors.append("Attempt result source identity mismatch")
            profile = entry.get("profile")
            recorded = result.get("pipeline_options")
            configured = manifest.get("profiles", {}).get(profile)
            if (result.get("profile") != profile or recorded is None or configured is None
                    or not _profiles_equal({profile: recorded}, {profile: configured})):
                page_errors.append("Attempt result profile/settings mismatch")
        if stage != "raw":
            page_dir = run / "pages" / f"page-{n:04d}"
            checks = validate_document(page_dir / "en.json", n, run)
            page_errors.extend(f"EN: {value}" for value in checks["errors"])
            # A reviewed derivative must close native structure findings, not just
            # relabel the original conversion as successful.
            page_errors.extend(f"EN unresolved structure: {value}" for value in checks["findings"])
            from scripts.manual_en import review_errors as en_review_errors
            page_errors.extend(en_review_errors(run, manifest, entry))
            page_errors.extend(_review_errors(run, entry, stage))
            if stage in ("ru", "all"):
                checks = validate_document(page_dir / "ru.json", n, run)
                page_errors.extend(f"RU: {value}" for value in checks["errors"] + checks["findings"])
                try:
                    page_errors.extend(review_errors(run, manifest, entry))
                except Exception as exc:
                    page_errors.append(f"Translation coverage/invariants: {type(exc).__name__}: {exc}")
        if page_errors or findings or entry.get("conversion_status") == "partial_success":
            reports.append({"page_no": n, "errors": page_errors, "raw_findings": findings,
                            "conversion_status": entry.get("conversion_status")})
        errors.extend(f"Page {n}: {error}" for error in page_errors)
    if stage == "all" and pages_spec is None:
        for filename in ("review.md", "glossary-proposals.md"):
            if not (run / filename).is_file():
                errors.append(f"Missing root report: {filename}")
    summary = {
        "run": str(run), "stage": stage,
        "scope": "subset" if pages_spec is not None else "full",
        **({"selected_pages": pages} if pages_spec is not None else {}),
        "page_count": len(pages),
        "conversion_statuses": dict(Counter(entry.get("conversion_status") for entry in manifest["pages"].values())),
        "source_parse_statuses": dict(Counter(entry.get("source_parse_status") for entry in manifest["pages"].values())),
        "errors": errors, "pages": reports,
        "passed": not errors, "limitation": "Automated integrity checks do not perform visual or semantic review",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(bool(errors))


def verify_reviews(run: Path) -> int:
    """Emit a separate read-only review ledger; redirection is caller-owned."""
    run = Path(run).absolute()
    manifest_path = run / "manifest.json"
    manifest_hash = sha256(manifest_path)
    manifest = read_json(manifest_path)
    _manifest_shape(manifest)
    errors = check_rules(run, manifest, require=True)
    try:
        check_source(manifest)
    except (OSError, ValueError, pdfium.PdfiumError) as exc:
        errors.append(f"Original PDF: {exc}")
    pages = []
    for n in manifest["target_pages"]:
        entry = manifest["pages"][str(n)]
        page_errors = review_errors(run, manifest, entry)
        inputs = {}
        for name in ("en.json", "ru.json", "translation.json", "coverage.json"):
            relative = f"pages/page-{n:04d}/{name}"
            try:
                inputs[relative] = sha256(_relative_file(run, relative))
            except (OSError, ValueError) as exc:
                page_errors.append(f"{name}: {exc}")
        report_path = entry.get("translation_review_path")
        report_hash = None
        try:
            report_hash = sha256(_relative_file(run, report_path))
        except (OSError, ValueError, TypeError) as exc:
            page_errors.append(f"Review report: {exc}")
        pages.append({"page_no": n, "inputs": inputs, "report_path": report_path,
                      "report_sha256": report_hash, "method": entry.get("translation_review_method"),
                      "reviewer_id": entry.get("reviewer_id"), "errors": page_errors})
        errors.extend(f"Page {n}: {error}" for error in page_errors)
    if sha256(manifest_path) != manifest_hash:
        errors.append("Manifest changed during review validation")
    print(json.dumps({
        "kind": "native-review-validation", "schema_version": 1,
        "manifest_sha256": manifest_hash, "source_sha256": manifest["source_sha256"],
        "translation_rules_sha256": manifest.get("translation_rules_sha256"),
        "pages": pages, "errors": errors, "passed": not errors,
        "limitation": "Validates review evidence, not the semantic quality of the translation",
    }, ensure_ascii=False, indent=2, allow_nan=False))
    return int(bool(errors))



def bind_reports(run: Path, reports_dir: Path, pages_spec: str | None = None) -> int:
    run = Path(run).resolve()
    manifest = read_json(run / "manifest.json")
    _manifest_shape(manifest)
    rules_errs = check_rules(run, manifest, require=True)
    if rules_errs:
        raise ValueError("; ".join(rules_errs))
    reports_abs = Path(os.path.abspath(reports_dir))
    if not reports_abs.is_relative_to(run):
        raise ValueError(f"Reports directory must be inside RUN: {reports_dir}")
    _relative_file(run, reports_abs.relative_to(run).as_posix())
    bindings_path = _relative_file(run, (reports_abs / "bindings.json").relative_to(run).as_posix())
    bindings = read_json(bindings_path)
    selected = set(parse_pages(pages_spec, manifest_page_count(manifest))) if pages_spec is not None else None
    candidate = copy.deepcopy(manifest)
    bound = []
    for page_key, binding in sorted(bindings.items(), key=lambda item: int(item[0])):
        page_no = int(page_key)
        if selected is not None and page_no not in selected:
            continue
        entry = candidate["pages"][str(page_no)]
        report_path = _relative_file(run, binding["translation_review_path"])
        if not report_path.is_file():
            raise FileNotFoundError(f"Missing review report: {report_path}")
        if sha256(report_path) != binding["translation_review_sha256"]:
            raise ValueError(f"Page {page_no}: translation_review_sha256 mismatch")
        report = read_json(report_path)
        en_path = _relative_file(run, f"pages/page-{page_no:04d}/en.json")
        ru_path = _relative_file(run, f"pages/page-{page_no:04d}/ru.json")
        if sha256(en_path) != binding["reviewed_en_sha256"]:
            raise ValueError(f"Page {page_no}: reviewed_en_sha256 mismatch")
        if sha256(ru_path) != binding["reviewed_ru_sha256"]:
            raise ValueError(f"Page {page_no}: reviewed_ru_sha256 mismatch")
        entry.update(binding)
        has_source_blocked = bool(entry.get("source_blocked_pointers")) or any(
            f.get("status") == "source_blocked" for f in report.get("findings", [])
        )
        if binding["critical_open"] == 0 and binding["major_open"] == 0 and not has_source_blocked:
            entry["translation_status"] = "verified"
            entry["translation_review"] = "verified"
        elif has_source_blocked:
            entry["translation_status"] = "blocked"
            entry["translation_review"] = "blocked"
        else:
            entry["translation_status"] = "draft"
            entry["translation_review"] = "blocked"
        bound.append({
            "page_no": page_no,
            "translation_status": entry["translation_status"],
            "translation_review": entry["translation_review"],
        })
    _save_manifest(run, candidate)
    try:
        for item in bound:
            if item["translation_status"] == "verified":
                page_no = item["page_no"]
                errs = review_errors(run, candidate, candidate["pages"][str(page_no)])
                if errs:
                    raise ValueError(f"Page {page_no}: " + "; ".join(errs))
    except Exception:
        _save_manifest(run, manifest)
        raise
    print(json.dumps({"run": str(run), "bound": bound}, ensure_ascii=False, indent=2))
    return 0


def init_en(run: Path, pages_spec: str) -> int:
    run = Path(run).resolve()
    manifest = read_json(run / "manifest.json")
    _manifest_shape(manifest)
    pages = parse_pages(pages_spec, manifest_page_count(manifest))
    prepared = []
    for n in pages:
        entry = manifest["pages"][str(n)]
        raw_errs = verify_raw_entry(run, entry)
        if raw_errs:
            raise ValueError(f"Page {n}: " + "; ".join(raw_errs))
        attempt = _relative_file(run, entry["raw_attempt"])
        raw_doc = attempt / "document.json"
        doc_checks = validate_document(raw_doc, n, run)
        if doc_checks["errors"] or doc_checks["findings"]:
            raise ValueError(f"Page {n}: raw document has errors or findings; manual EN correction required")
        page_dir = run / "pages" / f"page-{n:04d}"
        en_path = page_dir / "en.json"
        corr_path = page_dir / "corrections.md"
        if os.path.lexists(en_path) or os.path.lexists(corr_path):
            raise FileExistsError(f"Page {n}: en.json or corrections.md already exists")
        images_dir = page_dir / "images"
        if images_dir.is_symlink():
            raise ValueError(f"Page {n}: symlink images directory is not allowed")
        prepared.append((n, raw_doc, page_dir, en_path, corr_path))
    initialized = []
    for n, raw_doc, page_dir, en_path, corr_path in prepared:
        raw_images = raw_doc.parent / "images"
        if raw_images.is_dir():
            dest_images = page_dir / "images"
            dest_images.mkdir(parents=True, exist_ok=True)
            for src_img in sorted(raw_images.iterdir()):
                if src_img.is_file() and not src_img.is_symlink():
                    dest_img = dest_images / src_img.name
                    if not os.path.lexists(dest_img):
                        shutil.copy2(src_img, dest_img)
        document = DoclingDocument.model_validate(read_json(raw_doc))
        if manifest.get("image_encoding") is not None:
            _save_document(document, en_path)
        else:
            atomic_json(en_path, document.export_to_dict())
        en_hash = sha256(en_path)
        raw_hash = sha256(raw_doc)
        corr_text = (
            f"# Страница {n} (PDF)\n\n"
            f"- source_sha256: `{manifest['source_sha256']}`\n"
            f"- raw_document_sha256: `{raw_hash}`\n"
            f"- en_sha256: `{en_hash}`\n\n"
            "Автоматическая копия raw без исправлений; требуется визуальная сверка `source.webp`.\n"
        )
        atomic_bytes(corr_path, corr_text.encode("utf-8"))
        initialized.append({"page_no": n, "en_sha256": en_hash})
    print(json.dumps({"run": str(run), "initialized": initialized}, ensure_ascii=False, indent=2))
    return 0


def crop_region(
    run: Path,
    page_no: int,
    dest: Path,
    *,
    ref: str | None = None,
    bbox: str | None = None,
    coord_origin: str = "BOTTOMLEFT",
    padding: int = 24,
    scale: float = 2.0,
) -> int:
    from scripts.manual_crop_geometry import canonical_top_box, raster_box
    if coord_origin not in {"TOPLEFT", "BOTTOMLEFT"}:
        raise ValueError("Unknown coordinate origin")
    if (ref is None) == (bbox is None):
        raise ValueError("Specify exactly one of --ref or --bbox")
    if padding < 0 or scale <= 0 or not math.isfinite(scale):
        raise ValueError("Invalid padding or scale")
    dest_raw = Path(os.path.abspath(dest))
    if dest_raw.suffix.lower() not in {".webp", ".png"}:
        raise ValueError("Destination must end with .webp or .png")
    if os.path.lexists(dest_raw) or dest_raw.parent.is_symlink():
        raise FileExistsError(f"Destination already exists or parent is a symlink: {dest_raw}")
    if not dest_raw.parent.is_dir():
        raise ValueError(f"Destination parent directory must exist: {dest_raw.parent}")
    dest = dest_raw.parent.resolve() / dest_raw.name
    run = Path(run).resolve()
    manifest = read_json(run / "manifest.json")
    entry = manifest["pages"][str(page_no)]
    en_path = run / "pages" / f"page-{page_no:04d}" / "en.json"
    if en_path.is_file():
        doc_path = _relative_file(run, f"pages/page-{page_no:04d}/en.json")
    else:
        attempt = entry.get("raw_attempt")
        if not attempt:
            raise ValueError(f"Page {page_no}: missing raw_attempt")
        doc_path = _relative_file(run, f"{attempt}/document.json")
    doc_dict = read_json(doc_path)
    size = page_size(doc_dict)
    if ref is not None:
        target_node = None
        for value in doc_dict.values():
            if isinstance(value, list):
                for node in value:
                    if isinstance(node, dict) and node.get("self_ref") == ref:
                        target_node = node
                        break
            if target_node is not None:
                break
        if target_node is None:
            raise ValueError(f"Reference not found: {ref}")
        box = top_box(target_node, doc_dict)
        if box is None:
            raise ValueError(f"Cannot resolve single-page top_box for {ref}")
    else:
        parts = [float(x.strip()) for x in bbox.split(",")]
        if len(parts) != 4 or any(not math.isfinite(x) for x in parts):
            raise ValueError(f"Invalid bbox: {bbox!r}")
        box = canonical_top_box(parts, coord_origin, size["height"], normalize=True)
    box = canonical_top_box(box, "TOPLEFT", size["height"], normalize=True)
    raster_path = _relative_file(run, f"pages/page-{page_no:04d}/{source_raster_name(manifest)}")
    with Image.open(raster_path) as image:
        image.load()
        left, top, right, bottom = raster_box(box, size, image.size, padding)
        cropped = image.crop((left, top, right, bottom))
        if scale != 1.0:
            cropped = cropped.resize(
                (max(1, round(cropped.width * scale)), max(1, round(cropped.height * scale))),
                Image.Resampling.LANCZOS,
            )
        out_size = [cropped.width, cropped.height]
        if dest.suffix.lower() == ".webp":
            save_webp(dest, cropped)
        else:
            buf = io.BytesIO()
            cropped.save(buf, format="PNG")
            atomic_bytes(dest, buf.getvalue())
    print(json.dumps({
        "page_no": page_no, "dest": str(dest),
        "crop_box_px": [left, top, right, bottom], "output_size": out_size,
    }, ensure_ascii=False, indent=2))
    return 0


def raw_audit(run: Path, pages_spec: str | None = None) -> int:
    run = Path(run).resolve()
    manifest = read_json(run / "manifest.json")
    _manifest_shape(manifest)
    pages = parse_pages(pages_spec, manifest_page_count(manifest)) if pages_spec is not None else manifest["target_pages"]
    priority = []
    for n in pages:
        entry = manifest["pages"][str(n)]
        attempt_rel = entry.get("raw_attempt")
        if not attempt_rel:
            priority.append({"page_no": n, "signals": ["missing_raw_attempt"], "signal_count": 1})
            continue
        attempt = _relative_file(run, attempt_rel)
        doc_path = attempt / "document.json"
        res_path = attempt / "result.json"
        src_page_path = attempt / "source-page.json"
        doc_dict = read_json(doc_path)
        res_dict = read_json(res_path) if res_path.is_file() else {}
        src_page = read_json(src_page_path) if src_page_path.is_file() else {}
        signals: list[str] = []
        struct_findings = validate_document(doc_path, n, run)["findings"]
        if struct_findings:
            signals.append(f"structure_findings:{len(struct_findings)}")
        conf = res_dict.get("confidence") or {}
        for key in ("layout_score", "ocr_score", "table_score", "parse_score"):
            val = conf.get(key)
            if isinstance(val, (int, float)) and val < 0.75:
                signals.append(f"low_confidence:{key}={val:.3f}")
        text_chars = sum(len(t.get("text", "")) for t in doc_dict.get("texts", []))
        if (len(doc_dict.get("pictures", [])) >= 1 or len(src_page.get("bitmaps", [])) >= 1) and text_chars < 200:
            signals.append(f"poor_text_with_graphics:chars={text_chars}")
        boxes = []
        for node in doc_dict.get("tables", []) + doc_dict.get("pictures", []):
            box = top_box(node, doc_dict)
            if box is not None:
                boxes.append((node.get("self_ref"), [min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])]))
        overlap_count = 0
        for i in range(len(boxes)):
            _, a = boxes[i]
            for j in range(i + 1, len(boxes)):
                _, b = boxes[j]
                if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                    overlap_count += 1
        if overlap_count:
            signals.append(f"overlapping_boxes:{overlap_count}")
        if signals:
            priority.append({"page_no": n, "signals": signals, "signal_count": len(signals)})
    priority.sort(key=lambda item: (-item["signal_count"], item["page_no"]))
    print(json.dumps({
        "run": str(run),
        "audited_pages": len(pages),
        "priority_count": len(priority),
        "priority_pages": priority,
    }, ensure_ascii=False, indent=2))
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    extraction = commands.add_parser("extract", help="Extract requested physical pages into immutable attempts")
    extraction.add_argument("--output", type=Path, required=True)
    extraction.add_argument("--pages", help="Unique physical pages/ranges; omitted means the complete source")
    extraction.add_argument("--source", type=Path, help="Required for a new RUN; resume uses its recorded source")
    extraction.add_argument("--schematic-pages", help="Reviewed FULL_PAGE OCR pages; otherwise standard (resume uses its recorded assignment)")
    extraction.add_argument("--resume", action="store_true")
    extraction.add_argument("--ocr", action=argparse.BooleanOptionalAction, default=None,
                            help="OCR defaults on for new RUNs; resume inherits the saved setting. --no-ocr keeps only PDF text")
    verification = commands.add_parser("verify", help="Check every target page without OCR")
    verification.add_argument("--output", type=Path, required=True)
    verification.add_argument("--stage", choices=("raw", "en", "ru", "all"), default="all")
    verification.add_argument("--pages", help="Optional physical pages/ranges subset")
    reviews = commands.add_parser("verify-reviews", help="Validate bound bidirectional review evidence without changing the RUN")
    reviews.add_argument("--output", type=Path, required=True)
    preflight = commands.add_parser("preflight", help="Inspect source/configuration without OCR or creating a RUN")
    preflight.add_argument("--source", type=Path, required=True)
    preflight.add_argument("--pages", help="Pilot physical pages/ranges")
    preflight.add_argument("--schematic-pages", help="Reviewed FULL_PAGE OCR pages/ranges")
    preflight.add_argument("--ocr", action=argparse.BooleanOptionalAction, default=True,
                           help="Enable OCR (default); --no-ocr keeps only the PDF text layer")
    binder = commands.add_parser("bind-reports", help="Bind verified translation review reports into manifest.json")
    binder.add_argument("--output", type=Path, required=True)
    binder.add_argument("--reports", type=Path, required=True)
    binder.add_argument("--pages", help="Optional physical pages/ranges subset")
    init_en_cmd = commands.add_parser("init-en", help="Initialize en.json and corrections.md from clean raw pages")
    init_en_cmd.add_argument("--output", type=Path, required=True)
    init_en_cmd.add_argument("--pages", required=True)
    crop_cmd = commands.add_parser("crop", help="Crop a region from source raster for visual inspection")
    crop_cmd.add_argument("--output", type=Path, required=True)
    crop_cmd.add_argument("--page", type=int, required=True)
    crop_cmd.add_argument("--ref")
    crop_cmd.add_argument("--bbox")
    crop_cmd.add_argument("--coord-origin", choices=("BOTTOMLEFT", "TOPLEFT"), default="BOTTOMLEFT")
    crop_cmd.add_argument("--padding", type=int, default=24)
    crop_cmd.add_argument("--scale", type=float, default=2.0)
    crop_cmd.add_argument("--dest", type=Path, required=True)
    audit_cmd = commands.add_parser("raw-audit", help="Read-only triage of raw extraction risk signals")
    audit_cmd.add_argument("--output", type=Path, required=True)
    audit_cmd.add_argument("--pages", help="Optional physical pages/ranges subset")
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            identity = source_identity(args.source)
            count = identity["page_count"]
            schematic = [] if args.schematic_pages is None else parse_pages(args.schematic_pages, count)
            configuration, _, _, _, _ = _configuration(schematic, do_ocr=args.ocr)
            print(json.dumps({**identity, "selected_pages": parse_pages(args.pages, count),
                              **configuration, **rules_identity(DEFAULT_RULES)},
                             ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        if args.command == "verify-reviews":
            return verify_reviews(args.output)
        if args.command == "extract":
            return extract(args.output, args.pages, args.resume,
                           source=args.source, schematic_pages=args.schematic_pages, do_ocr=args.ocr)
        if args.command == "bind-reports":
            return bind_reports(args.output, args.reports, args.pages)
        if args.command == "init-en":
            return init_en(args.output, args.pages)
        if args.command == "crop":
            return crop_region(args.output, args.page, args.dest, ref=args.ref, bbox=args.bbox,
                               coord_origin=args.coord_origin, padding=args.padding, scale=args.scale)
        if args.command == "raw-audit":
            return raw_audit(args.output, args.pages)
        return verify(args.output, args.stage, args.pages)
    except (ValueError, OSError, KeyError, TypeError, pdfium.PdfiumError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
