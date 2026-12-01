"""Synthetic sorting/provenance/omission cases; no manual text fixtures."""
from copy import deepcopy
import json
import unittest

from scripts.manual_index import (
    LATIN_GROUP, NUMBER_GROUP, OTHER_GROUP, build_index_plan,
    index_group, russian_index_key,
)


def documents(page, rows):
    """Rows are (EN, RU, native label); keep the original provenance in RU."""
    en = {'texts': [], 'pictures': [], 'tables': []}
    for number, (source, _, label) in enumerate(rows):
        en['texts'].append({
            'self_ref': f'#/texts/{number}', 'text': source, 'label': label,
            'prov': [{'page_no': page, 'charspan': [0, len(source)],
                      'bbox': {'l': 1, 't': 20 + number, 'r': 10, 'b': 10 + number,
                               'coord_origin': 'TOPLEFT'}}],
        })
    ru = deepcopy(en)
    for node, (_, translated, _) in zip(ru['texts'], rows):
        node['text'] = translated
    return en, ru


def add_picture(en, ru, page, child, *, captions=()):
    number = len(en['pictures'])
    node = {
        'self_ref': f'#/pictures/{number}',
        'children': [{'$ref': child}] if child else [],
        'captions': [{'$ref': ref} for ref in captions],
        'footnotes': [], 'references': [],
        'prov': [{'page_no': page, 'charspan': [0, 0]}],
        'image': {'uri': 'images/glyph.webp', 'mimetype': 'image/webp',
                  'size': {'width': 16, 'height': 20}, 'dpi': 144},
    }
    en['pictures'].append(deepcopy(node))
    ru['pictures'].append(deepcopy(node))
    return node['self_ref']


class RussianIndexSortingTests(unittest.TestCase):
    def test_russian_order_and_yo_equivalence(self):
        words = ['Ящик', 'Жгут', 'Ёмкость', 'Емкость', 'Деталь', 'Ель']
        self.assertEqual(sorted(words, key=russian_index_key),
                         ['Деталь', 'Ель', 'Ёмкость', 'Емкость', 'Жгут', 'Ящик'])
        self.assertEqual(russian_index_key('Ёмкость'), russian_index_key('Емкость'))
        self.assertEqual(russian_index_key('Е\u0308мкость'), russian_index_key('ёмкость'))
        self.assertLess(russian_index_key('Ирис'), russian_index_key('Йота'))
        self.assertLess(russian_index_key('Йота'), russian_index_key('Ключ'))

    def test_explicit_latin_group_uses_leading_identifier(self):
        values = ['TPS', 'Ящик', 'ABS датчик', 'Датчик ABS', '10W-50', 'Ω']
        self.assertEqual(sorted(values, key=russian_index_key),
                         ['Датчик ABS', 'Ящик', 'ABS датчик', 'TPS', '10W-50', 'Ω'])
        self.assertEqual(index_group('LH опора'), LATIN_GROUP)
        self.assertEqual(index_group('Опора LH'), 'О')
        self.assertEqual(index_group('10W-50'), NUMBER_GROUP)
        self.assertEqual(index_group('Ω'), OTHER_GROUP)

    def test_quotes_whitespace_and_empty_text_are_not_lost(self):
        for text in ('  «Ёж»', '\n(Ель)', '—Ель'):
            self.assertEqual(index_group(text), 'Е')
        self.assertEqual(index_group(''), OTHER_GROUP)
        self.assertEqual(index_group('  --- '), OTHER_GROUP)


