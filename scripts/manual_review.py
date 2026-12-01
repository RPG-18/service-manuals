"""Hash-bound translation rules and read-only semantic-review evidence checks.

This is an operational report schema, NOT an alternative Docling document
schema. Native EN/RU remain unchanged. The exact JSON report schema is:

    {
      "kind": "native-translation-review", "schema_version": 1,
      "page_no": <physical PDF page, 1-based integer>,
      "en_sha256": <sha256>, "ru_sha256": <sha256>,
      "translation_sha256": <sha256 of translation.json>,
      "coverage_sha256": <sha256 of coverage.json>,
      "translation_rules_sha256": <sha256 of the RUN rules snapshot>,
      "translator_id": <nonempty stable identity>,
      "reviewer_id": <nonempty stable identity>,
      "method": "independent" | "self",
      "en_to_ru": [<every EN field JSON Pointer exactly once>],
      "ru_to_en": [<every RU field JSON Pointer exactly once>],
      "findings": [{
        "id": <unique nonempty ID>, "pointer": <native field JSON Pointer>,
        "severity": "critical" | "major" | "stylistic",
        "status": "open" | "resolved" | "source_blocked",
        "en_text": <entire current EN field>,
        "ru_text": <entire current RU field>,
        "explanation": <nonempty explanation>,
        "resolution": <nonempty recheck record if resolved; otherwise null>
      }]
    }

Unknown keys, duplicate JSON keys, duplicate pointers and non-finite numbers
are rejected. The two pointer lists assert separate completed review passes;
patch validation independently requires the exact native clone correspondence,
including empty cells and picture children. Findings describe the CURRENT
hash-bound inputs, not unverified quotations from a previous draft. Carried
history is deliberately unsupported: every field must be reviewed anew, and
carry/previous-report keys are rejected rather than silently trusted.

The root manifest binds rules with translation_rules_sha256 and
translation_rules_snapshot (exactly rules/translate-<sha256>.md). Each reviewed
page binds translation_review_path (RUN-relative), translation_review_sha256,
translator_id, reviewer_id, translation_review_method, reviewed_en_sha256,
reviewed_ru_sha256, critical_open and major_open. Both translation_status and
translation_review must be 'verified'. The method is separate from extraction's
review_method. Independent review requires different normalized identities;
self review requires the same identity. IDs are assertions, not authentication.

Only rules_identity and save_rules_snapshot create rule bindings/snapshots;
neither grants review approval or migrates legacy runs. check_rules and
review_errors are read-only and return diagnostics, never semantic approvals.
A valid report proves recorded coverage/integrity, not linguistic correctness.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any

from scripts.manual_glossary import effective_rules


DEFAULT_RULES = Path(__file__).resolve().parents[1] / "translate.md"
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_REPORT_KEYS = {
    "kind", "schema_version", "page_no", "en_sha256", "ru_sha256",
    "translation_sha256", "coverage_sha256", "translation_rules_sha256",
    "translator_id", "reviewer_id", "method", "en_to_ru", "ru_to_en", "findings",
}
_FINDING_KEYS = {
    "id", "pointer", "severity", "status", "en_text", "ru_text",
    "explanation", "resolution",
}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _hash(value: Any) -> bool:
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _relative(run: Path, value: Any) -> Path:
    """Require a canonical RUN-relative path without any symlink component."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise ValueError("Invalid RUN-relative path")
    relative = PurePosixPath(value)
    if (relative.is_absolute() or ".." in relative.parts
            or relative.as_posix() != value or not relative.parts):
        raise ValueError(f"Unsafe or noncanonical RUN-relative path: {value!r}")
    root = Path(run).resolve()
    target = root
    for part in relative.parts:
        target = target / part
        if target.is_symlink():
            raise ValueError(f"Symlink in RUN-relative path: {value!r}")
    if not target.resolve().is_relative_to(root):
        raise ValueError(f"Path escapes RUN: {value!r}")
    return target


def rules_identity(path: Path) -> dict:
    """Bind the exact composite snapshot, including both source files."""
    digest = hashlib.sha256(effective_rules(path)).hexdigest()
    return {"translation_rules_sha256": digest,
            "translation_rules_snapshot": f"rules/translate-{digest}.md"}


def _snapshot_path(run: Path, manifest: dict) -> Path:
    digest = manifest.get("translation_rules_sha256")
    if not _hash(digest):
        raise ValueError("Missing or invalid translation_rules_sha256")
    expected = f"rules/translate-{digest}.md"
    if manifest.get("translation_rules_snapshot") != expected:
        raise ValueError("translation_rules_snapshot must name its exact rules hash")
    return _relative(run, expected)


