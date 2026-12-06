"""Addressed EN→RU patches for reviewed native Docling page documents.

Public verification API: fields(document) -> {JSON Pointer: metadata}, and
validate_translation(run: Path, page_no: int) -> list[str]. Neither mutates the
manifest. Semantic approval belongs to the separately hashed review report.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from docling_core.types.doc import DoclingDocument
from scripts.docling_manual import atomic_json, parse_pages, sha256, validate_document
from scripts.manual_context import manifest_page_count
from scripts.manual_review import check_rules


class TranslationError(ValueError):
    """An unsafe, incomplete, or stale translation operation."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise TranslationError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    def invalid_constant(value: str) -> None:
        raise TranslationError(f"Non-finite JSON constant: {value}")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_pairs,
                      parse_constant=invalid_constant)


def _walk(value: Any, pointer: str = ""):
    yield pointer, value
    if isinstance(value, dict):
        for key, child in value.items():
            escaped = str(key).replace("~", "~0").replace("/", "~1")
            yield from _walk(child, f"{pointer}/{escaped}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{pointer}/{index}")


def _set(payload: dict, pointer: str, value: str) -> None:
    parts = pointer.lstrip("/").split("/")
    target = payload
    for part in parts[:-1]:
        target = target[int(part)] if isinstance(target, list) else target[part]
    target[parts[-1]] = value


def _unsupported(payload: dict, allowed: set[str]) -> list[str]:
    """Fail closed on visible text carriers not in the explicit field contract.

    orig, metadata, URLs, identifiers and list markers are not translation
    targets. Native annotations/chart payloads are not enabled by extraction;
    if present, their visible content requires an explicit reviewed adapter.
    """
    problems = []
    for pointer, value in _walk(payload):
        parts = pointer.split("/")
        if any(part in {"origin", "source", "orig", "meta", "image", "pages", "grid"}
               for part in parts):
            continue
        key = parts[-1]
        if key == "annotations" and value:
            problems.append(pointer)
        elif key in {"text", "description", "caption", "title", "content"}:
            if isinstance(value, str) and value and pointer not in allowed:
                problems.append(pointer)
        elif key == "graph" and value:
            # Legacy key/value graph contains text-bearing cells, outside texts.
            problems.append(pointer)
    return problems


def fields(document: DoclingDocument | dict) -> dict[str, dict]:
    """Return every text/cell field, including empty cells and picture children.

    Values contain source, self_ref, physical pages, provenance and table
    row/header context. Raises TranslationError for unsupported visible text.
    """
    if not isinstance(document, DoclingDocument):
        document = DoclingDocument.model_validate(document)
    payload = document.export_to_dict()
    result = {}
    for i, item in enumerate(payload.get("texts", [])):
        result[f"/texts/{i}/text"] = {
            "source": item["text"], "self_ref": item["self_ref"],
            "page": sorted({p["page_no"] for p in item.get("prov", [])}),
            "provenance": item.get("prov", []), "label": item["label"],
            "parent": item.get("parent"), "context": None,
        }
    for i, table in enumerate(payload.get("tables", [])):
        cells = table["data"]["table_cells"]
        headers = [{"cell": j, "text": cell["text"],
                    "column": [cell["start_col_offset_idx"], cell["end_col_offset_idx"]]}
                   for j, cell in enumerate(cells) if cell.get("column_header")]
        for j, cell in enumerate(cells):
            row = [cell["start_row_offset_idx"], cell["end_row_offset_idx"]]
            result[f"/tables/{i}/data/table_cells/{j}/text"] = {
                "source": cell["text"], "self_ref": table["self_ref"],
                "page": sorted({p["page_no"] for p in table.get("prov", [])}),
                "provenance": table.get("prov", []), "label": "table_cell",
                "ref": cell.get("ref"),
                "context": {"row": row,
                            "column": [cell["start_col_offset_idx"], cell["end_col_offset_idx"]],
                            "headers": headers,
                            "row_cells": [{"cell": k, "text": other["text"]}
                                          for k, other in enumerate(cells)
                                          if other["start_row_offset_idx"] < row[1]
                                          and other["end_row_offset_idx"] > row[0]]},
            }
    unsupported = _unsupported(payload, set(result))
    if unsupported:
        raise TranslationError("Unsupported visible native fields: " + ", ".join(unsupported))
    return result


