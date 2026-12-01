"""Lossless WebP encoding and native Docling image serialization.

Only public native payloads are exported; no SDK exporters or external URI loaders
are used to persist images. Existing digest resources are immutable.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import math
import mimetypes
import os
from pathlib import Path
import re
import tempfile

from PIL import Image, features
from pydantic import BaseModel
from docling_core.types.doc import DoclingDocument, ImageRef, Size

# ImageRef consults the process MIME registry directly, before its lazy init.
# Register the standard type explicitly without altering native model validators.
mimetypes.add_type("image/webp", ".webp")


WEBP_SETTINGS = {"format": "WEBP", "lossless": True, "quality": 80, "method": 4, "exact": True}
_METADATA = ("icc_profile", "exif", "xmp")
_WEBP_DECODE_INFO = {"loop": 1, "background": (255, 255, 255, 255), "timestamp": 0, "duration": 0}
_DATA_URI = re.compile(r"data:(image/(?:png|webp|jpeg));base64,([A-Za-z0-9+/]*={0,2})\Z")
_LOCAL_URI = re.compile(r"images/([0-9a-f]{64})\.webp\Z")


def image_encoding() -> dict:
    """Check the installed codec before creating an extraction output."""
    if not features.check("webp"):
        raise ValueError("Pillow WebP support is unavailable")
    version = features.version("webp")
    if not version:
        raise ValueError("Pillow libwebp version is unavailable")
    return {**WEBP_SETTINGS, "libwebp_version": version}


def source_raster_name(manifest: dict) -> str:
    """Choose the raster from the declared profile, never from filesystem state."""
    if "image_encoding" not in manifest:
        return "source.png"
    profile = manifest["image_encoding"]
    if (not isinstance(profile, dict)
            or set(profile) != {*WEBP_SETTINGS, "libwebp_version"}
            or not isinstance(profile["libwebp_version"], str)
            or not profile["libwebp_version"]
            or any(type(profile[key]) is not type(value) or profile[key] != value
                   for key, value in WEBP_SETTINGS.items())):
        raise ValueError(f"Unsupported image_encoding profile: {profile!r}")
    return "source.webp"


def _metadata(image: Image.Image) -> dict:
    if getattr(image, "n_frames", 1) != 1 or getattr(image, "is_animated", False):
        raise ValueError("Animated images are not supported")
    if image.mode not in {"1", "L", "LA", "P", "RGB", "RGBA"}:
        raise ValueError(f"Unsupported image mode: {image.mode}")
    image.load()
    # Pillow synthesizes these fields even for a static WebP. They are not
    # authored animation metadata and have no chunks to preserve.
    for key, value in image.info.items():
        if key in _METADATA or key in {"dpi", "transparency"} or not value:
            continue
        if image.format == "WEBP" and key in _WEBP_DECODE_INFO and value == _WEBP_DECODE_INFO[key]:
            continue
        raise ValueError(f"Unsupported image metadata: {key}")
    metadata = {}
    for key in _METADATA:
        value = image.info.get(key)
        if not value:
            continue
        if isinstance(value, Image.Exif):
            value = value.tobytes()
        if not isinstance(value, bytes):
            raise ValueError(f"Unsupported {key} metadata type: {type(value).__name__}")
        # WebP stores TIFF bytes, not the optional JPEG APP1 Exif envelope.
        if key == "exif" and value.startswith(b"Exif\x00\x00"):
            value = value[6:]
        metadata[key] = value
    return metadata


def encode_webp(image: Image.Image) -> bytes:
    """Verify RGBA bytes and metadata (ICC/XMP exact; EXIF exact TIFF bytes).

    Only the optional JPEG ``Exif\\0\\0`` envelope is removed from EXIF;
    its TIFF payload is preserved verbatim.
    """
    image_encoding()
    metadata = _metadata(image)
    rgba = image.convert("RGBA")
    # RGB transparency is represented by a color key, not an alpha channel.
    normalized = image if image.mode in {"RGB", "RGBA"} and "transparency" not in image.info else rgba
    buffer = io.BytesIO()
    normalized.save(buffer, **WEBP_SETTINGS, **metadata)
    data = buffer.getvalue()
    with Image.open(io.BytesIO(data)) as decoded:
        if decoded.format != "WEBP" or getattr(decoded, "n_frames", 1) != 1 or decoded.size != image.size:
            raise ValueError("Encoded WebP format, frame count or dimensions differ")
        decoded.load()
        if decoded.convert("RGBA").tobytes() != rgba.tobytes():
            raise ValueError("Encoded WebP RGBA pixels differ")
        for key in _METADATA:
            if decoded.info.get(key, b"") != metadata.get(key, b""):
                raise ValueError(f"Encoded WebP {key} metadata differs")
    return data


def _write_new(path: Path, data: bytes) -> None:
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Image already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        # Atomic no-replace publication: rename() would overwrite a racing file
        # on POSIX. Linking the completed sibling has the same visibility without
        # that clobber window; unlinking removes only our temporary name.
        os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_webp(path: Path, image: Image.Image) -> None:
    """Publish verified bytes without replacing any existing path or symlink."""
    _write_new(Path(path), encode_webp(image))


def _safe_images_dir(images_dir: Path) -> None:
    for component in (images_dir, *images_dir.parents):
        if component.is_symlink():
            raise ValueError(f"Image directory traverses a symlink: {component}")
    if images_dir.exists() and not images_dir.is_dir():
        raise ValueError(f"Image directory is not a directory: {images_dir}")


def _lossless_webp(data: bytes) -> None:
    """Reject animation and lossy/invalid RIFF carriers, including trailing bytes."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP" or int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise ValueError("Invalid WebP container")
    offset, lossless = 12, False
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValueError("Truncated WebP chunk")
        kind = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "little")
        offset += 8 + size + (size % 2)
        if offset > len(data) or kind in {b"VP8 ", b"ANIM", b"ANMF"}:
            raise ValueError("Expected a static lossless WebP")
        lossless |= kind == b"VP8L"
    if not lossless:
        raise ValueError("Expected a static lossless WebP")


