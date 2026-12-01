"""Source identity and complete page inventories for native manual RUNs.

Version 2 is source-neutral. Version 1 is the historical, pinned Bear 650
format; reading it never migrates its manifest or invents missing evidence.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_KIND = "native-manual"
MANIFEST_VERSION = 2
LEGACY_KIND = "bear650-native-manual"
LEGACY_PAGE_COUNT = 757
LEGACY_SOURCE_SHA256 = "299112315ec37163cb1bb9e4dd6589b49058b82ead16438554326c26dd02f914"
LEGACY_SOURCE_SIZE = 527231540


def manifest_page_count(manifest: dict) -> int:
    """Reject partial/unknown inventories before indexing any page or writing."""
    if not isinstance(manifest, dict):
        raise ValueError("Manifest must be an object")
    identity = (manifest.get("kind"), manifest.get("schema_version"))
    if identity not in ((MANIFEST_KIND, MANIFEST_VERSION), (LEGACY_KIND, 1)):
        raise ValueError("Not a supported native-manual manifest")
    count = manifest.get("page_count")
    if type(count) is not int or count < 1:
        raise ValueError("Manifest page_count must be a positive integer")
    if identity == (LEGACY_KIND, 1):
        if count != LEGACY_PAGE_COUNT or manifest.get("source_sha256") != LEGACY_SOURCE_SHA256:
            raise ValueError("Legacy Bear 650 source identity mismatch")
    elif type(manifest.get("source_size")) is not int or manifest["source_size"] < 1:
        raise ValueError("Manifest source_size must be a positive integer")
    source = manifest.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Manifest source path is missing")
    digest = manifest.get("source_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Manifest source SHA-256 is invalid")
    target = manifest.get("target_pages")
    if (not isinstance(target, list) or any(type(n) is not int for n in target)
            or target != list(range(1, count + 1))):
        raise ValueError(f"Manifest must retain the complete physical range 1..{count}")
    pages = manifest.get("pages")
    if not isinstance(pages, dict) or set(pages) != {str(n) for n in target}:
        raise ValueError("Manifest must contain every physical page, including pending pages")
    for key, entry in pages.items():
        if not isinstance(entry, dict) or type(entry.get("page_no")) is not int or entry["page_no"] != int(key):
            raise ValueError(f"Manifest page identity mismatch: {key}")
    return count


def source_identity(path: Path) -> dict:
    """Inspect only PDF identity/page count; no OCR, writes or model loading."""
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Source is not a regular PDF file: {path}")
    with pdfium.PdfDocument(path) as pdf:
        count = len(pdf)
    if count < 1:
        raise ValueError("Source PDF has no pages")
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {"source": str(path), "source_sha256": digest,
            "source_size": path.stat().st_size, "page_count": count}


def manifest_source(manifest: dict, supplied: Path | None = None) -> Path:
    """Resolve a manifest's source without substituting a different PDF."""
    manifest_page_count(manifest)
    recorded = Path(manifest["source"])
    if not recorded.is_absolute():
        recorded = ROOT / recorded
    recorded = recorded.resolve()
    if supplied is not None and Path(supplied).resolve() != recorded:
        raise ValueError("Requested source path differs from RUN source")
    return recorded


def check_source(manifest: dict, supplied: Path | None = None) -> Path:
    source = manifest_source(manifest, supplied)
    actual = source_identity(source)
    expected_size = (LEGACY_SOURCE_SIZE if manifest["kind"] == LEGACY_KIND
                     else manifest["source_size"])
    for name, expected in (("source_sha256", manifest["source_sha256"]),
                           ("source_size", expected_size), ("page_count", manifest["page_count"])):
        if actual[name] != expected:
            raise ValueError(f"Original PDF identity mismatch: {name}")
    return source