def _page_dir(run: Path, page_no: int, page_count: int) -> Path:
    if type(page_no) is not int or not 1 <= page_no <= page_count:
        raise TranslationError(f"Physical page must be in 1..{page_count}")
    directory = run / "pages" / f"page-{page_no:04d}"
    if not directory.resolve().is_relative_to(run.resolve()):
        raise TranslationError("Page directory escapes RUN")
    return directory


def _gate(run: Path, page_no: int, *, require_rules: bool = True, manifest: dict | None = None
          ) -> tuple[Path, dict, str, DoclingDocument, dict, str | None]:
    if manifest is None:
        manifest = load_json(run / "manifest.json")
    page_count = manifest_page_count(manifest)
    directory = _page_dir(run, page_no, page_count)
    rules_errors = check_rules(run, manifest, require=require_rules)
    if rules_errors:
        raise TranslationError("; ".join(rules_errors))
    entry = manifest["pages"][str(page_no)]
    digest = sha256(directory / "en.json")
    if entry.get("page_no") != page_no:
        raise TranslationError("Manifest page identity mismatch")
    if entry.get("extraction_review") not in {"verified", "blocked"}:
        raise TranslationError("Extraction review is pending or absent")
    if entry.get("reviewed_en_sha256") != digest:
        raise TranslationError("Extraction review has stale EN hash")
    if not entry.get("review_report_sha256") or sha256(directory / "review.md") != entry["review_report_sha256"]:
        raise TranslationError("Extraction review report is absent or stale")
    if entry.get("review_method") not in {"independent", "self"}:
        raise TranslationError("Extraction review method is not recorded")
    from scripts.manual_en import review_errors as en_review_errors
    binding_errors = en_review_errors(run, manifest, entry, allow_pointer_blocked=True)
    if binding_errors:
        raise TranslationError("; ".join(binding_errors))
    checks = validate_document(directory / "en.json", page_no, run, manifest=manifest)
    if checks["errors"]:
        raise TranslationError("Invalid EN: " + "; ".join(map(str, checks["errors"])))
    document = DoclingDocument.model_validate(load_json(directory / "en.json"))
    inventory = fields(document)
    blocked = entry.get("source_blocked_pointers", {})
    if not isinstance(blocked, dict) or any(p not in inventory or not isinstance(r, str) or not r.strip()
                                            for p, r in blocked.items()):
        raise TranslationError("Invalid source_blocked_pointers")
    if entry["extraction_review"] == "blocked" and not blocked:
        raise TranslationError("Blocked extraction must identify affected pointers")
    if entry["extraction_review"] == "verified" and blocked:
        raise TranslationError("Verified extraction still has blocked pointers")
    return directory, entry, digest, document, inventory, manifest.get("translation_rules_sha256")


def _archive_stale(directory: Path, old_hash: str, new_hash: str) -> None:
    history = directory / "translation-history"
    history.mkdir(exist_ok=True)
    number = 1
    while (history / f"version-{number:04d}").exists():
        number += 1
    destination = history / f"version-{number:04d}"
    destination.mkdir()
    copied = []
    for name in ("translation.json", "coverage.json", "ru.json"):
        source = directory / name
        if source.exists():
            shutil.copy2(source, destination / name)
            copied.append(name)
    atomic_json(destination / "status.json", {
        "status": "stale", "en_sha256": old_hash, "superseded_by_en_sha256": new_hash,
        "files": {name: sha256(destination / name) for name in copied},
    })


