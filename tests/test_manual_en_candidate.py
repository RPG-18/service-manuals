"""Tiny offline candidate contract tests; no OCR, translation or runtime workers."""
import base64
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ImageRef, ProvenanceItem, Size, TableCell, TableData
from scripts.docling_manual import atomic_json, sha256, validate_document
from scripts.manual_en_candidate import validate_candidate
from scripts.manual_en_materials import image_index
from scripts.manual_review import DEFAULT_RULES, rules_identity, save_rules_snapshot
from scripts.manual_context import source_identity
from tests.test_manual_artifacts import synthetic_pdf


class CandidateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "run"
        self.page = self.run / "pages/page-0001"
        self.page.mkdir(parents=True)
        self.logical = self.page / "en.json"
        self.worker = self.run / "jobs/one/candidate.json"
        self.record_dir = self.run / "records/one"
        self.source = self.root / "source.pdf"
        synthetic_pdf(self.source, 2)
        self.manifest = {"kind": "native-manual", "schema_version": 2,
                         **source_identity(self.source), **rules_identity(DEFAULT_RULES),
                         "target_pages": [1, 2],
                         "pages": {"1": {"page_no": 1}, "2": {"page_no": 2}}}
        save_rules_snapshot(self.run, DEFAULT_RULES, self.manifest)
        atomic_json(self.run / "manifest.json", self.manifest)
        image = Image.new("RGB", (8, 8), "white")
        self.asset = self.page / "image.png"
        image.save(self.asset)
        document = DoclingDocument(name="Candidate fixture")
        document.add_page(page_no=1, size=Size(width=8, height=8), image=ImageRef.from_pil(image, dpi=72))
        document.add_text(label=DocItemLabel.TEXT, text="Bad", orig="Bad",
                          prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=8, r=8, b=0), charspan=(0, 3)))
        self.baseline = document.export_to_dict()
        self.baseline["pages"]["1"]["image"]["uri"] = "image.png"
        self.baseline_path = self.run / "jobs/one/baseline.json"
        atomic_json(self.baseline_path, self.baseline)
        self.raw = self.page / "raw.json"
        atomic_json(self.raw, self.baseline)
        self.corrections = self.page / "corrections.md"
        self.old = b"Original audit\r\nexact bytes, no final newline"
        self.corrections.write_bytes(self.old)
        self.images = image_index(self.run, self.baseline, self.logical)
        files = {path.relative_to(self.run).as_posix(): sha256(path)
                 for path in (self.baseline_path, self.raw, self.corrections, self.asset)}
        self.view = {"header": {"page_no": 1, "stage": "en_prepare", "packet_id": "packet",
                     "revision_id": "revision", "native_path": self.rel(self.baseline_path),
                     "native_sha256": sha256(self.baseline_path), "logical_document_path": self.rel(self.logical),
                     "raw_path": self.rel(self.raw), "raw_sha256": sha256(self.raw),
                     "source_sha256": self.manifest["source_sha256"],
                     "corrections_path": self.rel(self.corrections), "corrections_sha256": sha256(self.corrections)},
                     "scope": {"source_to_native": ["page"]}, "inventory": {"/texts/0/text": {}},
                     "objects": {"#/texts/0": self.baseline["texts"][0]}, "images": self.images,
                     "evidence": {"source": {"path": self.rel(self.raw), "sha256": sha256(self.raw)}},
                     "snapshot": {"files": files, "entries": {"1": copy.deepcopy(self.manifest["pages"]["1"])}, "resource_bindings": {},
                                  "source_sha256": self.manifest["source_sha256"],
                                  "rules_sha256": self.manifest["translation_rules_sha256"]}}
        self.finding = {"id": "f1", "target": {"kind": "field", "pointer": "/texts/0/text"},
                        "category": "extraction_error", "severity": "major", "status": "open",
                        "explanation": "Source says New", "evidence_ids": ["source"],
                        "recheck": "Source raster confirms New", "resolution": None}
        self.change = {"target": {"kind": "field", "pointer": "/texts/0/text"},
                       "before": "Bad", "after": "New", "basis": "source_verified", "source_region": "page",
                       "evidence_ids": ["source"], "explanation": "Read from source", "finding_ids": ["f1"]}
        self.reply = {"kind": "native-en-candidate", "schema_version": 1, "job": "j1", "attempt": 1,
                      "packet_id": "packet", "revision_id": "revision", "page_no": 1,
                      "candidate_path": self.rel(self.worker), "changes": [self.change]}
        self.candidate = copy.deepcopy(self.baseline)
        self.candidate["texts"][0]["text"] = "New"

    def rel(self, path):
        return path.relative_to(self.run).as_posix()

    def accept(self, reply=None, findings=None):
        atomic_json(self.worker, self.candidate)
        return validate_candidate(self.run, self.reply if reply is None else reply, self.view,
                                  job="j1", attempt=1, candidate_path=self.worker, record_dir=self.record_dir,
                                  preparer_worker_id="preparer",
                                  findings=[self.finding] if findings is None else findings)

    def _save_baseline(self):
        atomic_json(self.baseline_path, self.baseline)
        digest = sha256(self.baseline_path)
        self.view["header"]["native_sha256"] = digest
        self.view["snapshot"]["files"][self.rel(self.baseline_path)] = digest
        self.view["images"] = image_index(self.run, self.baseline, self.logical)

    def _blocker_fixture(self):
        document = DoclingDocument.model_validate(self.baseline)
        document.add_text(label=DocItemLabel.TEXT, text="Bad", orig="Bad",
                          prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=7, r=7, b=1),
                                              charspan=(0, 3)))
        self.baseline = document.export_to_dict()
        self._save_baseline()
        self.candidate = copy.deepcopy(self.baseline)
        self.finding["target"] = {"kind": "region", "pointer": "page"}

    def _array_journal(self, key):
        self.reply["changes"] = [
            {**self.change, "target": {"kind": "object", "pointer": "/" + key},
             "before": self.baseline[key], "after": self.candidate[key]}]

    def test_blocker_identity_rejects_same_text_provenance_swap(self):
        self._blocker_fixture()
        self.candidate["texts"].reverse()
        for index, item in enumerate(self.candidate["texts"]):
            item["self_ref"] = "#/texts/" + str(index)
        self.candidate["texts"][1]["text"] = "New"
        self._array_journal("texts")
        for category in ("source_error", "unreadable"):
            for kind, pointer in (("field", "/texts/0/text"), ("object", "#/texts/0")):
                with self.subTest(category=category, kind=kind):
                    blocked = {**self.finding, "id": "blocked", "category": category,
                               "target": {"kind": kind, "pointer": pointer}}
                    with self.assertRaisesRegex(ValueError, "source_error/unreadable"):
                        self.accept(findings=[self.finding, blocked])

    def test_blocker_identity_rejects_removal_and_ambiguous_duplicates(self):
        self._blocker_fixture()
        self.baseline["texts"][1] = copy.deepcopy(self.baseline["texts"][0])
        self.baseline["texts"][1]["self_ref"] = "#/texts/1"
        self._save_baseline()
        for operation in ("remove", "ambiguous_edit"):
            self.candidate = copy.deepcopy(self.baseline)
            if operation == "remove":
                self.candidate["texts"].pop()
            else:
                self.candidate["texts"][1]["text"] = "New"
            self._array_journal("texts")
            for category in ("source_error", "unreadable"):
                with self.subTest(operation=operation, category=category):
                    blocked = {**self.finding, "id": "blocked", "category": category,
                               "target": {"kind": "field", "pointer": "/texts/0/text"}}
                    with self.assertRaisesRegex(ValueError, "Ambiguous source_error/unreadable"):
                        self.accept(findings=[self.finding, blocked])

    def test_blocker_identity_allows_unrelated_field_and_array_append(self):
        self._blocker_fixture()
        self.candidate["texts"][1]["text"] = "New"
        self.candidate["texts"][0]["orig"] = "Independent correction"
        self._array_journal("texts")
        blocked = {**self.finding, "id": "blocked", "category": "unreadable",
                   "target": {"kind": "field", "pointer": "/texts/0/text"}}
        record = self.accept(findings=[self.finding, blocked])
        self.assertEqual(record["changes"][0]["after"][0]["text"], "Bad")

    def _context_fixture(self):
        context = self.run / "pages/page-0002/en.json"
        payload = copy.deepcopy(self.baseline)
        payload["pages"]["2"] = payload["pages"].pop("1")
        payload["pages"]["2"]["page_no"] = 2
        payload["pages"]["2"]["image"]["uri"] = "../page-0001/image.png"
        for item in payload["texts"]:
            for provenance in item["prov"]:
                provenance["page_no"] = 2
        atomic_json(context, payload)
        self.manifest["pages"]["2"] = {"page_no": 2, "translation_review": "pending"}
        self.view["snapshot"]["entries"]["2"] = copy.deepcopy(self.manifest["pages"]["2"])
        self.view["snapshot"]["files"][self.rel(context)] = sha256(context)
        atomic_json(self.run / "manifest.json", self.manifest)
        return context

    def test_context_ru_metadata_progress_does_not_stale_candidate(self):
        self._context_fixture()
        self.manifest["pages"]["2"].update(translation_review="verified", translation_status="complete")
        atomic_json(self.run / "manifest.json", self.manifest)
        self.assertEqual(self.accept()["validation"], {"errors": [], "findings": []})

    def test_context_bytes_and_target_metadata_remain_strict(self):
        context = self._context_fixture()
        original = context.read_bytes()
        context.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "Stale input"):
            self.accept()
        context.write_bytes(original)
        self.manifest["pages"]["1"]["translation_review"] = "verified"
        atomic_json(self.run / "manifest.json", self.manifest)
        with self.assertRaisesRegex(ValueError, "Stale page entry"):
            self.accept()

    def test_optional_picture_image_restoration_uses_explicit_owner_finding(self):
        self._picture_edit("add")
        complete = copy.deepcopy(self.baseline)
        for absent in (False, True):
            with self.subTest(absent=absent):
                self.baseline = copy.deepcopy(complete)
                if absent:
                    self.baseline["pictures"][0].pop("image")
                else:
                    self.baseline["pictures"][0]["image"] = None
                self._save_baseline()
                self.candidate = copy.deepcopy(complete)
                self.finding["target"] = {"kind": "object", "pointer": "#/pictures/0"}
                self.reply["changes"] = [
                    {**self.change, "target": {"kind": "object", "pointer": "/pictures/0"},
                     "before": self.baseline["pictures"][0], "after": self.candidate["pictures"][0]}]
                self.record_dir = self.run / ("records/absent" if absent else "records/null")
                record = self.accept()
                self.assertEqual(len(record["images"]["occurrences"]), 3)

    def test_compound_array_image_repair_requires_selected_retained_owner_finding(self):
        self._picture_edit("add_front")
        # Distinct provenance makes the retained owner association unambiguous,
        # independently of its image bytes and renumbered self_ref.
        self.baseline["pictures"][0]["prov"][0]["bbox"]["l"] = 1
        self.candidate["pictures"][1]["prov"][0]["bbox"]["l"] = 1
        self._save_baseline()
        self.candidate["pictures"][1]["image"] = ImageRef.from_pil(
            Image.new("RGB", (8, 8), "blue"), dpi=72).model_dump(mode="json")
        self.reply["changes"][0].update(before=self.baseline["pictures"], after=self.candidate["pictures"])
        owner = {**self.finding, "id": "owner",
                 "target": {"kind": "object", "pointer": "#/pictures/0"}}
        with self.assertRaisesRegex(ValueError, "specific source-verified image"):
            self.accept(findings=[self.finding, owner])
        self.reply["changes"][0]["finding_ids"] = ["f1", "owner"]
        record = self.accept(findings=[self.finding, owner])
        retained = next(item for item in record["images"]["occurrences"]
                        if item["pointer"] == "/pictures/1/image")
        self.assertNotEqual(retained["sha256"], next(
            item["sha256"] for item in self.view["images"]["occurrences"]
            if item["pointer"] == "/pictures/0/image"))

    def test_blocker_identity_allows_independent_structural_append(self):
        self._blocker_fixture()
        document = DoclingDocument.model_validate(self.baseline)
        document.add_text(label=DocItemLabel.TEXT, text="Added", orig="Added",
                          prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=2, t=6, r=6, b=2),
                                              charspan=(0, 5)))
        self.candidate = document.export_to_dict()
        self.reply["changes"] = [
            {**self.change, "target": {"kind": "object", "pointer": "/" + key},
             "before": self.baseline[key], "after": self.candidate[key]}
            for key in ("texts", "body")]
        blocked = {**self.finding, "id": "blocked", "category": "source_error",
                   "target": {"kind": "object", "pointer": "#/texts/0"}}
        record = self.accept(findings=[self.finding, blocked])
        self.assertEqual(len(record["changes"][0]["after"]), 3)

    def _table_baseline(self):
        document = DoclingDocument.model_validate(self.baseline)
        document.add_table(
            data=TableData(num_rows=1, num_cols=2, table_cells=[
                TableCell(text="Bad", row_span=1, col_span=1, start_row_offset_idx=0,
                          end_row_offset_idx=1, start_col_offset_idx=col, end_col_offset_idx=col + 1)
                for col in range(2)]),
            prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=8, r=8, b=0), charspan=(0, 0)))
        self.baseline = document.export_to_dict()
        self._save_baseline()
        self.candidate = copy.deepcopy(self.baseline)

    def test_nested_cell_blocker_identity_rejects_swap(self):
        self._table_baseline()
        cells = self.candidate["tables"][0]["data"]["table_cells"]
        cells.reverse()
        cells[1]["text"] = "New"
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        self._array_journal("tables")
        for category in ("source_error", "unreadable"):
            for kind, suffix in (("field", "/text"), ("object", "")):
                with self.subTest(category=category, kind=kind):
                    blocked = {**self.finding, "id": "blocked", "category": category,
                               "target": {"kind": kind, "pointer": "/tables/0/data/table_cells/0" + suffix}}
                    with self.assertRaisesRegex(ValueError, "source_error/unreadable"):
                        self.accept(findings=[self.finding, blocked])

    def test_blocked_cell_allows_independent_header_and_grid_repair(self):
        self._table_baseline()
        document = DoclingDocument.model_validate(self.baseline)
        document.tables[0].data.table_cells[0].column_header = True
        self.candidate = document.export_to_dict()
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        self._array_journal("tables")
        for category in ("source_error", "unreadable"):
            with self.subTest(category=category):
                blocked = {**self.finding, "id": "blocked", "category": category,
                           "target": {"kind": "field", "pointer": "/tables/0/data/table_cells/1/text"}}
                self.record_dir = self.run / ("records/header-" + category)
                record = self.accept(findings=[self.finding, blocked])
                data = json.loads((self.run / record["candidate_path"]).read_bytes())["tables"][0]["data"]
                self.assertTrue(data["table_cells"][0]["column_header"])
                self.assertTrue(data["grid"][0][0]["column_header"])
                self.assertEqual(data["table_cells"][1], self.baseline["tables"][0]["data"]["table_cells"][1])
                self.assertEqual(record["validation"], {"errors": [], "findings": []})

    def test_blocked_cell_rejects_whole_table_provenance_swap(self):
        self._table_baseline()
        document = DoclingDocument.model_validate(self.baseline)
        document.add_table(data=copy.deepcopy(document.tables[0].data),
                           prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=7, r=7, b=1),
                                               charspan=(0, 0)))
        self.baseline = document.export_to_dict()
        self._save_baseline()
        self.candidate = copy.deepcopy(self.baseline)
        self.candidate["tables"].reverse()
        for index, table in enumerate(self.candidate["tables"]):
            table["self_ref"] = "#/tables/" + str(index)
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        self._array_journal("tables")
        for category in ("source_error", "unreadable"):
            with self.subTest(category=category):
                blocked = {**self.finding, "id": "blocked", "category": category,
                           "target": {"kind": "field", "pointer": "/tables/0/data/table_cells/1/text"}}
                with self.assertRaisesRegex(ValueError, "source_error/unreadable"):
                    self.accept(findings=[self.finding, blocked])

    def test_shifted_optional_image_restoration_and_removal_keep_owner_paths(self):
        document = DoclingDocument.model_validate(self.baseline)
        document.add_picture(prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=7, r=7, b=1),
                                               charspan=(0, 0)))
        missing = document.export_to_dict()
        document.pictures[0].image = ImageRef.from_pil(Image.new("RGB", (8, 8), "blue"), dpi=72)
        document.add_picture(image=ImageRef.from_pil(Image.new("RGB", (8, 8), "red"), dpi=72),
                             prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=8, r=8, b=0),
                                                 charspan=(0, 0)))
        restored = document.export_to_dict()
        restored["pictures"].reverse()
        for index, picture in enumerate(restored["pictures"]):
            picture["self_ref"] = "#/pictures/" + str(index)
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        for remove in (False, True):
            for absent in (False, True):
                with self.subTest(remove=remove, absent=absent):
                    empty = copy.deepcopy(missing)
                    if absent:
                        empty["pictures"][0].pop("image", None)
                    else:
                        empty["pictures"][0]["image"] = None
                    self.baseline, self.candidate = ((copy.deepcopy(restored), empty) if remove
                                                    else (empty, copy.deepcopy(restored)))
                    self._save_baseline()
                    owner = {**self.finding, "id": "owner",
                             "target": {"kind": "object", "pointer": "#/pictures/" + ("1" if remove else "0")}}
                    self.reply["changes"] = [
                        {**self.change, "target": {"kind": "object", "pointer": "/" + key},
                         "before": self.baseline[key], "after": self.candidate[key]}
                        for key in ("pictures", "body")]
                    with self.assertRaisesRegex(ValueError, "specific source-verified image"):
                        self.accept(findings=[self.finding, owner])
                    self.reply["changes"][0]["finding_ids"] = ["f1", "owner"]
                    self.record_dir = self.run / f"records/shifted-{remove}-{absent}"
                    record = self.accept(findings=[self.finding, owner])
                    self.assertEqual(record["validation"], {"errors": [], "findings": []})
                    self.assertEqual((self.run / record["candidate_path"]).read_bytes(), self.worker.read_bytes())
                    paths = {item["pointer"] for item in record["images"]["occurrences"]}
                    self.assertEqual(paths, {"/pages/1/image"} if remove else
                                     {"/pages/1/image", "/pictures/0/image", "/pictures/1/image"})

    def test_optional_table_image_restoration_uses_explicit_owner_finding(self):
        self._table_baseline()
        for absent in (False, True):
            with self.subTest(absent=absent):
                if absent:
                    self.baseline["tables"][0].pop("image", None)
                else:
                    self.baseline["tables"][0]["image"] = None
                self._save_baseline()
                self.candidate = copy.deepcopy(self.baseline)
                self.candidate["tables"][0]["image"] = ImageRef.from_pil(
                    Image.new("RGB", (8, 8), "white"), dpi=72).model_dump(mode="json")
                self.finding["target"] = {"kind": "object", "pointer": "#/tables/0"}
                self.reply["changes"] = [
                    {**self.change, "target": {"kind": "object", "pointer": "/tables/0"},
                     "before": self.baseline["tables"][0], "after": self.candidate["tables"][0]}]
                self.record_dir = self.run / ("records/table-absent" if absent else "records/table-null")
                record = self.accept()
                self.assertEqual(record["validation"], {"errors": [], "findings": []})

    def test_compound_image_repair_rejects_ambiguous_shifted_owner(self):
        self._picture_edit("add_front")
        self.candidate["pictures"][1]["image"] = ImageRef.from_pil(
            Image.new("RGB", (8, 8), "blue"), dpi=72).model_dump(mode="json")
        self.reply["changes"][0]["after"] = self.candidate["pictures"]
        self.reply["changes"][0]["finding_ids"] = ["f1", "owner"]
        owner = {**self.finding, "id": "owner",
                 "target": {"kind": "object", "pointer": "#/pictures/0"}}
        with self.assertRaisesRegex(ValueError, "specific source-verified image"):
            self.accept(findings=[self.finding, owner])

    def test_exact_bytes_corrections_and_logical_images(self):
        record = self.accept()
        published = self.run / record["candidate_path"]
        self.assertEqual(published.read_bytes(), self.worker.read_bytes())
        corrections = (self.run / record["corrections_path"]).read_bytes()
        self.assertTrue(corrections.startswith(self.old))
        self.assertEqual(record["audit"]["previous_corrections_sha256"], sha256(self.corrections))
        self.assertFalse((self.run / record["audit"]["recheck_report_path"]).exists())
        self.assertEqual(record, self.accept())
        self.logical.write_bytes(published.read_bytes())
        self.assertEqual(validate_document(published, 1, self.run, image_base=self.logical),
                         validate_document(self.logical, 1, self.run))
        self.assertEqual(record["images"]["occurrences"][0]["sha256"], sha256(self.asset))

    def test_strict_envelope_and_noop(self):
        for key, value in (("schema_version", True), ("attempt", True), ("page_no", 2),
                           ("packet_id", "wrong"), ("candidate_path", "elsewhere.json"), ("extra", 0)):
            with self.subTest(key=key):
                reply = {**self.reply, key: value}
                with self.assertRaises(ValueError):
                    self.accept(reply)
        self.candidate = self.baseline
        with self.assertRaisesRegex(ValueError, "No-op"):
            self.accept()

    def test_unlogged_diff_and_serializer_origin(self):
        self.candidate["texts"][0]["orig"] = "New"
        with self.assertRaisesRegex(ValueError, "Unjournaled"):
            self.accept()
        self.candidate = copy.deepcopy(self.baseline)
        self.candidate["texts"][0]["text"] = "New"
        self.candidate["origin"] = {"uri": "invented"}
        with self.assertRaisesRegex(ValueError, "origin.uri"):
            self.accept()

    def test_source_error_and_unreadable_never_authorize_edit(self):
        for category in ("source_error", "unreadable"):
            with self.subTest(category=category):
                self.finding["category"] = category
                with self.assertRaisesRegex(ValueError, "not authorized"):
                    self.accept()

    def test_ancestor_journal_requires_authorization_for_every_changed_field(self):
        self.candidate["texts"][0]["orig"] = "Unrelated"
        self.change.update(target={"kind": "object", "pointer": "/texts"},
                           before=self.baseline["texts"], after=self.candidate["texts"])
        with self.assertRaisesRegex(ValueError, "Actual changed target is not authorized"):
            self.accept()

    def test_ancestor_journal_preserves_source_error_and_unreadable(self):
        self.candidate["texts"][0]["orig"] = "Unrelated"
        self.change.update(target={"kind": "object", "pointer": "/texts"},
                           before=self.baseline["texts"], after=self.candidate["texts"])
        for category in ("source_error", "unreadable"):
            with self.subTest(category=category):
                blocked = {**self.finding, "id": "blocked", "category": category,
                           "target": {"kind": "field", "pointer": "/texts/0/orig"}}
                with self.assertRaisesRegex(ValueError, "Actual changed target is not authorized"):
                    self.accept(findings=[self.finding, blocked])

    def test_region_authorization_cannot_override_source_blocker(self):
        self.candidate["texts"][0]["orig"] = "Unrelated"
        self.change.update(target={"kind": "object", "pointer": "/texts"},
                           before=self.baseline["texts"], after=self.candidate["texts"])
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        for category in ("source_error", "unreadable"):
            with self.subTest(category=category):
                blocked = {**self.finding, "id": "blocked", "category": category,
                           "target": {"kind": "field", "pointer": "/texts/0/orig"}}
                with self.assertRaisesRegex(ValueError, "overlaps source_error/unreadable"):
                    self.accept(findings=[self.finding, blocked])

    def test_ancestor_journal_accepts_only_authorized_field_diff(self):
        self.change.update(target={"kind": "object", "pointer": "/texts"},
                           before=self.baseline["texts"], after=self.candidate["texts"])
        self.assertEqual(self.accept()["changes"][0]["target"]["pointer"], "/texts")

    def test_ancestor_journal_accepts_multiple_explicit_field_findings(self):
        self.candidate["texts"][0]["orig"] = "New"
        self.change.update(target={"kind": "object", "pointer": "/texts"},
                           before=self.baseline["texts"], after=self.candidate["texts"],
                           finding_ids=["f1", "original"])
        original = {**self.finding, "id": "original",
                    "target": {"kind": "field", "pointer": "/texts/0/orig"}}
        self.assertEqual(self.accept(findings=[self.finding, original])["changes"][0]["target"]["pointer"], "/texts")

    def test_structural_change_and_complete_journal(self):
        self.candidate["texts"][0]["orig"] = "New"
        self.finding["target"] = {"kind": "object", "pointer": "#/texts/0"}
        self.change.update(target={"kind": "object", "pointer": "#/texts/0"},
                           before=self.baseline["texts"][0], after=self.candidate["texts"][0])
        self.assertEqual(self.accept()["changes"][0]["target"]["pointer"], "/texts/0")

    def test_provenance_findings_block_candidate(self):
        self.candidate["texts"][0]["prov"] = []
        self.finding["target"] = {"kind": "object", "pointer": "#/texts/0"}
        self.change.update(target={"kind": "object", "pointer": "#/texts/0"},
                           before=self.baseline["texts"][0], after=self.candidate["texts"][0])
        with self.assertRaisesRegex(ValueError, "native validation"):
            self.accept()

    def test_stale_corrections_images_and_evidence(self):
        for path in (self.corrections, self.asset, self.raw):
            with self.subTest(path=path.name):
                old = path.read_bytes()
                path.write_bytes(old + b"stale")
                with self.assertRaises(ValueError):
                    self.accept()
                path.write_bytes(old)
        self.assertFalse((self.record_dir / "candidate-record.json").exists())

    def test_image_changes_require_specific_authorization(self):
        image = Image.new("RGB", (8, 8), "black")
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        ref = self.candidate["pages"]["1"]["image"]
        ref["uri"] = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
        self.change.update(target={"kind": "object", "pointer": "/pages/1"},
                           before=self.baseline["pages"]["1"], after=self.candidate["pages"]["1"])
        self.candidate["texts"][0]["text"] = "Bad"
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        with self.assertRaisesRegex(ValueError, "specific source-verified image"):
            self.accept()
        self.change.update(target={"kind": "object", "pointer": "/pages/1/image"},
                           before=self.baseline["pages"]["1"]["image"], after=ref)
        self.assertNotEqual(self.accept()["images"]["occurrences"][0]["sha256"], sha256(self.asset))

    def _picture_edit(self, operation):
        document = DoclingDocument.model_validate(self.baseline)
        provenance = ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=8, r=8, b=0), charspan=(0, 0))
        for color in ("white", "black"):
            document.add_picture(image=ImageRef.from_pil(Image.new("RGB", (8, 8), color), dpi=72),
                                 prov=provenance)
        self.baseline = document.export_to_dict()
        self.baseline["pages"]["1"]["image"]["uri"] = "image.png"
        atomic_json(self.baseline_path, self.baseline)
        self.view["header"]["native_sha256"] = sha256(self.baseline_path)
        self.view["snapshot"]["files"][self.rel(self.baseline_path)] = sha256(self.baseline_path)
        self.view["images"] = image_index(self.run, self.baseline, self.logical)
        self.candidate = copy.deepcopy(self.baseline)
        if operation in ("add", "add_front"):
            document.add_picture(image=ImageRef.from_pil(Image.new("RGB", (8, 8), "red"), dpi=72),
                                 prov=provenance)
            self.candidate["pictures"] = document.export_to_dict()["pictures"]
            self.candidate["body"] = document.export_to_dict()["body"]
            if operation == "add_front":
                self.candidate["pictures"] = self.candidate["pictures"][-1:] + self.candidate["pictures"][:-1]
                for index, picture in enumerate(self.candidate["pictures"]):
                    picture["self_ref"] = "#/pictures/" + str(index)
        else:
            self.candidate["pictures"] = self.candidate["pictures"][1:]
            self.candidate["pictures"][0]["self_ref"] = "#/pictures/0"
            self.candidate["body"]["children"] = [
                child for child in self.candidate["body"]["children"] if child["$ref"] != "#/pictures/0"]
            for child in self.candidate["body"]["children"]:
                if child["$ref"] == "#/pictures/1":
                    child["$ref"] = "#/pictures/0"
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        self.reply["changes"] = [
            {**self.change, "target": {"kind": "object", "pointer": "/" + key},
             "before": self.baseline[key], "after": self.candidate[key]}
            for key in ("pictures", "body")]

    def test_structural_picture_addition_with_native_refs_and_provenance(self):
        self._picture_edit("add")
        record = self.accept()
        self.assertEqual(len(record["images"]["occurrences"]), 4)
        self.assertEqual(record["validation"], {"errors": [], "findings": []})
        self.assertEqual(record["changes"][0]["after"], self.candidate["pictures"])

    def test_structural_picture_removal_preserves_shifted_image(self):
        self._picture_edit("remove")
        retained = next(item for item in self.view["images"]["occurrences"]
                        if item["pointer"] == "/pictures/1/image")
        record = self.accept()
        shifted = next(item for item in record["images"]["occurrences"]
                       if item["pointer"] == "/pictures/0/image")
        self.assertEqual(retained["sha256"], shifted["sha256"])
        self.assertEqual(record["validation"], {"errors": [], "findings": []})

    def test_structural_picture_insertion_preserves_shifted_images(self):
        self._picture_edit("add_front")
        previous = {item["pointer"]: item["sha256"] for item in self.view["images"]["occurrences"]}
        current = {item["pointer"]: item["sha256"] for item in self.accept()["images"]["occurrences"]}
        self.assertEqual(previous["/pictures/0/image"], current["/pictures/1/image"])
        self.assertEqual(previous["/pictures/1/image"], current["/pictures/2/image"])

    def test_structural_picture_addition_cannot_hide_existing_image_mutation(self):
        self._picture_edit("add")
        self.candidate["pictures"][0]["image"] = copy.deepcopy(self.candidate["pictures"][1]["image"])
        self.reply["changes"][0]["after"] = self.candidate["pictures"]
        with self.assertRaisesRegex(ValueError, "specific source-verified image"):
            self.accept()

    def test_structural_picture_removal_cannot_hide_retained_image_mutation(self):
        self._picture_edit("remove")
        image = ImageRef.from_pil(Image.new("RGB", (8, 8), "red"), dpi=72)
        self.candidate["pictures"][0]["image"] = image.model_dump(mode="json")
        self.reply["changes"][0]["after"] = self.candidate["pictures"]
        with self.assertRaisesRegex(ValueError, "specific source-verified image"):
            self.accept()

    def test_table_structure_findings_block_candidate(self):
        document = DoclingDocument.model_validate(self.baseline)
        document.add_table(
            data=TableData(num_rows=1, num_cols=1, table_cells=[
                TableCell(text="x", row_span=2, start_row_offset_idx=0, end_row_offset_idx=1,
                          start_col_offset_idx=0, end_col_offset_idx=1)]),
            prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=8, r=8, b=0), charspan=(0, 0)))
        self.candidate["tables"] = document.export_to_dict()["tables"]
        self.candidate["texts"][0]["text"] = "Bad"
        self.change.update(target={"kind": "object", "pointer": "/tables"},
                           before=[], after=self.candidate["tables"])
        self.finding["target"] = {"kind": "region", "pointer": "page"}
        with self.assertRaisesRegex(ValueError, "native validation"):
            self.accept()

    def test_coordinator_records_never_overwrite(self):
        record = self.accept()
        path = self.run / record["corrections_path"]
        path.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "Conflicting immutable"):
            self.accept()
        self.assertEqual(path.read_bytes(), b"tampered")

    def test_duplicate_json_and_nonfinite_rejected(self):
        self.worker.parent.mkdir(parents=True, exist_ok=True)
        path = self.worker.parent / "reply.json"
        path.write_text('{"kind":1,"kind":2}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_candidate(self.run, path, self.view, job="j1", attempt=1,
                               candidate_path=self.worker, record_dir=self.record_dir,
                               preparer_worker_id="p", findings=[self.finding])
        self.change["after"] = float("nan")
        with self.assertRaises(ValueError):
            self.accept()


if __name__ == "__main__":
    unittest.main()
