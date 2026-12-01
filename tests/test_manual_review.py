"""Isolated operational-review contracts; no OCR, network or semantic approval.

Synthetic native files exercise the public review consumer and translation
helper together. Review records are fixtures, not claims of actual review.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from docling_core.types.doc import (
    BoundingBox, DocItemLabel, DoclingDocument, ImageRef, ProvenanceItem,
    Size, TableCell, TableData,
)

from scripts import manual_review
from scripts.manual_review import check_rules, review_errors, rules_identity, save_rules_snapshot
from scripts.manual_translation import apply_patch, fields, inventory_page
from tests.test_manual_glossary import BEGIN, END, LINK, TABLE, term, write_rules


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def native_fixture() -> DoclingDocument:
    document = DoclingDocument(name="Synthetic review contract")
    image = ImageRef.from_pil(Image.new("RGB", (20, 20), "white"), dpi=72)
    document.add_page(page_no=1, size=Size(width=20, height=20), image=image)

    def provenance(text=""):
        return ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=18, r=19, b=2),
                              charspan=(0, len(text)))

    document.add_text(label=DocItemLabel.TEXT, text="Bearing", prov=provenance("Bearing"))
    picture = document.add_picture(image=image, prov=provenance())
    document.add_text(label=DocItemLabel.TEXT, text="Do not reuse.",
                      prov=provenance("Do not reuse."), parent=picture)
    table = document.add_table(data=TableData(num_rows=1, num_cols=2, table_cells=[
        TableCell(text="4.960 mm", start_row_offset_idx=0, end_row_offset_idx=1,
                  start_col_offset_idx=0, end_col_offset_idx=1),
        TableCell(text="", start_row_offset_idx=0, end_row_offset_idx=1,
                  start_col_offset_idx=1, end_col_offset_idx=2),
    ]), prov=provenance(), parent=picture)
    # Both a text and a table under a picture must participate in both passes.
    assert table.parent.cref == picture.self_ref
    return document


class RulesBindingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "run"
        self.run.mkdir()
        self.rules = self.root / "translate.md"
        write_rules(self.rules)
        self.glossary = self.rules.with_name("glossary.md")
        self.manifest = {"kind": "native-manual", "schema_version": 2,
                         **rules_identity(self.rules)}

    def test_exact_snapshot_is_exclusive_and_idempotent(self):
        save_rules_snapshot(self.run, self.rules, self.manifest)
        snapshot = self.run / self.manifest["translation_rules_snapshot"]
        before, after = self.rules.read_bytes().split(LINK.encode("utf-8"))
        expected = (before + LINK.encode("utf-8") + f"\n{BEGIN}\n".encode()
                    + self.glossary.read_bytes() + f"\n{END}".encode() + after)
        self.assertEqual(expected, snapshot.read_bytes())
        self.assertEqual(hashlib.sha256(expected).hexdigest(), self.manifest["translation_rules_sha256"])
        save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual([], check_rules(self.run, self.manifest, current_rules=self.rules, require=True))
        snapshot.write_bytes(b"damaged snapshot")
        with self.assertRaisesRegex(ValueError, "snapshot hash mismatch"):
            save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual(b"damaged snapshot", snapshot.read_bytes())

    def test_changed_glossary_changes_digest_without_replacing_snapshot(self):
        save_rules_snapshot(self.run, self.rules, self.manifest)
        snapshot = self.run / self.manifest["translation_rules_snapshot"]
        original = snapshot.read_bytes()
        before = self.rules.read_bytes()
        self.glossary.write_text(TABLE + term("bearing", "изменённый термин"), encoding="utf-8")
        self.assertEqual(before, self.rules.read_bytes())
        self.assertNotEqual(rules_identity(self.rules), {
            key: self.manifest[key] for key in ("translation_rules_sha256", "translation_rules_snapshot")
        })
        self.assertTrue(any("Current translation rules hash" in error for error in
                            check_rules(self.run, self.manifest, current_rules=self.rules)))
        with self.assertRaisesRegex(ValueError, "rules differ"):
            save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual(original, snapshot.read_bytes())

    def test_historical_snapshot_retains_its_own_digest_but_is_not_current(self):
        old = b"Old one-file rules.\n"
        sha = hashlib.sha256(old).hexdigest()
        manifest = {"kind": "native-manual", "schema_version": 2,
                    "translation_rules_sha256": sha,
                    "translation_rules_snapshot": f"rules/translate-{sha}.md"}
        snapshot = self.run / manifest["translation_rules_snapshot"]
        snapshot.parent.mkdir()
        snapshot.write_bytes(old)
        self.assertEqual(["Current translation rules hash differs from RUN binding"],
                         check_rules(self.run, manifest, current_rules=self.rules, require=True))
        with self.assertRaisesRegex(ValueError, "rules differ"):
            save_rules_snapshot(self.run, self.rules, manifest)
        self.assertEqual(old, snapshot.read_bytes())

    def test_missing_glossary_fails_before_a_snapshot_is_written(self):
        self.glossary.unlink()
        with self.assertRaisesRegex(OSError, "glossary.md"):
            rules_identity(self.rules)
        with self.assertRaisesRegex(OSError, "glossary.md"):
            save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual([], list(self.run.iterdir()))

    def test_invalid_links_or_reserved_source_markers_fail_closed(self):
        for contents, diagnostic in (
            ("Rules without a glossary link.\n", "exactly one glossary link"),
            (f"{LINK}\n{LINK}\n", "exactly one glossary link"),
            (f"{LINK}\n{BEGIN}\n{BEGIN}\n", "reserved glossary marker"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.rules.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, diagnostic):
                    save_rules_snapshot(self.run, self.rules, self.manifest)
        write_rules(self.rules, glossary=TABLE + term("bearing", "подшипник") + f"\n{END}")
        with self.assertRaisesRegex(ValueError, "reserved glossary marker"):
            rules_identity(self.rules)
        self.assertEqual([], list(self.run.iterdir()))

    def test_invalid_source_encoding_and_empty_inputs_are_diagnostic(self):
        for name, content, diagnostic in (
            ("translate.md", b"\xff", "invalid UTF-8"),
            ("glossary.md", b"\xff", "invalid UTF-8"),
            ("glossary.md", b" \n", "empty"),
        ):
            with self.subTest(name=name, diagnostic=diagnostic):
                write_rules(self.rules)
                self.rules.with_name(name).write_bytes(content)
                with self.assertRaisesRegex(ValueError, rf"{name}: .*{diagnostic}"):
                    save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual([], list(self.run.iterdir()))

    def test_missing_binding_is_legacy_raw_only_and_never_migrates(self):
        legacy = {"kind": "bear650-native-manual", "schema_version": 1}
        self.assertEqual([], check_rules(self.run, legacy, current_rules=self.rules))
        self.assertTrue(check_rules(self.run, legacy, current_rules=self.rules, require=True))
        self.assertTrue(check_rules(self.run, {"kind": "native-manual", "schema_version": 2},
                                    current_rules=self.rules))
        self.assertTrue(check_rules(self.run, {"kind": "unknown", "schema_version": 1},
                                    current_rules=self.rules))
        self.assertEqual([], list(self.run.iterdir()))
        self.assertEqual({"kind": "bear650-native-manual", "schema_version": 1}, legacy)

    def test_partial_binding_and_unsafe_snapshot_paths_fail(self):
        missing = dict(self.manifest)
        missing.pop("translation_rules_snapshot")
        self.assertTrue(check_rules(self.run, missing, current_rules=self.rules))
        for relative in ("../translate.md", str(self.rules), "rules/../translate.md", "rules\\file.md"):
            with self.subTest(path=relative):
                manifest = dict(self.manifest, translation_rules_snapshot=relative)
                self.assertTrue(check_rules(self.run, manifest, current_rules=self.rules))
                with self.assertRaises(ValueError):
                    save_rules_snapshot(self.run, self.rules, manifest)

    def test_symlinked_snapshot_directory_cannot_escape_or_write(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.run / "rules").symlink_to(outside, target_is_directory=True)
        self.assertTrue(check_rules(self.run, self.manifest, current_rules=self.rules))
        with self.assertRaisesRegex(ValueError, "Symlink"):
            save_rules_snapshot(self.run, self.rules, self.manifest)
        self.assertEqual([], list(outside.iterdir()))

    def test_symlinked_snapshot_file_is_not_trusted(self):
        (self.run / "rules").mkdir()
        (self.run / self.manifest["translation_rules_snapshot"]).symlink_to(self.rules)
        self.assertTrue(check_rules(self.run, self.manifest, current_rules=self.rules))
        with self.assertRaisesRegex(ValueError, "Symlink"):
            save_rules_snapshot(self.run, self.rules, self.manifest)


class TranslationReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "run"
        self.directory = self.run / "pages" / "page-0001"
        self.directory.mkdir(parents=True)
        self.rules = self.root / "translate.md"
        write_rules(self.rules)
        rules_patch = patch.object(manual_review, "DEFAULT_RULES", self.rules)
        rules_patch.start()
        self.addCleanup(rules_patch.stop)
        source = self.root / "source.pdf"
        source.write_bytes(b"Synthetic source identity; never opened as PDF.\n")
        self.document = native_fixture()
        save_json(self.directory / "en.json", self.document.export_to_dict())
        (self.directory / "review.md").write_text("Synthetic extraction review.\n", encoding="utf-8")
        self.entry = {
            "page_no": 1, "extraction_review": "verified", "review_method": "self",
            "reviewed_en_sha256": digest(self.directory / "en.json"),
            "review_report_sha256": digest(self.directory / "review.md"),
            "source_blocked_pointers": {}, "translation_status": "pending",
            "translation_review": "pending", "critical_open": 0, "major_open": 0,
        }
        self.manifest = {
            "kind": "native-manual", "schema_version": 2,
            "source": str(source), "source_sha256": digest(source),
            "source_size": source.stat().st_size, "page_count": 1,
            "target_pages": [1], "pages": {"1": self.entry},
            **rules_identity(self.rules),
        }
        save_rules_snapshot(self.run, self.rules, self.manifest)
        self.save_manifest()
        inventory_page(self.run, 1)
        translation = {
            "en_sha256": self.entry["reviewed_en_sha256"],
            "translation_rules_sha256": self.manifest["translation_rules_sha256"],
            "translated": {"/texts/0/text": "Подшипник", "/texts/1/text": "Не используйте повторно."},
            "unchanged": {"/tables/0/data/table_cells/0/text": "Numeric value and unit",
                          "/tables/0/data/table_cells/1/text": "Originally empty cell"},
            "blocked": {},
        }
        input_path = self.root / "patch.json"
        save_json(input_path, translation)
        apply_patch(self.run, 1, input_path)
        self.report_path = self.directory / "translation-review.json"
        pointers = sorted(fields(self.document))
        self.report = {
            "kind": "native-translation-review", "schema_version": 1, "page_no": 1,
            **{f"{name}_sha256": digest(self.directory / f"{name}.json")
               for name in ("en", "ru", "translation", "coverage")},
            "translation_rules_sha256": self.manifest["translation_rules_sha256"],
            "translator_id": "person:translator", "reviewer_id": "person:reviewer",
            "method": "independent", "en_to_ru": pointers, "ru_to_en": list(pointers),
            "findings": [],
        }
        self.entry.update({
            "translation_status": "verified", "translation_review": "verified",
            "reviewed_ru_sha256": digest(self.directory / "ru.json"),
            "translation_review_path": "pages/page-0001/translation-review.json",
            "translator_id": self.report["translator_id"], "reviewer_id": self.report["reviewer_id"],
            "translation_review_method": self.report["method"],
        })
        self.bind_report()

    def save_manifest(self):
        save_json(self.run / "manifest.json", self.manifest)

    def bind_report(self):
        save_json(self.report_path, self.report)
        self.entry["translation_review_sha256"] = digest(self.report_path)
        self.save_manifest()

    def errors(self):
        return review_errors(self.run, self.manifest, self.entry)

    def assert_error(self, text):
        errors = self.errors()
        self.assertTrue(any(text in error for error in errors), errors)

    def finding(self, *, severity="critical", status="open"):
        return {"id": "F-1", "pointer": "/texts/0/text", "severity": severity, "status": status,
                "en_text": "Bearing", "ru_text": "Подшипник", "explanation": "Synthetic finding.",
                "resolution": "Rechecked current field against EN." if status == "resolved" else None}

    def test_valid_independent_review_is_read_only(self):
        before = {p.relative_to(self.run): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
        self.assertEqual([], self.errors())
        self.assertEqual(before, {p.relative_to(self.run): p.read_bytes()
                                  for p in self.run.rglob("*") if p.is_file()})
        self.assertIn("/texts/1/text", self.report["en_to_ru"])
        self.assertIn("/tables/0/data/table_cells/1/text", self.report["ru_to_en"])

    def test_self_review_is_explicit_and_not_independent(self):
        self.report.update(method="self", reviewer_id=self.report["translator_id"])
        self.entry.update(translation_review_method="self", reviewer_id=self.report["reviewer_id"])
        self.bind_report()
        self.assertEqual([], self.errors())
        self.report["method"] = self.entry["translation_review_method"] = "independent"
        self.bind_report()
        self.assert_error("Independent review cannot")

    def test_independent_identity_alias_and_inconsistent_self_are_rejected(self):
        self.report["reviewer_id"] = self.entry["reviewer_id"] = "PERSON:TRANSLATOR"
        self.bind_report()
        self.assert_error("Independent review cannot")
        self.report.update(method="self", reviewer_id="person:different")
        self.entry.update(translation_review_method="self", reviewer_id="person:different")
        self.bind_report()
        self.assert_error("Self review must")

    def test_report_tampering_is_not_approved_by_status(self):
        self.report_path.write_text(self.report_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assert_error("translation_review_sha256")

    def test_each_input_hash_is_bound(self):
        for name in ("en", "ru", "translation", "coverage"):
            with self.subTest(input=name):
                path = self.directory / f"{name}.json"
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.assert_error(f"stale {name}.json hash")
                path.write_bytes(original)

    def test_changed_rules_reject_current_review(self):
        self.rules.with_name("glossary.md").write_text(TABLE + term("bearing", "другой перевод"), encoding="utf-8")
        self.assert_error("Current translation rules hash")

    def test_changed_snapshot_rejects_current_review(self):
        (self.run / self.manifest["translation_rules_snapshot"]).write_bytes(b"corrupt snapshot")
        self.assert_error("snapshot hash mismatch")

    def test_omissions_in_either_direction_include_picture_children_and_empty_cells(self):
        original = copy.deepcopy(self.report)
        for direction in ("en_to_ru", "ru_to_en"):
            for pointer in ("/texts/1/text", "/tables/0/data/table_cells/0/text",
                            "/tables/0/data/table_cells/1/text"):
                with self.subTest(direction=direction, pointer=pointer):
                    self.report = copy.deepcopy(original)
                    self.report[direction].remove(pointer)
                    self.bind_report()
                    self.assert_error(f"{direction}: incomplete review coverage")

    def test_duplicate_and_invented_pointers_fail(self):
        self.report["en_to_ru"].append(self.report["en_to_ru"][0])
        self.report["ru_to_en"].append("/texts/999/text")
        self.bind_report()
        self.assert_error("en_to_ru: duplicate")
        self.assert_error("ru_to_en: incomplete")

    def test_current_findings_determine_open_counts_and_block_approval(self):
        self.report["findings"] = [self.finding()]
        self.bind_report()
        self.assert_error("Manifest critical_open differs")
        self.entry["critical_open"] = 1
        self.save_manifest()
        self.assert_error("Unresolved review critical_open: 1")
        self.report["findings"] = [self.finding(severity="major")]
        self.entry.update(critical_open=0, major_open=1)
        self.bind_report()
        self.assert_error("Unresolved review major_open: 1")

    def test_resolved_finding_requires_current_text_and_recheck_record(self):
        self.report["findings"] = [self.finding(status="resolved")]
        self.bind_report()
        self.assertEqual([], self.errors())
        self.report["findings"][0]["ru_text"] = "Previous draft text"
        self.bind_report()
        self.assert_error("stale current EN/RU text")
        self.report["findings"] = [self.finding(status="resolved")]
        self.report["findings"][0]["resolution"] = None
        self.bind_report()
        self.assert_error("explicit recheck record")

    def test_unproven_carried_review_is_never_accepted(self):
        self.report["previous_review_sha256"] = "0" * 64
        self.report["carried_pointers"] = self.report["en_to_ru"]
        self.bind_report()
        self.assert_error("carry history is unsupported")

    def test_invalid_version_page_status_and_manifest_identities_fail(self):
        original = copy.deepcopy(self.report)
        for key, value, message in (
            ("schema_version", True, "kind/schema_version"),
            ("page_no", 2, "physical page mismatch"),
            ("reviewer_id", "person:someone-else", "reviewer_id"),
            ("translation_rules_sha256", "0" * 64, "stale translation rules hash"),
        ):
            with self.subTest(field=key):
                self.report = copy.deepcopy(original)
                self.report[key] = value
                self.bind_report()
                self.assert_error(message)
        self.report = original
        self.entry["translation_review"] = "pending"
        self.bind_report()
        self.assert_error("translation_review is not verified")

    def test_stale_manifest_or_detached_page_entry_is_rejected(self):
        stale = copy.deepcopy(self.entry)
        stale["reviewer_id"] = "old-reviewer"
        self.assertTrue(any("differs from current manifest page" in error for error in
                            review_errors(self.run, self.manifest, stale)))
        on_disk = copy.deepcopy(self.manifest)
        on_disk["pages"]["1"]["translation_status"] = "pending"
        save_json(self.run / "manifest.json", on_disk)
        self.assert_error("differs from current manifest.json")

    def test_duplicate_json_keys_are_rejected_even_with_matching_hash(self):
        text = self.report_path.read_text(encoding="utf-8")
        self.report_path.write_text(text.replace('{', '{"page_no":1,', 1), encoding="utf-8")
        self.entry["translation_review_sha256"] = digest(self.report_path)
        self.save_manifest()
        self.assert_error("Duplicate JSON key")

    def test_report_path_cannot_escape_or_use_symlinks(self):
        original = self.report_path.read_bytes()
        outside = self.root / "outside.json"
        outside.write_bytes(original)
        for value in ("../outside.json", str(outside), "pages/../outside.json"):
            with self.subTest(path=value):
                self.entry["translation_review_path"] = value
                self.save_manifest()
                self.assert_error("RUN-relative path")
        self.report_path.unlink()
        self.report_path.symlink_to(outside)
        self.entry["translation_review_path"] = "pages/page-0001/translation-review.json"
        self.save_manifest()
        self.assert_error("Symlink")

    def test_rehashed_malformed_coverage_is_still_rejected(self):
        path = self.directory / "coverage.json"
        coverage = json.loads(path.read_text(encoding="utf-8"))
        del coverage["fields"]["/texts/1/text"]
        save_json(path, coverage)
        self.report["coverage_sha256"] = digest(path)
        self.bind_report()
        self.assert_error("Coverage inventory is incomplete")


if __name__ == "__main__":
    unittest.main()