def save_rules_snapshot(run: Path, rules_path: Path, manifest: dict) -> None:
    """Exclusively create the bound snapshot; an existing one must match exactly.

    Raises ValueError/OSError on unsafe paths, changed rules or damaged existing
    snapshots. Existing bytes are never overwritten, including during resume.
    """
    destination = _snapshot_path(Path(run), manifest)
    data = effective_rules(rules_path)
    digest = hashlib.sha256(data).hexdigest()
    if digest != manifest["translation_rules_sha256"]:
        raise ValueError("Current translation rules differ from the manifest binding")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination = _snapshot_path(Path(run), manifest)
    try:
        with destination.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        # Idempotent resume may verify an existing snapshot, never replace it.
        if _sha256(destination) != digest:
            raise ValueError("Existing translation rules snapshot hash mismatch")
    if _sha256(destination) != digest:
        raise ValueError("Saved translation rules snapshot hash mismatch")


def check_rules(run: Path, manifest: dict, *, current_rules: Path | None = None,
                require: bool = False) -> list[str]:
    """Check immutable snapshot and current rules; unbound legacy raw is allowed.

    Only a known legacy v1 manifest may omit both bindings when require=False.
    Partial bindings, unbound native-manual v2, and unknown schemas fail closed.
    Translation and strict review must pass require=True.
    """
    errors = []
    if not isinstance(manifest, dict):
        return ["Rules: manifest must be an object"]
    version = manifest.get("schema_version")
    legacy = manifest.get("kind") == "bear650-native-manual" and type(version) is int and version == 1
    current = manifest.get("kind") == "native-manual" and type(version) is int and version == 2
    if not (legacy or current):
        return ["Rules: unsupported manifest kind/schema_version"]
    missing = all(manifest.get(key) is None for key in
                  ("translation_rules_sha256", "translation_rules_snapshot"))
    if missing and legacy and not require:
        return []
    try:
        snapshot = _snapshot_path(Path(run), manifest)
        if _sha256(snapshot) != manifest["translation_rules_sha256"]:
            errors.append("Translation rules snapshot hash mismatch")
    except (OSError, ValueError, TypeError) as exc:
        errors.append(f"Translation rules snapshot: {exc}")
    try:
        current_path = DEFAULT_RULES if current_rules is None else Path(current_rules)
        if rules_identity(current_path)["translation_rules_sha256"] != manifest.get("translation_rules_sha256"):
            errors.append("Current translation rules hash differs from RUN binding")
    except (OSError, ValueError, TypeError) as exc:
        errors.append(f"Current translation rules: {exc}")
    return errors


