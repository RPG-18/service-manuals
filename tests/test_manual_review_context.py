"""Consumer-visible completeness and boundaries of compact glossary navigation."""
import hashlib
import json
import unittest
from unittest.mock import patch

from scripts.manual_review_context import ReviewContext
from tests.test_manual_glossary import BEGIN, END, LINK, TABLE, term


def snapshot(glossary, newline='\n'):
    before = f'Full rules before.{newline}{LINK}{newline}'
    after = f'{newline}Full rules after.{newline}'
    return before + BEGIN + newline + glossary + newline + END + after


def sources(payload):
    return [entry['columns'][0] for entry in payload['terms']]


class ReviewContextTests(unittest.TestCase):
    def setUp(self):
        self.glossary = '# Glossary\n\nFull legend and limitations.\n\n'
        self.glossary += '## Разделы\n\nNavigation only.\n\n'
        self.glossary += TABLE + ''.join([
            term('bearing', 'подшипник'),
            term('bearing shell', 'вкладыш', variants='bearing shells → вкладыши'),
            term('brake caliper', 'суппорт', variants='brake calliper'),
            term('bush', 'втулка'),
            term('shaft', 'вал; ось', status='context'),
            term('LH', 'LH', status='preserve', variants='LHS'),
            term('Sprang', 'значение не установлено', status='unresolved'),
            term('wheel', 'колесо'),
            term('fir', 'ёлочка'),
            term('ax', 'икс'),
            term('ax le', 'икс игрек'),
            term('ax-le', 'зет'),
            term('ax,le', 'запятая'),
            term('zx qu', 'short compound'),
            term('unrelated', 'посторонний'),
        ])
        self.glossary += '\n## Приложение\n\nComplete appendix note → not a normative pair.\n'
        self.glossary += '\n## Библиография\n\nUNRELATED BIBLIOGRAPHY DETAILS\n'
        self.context = ReviewContext(snapshot(self.glossary))

    def test_all_statuses_nested_matches_and_variants_keep_source_order(self):
        payload = self.context.select([('BEARING   SHELL; brake calliper; shaft; LH; Sprang', '')])
        self.assertEqual(sources(payload),
                         ['bearing', 'bearing shell', 'brake caliper', 'shaft', 'LH', 'Sprang'])
        shell = payload['terms'][1]
        self.assertEqual(shell['columns'][1], 'bearing shells → вкладыши')
        self.assertEqual(shell['columns'][4:], ('Explanation', 'Fixture'))
        self.assertEqual([row['columns'][3] for row in payload['terms'][-3:]],
                         ['context', 'preserve', 'unresolved'])
        # Short terms cannot enter through the deliberately broad word-key channel.
        self.assertEqual(sources(self.context.select([('AX  LE', '')])), ['ax', 'ax le'])
        self.assertEqual(sources(self.context.select([('LHS', '')])), ['LH'])

    def test_ru_inflections_wrong_translation_and_latin_inside_ru(self):
        self.assertEqual(sources(self.context.select([('nothing', 'втулками')])), ['bush'])
        self.assertEqual(sources(self.context.select([('bush', 'подшипник')])), ['bearing', 'bush'])
        self.assertEqual(sources(self.context.select([('', 'Проверьте shaft.')])), ['shaft'])
        self.assertEqual(sources(self.context.select([('', 'елочками')])), ['fir'])
        self.assertEqual(sources(self.context.select([('wheelbase', '')])), [])

    def test_exact_boundaries_punctuation_and_fields_remain_separate(self):
        for text, expected in [
            ('ax-le', ['ax', 'ax-le']),
            ('ax - le', ['ax']),
            ('ax,le', ['ax', 'ax,le']),
            ('ax, le', ['ax']),
            ('AX\tLE', ['ax', 'ax le']),
            ('axle', []),
            ('LHSX', []),
        ]:
            with self.subTest(text=text):
                self.assertEqual(sources(self.context.select([(text, '')])), expected)
        self.assertEqual(sources(self.context.select([('zx', 'qu')])), [])
        self.assertEqual(sources(self.context.select([('zx', ''), ('qu', '')])), [])

    def test_notes_navigation_absolute_lines_and_rules_are_complete(self):
        payload = self.context.select([('LH', '')])
        self.assertEqual(payload['format'], 'compact-review-v2')
        self.assertEqual(payload['rules_text'], f'Full rules before.\n{LINK}\n\nFull rules after.\n')
        self.assertIn('Full legend and limitations.', payload['glossary_notes'])
        self.assertIn('Complete appendix note → not a normative pair.', payload['glossary_notes'])
        self.assertNotIn('Navigation only.', payload['glossary_notes'])
        self.assertNotIn('UNRELATED BIBLIOGRAPHY DETAILS', json.dumps(payload))
        self.assertNotIn('unrelated', json.dumps(payload))
        self.assertNotIn('| EN |', payload['glossary_notes'])
        self.assertNotIn('| bearing |', payload['glossary_notes'])
        lines = snapshot(self.glossary).splitlines()
        for row in payload['terms']:
            self.assertTrue(lines[row['line'] - 1].startswith('| ' + row['columns'][0] + ' |'))
        titles = ['Разделы', '1. Synthetic terms', 'Приложение', 'Библиография']
        self.assertEqual([section['title'] for section in payload['sections']], titles)
        for index, section in enumerate(payload['sections']):
            self.assertEqual(lines[section['first_line'] - 1], '## ' + titles[index])
            if index + 1 < len(titles):
                self.assertEqual(section['last_line'] + 1,
                                 payload['sections'][index + 1]['first_line'])
        self.assertEqual(lines[payload['sections'][-1]['last_line'] - 1],
                         'UNRELATED BIBLIOGRAPHY DETAILS')

    def test_empty_and_short_fields_do_not_drop_context_or_leak_old_selections(self):
        expected = self.context.select([])
        self.assertEqual(expected['terms'], [])
        self.assertTrue(expected['rules_text'])
        self.assertTrue(expected['glossary_notes'])
        self.assertTrue(expected['sections'])
        self.context.select([('bearing', 'подшипник')])
        self.assertEqual(self.context.select([('', ''), ('a 1', 'я')]), expected)
        self.assertEqual(self.context.select([('no matches', '')]), expected)
        expected['sections'][0]['title'] = 'mutated caller view'
        self.assertEqual(self.context.select([])['sections'][0]['title'], 'Разделы')

    def test_prose_explanations_and_basis_are_not_candidate_indexes(self):
        glossary = TABLE + term('bolt', 'болт')
        glossary += term('bush', 'втулка').replace('Explanation', 'explanationneedle')
        glossary = glossary.replace('Fixture', 'bibliographicneedle')
        glossary += '\n## Приложение\nproseword → bush\n'
        context = ReviewContext(snapshot(glossary))
        self.assertEqual(sources(context.select([('explanationneedle bibliographicneedle proseword', '')])), [])

    def test_no_recursive_candidate_expansion(self):
        glossary = TABLE + term('axle', 'втулка') + term('bush', 'втулочка')
        context = ReviewContext(snapshot(glossary))
        self.assertEqual(sources(context.select([('axle', '')])), ['axle'])

    def test_crlf_preserves_notes_and_exact_snapshot_locations(self):
        glossary = self.glossary.replace('\n', '\r\n')
        payload = ReviewContext(snapshot(glossary, '\r\n')).select([('LH', '')])
        self.assertIn('Full legend and limitations.\r\n', payload['glossary_notes'])
        self.assertIn(f'{LINK}\r\n', payload['rules_text'])
        lines = snapshot(glossary, '\r\n').splitlines()
        self.assertTrue(lines[payload['terms'][0]['line'] - 1].startswith('| LH |'))

    def test_corrupt_snapshot_and_glossary_fail_instead_of_empty_success(self):
        for rules, diagnostic in [
            ('no markers', 'exactly one pair'),
            (snapshot(self.glossary) + BEGIN, 'exactly one pair'),
            (snapshot(self.glossary).replace(BEGIN + '\n', BEGIN + ' '), 'Malformed'),
            (snapshot(TABLE + term('bolt', 'болт', status='bogus')), 'unknown status'),
            (snapshot(TABLE + term('bolt', 'болт') + 'damaged row'), 'malformed'),
        ]:
            with self.subTest(diagnostic=diagnostic):
                with self.assertRaisesRegex(ValueError, diagnostic):
                    ReviewContext(rules)

    def test_select_reuses_parsed_indexes(self):
        with patch('scripts.manual_review_context.parse_entries', side_effect=AssertionError('reparsed')):
            self.assertEqual(sources(self.context.select([('LH', '')])), ['LH'])
            self.assertEqual(sources(self.context.select([('shaft', '')])), ['shaft'])

    def test_all_candidates_and_variant_ru_forms_survive_without_a_cap(self):
        glossary = TABLE + term('bush', 'втулка', variants='bushes → кольца')
        glossary += ''.join(term(f'widget {index}', f'предмет {index}') for index in range(80))
        context = ReviewContext(snapshot(glossary))
        self.assertEqual(sources(context.select([('', 'кольцами')])), ['bush'])
        payload = context.select(iter([('', 'предметами')]))
        self.assertEqual(sources(payload), [f'widget {index}' for index in range(80)])

    def test_engine_only_and_mixed_observed_terms_ignore_section_taxonomy(self):
        glossary = TABLE + term('crankshaft', 'коленчатый вал')
        glossary += term('camshaft', 'распределительный вал')
        glossary += '\n## 2. Electrical\n\n'
        glossary += TABLE.partition('\n')[2] + term('starter motor', 'стартер')
        glossary += term('sensor', 'датчик') + term('connector', 'разъём')
        glossary += '\n## 3. Suspension\n\n'
        glossary += TABLE.partition('\n')[2] + term('front fork', 'передняя вилка')
        context = ReviewContext(snapshot(glossary))
        self.assertEqual(sources(context.select([
            ('Inspect crankshaft and camshaft.', ''),
        ])), ['crankshaft', 'camshaft'])
        self.assertEqual(sources(context.select([
            ('Inspect camshaft, starter motor and sensor.', 'Проверьте разъёмами.'),
        ])), ['camshaft', 'starter motor', 'sensor', 'connector'])

    def test_latin_ru_codes_and_mixed_words_never_supply_prefix_keys(self):
        glossary = TABLE + term('control unit', 'ECMX; ECU; блок')
        glossary += term('wheel', 'колесо')
        context = ReviewContext(snapshot(glossary))
        for text in ('ECMXsuffix', 'ECMX', 'wheelbase', 'колесоLatin', 'Latinколесо'):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([(text, text)])), [])
        self.assertEqual(sources(context.select([('', 'control unit')])), ['control unit'])
        self.assertEqual(sources(context.select([('', 'колесами')])), ['wheel'])

    def test_index_metadata_binds_exact_utf8_snapshot(self):
        rules = snapshot(self.glossary, '\r\n')
        context = ReviewContext(rules)
        self.assertEqual(context.rules_sha256, hashlib.sha256(rules.encode('utf-8')).hexdigest())
        self.assertEqual(context.snapshot_bytes, len(rules.encode('utf-8')))
        self.assertEqual(context.term_count, 15)
        self.assertEqual(set(context.select([])),
                         {'format', 'rules_text', 'glossary_notes', 'terms', 'sections'})
