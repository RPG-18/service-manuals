"""PDF validation must not erase native numbers while stripping running furniture."""
import json
import unittest
from collections import defaultdict
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
import pypdfium2 as pdfium
from scripts import build_full_manual_pdf as builder

from scripts.verify_full_manual_pdf import (
    body_bottom_from_style, body_text, destination_location, find_field, footer_band_top,
    footer_residue, named_destinations, pdf_links, verify_render_derivative,
)
from scripts.manual_presentation import footer_display_text


def navigation_footer_pdf(*, anchor='nav1-texts-0', footer='Manual 2', landscape=False,
                          rotation=0, rule=True, extra_rule=False):
    """A real PDF name tree, outline, link and measured text/rule geometry."""
    width, height = (842, 595) if landscape else (595, 842)
    content = ('BT /F1 9.5 Tf 40 46 Td (BODY DESCENDER) Tj ET\n'
               f'BT /F1 9.5 Tf 40 21 Td ({footer}) Tj ET\n')
    if rule:
        content += f'0.4 w 40 33 m {width - 40} 33 l S\n'
    if extra_rule:
        content += f'0.4 w 40 38 m {width - 40} 38 l S\n'
    stream = content.encode('ascii')
    targets = {anchor: 500, 'notes-src1': 400, 'src1': 550}
    names = ' '.join(f'({name}) [3 0 R /XYZ 40 {y} null]' for name, y in sorted(targets.items()))
    objects = [
        (f'<< /Type /Catalog /Pages 2 0 R /Outlines 6 0 R '
         f'/Names << /Dests << /Names [{names}] >> >> >>').encode(),
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Rotate {rotation} '
         f'/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R /Annots [8 0 R] >>').encode(),
        f'<< /Length {len(stream)} >>\nstream\n'.encode() + stream + b'endstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Type /Outlines /First 7 0 R /Last 7 0 R /Count 1 >>',
        f'<< /Title (Heading) /Parent 6 0 R /Dest ({anchor}) >>'.encode(),
        f'<< /Type /Annot /Subtype /Link /Rect [40 500 100 510] /Dest ({anchor}) >>'.encode(),
    ]
    result = bytearray(b'%PDF-1.7\n')
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f'{number} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(result)
    result.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:
        result.extend(f'{offset:010d} 00000 n \n'.encode())
    result.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(result)