def inventory_page(run: Path, page_no: int) -> dict:
    directory, entry, digest, document, items, rules_digest = _gate(run, page_no)
    coverage_path = directory / "coverage.json"
    previous = load_json(coverage_path) if coverage_path.exists() else None
    if previous and previous.get("translation_rules_sha256") != rules_digest:
        raise TranslationError("Existing inventory has stale or missing translation rules hash")
    if previous and previous.get("en_sha256") == digest:
        if {p: {k: v for k, v in m.items() if k not in {"state", "reason", "en_sha256"}}
                for p, m in previous.get("fields", {}).items()} != items:
            raise TranslationError("Existing inventory does not match native EN fields")
        return previous
    old_hashes = set()
    for name in ("coverage.json", "translation.json"):
        path = directory / name
        if path.exists():
            prior = load_json(path)
            old_hashes.add(prior.get("en_sha256"))
    if old_hashes or (directory / "ru.json").exists():
        _archive_stale(directory, ",".join(sorted(str(h) for h in old_hashes)), digest)
    blocked = entry.get("source_blocked_pointers", {})
    coverage = {"page_no": page_no, "en_sha256": digest, "ru_sha256": None,
                "translation_rules_sha256": rules_digest, "status": "inventory", "fields": {
                    pointer: dict(metadata, en_sha256=digest,
                                  state="blocked" if pointer in blocked else "pending",
                                  reason=blocked.get(pointer))
                    for pointer, metadata in items.items()}}
    patch = {"en_sha256": digest, "translation_rules_sha256": rules_digest, "translated": {},
             "unchanged": {p: "исходно пустая" for p, m in items.items()
                           if m["source"] == "" and p not in blocked},
             "blocked": dict(blocked)}
    atomic_json(directory / "translation.json", patch)
    atomic_json(coverage_path, coverage)
    return coverage


# This is an address-level data check, not a semantic translation reviewer.
# Alphabetic compounds (e.g. NON-SPILLABLE) are prose, not automatically codes.
# Unlisted alphabetic identifiers still require semantic review.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_PRESERVED = re.compile(
    r"(?<![\w])(?:Royal Enfield|Bear 650|SHOWA|Loctite|ABS|ECU|ECM|EMS|EVAP|TPS|MAP|LH|RH|"
    r"SAE|API|JASO|DOT|[A-Z]{1,6}-(?=[A-Z0-9-]*\d)[A-Z0-9]+(?:-[A-Z0-9]+)*|"
    r"mm|cm|km|kg|mg|Nm|N·m|N\.m|kPa|MPa|bar|psi|rpm|Hz|kW|mL|ml|litre|°C|°F)(?![\w])")


def _protected_matches(text: str):
    for match in _PRESERVED.finditer(text):
        token = match.group()
        if token == "bar":
            # An ambiguous English noun is not automatically a pressure unit.
            # Protect explicit measurements and unit headers; prose needs review.
            before = text[:match.start()].rstrip()
            after = text[match.end():].lstrip()
            is_unit = (
                (not before and not after)
                or before[-1:].isdigit()
                or (before.endswith("(") and after.startswith(")"))
                or (before.endswith("[") and after.startswith("]"))
            )
            if not is_unit:
                continue
        yield match


def _protected_tokens(text: str) -> list[str]:
    return [match.group() for match in _protected_matches(text)]


_FIG_REF = re.compile(r"\bFig\.\s*(\d+(?:\.\d+)*)\b")
_RU_FIG_REF = re.compile(r"\bРис\.\s*(\d+(?:\.\d+)*)\b")
_BLANK_PLACEHOLDER = re.compile(r"_{3,}")
_ADMONITION_MAP = (
    ("WARNING", "ПРЕДУПРЕЖДЕНИЕ"),
    ("CAUTION", "ВНИМАНИЕ"),
    ("NOTE", "ПРИМЕЧАНИЕ"),
)


def _admonition_pattern(keyword: str) -> str:
    return rf"^[^\S\r\n]*{keyword}[^\S\r\n]*(?=[:：]|\r?$)"


