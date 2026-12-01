#!/usr/bin/env python3
"""Convert eight physical manual pages; preserve native JSON and report losses.

Run with the existing environment:
    .venv/bin/python scripts/docling_complex_pages.py --output artifacts/NEW_DIRECTORY
First-call timings include model initialization and possible weight downloads.
No PDF data is sent to an external inference service. Review fields are filled
manually after comparing source renders with the exported JSON and images.
"""

import argparse
import base64
import io
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    OcrMode,
    PdfPipelineOptions,
    RapidOcrOptions,
    TableFormerMode,
    TableStructureOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DoclingDocument, ImageRef

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from scripts.manual_images import image_encoding, webp_payload
SOURCE = Path("manuals/INT Bear 650 Service manual- EURO V,ROW & USA - navigable.pdf")
SAMPLE = {
    30: ["Oil pump", "5 bar", "Oil sump"],
    36: ["Euro V", "USA", "Engine oil", "37.5"],
    37: ["Rear Wheel Drive Chain", "NOTE", "50,000"],
    52: ["ST-30265-A", "ST-30295-A"],
    251: ["4.960 mm", "4.940 mm", "0.010 mm"],
    260: ["CODE-1", "Green", "CODE-4", "Yellow"],
    730: ["LIGHTING SYSTEM"],
    731: ["ABS SYSTEM"],
}
TABLE_PAGES = {36, 37, 52, 251, 260}


def preflight(output: Path) -> Path:
    source = ROOT / SOURCE
    if not source.is_file():
        raise FileNotFoundError(f"Required source PDF not found: {source}")
    with pdfium.PdfDocument(source) as pdf:
        count = len(pdf)
    if count != 757:
        raise ValueError(f"Expected 757 physical pages, found {count}: {source}")
    if any(n < 1 or n > count for n in SAMPLE):
        raise ValueError(f"Sample pages are outside source range 1–{count}")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output must not already exist: {output}")
    return source


def pipeline_options(mode: OcrMode, *, do_ocr: bool = True) -> PdfPipelineOptions:
    return PdfPipelineOptions(
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=4),
        do_ocr=do_ocr,
        ocr_options=RapidOcrOptions(backend="torch", lang=["iso:en"], mode=mode),
        do_table_structure=True,
        table_structure_options=TableStructureOptions(
            mode=TableFormerMode.ACCURATE, do_cell_matching=True
        ),
        generate_page_images=True,
        generate_picture_images=True,
        images_scale=2.0,
    )


def exception_record(exc: Exception) -> dict:
    return {"type": type(exc).__name__, "message": str(exc)}