class IndexPlanTests(unittest.TestCase):
    def test_combines_pages_preserving_duplicates_and_every_field_once(self):
        en1, ru1 = documents(10, [('A', 'А', 'text'), ('Alpha', 'Ящик', 'text'),
                                  ('Again', 'Ключ', 'text'), ('Again', 'Ключ', 'text'),
                                  ('Footer', 'Нижний колонтитул', 'page_footer')])
        en2, ru2 = documents(11, [('B', 'B', 'section_header'), ('Beta', '  «Ёж»\n', 'text'),
                                  ('Label', 'ABS', 'text'), ('Empty', '', 'text')])
        original = deepcopy((en1, ru1, en2, ru2))
        plan = build_index_plan({11: en2, 10: en1}, {10: ru1, 11: ru2})
        self.assertEqual([row['text'] for row in plan['entries']],
                         ['  «Ёж»\n', 'Ключ', 'Ключ', 'Ящик', 'ABS', ''])
        self.assertEqual([row['pointer'] for row in plan['entries'][1:3]],
                         ['/texts/2/text', '/texts/3/text'])
        self.assertEqual(plan['source_pages'], [10, 11])
        self.assertEqual(plan['groups'], [
            {'group': 'Е', 'start': 0, 'stop': 1},
            {'group': 'К', 'start': 1, 'stop': 3},
            {'group': 'Я', 'start': 3, 'stop': 4},
            {'group': LATIN_GROUP, 'start': 4, 'stop': 5},
            {'group': OTHER_GROUP, 'start': 5, 'stop': 6},
        ])
        fields = plan['entries'] + plan['source_headings'] + plan['furniture']
        expected = {(page, f'/texts/{i}/text'): node
                    for page, doc in ((10, ru1), (11, ru2))
                    for i, node in enumerate(doc['texts'])}
        self.assertEqual(len(fields), len(expected))
        self.assertEqual({(row['page'], row['pointer']) for row in fields}, set(expected))
        for row in fields:
            native = expected[row['page'], row['pointer']]
            self.assertEqual(row['text'], native['text'])
            self.assertEqual(row['prov'], native['prov'])
            self.assertNotIn('destination_page', row)
        self.assertEqual((en1, ru1, en2, ru2), original)
        self.assertEqual(json.loads(json.dumps(plan)), plan)
        plan['entries'][0]['prov'][0]['page_no'] = 99
        self.assertEqual(ru2['texts'][1]['prov'][0]['page_no'], 11)

    def test_source_headings_do_not_depend_on_translation_or_array_order(self):
        en, ru = documents(1, [('Alpha', 'A', 'text'), ('B', 'Б', 'text'),
                               ('A', 'А', 'section_header'), ('C', 'C', 'caption'),
                               ('D', 'D', 'page_footer'), ('AB', 'AB', 'text')])
        plan = build_index_plan({1: en}, {1: ru})
        self.assertEqual([r['pointer'] for r in plan['source_headings']],
                         ['/texts/1/text', '/texts/2/text'])
        self.assertEqual({r['text'] for r in plan['entries']}, {'A', 'C', 'AB'})
        self.assertEqual([r['text'] for r in plan['furniture']], ['D'])

    def test_picture_omission_requires_explicit_review_and_heading_child(self):
        en, ru = documents(1, [('A', 'A', 'text'), ('Part', 'Деталь', 'text')])
        heading = add_picture(en, ru, 1, '#/texts/0')
        meaningful = add_picture(en, ru, 1, '#/texts/1')
        default = build_index_plan({1: en}, {1: ru})
        self.assertEqual(len(default['pictures']), 2)
        self.assertEqual(default['omitted_pictures'], [])
        plan = build_index_plan({1: en}, {1: ru}, heading_picture_refs=[(1, heading)])
        self.assertEqual([p['ref'] for p in plan['pictures']], [meaningful])
        self.assertEqual(plan['omitted_pictures'][0]['node'], ru['pictures'][0])
        self.assertEqual(len(plan['source_headings']), 1)
        with self.assertRaisesRegex(ValueError, 'not a heading-only picture'):
            build_index_plan({1: en}, {1: ru}, heading_picture_refs=[(1, meaningful)])

    def test_heading_crop_with_caption_or_extra_child_is_not_omitted(self):
        for relation in ('captions', 'footnotes', 'references', 'children'):
            with self.subTest(relation=relation):
                en, ru = documents(1, [('A', 'A', 'text'), ('Part', 'Деталь', 'text')])
                ref = add_picture(en, ru, 1, '#/texts/0')
                ru['pictures'][0][relation].append({'$ref': '#/texts/1'})
                with self.assertRaisesRegex(ValueError, 'not a heading-only picture'):
                    build_index_plan({1: en}, {1: ru}, heading_picture_refs=[(1, ref)])

    def test_unknown_and_duplicate_omission_selectors_fail(self):
        en, ru = documents(1, [('A', 'A', 'text')])
        ref = add_picture(en, ru, 1, '#/texts/0')
        with self.assertRaisesRegex(ValueError, 'Unknown heading picture'):
            build_index_plan({1: en}, {1: ru}, heading_picture_refs=[(2, ref)])
        with self.assertRaisesRegex(ValueError, 'Duplicate heading picture'):
            build_index_plan({1: en}, {1: ru}, heading_picture_refs=[(1, ref), (1, ref)])

    def test_unmatched_documents_and_unsupported_tables_fail_closed(self):
        en, ru = documents(1, [('Part', 'Деталь', 'text')])
        with self.assertRaisesRegex(ValueError, 'same nonempty set'):
            build_index_plan({1: en}, {2: ru})
        for mutate, error in (
            (lambda d: d['texts'].clear(), 'count differs'),
            (lambda d: d['texts'][0].update(self_ref='#/texts/2'), 'inconsistent native reference'),
            (lambda d: d['texts'][0]['prov'][0].update(page_no=2), 'provenance differs'),
            (lambda d: d['tables'].append({'data': {}}), 'explicit index adapter'),
        ):
            with self.subTest(error=error):
                changed = deepcopy(ru)
                mutate(changed)
                with self.assertRaisesRegex(ValueError, error):
                    build_index_plan({1: en}, {1: changed})
        en['texts'][0]['prov'][0]['page_no'] = 2
        ru['texts'][0]['prov'][0]['page_no'] = 2
        with self.assertRaisesRegex(ValueError, 'foreign provenance'):
            build_index_plan({1: en}, {1: ru})