def data_findings(source: str, translated: str, pointer: str) -> list[str]:
    errors = []
    if _NUMBER.findall(source) != _NUMBER.findall(translated):
        errors.append(f"{pointer}: numeric spelling/order changed")
    if _protected_tokens(source) != _protected_tokens(translated):
        errors.append(f"{pointer}: protected unit/code/identifier changed")
    fig_refs = _FIG_REF.findall(source)
    if fig_refs and fig_refs != _RU_FIG_REF.findall(translated):
        errors.append(f"{pointer}: figure reference Fig.->Рис. changed or missing")
    if len(_BLANK_PLACEHOLDER.findall(source)) != len(_BLANK_PLACEHOLDER.findall(translated)):
        errors.append(f"{pointer}: blank placeholder (___) count changed")
    # A category is a standalone line or a line label, not a word in prose.
    flags = re.IGNORECASE | re.MULTILINE
    for en_kw, ru_kw in _ADMONITION_MAP:
        en_count = len(re.findall(_admonition_pattern(en_kw), source, flags))
        ru_count = len(re.findall(_admonition_pattern(ru_kw), translated, flags))
        if en_count != ru_count:
            errors.append(f"{pointer}: admonition category {en_kw}->{ru_kw} missing or changed")
    return errors


def _validate_patch(patch: dict, digest: str, rules_digest: str | None, items: dict, source_blocked: dict) -> None:
    expected_keys = {"en_sha256", "translated", "unchanged", "blocked"}
    if rules_digest is not None:
        expected_keys.add("translation_rules_sha256")
    if not isinstance(patch, dict) or set(patch) != expected_keys:
        raise TranslationError("Patch must contain exactly " + ", ".join(sorted(expected_keys)))
    if patch.get("translation_rules_sha256") != rules_digest:
        raise TranslationError("Patch has stale translation rules hash")
    if patch["en_sha256"] != digest:
        raise TranslationError("Patch has stale EN hash")
    seen = set()
    for group in ("translated", "unchanged", "blocked"):
        values = patch[group]
        if not isinstance(values, dict):
            raise TranslationError(f"Patch {group} must be an object")
        overlap = seen.intersection(values)
        allowed = set(source_blocked).intersection(patch["translated"]) if group == "blocked" else set()
        if overlap - allowed:
            raise TranslationError(f"Pointers in multiple groups: {sorted(overlap - allowed)}")
        for pointer, value in values.items():
            if not isinstance(value, str) or not value.strip():
                raise TranslationError(f"{pointer}: {group} requires nonempty text/reason")
        seen.update(values)
    if seen != set(items):
        raise TranslationError(f"Incomplete coverage: missing={sorted(set(items)-seen)}, extra={sorted(seen-set(items))}")
    for pointer in source_blocked:
        if pointer not in patch["blocked"]:
            raise TranslationError(f"{pointer}: source block cannot be cleared by apply")
    for pointer, value in patch["translated"].items():
        source = items[pointer]["source"]
        if not source:
            raise TranslationError(f"{pointer}: originally empty field must remain unchanged")
        errors = data_findings(source, value, pointer)
        if errors:
            raise TranslationError("; ".join(errors))


def _rich_errors(document: DoclingDocument) -> list[str]:
    """Compare redundant rich-cell text with the native referenced serializer.

    Single text refs compare directly; compound refs use Docling's own rich
    cell rendering. No parent relationship or separator is invented here.
    """
    errors = []
    serializer = None
    for i, table in enumerate(document.tables):
        for j, cell in enumerate(table.data.table_cells):
            if not hasattr(cell, "ref"):
                continue
            target = cell.ref.resolve(document)
            if hasattr(target, "text"):
                expected = target.text
            else:
                if serializer is None:
                    from docling_core.transforms.serializer.markdown import MarkdownDocSerializer
                    serializer = MarkdownDocSerializer(doc=document)
                expected = serializer.serialize(item=target).text
            if cell.text != expected:
                errors.append(f"/tables/{i}/data/table_cells/{j}/text: disagrees with rich reference {cell.ref.cref}")
    return errors


def _translated(document: DoclingDocument, patch: dict) -> DoclingDocument:
    result = document.model_copy(deep=True)
    for pointer, text in patch["translated"].items():
        parts = pointer.split("/")
        if parts[1] == "texts":
            result.texts[int(parts[2])].text = text
        else:
            result.tables[int(parts[2])].data.table_cells[int(parts[5])].text = text
    errors = _rich_errors(result)
    if errors:
        raise TranslationError("; ".join(errors))
    # Revalidate and regenerate computed grid; no image re-export is performed.
    return DoclingDocument.model_validate(result.export_to_dict())


