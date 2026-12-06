"""Tiny offline displayed-frame and immutable crop cache tests."""
import copy
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops
import pypdfium2 as pdfium

from scripts.docling_manual import atomic_json, read_json, sha256, crop_region
from scripts.manual_crop_geometry import canonical_top_box, raster_box, crops


class CropGeometryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'run'
        self.source = self.root / 'source.pdf'
        with pdfium.PdfDocument.new() as pdf:
            for rotation in (0, 90, 180, 270):
                page = pdf.new_page(140, 110)
                pixels = Image.new('RGB', (100, 80), 'white')
                pixels.paste('red', (0, 0, 36, 27))
                pixels.paste('blue', (48, 32, 100, 80))
                pixels.paste('green', (10, 55, 33, 75))
                bitmap = pdfium.PdfBitmap.from_pil(pixels)
                obj = pdfium.PdfImage.new(pdf)
                obj.set_bitmap(bitmap)
                obj.transform(pdfium.PdfMatrix(100, 0, 0, 80, 20, 15))
                page.insert_obj(obj)
                page.gen_content()
                page.set_cropbox(20, 15, 120, 95)
                page.set_rotation(rotation)
                bitmap.close()
                pixels.close()
                page.close()
            pdf.save(self.source)
        manifest = {'source': str(self.source), 'source_sha256': sha256(self.source), 'pages': {}}
        with pdfium.PdfDocument(self.source) as pdf:
            for n, page in enumerate(pdf, 1):
                folder = self.run / 'pages' / f'page-{n:04d}'
                folder.mkdir(parents=True)
                bitmap = page.render(scale=2)
                image = bitmap.to_pil()
                image.save(folder / 'source.png')
                bitmap.close()
                payload = {'pages': {str(n): {'page_no': n, 'size': {'width': page.get_width(), 'height': page.get_height()}}},
                           'texts': [{'self_ref': '#/texts/0', 'prov': [{'page_no': n, 'bbox': {'l': 10, 't': 10, 'r': 40, 'b': 30, 'coord_origin': 'TOPLEFT'}}]}]}
                atomic_json(folder / 'en.json', payload)
                manifest['pages'][str(n)] = {'files': {str((folder/'source.png').relative_to(self.run)): sha256(folder/'source.png')}}
                page.close()
        atomic_json(self.run/'manifest.json', manifest)

    def request(self, **kw):
        value = {'id': 'detail', 'page': 1, 'backend': 'source_raster', 'bbox': [10, 10, 60, 50],
                 'units': 'pdf_points', 'origin': 'TOPLEFT', 'padding_points': 0, 'output_rotation': 0, 'resize_scale': 1}
        value.update(kw)
        return value

    def generate(self, *requests):
        return crops(self.run, list(requests), Path('cache'))['crops']

    def image(self, record):
        with Image.open(self.run / record['path']) as image:
            return image.convert('RGB')

    def test_origins_pixels_fractional_padding_and_legacy_normalization(self):
        self.assertEqual(canonical_top_box([60, 30, 10, 70], 'BOTTOMLEFT', 80, normalize=True), [10, 10, 60, 50])
        self.assertEqual(raster_box([.2, .2, 10.1, 10.1], (100, 80), (200, 160), 2), [0, 0, 23, 23])
        a, b = self.generate(self.request(), self.request(id='bottom', bbox=[10, 70, 60, 30], origin='BOTTOMLEFT'))
        self.assertIsNone(ImageChops.difference(self.image(a), self.image(b)).getbbox())
        raster = self.run/'pages/page-0001/source.png'
        c = self.generate(self.request(id='pixels', bbox=[20, 20, 120, 100], units='source_pixels', source_sha256=sha256(raster), source_dimensions=[200, 160]))[0]
        self.assertIsNone(ImageChops.difference(self.image(a), self.image(c)).getbbox())
        padded = self.generate(self.request(bbox=[.2, .2, 10.1, 10.1], padding_points=1))[0]
        self.assertEqual(padded['output_dimensions'], [23, 23])
        with redirect_stdout(io.StringIO()):
            crop_region(self.run, 1, self.root/'legacy.png', bbox='60,30,10,70', padding=0, scale=1)
        with Image.open(self.root/'legacy.png') as legacy:
            self.assertIsNone(ImageChops.difference(legacy.convert('RGB'), self.image(a)).getbbox())
        with self.assertRaises(ValueError):
            crop_region(self.run, 1, self.root/'bad.png', bbox='0,0,1,1', coord_origin='unknown')

    def test_source_pixel_edges_preserve_integer_bounds_and_exact_pixels(self):
        raster = self.run / 'pages/page-0001/source.png'
        pixels = Image.new('RGB', (100, 75))
        self.addCleanup(pixels.close)
        pixels.putdata([(x * 2, y * 3, (x + y) % 256)
                        for y in range(75) for x in range(100)])
        pixels.save(raster)
        for width, height, padded_box in ((1, 1.25, [55, 10, 73, 55]),
                                          (1.25, 2.5, [56, 11, 72, 54])):
            with pdfium.PdfDocument.new() as pdf:
                page = pdf.new_page(width, height)
                page.close()
                pdf.save(self.source)
            manifest = read_json(self.run / 'manifest.json')
            manifest['source_sha256'] = sha256(self.source)
            manifest['pages']['1']['files'] = {str(raster.relative_to(self.run)): sha256(raster)}
            atomic_json(self.run / 'manifest.json', manifest)
            for padding, box, expected_box in (
                    (0, [58, 12, 70, 53], [58, 12, 70, 53]),
                    (.025, [58, 12, 70, 53], padded_box),
                    (.025, [0, 0, 100, 75], [0, 0, 100, 75])):
                for origin in ('TOPLEFT', 'BOTTOMLEFT'):
                    bbox = box if origin == 'TOPLEFT' else [box[0], 75-box[1], box[2], 75-box[3]]
                    for rotation in (0, 90, 180, 270):
                        with self.subTest(frame=(width, height), padding=padding,
                                          origin=origin, rotation=rotation):
                            request = self.request(
                                bbox=bbox, units='source_pixels', origin=origin,
                                source_sha256=sha256(raster), source_dimensions=[100, 75],
                                padding_points=padding, output_rotation=rotation)
                            result = self.generate(request)[0]
                            canonical = result['canonical']
                            self.assertEqual(canonical['box_source_pixels'], box)
                            self.assertEqual(canonical['pixel_box'], expected_box)
                            expected = pixels.crop(expected_box)
                            if rotation:
                                rotated = expected.transpose({
                                    90: Image.Transpose.ROTATE_270,
                                    180: Image.Transpose.ROTATE_180,
                                    270: Image.Transpose.ROTATE_90}[rotation])
                                expected.close()
                                expected = rotated
                            with expected, self.image(result) as actual:
                                self.assertEqual(result['output_dimensions'], list(expected.size))
                                self.assertIsNone(ImageChops.difference(actual, expected).getbbox())
            for bbox in ([-1, 0, 70, 53], [58, 12, 101, 53], [58, 12, 70, 76]):
                with self.subTest(outside=bbox), self.assertRaises(ValueError):
                    self.generate(self.request(
                        bbox=bbox, units='source_pixels', source_sha256=sha256(raster),
                        source_dimensions=[100, 75], padding_points=1))

    def pixel_frame(self, width, height, raster_size):
        with pdfium.PdfDocument.new() as pdf:
            pdf.new_page(width, height).close()
            pdf.save(self.source)
        raster = self.run / 'pages/page-0001/source.png'
        pixels = Image.new('RGB', raster_size)
        self.addCleanup(pixels.close)
        pixels.putdata([(x * 2, y * 2, (x + y) % 256)
                        for y in range(pixels.height) for x in range(pixels.width)])
        pixels.save(raster)
        manifest = read_json(self.run / 'manifest.json')
        manifest['source_sha256'] = sha256(self.source)
        manifest['pages']['1']['files'] = {str(raster.relative_to(self.run)): sha256(raster)}
        atomic_json(self.run / 'manifest.json', manifest)
        return pixels, {'units': 'source_pixels', 'source_sha256': sha256(raster),
                        'source_dimensions': list(raster_size)}

    def test_source_pixel_decimal_padding_preserves_integral_boundary(self):
        pixels, binding = self.pixel_frame(1, 1, (100, 100))
        request = self.request(**binding, bbox=[8, 8, 20, 20], padding_points=.07)
        first, cached = self.generate(request)[0], self.generate(request)[0]
        self.assertEqual(first, cached)
        self.assertEqual(first['canonical']['pixel_box'], [1, 1, 27, 27])
        self.assertEqual(first['canonical']['padded_box_source_pixels'], [1, 1, 27, 27])
        self.assertEqual(first['output_dimensions'], [26, 26])
        with pixels.crop((1, 1, 27, 27)) as expected, self.image(first) as actual:
            self.assertIsNone(ImageChops.difference(actual, expected).getbbox())

    def test_source_pixel_fractional_edges_are_not_snapped_to_integers(self):
        pixels, binding = self.pixel_frame(1, 1, (100, 100))
        cases = (
            (.06999999999999999, [8, 8, 20, 20], [1, 1, 27, 27]),
            (.07, [8, 8, 20, 20], [1, 1, 27, 27]),
            (.07000000000000002, [8, 8, 20, 20], [0, 0, 28, 28]),
            (.07, [7.999999999999999, 8, 20, 20], [0, 1, 27, 27]),
            (.07, [8.000000000000002, 8, 19.999999999999996, 20], [1, 1, 27, 27]),
            (.07, [8, 8, 20.000000000000004, 20], [1, 1, 28, 27]),
        )
        paths = []
        for padding, box, expected_box in cases:
            with self.subTest(padding=padding, bbox=box):
                result = self.generate(self.request(**binding, bbox=box, padding_points=padding))[0]
                paths.append(result['path'])
                self.assertEqual(result['canonical']['pixel_box'], expected_box)
                with pixels.crop(expected_box) as expected, self.image(result) as actual:
                    self.assertEqual(result['output_dimensions'], list(expected.size))
                    self.assertIsNone(ImageChops.difference(actual, expected).getbbox())
        self.assertEqual(len(set(paths)), len(cases))

    def test_source_pixel_exact_fractional_origin_xy_padding_clipping_and_rotation(self):
        pixels, binding = self.pixel_frame(1, 2, (100, 80))
        for top, bottom, expected_box in (
                ([8.75, 8.1, 20.25, 20.9], [8.75, 71.9, 20.25, 59.1], [1, 5, 28, 24]),
                ([.25, .1, 99.5, 79.8], [.25, 79.9, 99.5, .2], [0, 0, 100, 80])):
            for origin, box in (('TOPLEFT', top), ('BOTTOMLEFT', bottom)):
                for rotation in (0, 90, 180, 270):
                    with self.subTest(bbox=box, origin=origin, rotation=rotation):
                        result = self.generate(self.request(
                            **binding, bbox=box, origin=origin, padding_points=.0775,
                            output_rotation=rotation))[0]
                        self.assertEqual(result['canonical']['box_source_pixels'], top)
                        self.assertEqual(result['canonical']['pixel_box'], expected_box)
                        expected = pixels.crop(expected_box)
                        if rotation:
                            rotated = expected.transpose({
                                90: Image.Transpose.ROTATE_270,
                                180: Image.Transpose.ROTATE_180,
                                270: Image.Transpose.ROTATE_90}[rotation])
                            expected.close()
                            expected = rotated
                        with expected, self.image(result) as actual:
                            self.assertEqual(result['output_dimensions'], list(expected.size))
                            self.assertIsNone(ImageChops.difference(actual, expected).getbbox())

    def test_all_intrinsic_and_output_rotations_pdf_and_source(self):
        for page in range(1, 5):
            baseline = None
            for rotation in (0, 90, 180, 270):
                source = self.request(id=f's{page}-{rotation}', page=page, output_rotation=rotation)
                pdf = dict(source, id=f'p{page}-{rotation}', backend='pdf', render_scale=2)
                del pdf['resize_scale']
                a, b = self.generate(source, pdf)
                self.assertEqual(a['output_dimensions'], [100, 80] if rotation in (0, 180) else [80, 100])
                # PDFium can resample one boundary row differently when clipping.
                # Interior geometry and each backend's quarter-turns remain exact.
                ai, bi = self.image(a), self.image(b)
                inner = (1, 1, ai.width-1, ai.height-1)
                self.assertIsNone(ImageChops.difference(ai.crop(inner), bi.crop(inner)).getbbox())
                if rotation == 0:
                    baseline = (ai, bi)
                else:
                    operation = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[rotation]
                    for before, after in zip(baseline, (ai, bi)):
                        self.assertIsNone(ImageChops.difference(before.transpose(operation), after).getbbox())
                self.assertEqual(b['canonical']['intrinsic_rotation'], (page-1)*90)
                self.assertEqual(b['canonical']['cropbox'], [20.0, 15.0, 120.0, 95.0])

    def test_pdf_fractional_rounding_and_padding_clipping(self):
        request = self.request(backend='pdf', bbox=[.2, .3, 10.1, 10.7], render_scale=1.3, padding_points=1)
        del request['resize_scale']
        result = self.generate(request)[0]
        self.assertEqual(result['output_dimensions'], [14, 15])
        self.assertEqual(result['canonical']['rounding'], 'ceil-full-minus-ceil-margins')

    def test_rejects_entire_batch_before_writing(self):
        invalid = [dict(bbox=[0, 0, 0, 2]), dict(bbox=[2, 2, 1, 4]), dict(bbox=[-1, 0, 2, 4]),
                   dict(bbox=[0, 0, float('nan'), 2]), dict(origin='unknown'), dict(units='inches'),
                   dict(padding_points=-1), dict(resize_scale=True), dict(page=True), dict(output_rotation=True),
                   dict(extra=1), dict(units='source_pixels'), dict(render_scale=1), dict(id='detail')]
        for changes in invalid:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.generate(self.request(), self.request(**({'id': 'invalid'} | changes)))
            self.assertFalse((self.run/'cache').exists())

    def test_cache_identity_corruption_and_strict_json(self):
        a = self.generate(self.request())[0]
        b = self.generate(self.request(resize_scale=2))[0]
        self.assertNotEqual(a['path'], b['path'])
        self.assertEqual(a['path'], self.generate(self.request())[0]['path'])
        (self.run/a['path']).write_bytes(b'bad')
        with self.assertRaises(ValueError):
            self.generate(self.request())
        self.assertEqual((self.run/a['path']).read_bytes(), b'bad')
        path = self.root/'requests.json'
        path.write_text('{"kind":"native-en-crop-requests","kind":"x"}')
        with self.assertRaises(ValueError):
            crops(self.run, path, 'other')

    def test_source_hash_dimensions_and_native_frame_fail_closed(self):
        raster = self.run/'pages/page-0001/source.png'
        for extra in ({'source_sha256': '0'*64, 'source_dimensions': [200, 160]},
                      {'source_sha256': sha256(raster), 'source_dimensions': [200, 161]}):
            with self.assertRaises(ValueError):
                self.generate(self.request(units='source_pixels', **extra))
        request = self.request(page=2, ref='#/texts/0')
        del request['bbox']
        with self.assertRaises(ValueError):
            self.generate(request)
        request['page'] = 1
        with self.assertRaises(ValueError):
            self.generate(request)
        with Image.open(raster) as im:
            im.resize((100, 80)).save(self.root/'changed.png')
        raster.write_bytes((self.root/'changed.png').read_bytes())
        with self.assertRaises(ValueError):
            self.generate(self.request())

    def test_one_open_and_decode_per_batch_page(self):
        original_pdf = pdfium.PdfDocument
        original_open = Image.open
        with patch('scripts.manual_crop_geometry.pdfium.PdfDocument', wraps=original_pdf) as pdf, patch('scripts.manual_crop_geometry.Image.open', wraps=original_open) as images:
            self.generate(self.request(), self.request(id='second', bbox=[20, 20, 30, 30]))
        self.assertEqual(pdf.call_count, 1)
        source_calls = [c for c in images.call_args_list if str(c.args[0]).endswith('source.png')]
        self.assertEqual(len(source_calls), 1)

    def test_cache_dimensions_unknown_files_and_symlinks(self):
        record = self.generate(self.request())[0]
        path = self.run / record['path']
        metadata = path.with_suffix('.json')
        value = read_json(metadata)
        value['canonical']['output_dimensions'] = [1, 1]
        atomic_json(metadata, value)
        with self.assertRaises(ValueError):
            self.generate(self.request())
        metadata.unlink()
        path.unlink()
        (self.run/'cache/unknown.txt').write_text('unknown')
        with self.assertRaises(ValueError):
            self.generate(self.request())
        (self.run/'cache/unknown.txt').unlink()
        (self.run/'escape').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            crops(self.run, [self.request()], 'escape/cache')

    def test_source_dimensions_and_hash_change_cache_identity(self):
        first = self.generate(self.request())[0]
        path = self.run/'pages/page-0001/source.png'
        with Image.open(path) as image:
            resized = image.resize((100, 80))
        resized.save(path)
        manifest = read_json(self.run/'manifest.json')
        manifest['pages']['1']['files'][str(path.relative_to(self.run))] = sha256(path)
        atomic_json(self.run/'manifest.json', manifest)
        second = self.generate(self.request())[0]
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual(second['output_dimensions'], [50, 40])

    def test_native_reference_and_ambiguous_provenance(self):
        # A zero-origin, unrotated MediaBox has an unambiguous native frame.
        with pdfium.PdfDocument.new() as pdf:
            pdf.new_page(100, 80).close()
            pdf.save(self.source)
        manifest = read_json(self.run/'manifest.json')
        manifest['source_sha256'] = sha256(self.source)
        atomic_json(self.run/'manifest.json', manifest)
        request = self.request(ref='#/texts/0')
        del request['bbox']
        result = self.generate(request)[0]
        self.assertEqual(result['canonical']['box_points'], [10, 10, 40, 30])
        path = self.run/'pages/page-0001/en.json'
        native = read_json(path)
        native['texts'][0]['prov'] *= 2
        atomic_json(path, native)
        with self.assertRaises(ValueError):
            self.generate(request)

    def test_strict_envelope_and_pdf_source_integrity(self):
        request = self.request()
        envelope = {'kind': 'native-en-crop-requests', 'schema_version': 1, 'requests': [request]}
        self.assertEqual(crops(self.run, envelope, 'cache')['kind'], 'native-en-crop-materials')
        for change in ({'kind': 'other'}, {'schema_version': True}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                crops(self.run, envelope | change, 'cache')
        self.source.write_bytes(self.source.read_bytes() + b'\\n')
        with self.assertRaises(ValueError):
            self.generate(request)


if __name__ == '__main__':
    unittest.main()