class PdfDestinationAndFooterTests(unittest.TestCase):
    def test_exact_pdf_names_match_real_outline_and_link_coordinates(self):
        with pdfium.PdfDocument(navigation_footer_pdf()) as pdf:
            targets = named_destinations(pdf, ['src1', 'nav1-texts-0', 'notes-src1', 'missing'])
            self.assertEqual(targets['src1'], {'page': 1, 'x': 40.0, 'y': 550.0})
            self.assertEqual(targets['notes-src1'], {'page': 1, 'x': 40.0, 'y': 400.0})
            self.assertIsNone(targets['missing'])
            bookmark = next(iter(pdf.get_toc()))
            self.assertEqual(destination_location(pdf, bookmark.get_dest().raw), targets['nav1-texts-0'])
            page = pdf[0]
            try:
                links = pdf_links(pdf, page, 1)
                self.assertEqual(links[0]['destination'], targets['nav1-texts-0'])
                self.assertNotEqual(links[0]['destination'], targets['src1'])
            finally:
                page.close()

    def test_tex_generated_alias_does_not_count_as_exact_pdf_destination(self):
        with pdfium.PdfDocument(navigation_footer_pdf(anchor='section*.3')) as pdf:
            targets = named_destinations(pdf, ['section*.3', 'nav1-texts-0'])
            self.assertIsNotNone(targets['section*.3'])
            self.assertIsNone(targets['nav1-texts-0'])

    def test_rule_bounded_footer_excludes_low_body_but_rejects_old_counter(self):
        bottom = body_bottom_from_style(r'\RequirePackage[a4paper,bottom=18mm]{geometry}')
        self.assertAlmostEqual(bottom, 18 * 72 / 25.4, places=5)
        for landscape in (False, True):
            for footer, residue in (('Manual 2', ''), ('712 Manual 2', '712'), ('Manual 1', '1'),
                                    ('Manual', '[missing output counter]')):
                with self.subTest(landscape=landscape, footer=footer):
                    with pdfium.PdfDocument(navigation_footer_pdf(landscape=landscape, footer=footer)) as pdf:
                        page = pdf[0]
                        textpage = page.get_textpage()
                        try:
                            self.assertIn('BODY', textpage.get_text_bounded(bottom=0, top=55))
                            top = footer_band_top(page, bottom)
                            self.assertLess(top, bottom)
                            band = textpage.get_text_bounded(bottom=0, top=top)
                            self.assertNotIn('BODY', band)
                            self.assertEqual(footer_residue(band, 2, ['Manual'], page_number_offset=0), residue)
                        finally:
                            textpage.close()
                            page.close()

    def test_footer_geometry_rejects_rotation_missing_and_ambiguous_rules(self):
        for options in ({'rotation': 90}, {'rule': False}, {'extra_rule': True}):
            with self.subTest(options=options), pdfium.PdfDocument(navigation_footer_pdf(**options)) as pdf:
                page = pdf[0]
                try:
                    with self.assertRaises(ValueError):
                        footer_band_top(page, 18 * 72 / 25.4)
                finally:
                    page.close()

    def test_style_geometry_requires_explicit_consistent_bottom(self):
        portrait = r'\RequirePackage[bottom=18mm]{geometry}'
        self.assertEqual(body_bottom_from_style(portrait + r'\newgeometry{bottom=1.8cm}'),
                         body_bottom_from_style(portrait))
        for style in ('', r'\RequirePackage[top=19mm]{geometry}',
                      portrait + r'\newgeometry{bottom=20mm}'):
            with self.subTest(style=style), self.assertRaises(ValueError):
                body_bottom_from_style(style)

    def test_physical_output_counter_preserves_body_numbers(self):
        body = '712 SHOTGUN 650\nValue 22'
        self.assertEqual(body_text(body + '\nManual\n22', 22, ['Manual'],
                                   header='', page_number_offset=0), body)
        self.assertEqual(footer_residue('Manual 22', 22, ['Manual'], page_number_offset=0), '')
        self.assertNotEqual(footer_residue('Manual 21', 22, ['Manual'], page_number_offset=0), '')


class FooterTextTests(unittest.TestCase):
    def test_source_counter_is_removed_without_changing_title_or_edition(self):
        title = 'ROYAL ENFIELD - INTERCEPTOR BEAR 650 СЕРВИСНОЕ РУКОВОДСТВО'
        source = 'ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL'
        for en, ru, expected in (
            ('13', '13', ''),
            ('13 ' + source, '13 ' + title, title),
            (source + ' 13', title + '\n13', title),
            ('SERVICE MANUAL ROYAL ENFIELD - INTERCEPTOR BEAR 650 13',
             'СЕРВИСНОЕ РУКОВОДСТВО ROYAL ENFIELD - INTERCEPTOR BEAR 650 13',
             'СЕРВИСНОЕ РУКОВОДСТВО ROYAL ENFIELD - INTERCEPTOR BEAR 650'),
            (source, title, title),
            ('EDITION - 1 OCT 2024', 'ИЗДАНИЕ — 1 ОКТЯБРЯ 2024', 'ИЗДАНИЕ — 1 ОКТЯБРЯ 2024'),
        ):
            with self.subTest(source=en):
                self.assertEqual(footer_display_text(en, ru), expected)

    def test_source_page_number_cannot_delete_decimal_or_interval(self):
        body = 'Интервал 37.5; после 37,500 km. Рис. 5.1.37'
        for footer in ('Руководство\n37', '37\nРуководство'):
            with self.subTest(footer=footer):
                extracted = body_text(body + '\n' + footer + '\n41', 42, ['Руководство', '37'])
                self.assertEqual(extracted, body)
                self.assertTrue(find_field('37.5', extracted))
                self.assertTrue(find_field('37,500 km', extracted))

    def test_separate_source_and_output_counters_on_one_line(self):
        body = 'Excellon 5.5.1115.25'
        self.assertEqual(body_text(body + '\nРуководство\n15 12', 13, ['Руководство', '15']), body)

    def test_footer_matching_does_not_remove_an_identical_body_line(self):
        body = 'Руководство\n37'
        self.assertEqual(body_text(body + '\nРуководство\n37 9', 10, ['Руководство', '37']), body)