def _structure(payload: dict, pointers: set[str]) -> dict:
    result = copy.deepcopy(payload)
    for pointer in pointers:
        _set(result, pointer, "")
    for table in result.get("tables", []):
        table["data"].pop("grid", None)  # native computed projection of cells
    return result


def _field_state(patch: dict, pointer: str) -> tuple[str, str | None]:
    if pointer in patch["blocked"]:
        state = "translated_blocked" if pointer in patch["translated"] else "blocked"
        return state, patch["blocked"][pointer]
    if pointer in patch["translated"]:
        return "translated", None
    return "unchanged", patch["unchanged"][pointer]


def _translated_payload(document: DoclingDocument, patch: dict, items: dict) -> dict:
    ru_payload = _translated(document, patch).export_to_dict()
    pointers = set(items)
    if _structure(document.export_to_dict(), pointers) != _structure(ru_payload, pointers):
        raise TranslationError("Native clone changed protected structure")
    return ru_payload


def _prepare_apply(run: Path, page_no: int, patch_path: Path) -> tuple[Path, Path, dict, str, str | None, dict, dict]:
    directory, entry, digest, document, items, rules_digest = _gate(run, page_no)
    patch = load_json(patch_path)
    _validate_patch(patch, digest, rules_digest, items, entry.get("source_blocked_pointers", {}))
    coverage_path = directory / "coverage.json"
    if not coverage_path.exists():
        raise TranslationError("Run inventory for the current reviewed EN before apply")
    inventory = load_json(coverage_path)
    if inventory.get("en_sha256") != digest:
        raise TranslationError("Run inventory for the current reviewed EN before apply")
    if inventory.get("translation_rules_sha256") != rules_digest:
        raise TranslationError("Inventory has stale or missing translation rules hash")
    ru_payload = _translated_payload(document, patch, items)
    return directory, coverage_path, patch, digest, rules_digest, items, ru_payload


def _commit_apply(
    page_no: int,
    directory: Path,
    coverage_path: Path,
    patch: dict,
    digest: str,
    rules_digest: str | None,
    items: dict,
    ru_payload: dict,
) -> dict:
    # All patch/schema/preservation checks finish before replacing existing RU.
    atomic_json(directory / "ru.json", ru_payload)
    coverage = {"page_no": page_no, "en_sha256": digest, "translation_rules_sha256": rules_digest,
                "ru_sha256": sha256(directory / "ru.json"),
                "status": "blocked" if patch["blocked"] else "draft", "fields": {}}
    for pointer, metadata in items.items():
        state, reason = _field_state(patch, pointer)
        coverage["fields"][pointer] = dict(metadata, en_sha256=digest, state=state, reason=reason)
    atomic_json(directory / "translation.json", patch)
    atomic_json(coverage_path, coverage)
    return coverage


def apply_patch(run: Path, page_no: int, patch_path: Path) -> dict:
    prepared = _prepare_apply(run, page_no, patch_path)
    return _commit_apply(page_no, *prepared)


def apply_batch(run: Path, patch_dir: Path, pages: list[int]) -> list[dict]:
    if not patch_dir.is_dir():
        raise TranslationError(f"Patch directory does not exist: {patch_dir}")
    patch_dir_resolved = patch_dir.resolve()
    prepared = []
    for page_no in pages:
        patch_path = patch_dir / f"page-{page_no:04d}" / "translation.json"
        if patch_path.is_symlink() or patch_path.parent.is_symlink():
            raise TranslationError(f"Symlink patch path is not allowed: {patch_path}")
        if not patch_path.exists() or not patch_path.is_file():
            raise TranslationError(f"Missing batch patch file: {patch_path}")
        if not patch_path.resolve().is_relative_to(patch_dir_resolved):
            raise TranslationError(f"Patch path escapes patch directory: {patch_path}")
        prepared.append((page_no, _prepare_apply(run, page_no, patch_path)))
    applied = []
    for page_no, state in prepared:
        coverage = _commit_apply(page_no, *state)
        applied.append({"page_no": page_no, "status": coverage["status"], "fields": len(coverage["fields"])})
    return applied


