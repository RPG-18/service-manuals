"""Synthetic, offline native image material safety and binding tests."""
import base64
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from scripts import manual_en_materials as materials
from scripts.docling_manual import _image_bytes


def png(**kwargs):
    out = io.BytesIO()
    Image.new("RGB", (7, 5), (21, 43, 65)).save(out, format="PNG", **kwargs)
    return out.getvalue()


def ref(uri, mime="image/png", size=None):
    return {"mimetype": mime, "uri": uri, "size": size or {"width": 7, "height": 5}, "dpi": 72}


def embedded(data):
    return "data:image/png;base64," + base64.b64encode(data).decode()


class ImageMaterialsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name).resolve()
        self.logical = self.run / "pages/page-1/en.json"
        self.logical.parent.mkdir(parents=True)
        self.data = png()
        self.asset = self.logical.parent / "old.png"
        self.asset.write_bytes(self.data)

    def index(self, payload, **kwargs):
        return materials.image_index(self.run, payload, self.logical, **kwargs)

    def occurrence(self, value):
        return self.index({"image": value})["occurrences"][0]

    def test_recursive_occurrences_deduplicate_bytes_not_bindings(self):
        payload = {"pages": {"1": {"image": ref("old.png")}},
                   "tables": [{"self_ref": "#/tables/0", "prov": [{"page_no": 1}],
                               "cells": [{"picture": ref(embedded(self.data))}]}],
                   "pictures": [{"self_ref": "#/pictures/0", "prov": [{"page_no": 2}],
                                 "children": [{"a/b~c": ref("old.png")}]}]}
        before = copy.deepcopy(payload)
        real_digest = materials._digest
        with patch.object(materials, "_decode", wraps=materials._decode) as decode, \
             patch.object(materials, "_digest", wraps=real_digest) as digest:
            index = self.index(payload)
        self.assertEqual(decode.call_count, 1)
        self.assertEqual(sum(call.args == (self.data,) for call in digest.call_args_list), 1)
        occurrences = index["occurrences"]
        self.assertEqual(len({o["occurrence_id"] for o in occurrences}), 3)
        self.assertEqual(len(index["images"]), 1)
        self.assertTrue(all(o["integrity_verified"] for o in occurrences))
        self.assertEqual(occurrences[1]["self_ref"], "#/tables/0")
        self.assertEqual(occurrences[2]["provenance"], [{"page_no": 2}])
        self.assertTrue(occurrences[2]["pointer"].endswith("/a~1b~0c"))
        self.assertEqual(payload, before)
        self.assertEqual(self.asset.read_bytes(), self.data)
        again = self.index(payload)
        self.assertEqual(index, again)
        source = self.index(payload, role="source")
        self.assertNotEqual(source["occurrences"][0]["occurrence_id"], occurrences[0]["occurrence_id"])

    def test_legacy_png_and_embedded_metadata_bytes_unchanged(self):
        data = png(icc_profile=b"synthetic ICC bytes", exif=b"Exif\0\0synthetic TIFF bytes")
        result = self.index({"image": ref(embedded(data))})
        occurrence = result["occurrences"][0]
        self.assertTrue(occurrence["integrity_verified"], occurrence)
        path = self.run / occurrence["path"]
        self.assertEqual(path.suffix, ".png")
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(result["files"][occurrence["path"]], hashlib.sha256(data).hexdigest())
        legacy = self.occurrence(ref("old.png"))
        self.assertEqual(legacy["path"], "pages/page-1/old.png")
        self.assertEqual(self.asset.read_bytes(), self.data)

    def test_staged_relative_resolution_and_single_file_read(self):
        payload = {"one": ref("old.png"), "two": ref("./old.png"), "three": ref("old.png")}
        original = Path.read_bytes
        reads = []
        def observed(path):
            reads.append(path)
            return original(path)
        with patch.object(Path, "read_bytes", observed):
            result = self.index(payload)
        self.assertEqual(reads, [self.asset])
        self.assertTrue(all(o["integrity_verified"] for o in result["occurrences"]))

    def test_file_preview_is_separate_and_not_portable(self):
        for uri in (self.asset.as_uri(), "file://localhost" + str(self.asset)):
            with self.subTest(uri=uri):
                occurrence = self.occurrence(ref(uri))
                self.assertTrue(occurrence["resolved"])
                self.assertTrue(occurrence["integrity_verified"])
                self.assertFalse(occurrence["portable"])
                self.assertTrue(occurrence["diagnostics"])
                self.assertEqual(materials.local_file_preview(self.run, uri), self.asset)
                with self.assertRaises(ValueError):
                    _image_bytes(uri, self.logical, self.run)

    def test_percent_decode_once(self):
        literal = self.asset.with_name("literal%20name.png")
        literal.write_bytes(self.data)
        occurrence = self.occurrence(ref(literal.as_uri()))
        self.assertTrue(occurrence["integrity_verified"], occurrence)
        self.assertEqual(occurrence["path"], "pages/page-1/literal%20name.png")

    def test_unsafe_uris_are_unresolved(self):
        outside = self.run.parent / "outside.png"
        uris = ["https://example.test/a.png", "//host/image.png", str(self.asset),
                "file://remote" + str(self.asset), outside.as_uri(),
                "../../../outside.png", "old.png?x=1", "old.png#x", "bad%Q0.png",
                "bad%00.png", "file:" + str(self.asset) + "?q=1", "old%FF.png",
                "data:image/png;base64,###", "data:image/png;base64,AB=="]
        for uri in uris:
            with self.subTest(uri=uri):
                occurrence = self.occurrence(ref(uri))
                self.assertFalse(occurrence["resolved"], occurrence)
                self.assertFalse(occurrence["integrity_verified"])
                self.assertTrue(occurrence["diagnostics"])

    def test_symlink_components_and_parent_alias_are_forbidden(self):
        alias = self.logical.parent / "alias"
        alias.symlink_to(self.logical.parent, target_is_directory=True)
        for uri in ("alias/old.png", "alias/../old.png", alias.as_uri() + "/old.png"):
            occurrence = self.occurrence(ref(uri))
            self.assertFalse(occurrence["resolved"], occurrence)
        linked_file = self.logical.parent / "link.png"
        linked_file.symlink_to(self.asset)
        self.assertFalse(self.occurrence(ref("link.png"))["resolved"])

    def test_format_mime_dimensions_and_metadata_errors(self):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("comment", "unsupported authored metadata")
        animation = io.BytesIO()
        Image.new("RGB", (7, 5), "red").save(animation, format="PNG", save_all=True,
                                             append_images=[Image.new("RGB", (7, 5), "blue")])
        malformed = [ref("old.png", "image/jpeg"), ref(embedded(self.data), "image/webp"),
                     ref("old.png", size={"width": 8, "height": 5}),
                     ref("old.png", size={"width": True, "height": 5}),
                     ref("old.png", size={"width": float("nan"), "height": 5}),
                     ref(embedded(png(pnginfo=metadata))), ref(embedded(animation.getvalue())),
                     ref(embedded(b"not an image"))]
        for value in malformed:
            with self.subTest(value=value):
                occurrence = self.occurrence(value)
                self.assertFalse(occurrence["integrity_verified"], occurrence)
                self.assertTrue(occurrence["diagnostics"])
        self.assertEqual(self.asset.read_bytes(), self.data)

    def test_missing_and_corrupt_material_fail_closed(self):
        missing = self.occurrence(ref("missing.png"))
        self.assertFalse(missing["resolved"])
        first = self.occurrence(ref(embedded(self.data)))
        material = self.run / first["path"]
        material.write_bytes(b"corrupt")
        second = self.occurrence(ref(embedded(self.data)))
        self.assertFalse(second["integrity_verified"])
        self.assertEqual(material.read_bytes(), b"corrupt")

    def test_output_symlink_and_outside_paths_are_rejected(self):
        link = self.run / "linked"
        link.symlink_to(self.logical.parent, target_is_directory=True)
        for destination in (link, self.run.parent / "outside"):
            with self.assertRaises(ValueError):
                self.index({}, output_dir=destination)

    def test_one_operation_shares_bytes_but_not_role_or_uri_base(self):
        operation = materials.ImageOperation()
        payload = {"image": ref(embedded(self.data))}
        with patch.object(materials, "_decode", wraps=materials._decode) as decode:
            native = self.index(payload, operation=operation, output_dir=self.run / "first")
            raw = self.index(payload, operation=operation, output_dir=self.run / "second", role="raw")
        self.assertEqual(decode.call_count, 1)
        first, second = native["occurrences"][0], raw["occurrences"][0]
        self.assertNotEqual(first["occurrence_id"], second["occurrence_id"])
        self.assertEqual(first["path"], second["path"])
        other = self.run / "other/en.json"
        other.parent.mkdir()
        data = io.BytesIO()
        Image.new("RGB", (7, 5), "navy").save(data, format="PNG")
        (other.parent / "old.png").write_bytes(data.getvalue())
        original = self.index({"image": ref("old.png")}, operation=operation)
        different = materials.image_index(self.run, {"image": ref("old.png")}, other, operation=operation)
        self.assertNotEqual(original["occurrences"][0]["sha256"], different["occurrences"][0]["sha256"])
        self.asset.write_bytes(data.getvalue())
        fresh = self.index({"image": ref("old.png")})
        self.assertEqual(fresh["occurrences"][0]["sha256"], different["occurrences"][0]["sha256"])

    def test_cli_strict_loader_and_crop_delegation(self):
        requests = self.run / "requests.json"
        requests.write_text('{"kind":"a","kind":"b"}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            materials.main(["crops", "--run", str(self.run), "--requests", str(requests),
                            "--output-dir", str(self.run / "crops")])
        envelope = {"kind": "native-en-crop-requests", "schema_version": 1, "requests": []}
        requests.write_text(json.dumps(envelope))
        with patch("scripts.manual_crop_geometry.crops", return_value={"kind": "native-en-crop-materials", "schema_version": 1}) as crops:
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                materials.main(["crops", "--run", str(self.run), "--requests", str(requests),
                                "--output-dir", str(self.run / "crops")])
        crops.assert_called_once_with(self.run, envelope, self.run / "crops")
        self.assertEqual(json.loads(stdout.getvalue())["schema_version"], 1)


if __name__ == "__main__":
    unittest.main()
