"""Explicit publication evidence must not silently discard significant content."""
import copy
import unittest

from scripts.manual_publication_presentation import validate_presentation_page, validate_tool_layout


HASH = 'a' * 64


def text(index, value, page=2, label='text', bounds=(100, 400, 400, 420), origin='TOPLEFT'):
    l, t, r, b = bounds
    return {'self_ref': f'#/texts/{index}', 'text': value, 'label': label,
            'parent': {'$ref': '#/body'}, 'children': [],
            'prov': [{'page_no': page, 'bbox': {'l': l, 't': t, 'r': r, 'b': b,
                                             'coord_origin': origin}}]}


def doc(*texts, page=2):
    return {'pages': {str(page): {'page_no': page, 'size': {'width': 600, 'height': 840}}},
            'texts': list(texts), 'pictures': [], 'tables': [], 'groups': []}


def plan():
    return {'source_ids': {'en': 'en.json', 'ru': 'ru.json', 'en_sha256': HASH, 'ru_sha256': HASH},
            'source_raster': {'path': 'source.webp', 'sha256': HASH},
            'source_blocked_pointers': {}, 'footers': {}, 'divider': None, 'blank': None,
            'image_text': {}}


def bounds(node):
    b = node['prov'][0]['bbox']
    return [b['l'], b['t'], b['r'], b['b']] if b['coord_origin'] == 'TOPLEFT' else [
        b['l'], 840 - b['t'], b['r'], 840 - b['b']]


def footer(node, display, side, decision):
    return {'source_text': node['text'], 'rendered_text': display, 'counter_side': side,
            'prov': copy.deepcopy(node['prov']), 'bbox_top_left': bounds(node),
            'source_raster': decision['source_raster'], 'reason': 'Inspected bottom furniture'}


def page_role(nodes, decision, **extra):
    return {'refs': [n['self_ref'] for n in nodes], 'header_refs': [],
            'source_texts': {n['self_ref']: n['text'] for n in nodes},
            'bbox_top_left': {n['self_ref']: bounds(n) for n in nodes},
            'reviewed_original': True, 'source_raster': decision['source_raster'],
            'reason': 'Inspected original page role', **extra}


def callout_case():
    callout = text(0, 'a', bounds=(150, 420, 160, 430))
    callout['parent'] = {'$ref': '#/pictures/0'}
    procedure = text(1, 'Remove the bolt (a).', label='list_item', bounds=(100, 200, 400, 230))
    source = doc(callout, procedure)
    picture = text(0, '', bounds=(100, 400, 500, 600))
    picture.update(self_ref='#/pictures/0', label='picture', children=[{'$ref': '#/texts/0'}])
    source['pictures'] = [picture]
    decision = plan()
    decision['image_text']['#/texts/0'] = {
        'pointer': '/texts/0/text', 'source_text': 'a', 'prov': copy.deepcopy(callout['prov']),
        'bbox_top_left': bounds(callout), 'picture_ref': '#/pictures/0',
        'picture_prov': copy.deepcopy(picture['prov']), 'picture_bbox_top_left': bounds(picture),
        'picture_path': 'image.webp', 'picture_sha256': HASH, 'source_ids': decision['source_ids'],
        'source_raster': decision['source_raster'], 'reviewed_original': True,
        'reason': 'Literal circled callout duplicated in retained native image',
        'role': 'redundant_callout', 'referenced_by': ['#/texts/1']}
    return source, copy.deepcopy(source), decision