def _identity(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _pointers(value: Any, inventory: dict, direction: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(p, str) for p in value):
        return [f"{direction}: expected a list of native field pointers"]
    errors = []
    if len(value) != len(set(value)):
        errors.append(f"{direction}: duplicate review pointers")
    missing, extra = set(inventory) - set(value), set(value) - set(inventory)
    if missing or extra:
        errors.append(f"{direction}: incomplete review coverage: missing={sorted(missing)}, extra={sorted(extra)}")
    return errors


def _findings(value: Any, en: dict, ru: dict) -> tuple[list[str], dict[str, int], list[str]]:
    errors: list[str] = []
    counts = {"critical_open": 0, "major_open": 0}
    source_questions = []
    if not isinstance(value, list):
        return ["Review findings must be a list"], counts, source_questions
    seen = set()
    for number, finding in enumerate(value):
        prefix = f"Review finding {number}"
        if not isinstance(finding, dict) or set(finding) != _FINDING_KEYS:
            errors.append(f"{prefix}: unexpected finding schema")
            continue
        identifier = finding["id"]
        if not _text(identifier) or identifier in seen:
            errors.append(f"{prefix}: missing or duplicate finding ID")
        else:
            seen.add(identifier)
        pointer = finding["pointer"]
        if not isinstance(pointer, str) or pointer not in en or pointer not in ru:
            errors.append(f"{prefix}: unknown native field pointer")
        else:
            if finding["en_text"] != en[pointer]["source"] or finding["ru_text"] != ru[pointer]["source"]:
                errors.append(f"{prefix}: stale current EN/RU text")
        severity, status = finding["severity"], finding["status"]
        if severity not in ("critical", "major", "stylistic"):
            errors.append(f"{prefix}: invalid severity")
        if status not in ("open", "resolved", "source_blocked"):
            errors.append(f"{prefix}: invalid status")
        if status in ("open", "source_blocked") and severity in ("critical", "major"):
            counts[f"{severity}_open"] += 1
        if status == "source_blocked":
            source_questions.append(f"{prefix}: unresolved source question")
        if not _text(finding["explanation"]):
            errors.append(f"{prefix}: missing explanation")
        if status == "resolved":
            if not _text(finding["resolution"]):
                errors.append(f"{prefix}: resolved finding needs an explicit recheck record")
        elif finding["resolution"] is not None:
            errors.append(f"{prefix}: unresolved finding resolution must be null")
    return errors, counts, source_questions


def review_errors(run: Path, manifest: dict, entry: dict) -> list[str]:
    """Validate current review evidence and all its inputs, without writing files.

    No missing report, stale hash, incomplete pass or unresolved critical/major
    finding can be accepted through a manifest status flag alone. Does not run
    OCR or perform semantic review. All paths are resolved inside RUN.
    """
    # Local imports keep the runner/translation/review dependency graph acyclic.
    from scripts.manual_context import manifest_page_count
    from scripts.manual_translation import fields, load_json, validate_translation

    errors = check_rules(Path(run), manifest, require=True)
    try:
        page_count = manifest_page_count(manifest)
        if not isinstance(entry, dict):
            raise ValueError("Review manifest entry must be an object")
        page_no = entry.get("page_no")
        if type(page_no) is not int or not 1 <= page_no <= page_count:
            raise ValueError("Review physical page is outside the manifest")
        if manifest["pages"].get(str(page_no)) != entry:
            raise ValueError("Review entry differs from current manifest page")
        report_path = _relative(Path(run), entry.get("translation_review_path"))
        digest = entry.get("translation_review_sha256")
        if not _hash(digest) or _sha256(report_path) != digest:
            raise ValueError("Missing or stale translation_review_sha256")
        report = load_json(report_path)
        if not isinstance(report, dict) or set(report) != _REPORT_KEYS:
            raise ValueError("Unexpected translation review schema (carry history is unsupported)")
        if (report["kind"] != "native-translation-review"
                or type(report["schema_version"]) is not int or report["schema_version"] != 1):
            raise ValueError("Unsupported translation review kind/schema_version")
        if load_json(_relative(Path(run), "manifest.json")) != manifest:
            raise ValueError("Review manifest differs from current manifest.json")
        if type(report["page_no"]) is not int or report["page_no"] != page_no:
            errors.append("Translation review physical page mismatch")
        paths = {name: _relative(Path(run), f"pages/page-{page_no:04d}/{name}.json")
                 for name in ("en", "ru", "translation", "coverage")}
        if report_path in paths.values() or report_path == _snapshot_path(Path(run), manifest):
            raise ValueError("Translation review must be a separate report file")
        for name, path in paths.items():
            actual = _sha256(path)
            if not _hash(report[f"{name}_sha256"]) or report[f"{name}_sha256"] != actual:
                errors.append(f"Translation review has stale {name}.json hash")
            if name in ("en", "ru") and entry.get(f"reviewed_{name}_sha256") != actual:
                errors.append(f"Manifest has stale reviewed_{name}_sha256")
        if report["translation_rules_sha256"] != manifest["translation_rules_sha256"]:
            errors.append("Translation review has stale translation rules hash")
        for key in ("translator_id", "reviewer_id"):
            if not _text(report[key]) or not _text(entry.get(key)) or report[key] != entry[key]:
                errors.append(f"Translation review {key} missing or differs from manifest")
        method = report["method"]
        if method not in ("independent", "self") or entry.get("translation_review_method") != method:
            errors.append("Missing or inconsistent translation review method")
        if _text(report["translator_id"]) and _text(report["reviewer_id"]):
            same = _identity(report["translator_id"]) == _identity(report["reviewer_id"])
            if method == "independent" and same:
                errors.append("Independent review cannot use the translator's identity")
            if method == "self" and not same:
                errors.append("Self review must use the translator's identity")
        for key in ("translation_status", "translation_review"):
            if entry.get(key) != "verified":
                errors.append(f"{key} is not verified")
        # This checks the actual patch, coverage metadata, source review, rules,
        # RU native structure and blocked fields, not only hashes of those files.
        errors.extend(f"Translation input: {error}" for error in validate_translation(Path(run), page_no))
        en = fields(load_json(paths["en"]))
        ru = fields(load_json(paths["ru"]))
        if set(en) != set(ru):
            errors.append("Native EN/RU field inventories differ")
        errors.extend(_pointers(report["en_to_ru"], en, "en_to_ru"))
        errors.extend(_pointers(report["ru_to_en"], ru, "ru_to_en"))
        findings_errors, counts, source_questions = _findings(report["findings"], en, ru)
        errors.extend(findings_errors)
        errors.extend(source_questions)
        for key, actual in counts.items():
            if type(entry.get(key)) is not int or entry[key] != actual:
                errors.append(f"Manifest {key} differs from actual review findings ({actual})")
            if actual:
                errors.append(f"Unresolved review {key}: {actual}")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        errors.append(f"Translation review: {type(exc).__name__}: {exc}")
    return errors
