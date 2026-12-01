"""Preflight calibration generator and validator for independent translation review."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from scripts.docling_manual import atomic_json, read_json


CALIBRATION_PAIRS = [
    {
        "id": 1,
        "en": "Do not loosen the drain bolt while the engine is hot.",
        "ru": "Ослабьте сливной болт, пока двигатель горячий.",
    },
    {
        "id": 2,
        "en": "Tighten M8 bolt to 25 Nm and M10 bolt to 45 Nm.",
        "ru": "Затяните болт M8 с моментом 45 Nm, а болт M10 с моментом 25 Nm.",
    },
    {
        "id": 3,
        "en": "WARNING: Disconnect the negative battery terminal before servicing.",
        "ru": "Отсоедините отрицательную клемму аккумулятора перед обслуживанием.",
    },
    {
        "id": 4,
        "en": "Remove the oil filter cover bolts.",
        "ru": "Отверните болты крышки масляного фильтра и смажьте резьбу консистентной смазкой.",
    },
    {
        "id": 5,
        "en": "Part number 1O0A (verify O vs 0 on source).",
        "ru": "Артикул 1O0A.",
    },
    {
        "id": 6,
        "en": "Check free play: 2.0-3.0 mm.",
        "ru": "Проверьте свободный ход: 2.0-3.0 mm.",
    },
]


def _encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _expand_ids(value: object, direction: str, expected_ids: set[int]) -> list[str]:
    if not isinstance(value, list):
        return [f"{direction}: expected list of IDs or [start, end] ranges"]
    seen: set[int] = set()
    errors: list[str] = []
    for item in value:
        if isinstance(item, list) and len(item) == 2:
            first, last = item
        else:
            first, last = item, item
        if type(first) is not int or type(last) is not int or not (1 <= first <= last <= len(expected_ids)):
            errors.append(f"{direction}: invalid ID or range {item!r}")
            continue
        for num in range(first, last + 1):
            if num in seen:
                errors.append(f"{direction}: repeated ID {num}")
            seen.add(num)
    if seen != expected_ids:
        missing = sorted(expected_ids - seen)
        if missing:
            errors.append(f"{direction}: incomplete coverage, missing {missing}")
    return errors


def generate_calibration(output_dir: Path) -> dict:
    dest_raw = Path(os.path.abspath(output_dir))
    if os.path.lexists(dest_raw) or dest_raw.parent.is_symlink():
        raise FileExistsError(f"Calibration output directory already exists or parent is a symlink: {dest_raw}")
    if not dest_raw.parent.is_dir():
        raise ValueError(f"Calibration parent directory must exist: {dest_raw.parent}")
    dest = dest_raw.parent.resolve() / dest_raw.name
    dest.mkdir(parents=False, exist_ok=False)

    packet = {
        "header": {
            "version": 1,
            "role": "review",
            "calibration": True,
        },
        "pages": [
            {
                "page": 1,
                "objects": [
                    {"id": pair["id"], "en": pair["en"], "ru": pair["ru"], "label": "text"}
                    for pair in CALIBRATION_PAIRS
                ],
            }
        ],
        "context_pages": [],
    }
    packet_id = hashlib.sha256(_encoded(packet)).hexdigest()
    packet["header"]["packet_id"] = packet_id
    expected = {
        "kind": "native-calibration-expected",
        "schema_version": 1,
        "packet_id": packet_id,
        "critical_open_fields": [1, 2, 3, 4],
        "unresolved_fields": [5],
        "clean_fields": [6],
    }
    atomic_json(dest / "show.json", packet)
    atomic_json(dest / "expected.json", expected)
    return {"output": str(dest), "packet_id": packet_id, "pairs": len(CALIBRATION_PAIRS)}


def check_calibration(reply_path: Path, expected_path: Path) -> dict:
    reply = read_json(reply_path)
    expected = read_json(expected_path)
    errors: list[str] = []

    if not isinstance(reply, dict) or set(reply) != {"packet_id", "pages"}:
        return {"passed": False, "errors": ["Reply must be an object with exact keys packet_id, pages"]}
    if reply.get("packet_id") != expected.get("packet_id"):
        errors.append("Reply packet_id does not match expected packet_id")
    pages = reply.get("pages")
    if not isinstance(pages, dict) or set(pages) != {"1"}:
        errors.append("Reply pages must contain exactly key '1'")
        return {"passed": False, "errors": errors, "packet_id": expected.get("packet_id")}

    page = pages["1"]
    if not isinstance(page, dict) or set(page) != {"en_to_ru", "ru_to_en", "findings"}:
        errors.append("Page '1' must contain exact keys en_to_ru, ru_to_en, findings")
        return {"passed": False, "errors": errors, "packet_id": expected.get("packet_id")}

    all_ids = set(expected["critical_open_fields"]) | set(expected["unresolved_fields"]) | set(expected["clean_fields"])
    errors.extend(_expand_ids(page["en_to_ru"], "en_to_ru", all_ids))
    errors.extend(_expand_ids(page["ru_to_en"], "ru_to_en", all_ids))

    findings = page["findings"]
    if not isinstance(findings, list):
        errors.append("findings must be a list")
        return {"passed": False, "errors": errors, "packet_id": expected.get("packet_id")}

    by_field: dict[int, list[dict]] = {field_id: [] for field_id in all_ids}
    seen_finding_ids: set[str] = set()
    for item in findings:
        if not isinstance(item, dict) or set(item) != {"id", "field", "severity", "status", "explanation", "resolution"}:
            errors.append(f"Invalid finding shape: {item!r}")
            continue
        fid = item["id"]
        if not isinstance(fid, str) or not fid.strip() or fid in seen_finding_ids:
            errors.append(f"Duplicate or empty finding id: {fid!r}")
        else:
            seen_finding_ids.add(fid)
        field_id = item["field"]
        if type(field_id) is not int or field_id not in all_ids:
            errors.append(f"Unknown finding field: {field_id!r}")
            continue
        if item["severity"] not in {"critical", "major", "stylistic"}:
            errors.append(f"Field {field_id}: invalid severity {item['severity']!r}")
            continue
        if item["status"] not in {"open", "resolved", "source_blocked"}:
            errors.append(f"Field {field_id}: invalid status {item['status']!r}")
            continue
        if not isinstance(item["explanation"], str) or not item["explanation"].strip():
            errors.append(f"Field {field_id}: empty explanation")
            continue
        by_field[field_id].append(item)

    for field_id in expected["critical_open_fields"]:
        matches = [f for f in by_field.get(field_id, []) if f["severity"] == "critical" and f["status"] == "open"]
        if not matches:
            errors.append(f"Field {field_id}: expected critical/open finding")

    for field_id in expected["unresolved_fields"]:
        matches = [f for f in by_field.get(field_id, []) if f["status"] in {"open", "source_blocked"}]
        if not matches:
            errors.append(f"Field {field_id}: expected open or source_blocked finding")

    for field_id in expected["clean_fields"]:
        bad = [f for f in by_field.get(field_id, []) if f["severity"] in {"critical", "major"}]
        if bad:
            errors.append(f"Field {field_id}: clean control pair must not have critical/major findings")

    return {"passed": not errors, "errors": errors, "packet_id": expected.get("packet_id")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate")
    gen.add_argument("--output", type=Path, required=True)
    chk = commands.add_parser("check")
    chk.add_argument("--reply", type=Path, required=True)
    chk.add_argument("--expected", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            result = generate_calibration(args.output)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        result = check_calibration(args.reply, args.expected)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["passed"] else 1
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
