"""Isolated codec/native serializer contracts; no OCR or installed artifacts."""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from PIL import Image
from pydantic import BaseModel, model_validator
from docling.datamodel.base_models import Page
from docling_core.types.doc import (
    BoundingBox, CoordOrigin, DoclingDocument, ImageRef, ImageRefMode,
    ProvenanceItem, Size, TableData,
)
from docling_core.types.doc.page import (
    BitmapResource, BoundingRectangle, PdfPageBoundaryType, PdfPageGeometry,
    SegmentedPdfPage,
)
from scripts import manual_images
from scripts.manual_images import (
    WEBP_SETTINGS, encode_webp, image_encoding, save_webp, source_raster_name,
    webp_payload,
)


def rgba_image() -> Image.Image:
    image = Image.new("RGBA", (4, 3))
    image.putdata([(17, 83, 149, 0), (210, 20, 70, 127), (2, 240, 33, 255), (11, 29, 47, 1)] * 3)
    return image


def image_ref(image: Image.Image, *, dpi: int = 143, format: str = "PNG", **metadata) -> ImageRef:
    buffer = io.BytesIO()
    image.save(buffer, format=format, **metadata)
    mime = {"PNG": "image/png", "WEBP": "image/webp", "JPEG": "image/jpeg"}[format]
    return ImageRef(uri=f"data:{mime};base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
                    mimetype=mime, dpi=dpi, size=Size(width=image.width, height=image.height))


def refs(value):
    if isinstance(value, dict):
        if {"uri", "mimetype", "dpi", "size"} <= value.keys():
            yield value
        for child in value.values():
            yield from refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from refs(child)


def pixels(data: bytes) -> tuple:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image.format, image.size, image.convert("RGBA").tobytes()


def ref_data(ref: dict, base: Path | None = None) -> bytes:
    if ref["uri"].startswith("data:"):
        return base64.b64decode(ref["uri"].split(",", 1)[1], validate=True)
    return (base / ref["uri"]).read_bytes()


def document_fixture() -> DoclingDocument:
    document = DoclingDocument(name="Native WebP fixture")
    image = image_ref(rgba_image())
    document.add_page(page_no=7, size=Size(width=4, height=3), image=image)
    prov = ProvenanceItem(page_no=7, bbox=BoundingBox(l=0, t=0, r=2, b=2,
                                                   coord_origin=CoordOrigin.TOPLEFT), charspan=(0, 0))
    first = document.add_picture(image=image, prov=prov)
    # The default iterator does not descend into picture children.
    document.add_picture(image=image, prov=prov, parent=first)
    document.add_picture(prov=prov)
    table = document.add_table(data=TableData(num_rows=0, num_cols=0, table_cells=[]), prov=prov)
    table.image = image
    return document


def source_fixture() -> SegmentedPdfPage:
    rect = BoundingRectangle(r_x0=0, r_y0=0, r_x1=4, r_y1=0,
                             r_x2=4, r_y2=3, r_x3=0, r_y3=3)
    box = BoundingBox(l=0, t=3, r=4, b=0)
    geometry = PdfPageGeometry(angle=0, boundary_type=PdfPageBoundaryType.MEDIA_BOX,
                              rect=rect, art_bbox=box, bleed_bbox=box, crop_bbox=box,
                              media_bbox=box, trim_bbox=box)
    return SegmentedPdfPage(dimension=geometry, char_cells=[], word_cells=[], textline_cells=[],
                            bitmap_resources=[BitmapResource(index=9, rect=rect,
                                mode=ImageRefMode.EMBEDDED, image=image_ref(rgba_image()))])