def provenance_pages(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "prov":
                for prov in child:
                    yield prov["page_no"]
            else:
                yield from provenance_pages(child)
    elif isinstance(value, list):
        for child in value:
            yield from provenance_pages(child)


def check_export(path: Path, page_no: int) -> dict:
    checks = {"json_valid": False, "page_number_valid": None,
              "provenance_valid": None, "page_image_valid": None,
              "all_images_valid": None, "control_strings": None, "structured_table_present": None,
              "errors": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        document = DoclingDocument.model_validate(payload)
        checks["json_valid"] = True
    except Exception as exc:
        checks["errors"].append(exception_record(exc))
        return checks
    checks["page_number_valid"] = (
        list(document.pages) == [page_no]
        and document.pages[page_no].page_no == page_no
    )
    checks["provenance_valid"] = all(n == page_no for n in provenance_pages(payload))
    try:
        image_ref = document.pages[page_no].image
        if image_ref is None:
            raise ValueError("Page image is absent")
        header, encoded = str(image_ref.uri).split(",", 1)
        if header != "data:image/webp;base64" or image_ref.mimetype != "image/webp":
            raise ValueError("Page image is not an embedded WebP image data URI")
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
            image.load()
            checks["page_image_valid"] = (
                image.format == "WEBP" and getattr(image, "n_frames", 1) == 1
                and image.size == (image_ref.size.width, image_ref.size.height)
                and min(image.size) > 0
            )
            checks["page_image_dimensions"] = [image.width, image.height]
    except Exception as exc:
        checks["page_image_valid"] = False
        checks["errors"].append(exception_record(exc))
    def check_images(value):
        if isinstance(value, dict):
            if {"uri", "mimetype", "dpi", "size"} <= value.keys():
                ref = ImageRef.model_validate(value)
                header, encoded = str(ref.uri).split(",", 1)
                if header != "data:image/webp;base64" or ref.mimetype != "image/webp":
                    raise ValueError("Every native image must be embedded WebP")
                with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
                    image.load()
                    if (image.format != "WEBP" or getattr(image, "n_frames", 1) != 1
                            or min(image.size) <= 0
                            or image.size != (ref.size.width, ref.size.height)):
                        raise ValueError("Native image format/dimensions are invalid")
            for child in value.values():
                check_images(child)
        elif isinstance(value, list):
            for child in value:
                check_images(child)

    try:
        check_images(payload)
        checks["all_images_valid"] = True
    except Exception as exc:
        checks["all_images_valid"] = False
        checks["errors"].append(exception_record(exc))
    texts = [item.text for item in document.texts]
    texts.extend(cell.text for table in document.tables for cell in table.data.table_cells)
    normalized = [" ".join(text.split()) for text in texts]
    checks["control_strings"] = {
        needle: any(" ".join(needle.split()) in text for text in normalized)
        for needle in SAMPLE[page_no]
    }
    if page_no in TABLE_PAGES:
        checks["structured_table_present"] = any(
            table.data.table_cells for table in document.tables
        )
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ocr", action=argparse.BooleanOptionalAction, default=True,
                        help="Enable OCR (default); --no-ocr keeps only the PDF text layer")
    args = parser.parse_args()
    try:
        source = preflight(args.output)
        encoding = image_encoding()
    except Exception as exc:
        parser.exit(2, f"Preflight failed: {type(exc).__name__}: {exc}\n")
    profiles = {
        "standard": pipeline_options(OcrMode.PDF_AWARE_LAYOUT_REGIONS, do_ocr=args.ocr),
        "schematic": pipeline_options(OcrMode.FULL_PAGE, do_ocr=args.ocr),
    }
    report = {
        "source": SOURCE.as_posix(),
        "image_encoding": encoding,
        "versions": {name: version(name) for name in ("docling", "docling-core", "rapidocr", "torch")},
        "profiles": {name: options.model_dump(mode="json") for name, options in profiles.items()},
        "pages": [],
    }
    args.output.mkdir(parents=True, exist_ok=False)
    report_path = args.output / "report.json"

    def save_report():
        temporary = args.output / "report.json.tmp"
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(report_path)

    save_report()
    converters = {}
    initialization_errors = {}
    failed = False
    for profile, options in profiles.items():
        try:
            converters[profile] = DocumentConverter(format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=options)
            })
        except Exception as exc:
            initialization_errors[profile] = exception_record(exc)
    for page_no in SAMPLE:
        profile = "schematic" if page_no >= 730 else "standard"
        entry = {"page": page_no, "profile": profile, "status": "exception",
                 "elapsed_seconds": 0.0, "json_file": None, "text_items": None,
                 "tables": None, "pictures": None, "errors": [], "checks": None,
                 "review": None}
        start = time.perf_counter()
        try:
            if profile in initialization_errors:
                entry["errors"].append(initialization_errors[profile])
            else:
                result = converters[profile].convert(
                    source, page_range=(page_no, page_no), raises_on_error=False
                )
                entry["status"] = result.status.value
                entry["errors"] = [error.model_dump(mode="json") for error in result.errors]
                document = result.document
                for key, field in (("text_items", "texts"), ("tables", "tables"), ("pictures", "pictures")):
                    items = getattr(document, field, None)
                    entry[key] = len(items) if items is not None else None
                if entry["status"] in ("success", "partial_success"):
                    filename = f"page-{page_no:04d}.json"
                    payload = webp_payload(document)
                    with (args.output / filename).open("x", encoding="utf-8") as stream:
                        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
                        stream.write("\n")
                    entry["json_file"] = filename
        except Exception as exc:
            entry["status"] = "exception"
            entry["errors"].append(exception_record(exc))
        finally:
            entry["elapsed_seconds"] = time.perf_counter() - start
        if entry["json_file"] is not None:
            try:
                entry["checks"] = check_export(args.output / entry["json_file"], page_no)
            except Exception as exc:
                entry["checks"] = {"errors": [exception_record(exc)]}
            if not all(entry["checks"].get(key) is True for key in (
                "json_valid", "page_number_valid", "provenance_valid", "page_image_valid", "all_images_valid"
            )):
                failed = True
        if entry["status"] != "success":
            failed = True
        report["pages"].append(entry)
        save_report()
        detail = str(args.output / entry["json_file"]) if entry["json_file"] else json.dumps(entry["errors"], ensure_ascii=False)
        print(f"Page {page_no}: {entry['status']} ({entry['elapsed_seconds']:.2f}s) {detail}", flush=True)
    print(f"Report: {report_path}", flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
