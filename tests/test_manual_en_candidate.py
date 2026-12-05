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
        synthetic_pdf(self.source, 1)
        self.manifest = {"kind": "native-manual", "schema_version": 2,
                         **source_identity(self.source), **rules_identity(DEFAULT_RULES),
                         "target_pages": [1], "pages": {"1": {"page_no": 1}}}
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
                     "snapshot": {"files": files, "entries": {"1": self.manifest["pages"]["1"]}, "resource_bindings": {},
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
