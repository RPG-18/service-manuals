"""Offline native-model and synthetic-PDF tests: no OCR, weights or network.

Semantic review calibration is deliberately not simulated by these tests.
"""
from __future__ import annotations

import contextlib
import base64
import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pypdfium2 as pdfium

from PIL import Image
from docling.datamodel.base_models import Page
from docling_core.types.doc import (
    BoundingBox, DocItemLabel, DoclingDocument, ImageRef, ProvenanceItem,
    Size, TableCell, TableData,
)
from docling_core.types.doc.document import RichTableCell
from docling_core.types.doc.common.annotations import DescriptionAnnotation
from docling_core.types.doc.items.key_value import GraphData, KeyValueItem
from docling_core.types.doc.page import (
    BoundingRectangle, PdfPageBoundaryType, PdfPageGeometry, SegmentedPdfPage,
)
from scripts.docling_manual import (
    atomic_json, next_attempt, parse_pages, resume_action, sha256,
    validate_document, verify_raw_entry, _configuration, _profiles_equal,
)
from scripts.manual_translation import (
    TranslationError, apply_patch, data_findings, fields, inventory_page,
    load_json, main, validate_translation,
)
from scripts import docling_complex_pages as experiment
from scripts import docling_manual as extraction
from scripts.manual_context import LEGACY_PAGE_COUNT, LEGACY_SOURCE_SHA256, manifest_page_count
from scripts.manual_review import DEFAULT_RULES, rules_identity, save_rules_snapshot
from scripts.manual_images import encode_webp, image_encoding, save_webp, source_raster_name, webp_payload
from tests.test_manual_glossary import TABLE, term, write_rules
from tests.test_manual_images import NativeWebpAdapterTests, WebpCodecTests


PAGE = 36


def native_document() -> DoclingDocument:
    document = DoclingDocument(name="Synthetic service fixture")
    image = ImageRef.from_pil(Image.new("RGB", (100, 100), "white"), dpi=72)
    document.add_page(page_no=PAGE, size=Size(width=100, height=100), image=image)

    def prov(text: str) -> ProvenanceItem:
        return ProvenanceItem(page_no=PAGE, bbox=BoundingBox(l=5, t=90, r=95, b=80),
                              charspan=(0, len(text)))

    document.add_text(label=DocItemLabel.TEXT, text="Crankshaft 4.960 mm", orig="Crankshaft 4.960 mm",
                      prov=prov("Crankshaft 4.960 mm"))
    document.add_text(label=DocItemLabel.CODE, text="ST-30265-A", prov=prov("ST-30265-A"))
    picture = document.add_picture(image=image, prov=prov(""))
    document.add_text(label=DocItemLabel.TEXT, text="Bearing", parent=picture, prov=prov("Bearing"))
    caption = document.add_text(label=DocItemLabel.CAPTION, text="Fig. 5.2.14", prov=prov("Fig. 5.2.14"))
    picture.captions.append(caption.get_ref())
    table = document.add_table(data=TableData(num_rows=3, num_cols=2, table_cells=[]), prov=prov(""))
    referenced = document.add_text(label=DocItemLabel.TEXT, text="Camshaft", parent=table, prov=prov("Camshaft"))
    cells = [
        TableCell(text="Component", start_row_offset_idx=0, end_row_offset_idx=1,
                  start_col_offset_idx=0, end_col_offset_idx=2, col_span=2, column_header=True),
        RichTableCell(text="Camshaft", ref=referenced.get_ref(),
                      start_row_offset_idx=1, end_row_offset_idx=3, row_span=2,
                      start_col_offset_idx=0, end_col_offset_idx=1),
        TableCell(text="4.960", start_row_offset_idx=1, end_row_offset_idx=2,
                  start_col_offset_idx=1, end_col_offset_idx=2),
        TableCell(text="", start_row_offset_idx=2, end_row_offset_idx=3,
                  start_col_offset_idx=1, end_col_offset_idx=2),
    ]
    table.data.table_cells = cells
    return document


def protected(payload: dict) -> dict:
    """Independent test projection, not the helper's implementation."""
    result = copy.deepcopy(payload)
    for item in result["texts"]:
        item.pop("text")
    for table in result["tables"]:
        table["data"].pop("grid", None)
        for cell in table["data"]["table_cells"]:
            cell.pop("text")
    return result


class TranslationArtifactsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.run = Path(self.temporary.name).resolve() / "run"
        self.directory = self.run / "pages" / "page-0036"
        self.directory.mkdir(parents=True)
        self.source = Path(self.temporary.name).resolve() / "source.pdf"
        synthetic_pdf(self.source, PAGE)
        self.rules = self.source.with_name("translate.md")
        write_rules(self.rules)
        rules_patch = patch("scripts.manual_review.DEFAULT_RULES", self.rules)
        rules_patch.start()
        self.addCleanup(rules_patch.stop)
        self.manifest = {
            "kind": "native-manual", "schema_version": 2,
            "source": str(self.source), "source_sha256": sha256(self.source),
            "source_size": self.source.stat().st_size, "page_count": PAGE,
            "target_pages": list(range(1, PAGE + 1)),
            "pages": {str(n): {"page_no": n} for n in range(1, PAGE + 1)},
            **rules_identity(self.rules),
        }
        save_rules_snapshot(self.run, self.rules, self.manifest)
        self.document = native_document()
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        (self.directory / "review.md").write_text("Synthetic extraction review fixture.\n", encoding="utf-8")
        self.entry = {
            "page_no": PAGE, "extraction_review": "verified",
            "reviewed_en_sha256": sha256(self.directory / "en.json"),
            "review_report_sha256": sha256(self.directory / "review.md"),
            "review_method": "self", "source_blocked_pointers": {},
            "translation_status": "pending", "translation_review": "pending",
            "critical_open": 0, "major_open": 0,
        }
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.patch = {
            "en_sha256": self.entry["reviewed_en_sha256"],
            "translation_rules_sha256": self.manifest["translation_rules_sha256"],
            "translated": {
                "/texts/0/text": "Коленчатый вал 4.960 mm",
                "/texts/2/text": "Подшипник",
                "/texts/3/text": "Рис. 5.2.14",
                "/texts/4/text": "Распределительный вал",
                "/tables/0/data/table_cells/0/text": "Деталь",
                "/tables/0/data/table_cells/1/text": "Распределительный вал",
            },
            "unchanged": {
                "/texts/1/text": "Код специнструмента",
                "/tables/0/data/table_cells/2/text": "Число",
                "/tables/0/data/table_cells/3/text": "исходно пустая",
            }, "blocked": {},
        }
        self.patch_path = self.directory / "input-patch.json"

    def save_manifest(self):
        self.manifest["pages"][str(PAGE)] = self.entry
        atomic_json(self.run / "manifest.json", self.manifest)

    def apply(self, patch=None):
        atomic_json(self.patch_path, self.patch if patch is None else patch)
        return apply_patch(self.run, PAGE, self.patch_path)

    def snapshot(self):
        return {str(path.relative_to(self.run)): path.read_bytes()
                for path in self.run.rglob("*") if path.is_file()}

    def assert_translation_refused_without_writes(self):
        before = self.snapshot()
        with self.assertRaises(ValueError):
            inventory_page(self.run, PAGE)
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(ValueError):
            apply_patch(self.run, PAGE, self.patch_path)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(validate_translation(self.run, PAGE))
        self.assertEqual(self.snapshot(), before)

    def test_rules_change_rejects_inventory_apply_and_review_without_writes(self):
        self.apply()
        self.rules.with_name("glossary.md").write_text(
            TABLE + term("bearing", "изменённый термин"), encoding="utf-8")
        self.assert_translation_refused_without_writes()

    def test_missing_or_changed_rules_snapshot_rejects_without_writes(self):
        self.apply()
        snapshot = self.run / self.manifest["translation_rules_snapshot"]
        original = snapshot.read_bytes()
        snapshot.unlink()
        self.assert_translation_refused_without_writes()
        snapshot.write_bytes(original + b"\nChanged snapshot.\n")
        self.assert_translation_refused_without_writes()

    def test_new_manifest_without_rules_binding_rejects_without_writes(self):
        self.apply()
        del self.manifest["translation_rules_sha256"]
        del self.manifest["translation_rules_snapshot"]
        self.save_manifest()
        self.assert_translation_refused_without_writes()

    def test_stale_coverage_rules_hash_cannot_reuse_translation(self):
        self.apply()
        path = self.directory / "coverage.json"
        original = load_json(path)
        for digest in (None, "0" * 64):
            with self.subTest(digest=digest):
                stale = copy.deepcopy(original)
                if digest is None:
                    del stale["translation_rules_sha256"]
                else:
                    stale["translation_rules_sha256"] = digest
                atomic_json(path, stale)
                self.assert_translation_refused_without_writes()

    def test_stale_or_unbound_patch_rules_hash_cannot_replace_ru(self):
        self.apply()
        for digest in (None, "0" * 64):
            with self.subTest(digest=digest):
                stale = copy.deepcopy(self.patch)
                if digest is None:
                    del stale["translation_rules_sha256"]
                else:
                    stale["translation_rules_sha256"] = digest
                atomic_json(self.patch_path, stale)
                before = self.snapshot()
                with self.assertRaises(TranslationError):
                    apply_patch(self.run, PAGE, self.patch_path)
                self.assertEqual(self.snapshot(), before)

    def test_invalid_source_manifest_is_rejected_before_translation_writes(self):
        self.apply()
        original = copy.deepcopy(self.manifest)
        for change in (
                {"kind": "unknown"}, {"schema_version": 99},
                {"source_sha256": "invalid"}, {"source_size": 0},
                {"target_pages": [PAGE]}, {"pages": {str(PAGE): self.entry}}):
            with self.subTest(change=change):
                self.manifest = {**original, **change}
                self.save_manifest()
                self.assert_translation_refused_without_writes()

    def test_legacy_unbound_translation_is_read_only_without_migration(self):
        self.apply()
        self.manifest.update(
            kind="bear650-native-manual", schema_version=1,
            source="manuals/legacy-fixture.pdf", source_sha256=LEGACY_SOURCE_SHA256,
            page_count=LEGACY_PAGE_COUNT, target_pages=list(range(1, LEGACY_PAGE_COUNT + 1)),
            pages={str(n): {"page_no": n} for n in range(1, LEGACY_PAGE_COUNT + 1)},
        )
        del self.manifest["translation_rules_sha256"]
        del self.manifest["translation_rules_snapshot"]
        self.save_manifest()
        for name in ("translation.json", "coverage.json"):
            path = self.directory / name
            value = load_json(path)
            del value["translation_rules_sha256"]
            atomic_json(path, value)
        before = self.snapshot()
        self.assertEqual(manifest_page_count(self.manifest), LEGACY_PAGE_COUNT)
        self.assertEqual(validate_translation(self.run, PAGE), [])
        with self.assertRaises(ValueError):
            inventory_page(self.run, PAGE)
        with self.assertRaises(ValueError):
            apply_patch(self.run, PAGE, self.patch_path)
        self.assertEqual(self.snapshot(), before)

    def test_explicitly_bound_legacy_translation_preserves_manifest(self):
        self.manifest.update(
            kind="bear650-native-manual", schema_version=1,
            source="manuals/legacy-fixture.pdf", source_sha256=LEGACY_SOURCE_SHA256,
            page_count=LEGACY_PAGE_COUNT, target_pages=list(range(1, LEGACY_PAGE_COUNT + 1)),
            pages={str(n): {"page_no": n} for n in range(1, LEGACY_PAGE_COUNT + 1)},
        )
        self.save_manifest()
        before = (self.run / "manifest.json").read_bytes()
        self.apply()
        self.assertEqual(validate_translation(self.run, PAGE), [])
        self.assertEqual((self.run / "manifest.json").read_bytes(), before)

    def test_translation_uses_manifest_boundary_above_757(self):
        page_no = 758
        synthetic_pdf(self.source, page_no)
        self.manifest.update(
            source_sha256=sha256(self.source), source_size=self.source.stat().st_size,
            page_count=page_no, target_pages=list(range(1, page_no + 1)),
            pages={str(n): {"page_no": n} for n in range(1, page_no + 1)},
        )
        directory = self.run / "pages" / f"page-{page_no:04d}"
        directory.mkdir()
        payload = self.document.export_to_dict()
        payload["pages"] = {str(page_no): payload["pages"][str(PAGE)]}
        for _, value in extraction._walk(payload):
            if isinstance(value, dict) and "page_no" in value:
                value["page_no"] = page_no
        atomic_json(directory / "en.json", payload)
        shutil.copy2(self.directory / "review.md", directory / "review.md")
        self.manifest["pages"][str(page_no)] = {
            **self.entry, "page_no": page_no,
            "reviewed_en_sha256": sha256(directory / "en.json"),
        }
        self.save_manifest()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["inventory", "--run", str(self.run), "--pages", str(page_no)]), 0)
        translated = {**self.patch, "en_sha256": sha256(directory / "en.json")}
        atomic_json(self.patch_path, translated)
        apply_patch(self.run, page_no, self.patch_path)
        self.assertEqual(validate_translation(self.run, page_no), [])
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(main(["inventory", "--run", str(self.run), "--pages", str(page_no + 1)]), 0)
        self.assertEqual(self.snapshot(), before)

    def test_webp_translation_preserves_uri_metadata_and_bytes(self):
        pixels = Image.new("RGBA", (100, 100), (17, 29, 41, 0))
        pixels.putpixel((1, 1), (211, 88, 33, 127))
        exif = Image.Exif()
        exif[0x010E] = "Synthetic metadata"
        pixels.info.update(icc_profile=b"synthetic ICC profile", exif=exif.tobytes(),
                           xmp=b"<x:xmpmeta>synthetic</x:xmpmeta>")
        encoded = encode_webp(pixels)
        image = ImageRef(
            mimetype="image/webp", dpi=144, size=Size(width=100, height=100),
            uri="data:image/webp;base64," + base64.b64encode(encoded).decode("ascii"),
        )
        self.document.pages[PAGE].image = image
        self.document.pictures[0].image = image
        payload = webp_payload(self.document, images_dir=self.directory / "images")
        atomic_json(self.directory / "en.json", payload)
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.manifest["image_encoding"] = image_encoding()
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.patch["en_sha256"] = self.entry["reviewed_en_sha256"]
        image_bytes = {p.name: p.read_bytes() for p in (self.directory / "images").iterdir()}
        manifest_bytes = (self.run / "manifest.json").read_bytes()
        self.apply()
        translated = load_json(self.directory / "ru.json")
        self.assertEqual(protected(translated), protected(payload))
        self.assertEqual(translated["pages"][str(PAGE)]["image"], payload["pages"][str(PAGE)]["image"])
        self.assertEqual(translated["pictures"][0]["image"], payload["pictures"][0]["image"])
        self.assertEqual(image_bytes, {p.name: p.read_bytes() for p in (self.directory / "images").iterdir()})
        self.assertEqual((self.run / "manifest.json").read_bytes(), manifest_bytes)
        with Image.open(self.directory / translated["pictures"][0]["image"]["uri"]) as restored:
            restored.load()
            self.assertEqual(restored.convert("RGBA").tobytes(), pixels.tobytes())
            for key in ("icc_profile", "exif", "xmp"):
                expected = pixels.info[key]
                if key == "exif" and expected.startswith(b"Exif\x00\x00"):
                    expected = expected[6:]
                self.assertEqual(restored.info[key], expected)
        self.assertEqual(validate_translation(self.run, PAGE), [])
        self.assertFalse(list(self.run.rglob("*.png")))

    def test_native_translation_preserves_structure_and_original_bytes(self):
        en_bytes = (self.directory / "en.json").read_bytes()
        manifest_bytes = (self.run / "manifest.json").read_bytes()
        coverage = self.apply()
        ru = DoclingDocument.model_validate(load_json(self.directory / "ru.json"))
        self.assertEqual(ru.texts[0].text, "Коленчатый вал 4.960 mm")
        self.assertEqual(ru.texts[2].text, "Подшипник")
        self.assertEqual(ru.texts[0].orig, self.document.texts[0].orig)
        self.assertEqual(protected(ru.export_to_dict()), protected(self.document.export_to_dict()))
        self.assertEqual(ru.tables[0].data.table_cells[1].ref, self.document.tables[0].data.table_cells[1].ref)
        self.assertEqual(ru.tables[0].data.grid[1][0].text, "Распределительный вал")
        self.assertEqual(ru.tables[0].data.grid[2][0].text, "Распределительный вал")
        self.assertEqual(ru.tables[0].data.table_cells[2].text.encode(), b"4.960")
        self.assertEqual(ru.tables[0].data.table_cells[3].text.encode(), b"")
        self.assertEqual(str(ru.pictures[0].image.uri), str(self.document.pictures[0].image.uri))
        self.assertEqual((self.directory / "en.json").read_bytes(), en_bytes)
        self.assertEqual((self.run / "manifest.json").read_bytes(), manifest_bytes)
        self.assertEqual(coverage["status"], "draft")
        self.assertEqual(validate_translation(self.run, PAGE), [])

    def test_inventory_covers_picture_children_code_and_empty_cells(self):
        inventory = fields(self.document)
        self.assertEqual(len(inventory), 9)
        self.assertEqual(inventory["/texts/2/text"]["parent"], {"$ref": "#/pictures/0"})
        self.assertEqual(inventory["/texts/1/text"]["source"], "ST-30265-A")
        self.assertEqual(inventory["/tables/0/data/table_cells/3/text"]["source"], "")
        self.assertEqual(inventory["/texts/0/text"]["page"], [PAGE])
        self.assertEqual(inventory["/tables/0/data/table_cells/1/text"]["context"]["row"], [1, 3])

    def test_same_hash_inventory_does_not_erase_translation(self):
        self.apply()
        paths = [self.directory / n for n in ("coverage.json", "translation.json", "ru.json")]
        before = [p.read_bytes() for p in paths]
        inventory_page(self.run, PAGE)
        self.assertEqual([p.read_bytes() for p in paths], before)

    def test_stale_inventory_archives_patch_coverage_and_ru(self):
        self.apply()
        old = {n: (self.directory / n).read_bytes() for n in ("coverage.json", "translation.json", "ru.json")}
        self.document.texts[0].text = "Crankshaft 4.940 mm"
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        with self.assertRaises(TranslationError):
            inventory_page(self.run, PAGE)
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        inventory = inventory_page(self.run, PAGE)
        self.assertIsNone(inventory["ru_sha256"])
        history = self.directory / "translation-history" / "version-0001"
        for name, value in old.items():
            self.assertEqual((history / name).read_bytes(), value)
        self.assertEqual(load_json(history / "status.json")["status"], "stale")
        self.assertTrue(validate_translation(self.run, PAGE))
        self.document.texts[0].text = "Crankshaft 4.930 mm"
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.assertTrue((self.directory / "translation-history" / "version-0002").is_dir())

    def test_invalid_patches_cli_leave_existing_ru_untouched(self):
        self.apply()
        before = (self.directory / "ru.json").read_bytes()
        mutations = []
        missing = copy.deepcopy(self.patch)
        del missing["translated"]["/texts/0/text"]
        mutations.append(missing)
        extra = copy.deepcopy(self.patch)
        extra["translated"]["/texts/999/text"] = "Лишнее"
        mutations.append(extra)
        overlap = copy.deepcopy(self.patch)
        overlap["unchanged"]["/texts/0/text"] = "Неверное перекрытие"
        mutations.append(overlap)
        unsourced_overlap = copy.deepcopy(self.patch)
        unsourced_overlap["blocked"]["/texts/0/text"] = "No source block exists"
        mutations.append(unsourced_overlap)
        stale = copy.deepcopy(self.patch)
        stale["en_sha256"] = "0" * 64
        mutations.append(stale)
        empty = copy.deepcopy(self.patch)
        empty["translated"]["/tables/0/data/table_cells/3/text"] = "Добавлено"
        del empty["unchanged"]["/tables/0/data/table_cells/3/text"]
        mutations.append(empty)
        for patch in mutations:
            with self.subTest(patch=patch):
                atomic_json(self.patch_path, patch)
                with contextlib.redirect_stderr(io.StringIO()):
                    code = main(["apply", "--run", str(self.run), "--page", str(PAGE), "--patch", str(self.patch_path)])
                self.assertNotEqual(code, 0)
                self.assertEqual((self.directory / "ru.json").read_bytes(), before)
        serialized = json.dumps(self.patch, ensure_ascii=False)
        duplicate = serialized.replace('"/texts/0/text":', '"/texts/0/text": "Дубликат", "/texts/0/text":', 1)
        self.patch_path.write_text(duplicate, encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(main(["apply", "--run", str(self.run), "--page", str(PAGE), "--patch", str(self.patch_path)]), 0)
        self.assertEqual((self.directory / "ru.json").read_bytes(), before)

    def test_rich_reference_disagreement_rejected(self):
        inconsistent = copy.deepcopy(self.patch)
        inconsistent["translated"]["/tables/0/data/table_cells/1/text"] = "Шатун"
        with self.assertRaisesRegex(TranslationError, "rich reference"):
            self.apply(inconsistent)
        self.assertFalse((self.directory / "ru.json").exists())

    def test_pending_and_stale_review_gates(self):
        for status in ("pending", None):
            self.entry["extraction_review"] = status
            self.save_manifest()
            with self.assertRaises(TranslationError):
                inventory_page(self.run, PAGE)
        self.entry["extraction_review"] = "verified"
        self.entry["reviewed_en_sha256"] = "0" * 64
        self.save_manifest()
        with self.assertRaises(TranslationError):
            inventory_page(self.run, PAGE)
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        (self.directory / "review.md").write_text("Changed review", encoding="utf-8")
        with self.assertRaises(TranslationError):
            self.apply()

    def test_source_block_preserved_while_other_fields_translate(self):
        self.entry["extraction_review"] = "blocked"
        self.entry["source_blocked_pointers"] = {"/texts/1/text": "O/0 requires source clarification"}
        self.save_manifest()
        with self.assertRaisesRegex(TranslationError, "cannot be cleared"):
            self.apply()
        del self.patch["unchanged"]["/texts/1/text"]
        self.patch["blocked"]["/texts/1/text"] = "O/0 requires source clarification"
        coverage = self.apply()
        self.assertEqual(coverage["status"], "blocked")
        ru = load_json(self.directory / "ru.json")
        self.assertEqual(ru["texts"][1]["text"], "ST-30265-A")
        self.assertEqual(ru["texts"][0]["text"], "Коленчатый вал 4.960 mm")
        self.assertTrue(any("blocked" in error for error in validate_translation(self.run, PAGE)))

    def test_source_block_allows_literal_translation_without_approving_source(self):
        pointer = "/texts/0/text"
        reason = "Source dimension requires manufacturer clarification"
        self.entry["extraction_review"] = "blocked"
        self.entry["source_blocked_pointers"] = {pointer: reason}
        self.save_manifest()
        self.patch["blocked"][pointer] = reason
        coverage = self.apply()
        ru = load_json(self.directory / "ru.json")
        self.assertEqual(ru["texts"][0]["text"], "Коленчатый вал 4.960 mm")
        self.assertEqual(coverage["fields"][pointer]["state"], "translated_blocked")
        self.assertEqual(coverage["fields"][pointer]["reason"], reason)
        self.assertEqual(coverage["status"], "blocked")
        self.assertEqual(validate_translation(self.run, PAGE), [f"{pointer}: blocked: {reason}"])
        self.assertEqual(inventory_page(self.run, PAGE), coverage)
        before = (self.directory / "ru.json").read_bytes()
        self.patch["translated"][pointer] = "Коленчатый вал 4.930 mm"
        with self.assertRaisesRegex(TranslationError, "numeric spelling/order changed"):
            self.apply()
        self.assertEqual((self.directory / "ru.json").read_bytes(), before)
        self.patch["translated"][pointer] = "Коленчатый вал 4.960 cm"
        with self.assertRaisesRegex(TranslationError, "protected unit/code/identifier changed"):
            self.apply()
        self.assertEqual((self.directory / "ru.json").read_bytes(), before)
        del self.patch["blocked"][pointer]
        with self.assertRaisesRegex(TranslationError, "cannot be cleared"):
            self.apply()
        self.assertEqual((self.directory / "ru.json").read_bytes(), before)

    def test_unsupported_annotations_and_legacy_graph_stop_inventory(self):
        self.document.pictures[0].annotations.append(DescriptionAnnotation(text="A visible description", provenance="fixture"))
        with self.assertRaisesRegex(TranslationError, "Unsupported visible"):
            fields(self.document)
        self.document.pictures[0].annotations.clear()
        self.document.key_value_items.append(KeyValueItem(self_ref="#/key_value_items/0", graph=GraphData()))
        with self.assertRaisesRegex(TranslationError, "graph"):
            fields(self.document)

    def test_stale_ru_and_protected_field_tampering_detected(self):
        self.apply()
        ru_path = self.directory / "ru.json"
        ru = load_json(ru_path)
        ru["texts"][0]["orig"] = "Forged English source"
        atomic_json(ru_path, ru)
        self.assertTrue(any("RU hash" in e for e in validate_translation(self.run, PAGE)))
        coverage = load_json(self.directory / "coverage.json")
        coverage["ru_sha256"] = sha256(ru_path)
        atomic_json(self.directory / "coverage.json", coverage)
        self.assertTrue(any("protected structure" in e for e in validate_translation(self.run, PAGE)))

    def test_addressed_numbers_detect_row_swaps_and_unit_changes(self):
        self.assertTrue(data_findings("Inlet 4.960 mm", "Впуск 4.940 mm", "/texts/0/text"))
        self.assertTrue(data_findings("Exhaust 4.940 mm", "Выпуск 4.960 mm", "/texts/1/text"))
        self.assertTrue(data_findings("4.960 mm", "4,96 мм", "/texts/0/text"))
        self.assertEqual(data_findings("Crankshaft 4.960 mm", "Коленчатый вал 4.960 mm", "/texts/0/text"), [])

    def test_uppercase_compound_translates_without_weakening_part_codes(self):
        source = "NON-SPILLABLE battery ST-30265-A"
        translated = "НЕПРОЛИВАЕМАЯ аккумуляторная батарея ST-30265-A"
        self.document.texts[0].text = source
        self.document.texts[0].orig = source
        self.document.texts[0].prov[0].charspan = (0, len(source))
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.patch["en_sha256"] = self.entry["reviewed_en_sha256"]
        self.patch["translated"]["/texts/0/text"] = translated
        self.apply()
        ru_path = self.directory / "ru.json"
        self.assertEqual(load_json(ru_path)["texts"][0]["text"], translated)
        before = ru_path.read_bytes()
        self.patch["translated"]["/texts/0/text"] = translated.replace("ST-30265-A", "ST-30265-B")
        with self.assertRaisesRegex(TranslationError, "protected unit/code/identifier"):
            self.apply()
        self.assertEqual(ru_path.read_bytes(), before)

    def test_prose_bar_translates_without_weakening_pressure_units(self):
        source = "Check play at handle bar end. Pressure 2.5 bar (bar)."
        translated = "Проверьте люфт со стороны руля. Давление 2.5 bar (bar)."
        self.document.texts[0].text = source
        self.document.texts[0].orig = source
        self.document.texts[0].prov[0].charspan = (0, len(source))
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.patch["en_sha256"] = self.entry["reviewed_en_sha256"]
        self.patch["translated"]["/texts/0/text"] = translated
        self.apply()
        ru_path = self.directory / "ru.json"
        self.assertEqual(load_json(ru_path)["texts"][0]["text"], translated)
        before = ru_path.read_bytes()
        for bad in (translated.replace("2.5 bar", "2.5 psi"),
                    translated.replace("(bar)", "(psi)")):
            with self.subTest(translated=bad):
                self.patch["translated"]["/texts/0/text"] = bad
                with self.assertRaisesRegex(TranslationError, "protected unit/code/identifier"):
                    self.apply()
                self.assertEqual(ru_path.read_bytes(), before)
        self.assertTrue(data_findings("bar", "psi", "/tables/0/data/table_cells/0/text"))

    def test_relative_images_survive_moving_entire_run(self):
        image_dir = self.directory / "raw" / "attempt-0001" / "images"
        image_dir.mkdir(parents=True)
        Image.new("RGB", (100, 100), "white").save(image_dir / "page.png")
        for image in (self.document.pages[PAGE].image, self.document.pictures[0].image):
            image.uri = Path("raw/attempt-0001/images/page.png")
        atomic_json(self.directory / "en.json", self.document.export_to_dict())
        self.entry["reviewed_en_sha256"] = sha256(self.directory / "en.json")
        self.save_manifest()
        inventory_page(self.run, PAGE)
        self.patch["en_sha256"] = self.entry["reviewed_en_sha256"]
        self.apply()
        moved = Path(self.temporary.name) / "another-parent" / "moved-run"
        moved.parent.mkdir()
        shutil.move(str(self.run), moved)
        self.assertEqual(validate_translation(moved, PAGE), [])
        moved_page = moved / "pages" / "page-0036"
        self.assertEqual(validate_document(moved_page / "ru.json", PAGE, moved)["errors"], [])
        payload = load_json(moved_page / "ru.json")
        uri = payload["pictures"][0]["image"]["uri"]
        resolved = (moved_page / uri).resolve()
        self.assertTrue(resolved.is_relative_to(moved.resolve()))
        with Image.open(resolved) as image:
            image.load()
            self.assertEqual(image.size, (100, 100))
        payload["pictures"][0]["image"]["uri"] = "../../../../outside.png"
        atomic_json(moved_page / "ru.json", payload)
        self.assertTrue(validate_document(moved_page / "ru.json", PAGE, moved)["errors"])

    def test_formula_and_field_text_are_addressable(self):
        original_count = len(self.document.texts)
        for label, text in ((DocItemLabel.FORMULA, "F = 4 N"),
                            (DocItemLabel.FIELD_HEADING, "Service"),
                            (DocItemLabel.FIELD_VALUE, "Bearing")):
            self.document.add_text(label=label, text=text)
        inventory = fields(self.document)
        self.assertEqual([inventory[f"/texts/{i}/text"]["source"]
                          for i in range(original_count, original_count + 3)],
                         ["F = 4 N", "Service", "Bearing"])

    def test_strict_json_rejects_duplicate_root_and_nonfinite_numbers(self):
        for content in ('{"translated": {}, "translated": {}}', '{"value": NaN}'):
            self.patch_path.write_text(content, encoding="utf-8")
            with self.assertRaises(TranslationError):
                load_json(self.patch_path)


def synthetic_pdf(path: Path, page_count: int = 1) -> None:
    """A real PDF with an embedded, nonuniform bitmap; no OCR."""
    with pdfium.PdfDocument.new() as pdf:
        page = pdf.new_page(100, 100)
        pixels = Image.new("RGB", (12, 10), (20, 160, 240))
        pixels.paste((230, 40, 70), (0, 0, 6, 5))
        bitmap = pdfium.PdfBitmap.from_pil(pixels)
        try:
            image = pdfium.PdfImage.new(pdf)
            image.set_bitmap(bitmap)
            image.transform(pdfium.PdfMatrix(80, 0, 0, 80, 10, 10))
            page.insert_obj(image)
            page.gen_content()
            for _ in range(1, page_count):
                pdf.new_page(100, 100).close()
            pdf.save(path)
        finally:
            bitmap.close()
            pixels.close()
            page.close()


def one_page_document() -> DoclingDocument:
    payload = native_document().export_to_dict()
    payload["pages"] = {"1": payload["pages"][str(PAGE)]}
    for _, value in extraction._walk(payload):
        if isinstance(value, dict) and "page_no" in value:
            value["page_no"] = 1
        if isinstance(value, dict) and {"l", "t", "r", "b", "coord_origin"} <= value.keys():
            value["coord_origin"] = "BOTTOMLEFT"
    return DoclingDocument.model_validate(payload)


class WebpExtractionTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.source = self.root / "synthetic.pdf"
        synthetic_pdf(self.source)
        self.run = self.root / "run"

    def prepare(self):
        source, self.manifest, _, self.options, _, parser, decode = extraction._preflight(
            self.run, [1], False, source=self.source, schematic_pages=[])
        self.run.mkdir()
        save_rules_snapshot(self.run, DEFAULT_RULES, self.manifest)
        extraction._prepare_attempts(self.run, self.manifest, [1])
        self.entry = self.manifest["pages"]["1"]
        self.attempt = self.run / self.entry["raw_attempt"]
        self.diagnostics = extraction._source_pass(self.run, source, self.manifest, [1], parser, decode)
        self.assertEqual(self.entry["source_parse_status"], "success", self.diagnostics)
        parsed = SegmentedPdfPage.model_validate(load_json(self.attempt / "source-page.json"))
        self.assertTrue(parsed.bitmap_resources, "The synthetic PDF must exercise real bitmap extraction")
        document = one_page_document()
        # Both an unvisited picture and a missing-image crop must be serialized.
        hidden = document.add_picture(image=document.pages[1].image, prov=document.pictures[0].prov[0])
        document.body.children = [ref for ref in document.body.children if ref.cref != hidden.self_ref]
        crop = document.add_picture(prov=document.pictures[0].prov[0])
        self.assertIsNone(crop.image)
        document.tables[0].image = document.pages[1].image
        self.document = document
        self.converter = Mock()
        self.converter.convert.return_value = SimpleNamespace(
            status=SimpleNamespace(value="success"), errors=[], timings={}, confidence=None,
            pages=[Page(page_no=1, size=Size(width=100, height=100), parsed_page=parsed)],
            document=document,
        )

    def convert(self):
        with pdfium.PdfDocument(self.source) as pdf:
            extraction._conversion_page(
                self.run, self.source, pdf, self.entry, self.converter,
                sha256(self.source), self.diagnostics[1], self.options["standard"],
            )
        extraction._save_manifest(self.run, self.manifest)

    def snapshot(self, root=None):
        root = self.run if root is None else root
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def test_real_source_parser_and_conversion_export_only_webp(self):
        self.prepare()
        source_payload = load_json(self.attempt / "source-page.json")
        bitmap_refs = [item["image"] for item in source_payload["bitmap_resources"] if item.get("image")]
        self.assertTrue(bitmap_refs)
        for asset, ref in zip(self.diagnostics[1]["assets"], bitmap_refs):
            self.assertEqual(self.run / asset["path"], self.attempt / ref["uri"])
            self.assertEqual(asset["sha256"], sha256(self.attempt / ref["uri"]))
        self.convert()
        self.assertEqual(self.entry["extraction_status"], "complete", self.entry["errors"])
        self.assertEqual(verify_raw_entry(self.run, self.entry), [])
        self.converter.convert.assert_called_once_with(self.source, page_range=(1, 1), raises_on_error=False)
        self.assertTrue((self.run / "pages/page-0001/source.webp").is_file())
        self.assertTrue((self.attempt / "images/table-0000.webp").is_file())
        self.assertFalse(list(self.run.rglob("*.png")))
        for name, model in (("document.json", DoclingDocument), ("page.json", Page),
                            ("source-page.json", SegmentedPdfPage)):
            payload = load_json(self.attempt / name)
            model.model_validate(payload)
            self.assertNotIn("data:image/png", json.dumps(payload))
            self.assertEqual(extraction._check_images(
                payload, self.attempt / name, self.run, image_encoding=self.manifest["image_encoding"]), [])
        document_payload = load_json(self.attempt / "document.json")
        self.assertEqual(len(document_payload["pictures"]), 3)
        self.assertTrue(all(picture.get("image") for picture in document_payload["pictures"]))
        for original, exported in zip(self.document.pictures, document_payload["pictures"]):
            self.assertEqual(exported["self_ref"], original.self_ref)
            self.assertEqual(exported["prov"], original.model_dump(mode="json")["prov"])
        self.assertIsNone(self.document.pictures[-1].image, "Adapter must not mutate the original model")
        for relative, digest in self.entry["files"].items():
            self.assertEqual(sha256(self.run / relative), digest)
        original_bytes = self.snapshot()
        with self.assertRaises(FileExistsError):
            extraction._save_document(self.document, self.attempt / "document.json")
        self.assertEqual(self.snapshot(), original_bytes)
        moved = self.root / "moved"
        shutil.move(self.run, moved)
        self.assertEqual(verify_raw_entry(moved, self.entry), [])

    def test_completed_resume_skips_without_writing(self):
        self.prepare()
        self.convert()
        before = self.snapshot()
        self.assertEqual(resume_action(self.run, self.entry), "skip")
        self.assertEqual(extraction._preflight(self.run, [1], True)[2], [])
        self.assertEqual(self.snapshot(), before)
        historical = copy.deepcopy(self.manifest)
        historical["image_encoding"]["libwebp_version"] = "historical-version"
        atomic_json(self.run / "manifest.json", historical)
        before = self.snapshot()
        self.assertEqual(verify_raw_entry(self.run, self.entry), [])
        with self.assertRaisesRegex(ValueError, "image_encoding"):
            extraction._preflight(self.run, [1], True)
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_attempt_is_archived_without_rewriting(self):
        self.prepare()
        (self.attempt / "interrupted.log").write_bytes(b"partial attempt")
        before = self.snapshot(self.attempt)
        old_attempt = self.attempt
        self.assertEqual(resume_action(self.run, self.entry), "extract")
        self.assertEqual(extraction._preflight(self.run, [1], True)[2], [1])
        extraction._prepare_attempts(self.run, self.manifest, [1])
        self.assertEqual(Path(self.entry["raw_attempt"]).name, "attempt-0002")
        self.assertEqual(self.snapshot(old_attempt), before)
        history = self.entry["attempts"][-1]
        self.assertEqual(history["raw_attempt"], str(old_attempt.relative_to(self.run)))
        for relative, digest in history["files"].items():
            self.assertEqual(sha256(self.run / relative), digest)

    def test_legacy_changed_and_unknown_resume_profiles_fail_before_writes(self):
        self.prepare()
        profiles = [None, {**image_encoding(), "quality": 81},
                    {**image_encoding(), "format": "PNG"},
                    {**image_encoding(), "libwebp_version": "historical-version"}]
        for profile in profiles:
            with self.subTest(profile=profile):
                manifest = copy.deepcopy(self.manifest)
                manifest["pages"]["1"]["extraction_status"] = "complete"
                if profile is None:
                    manifest.pop("image_encoding")
                    expected = "Legacy PNG RUN is read-only; start a new WebP RUN"
                else:
                    manifest["image_encoding"] = profile
                    expected = None
                atomic_json(self.run / "manifest.json", manifest)
                before = self.snapshot()
                with self.assertRaises(ValueError) as error:
                    extraction._preflight(self.run, [1], True)
                if expected:
                    self.assertEqual(str(error.exception), expected)
                self.assertEqual(self.snapshot(), before)
        self.assertEqual(source_raster_name({"image_encoding": profiles[-1]}), "source.webp")

    def test_missing_codec_fails_before_output_creation(self):
        with patch.object(extraction, "image_encoding", side_effect=RuntimeError("WebP codec unavailable")):
            with self.assertRaisesRegex(RuntimeError, "WebP codec unavailable"):
                extraction._preflight(self.run, [1], False, source=self.source, schematic_pages=[])
        self.assertFalse(self.run.exists())

    def test_encoder_failure_is_failed_attempt_without_png_fallback(self):
        self.prepare()
        with patch("scripts.manual_images.encode_webp", side_effect=ValueError("encoder rejected pixels")):
            self.convert()
        self.assertEqual(self.entry["extraction_status"], "failed")
        self.assertEqual(self.entry["conversion_status"], "exception")
        self.assertIn("encoder rejected pixels", json.dumps(self.entry["errors"]))
        self.assertFalse(list(self.run.rglob("*.png")))
        self.assertFalse((self.run / "pages/page-0001/source.webp").exists())
        self.assertTrue((self.attempt / "result.json").is_file())

    def test_source_reuse_compares_new_render_and_never_overwrites(self):
        path = self.root / "source.webp"
        with pdfium.PdfDocument(self.source) as pdf:
            extraction._render_source(pdf, 1, path)
            original = path.read_bytes()
            extraction._render_source(pdf, 1, path)
            self.assertEqual(path.read_bytes(), original)
            wrong = self.root / "wrong.webp"
            save_webp(wrong, Image.new("RGB", (200, 200), "magenta"))
            path.write_bytes(wrong.read_bytes())
            mismatched = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "differs from fresh PDF render"):
                extraction._render_source(pdf, 1, path)
            self.assertEqual(path.read_bytes(), mismatched)
            path.unlink()
            path.symlink_to(wrong)
            with self.assertRaisesRegex(ValueError, "symlink"):
                extraction._render_source(pdf, 1, path)

    def test_new_run_rejects_png_carriers_and_corrupt_webp(self):
        self.prepare()
        self.convert()
        image_policy = self.manifest["image_encoding"]
        for filename in ("document.json", "page.json", "source-page.json"):
            payload = load_json(self.attempt / filename)
            for _, value in extraction._walk(payload):
                if isinstance(value, dict) and {"uri", "mimetype", "dpi", "size"} <= value.keys():
                    value["mimetype"] = "image/png"
                    break
            self.assertTrue(extraction._check_images(
                payload, self.attempt / filename, self.run, image_encoding=image_policy))
        document_path = self.attempt / "document.json"
        original_document = document_path.read_bytes()
        legacy = one_page_document().export_to_dict()
        atomic_json(document_path, legacy)
        self.assertTrue(validate_document(document_path, 1, self.run)["errors"])
        png = io.BytesIO()
        Image.new("RGB", (100, 100), "white").save(png, format="PNG")
        disguised = self.attempt / "images/disguised.webp"
        disguised.write_bytes(png.getvalue())
        ref = legacy["pages"]["1"]["image"]
        ref.update(mimetype="image/webp", uri="images/disguised.webp")
        self.assertTrue(extraction._check_images(
            {"image": ref}, document_path, self.run, image_encoding=image_policy))
        ref["uri"] = "data:image/webp;base64," + base64.b64encode(png.getvalue()).decode("ascii")
        self.assertTrue(extraction._check_images(
            {"image": ref}, document_path, self.run, image_encoding=image_policy))
        document_path.write_bytes(original_document)
        disguised.unlink()
        # Isolate each inventory failure: native JSON and all other files remain valid.
        for name, data, message in (
            ("unreferenced.png", png.getvalue(), "non-WebP raster"),
            ("corrupt.webp", b"not an image", "cannot identify image"),
            ("disguised.webp", png.getvalue(), "suffix/format mismatch"),
        ):
            with self.subTest(inventory=name):
                path = self.attempt / name
                path.write_bytes(data)
                relative = str(path.relative_to(self.run))
                self.entry["files"][relative] = sha256(path)
                errors = verify_raw_entry(self.run, self.entry)
                self.assertTrue(any(message in error for error in errors), errors)
                path.unlink()
                del self.entry["files"][relative]

    def test_image_reference_suffix_must_match_webp_bytes(self):
        self.prepare()
        self.convert()
        path = self.attempt / "document.json"
        payload = load_json(path)
        ref = payload["pages"]["1"]["image"]
        wrong_path = self.attempt / "images/wrong.png"
        wrong_path.write_bytes((self.attempt / ref["uri"]).read_bytes())
        ref["uri"] = "images/wrong.png"
        self.assertTrue(extraction._check_images(
            payload, path, self.run, image_encoding=self.manifest["image_encoding"]))

    def test_source_parser_encoder_failure_is_recorded_without_png(self):
        source, manifest, _, _, _, parser, decode = extraction._preflight(
            self.run, [1], False, source=self.source, schematic_pages=[])
        self.run.mkdir()
        save_rules_snapshot(self.run, DEFAULT_RULES, manifest)
        extraction._prepare_attempts(self.run, manifest, [1])
        with patch("scripts.manual_images.encode_webp", side_effect=ValueError("source encoder failure")):
            diagnostics = extraction._source_pass(self.run, source, manifest, [1], parser, decode)
        entry = manifest["pages"]["1"]
        self.assertEqual(entry["source_parse_status"], "exception")
        self.assertIn("source encoder failure", json.dumps(diagnostics))
        attempt = self.run / entry["raw_attempt"]
        self.assertFalse((attempt / "source-page.json").exists())
        self.assertTrue((attempt / "source-result.json").is_file())
        self.assertFalse(list(self.run.rglob("*.png")))

    def test_manifest_read_errors_are_not_legacy_fallbacks(self):
        self.run.mkdir()
        self.assertIsNone(extraction._run_image_encoding(self.run))
        (self.run / "manifest.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            extraction._run_image_encoding(self.run)
        with patch.object(extraction, "read_json", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                extraction._run_image_encoding(self.run)

    def test_experiment_embedded_export_and_all_native_images_checked(self):
        output = self.root / "experiment"
        document = one_page_document()
        hidden = document.add_picture(image=document.pages[1].image, prov=document.pictures[0].prov[0])
        document.body.children = [ref for ref in document.body.children if ref.cref != hidden.self_ref]
        result = SimpleNamespace(status=SimpleNamespace(value="success"), errors=[], document=document)
        converter = Mock()
        converter.convert.return_value = result
        with (patch.object(experiment, "preflight", return_value=self.source),
              patch.object(experiment, "SAMPLE", {1: ("Crankshaft",)}),
              patch.object(experiment, "DocumentConverter", return_value=converter),
              patch("sys.argv", ["docling_complex_pages", "--output", str(output)]),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(experiment.main(), 0)
        report = load_json(output / "report.json")
        self.assertEqual(report["image_encoding"], image_encoding())
        path = output / "page-0001.json"
        payload = load_json(path)
        DoclingDocument.model_validate(payload)
        refs = [value for _, value in extraction._walk(payload)
                if isinstance(value, dict) and {"uri", "mimetype", "dpi", "size"} <= value.keys()]
        self.assertGreaterEqual(len(refs), 3)
        self.assertTrue(all(ref["uri"].startswith("data:image/webp;base64,") for ref in refs))
        self.assertTrue(report["pages"][0]["checks"]["all_images_valid"])
        self.assertFalse(list(output.rglob("*.png")))
        payload["pictures"][-1]["image"] = document.pictures[-1].image.model_dump(mode="json")
        atomic_json(path, payload)
        with patch.object(experiment, "SAMPLE", {1: ("Crankshaft",)}):
            self.assertFalse(experiment.check_export(path, 1)["all_images_valid"])

    def test_experiment_codec_failure_precedes_output(self):
        output = self.root / "experiment"
        with (patch.object(experiment, "preflight", return_value=self.source),
              patch.object(experiment, "image_encoding", side_effect=RuntimeError("codec unavailable")),
              patch("sys.argv", ["docling_complex_pages", "--output", str(output)]),
              contextlib.redirect_stderr(io.StringIO()),
              self.assertRaises(SystemExit)):
            experiment.main()
        self.assertFalse(output.exists())


class PageSelectionTest(unittest.TestCase):
    def test_resume_profiles_compare_native_sets_but_reject_changed_settings(self):
        profiles = _configuration()[0]["profiles"]
        reordered = copy.deepcopy(profiles)
        for profile in reordered.values():
            profile["chart_extraction_options"]["model_spec"]["supported_engines"].reverse()
        self.assertTrue(_profiles_equal(profiles, reordered))
        reordered["standard"]["ocr_options"]["force_full_page_ocr"] = None
        self.assertTrue(_profiles_equal(profiles, reordered))
        changed_mode = copy.deepcopy(reordered)
        changed_mode["standard"]["ocr_options"]["mode"] = "full_page"
        changed_mode["standard"]["ocr_options"]["force_full_page_ocr"] = None
        self.assertFalse(_profiles_equal(profiles, changed_mode))
        reordered["standard"]["images_scale"] = 3.0
        self.assertFalse(_profiles_equal(profiles, reordered))
        changed_backend = copy.deepcopy(profiles)
        changed_backend["standard"]["ocr_options"]["backend"] = "onnxruntime"
        self.assertFalse(_profiles_equal(profiles, changed_backend))
        changed_matching = copy.deepcopy(profiles)
        changed_matching["standard"]["table_structure_options"]["do_cell_matching"] = False
        self.assertFalse(_profiles_equal(profiles, changed_matching))

    def test_strict_pages(self):
        self.assertEqual(parse_pages(None, 757), list(range(1, 758)))
        self.assertEqual(parse_pages("1,30,36-37,730-737", 757), [1, 30, 36, 37, *range(730, 738)])
        for spec in ("", "0", "758", "1,", "3-2", "1-758", "1,1", "1-3,2", "-1", "x", "1--2"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                parse_pages(spec, 757)

    def test_pages_use_actual_manual_boundary(self):
        self.assertEqual(parse_pages(None, 1), [1])
        self.assertEqual(parse_pages("1,758-760", 760), [1, 758, 759, 760])
        self.assertEqual(parse_pages("900", 900), [900])
        for spec, count in (("2", 1), ("1-3", 2), ("761", 760), ("901", 900)):
            with self.subTest(spec=spec, count=count), self.assertRaises(ValueError):
                parse_pages(spec, count)

    def test_failed_attempts_remain_and_new_path_is_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            page = Path(temporary) / "page-0036"
            first = next_attempt(page)
            self.assertEqual(first, page / "raw" / "attempt-0001")
            self.assertFalse(first.exists())
            first.mkdir(parents=True)
            (first / "conversion.log").write_text("interrupted", encoding="utf-8")
            next_path = next_attempt(page)
            self.assertEqual(next_path, page / "raw" / "attempt-0002")
            self.assertFalse(next_path.exists())
            self.assertEqual((first / "conversion.log").read_text(), "interrupted")
            self.assertEqual(resume_action(Path(temporary), {"page_no": PAGE, "conversion_status": "exception",
                                                           "source_parse_status": "success", "raw_attempt": str(first)}), "extract")

    def test_completed_resume_skips_and_corrupt_raw_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            page_dir = run / "pages" / "page-0036"
            attempt = next_attempt(page_dir)
            attempt.mkdir(parents=True)
            bbox = BoundingBox(l=0, t=100, r=100, b=0)
            geometry = PdfPageGeometry(
                angle=0, boundary_type=PdfPageBoundaryType.MEDIA_BOX,
                rect=BoundingRectangle(r_x0=0, r_y0=0, r_x1=100, r_y1=0,
                                       r_x2=100, r_y2=100, r_x3=0, r_y3=100),
                art_bbox=bbox, bleed_bbox=bbox, crop_bbox=bbox,
                media_bbox=bbox, trim_bbox=bbox,
            )
            source = SegmentedPdfPage(dimension=geometry, char_cells=[],
                                      word_cells=[], textline_cells=[])
            native_page = Page(page_no=PAGE, size=Size(width=100, height=100),
                               parsed_page=source)
            atomic_json(attempt / "document.json", native_document().export_to_dict())
            atomic_json(attempt / "page.json", native_page.model_dump(mode="json"))
            atomic_json(attempt / "source-page.json", source.model_dump(mode="json"))
            atomic_json(attempt / "marked-content.json", [])
            atomic_json(attempt / "result.json", {
                "page_no": PAGE, "conversion_status": "success", "source_parse_status": "success",
                "assets": [], "checks": {"errors": [], "findings": []},
            })
            (attempt / "conversion.log").write_text("Synthetic native fixture; no OCR executed.\n", encoding="utf-8")
            Image.new("RGB", (100, 100), "white").save(page_dir / "source.png")
            entry = {
                "page_no": PAGE, "conversion_status": "success", "source_parse_status": "success",
                "extraction_status": "complete", "raw_attempt": str(attempt.relative_to(run)),
                "files": {str(path.relative_to(run)): sha256(path)
                          for path in [*attempt.iterdir(), page_dir / "source.png"]},
            }
            self.assertEqual(verify_raw_entry(run, entry), [])
            before = {str(path): path.read_bytes() for path in attempt.iterdir()}
            self.assertEqual(resume_action(run, entry), "skip")
            self.assertEqual({str(path): path.read_bytes() for path in attempt.iterdir()}, before)
            self.assertFalse((page_dir / "raw" / "attempt-0002").exists())
            damaged = attempt / "document.json"
            damaged.write_bytes(damaged.read_bytes() + b"\n")
            corrupt_bytes = damaged.read_bytes()
            with self.assertRaises(ValueError):
                resume_action(run, entry)
            self.assertEqual(damaged.read_bytes(), corrupt_bytes)
            self.assertFalse((page_dir / "raw" / "attempt-0002").exists())



class WorkflowHelpersTest(unittest.TestCase):
    def test_data_findings_extended_rules(self):
        from scripts.manual_translation import data_findings
        self.assertEqual(data_findings("See Fig. 5.2.14 for details", "См. Рис. 5.2.14 для деталей", "/texts/0/text"), [])
        self.assertTrue(data_findings("See Fig. 5.2.14 for details", "См. схему 5.2.14", "/texts/0/text"))
        self.assertEqual(data_findings("Refer ______", "См. ______", "/texts/0/text"), [])
        self.assertTrue(data_findings("Refer ______", "См. 12", "/texts/0/text"))
        self.assertEqual(data_findings("WARNING: Hot oil", "ПРЕДУПРЕЖДЕНИЕ: Горячее масло", "/texts/0/text"), [])
        self.assertTrue(data_findings("WARNING: Hot oil", "ВНИМАНИЕ: Горячее масло", "/texts/0/text"))

    def test_admonition_categories_are_line_labels_not_prose(self):
        cell = "/tables/0/data/table_cells/43/text"
        text = "/texts/0/text"
        self.assertEqual(data_findings(
            "Low Fuel Warning", "Предупреждение о низком уровне топлива", cell), [])
        self.assertEqual(data_findings(
            "Note the clearance.", "Обратите внимание на зазор.", text), [])
        self.assertEqual(data_findings(
            "Checks\n  Note: Hot oil", "Проверки\n  Примечание: Горячее масло", text), [])
        for source, translated in (
            ("CAUTION", "Горячее масло"),
            ("Checks\n  Note: Hot oil", "Проверки\n  Внимание: Горячее масло"),
            ("Checks", "Проверки\nПРЕДУПРЕЖДЕНИЕ"),
        ):
            with self.subTest(source=source, translated=translated):
                self.assertIn("admonition category", " ".join(data_findings(source, translated, text)))

    def test_apply_batch_atomic_rollback_and_success(self):
        from scripts.manual_context import source_identity
        from scripts.manual_translation import TranslationError, apply_batch, inventory_page
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "manual.pdf"
            synthetic_pdf(source, 2)
            run = root / "run"
            manifest = {
                "kind": "native-manual", "schema_version": 2, **source_identity(source),
                "profile_assignment": {"schematic": [], "otherwise": "standard"},
                "profiles": {"standard": {"do_ocr": False}},
                "target_pages": [1, 2], "pages": {}, **rules_identity(DEFAULT_RULES),
            }
            save_rules_snapshot(run, DEFAULT_RULES, manifest)
            doc = native_document()
            for n in (1, 2):
                pdir = run / "pages" / f"page-{n:04d}"
                pdir.mkdir(parents=True)
                payload = doc.export_to_dict()
                payload["pages"][str(n)] = payload["pages"].pop(str(PAGE))
                payload["pages"][str(n)]["page_no"] = n
                for col in ("texts", "tables", "pictures"):
                    for node in payload[col]:
                        for prov in node["prov"]:
                            prov["page_no"] = n
                atomic_json(pdir / "en.json", payload)
                (pdir / "review.md").write_text("Reviewed\n", encoding="utf-8")
                (pdir / "corrections.md").write_text("None\n", encoding="utf-8")
                manifest["pages"][str(n)] = {
                    "page_no": n, "profile": "standard", "extraction_review": "verified",
                    "reviewed_en_sha256": sha256(pdir / "en.json"),
                    "review_report_sha256": sha256(pdir / "review.md"),
                    "review_method": "self", "source_blocked_pointers": {},
                }
            atomic_json(run / "manifest.json", manifest)
            for n in (1, 2):
                inventory_page(run, n)

            patch_dir = root / "patches"
            for n in (1, 2):
                (patch_dir / f"page-{n:04d}").mkdir(parents=True)
                cov = json.loads((run / "pages" / f"page-{n:04d}" / "coverage.json").read_text(encoding="utf-8"))
                base_patch = json.loads((run / "pages" / f"page-{n:04d}" / "translation.json").read_text(encoding="utf-8"))
                translated = {
                    p: m["source"].replace("Fig.", "Рис.").replace("WARNING", "ПРЕДУПРЕЖДЕНИЕ")
                    for p, m in cov["fields"].items() if m["source"]
                }
                patch = {
                    "en_sha256": cov["en_sha256"] if n == 1 else "0" * 64,
                    "translation_rules_sha256": cov["translation_rules_sha256"],
                    "translated": translated,
                    "unchanged": base_patch["unchanged"],
                    "blocked": {},
                }
                atomic_json(patch_dir / f"page-{n:04d}" / "translation.json", patch)

            with self.assertRaises(TranslationError):
                apply_batch(run, patch_dir, [1, 2])
            self.assertFalse((run / "pages" / "page-0001" / "ru.json").exists())
            self.assertFalse((run / "pages" / "page-0002" / "ru.json").exists())

            p2 = json.loads((patch_dir / "page-0002" / "translation.json").read_text(encoding="utf-8"))
            cov2 = json.loads((run / "pages" / "page-0002" / "coverage.json").read_text(encoding="utf-8"))
            p2["en_sha256"] = cov2["en_sha256"]
            atomic_json(patch_dir / "page-0002" / "translation.json", p2)
            applied = apply_batch(run, patch_dir, [1, 2])
            self.assertEqual(len(applied), 2)
            self.assertTrue((run / "pages" / "page-0001" / "ru.json").is_file())
            self.assertTrue((run / "pages" / "page-0002" / "ru.json").is_file())

    def test_init_en_crop_raw_audit_and_verify_pages(self):
        from contextlib import redirect_stdout
        from scripts.manual_context import source_identity
        from scripts.docling_manual import crop_region, init_en, raw_audit, verify
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "manual.pdf"
            synthetic_pdf(source, 2)
            run = root / "run"
            manifest = {
                "kind": "native-manual", "schema_version": 2, **source_identity(source),
                "profile_assignment": {"schematic": [], "otherwise": "standard"},
                "profiles": {"standard": {"do_ocr": False}},
                "target_pages": [1, 2], "pages": {},
                "source_annotations": None,
            }
            annotations = run / "source-annotations.json"
            atomic_json(annotations, None)
            manifest["source_annotations"] = {
                "path": annotations.name, "sha256": sha256(annotations), "status": "absent",
                "source_sha256": manifest["source_sha256"], "reason": "No annotations",
            }
            doc = native_document()
            for n in (1, 2):
                pdir = run / "pages" / f"page-{n:04d}"
                attempt = next_attempt(pdir)
                attempt.mkdir(parents=True)
                payload = doc.export_to_dict()
                payload["pages"][str(n)] = payload["pages"].pop(str(PAGE))
                payload["pages"][str(n)]["page_no"] = n
                for col in ("texts", "tables", "pictures"):
                    for node in payload[col]:
                        for prov in node["prov"]:
                            prov["page_no"] = n
                if n == 2:
                    payload["texts"] = []
                    payload["body"]["children"] = [c for c in payload["body"]["children"] if not c["$ref"].startswith("#/texts/")]
                bbox = BoundingBox(l=0, t=100, r=100, b=0)
                geometry = PdfPageGeometry(
                    angle=0, boundary_type=PdfPageBoundaryType.MEDIA_BOX,
                    rect=BoundingRectangle(r_x0=0, r_y0=0, r_x1=100, r_y1=0,
                                           r_x2=100, r_y2=100, r_x3=0, r_y3=100),
                    art_bbox=bbox, bleed_bbox=bbox, crop_bbox=bbox,
                    media_bbox=bbox, trim_bbox=bbox,
                )
                source_seg = SegmentedPdfPage(dimension=geometry, char_cells=[], word_cells=[], textline_cells=[])
                native_page = Page(page_no=n, size=Size(width=100, height=100), parsed_page=source_seg)
                atomic_json(attempt / "document.json", payload)
                atomic_json(attempt / "page.json", native_page.model_dump(mode="json"))
                atomic_json(attempt / "source-page.json", source_seg.model_dump(mode="json"))
                atomic_json(attempt / "marked-content.json", [])
                atomic_json(attempt / "result.json", {
                    "page_no": n, "source_sha256": manifest["source_sha256"], "profile": "standard",
                    "pipeline_options": {"do_ocr": False},
                    "conversion_status": "success", "source_parse_status": "success",
                    "confidence": {"ocr_score": 0.5 if n == 2 else 0.99},
                    "assets": [], "checks": {"errors": [], "findings": []},
                })
                (attempt / "conversion.log").write_text("ok\n", encoding="utf-8")
                Image.new("RGB", (200, 200), "white").save(pdir / "source.png")
                manifest["pages"][str(n)] = {
                    "page_no": n, "profile": "standard",
                    "conversion_status": "success", "source_parse_status": "success",
                    "extraction_status": "complete", "extraction_review": "pending",
                    "raw_attempt": str(attempt.relative_to(run)),
                    "files": {str(p.relative_to(run)): sha256(p) for p in [*attempt.iterdir(), pdir / "source.png"]},
                }
            atomic_json(run / "manifest.json", manifest)

            self.assertEqual(init_en(run, "1"), 0)
            self.assertTrue((run / "pages" / "page-0001" / "en.json").is_file())
            self.assertTrue((run / "pages" / "page-0001" / "corrections.md").is_file())
            self.assertEqual(json.loads((run / "manifest.json").read_text())["pages"]["1"]["extraction_review"], "pending")
            with self.assertRaises(FileExistsError):
                init_en(run, "1")

            crop_out = root / "crop.png"
            self.assertEqual(crop_region(run, 1, crop_out, bbox="10,90,60,40", coord_origin="BOTTOMLEFT", padding=0, scale=2.0), 0)
            with Image.open(crop_out) as im:
                self.assertEqual(im.size, (200, 200))

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(raw_audit(run), 0)
            audit_json = json.loads(buf.getvalue())
            self.assertEqual(audit_json["priority_pages"][0]["page_no"], 2)

            vbuf = io.StringIO()
            with redirect_stdout(vbuf):
                self.assertEqual(verify(run, stage="raw", pages_spec="1"), 0)
            vjson = json.loads(vbuf.getvalue())
            self.assertEqual(vjson["scope"], "subset")
            self.assertEqual(vjson["selected_pages"], [1])

if __name__ == "__main__":
    unittest.main()
