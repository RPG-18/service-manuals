"""Consumer-visible completeness and boundaries of compact glossary navigation."""
import hashlib
import json
import unittest
from unittest.mock import patch

from scripts.manual_review_context import CURRENT_FORMAT, ReviewContext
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
        # Exact EN tokens keep short terms and their boundaries.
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
        self.assertEqual(payload['format'], 'compact-review-v3')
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
        glossary += ''.join(term(f'widget {index}', 'контрольный предмет') for index in range(80))
        context = ReviewContext(snapshot(glossary))
        self.assertEqual(sources(context.select([('', 'кольцами')])), ['bush'])
        payload = context.select(iter([('', 'контрольными предметами')]))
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

    def test_mixed_russian_phrases_keep_literal_codes_and_numbers(self):
        glossary = TABLE + term('ABS modulator', 'модулятор ABS; гидравлический модулятор ABS',
                                status='context')
        glossary += term('Phillips screwdriver', 'отвёртка Phillips')
        glossary += term('12-pole plug', '12-полюсный разъём',
                         variants='twelve pole plug → разъём 12 V')
        context = ReviewContext(snapshot(glossary))
        for text, expected in (
            ('Проверьте модулятор ABS.', ['ABS modulator']),
            ('Проверьте гидравлический модулятор ABS.', ['ABS modulator']),
            ('Пользуйтесь отвёрткой Phillips.', ['Phillips screwdriver']),
            ('Осмотрите 12-полюсного разъёма контакты.', ['12-pole plug']),
            ('Подключите разъём 12 V.', ['12-pole plug']),
        ):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('different English wording', text)])), expected)
        for text in ('ABS', 'Phillips', 'модулятор ABSsuffix', 'модулятор ABS2',
                     'модуляторABS', 'отвёртка PhillipsX', '13-полюсный разъём',
                     'разъём 12V', 'разъём 12 Volt'):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('', text)])), [])
        self.assertEqual(sources(context.select([('', 'модулятор'), ('', 'ABS')])), [])

    def test_russian_whole_phrases_reject_first_four_and_shared_word_hits(self):
        glossary = TABLE + term('wheel', 'колесо') + term('installation', 'установка')
        glossary += term('oil filter', 'масляный фильтр')
        glossary += term('oil pump', 'масляный насос')
        glossary += term('front fork', 'передняя вилка')
        glossary += term('inspect bearing', 'проверьте подшипник')
        context = ReviewContext(snapshot(glossary))
        for text in ('коленчатого', 'установите', 'масляного', 'передний', 'проверьте',
                     'Проверьте масляного цвета передний кожух.'):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('', text)])), [])
        self.assertEqual(sources(context.select([('', 'Замените масляного фильтра элемент.')])),
                         ['oil filter'])
        self.assertEqual(sources(context.select([('', 'Снимите переднюю вилку.')])),
                         ['front fork'])

    def test_russian_noun_adjective_inflections_and_explicit_alternatives(self):
        glossary = TABLE + term('oil filter', 'масляный фильтр')
        glossary += term('front fork', 'передняя вилка')
        glossary += term('shaft', 'вал; ось', status='context')
        glossary += term('seal', 'уплотнение', variants='seals → уплотнительные кольца')
        context = ReviewContext(snapshot(glossary))
        for text, expected in [
            ('МАСЛЯНЫМИ ФИЛЬТРАМИ', ['oil filter']),
            ('масляных фильтров', ['oil filter']),
            ('передней вилкой', ['front fork']),
            ('передних вилках', ['front fork']),
            ('вала', ['shaft']), ('оси', ['shaft']), ('осей', ['shaft']),
            ('уплотнительными кольцами', ['seal']),
        ]:
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('wrong translation', text)])), expected)

    def test_regular_ie_noun_forms_match_without_english(self):
        context = ReviewContext(snapshot(TABLE + term('seal', 'уплотнение')
                                        + term('connection', 'соединение')))
        for en in ('', 'wrong translation'):
            for text in ('уплотнение', 'уплотнения', 'уплотнению', 'уплотнением', 'уплотнении',
                         'уплотнений', 'уплотнениям', 'уплотнениями', 'уплотнениях'):
                with self.subTest(en=en, text=text):
                    self.assertEqual(sources(context.select([(en, text)])), ['seal'])
            for text in ('соединения', 'соединением', 'соединении'):
                with self.subTest(en=en, text=text):
                    self.assertEqual(sources(context.select([(en, text)])), ['connection'])

    def test_regular_ie_noun_phrases_keep_boundaries(self):
        context = ReviewContext(snapshot(TABLE + term('shaft seal', 'уплотнение вала')))
        self.assertEqual(sources(context.select([('', 'уплотнениями валов')])), ['shaft seal'])
        for pairs in (
            [('', 'уплотнениями, валов')],
            [('', 'валов уплотнениями')],
            [('уплотнениями', 'валов')],
            [('', 'уплотнениями'), ('', 'валов')],
            [('', 'уплотнениеLatin вала')],
            [('', 'уплотнение2 вала')],
        ):
            with self.subTest(pairs=pairs):
                self.assertEqual(sources(context.select(pairs)), [])

    def test_noun_stems_resembling_inflection_endings_are_not_lost(self):
        context = ReviewContext(snapshot(TABLE + term('connector', 'разъём')
                                        + term('clamp', 'зажим') + term('helmet', 'шлем')))
        for text, expected in (
            ('разъём', ['connector']), ('разъёмами', ['connector']),
            ('зажим', ['clamp']), ('зажимами', ['clamp']),
            ('шлем', ['helmet']), ('шлемами', ['helmet']),
        ):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('', text)])), expected)

    def test_short_russian_terms_survive_missing_or_wrong_english(self):
        context = ReviewContext(snapshot(TABLE + term('shaft', 'вал')
                                        + term('axle', 'ось') + term('bolt', 'болт')))
        for en in ('', 'unrelated mistranslation'):
            self.assertEqual(sources(context.select([(en, 'валом, осью и болтами')])),
                             ['shaft', 'axle', 'bolt'])
        for text in ('валик', 'болтать', 'полуось', 'валLatin', 'Latinось', 'болт2'):
            with self.subTest(text=text):
                self.assertEqual(sources(context.select([('', text)])), [])

    def test_russian_phrases_never_bridge_fields_pairs_or_punctuation(self):
        context = ReviewContext(snapshot(TABLE + term('oil filter', 'масляный фильтр')))
        for pairs in [
            [('масляного', 'фильтра')], [('', 'масляного'), ('', 'фильтра')],
            [('', 'масляного, фильтра')], [('', 'масляного; фильтра')],
            [('', 'масляного. фильтра')], [('', 'масляного/фильтра')],
            [('', 'масляного (фильтра)')], [('', 'масляного нового фильтра')],
            [('', 'фильтра масляного')],
        ]:
            with self.subTest(pairs=pairs):
                self.assertEqual(sources(context.select(pairs)), [])
        self.assertEqual(sources(context.select([('', 'масляного\n\tфильтра')])),
                         ['oil filter'])

    def test_explicit_russian_punctuation_is_literal(self):
        context = ReviewContext(snapshot(TABLE + term('lock bolt', 'болт-фиксатор')))
        self.assertEqual(sources(context.select([('', 'болтом-фиксатором')])), ['lock bolt'])
        for text in ('болтом фиксатором', 'болтом, фиксатором', 'болтом'):
            self.assertEqual(sources(context.select([('', text)])), [])

    def test_format_selection_rejects_unknown_and_exposes_current_default(self):
        self.assertEqual(CURRENT_FORMAT, 'compact-review-v3')
        self.assertEqual(self.context.format, CURRENT_FORMAT)
        with self.assertRaisesRegex(ValueError, 'Unknown review context format'):
            ReviewContext(snapshot(self.glossary), format='compact-review-v4')

    def test_v2_reproduces_frozen_complete_payload_bytes(self):
        # Golden v2 output includes intentionally broad first-four-letter hits,
        # nested exact EN matches, variants, notes and absolute snapshot lines.
        glossary = TABLE + term('wheel', 'колесо')
        glossary += term('installation', 'установка')
        glossary += term('oil filter', 'масляный фильтр')
        glossary += term('bush', 'втулка', variants='bushes → кольца')
        glossary += '\n## Приложение\nComplete note.\n'
        for newline in ('\n', '\r\n'):
            rules = snapshot(glossary.replace('\n', newline), newline)
            context = ReviewContext(rules, format='compact-review-v2')
            expected = {
                'format': 'compact-review-v2',
                'rules_text': f'Full rules before.{newline}{LINK}{newline}{newline}Full rules after.{newline}',
                'glossary_notes': f'## 1. Synthetic terms{newline}{newline}## Приложение{newline}Complete note.{newline}',
                'terms': [
                    {'section': '1. Synthetic terms', 'line': 7,
                     'columns': ('wheel', '—', 'колесо', 'approved', 'Explanation', 'Fixture')},
                    {'section': '1. Synthetic terms', 'line': 8,
                     'columns': ('installation', '—', 'установка', 'approved', 'Explanation', 'Fixture')},
                    {'section': '1. Synthetic terms', 'line': 9,
                     'columns': ('oil filter', '—', 'масляный фильтр', 'approved', 'Explanation', 'Fixture')},
                    {'section': '1. Synthetic terms', 'line': 10,
                     'columns': ('bush', 'bushes → кольца', 'втулка', 'approved', 'Explanation', 'Fixture')},
                ],
                'sections': [
                    {'title': '1. Synthetic terms', 'first_line': 4, 'last_line': 11},
                    {'title': 'Приложение', 'first_line': 12, 'last_line': 13},
                ],
            }
            self.assertEqual(context.format, 'compact-review-v2')
            payload = context.select([('bushes', 'коленчатого установите масляного')])
            self.assertEqual(json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                             json.dumps(expected, ensure_ascii=False).encode('utf-8'))