def duplicate_case():
    source = doc(text(0, 'First torque 17 N-m'), text(1, 'Second torque 40°'))
    translated = copy.deepcopy(source)
    translated['texts'][0]['text'] = 'Первая затяжка 17 N-m'
    translated['texts'][1]['text'] = 'Вторая затяжка 40°'
    cells = []
    for index, value in enumerate(('First torque', '17 N-m', 'Second torque', '40°')):
        row, col = divmod(index, 2)
        cells.append({'text': value, 'bbox': text(0, '', bounds=(
            100 + col * 150, 400 + row * 30, 240 + col * 150, 420 + row * 30))['prov'][0]['bbox'],
            'start_row_offset_idx': row, 'end_row_offset_idx': row + 1,
            'start_col_offset_idx': col, 'end_col_offset_idx': col + 1, 'row_span': 1, 'col_span': 1})
    source['tables'] = [{'self_ref': '#/tables/0', 'prov': copy.deepcopy(source['texts'][0]['prov']),
                         'data': {'num_rows': 2, 'num_cols': 2, 'table_cells': cells}}]
    translated['tables'] = copy.deepcopy(source['tables'])
    for cell, value in zip(translated['tables'][0]['data']['table_cells'],
                           ('Первая затяжка', '17 N-m', 'Вторая затяжка', '40°')):
        cell['text'] = value
    decision = plan()
    proof = {'source_ids': copy.deepcopy(decision['source_ids']),
             'source_raster': copy.deepcopy(decision['source_raster']),
             'source_pdf_sha256': HASH, 'reviewed_original': True, 'reviewer': 'Reviewer',
             'reason': 'Original row extracted as both cells and a separate complete text',
             'source_text': source['texts'][0]['text'], 'translated_text': translated['texts'][0]['text'],
             'text_prov': copy.deepcopy(source['texts'][0]['prov']),
             'cell_pointers': [f'/tables/0/data/table_cells/{i}/text' for i in range(2)],
             'cell_source_texts': [cell['text'] for cell in cells[:2]],
             'cell_translated_texts': ['Первая затяжка', '17 N-m'],
             'cell_bboxes': [copy.deepcopy(cell['bbox']) for cell in cells[:2]]}
    layout = {'source_ids': decision['source_ids'], 'table_text_duplicates': {'#/texts/0': proof}}
    return source, translated, decision, layout


def picture_group_case():
    source, translated, decision = callout_case()
    decision['image_text'] = {}
    source['texts'][0]['text'] = 'Do not remove'
    source['texts'][1]['text'] = 'the cap.'
    translated['texts'][0]['text'] = 'Не снимайте'
    translated['texts'][1]['text'] = 'крышку.'
    evidence = {'source_ids': copy.deepcopy(decision['source_ids']),
                'source_raster': copy.deepcopy(decision['source_raster']),
                'source_pdf_sha256': HASH, 'reviewed_original': True, 'reviewer': 'Reviewer',
                'reason': 'Original safety caption remains complete next to the figure',
                'source_texts': [node['text'] for node in source['texts']],
                'text_prov': [copy.deepcopy(node['prov']) for node in source['texts']],
                'picture_prov': copy.deepcopy(source['pictures'][0]['prov'])}
    layout = {'source_ids': decision['source_ids'], 'picture_text_groups': [{
        'picture_ref': '#/pictures/0', 'position': 'after',
        'text_refs': ['#/texts/0', '#/texts/1'], 'evidence': evidence}]}
    return source, translated, decision, layout