class PublicationInputTests(unittest.TestCase):
    def test_pilot_keeps_shared_index_whole_and_rejects_foreign_ids(self):
        self.assertEqual(builder.selected_pages('1,707', 712, [707, 708]), [1, 707, 708])
        for selection in ('713', '0', '5-2', '', '2-x'):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                builder.selected_pages(selection, 712)

    def test_existing_output_rejected_before_inputs_are_touched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            output = root / 'artifacts/existing'
            output.mkdir(parents=True)
            sentinel = output / 'keep'
            sentinel.write_text('immutable')
            with patch.object(builder, 'REPO', root):
                with self.assertRaises(ValueError):
                    builder.Assembly(output)
            self.assertEqual(sentinel.read_text(), 'immutable')

    def test_invalid_inputs_do_not_create_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            output = root / 'artifacts/new'
            config = root / 'publication.json'
            config.write_text('{"kind": "unsupported", "schema_version": 1}')
            with patch.object(builder, 'REPO', root):
                with self.assertRaises(ValueError):
                    builder.Assembly(output, config)
            self.assertFalse(output.exists())

    def test_changed_bound_input_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'ru.json'
            path.write_text('accepted')
            accepted = builder.digest(path)
            path.write_text('changed')
            inputs = builder.PublicationInputs.__new__(builder.PublicationInputs)
            inputs.paths = {}
            with patch.object(builder, 'REPO', root), self.assertRaises(ValueError):
                inputs.check(path, accepted)

    def test_inventory_includes_page_and_table_image_refs(self):
        image = {'uri': 'images/native.webp', 'mimetype': 'image/webp', 'dpi': 144,
                 'size': {'width': 2, 'height': 1}}
        doc = {'pages': {'9': {'image': image}}, 'pictures': [{'image': image}], 'tables': [{'image': image}]}
        self.assertEqual(set(builder.native_images(doc)), {'/pages/9/image', '/pictures/0/image', '/tables/0/image'})

    def test_recovered_image_requires_current_hash_bound_extraction_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            page = root / 'pages/page-0001'
            page.mkdir(parents=True)
            en = page / 'en.json'
            en.write_text('reviewed EN')
            image = page / 'recovered.webp'
            image.write_bytes(b'recovered source pixels')
            handoff = page / 'handoff.json'
            handoff.write_text(json.dumps({
                'en_sha256': builder.digest(en),
                'visual_evidence': [{'path': 'pages/page-0001/recovered.webp',
                                     'sha256': builder.digest(image)}],
            }))
            inputs = builder.PublicationInputs.__new__(builder.PublicationInputs)
            inputs.base_dir, inputs.overlay_dir, inputs.paths = root, None, {}
            inputs.base = {'pages': {'1': {
                'files': {}, 'extraction_handoff_path': 'pages/page-0001/handoff.json',
                'extraction_handoff_sha256': builder.digest(handoff),
            }}}
            with patch.object(builder, 'REPO', root):
                bindings = inputs.accepted_image_hashes(1, page, {'/pictures/0/image': {'uri': 'recovered.webp'}})
                self.assertEqual(bindings, {image: builder.digest(image)})
                image.write_bytes(b'changed pixels')
                with self.assertRaises(ValueError):
                    inputs.check(image, bindings[image])
                en.write_text('changed EN')
                with self.assertRaises(ValueError):
                    inputs.accepted_image_hashes(1, page, {'/pictures/0/image': {'uri': 'recovered.webp'}})