class IndexEntryPartsTests(unittest.TestCase):
    def setUp(self):
        self.en, self.ru = documents(1, [('Sensor\nWheel', 'Датчик\nКолесо', 'text')])
        self.definition = {
            'page': 1, 'pointer': '/texts/0/text',
            'source_text': 'Sensor\nWheel', 'text': 'Датчик\nКолесо',
            'parts': [{'source_span': [0, 6], 'text_span': [0, 6]},
                      {'source_span': [7, 12], 'text_span': [7, 13]}],
        }

    def test_independent_entries_get_their_own_russian_groups_without_native_changes(self):
        original = deepcopy((self.en, self.ru))
        plan = build_index_plan({1: self.en}, {1: self.ru}, entry_parts=[self.definition])
        self.assertEqual([(e['text'], e['group'], e['part']) for e in plan['entries']],
                         [('Датчик', 'Д', 0), ('Колесо', 'К', 1)])
        self.assertEqual(plan['field_parts'][0]['text'], 'Датчик\nКолесо')
        self.assertEqual((self.en, self.ru), original)
        self.assertEqual({e['pointer'] for e in plan['entries']}, {'/texts/0/text'})

    def test_stale_lossy_overlapping_and_unknown_parts_are_rejected(self):
        for mutate in (
            lambda d: d.update(text='Датчик\nДиск'),
            lambda d: d['parts'][1].update(text_span=[8, 13]),
            lambda d: d['parts'][1].update(source_span=[5, 12]),
            lambda d: d['parts'][1].update(text_span=[7, 12]),
            lambda d: d.update(pointer='/texts/99/text'),
        ):
            with self.subTest(mutate=mutate):
                definition = deepcopy(self.definition)
                mutate(definition)
                with self.assertRaises(ValueError):
                    build_index_plan({1: self.en}, {1: self.ru}, entry_parts=[definition])

    def test_line_wrapping_is_not_split_automatically(self):
        plan = build_index_plan({1: self.en}, {1: self.ru})
        self.assertEqual([e['text'] for e in plan['entries']], ['Датчик\nКолесо'])
        self.assertNotIn('field_parts', plan)


if __name__ == '__main__':
    unittest.main()