class WebpCodecTests(unittest.TestCase):
    def assert_pixels(self, image, data):
        self.assertEqual(("WEBP", image.size, image.convert("RGBA").tobytes()), pixels(data))

    def test_modes_and_transparent_rgb_are_lossless(self):
        rgba = rgba_image()
        palette = Image.new("P", (4, 3))
        palette.putpalette([17, 83, 149, 210, 20, 70, 2, 240, 33, 11, 29, 47] + [0] * (768 - 12))
        palette.putdata([0, 1, 2, 3] * 3)
        palette.info["transparency"] = bytes([0, 127, 255, 1])
        keyed_rgb = rgba.convert("RGB")
        keyed_rgb.info["transparency"] = (17, 83, 149)
        for image in [rgba, rgba.convert("RGB"), rgba.convert("1"), rgba.convert("L"),
                      rgba.convert("LA"), palette, keyed_rgb]:
            with self.subTest(mode=image.mode, transparency=image.info.get("transparency")):
                self.assert_pixels(image, encode_webp(image))

    def test_metadata_survives_encoding(self):
        image = rgba_image()
        exif = Image.Exif()
        exif[270] = "service manual"
        image.info.update(icc_profile=b"synthetic ICC bytes", exif=exif.tobytes(),
                          xmp=b"<x:xmpmeta>native fixture</x:xmpmeta>", dpi=(143.25, 143.25))
        encoded = encode_webp(image)
        self.assert_pixels(image, encoded)
        with Image.open(io.BytesIO(encoded)) as decoded:
            self.assertEqual(decoded.info["icc_profile"], image.info["icc_profile"])
            self.assertEqual(decoded.info["xmp"], image.info["xmp"])
            self.assertEqual(decoded.info["exif"], image.info["exif"][6:])
            self.assertEqual(decoded.getexif()[270], "service manual")
        image.info["exif"] = image.info["exif"][6:]
        with Image.open(io.BytesIO(encode_webp(image))) as decoded:
            self.assertEqual(decoded.info["exif"], image.info["exif"])

    def test_unsupported_modes_metadata_and_animation_fail(self):
        for mode in ["CMYK", "I", "F", "I;16", "I;16B"]:
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "mode"):
                encode_webp(Image.new(mode, (2, 2)))
        for key in ["comment", "gamma", "author", "duration"]:
            image = rgba_image()
            image.info[key] = "nonempty"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "metadata"):
                encode_webp(image)
        data = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(data, format="PNG", save_all=True,
            append_images=[Image.new("RGB", (2, 2), "blue")], duration=10)
        with Image.open(io.BytesIO(data.getvalue())) as animated, self.assertRaisesRegex(ValueError, "Animated"):
            encode_webp(animated)

    def test_roundtrip_checks_reject_wrong_pixels_dimensions_and_metadata(self):
        original_save = Image.Image.save
        for change in ["pixels", "dimensions", "metadata"]:
            image = rgba_image()
            image.info["xmp"] = b"preserve me"
            def broken_save(instance, fp, *args, **kwargs):
                altered = instance.copy()
                if change == "pixels":
                    altered.putpixel((0, 0), (0, 0, 0, 0))
                elif change == "dimensions":
                    altered = altered.crop((0, 0, 1, 1))
                else:
                    kwargs["xmp"] = b"lost metadata"
                return original_save(altered, fp, *args, **kwargs)
            with self.subTest(change=change), mock.patch.object(Image.Image, "save", broken_save), self.assertRaisesRegex(ValueError, "differ"):
                encode_webp(image)

    def test_writer_refuses_existing_paths_and_cleans_temporary_on_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            path = root / "source.webp"
            save_webp(path, rgba_image())
            before = path.read_bytes()
            self.assert_pixels(rgba_image(), before)
            with self.assertRaises(FileExistsError):
                save_webp(path, rgba_image())
            self.assertEqual(before, path.read_bytes())
            link = root / "link.webp"
            link.symlink_to(root / "absent")
            with self.assertRaises(FileExistsError):
                save_webp(link, rgba_image())
            with mock.patch.object(manual_images.os, "link", side_effect=OSError("publish failed")), self.assertRaises(OSError):
                save_webp(root / "failed.webp", rgba_image())
            self.assertEqual({"source.webp", "link.webp"}, {p.name for p in root.iterdir()})
            with mock.patch.object(Image.Image, "save", side_effect=OSError("encoder failed")), self.assertRaises(OSError):
                save_webp(root / "new" / "failed.webp", rgba_image())
            self.assertFalse((root / "new").exists())

    def test_profile_selection_is_strict_but_historical_versions_are_readable(self):
        profile = image_encoding()
        self.assertEqual(profile, {**WEBP_SETTINGS, "libwebp_version": profile["libwebp_version"]})
        self.assertEqual("source.png", source_raster_name({}))
        self.assertEqual("source.webp", source_raster_name({"image_encoding": profile}))
        self.assertEqual("source.webp", source_raster_name({"image_encoding": {**profile, "libwebp_version": "old-version"}}))
        for invalid in [None, {}, WEBP_SETTINGS, {**profile, "extra": True},
                        {**profile, "lossless": 1}, {**profile, "quality": 81},
                        {**profile, "libwebp_version": ""}, {**profile, "format": "PNG"}]:
            with self.subTest(profile=invalid), self.assertRaises(ValueError):
                source_raster_name({"image_encoding": invalid})
        with mock.patch.object(manual_images.features, "check", return_value=False):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                image_encoding()
            with self.assertRaisesRegex(ValueError, "unavailable"):
                encode_webp(rgba_image())