def _ref_bytes(value: dict, images_dir: Path | None) -> bytes:
    ref = ImageRef.model_validate(value)
    uri = str(ref.uri)
    if match := _DATA_URI.fullmatch(uri):
        if match[1] != ref.mimetype:
            raise ValueError("ImageRef MIME and data URI differ")
        try:
            data = base64.b64decode(match[2], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid image data URI base64") from exc
        if base64.b64encode(data).decode("ascii") != match[2]:
            raise ValueError("Noncanonical image data URI base64")
    else:
        match = _LOCAL_URI.fullmatch(uri)
        if images_dir is None or match is None or ref.mimetype != "image/webp":
            raise ValueError(f"Unsafe or unsupported ImageRef URI: {uri[:120]}")
        path = images_dir / f"{match[1]}.webp"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"ImageRef resource is absent or unsafe: {path}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != match[1]:
            raise ValueError(f"ImageRef digest does not match: {path}")
    expected = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}.get(ref.mimetype)
    with Image.open(io.BytesIO(data)) as image:
        if expected is None or image.format != expected:
            raise ValueError("ImageRef MIME and actual image format differ")
        if image.size != (ref.size.width, ref.size.height):
            raise ValueError("ImageRef dimensions differ from decoded image")
        _metadata(image)
        if image.format == "WEBP":
            _lossless_webp(data)
            return data
        return encode_webp(image)


def webp_payload(model: BaseModel, *, images_dir: Path | None = None) -> dict:
    """Export every public native ImageRef to verified embedded/referenced WebP."""
    image_encoding()
    if images_dir is not None:
        images_dir = Path(images_dir)
        _safe_images_dir(images_dir)
    resources: dict[str, bytes] = {}

    def transform(value):
        if isinstance(value, dict):
            if {"uri", "mimetype", "dpi", "size"} <= value.keys():
                data = _ref_bytes(value, images_dir)
                if images_dir is None:
                    uri = "data:image/webp;base64," + base64.b64encode(data).decode("ascii")
                else:
                    filename = hashlib.sha256(data).hexdigest() + ".webp"
                    resources[filename] = data
                    uri = "images/" + filename
                return {**value, "uri": uri, "mimetype": "image/webp"}
            return {key: transform(child) for key, child in value.items()}
        if isinstance(value, list):
            return [transform(child) for child in value]
        return value

    if isinstance(model, DoclingDocument):
        # Validate all supplied refs before get_image can invoke an SDK loader.
        payload = transform(model.export_to_dict())
        prepared = model.model_copy(deep=True)
        for index, picture in enumerate(model.pictures):
            if picture.image is not None:
                continue
            if (not picture.prov or not math.isfinite(picture.prov[0].bbox.width)
                    or picture.prov[0].bbox.width <= 0 or picture.prov[0].bbox.height <= 0):
                raise ValueError(f"{picture.self_ref}: missing or invalid picture crop geometry")
            crop_document = model
            page = model.pages.get(picture.prov[0].page_no)
            if page is not None and page.image is not None and not str(page.image.uri).startswith("data:"):
                # Only digest-bound local refs passed the earlier validation.
                # Hydrate the separate copy, without enabling SDK file access.
                page_ref = payload["pages"][str(picture.prov[0].page_no)]["image"]
                data = resources[Path(page_ref["uri"]).name]
                prepared.pages[picture.prov[0].page_no].image = ImageRef(
                    **{**page_ref, "uri": "data:image/webp;base64," + base64.b64encode(data).decode("ascii")}
                )
                crop_document = prepared
            image = picture.get_image(crop_document)
            if image is None:
                raise ValueError(f"{picture.self_ref}: picture image is unavailable")
            try:
                if page is not None and page.image is not None and page.image.mimetype == "image/webp":
                    # PIL crop copies decoder bookkeeping but loses format.
                    # Its source already passed static-WebP metadata validation.
                    for key in _WEBP_DECODE_INFO:
                        image.info.pop(key, None)
                data = encode_webp(image)
                dpi = round(72 * image.width / picture.prov[0].bbox.width)
                if dpi <= 0:
                    raise ValueError(f"{picture.self_ref}: invalid picture crop DPI")
                prepared.pictures[index].image = ImageRef(
                    uri="data:image/webp;base64," + base64.b64encode(data).decode("ascii"),
                    mimetype="image/webp", dpi=dpi,
                    size=Size(width=image.width, height=image.height),
                )
            finally:
                image.close()
            payload["pictures"][index]["image"] = transform(
                prepared.pictures[index].image.model_dump(mode="json")
            )
    else:
        payload = transform(model.model_dump(mode="json"))
    # Never publish native payloads that the originating native class rejects.
    type(model).model_validate(payload)
    for filename, data in resources.items():
        path = images_dir / filename
        if path.is_symlink():
            raise ValueError(f"Image resource is a symlink: {path}")
        if path.exists():
            if not path.is_file() or path.read_bytes() != data:
                raise ValueError(f"Image resource digest collision: {path}")
        else:
            _write_new(path, data)
    return payload
