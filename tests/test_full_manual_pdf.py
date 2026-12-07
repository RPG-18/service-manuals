"""PDF validation must not erase native numbers while stripping running furniture."""
import json
import shutil
import unittest
from collections import defaultdict
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
import pypdfium2 as pdfium
from scripts import build_full_manual_pdf as builder

from scripts.manual_latex_project import ProjectWriter, navigation_label, text as fragment_text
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

    def project(self, assembly, directory, entries=()):
        assembly.writer = ProjectWriter(directory, 'fixture.tex', entries)

    def expanded(self, directory, path='fixture.tex'):
        import re
        return re.sub(r'\\input\{([^}]+)\}%\n',
                      lambda match: self.expanded(directory, match[1]),
                      (directory / path).read_text())

    def native_assembly(self, directory, documents, entries=(), selected=None, layouts=None,
                        blocked=None, excluded=()):
        """Real native renderer with a full map and a separately selected navigation map."""
        selected = sorted(documents) if selected is None else selected
        assembly = self.assembly()
        assembly.inputs = SimpleNamespace(
            directory=lambda page: directory,
            documents={page: {'en': doc, 'ru': doc} for page, doc in documents.items()},
            requested=selected, entries=[e for e in entries if e['page'] in selected],
            config_path=directory / 'config.json', index_pages=[])
        assembly.base = {'pages': {str(page): {'source_blocked_pointers': (blocked or {}).get(page, {})}
                                   for page in documents}}
        assembly.overlay = {'target_pages': []}
        assembly.mapping = {'pages': {str(page): layout for page, layout in (layouts or {}).items()}}
        assembly.warning_map = {}
        assembly.presentation = {'pages': {str(page): {
            'blank': {'reason': 'Reviewed blank fixture'} if page in excluded else None,
            'divider': None, 'footers': {}, 'image_text': {}} for page in documents}}
        assembly.navigation = defaultdict(list)
        for entry in assembly.inputs.entries:
            assembly.navigation[(entry['page'], entry['ref'])].append(entry)
        assembly.config = {'footer': 'FIXTURE 650'}
        assembly.output, assembly.directory = directory, directory
        self.project(assembly, directory, entries)
        assembly.assets_seen, assembly.image_records = set(), {}
        assembly.notes = defaultdict(list)
        assembly.manifest.update(
            excluded_pages=[], physical_pages=[], pages=[], images=[], translator_notes=[],
            presentation={'dividers': [], 'footers': [], 'image_text': []})
        (directory / 'images').mkdir()
        return assembly

    def render_native_page(self, directory, doc, layout, blocked):
        """Exercise native traversal, real table/image rendering and the public ledger."""
        assembly = self.native_assembly(directory, {707: doc}, layouts={707: layout},
                                        blocked={707: blocked})
        with patch.object(builder, 'REPO', directory.resolve()):
            assembly.build_page(707)
        return assembly, self.expanded(directory)

    def native_document(self, texts, tables=(), pictures=(), order=()):
        return {
            'texts': [{'self_ref': f'#/texts/{i}', 'text': text, 'label': 'text',
                       'children': []} for i, text in enumerate(texts)],
            'tables': list(tables), 'pictures': list(pictures), 'groups': [],
            'body': {'self_ref': '#/body', 'children': [{'$ref': ref} for ref in order]},
            'furniture': {'self_ref': '#/furniture', 'children': []},
            'pages': {'707': {'size': {'width': 595, 'height': 842}}},
        }

    def nav(self, page, ref, level, title, *, synthetic=False):
        return {'page': page, 'ref': ref, 'level': level, 'title': title,
                'synthetic': synthetic}

    def native_table(self, values):
        return {'self_ref': '#/tables/0', 'data': {
            'num_rows': 1, 'num_cols': len(values),
            'table_cells': [
                {'text': value, 'start_row_offset_idx': 0, 'end_row_offset_idx': 1,
                 'start_col_offset_idx': col, 'end_col_offset_idx': col + 1,
                 'row_span': 1, 'col_span': 1, 'column_header': False,
                 'row_header': False, 'row_section': False}
                for col, value in enumerate(values)]}}

    def assert_native_once(self, assembly, documents):
        expected = {(page, pointer) for page, doc in documents.items()
                    for pointer in builder.native_fields(doc)}
        actual = [(field['page'], field['pointer']) for field in assembly.manifest['fields']]
        self.assertEqual(set(actual), expected)
        self.assertEqual(len(actual), len(expected))

    def test_native_same_page_boundaries_preserve_one_column_wrapper_and_exact_targets(self):
        doc = self.native_document(
            ['Chapter native', 'First native', 'Nested native', 'Last native'],
            tables=[self.native_table(['Cell alpha', 'Cell beta'])],
            order=['#/texts/0', '#/texts/1', '#/tables/0', '#/texts/2', '#/texts/3'])
        for node in doc['texts']:
            node['label'] = 'section_header'
        entries = [
            self.nav(707, '#/texts/0', 'section', 'Chapter native'),
            self.nav(707, '#/texts/1', 'subsection', 'First native'),
            self.nav(707, '#/tables/0', 'subsection', 'Synthetic table title', synthetic=True),
            self.nav(707, '#/texts/2', 'subsubsection', 'Nested native'),
            self.nav(707, '#/texts/3', 'subsection', 'Last native')]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, {707: doc}, entries)
            with patch.object(builder, 'REPO', directory.resolve()):
                assembly.build_page(707)
            content = self.expanded(directory)
            self.assert_native_once(assembly, {707: doc})
            self.assertEqual(assembly.writer.emitted, entries)
            for entry in entries:
                self.assertEqual(content.count(r'\manualanchor{' + navigation_label(entry) + '}'), 1)
            for node in doc['texts']:
                self.assertEqual(content.count('{' + node['text'] + '}'), 2)  # TOC plus visible heading
            for value in ('Cell alpha', 'Cell beta'):
                self.assertEqual(content.count(value), 1)
            self.assertEqual(content.count(r'\blockhead{Synthetic table title}'), 1)
            self.assertEqual(content.count(r'\manualanchor{src707}'), 1)
            self.assertEqual(content.count(r'\sourcehead{707}'), 1)
            self.assertEqual(content.count(r'\begin{multicols}{2}'), 1)
            self.assertEqual(content.count(r'\end{multicols}'), 1)
            tokens = [r'\sectionhead{Chapter native}', r'\blockhead{First native}',
                      r'\blockhead{Synthetic table title}', 'Cell alpha',
                      r'\blockhead{Nested native}', r'\blockhead{Last native}']
            positions = [content.index(token) for token in tokens]
            self.assertEqual(positions, sorted(positions))
            chapter = directory / 'tex/chapters/nav707-texts-0'
            self.assertIn('Cell alpha', (chapter / 'nav707-tables-0.tex').read_text())
            self.assertIn('Nested native', (chapter / 'nav707-texts-2.tex').read_text())

    def test_native_atomic_warning_and_compact_picture_keep_navigation_inside_arguments(self):
        for compact in (False, True):
            with self.subTest(compact=compact), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                if compact:
                    Image.new('RGB', (24, 24), 'white').save(directory / 'cap.png')
                    picture = {'self_ref': '#/pictures/0',
                               'image': {'uri': 'cap.png', 'mimetype': 'image/png', 'dpi': 144,
                                         'size': {'width': 24, 'height': 24}},
                               'children': [{'$ref': '#/texts/1'}, {'$ref': '#/texts/2'}]}
                    doc = self.native_document(
                        ['Chapter', 'Atomic first', 'Atomic second'], pictures=[picture],
                        order=['#/texts/0', '#/pictures/0'])
                    layout = {'picture_text_groups': [{
                        'picture_ref': '#/pictures/0', 'position': 'after',
                        'text_refs': ['#/texts/1', '#/texts/2'],
                        'evidence': {'reason': 'Reviewed fixture paragraph'}}]}
                    command = r'\manualcompactblock{'
                else:
                    doc = self.native_document(
                        ['Chapter', 'WARNING', 'Atomic first', 'Atomic second'],
                        order=['#/texts/0', '#/texts/1', '#/texts/2', '#/texts/3'])
                    layout = {'warning_groups': {'#/texts/1': ['#/texts/2', '#/texts/3']}}
                    command = r'\manualwarning{warning}{WARNING}{'
                first = 1 if compact else 2
                entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                           self.nav(707, f'#/texts/{first}', 'subsection', 'First'),
                           self.nav(707, f'#/texts/{first + 1}', 'subsubsection', 'Second')]
                assembly = self.native_assembly(directory, {707: doc}, entries,
                                                layouts={707: layout})
                with patch.object(builder, 'REPO', directory.resolve()):
                    assembly.build_page(707)
                content = self.expanded(directory)
                self.assertEqual(content.count(command), 1)
                self.assert_native_once(assembly, {707: doc})
                self.assertEqual(assembly.writer.emitted, entries)
                atomic_files = [path for path in directory.rglob('*.tex')
                                if command in path.read_text()]
                self.assertEqual(len(atomic_files), 1)
                raw = atomic_files[0].read_text()
                start = raw.index(command)
                # All navigation and native body text must be in the same complete argument.
                depth, end = 0, None
                argument_start = start + len(command) - 1
                for offset in range(argument_start, len(raw)):
                    depth += (raw[offset] == '{') - (raw[offset] == '}')
                    if depth == 0:
                        end = offset
                        break
                self.assertIsNotNone(end)
                argument = raw[argument_start:end + 1]
                self.assertNotIn(r'\input{', argument)
                for entry in entries[1:]:
                    self.assertIn(r'\manualanchor{' + navigation_label(entry) + '}', argument)
                for value in ('Atomic first', 'Atomic second'):
                    self.assertEqual(content.count(value), 1)
                    self.assertIn(value, argument)

    def test_native_landscape_keeps_table_and_wrapper_order(self):
        doc = self.native_document(['Wide chapter'], tables=[self.native_table(
            [f'Wide cell {col}' for col in range(8)])], order=['#/texts/0', '#/tables/0'])
        entries = [self.nav(707, '#/texts/0', 'section', 'Wide chapter'),
                   self.nav(707, '#/tables/0', 'subsection', 'Wide table', synthetic=True)]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, {707: doc}, entries)
            with patch.object(builder, 'REPO', directory.resolve()):
                assembly.build_page(707)
            content = self.expanded(directory)
            self.assertEqual(content.count(r'\begin{manuallandscape}'), 1)
            self.assertEqual(content.count(r'\end{manuallandscape}'), 1)
            self.assertNotIn(r'\begin{multicols}', content)
            self.assertLess(content.index(r'\begin{manuallandscape}'), content.index(r'\manualanchor{src707}'))
            self.assertLess(content.index('Wide cell 7'), content.index(r'\end{manuallandscape}'))
            self.assert_native_once(assembly, {707: doc})

    def test_native_pilot_gaps_preface_and_exclusion_restore_full_map_owners(self):
        entries = [self.nav(10, '#/texts/0', 'section', 'Omitted chapter A'),
                   self.nav(11, '#/texts/0', 'subsection', 'Omitted subsection A'),
                   self.nav(20, '#/texts/0', 'section', 'Omitted chapter B'),
                   self.nav(21, '#/texts/0', 'subsection', 'Omitted subsection B')]
        docs = {page: self.native_document([value], order=['#/texts/0'])
                for page, value in ((2, 'Useful preface'), (12, 'Pilot continuation'),
                                    (22, 'After skipped chapter'), (23, 'Excluded body'))}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, docs, entries, excluded=[23])
            with patch.object(builder, 'REPO', directory.resolve()):
                for page in docs:
                    assembly.build_page(page)
            content = self.expanded(directory)
            self.assertEqual(assembly.writer.emitted, [])
            for entry in entries:
                self.assertNotIn(entry['title'], content)
                self.assertNotIn(navigation_label(entry) + '}', content)
            for page in (2, 12, 22):
                self.assertEqual(content.count(docs[page]['texts'][0]['text']), 1)
                self.assertEqual(content.count(r'\manualanchor{src' + str(page) + '}'), 1)
            self.assertIn('Useful preface', (directory / 'tex/frontmatter/source-preface.tex').read_text())
            self.assertIn('Pilot continuation', (
                directory / 'tex/chapters/nav10-texts-0/nav11-texts-0.tex').read_text())
            self.assertIn('After skipped chapter', (
                directory / 'tex/chapters/nav20-texts-0/nav21-texts-0.tex').read_text())
            self.assertNotIn('Excluded body', content)
            self.assertNotIn(r'\manualanchor{src23}', content)
            self.assertEqual(assembly.manifest['physical_pages'], [2, 12, 22])
            self.assertEqual(assembly.manifest['excluded_pages'][0]['physical_page'], 23)
            self.assert_native_once(assembly, docs)

    def test_native_leading_lower_levels_keep_preface_owners_full_and_pilot(self):
        for leading_level in ('subsection', 'subsubsection'):
            entries = [
                self.nav(240, '#/texts/0', leading_level, 'Leading heading'),
                self.nav(250, '#/texts/0', 'subsection', 'First preface heading'),
                self.nav(300, '#/texts/0', 'subsection', 'Second preface heading'),
                self.nav(310, '#/texts/0', 'subsubsection', 'Nested preface heading'),
                self.nav(340, '#/texts/0', 'subsection', 'Last preface heading'),
                self.nav(400, '#/texts/0', 'section', 'Actual chapter')]
            values = {entry['page']: entry['title'] for entry in entries}
            values.update({251: 'First continuation', 320: 'Nested continuation',
                           345: 'Last continuation', 499: 'Chapter continuation'})
            docs = {page: self.native_document([value], order=['#/texts/0'])
                    for page, value in sorted(values.items())}
            for entry in entries:
                docs[entry['page']]['texts'][0]['label'] = 'section_header'
            owners = {
                240: 'tex/frontmatter/nav240-texts-0.tex',
                250: 'tex/frontmatter/nav250-texts-0.tex',
                251: 'tex/frontmatter/nav250-texts-0.tex',
                300: 'tex/frontmatter/nav300-texts-0.tex',
                310: 'tex/frontmatter/nav310-texts-0.tex',
                320: 'tex/frontmatter/nav310-texts-0.tex',
                340: 'tex/frontmatter/nav340-texts-0.tex',
                345: 'tex/frontmatter/nav340-texts-0.tex',
                400: 'tex/chapters/nav400-texts-0/chapter.tex',
                499: 'tex/chapters/nav400-texts-0/chapter.tex'}
            for selected in (list(docs), [251, 320, 345], [251, 320, 345, 499]):
                with self.subTest(leading_level=leading_level, selected=selected), tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    assembly = self.native_assembly(directory, docs, entries, selected=selected)
                    with patch.object(builder, 'REPO', directory.resolve()):
                        for page in selected:
                            assembly.build_page(page)
                    content = self.expanded(directory)
                    self.assert_native_once(assembly, {page: docs[page] for page in selected})
                    self.assertEqual(assembly.writer.emitted,
                                     [entry for entry in entries if entry['page'] in selected])
                    records = {record['path']: record for record in assembly.writer.manifest()['files']}
                    hierarchy = assembly.writer.hierarchy
                    for page in selected:
                        self.assertEqual(hierarchy.chapter(page), 'nav400-texts-0' if page >= 400 else None)
                        self.assertIn(page, records[owners[page]]['source_pages'])
                        self.assertIn(values[page], (directory / owners[page]).read_text())
                    positions = []
                    for page in docs:
                        anchor = r'\manualanchor{src' + str(page) + '}'
                        self.assertEqual(content.count(anchor), int(page in selected))
                        if page in selected:
                            positions.append(content.index(anchor))
                        else:
                            self.assertNotIn(values[page], content)
                    self.assertEqual(positions, sorted(positions))
                    for entry in entries:
                        label = navigation_label(entry)
                        anchor = r'\manualanchor{' + label + '}'
                        self.assertEqual(content.count(anchor), int(entry['page'] in selected))
                        if entry['page'] in selected:
                            self.assertEqual(content.count('{' + entry['title'] + '}'), 2)
                            self.assertEqual(records[owners[entry['page']]]['navigation'],
                                             [{key: entry[key] for key in ('page', 'ref', 'level')}])
                    preface = 'tex/frontmatter/source-preface.tex'
                    self.assertIn(preface, records['fixture.tex']['inputs'])
                    self.assertIn(owners[251], records[preface]['inputs'])
                    self.assertIn(owners[320], records['tex/frontmatter/nav300-texts-0.tex']['inputs'])
                    self.assertEqual(hierarchy.parents['nav240-texts-0'], None)
                    self.assertEqual(hierarchy.stacks['nav240-texts-0'], ('nav240-texts-0',))
                    self.assertEqual(hierarchy.stacks['nav310-texts-0'],
                                     ('nav300-texts-0', 'nav310-texts-0'))
                    self.assertEqual([path for path, record in records.items() if record['role'] == 'chapter'],
                                     [owners[499]] if 499 in selected else [])
                    if 499 not in selected:
                        self.assertFalse((directory / 'tex/chapters').exists())
                    for page in selected:
                        assembly.notes[page].append({'pointer': '/texts/0/text',
                                                     'reason': f'Uncertain reason {page}'})
                    assembly.translator_notes()
                    note_records = assembly.writer.records
                    preface_pages = [page for page in selected if page < 400]
                    self.assertEqual(note_records['tex/backmatter/notes-source-preface.tex']['source_pages'],
                                     preface_pages)
                    if 499 in selected:
                        self.assertEqual(note_records['tex/backmatter/notes-nav400-texts-0.tex']['source_pages'],
                                         [page for page in selected if page >= 400])
                    self.assertFalse(any('notes-nav240' in path or 'notes-nav250' in path
                                         or 'notes-nav300' in path or 'notes-nav310' in path
                                         or 'notes-nav340' in path for path in note_records))

    def test_shared_index_has_two_sources_in_one_sorted_flow(self):
        docs = {708: self.native_document(['Zulu entry']),
                709: self.native_document(['Alpha entry'])}
        entries = [
            {'page': 709, 'pointer': '/texts/0/text', 'text': 'Alpha entry'},
            {'page': 708, 'pointer': '/texts/0/text', 'text': 'Zulu entry'}]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, docs)
            assembly.inputs.index_pages = [708, 709]
            assembly.inputs.index_plan = {
                'entries': entries, 'source_headings': [], 'furniture': [], 'pictures': [],
                'groups': [{'group': 'A', 'start': 0, 'stop': 1},
                           {'group': 'Z', 'start': 1, 'stop': 2}]}
            assembly.notes[709] = [{'pointer': '/texts/0/text', 'reason': 'Index uncertainty'}]
            assembly.build_index()
            content = self.expanded(directory)
            self.assertLess(content.index('Alpha entry'), content.index('Zulu entry'))
            for value in ('Alpha entry', 'Zulu entry'):
                self.assertEqual(content.count(value), 1)
            for page in (708, 709):
                self.assertEqual(content.count(r'\manualanchor{src' + str(page) + '}'), 1)
            self.assertIn(r'\hyperref[notes-src709]', content)
            self.assertEqual(content.count(r'\begin{multicols}{2}'), 1)
            self.assertEqual(content.count(r'\end{multicols}'), 1)
            self.assertEqual(assembly.manifest['physical_pages'], [708, 709])
            self.assert_native_once(assembly, docs)
            record = assembly.writer.records['tex/backmatter/index.tex']
            self.assertEqual(record['source_pages'], [708, 709])
            self.assertIn('Alpha entry', (directory / record['path']).read_text())

    def test_translator_notes_group_by_full_map_chapter_and_preserve_excluded_notes(self):
        entries = [self.nav(10, '#/texts/0', 'section', 'Omitted chapter A'),
                   self.nav(20, '#/texts/0', 'section', 'Omitted chapter B')]
        docs = {page: self.native_document([f'Uncertain value {page}'], order=['#/texts/0'])
                for page in (2, 12, 13, 22, 23)}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(
                directory, docs, entries, excluded=[23],
                blocked={page: {'/texts/0/text': f'Uncertain reason {page}'} for page in docs})
            for page in docs:
                assembly.notes[page].append({'id': f'question-{page}', 'pointer': '/texts/0/text',
                                             'reason': f'Uncertain reason {page}'})
            assembly.notes[99].append({'pointer': '/texts/0/text', 'reason': 'Unselected reason'})
            with patch.object(builder, 'REPO', directory.resolve()):
                for page in docs:
                    assembly.build_page(page)
            assembly.translator_notes()
            content = self.expanded(directory)
            for page in docs:
                self.assertEqual(content.count(r'\manualanchor{notes-src' + str(page) + '}'), 1)
                self.assertEqual(content.count(f'Uncertain reason {page}' + r'\par'), 1)
                if page != 23:
                    self.assertIn(r'\hyperref[src' + str(page) + ']', content)
                    self.assertIn(r'\hyperref[notes-src' + str(page) + ']', content)
                else:
                    self.assertNotIn(r'\hyperref[src23]', content)
                    self.assertNotIn(r'\manualanchor{src23}', content)
                    self.assertIn('исключена из основного набора', content)
            self.assertNotIn('Unselected reason', content)
            self.assertNotIn('notes-src99', content)
            groups = {
                'source-preface': [2], 'nav10-texts-0': [12, 13], 'nav20-texts-0': [22, 23]}
            for chapter, pages in groups.items():
                raw = (directory / f'tex/backmatter/notes-{chapter}.tex').read_text()
                positions = [raw.index(r'\manualanchor{notes-src' + str(page) + '}') for page in pages]
                self.assertEqual(positions, sorted(positions))
                for page in docs:
                    self.assertEqual(f'Uncertain value {page}' + r'\par' in raw, page in pages)
            notes = assembly.manifest['translator_notes']
            self.assertEqual([note['physical_page'] for note in notes], list(docs))
            self.assertEqual([note['physical_page'] for note in notes if note['excluded_source']], [23])
            self.assertNotIn(r'\end{document}', content)

    def test_default_editorial_notes_keep_chapter_runs_order_categories_and_pilot_paths(self):
        explicit_pages = [345, 499, 515, 251]
        for first_chapter in (200, 300, 350):
            entries = [self.nav(100, '#/texts/0', 'subsubsection', 'Leading orphan'),
                       self.nav(150, '#/texts/0', 'subsection', 'Leading subsection'),
                       self.nav(175, '#/texts/0', 'subsubsection', 'Leading nested heading'),
                       self.nav(first_chapter, '#/texts/0', 'section', 'First chapter'),
                       self.nav(400, '#/texts/0', 'section', 'Second chapter')]
            first = f'nav{first_chapter}-texts-0' if first_chapter <= 345 else 'source-preface'
            last = f'nav{first_chapter}-texts-0' if first_chapter <= 251 else 'source-preface'
            full_groups = {
                f'tex/backmatter/editorial-notes-{first}-src345.tex': [345],
                'tex/backmatter/editorial-notes-nav400-texts-0-src499.tex': [499, 515],
                f'tex/backmatter/editorial-notes-{last}-src251.tex': [251]}
            for selected in (sorted(explicit_pages), [515], [251]):
                with self.subTest(first_chapter=first_chapter, selected=selected), tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    docs = {page: self.native_document([f'Uncertain value {page}']) for page in selected}
                    assembly = self.native_assembly(directory, docs, entries, selected=selected)
                    assembly.inputs.config_path = None
                    assembly.manifest['physical_pages'] = list(selected)
                    for page in selected:
                        assembly.notes[page].append({
                            'id': f'question-{page}', 'pointer': '/texts/0/text',
                            'reason': f'Uncertain reason {page}'})
                    assembly.translator_notes()
                    content = self.expanded(directory)
                    records = assembly.writer.records
                    expected_groups = {path: [page for page in pages if page in selected]
                                       for path, pages in full_groups.items()
                                       if any(page in selected for page in pages)}
                    self.assertEqual(
                        {path: record['source_pages'] for path, record in records.items()
                         if record['role'] == 'editorial-notes-group'}, expected_groups)
                    for path, pages in expected_groups.items():
                        raw = (directory / path).read_text()
                        for page in pages:
                            self.assertIn(r'\blockhead{Источник, физическая страница ' + str(page) + '}', raw)
                        self.assertNotIn('notes-src', raw)
                        self.assertNotIn('Uncertain value', raw)
                    driver = 'tex/backmatter/translator-notes.tex'
                    raw = (directory / driver).read_text()
                    self.assertEqual(records[driver]['source_pages'], [])
                    editorial_order = [page for page in explicit_pages if page in selected]
                    expected_inputs = list(expected_groups) + [
                        f'tex/backmatter/notes-{chapter}.tex' for chapter in dict.fromkeys(
                            assembly.writer.hierarchy.chapter(page) or 'source-preface' for page in selected)]
                    self.assertEqual(records[driver]['inputs'], expected_inputs)
                    editorial = [note for note in assembly.manifest['translator_notes']
                                 if note['kind'] == 'editorial_note']
                    self.assertEqual([note['physical_page'] for note in editorial], editorial_order)
                    positions = [content.index(builder.tex(note['text'])) for note in editorial]
                    category = content.index(r'\subsection*{Перечень неуточнённых фрагментов}')
                    self.assertEqual(positions, sorted(positions))
                    self.assertTrue(all(position < category for position in positions))
                    for note in editorial:
                        self.assertNotIn(builder.tex(note['text']), raw)
                        self.assertEqual(content.count(builder.tex(note['text'])), 1)
                    register = [note for note in assembly.manifest['translator_notes']
                                if note['kind'] == 'source_block_register']
                    self.assertEqual([note['physical_page'] for note in register], selected)
                    for note in register:
                        page = note['physical_page']
                        chapter = assembly.writer.hierarchy.chapter(page) or 'source-preface'
                        self.assertIn(page, records[f'tex/backmatter/notes-{chapter}.tex']['source_pages'])
                        self.assertEqual(note['fields'][0]['status'], 'source_blocked')
                        self.assertEqual(note['fields'][0]['reason'], f'Uncertain reason {page}')
                        anchor = r'\manualanchor{notes-src' + str(page) + '}'
                        self.assertEqual(content.count(anchor), 1)
                        self.assertLess(category, content.index(anchor))
                        self.assertIn(r'\hyperref[src' + str(page) + ']', content)
                    self.assertEqual(assembly.writer.current, driver)
                    self.assertIsNone(assembly.writer.page)

    def test_native_divider_retains_centered_title_without_boundary_page_breaks(self):
        doc = self.native_document(['Divider native title'], order=['#/texts/0'])
        entries = [self.nav(707, '#/texts/0', 'section', 'Divider native title')]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, {707: doc}, entries)
            assembly.presentation['pages']['707']['divider'] = {'refs': ['#/texts/0']}
            with patch.object(builder, 'REPO', directory.resolve()):
                assembly.build_page(707)
            content = self.expanded(directory)
            self.assertIn(r'\vspace*{\fill}{\centering\manualdisplay\fontsize{19}{23}\selectfont\bfseries Divider native title', content)
            self.assertEqual(content.count(r'\clearpage'), 1)
            self.assertNotIn(r'\begin{multicols}', content)
            self.assertEqual(content.count(r'\manualanchor{src707}'), 1)
            self.assertEqual(assembly.writer.emitted, entries)
            self.assert_native_once(assembly, {707: doc})

    def test_rich_table_navigation_stays_in_complete_table_and_manifest(self):
        table = self.native_table(['First cell value', 'Second cell value'])
        for i, cell in enumerate(table['data']['table_cells'], 1):
            cell['ref'] = {'$ref': f'#/texts/{i}'}
        doc = self.native_document(
            ['Chapter', 'First cell value', 'Second cell value'], tables=[table],
            order=['#/texts/0', '#/tables/0', '#/texts/1', '#/texts/2'])
        entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                   self.nav(707, '#/texts/1', 'subsection', 'Cell scope'),
                   self.nav(707, '#/texts/2', 'subsubsection', 'Nested cell scope')]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            assembly = self.native_assembly(directory, {707: doc}, entries)
            with patch.object(builder, 'REPO', directory.resolve()):
                assembly.build_page(707)
            content = self.expanded(directory)
            self.assertEqual(assembly.writer.emitted, entries)
            record = next(record for record in assembly.writer.manifest()['files']
                          if record['navigation'] == [
                              {key: entry[key] for key in ('page', 'ref', 'level')}
                              for entry in entries[1:]])
            raw = (directory / record['path']).read_text()
            table_body = raw[raw.index(r'\begin{tblr}'):raw.index(r'\end{tblr}')]
            self.assertNotIn(r'\input{', table_body)
            for entry in entries[1:]:
                self.assertEqual(table_body.count(r'\manualanchor{' + navigation_label(entry) + '}'), 1)
            for value in ('First cell value', 'Second cell value'):
                self.assertEqual(content.count(value), 1)
            self.assert_native_once(assembly, {707: doc})

    def test_table_navigation_metadata_follows_rendered_coordinates_and_overlay_phase(self):
        cases = (
            ('image_after_left_cell', 1, 1, False, False, [1, 3, 2]),
            ('non_row_major_cells', None, 0, True, False, [1, 2]),
            ('coincident_image_before_native', 0, 1, False, False, [3, 1, 2]),
            ('multiple_images_in_one_cell', 1, 2, False, False, [1, 3, 4, 2]),
            ('appended_image_column', 2, 1, False, True, [1, 2, 3]),
        )
        for name, column, image_count, reverse_cells, appended, expected in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp).resolve()
                table = self.native_table(['Left native body', 'Right native body'])
                for index, cell in enumerate(table['data']['table_cells'], 1):
                    cell['ref'] = {'$ref': f'#/texts/{index}'}
                if reverse_cells:
                    table['data']['table_cells'].reverse()
                pictures, overlays = [], []
                for index in range(image_count):
                    Image.new('RGB', (12, 12), 'white').save(directory / f'cell{index}.png')
                    pictures.append({
                        'self_ref': f'#/pictures/{index}',
                        'image': {'uri': f'cell{index}.png', 'mimetype': 'image/png', 'dpi': 144,
                                  'size': {'width': 12, 'height': 12}},
                        'prov': [{'bbox': {'t': index * 12, 'l': 0, 'coord_origin': 'TOPLEFT'}}],
                        'children': [{'$ref': f'#/texts/{index + 3}'}]})
                    overlays.append({'picture_ref': f'#/pictures/{index}', 'table_ref': '#/tables/0',
                                     'row': 0, 'col': column})
                layout = ({'appended_image_columns': [
                    {'table_ref': '#/tables/0', 'column_index': column, 'pictures': overlays}]}
                          if appended else {'native_table_layouts': overlays})
                doc = self.native_document(
                    ['Chapter', 'Left native body', 'Right native body']
                    + [f'Image label {index}' for index in range(image_count)],
                    tables=[table], pictures=pictures, order=['#/texts/0', '#/tables/0'])
                entries = [self.nav(707, '#/texts/0', 'section', 'Chapter')] + [
                    self.nav(707, f'#/texts/{index}', 'subsection', f'Scope {index}')
                    for index in expected]
                assembly = self.native_assembly(directory, {707: doc}, entries, layouts={707: layout})
                with patch.object(builder, 'REPO', directory):
                    assembly.build_page(707)
                content = self.expanded(directory)
                anchors = [r'\manualanchor{' + navigation_label(entry) + '}' for entry in entries]
                self.assertEqual([content.index(anchor) for anchor in anchors],
                                 sorted(content.index(anchor) for anchor in anchors))
                for anchor in anchors:
                    self.assertEqual(content.count(anchor), 1)
                self.assertEqual(assembly.writer.emitted, entries)
                self.assertEqual(assembly.writer.emitted, assembly.inputs.entries)
                record = next(record for record in assembly.writer.manifest()['files']
                              if len(record['navigation']) == len(expected))
                self.assertEqual(record['navigation'],
                                 [{key: entry[key] for key in ('page', 'ref', 'level')}
                                  for entry in entries[1:]])
                raw = (directory / record['path']).read_text()
                table_body = raw[raw.index(r'\begin{tblr}'):raw.index(r'\end{tblr}')]
                self.assertNotIn(r'\input{', table_body)
                for anchor in anchors[1:]:
                    self.assertIn(anchor, table_body)
                self.assert_native_once(assembly, {707: doc})
                self.assertEqual({node['self_ref'] for node in pictures},
                                 {image['ref'] for image in assembly.manifest['images']})

    def test_consumed_rich_alias_does_not_repeat_navigation_or_drop_cells_and_children(self):
        for earlier_body in (True, False):
            with self.subTest(earlier_body=earlier_body), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp).resolve()
                table = self.native_table(['Alias value'] * (1 if earlier_body else 2))
                for cell in table['data']['table_cells']:
                    cell['ref'] = {'$ref': '#/texts/1'}
                order = ['#/texts/0'] + (['#/texts/1'] if earlier_body else []) + ['#/tables/0']
                doc = self.native_document(['Chapter', 'Alias value', 'Semantic child'],
                                           tables=[table], order=order)
                doc['texts'][1]['children'] = [{'$ref': '#/texts/2'}]
                entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                           self.nav(707, '#/texts/1', 'subsection', 'Alias scope'),
                           self.nav(707, '#/texts/2', 'subsubsection', 'Child scope')]
                assembly = self.native_assembly(directory, {707: doc}, entries)
                with patch.object(builder, 'REPO', directory):
                    assembly.build_page(707)
                content = self.expanded(directory)
                self.assertEqual(assembly.writer.emitted, entries)
                self.assertEqual(assembly.writer.emitted, assembly.inputs.entries)
                for entry in entries:
                    self.assertEqual(content.count(r'\manualanchor{' + navigation_label(entry) + '}'), 1)
                self.assertEqual(content.count('Alias value'), 2)
                self.assertEqual(content.count('Semantic child'), 1)
                self.assert_native_once(assembly, {707: doc})
                alias = next(field for field in assembly.manifest['fields']
                             if field['pointer'] == '/texts/1/text')
                self.assertEqual(alias['representation'], 'text' if earlier_body else 'rich_cell_alias')

    def test_repeated_rich_alias_uses_first_physical_cell_not_native_list_order(self):
        table = self.native_table(['Repeated A', 'Middle B', 'Repeated A'])
        cells = table['data']['table_cells']
        for index, cell in enumerate(cells):
            cell['ref'] = {'$ref': '#/texts/2' if index == 1 else '#/texts/1'}
        table['data']['table_cells'] = [cells[2], cells[0], cells[1]]
        doc = self.native_document(['Chapter', 'Repeated A', 'Middle B'], tables=[table],
                                   order=['#/texts/0', '#/tables/0'])
        entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                   self.nav(707, '#/texts/1', 'subsection', 'A scope'),
                   self.nav(707, '#/texts/2', 'subsection', 'B scope')]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            assembly = self.native_assembly(directory, {707: doc}, entries)
            with patch.object(builder, 'REPO', directory):
                assembly.build_page(707)
            content = self.expanded(directory)
            anchors = [r'\manualanchor{' + navigation_label(entry) + '}' for entry in entries]
            for anchor in anchors:
                self.assertEqual(content.count(anchor), 1)
            self.assertLess(content.index(anchors[1]), content.index('Repeated A'))
            self.assertLess(content.index('Repeated A'), content.index(anchors[2]))
            self.assertLess(content.index(anchors[2]), content.index('Middle B'))
            self.assertLess(content.index('Middle B'), content.rindex('Repeated A'))
            self.assertEqual(content.count('Repeated A'), 2)
            self.assertEqual(assembly.writer.emitted, entries)
            record = next(record for record in assembly.writer.manifest()['files']
                          if len(record['navigation']) == 2)
            self.assertEqual(record['navigation'],
                             [{key: entry[key] for key in ('page', 'ref', 'level')}
                              for entry in entries[1:]])
            alias = next(field for field in assembly.manifest['fields']
                         if field['pointer'] == '/texts/1/text')
            self.assertEqual(alias['rendered_pointer'], '/tables/0/data/table_cells/1/text')
            self.assert_native_once(assembly, {707: doc})

    def test_rich_alias_shared_with_overlay_uses_first_physical_payload(self):
        for image_col, appended, blocked in (
                (col, appended, blocked) for col, appended in ((0, False), (1, False), (2, True))
                for blocked in (False, True)):
            with self.subTest(image_col=image_col, appended=appended, blocked=blocked), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp).resolve()
                Image.new('RGB', (12, 12), 'white').save(directory / 'shared.png')
                table = self.native_table(['Shared A', 'Native B'])
                for index, cell in enumerate(table['data']['table_cells'], 1):
                    cell['ref'] = {'$ref': f'#/texts/{index}'}
                table['data']['table_cells'].reverse()
                picture = {
                    'self_ref': '#/pictures/0',
                    'image': {'uri': 'shared.png', 'mimetype': 'image/png', 'dpi': 144,
                              'size': {'width': 12, 'height': 12}},
                    'prov': [{'bbox': {'t': 0, 'l': 0, 'coord_origin': 'TOPLEFT'}}],
                    'children': [{'$ref': '#/texts/1'}]}
                overlay = {'picture_ref': '#/pictures/0', 'table_ref': '#/tables/0',
                           'row': 0, 'col': image_col}
                layout = ({'appended_image_columns': [
                    {'table_ref': '#/tables/0', 'column_index': image_col, 'pictures': [overlay]}]}
                          if appended else {'native_table_layouts': [overlay]})
                doc = self.native_document(['Chapter', 'Shared A', 'Native B'], tables=[table],
                                           pictures=[picture], order=['#/texts/0', '#/tables/0'])
                entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                           self.nav(707, '#/texts/1', 'subsection', 'A scope'),
                           self.nav(707, '#/texts/2', 'subsection', 'B scope')]
                assembly = self.native_assembly(
                    directory, {707: doc}, entries, layouts={707: layout},
                    blocked={707: {'/texts/1/text': 'Uncertain caption'}} if blocked else None)
                with patch.object(builder, 'REPO', directory):
                    assembly.build_page(707)
                content = self.expanded(directory)
                anchors = [r'\manualanchor{' + navigation_label(entry) + '}' for entry in entries]
                for anchor in anchors:
                    self.assertEqual(content.count(anchor), 1)
                self.assertLess(content.index(anchors[1]), content.index('Shared A'))
                self.assertLess(content.index('Shared A'), content.index(anchors[2]))
                self.assertLess(content.index(anchors[2]), content.index('Native B'))
                self.assertEqual(content.count('Shared A'), 2)
                caption = 'Shared A'
                self.assertIn(caption + (r'\fieldnote{707}' if blocked else '') + '}', content)
                self.assertEqual(content.count(r'Shared A\fieldnote{707}'), 2 if blocked else 0)
                if image_col == 0:
                    self.assertLess(content.index(r'\includegraphics'), content.index(anchors[1]))
                else:
                    self.assertLess(content.index('Shared A'), content.index(r'\includegraphics'))
                alias = next(field for field in assembly.manifest['fields']
                             if field['pointer'] == '/texts/1/text')
                if image_col == 0:
                    self.assertEqual(alias['representation'], 'text')
                    self.assertEqual(alias['rendered_in_picture_cell'], '#/pictures/0')
                else:
                    self.assertEqual(alias['representation'], 'rich_cell_alias')
                    self.assertEqual(alias['rendered_pointer'], '/tables/0/data/table_cells/1/text')
                self.assertEqual(assembly.writer.emitted, entries)
                record = next(record for record in assembly.writer.manifest()['files']
                              if len(record['navigation']) == 2)
                self.assertEqual(record['navigation'],
                                 [{key: entry[key] for key in ('page', 'ref', 'level')}
                                  for entry in entries[1:]])
                self.assert_native_once(assembly, {707: doc})
                self.assertEqual([image['ref'] for image in assembly.manifest['images']], ['#/pictures/0'])

    def test_table_captions_respect_entry_seen_and_deferred_picture_group_state(self):
        table = self.native_table(['Earlier caption'])
        table['data']['table_cells'][0]['ref'] = {'$ref': '#/texts/1'}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            Image.new('RGB', (12, 12), 'white').save(directory / 'shared.png')
            picture = {
                'self_ref': '#/pictures/0',
                'image': {'uri': 'shared.png', 'mimetype': 'image/png', 'dpi': 144,
                          'size': {'width': 12, 'height': 12}},
                'prov': [{'bbox': {'t': 0, 'l': 0, 'coord_origin': 'TOPLEFT'}}],
                'children': [{'$ref': '#/texts/1'}, {'$ref': '#/texts/2'}]}
            group = {'picture_ref': '#/pictures/0', 'position': 'after',
                     'text_refs': ['#/texts/2'], 'evidence': {'reason': 'Reviewed paragraph'}}
            layout = {'native_table_layouts': [
                {'picture_ref': '#/pictures/0', 'table_ref': '#/tables/0', 'row': 0, 'col': 0}],
                'picture_text_groups': [group]}
            doc = self.native_document(
                ['Chapter', 'Earlier caption', 'Deferred paragraph'], tables=[table],
                pictures=[picture], order=['#/texts/0', '#/texts/1', '#/tables/0'])
            entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                       self.nav(707, '#/texts/1', 'subsection', 'Earlier scope'),
                       self.nav(707, '#/texts/2', 'subsection', 'Deferred scope')]
            assembly = self.native_assembly(directory, {707: doc}, entries, layouts={707: layout})
            with patch.object(builder, 'REPO', directory):
                assembly.build_page(707)
            content = self.expanded(directory)
            self.assertEqual(content.count('Earlier caption'), 2)
            self.assertEqual(content.count('Deferred paragraph'), 1)
            self.assertNotIn(r'\fontsize{7}{9}', content)
            self.assertLess(content.index('Earlier caption'), content.index(r'\includegraphics'))
            self.assertLess(content.index(r'\includegraphics'), content.index('Deferred paragraph'))
            self.assertLess(content.index('Deferred paragraph'), content.rindex('Earlier caption'))
            self.assertEqual(assembly.writer.emitted, entries)
            self.assert_native_once(assembly, {707: doc})

    def test_caption_owner_follows_image_preparation_not_physical_alias_consumption(self):
        table = self.native_table(['Shared (a)', 'Independent native'])
        table['data']['num_rows'], table['data']['num_cols'] = 2, 1
        for row, cell in enumerate(table['data']['table_cells']):
            cell.update(start_row_offset_idx=row, end_row_offset_idx=row + 1,
                        start_col_offset_idx=0, end_col_offset_idx=1)
        table['data']['table_cells'][0]['ref'] = {'$ref': '#/texts/1'}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            pictures = []
            for index in range(2):
                Image.new('RGB', (12 + index, 12), 'white').save(directory / f'{index}.png')
                pictures.append({
                    'self_ref': f'#/pictures/{index}',
                    'image': {'uri': f'{index}.png', 'mimetype': 'image/png', 'dpi': 144,
                              'size': {'width': 12 + index, 'height': 12}},
                    'children': [{'$ref': '#/texts/1'}]})
            # First prepared overlay is physically last; the earlier overlay
            # must not steal its caption, even though a native alias occurs first.
            layout = {'appended_image_columns': [{
                'table_ref': '#/tables/0', 'column_index': 1,
                'pictures': [{'picture_ref': '#/pictures/0', 'row': 1},
                             {'picture_ref': '#/pictures/1', 'row': 0}]}]}
            doc = self.native_document(['Chapter', 'Shared (a)'], tables=[table],
                                       pictures=pictures, order=['#/texts/0', '#/tables/0'])
            entries = [self.nav(707, '#/texts/0', 'section', 'Chapter'),
                       self.nav(707, '#/texts/1', 'subsection', 'Caption scope')]
            assembly = self.native_assembly(
                directory, {707: doc}, entries, layouts={707: layout},
                blocked={707: {'/texts/1/text': 'Uncertain caption'}})
            with patch.object(builder, 'REPO', directory):
                assembly.build_page(707)
            content = self.expanded(directory)
            records = {image['ref']: image for image in assembly.manifest['images']}
            first_image = '{' + records['#/pictures/1']['copy'] + '}'
            last_image = '{' + records['#/pictures/0']['copy'] + '}'
            label = builder.styled('Shared (a)') + r'\fieldnote{707}'
            self.assertEqual(content.count(label), 2)
            self.assertLess(content.index(label), content.index(first_image))
            self.assertLess(content.index(first_image), content.index('Independent native'))
            self.assertLess(content.index('Independent native'), content.index(last_image))
            self.assertIn(last_image + r'\par{\fontsize{7}{9}\selectfont ' + label + '}', content)
            self.assertEqual(content.count(r'\manualanchor{nav707-texts-1}'), 1)
            self.assertEqual(assembly.writer.emitted, entries)
            self.assert_native_once(assembly, {707: doc})

    def test_reversed_rich_cells_keep_native_semantic_child_warning_and_caption_order(self):
        table = self.native_table(['Left native', 'Right native'])
        for index, cell in enumerate(table['data']['table_cells'], 1):
            cell['ref'] = {'$ref': f'#/texts/{index}'}
        table['data']['table_cells'].reverse()
        table['children'] = [{'$ref': '#/texts/9'}]
        doc = self.native_document(
            ['Chapter', 'Left native', 'Right native', 'WARNING', 'Right warning body',
             'Right caption', 'CAUTION', 'Left warning body', 'Left caption', 'Table child'],
            tables=[table], order=['#/texts/0', '#/tables/0'])
        doc['texts'][1]['children'] = [{'$ref': '#/texts/6'}, {'$ref': '#/texts/8'}]
        doc['texts'][2]['children'] = [{'$ref': '#/texts/3'}, {'$ref': '#/texts/5'}]
        for index in (3, 6):
            doc['texts'][index]['label'] = 'section_header'
        for index in (5, 8):
            doc['texts'][index]['label'] = 'caption'
        entries = [self.nav(707, '#/texts/0', 'section', 'Chapter')] + [
            self.nav(707, f'#/texts/{index}', 'subsection', f'Scope {index}')
            for index in (9, 3, 5, 6, 8)]
        layout = {'warning_groups': {'#/texts/3': ['#/texts/4'], '#/texts/6': ['#/texts/7']}}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            assembly = self.native_assembly(directory, {707: doc}, entries, layouts={707: layout})
            with patch.object(builder, 'REPO', directory):
                assembly.build_page(707)
            content = self.expanded(directory)
            tokens = ['Left native', 'Right native', 'Table child', 'Right warning body',
                      'Right caption', 'Left warning body', 'Left caption']
            positions = [content.index(token) for token in tokens]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(content.count(r'\manualwarning{'), 2)
            self.assertIn(r'\bfseries Right caption}\par', content)
            self.assertIn(r'\bfseries Left caption}\par', content)
            self.assertEqual(assembly.writer.emitted, entries)
            for entry in entries:
                self.assertEqual(content.count(r'\manualanchor{' + navigation_label(entry) + '}'), 1)
            self.assert_native_once(assembly, {707: doc})

    def test_configured_build_writes_portable_parts_cover_and_complete_manifest(self):
        doc = self.native_document(['Unique native body'], order=['#/texts/0'])
        original_repo = builder.REPO
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            directory = root / 'inputs'
            directory.mkdir()
            scripts = root / 'scripts'
            scripts.mkdir()
            for name in ('manual_latex_project.py', 'manual_latex_tables.py', 'manual_latex.py',
                         'manual_presentation.py', 'manual_index.py', 'manual_publication_presentation.py'):
                shutil.copyfile(original_repo / 'scripts' / name, scripts / name)
            (directory / 'source-questions.json').write_text('{"questions": []}\n')
            acceptance = directory / 'acceptance.json'
            acceptance.write_text('{}\n')
            config = {
                'title': 'Configured title & manual', 'model': 'MODEL FIXTURE',
                'market': 'Fixture market', 'edition': 'Edition fixture',
                'footer': 'FIXTURE FOOTER', 'output_stem': 'configured',
                'layout_mapping': 'fixture-layout.json', 'navigation': 'fixture-nav.json',
                'warning_mapping': 'fixture-warning.json'}
            inputs = SimpleNamespace(
                config=config, config_path=directory / 'config.json', mode='fixture',
                base={'source_sha256': '0' * 64, 'pages': {'707': {}}},
                overlay={'target_pages': []}, mapping={'pages': {}}, warning_map={},
                presentation={'pages': {'707': {
                    'blank': None, 'divider': None, 'footers': {}, 'image_text': {}}}},
                navigation={'entries': []}, entries=[], questions={'questions': []},
                source=directory / 'source.pdf', count=707, base_dir=directory,
                overlay_dir=None, requested=[707], paths={}, acceptance_path=acceptance,
                documents={707: {'en': doc, 'ru': doc}}, directory=lambda page: directory,
                index_pages=[])
            output = root / 'artifacts/publication'
            def relative(path):
                path = Path(path).resolve()
                return str(path.relative_to(root if path.is_relative_to(root) else original_repo))
            with patch.object(builder, 'REPO', root), patch.object(builder, 'relative', side_effect=relative), \
                    patch.object(builder, 'PublicationInputs', return_value=inputs), patch('builtins.print'):
                self.assertFalse((root / 'artifacts').exists())
                config['footer'] = 'BAD\x00FOOTER'
                with self.assertRaisesRegex(ValueError, 'Unsupported control character'):
                    builder.Assembly(output, config=inputs.config_path, pages='707')
                self.assertFalse((root / 'artifacts').exists())
                config['footer'] = 'FIXTURE FOOTER'
                assembly = builder.Assembly(output, config=inputs.config_path, pages='707')
                assembly.build()
                with self.assertRaisesRegex(ValueError, 'must not already exist'):
                    builder.Assembly(output, config=inputs.config_path, pages='707')
            root = (output / 'configured.tex').read_text()
            content = self.expanded(output, 'configured.tex')
            cover = (output / 'tex/frontmatter/cover.tex').read_text()
            about = (output / 'tex/frontmatter/about.tex').read_text()
            for value in ('Configured title \\& manual', 'MODEL FIXTURE', 'Fixture market', 'Edition fixture'):
                self.assertIn(value, content)
            self.assertIn('MODEL FIXTURE', cover)
            self.assertNotIn('INTERCEPTOR', cover)
            self.assertNotIn('BEAR 650', content)
            self.assertIn('1 выбранных физических страниц', about)
            self.assertIn(r'\setcounter{tocdepth}{3}', content)
            self.assertIn(r'\manualfooter{FIXTURE FOOTER}', content)
            self.assertEqual(root.count(r'\begin{document}'), 1)
            self.assertEqual(root.count(r'\end{document}'), 1)
            self.assertEqual(content.count(r'\begin{document}'), 1)
            self.assertEqual(content.count(r'\end{document}'), 1)
            self.assertNotIn('Unique native body', root)
            self.assertEqual(content.count('Unique native body'), 1)
            manifest = json.loads((output / 'layout-manifest.json').read_text())
            self.assertEqual(manifest['native_field_count'], 1)
            project = manifest['tex_project']
            self.assertEqual(project['schema_version'], 1)
            self.assertEqual(project['entrypoint'], 'configured.tex')
            self.assertEqual({part['path'] for part in project['files']},
                             {str(path.relative_to(output)) for path in output.rglob('*.tex')})
            for part in project['files']:
                self.assertEqual(builder.digest(output / part['path']), part['sha256'])
                if part['path'] != 'configured.tex':
                    raw = (output / part['path']).read_text()
                    self.assertNotIn(r'\begin{document}', raw)
                    self.assertNotIn(r'\end{document}', raw)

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
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.project(assembly, directory)
        assembly.manifest.update(physical_pages=[], pages=[])
        assembly.build_index()
        self.assertEqual(len(assembly.manifest['fields']), 1)
        self.assertEqual(assembly.manifest['fields'][0]['representation'], 'index_entry_parts')
        self.assertEqual(assembly.manifest['fields'][0]['text'], whole)
        output = self.expanded(directory)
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
            content = fragment_text(assembly.table(table))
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
        content = fragment_text(assembly.picture(picture))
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
        content = fragment_text(assembly.picture(picture))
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
        content = fragment_text(assembly.render('#/texts/0'))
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