class RenderDerivativeTests(unittest.TestCase):
    def test_exact_rgba_derivative_and_changed_pixels_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            native = output / 'native.webp'
            image = Image.new('RGBA', (2, 1))
            image.putdata([(71, 32, 19, 0), (201, 31, 47, 128)])
            image.save(native, format='WEBP', lossless=True, exact=True)
            before = native.read_bytes()
            derivative = builder.render_image_copy(native, output, native.name)
            record = {'copy': native.name, **derivative}
            verify_render_derivative(record, output)
            self.assertEqual(native.read_bytes(), before)
            target = output / derivative['render_copy']
            with Image.open(target) as rendered:
                changed = rendered.convert('RGBA')
            changed.putpixel((0, 0), (0, 0, 0, 0))
            changed.save(target, format='PNG')
            record['render_sha256'] = builder.digest(target)
            with self.assertRaisesRegex(ValueError, 'exact native RGBA'):
                verify_render_derivative(record, output)

    def test_publication_crop_preserves_native_pixels_and_rejects_wrong_region(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            native = output / 'native.webp'
            image = Image.new('RGBA', (3, 2))
            image.putdata([(71, 32, 19, 0), (201, 31, 47, 128), (12, 41, 99, 255),
                           (9, 8, 7, 0), (80, 70, 60, 255), (50, 40, 30, 255)])
            image.save(native, format='WEBP', lossless=True, exact=True)
            before = native.read_bytes()
            derivative = builder.render_image_crop(native, output, native.name, [0, 0, 2, 2])
            record = {'copy': native.name, **derivative}
            verify_render_derivative(record, output)
            self.assertEqual(native.read_bytes(), before)
            record['crop'] = [1, 0, 3, 2]
            with self.assertRaisesRegex(ValueError, 'exact native RGBA'):
                verify_render_derivative(record, output)
            for bounds in ([0, 0, 4, 2], [0.5, 0, 2, 2], [1, 1, 1, 2]):
                with self.subTest(bounds=bounds), self.assertRaisesRegex(ValueError, 'Invalid native pixel crop'):
                    builder.render_image_crop(native, output, native.name, bounds)


class PublicationRenderingTests(unittest.TestCase):
    def assembly(self):
        assembly = builder.Assembly.__new__(builder.Assembly)
        assembly.page, assembly.recorded, assembly.seen = 707, set(), set()
        assembly.blocked = {}
        assembly.manifest = {'fields': [], 'normalizations': [], 'tables': [], 'layout_warnings': []}
        return assembly

    def render_native_page(self, directory, doc, layout, blocked):
        """Exercise native traversal, real table/image rendering and the public ledger."""
        assembly = self.assembly()
        assembly.inputs = SimpleNamespace(
            directory=lambda page: directory, documents={707: {'en': doc, 'ru': doc}})
        assembly.base = {'pages': {'707': {'source_blocked_pointers': blocked}}}
        assembly.overlay = {'target_pages': []}
        assembly.mapping = {'pages': {'707': layout}}
        assembly.warning_map = {}
        assembly.presentation = {'pages': {'707': {
            'blank': None, 'divider': None, 'footers': {}, 'image_text': {}}}}
        assembly.navigation = {}
        assembly.config = {'footer': 'SHOTGUN 650'}
        assembly.output, assembly.directory = directory, directory
        assembly.output_tex = []
        assembly.assets_seen, assembly.image_records = set(), {}
        assembly.manifest.update(
            excluded_pages=[], physical_pages=[], pages=[], images=[],
            presentation={'dividers': [], 'footers': [], 'image_text': []})
        (directory / 'images').mkdir()
        with patch.object(builder, 'REPO', directory.resolve()):
            assembly.build_page(707)
        return assembly, ''.join(assembly.output_tex)

    def native_document(self, texts, tables=(), pictures=(), order=()):
        return {
            'texts': [{'self_ref': f'#/texts/{i}', 'text': text, 'label': 'text',
                       'children': []} for i, text in enumerate(texts)],
            'tables': list(tables), 'pictures': list(pictures), 'groups': [],
            'body': {'self_ref': '#/body', 'children': [{'$ref': ref} for ref in order]},
            'furniture': {'self_ref': '#/furniture', 'children': []},
            'pages': {'707': {'size': {'width': 595, 'height': 842}}},
        }

    def test_reviewed_table_duplicate_renders_once_and_keeps_blocked_alias(self):
        cells = [
            {'text': text, 'start_row_offset_idx': 0, 'end_row_offset_idx': 1,
             'start_col_offset_idx': col, 'end_col_offset_idx': col + 1,
             'row_span': 1, 'col_span': 1, 'column_header': False,
             'row_header': False, 'row_section': False}
            for col, text in enumerate(('Предельно допустимое значение:', '0.10 mm'))]
        table = {'self_ref': '#/tables/0',
                 'data': {'num_rows': 1, 'num_cols': 2, 'table_cells': cells}}
        pointers = [f'/tables/0/data/table_cells/{i}/text' for i in range(2)]
        proof = {'cell_pointers': pointers, 'reason': 'One visually reviewed original row.'}
        doc = self.native_document(
            ['Предельно допустимое значение: 0.10 mm'], tables=[table],
            order=['#/texts/0', '#/tables/0'])
        for blocked_cell in (False, True):
            with self.subTest(blocked_cell=blocked_cell), tempfile.TemporaryDirectory() as tmp:
                blocked = {'/texts/0/text': 'Unresolved source value'}
                if blocked_cell:
                    blocked[pointers[0]] = 'Same unresolved source value'
                assembly, content = self.render_native_page(
                    Path(tmp), doc, {'table_text_duplicates': {'#/texts/0': proof}}, blocked)
                self.assertEqual(content.count('Предельно допустимое значение:'), 1)
                self.assertEqual(content.count('0.10 mm'), 1)
                self.assertIn(r'Предельно допустимое значение:\fieldnote{707} & 0.10 mm', content)
                self.assertEqual(content.count(r'\fieldnote{707}'), 1)
                fields = {item['pointer']: item for item in assembly.manifest['fields']}
                self.assertEqual(set(fields), set(builder.native_fields(doc)))
                alias = fields['/texts/0/text']
                self.assertEqual(alias['representation'], 'table_text_duplicate')
                self.assertEqual(alias['rendered_pointers'], pointers)
                self.assertEqual(alias['evidence'], proof)
                self.assertTrue(alias['source_blocked'])
                self.assertEqual(assembly.manifest['tables'][0]['rows'], 1)
                self.assertEqual(assembly.manifest['tables'][0]['cols'], 2)

    def test_picture_safety_group_uses_reviewed_order_without_losing_native_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            Image.new('RGB', (24, 24), 'white').save(directory / 'cap.png')
            picture = {
                'self_ref': '#/pictures/0',
                'image': {'uri': 'cap.png', 'mimetype': 'image/png', 'dpi': 144,
                          'size': {'width': 24, 'height': 24}},
                'children': [{'$ref': '#/texts/0'}, {'$ref': '#/texts/1'}, {'$ref': '#/texts/2'}]}
            # Native extraction order is deliberately not the reviewed reading order.
            doc = self.native_document(
                ['ТОРМОЗНУЮ ЖИДКОСТЬ', 'ИСПОЛЬЗУЙТЕ ТОЛЬКО DOT 4', 'ИЗ ЗАПЕЧАТАННОЙ ЁМКОСТИ'],
                pictures=[picture],
                order=['#/texts/0', '#/pictures/0', '#/texts/1', '#/texts/2'])
            refs = ['#/texts/1', '#/texts/0', '#/texts/2']
            group = {'picture_ref': '#/pictures/0', 'position': 'after', 'text_refs': refs,
                     'evidence': {'reason': 'Reviewed cap warning reading order.'}}
            assembly, content = self.render_native_page(
                directory, doc, {'picture_text_groups': [group]},
                {'/texts/1/text': 'Unresolved source warning'})
            paragraph = (r'ИСПОЛЬЗУЙТЕ ТОЛЬКО DOT 4\fieldnote{707} '
                         'ТОРМОЗНУЮ ЖИДКОСТЬ ИЗ ЗАПЕЧАТАННОЙ ЁМКОСТИ')
            self.assertIn('\\par ' + paragraph + '\\par', content)
            self.assertLess(content.index(r'\includegraphics'), content.index(paragraph))
            for text in (node['text'] for node in doc['texts']):
                self.assertEqual(content.count(builder.styled(text)), 1)
            self.assertEqual(content.count(r'\fieldnote{707}'), 1)
            fields = assembly.manifest['fields']
            self.assertEqual({item['pointer'] for item in fields}, set(builder.native_fields(doc)))
            self.assertEqual([item['pointer'] for item in fields], [ref[1:] + '/text' for ref in refs])
            self.assertTrue(all(item['representation'] == 'text' for item in fields))
            self.assertTrue(all(item['picture_text_group'] == group for item in fields))
            self.assertEqual([item['ref'] for item in assembly.manifest['images']], ['#/pictures/0'])

    def test_blocked_index_entry_gets_full_field_dagger(self):
        assembly = self.assembly()
        assembly.blocked = {'/texts/0/text': 'source reason'}
        content = assembly.field('/texts/0/text', 'Подшипник', 'index_entry')
        self.assertEqual(content, r'Подшипник\fieldnote{707}')
        self.assertTrue(assembly.manifest['fields'][0]['source_blocked'])

    def test_split_index_accounts_once_and_marks_each_rendered_entry(self):
        assembly = self.assembly()
        pointer = '/texts/0/text'
        whole = 'Датчик\nКолёса'
        parts = [{'part': 0, 'text': 'Датчик', 'source_text': 'Sensor', 'text_span': [0, 6], 'source_span': [0, 6]},
                 {'part': 1, 'text': 'Колёса', 'source_text': 'Wheels', 'text_span': [7, 13], 'source_span': [7, 13]}]
        entries = [{'page': 707, 'pointer': pointer, **part} for part in parts]
        plan = {'entries': entries, 'source_headings': [], 'furniture': [], 'pictures': [],
                'groups': [{'group': 'Д', 'start': 0, 'stop': 1}, {'group': 'К', 'start': 1, 'stop': 2}],
                'field_parts': [{'page': 707, 'pointer': pointer, 'text': whole, 'parts': parts}]}
        doc = {'texts': [{'text': whole}], 'tables': []}
        assembly.inputs = SimpleNamespace(index_pages=[707], documents={707: {'en': doc, 'ru': doc}}, index_plan=plan)
        assembly.base = {'pages': {'707': {'source_blocked_pointers': {pointer: 'reason'}}}}
        assembly.config = {'footer': 'SHOTGUN 650'}
        assembly.notes = {707: [{}]}
        assembly.output_tex = []
        assembly.manifest.update(physical_pages=[], pages=[])
        assembly.build_index()
        self.assertEqual(len(assembly.manifest['fields']), 1)
        self.assertEqual(assembly.manifest['fields'][0]['representation'], 'index_entry_parts')
        self.assertEqual(assembly.manifest['fields'][0]['text'], whole)
        output = ''.join(assembly.output_tex)
        self.assertIn(r'Датчик\fieldnote{707}', output)
        self.assertIn(r'Колёса\fieldnote{707}', output)

    def test_rich_alias_blocker_marks_cell_and_preserves_semantic_child(self):
        assembly = self.assembly()
        assembly.blocked = {'/texts/0/text': 'source reason'}
        assembly.columns = False
        assembly.table_images = defaultdict(list)
        assembly.appended_columns = {}
        assembly.nodes = {'#/texts/0': {'text': 'Данные', 'children': [{'cref': '#/texts/1'}]}}
        assembly.render = Mock(return_value='ПРЕДУПРЕЖДЕНИЕ')
        cell = {k: 0 for k in ('start_row_offset_idx', 'end_row_offset_idx', 'start_col_offset_idx',
                              'end_col_offset_idx', 'row_span', 'col_span', 'column_header', 'row_header', 'row_section')}
        cell.update(text='Данные', ref={'$ref': '#/texts/0'})
        table = {'self_ref': '#/tables/0', 'data': {'num_rows': 1, 'num_cols': 1, 'table_cells': [cell]}}
        with patch.object(builder, 'render_table', side_effect=lambda node, callback, **kwargs: callback(cell, 0)):
            content = assembly.table(table)
        self.assertIn(r'Данные\fieldnote{707}', content)
        self.assertIn('ПРЕДУПРЕЖДЕНИЕ', content)
        assembly.render.assert_called_once_with('#/texts/1')
        self.assertEqual(len(assembly.manifest['fields']), 2)

    def test_picture_table_and_warning_children_are_not_suppressed(self):
        assembly = self.assembly()
        assembly.columns, assembly.picture_tables, assembly.special_tools, assembly.tool_rows = False, {}, {}, {}
        assembly.graphic = Mock(return_value='IMAGE')
        assembly.render = Mock(side_effect=lambda ref: {'#/tables/0': 'TABLE', '#/texts/0': 'WARNING'}[ref])
        picture = {'self_ref': '#/pictures/0', 'children': [{'$ref': '#/tables/0'}, {'cref': '#/texts/0'}]}
        content = assembly.picture(picture)
        self.assertIn('TABLEWARNING', content)
        self.assertEqual(assembly.render.call_count, 2)

    def test_tool_row_consumes_complete_label_once_and_keeps_warning_child(self):
        assembly = self.assembly()
        assembly.columns, assembly.picture_tables, assembly.special_tools = False, {}, {}
        assembly.tool_rows = {'#/pictures/0': ['#/texts/0', '#/texts/1']}
        assembly.nodes = {'#/texts/0': {'text': 'Головка 10 mm', 'children': []},
                          '#/texts/1': {'text': 'Момент 10 N-m', 'children': []}}
        assembly.graphic = Mock(return_value='HAND')
        assembly.render = Mock(return_value='ПРЕДУПРЕЖДЕНИЕ')
        picture = {'self_ref': '#/pictures/0', 'children': [{'$ref': '#/texts/2'}]}
        content = assembly.picture(picture)
        self.assertIn('HAND & Головка 10 mm', content)
        self.assertIn('Момент 10 N-m', content)
        self.assertIn('ПРЕДУПРЕЖДЕНИЕ', content)
        self.assertEqual({item['pointer'] for item in assembly.manifest['fields']},
                         {'/texts/0/text', '/texts/1/text'})
        with self.assertRaisesRegex(ValueError, 'consumed twice'):
            assembly.text_inline('#/texts/0')

    def test_source_only_tool_trigger_keeps_missing_icon_and_label_together(self):
        assembly = self.assembly()
        assembly.source_tool_triggers = {
            '#/texts/0': {'id': 'source-tool-707-0', 'text_refs': ['#/texts/0', '#/texts/1']}}
        assembly.nodes = {'#/texts/0': {'text': 'Щуп', 'children': []},
                          '#/texts/1': {'text': '0.10mm', 'children': []}}
        assembly.deferred_texts, assembly.deferred_warning_refs = {'#/texts/1'}, set()
        assembly.source_tool_graphic = Mock(return_value='SOURCE_HAND')
        content = assembly.render('#/texts/0')
        self.assertIn('SOURCE_HAND & Щуп', content)
        self.assertIn('0.10mm', content)
        self.assertEqual(assembly.render('#/texts/1'), '')
        self.assertEqual(assembly.render('#/texts/0'), '')

    def test_shotgun_footer_preserves_model_and_edition_but_rejects_old_counter(self):
        footer = 'ROYAL ENFIELD — SHOTGUN 650 — СЕРВИСНОЕ РУКОВОДСТВО'
        edition = 'V1 - DEC2023'
        self.assertEqual(footer_residue(footer + '\n' + edition + '\n21', 22, [footer, edition]), '')
        self.assertEqual(footer_residue('712 ' + footer + '\n21', 22, [footer]), '712')
        self.assertNotEqual(footer_residue(footer, 22, [footer]), '')
        body = '712 ROYAL ENFIELD — SHOTGUN 650 †\nТехнический текст'
        self.assertEqual(body_text(body + '\n' + footer + '\n21', 22, [footer], header=''), body)


if __name__ == '__main__':
    unittest.main()
