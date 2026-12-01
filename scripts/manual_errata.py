"""Apply reviewed, edition-bound errata to a NEW native EN/RU derivative.

The reference is an explicit application allowlist, not a spelling dictionary.
Original RUN files, images, source blocks and numeric data are never rewritten.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docling_core.types.doc import DoclingDocument
from scripts.docling_manual import atomic_json, sha256, validate_document, _image_bytes, _walk
from scripts.manual_translation import (
    load_json, fields, data_findings, _structure, _translated,
)

ALLOWED = {"user_approved_editorial", "context_supported_editorial",
           "manufacturer_correction", "source_verified"}


def prepare(reference_path: Path):
    reference = load_json(reference_path)
    if reference.get("kind") != "manual-errata-application-v1":
        raise ValueError("Not an addressed errata application reference")
    source_run = (ROOT / reference["source_run"]).resolve()
    manifest_path = source_run / "manifest.json"
    manifest = load_json(manifest_path)
    if sha256(manifest_path) != reference["manifest_sha256"]:
        raise ValueError("Stale source RUN manifest")
    if manifest["source_sha256"] != reference["source_pdf_sha256"]:
        raise ValueError("Reference belongs to another manual edition")
    if not reference["corrections"]:
        raise ValueError("Empty correction allowlist")
    grouped = defaultdict(list)
    seen, ids = set(), set()
    for item in reference["corrections"]:
        key = (item["physical_page"], item["pointer"])
        if key in seen or item["id"] in ids:
            raise ValueError("Duplicate correction address or ID")
        seen.add(key)
        ids.add(item["id"])
        if item["status"] not in ALLOWED or not item["evidence"] or not item["note"]:
            raise ValueError(f"Unapproved or undocumented correction: {item['id']}")
        grouped[item["physical_page"]].append(item)
    if set(reference["pages"]) != {str(n) for n in grouped}:
        raise ValueError("Page hashes do not exactly cover the corrections")
    inputs = {str(manifest_path): sha256(manifest_path),
              str(reference_path.resolve()): sha256(reference_path)}
    for relative, expected in reference["catalogs"].items():
        path = ROOT / relative
        digest = sha256(path)
        if digest != expected:
            raise ValueError(f"Stale errata catalog or evidence: {relative}")
        inputs[str(path.resolve())] = digest
    prepared = {}
    images = {}
    for n, corrections in grouped.items():
        directory = source_run / f"pages/page-{n:04d}"
        updated = {}
        for language in ("en", "ru"):
            path = directory / f"{language}.json"
            digest = sha256(path)
            if digest != reference["pages"][str(n)][f"{language}_sha256"]:
                raise ValueError(f"Stale {language.upper()} page {n}")
            inputs[str(path)] = digest
            checks = validate_document(path, n, source_run)
            if checks["errors"]:
                raise ValueError(f"Invalid source {path}: {checks['errors']}")
            document = DoclingDocument.model_validate(load_json(path))
            inventory = fields(document)
            replacements = {}
            for item in corrections:
                pointer = item["pointer"]
                if pointer not in inventory or inventory[pointer]["source"] != item[f"{language}_before"]:
                    raise ValueError(f"Source text mismatch: {item['id']} {language}")
                after = item[f"{language}_after"]
                if not isinstance(after, str) or not after.strip():
                    raise ValueError("Correction must contain nonempty text")
                findings = data_findings(item[f"{language}_before"], after, pointer)
                if findings:
                    raise ValueError(f"Protected data change: {findings}")
                replacements[pointer] = after
            result = _translated(document, {"translated": replacements})
            before, after = document.export_to_dict(), result.export_to_dict()
            if _structure(before, set(replacements)) != _structure(after, set(replacements)):
                raise ValueError("Correction changed native structure or unrelated fields")
            updated[language] = after
            for _, value in _walk(before):
                if isinstance(value, dict) and {"mimetype", "uri", "size"} <= value.keys():
                    image = _image_bytes(str(value["uri"]), path, source_run)
                    if isinstance(image, Path):
                        images[image.relative_to(source_run)] = sha256(image)
        for item in corrections:
            findings = data_findings(item["en_after"], item["ru_after"], item["pointer"])
            if findings:
                raise ValueError(f"Translated protected data change: {findings}")
        prepared[n] = updated
    source_pdf = ROOT / manifest["source"]
    if sha256(source_pdf) != reference["source_pdf_sha256"]:
        raise ValueError("Source PDF digest mismatch")
    return reference, source_run, manifest, inputs, prepared, images


def apply(reference_path: Path, output: Path):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output must be absent: {output}")
    reference, source_run, original_manifest, inputs, prepared, images = prepare(reference_path)
    if output.resolve().is_relative_to(source_run):
        raise ValueError("Derivative must not be created inside the original RUN")
    output.mkdir(parents=True)
    manifest = {
        "kind": "manual-errata-derivative-v1",
        "source_run": str(source_run.relative_to(ROOT)),
        "source": original_manifest["source"],
        "source_sha256": reference["source_pdf_sha256"],
        "reference": str(reference_path.resolve().relative_to(ROOT)),
        "reference_sha256": sha256(reference_path),
        "target_pages": sorted(prepared),
        "source_blocks_resolved": 0,
        "source_blocks": {str(n): original_manifest["pages"][str(n)].get("source_blocked_pointers", {})
                          for n in prepared},
        "corrections": reference["corrections"],
        "inputs": inputs,
        "images": {str(p): digest for p, digest in images.items()},
        "outputs": {},
        "scope": "Selected native pages; not a complete replacement RUN. No new extraction or image encoding.",
    }
    if "image_encoding" in original_manifest:
        manifest["image_encoding"] = original_manifest["image_encoding"]
    atomic_json(output / "manifest.json", manifest)
    for relative in images:
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_run / relative, destination)
    checks = {}
    for n, documents in prepared.items():
        directory = output / f"pages/page-{n:04d}"
        directory.mkdir(parents=True, exist_ok=True)
        checks[str(n)] = {}
        for language, payload in documents.items():
            path = directory / f"{language}.json"
            atomic_json(path, payload)
            check = validate_document(path, n, output)
            checks[str(n)][language] = check
            if check["errors"]:
                raise ValueError(f"Invalid derivative {path}: {check['errors']}")
            manifest["outputs"][str(path.relative_to(output))] = sha256(path)
    for path, digest in inputs.items():
        if sha256(Path(path)) != digest:
            raise ValueError(f"Input changed during application: {path}")
    for relative, digest in images.items():
        if sha256(source_run / relative) != digest or sha256(output / relative) != digest:
            raise ValueError(f"Image bytes changed: {relative}")
    manifest["verification"] = {
        "integrity": "passed", "native_checks": checks,
        "translation_review": "requires semantic review of the exact output hashes",
        "images_byte_identical": len(images), "input_files_unchanged": len(inputs),
    }
    atomic_json(output / "manifest.json", manifest)
    lines = ["# Применённые редакторские исправления", "",
             "Это отдельная производная EN/RU; PDF, исходный RUN и raw не изменены.",
             "Исходные блокировки сохранены. Лексическое исправление не подтверждает спорные технические данные.",
             "Хеши входов, выходов, изображений и результаты native-проверок: [manifest.json](manifest.json).", ""]
    for item in reference["corrections"]:
        lines.extend([f"## {item['id']} — физическая страница {item['physical_page']}", "",
                      f"Адрес: `{item['pointer']}`. Статус: `{item['status']}`.", "",
                      f"EN до: {item['en_before']}", "", f"EN после: {item['en_after']}", "",
                      f"RU до: {item['ru_before']}", "", f"RU после: {item['ru_after']}", "",
                      item["note"], "", "Основания: " + "; ".join(item["evidence"]), ""])
    (output / "corrections.md").write_text("\n".join(lines), encoding="utf-8")
    return {"output": str(output), "pages": len(prepared),
            "corrections": len(reference["corrections"]), "integrity": "passed",
            "source_blocks_resolved": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(apply(args.reference, args.output))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Errata application refused: {exc}\n")


if __name__ == "__main__":
    main()