class NativeWebpAdapterTests(unittest.TestCase):
    def test_document_all_pictures_crop_table_and_page_are_native(self):
        document = document_fixture()
        before = document.export_to_dict()
        visible = {item.self_ref for item, _ in document.iterate_items()}
        self.assertNotIn(document.pictures[1].self_ref, visible)
        expected_crop = document.pictures[2].get_image(document)
        with mock.patch.object(DoclingDocument, "model_validate", wraps=DoclingDocument.model_validate) as validate:
            payload = webp_payload(document)
            validate.assert_called_once_with(payload)
        loaded = DoclingDocument.model_validate(payload)
        self.assertEqual(before, document.export_to_dict())
        self.assertIsNone(document.pictures[2].image)
        self.assertEqual(5, len(list(refs(payload))))
        self.assertNotIn("data:image/png", json.dumps(payload))
        self.assertEqual(loaded.pictures[2].image.dpi, 72)
        self.assertEqual(("WEBP", expected_crop.size, expected_crop.convert("RGBA").tobytes()),
                         pixels(ref_data(payload["pictures"][2]["image"])))
        restored = copy.deepcopy(payload)
        for old, new in zip(before["pictures"], restored["pictures"]):
            if "image" in old:
                new["image"] = old["image"]
            else:
                new.pop("image")
        for old, new in zip(before["tables"], restored["tables"]):
            new["image"] = old["image"]
        restored["pages"] = before["pages"]
        self.assertEqual(before, restored)
        for ref in refs(payload):
            self.assertEqual("image/webp", ref["mimetype"])
            self.assertTrue(ref["uri"].startswith("data:image/webp;base64,"))
        self.assertEqual(143, loaded.pages[7].image.dpi)

    def test_reference_resources_are_deduplicated_portable_and_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            original = root / "original"
            images = original / "images"
            payload = webp_payload(document_fixture(), images_dir=images)
            (original / "document.json").write_text(json.dumps(payload))
            self.assertFalse(list(original.rglob("*.png")))
            self.assertEqual(2, len(list(images.iterdir())))
            snapshot = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in images.iterdir()}
            with mock.patch.object(manual_images, "encode_webp", side_effect=AssertionError("already WebP")):
                again = webp_payload(DoclingDocument.model_validate(payload), images_dir=images)
            self.assertEqual(payload, again)
            self.assertEqual(snapshot, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in images.iterdir()})
            moved = root / "relocated"
            shutil.move(original, moved)
            doc = DoclingDocument.model_validate_json((moved / "document.json").read_text())
            doc.load_local_images(moved)
            for ref in refs(payload):
                data = ref_data(ref, moved)
                self.assertEqual(hashlib.sha256(data).hexdigest(), Path(ref["uri"]).stem)
                self.assertEqual("WEBP", pixels(data)[0])
            self.assertEqual((4, 3), doc.pages[7].image.pil_image.size)
            # A later missing crop can safely use this adapter's local page ref,
            # without opting into arbitrary local-image loading in the SDK.
            cold = DoclingDocument.model_validate(payload)
            cold.pictures[2].image = None
            cropped = webp_payload(cold, images_dir=moved / "images")
            self.assertEqual(payload, cropped)

    def test_pipeline_and_parser_carriers_revalidate_without_private_state(self):
        source = source_fixture()
        page = Page(page_no=7, size=Size(width=4, height=3), parsed_page=source)
        page._image_cache[1.0] = rgba_image()
        for model in [source, page]:
            with self.subTest(model=type(model).__name__):
                before = model.model_dump(mode="json")
                payload = webp_payload(model)
                type(model).model_validate(payload)
                self.assertEqual(1, len(list(refs(payload))))
                ref = next(refs(payload))
                self.assertEqual(("WEBP", (4, 3), rgba_image().tobytes()), pixels(ref_data(ref)))
                self.assertEqual(143, ref["dpi"])
                self.assertEqual(before, model.model_dump(mode="json"))
                self.assertNotIn("_image_cache", payload)
                self.assertNotIn("_backend", payload)
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary).resolve()
                    referenced = webp_payload(model, images_dir=root / "images")
                    type(model).model_validate(referenced)
                    self.assertEqual("WEBP", pixels(ref_data(next(refs(referenced)), root))[0])
                    self.assertFalse(list(root.rglob("*.png")))

    def test_nested_collections_and_native_revalidation_are_not_skipped(self):
        class Collection(BaseModel):
            entries: dict[str, list[ImageRef]]
        source = Collection(entries={"outside_default_traversal": [image_ref(rgba_image())]})
        payload = webp_payload(source)
        Collection.model_validate(payload)
        self.assertEqual(1, len(list(refs(payload))))
        self.assertEqual("image/webp", next(refs(payload))["mimetype"])
        class RejectWebp(Collection):
            @model_validator(mode="after")
            def reject(self):
                if self.entries["outside_default_traversal"][0].mimetype == "image/webp":
                    raise ValueError("native invariant")
                return self
        with tempfile.TemporaryDirectory() as temporary:
            images = Path(temporary).resolve() / "images"
            with self.assertRaisesRegex(ValueError, "native invariant"):
                webp_payload(RejectWebp.model_validate(source.model_dump()), images_dir=images)
            self.assertFalse(images.exists())

    def test_adapter_metadata_and_dpi_are_preserved(self):
        exif = Image.Exif()
        exif[270] = "native"
        ref = image_ref(rgba_image(), dpi=137, icc_profile=b"ICC", exif=exif, xmp=b"XMP")
        # PNG has no generic XMP save option; use ICC/EXIF here and codec XMP above.
        payload = webp_payload(ref)
        self.assertEqual(137, payload["dpi"])
        with Image.open(io.BytesIO(ref_data(payload))) as image:
            self.assertEqual(b"ICC", image.info["icc_profile"])
            self.assertEqual("native", image.getexif()[270])

    def test_unsafe_refs_mismatched_mime_dimensions_and_formats_fail(self):
        good = image_ref(rgba_image()).model_dump(mode="json")
        bad_uris = ["/tmp/image.png", "file:///tmp/image.png", "https://example.com/a.png",
                    "../image.png", "images/../a.webp", "images/a.png", "images/a.webp",
                    "data:image/png;base64,@@@", "data:image/png;base64,AAAA\n",
                    "data:image/png;charset=utf-8;base64,AAAA"]
        candidates = [{**good, "uri": uri} for uri in bad_uris]
        candidates += [{**good, "mimetype": "image/webp"},
                       {**good, "uri": good["uri"].replace("image/png", "image/webp"), "mimetype": "image/webp"},
                       {**good, "size": {"width": 9, "height": 9}}]
        for value in candidates:
            with self.subTest(uri=str(value["uri"])[:100]), self.assertRaises((ValueError, OSError)):
                webp_payload(ImageRef.model_validate(value))
        lossy = image_ref(rgba_image(), format="WEBP", lossless=False)
        with self.assertRaisesRegex(ValueError, "lossless"):
            webp_payload(lossy)

    def test_existing_digest_corruption_and_symlinks_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            directory = root / "images"
            payload = webp_payload(image_ref(rgba_image()), images_dir=directory)
            resource = root / payload["uri"]
            original = resource.read_bytes()
            resource.write_bytes(b"not WebP")
            with self.assertRaisesRegex(ValueError, "digest"):
                webp_payload(ImageRef.model_validate(payload), images_dir=directory)
            with self.assertRaisesRegex(ValueError, "collision"):
                webp_payload(image_ref(rgba_image()), images_dir=directory)
            resource.unlink()
            outside = root / "outside.webp"
            outside.write_bytes(original)
            resource.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "unsafe|symlink"):
                webp_payload(ImageRef.model_validate(payload), images_dir=directory)
            with self.assertRaisesRegex(ValueError, "symlink"):
                webp_payload(image_ref(rgba_image()), images_dir=directory)
            link = root / "linked-images"
            link.symlink_to(directory, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                webp_payload(image_ref(rgba_image()), images_dir=link)
            self.assertEqual(original, outside.read_bytes())

    def test_crop_requires_real_image_and_valid_geometry(self):
        for invalid in ["missing", "geometry", "unsafe-page"]:
            document = document_fixture()
            if invalid == "missing":
                document.pages[7].image = None
            elif invalid == "geometry":
                document.pictures[2].prov[0].bbox.r = 0
            else:
                document.pages[7].image.uri = Path("/tmp/never-open.png")
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                webp_payload(document)


if __name__ == "__main__":
    unittest.main()