def validate_translation(run: Path, page_no: int) -> list[str]:
    """Read-only structural/completeness validation; never approves semantics.

    Returns errors, including any pending/blocked field or stale EN/RU hash.
    The runner separately verifies manifest translation review hashes/status.
    """
    errors = []
    try:
        directory, entry, digest, document, items, rules_digest = _gate(Path(run), page_no, require_rules=False)
        patch = load_json(directory / "translation.json")
        _validate_patch(patch, digest, rules_digest, items, entry.get("source_blocked_pointers", {}))
        coverage = load_json(directory / "coverage.json")
        if coverage.get("page_no") != page_no or coverage.get("en_sha256") != digest:
            errors.append("Coverage page or EN hash is stale")
        if coverage.get("translation_rules_sha256") != rules_digest:
            errors.append("Coverage translation rules hash is stale or missing")
        if coverage.get("ru_sha256") != sha256(directory / "ru.json"):
            errors.append("Coverage RU hash is stale")
        ru_checks = validate_document(directory / "ru.json", page_no, Path(run))
        errors.extend(map(str, ru_checks["errors"]))
        ru_payload = load_json(directory / "ru.json")
        ru = DoclingDocument.model_validate(ru_payload)
        expected = _translated(document, patch)
        expected_payload = expected.export_to_dict()
        if expected_payload != ru.export_to_dict():
            errors.append("RU differs from allowed complete patch (text or protected structure)")
        for index, table in enumerate(ru_payload.get("tables", [])):
            if table["data"].get("grid") != expected_payload["tables"][index]["data"].get("grid"):
                errors.append(f"/tables/{index}/data/grid: stale computed grid")
        if set(coverage.get("fields", {})) != set(items):
            errors.append("Coverage inventory is incomplete")
        for pointer, metadata in items.items():
            state, reason = _field_state(patch, pointer)
            expected_metadata = dict(metadata, en_sha256=digest, state=state, reason=reason)
            if coverage.get("fields", {}).get(pointer) != expected_metadata:
                errors.append(f"{pointer}: coverage metadata/state is stale")
            if pointer in patch["blocked"]:
                errors.append(f"{pointer}: blocked: {patch['blocked'][pointer]}")
        if coverage.get("status") != ("blocked" if patch["blocked"] else "draft"):
            errors.append("Coverage status is inconsistent")
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError) as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inventory = commands.add_parser("inventory")
    inventory.add_argument("--run", type=Path, required=True)
    inventory.add_argument("--pages", required=True)
    apply = commands.add_parser("apply")
    apply.add_argument("--run", type=Path, required=True)
    apply.add_argument("--page", type=int, required=True)
    apply.add_argument("--patch", type=Path, required=True)
    apply_batch_parser = commands.add_parser("apply-batch")
    apply_batch_parser.add_argument("--run", type=Path, required=True)
    apply_batch_parser.add_argument("--dir", type=Path, required=True)
    apply_batch_parser.add_argument("--pages", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "inventory":
            manifest = load_json(args.run / "manifest.json")
            pages = parse_pages(args.pages, manifest_page_count(manifest))
            # Preflight the whole requested range before writing inventories.
            for page_no in pages:
                _gate(args.run, page_no)
            for page_no in pages:
                result = inventory_page(args.run, page_no)
                print(json.dumps({"page_no": page_no, "fields": len(result["fields"]),
                                  "status": result["status"]}, ensure_ascii=False))
        elif args.command == "apply":
            result = apply_patch(args.run, args.page, args.patch)
            print(json.dumps({"page_no": args.page, "status": result["status"],
                              "fields": len(result["fields"])}, ensure_ascii=False))
        else:
            manifest = load_json(args.run / "manifest.json")
            pages = parse_pages(args.pages, manifest_page_count(manifest))
            applied = apply_batch(args.run, args.dir, pages)
            print(json.dumps({"run": str(args.run), "applied": applied}, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