class PublicationPresentationTests(unittest.TestCase):
    def test_exact_merged_counter_keeps_model_and_both_parities(self):
        cases = [
            (2, '2 ROYAL ENFIELD - SHOTGUN 650 SERVICE MANUAL', '2 ROYAL ENFIELD - SHOTGUN 650 РУКОВОДСТВО', 'ROYAL ENFIELD - SHOTGUN 650 РУКОВОДСТВО', 'leading', (30, 800, 230, 815)),
            (3, 'SERVICE MANUAL ROYAL ENFIELD - SHOTGUN 650 3', 'РУКОВОДСТВО ROYAL ENFIELD - SHOTGUN 650 3', 'РУКОВОДСТВО ROYAL ENFIELD - SHOTGUN 650', 'trailing', (350, 800, 570, 815)),
            (650, '650 ROYAL ENFIELD - SHOTGUN 650 SERVICE MANUAL', '650 ROYAL ENFIELD - SHOTGUN 650 РУКОВОДСТВО', 'ROYAL ENFIELD - SHOTGUN 650 РУКОВОДСТВО', 'leading', (30, 800, 230, 815)),
            (678, '678  ROYAL ENFIELD - SUPER METEOR 650 SERVICE MANUAL', '678  ROYAL ENFIELD - SUPER METEOR 650 РУКОВОДСТВО', 'ROYAL ENFIELD - SUPER METEOR 650 РУКОВОДСТВО', 'leading', (30, 800, 230, 815)),
            (342, 'SERVICE MANUAL ROYAL ENFIELD - SHOTGUN 650 342', 'РУКОВОДСТВО ROYAL ENFIELD - SHOTGUN 650 342', 'РУКОВОДСТВО ROYAL ENFIELD - SHOTGUN 650', 'trailing', (350, 800, 570, 815)),
        ]
        for page, en, ru, display, side, geometry in cases:
            with self.subTest(page=page):
                node = text(0, en, page=page, label='page_footer', bounds=geometry)
                source = doc(node, page=page); translated = copy.deepcopy(source)
                translated['texts'][0]['text'] = ru
                decision = plan(); decision['footers'][node['self_ref']] = footer(node, display, side, decision)
                validate_presentation_page(source, translated, decision, page)
                decision['footers'][node['self_ref']]['rendered_text'] = display.replace('650', '')
                with self.assertRaises(ValueError):
                    validate_presentation_page(source, translated, decision, page)

    def test_generic_joined_titles_and_edition_are_not_model_assumptions(self):
        for page, original, display, side in [
                (233, 'ROYAL ENFIELD SERVICE MANUAL 233', 'ROYAL ENFIELD SERVICE MANUAL', 'trailing'),
                (234, '234 ROYAL ENFIELD SERVICE MANUAL', 'ROYAL ENFIELD SERVICE MANUAL', 'leading'),
                (709, 'SERVICE MANUAL ROYAL ENFIELD 709', 'SERVICE MANUAL ROYAL ENFIELD', 'trailing'),
                (712, 'Edition: V1 - DEC 2023', 'Edition: V1 - DEC 2023', 'none')]:
            node = text(0, original, page=page, label='page_footer', bounds=(30, 800, 300, 815))
            source = doc(node, page=page); decision = plan()
            decision['footers'][node['self_ref']] = footer(node, display, side, decision)
            validate_presentation_page(source, copy.deepcopy(source), decision, page)

    def test_separate_counters_bottomleft_origin_and_opposite_edges(self):
        for page, edge in [(2, (30, 40, 40, 25)), (3, (560, 40, 570, 25))]:
            counter = text(0, str(page), page=page, label='page_footer', bounds=edge, origin='BOTTOMLEFT')
            title = text(1, 'ROYAL ENFIELD - SHOTGUN 650 SERVICE MANUAL', page=page, label='page_footer', bounds=(70, 800, 300, 815))
            source = doc(counter, title, page=page); decision = plan()
            decision['footers'] = {counter['self_ref']: footer(counter, '', 'separate', decision),
                                   title['self_ref']: footer(title, title['text'], 'none', decision)}
            validate_presentation_page(source, copy.deepcopy(source), decision, page)
            decision['footers'][counter['self_ref']]['bbox_top_left'][1] -= 50
            with self.assertRaises(ValueError):
                validate_presentation_page(source, copy.deepcopy(source), decision, page)

    def test_source_blocked_invisible_712_keeps_entire_body_field(self):
        node = text(0, '712 ROYAL ENFIELD SERVICE MANUAL', page=712, bounds=(30, 800, 300, 815))
        source = doc(node, page=712); decision = plan()
        decision['source_blocked_pointers'] = {'/texts/0/text': 'Invisible in original'}
        validate_presentation_page(source, copy.deepcopy(source), decision, 712)
        decision['footers'][node['self_ref']] = footer(node, 'ROYAL ENFIELD SERVICE MANUAL', 'leading', decision)
        with self.assertRaises(ValueError):
            validate_presentation_page(source, copy.deepcopy(source), decision, 712)

    def test_unknown_footer_and_body_geometry_cannot_authorize_number_removal(self):
        for value, geometry in [('Part number 650 2', (30, 800, 300, 815)),
                                ('2 ROYAL ENFIELD SERVICE MANUAL', (30, 400, 300, 415))]:
            node = text(0, value, label='page_footer', bounds=geometry)
            source = doc(node); decision = plan()
            decision['footers'][node['self_ref']] = footer(node, value.replace('2', ''), 'leading', decision)
            with self.assertRaises(ValueError):
                validate_presentation_page(source, copy.deepcopy(source), decision, 2)

    def test_blank_page2_header_is_individual_not_a_heading_deletion_rule(self):
        header = text(0, 'Royal Enfield Service Manual', label='section_header', bounds=(30, 15, 300, 35))
        notice = text(1, 'This page is intentionally left blank')
        source = doc(header, notice); decision = plan()
        decision['blank'] = page_role([header, notice], decision, header_refs=['#/texts/0'], notice_refs=['#/texts/1'])
        validate_presentation_page(source, copy.deepcopy(source), decision, 2)
        header['text'] = 'Important repair instruction'
        decision['blank']['source_texts']['#/texts/0'] = header['text']
        with self.assertRaises(ValueError):
            validate_presentation_page(source, copy.deepcopy(source), decision, 2)

    def test_unknown_short_and_mixed_pages_stay_ordinary(self):
        for value in ['Unknown short page', 'Remove the bolts.', 'This page is intentionally left blank']:
            source = doc(text(0, value)); decision = plan()
            validate_presentation_page(source, copy.deepcopy(source), decision, 2)
        source = doc(text(0, 'ENGINE'))
        decision['divider'] = page_role(source['texts'], decision, role='dedicated_section_title')
        validate_presentation_page(source, copy.deepcopy(source), decision, 2)
        source['texts'].append(text(1, 'Remove the bolts.'))
        with self.assertRaises(ValueError):
            validate_presentation_page(source, copy.deepcopy(source), decision, 2)
        decision['divider'] = None
        source['texts'][0]['text'] = 'This page is intentionally left blank'
        decision['blank'] = page_role(source['texts'], decision, notice_refs=['#/texts/0'])
        with self.assertRaises(ValueError):
            validate_presentation_page(source, copy.deepcopy(source), decision, 2)

    def test_literal_callout_is_allowed_without_suppressing_its_picture(self):
        source, translated, decision = callout_case()
        validate_presentation_page(source, translated, decision, 2)
        self.assertEqual(len(source['pictures']), 1)
        self.assertEqual(source['texts'][1]['text'], 'Remove the bolt (a).')

    def test_significant_picture_children_never_become_callouts(self):
        for value, label in [('WARNING', 'text'), ('USE ONLY DOT 4', 'text'),
                             ('Oil level', 'text'), ('Fig. 5.1.1', 'text'),
                             ('a', 'caption'), ('a', 'list_item')]:
            source, translated, decision = callout_case()
            source['texts'][0].update(text=value, label=label)
            translated['texts'][0].update(text=value, label=label)
            decision['image_text']['#/texts/0']['source_text'] = value
            with self.assertRaises(ValueError):
                validate_presentation_page(source, translated, decision, 2)

    def test_picture_parent_with_table_or_warning_descendants_retains_them(self):
        source, translated, decision = callout_case()
        source['tables'] = [{'self_ref': '#/tables/0', 'children': [{'cref': '#/texts/0'}]}]
        source['pictures'][0]['children'].append({'$ref': '#/tables/0'})
        with self.assertRaises(ValueError):
            validate_presentation_page(source, translated, decision, 2)
        decision['image_text'] = {}
        source['texts'].append(text(2, 'WARNING', label='section_header'))
        source['texts'][2]['parent'] = {'$ref': '#/pictures/0'}
        translated = copy.deepcopy(source)
        validate_presentation_page(source, translated, decision, 2)

    def test_ambiguous_geometry_stale_proof_and_blocked_callouts_are_rejected(self):
        for kind in ('outside', 'stale', 'blocked', 'missing_hash'):
            source, translated, decision = callout_case()
            evidence = decision['image_text']['#/texts/0']
            if kind == 'outside':
                source['texts'][0]['prov'][0]['bbox']['l'] = 90
                evidence['prov'] = copy.deepcopy(source['texts'][0]['prov'])
                evidence['bbox_top_left'] = bounds(source['texts'][0])
            elif kind == 'stale':
                evidence['picture_bbox_top_left'][0] += 1
            elif kind == 'blocked':
                decision['source_blocked_pointers']['/texts/0/text'] = 'Unclear source'
            else:
                evidence['picture_sha256'] = ''
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_presentation_page(source, translated, decision, 2)

    def test_reviewed_body_sibling_brand_is_not_duplicated_as_body_text(self):
        source, translated, decision = callout_case()
        source['texts'][0].update(text='ENFIE', parent={'$ref': '#/body'})
        translated = copy.deepcopy(source)
        proof = decision['image_text']['#/texts/0']
        proof.update(source_text='ENFIE', role='decorative_brand', referenced_by=[],
                     reviewer='Reviewer', review_method='direct_source_visual')
        validate_presentation_page(source, translated, decision, 2)
        proof['source_ids'] = {**proof['source_ids'], 'en_sha256': 'b' * 64}
        with self.assertRaisesRegex(ValueError, 'Stale suppression inputs'):
            validate_presentation_page(source, translated, decision, 2)

    def test_reviewed_raster_identifiers_preserve_multiline_and_circled_notation(self):
        for value, role in [('1\n2\n3\n4\n5', 'raster_identifier'), ('②', 'raster_identifier'),
                            ('*AC00400', 'raster_identifier'), ('ABCD', 'raster_identifier'),
                            ('DD-MMM-YY', 'raster_identifier'),
                            (' '.join(f'{letter}{number}' for letter in 'ABCDEFGHJKLMN' for number in range(1, 5)),
                             'raster_identifier'), ('0 1 2 3 4 5 CM', 'raster_scale')]:
            source, _, decision = callout_case()
            source['texts'][0]['text'] = value
            translated = copy.deepcopy(source)
            decision['image_text']['#/texts/0'].update(
                source_text=value, role=role, referenced_by=[], reviewer='Reviewer',
                review_method='direct_source_visual')
            with self.subTest(value=value):
                validate_presentation_page(source, translated, decision, 2)
        source['texts'][0]['text'] = translated['texts'][0]['text'] = 'OIL LEVEL'
        decision['image_text']['#/texts/0'].update(source_text='OIL LEVEL', role='raster_identifier')
        with self.assertRaisesRegex(ValueError, 'cannot conceal prose'):
            validate_presentation_page(source, translated, decision, 2)

    def test_picture_scale_cell_requires_exact_illustration_not_specification_cell(self):
        source, _, decision = callout_case()
        node = source['texts'][0]
        node['text'] = '0 10 20 30 cm'
        cell = {'text': node['text'], 'bbox': node['prov'][0]['bbox'],
                'start_row_offset_idx': 1, 'start_col_offset_idx': 3}
        source['tables'] = [{'self_ref': '#/tables/0', 'data': {'table_cells': [cell]}}]
        ref = '#/tables/0/data/table_cells/0'
        proof = decision['image_text'].pop('#/texts/0')
        proof.update(pointer=ref[1:] + '/text', source_text=cell['text'], cell_bbox=cell['bbox'],
                     cell_position=[1, 3], table_ref='#/tables/0', role='raster_scale',
                     reviewer='Reviewer', review_method='direct_source_visual', referenced_by=[])
        decision['image_text'][ref] = proof
        translated = copy.deepcopy(source)
        layout = {'native_table_nonblank_images': [{'table_ref': '#/tables/0',
                    'picture_ref': '#/pictures/0', 'kind': 'source_verified_illustration_cell',
                    'row': 1, 'col': 3}]}
        validate_presentation_page(source, translated, decision, 2)
        validate_tool_layout(source, translated, layout, decision, 2, HASH)
        layout['native_table_nonblank_images'][0]['col'] = 2
        with self.assertRaisesRegex(ValueError, 'retained whole illustration'):
            validate_tool_layout(source, translated, layout, decision, 2, HASH)
        cell['text'] = translated['tables'][0]['data']['table_cells'][0]['text'] = '0.02mm'
        proof['source_text'] = cell['text']
        with self.assertRaisesRegex(ValueError, 'not a standalone dimension'):
            validate_presentation_page(source, translated, decision, 2)

    def test_geometry_exception_requires_exact_current_inputs(self):
        source, translated, decision = callout_case()
        source['texts'][0]['prov'][0]['bbox']['l'] = 90
        proof = decision['image_text']['#/texts/0']
        proof.update(prov=copy.deepcopy(source['texts'][0]['prov']),
                     bbox_top_left=bounds(source['texts'][0]),
                     reviewer='Reviewer', review_method='direct_source_visual')
        proof['geometry_exception'] = {
            'reviewer': 'Reviewer', 'reason': 'Source confirms a marker with inaccurate extraction bounds',
            'source_pdf_sha256': HASH, 'en_sha256': HASH, 'ru_sha256': HASH,
            'source_raster_sha256': HASH, 'picture_sha256': HASH}
        validate_presentation_page(source, translated, decision, 2)
        proof['geometry_exception']['ru_sha256'] = 'b' * 64
        with self.assertRaisesRegex(ValueError, 'Stale image exception inputs'):
            validate_presentation_page(source, translated, decision, 2)

    def test_decorative_omission_preserves_exact_source_blocker(self):
        source, translated, decision = callout_case()
        decision['source_blocked_pointers']['/texts/0/text'] = 'Unclear marker, never resolved'
        proof = decision['image_text']['#/texts/0']
        proof.update(source_blocker_preserved=True, source_blocker_reason='Unclear marker, never resolved',
                     reviewer='Reviewer', review_method='direct_source_visual')
        validate_presentation_page(source, translated, decision, 2)
        proof['source_blocker_reason'] = 'Resolved'
        with self.assertRaisesRegex(ValueError, 'preserved blocker'):
            validate_presentation_page(source, translated, decision, 2)

    def test_tool_row_rejects_wrong_pair_and_double_consumption(self):
        source, _, decision = callout_case()
        source['texts'][0]['text'] = '10 mm socket'
        source['texts'][1]['text'] = 'Torque 10 N-m'
        picture = source['pictures'][0]
        picture['image'] = {'size': {'width': 400, 'height': 200}}
        refs = ['#/texts/0', '#/texts/1']
        proof = {
            'picture_ref': '#/pictures/0', 'text_refs': refs,
            'source_texts': [n['text'] for n in source['texts']],
            'text_prov': [n['prov'] for n in source['texts']], 'picture_prov': picture['prov'],
            'source_ids': decision['source_ids'], 'source_raster': decision['source_raster'],
            'source_pdf_sha256': HASH, 'picture_sha256': HASH,
            'reviewer': 'Reviewer', 'reviewed_original': True, 'reason': 'Original ruled tool row'}
        layout = {'source_ids': decision['source_ids'], 'tool_rows': {'#/pictures/0': refs},
                  'mapping_proofs': {'#/pictures/0': proof}}
        validate_tool_layout(source, copy.deepcopy(source), layout, decision, 2, HASH)
        proof['source_texts'] = ['Wrong socket', 'Torque 10 N-m']
        with self.assertRaisesRegex(ValueError, 'Stale tool label'):
            validate_tool_layout(source, copy.deepcopy(source), layout, decision, 2, HASH)
        proof['source_texts'] = [n['text'] for n in source['texts']]
        layout['tool_rows']['#/pictures/1'] = ['#/texts/0']
        with self.assertRaisesRegex(ValueError, 'already consumed'):
            validate_tool_layout(source, copy.deepcopy(source), layout, decision, 2, HASH)

    def test_table_duplicate_retains_complete_bilingual_row_and_source_blocker(self):
        source, translated, decision, layout = duplicate_case()
        decision['source_blocked_pointers']['/texts/0/text'] = 'Original torque remains unresolved'
        translated['texts'][0]['text'] = 'Первая\tзатяжка\n17 N-m'
        layout['table_text_duplicates']['#/texts/0']['translated_text'] = translated['texts'][0]['text']
        before = copy.deepcopy((source, translated, decision, layout))
        validate_tool_layout(source, translated, layout, decision, 2, HASH)
        self.assertEqual((source, translated, decision, layout), before)

    def test_duplicate_rejects_swapped_torque_values_even_with_refreshed_cell_proof(self):
        source, translated, decision, layout = duplicate_case()
        cells = translated['tables'][0]['data']['table_cells']
        cells[1]['text'], cells[3]['text'] = cells[3]['text'], cells[1]['text']
        layout['table_text_duplicates']['#/texts/0']['cell_translated_texts'] = [
            cell['text'] for cell in cells[:2]]
        with self.assertRaisesRegex(ValueError, 'Incomplete or reordered'):
            validate_tool_layout(source, translated, layout, decision, 2, HASH)

    def test_duplicate_rejects_stale_inputs_text_provenance_and_cells(self):
        for key, value in [('source_pdf_sha256', 'b' * 64), ('source_ids', {}),
                           ('source_raster', {}), ('reviewed_original', False), ('reviewer', ''),
                           ('source_text', 'Wrong torque'), ('translated_text', 'Неверный момент'),
                           ('text_prov', []), ('cell_source_texts', ['17 N-m', 'First torque']),
                           ('cell_translated_texts', ['Первая затяжка', '40°']), ('cell_bboxes', [])]:
            with self.subTest(key=key):
                source, translated, decision, layout = duplicate_case()
                layout['table_text_duplicates']['#/texts/0'][key] = value
                with self.assertRaises(ValueError):
                    validate_tool_layout(source, translated, layout, decision, 2, HASH)

    def test_duplicate_rejects_incomplete_alias_and_cross_row_targets(self):
        for pointers in ([0], [0, 3], [1, 0], [0, 0]):
            with self.subTest(pointers=pointers):
                source, translated, decision, layout = duplicate_case()
                proof = layout['table_text_duplicates']['#/texts/0']
                cells = source['tables'][0]['data']['table_cells']
                ru_cells = translated['tables'][0]['data']['table_cells']
                proof.update(cell_pointers=[f'/tables/0/data/table_cells/{i}/text' for i in pointers],
                             cell_source_texts=[cells[i]['text'] for i in pointers],
                             cell_translated_texts=[ru_cells[i]['text'] for i in pointers],
                             cell_bboxes=[cells[i]['bbox'] for i in pointers])
                with self.assertRaises(ValueError):
                    validate_tool_layout(source, translated, layout, decision, 2, HASH)

    def test_picture_group_preserves_safety_translation_and_blocker(self):
        source, translated, decision, layout = picture_group_case()
        decision['source_blocked_pointers']['/texts/0/text'] = 'Unclear original safety wording'
        before = copy.deepcopy((source, translated, decision, layout))
        validate_tool_layout(source, translated, layout, decision, 2, HASH)
        self.assertEqual((source, translated, decision, layout), before)

    def test_picture_group_rejects_stale_order_and_proofs(self):
        for kind in ('order', 'text', 'provenance', 'picture', 'hash', 'empty', 'position', 'repeated'):
            with self.subTest(kind=kind):
                source, translated, decision, layout = picture_group_case()
                group = layout['picture_text_groups'][0]
                if kind == 'order':
                    group['text_refs'].reverse()
                elif kind == 'text':
                    group['evidence']['source_texts'][0] = 'Remove'
                elif kind == 'provenance':
                    group['evidence']['text_prov'] = []
                elif kind == 'picture':
                    group['evidence']['picture_prov'] = []
                elif kind == 'hash':
                    group['evidence']['source_ids']['ru_sha256'] = 'b' * 64
                elif kind == 'empty':
                    group['text_refs'] = []
                elif kind == 'position':
                    group['position'] = 'inside'
                else:
                    layout['picture_text_groups'].append(copy.deepcopy(group))
                with self.assertRaises(ValueError):
                    validate_tool_layout(source, translated, layout, decision, 2, HASH)

    def test_new_text_layouts_reject_protected_and_double_consumed_leaves(self):
        for case in (duplicate_case, picture_group_case):
            for kind in ('image', 'footer', 'navigation', 'warning', 'table', 'special_tool'):
                with self.subTest(case=case.__name__, kind=kind):
                    source, translated, decision, layout = case()
                    kwargs = {}
                    if kind == 'image':
                        decision['image_text']['#/texts/0'] = {}
                    elif kind == 'footer':
                        decision['footers']['#/texts/0'] = {}
                    elif kind == 'navigation':
                        kwargs['navigation_refs'] = ['#/texts/0']
                    elif kind == 'warning':
                        kwargs['warning_layout'] = {'warning_groups': {'#/texts/1': ['#/texts/0']}}
                    elif kind == 'table':
                        source['tables'].append({'self_ref': '#/tables/9',
                                                 'children': [{'$ref': '#/texts/0'}]})
                    else:
                        layout['special_tool_blocks'] = {'group': {'rows': [['#/texts/0']]}}
                    with self.assertRaises(ValueError):
                        validate_tool_layout(source, translated, layout, decision, 2, HASH, **kwargs)

    def test_new_layouts_reject_overlapping_alias_and_group_consumption(self):
        source, translated, decision, layout = duplicate_case()
        source['texts'][1] = {**copy.deepcopy(source['texts'][0]), 'self_ref': '#/texts/1'}
        translated['texts'][1] = {**copy.deepcopy(translated['texts'][0]), 'self_ref': '#/texts/1'}
        layout['table_text_duplicates']['#/texts/1'] = copy.deepcopy(
            layout['table_text_duplicates']['#/texts/0'])
        with self.assertRaisesRegex(ValueError, 'multiply consumed'):
            validate_tool_layout(source, translated, layout, decision, 2, HASH)
        source, translated, decision, layout = duplicate_case()
        source['pictures'] = [{'self_ref': '#/pictures/0', 'prov': copy.deepcopy(source['texts'][0]['prov'])}]
        layout['picture_text_groups'] = [{
            'picture_ref': '#/pictures/0', 'position': 'before', 'text_refs': ['#/texts/0'],
            'evidence': {**layout['table_text_duplicates']['#/texts/0'],
                         'picture_prov': source['pictures'][0]['prov'],
                         'source_texts': [source['texts'][0]['text']],
                         'text_prov': [source['texts'][0]['prov']]}}]
        with self.assertRaisesRegex(ValueError, 'protected or consumed'):
            validate_tool_layout(source, translated, layout, decision, 2, HASH)

    def test_group_rejects_heading_subtrees_and_table_owned_picture(self):
        for kind in ('heading', 'children', 'table_picture'):
            with self.subTest(kind=kind):
                source, translated, decision, layout = picture_group_case()
                if kind == 'heading':
                    source['texts'][0]['label'] = translated['texts'][0]['label'] = 'section_header'
                elif kind == 'children':
                    source['texts'][0]['children'] = [{'$ref': '#/texts/1'}]
                else:
                    layout['native_table_layouts'] = [{'picture_ref': '#/pictures/0'}]
                with self.assertRaises(ValueError):
                    validate_tool_layout(source, translated, layout, decision, 2, HASH)


if __name__ == '__main__':
    unittest.main()
