"""Editorial coverage, strict Markdown parsing and snapshot fixture helpers."""
import json
from pathlib import Path
import re
import unittest

from scripts.manual_glossary import approved_pairs, parse_entries, snapshot_pairs, snapshot_parts


ROOT = Path(__file__).resolve().parents[1]
LINK = '[Технический глоссарий EN→RU](glossary.md)'
BEGIN = '<!-- glossary:begin -->'
END = '<!-- glossary:end -->'
HEADER = '| EN | Варианты EN | RU | Статус | Пояснение | Основание |'
TABLE = f'## 1. Synthetic terms\n{HEADER}\n| --- | --- | --- | --- | --- | --- |\n'


def term(en, ru, *, variants='—', status='approved'):
    return f'| {en} | {variants} | {ru} | {status} | Explanation | Fixture |\n'


def write_rules(path, *, glossary=TABLE + term('bearing', 'подшипник')):
    path.write_bytes(f'Synthetic rules.\r\n{LINK}\r\nRules after the link.\n'.encode('utf-8'))
    path.with_name('glossary.md').write_bytes(glossary.encode('utf-8'))


class GlossaryCoverageTests(unittest.TestCase):
    def setUp(self):
        self.glossary = (ROOT / 'glossary.md').read_text(encoding='utf-8')

    def test_numbered_sections_cover_distinct_technical_concepts(self):
        sections = {}
        section = None
        main = set()
        for line in self.glossary.splitlines():
            if line.startswith('## '):
                heading = re.match(r'## ([1-9]\d*)\. ', line)
                section = int(heading[1]) if heading else None
                if section is not None:
                    self.assertNotIn(section, sections)
                    sections[section] = 0
            if section is not None and line.startswith('|') and line != HEADER:
                en, _, _, status, *_ = (cell.strip() for cell in line[1:-1].split('|'))
                if status == '---':
                    continue
                key = ' '.join(en.casefold().split())
                self.assertNotIn(key, main)
                main.add(key)
                # Codes accompanying definitions are not extra concepts.
                if key not in {'lh', 'rh', 'ecu'}:
                    sections[section] += 1
        self.assertEqual(list(sections), list(range(1, 17)))
        self.assertGreaterEqual(min(sections.values()), 12, sections)
        self.assertGreaterEqual(sum(sections.values()), 400)

    def test_every_historical_card_is_accounted_for_in_a_row_or_appendix(self):
        expected = set()
        for domain in ('engine', 'chassis', 'electrical'):
            research = json.loads((ROOT / 'references' / 'terminology' / f'{domain}.json').read_bytes())
            expected.update(card['id'] for card in research['entries'])
        represented = set()
        appendix = False
        for line in self.glossary.splitlines():
            if line.startswith('## '):
                appendix = line.startswith('## Приложение')
            if line.startswith('|'):
                refs = line.rsplit('|', 2)[1]
            elif appendix and line.startswith('- '):
                refs = line
            else:
                continue
            represented.update(re.findall(r'\b(?:ENG|CHS|ELE)-T\d+\b', refs))
        self.assertEqual(represented, expected)

    def test_preserves_project_terms_and_expands_the_normative_glossary(self):
        original = {
            'crankshaft': 'коленчатый вал', 'camshaft': 'распределительный вал',
            'connecting rod': 'шатун', 'crankcase': 'картер двигателя',
            'tightening torque': 'момент затяжки', 'bearing': 'подшипник',
            'bearing shell': 'вкладыш подшипника', 'wiring harness': 'жгут проводов',
            'throttle body': 'дроссельный узел', 'brake caliper': 'тормозной суппорт',
            'brake bleeding': 'прокачка тормозной системы',
        }
        pairs = approved_pairs(self.glossary)
        self.assertEqual({term: pairs[term] for term in original}, original)
        self.assertEqual(pairs['brake calliper'], original['brake caliper'])
        self.assertEqual(pairs['bearing shells'], 'вкладыши подшипников')
        self.assertEqual(pairs['torque wrench'], 'динамометрический ключ')
        self.assertNotIn('WARNING', pairs)
        self.assertNotIn('countershaft', pairs)


class GlossaryParserTests(unittest.TestCase):
    def test_only_approved_terms_and_explicit_forms_are_emitted(self):
        glossary = TABLE + ''.join([
            term('bearing shell', 'вкладыш', variants='bearing shells → вкладыши'),
            term('brake caliper', 'суппорт', variants='brake calliper'),
            term('shaft', 'вал; ось', status='context'),
            term('LH', 'LH', status='preserve'),
            term('Sprang', 'значение не установлено', status='unresolved'),
        ]) + '\n## Приложение\n- stray → лишнее\n'
        self.assertEqual(approved_pairs(glossary), {
            'bearing shell': 'вкладыш', 'bearing shells': 'вкладыши',
            'brake caliper': 'суппорт', 'brake calliper': 'суппорт',
        })

    def test_variant_collision_ignores_case_whitespace_and_status(self):
        glossary = TABLE + term('brake caliper', 'суппорт', variants='brake calliper')
        glossary += '\n' + TABLE.replace('1. Synthetic terms', '2. Different section')
        glossary += term('Brake   CALLIPER', 'вручную', status='context')
        with self.assertRaisesRegex(ValueError, r'2\. Different section, line 9: EN collision.*line 4'):
            approved_pairs(glossary)

    def test_invalid_table_fails_instead_of_silently_dropping_a_term(self):
        for glossary, diagnostic in (
            (TABLE + term('bolt', 'болт', status='candidate'), 'unknown status'),
            (TABLE + term('bolt', 'болт') + 'damaged row with no pipes', 'malformed'),
            (TABLE + term('bolt', 'бо|лт'), 'malformed'),
            (TABLE.replace('| --- | --- |', '| ::: | --- |', 1) + term('bolt', 'болт'), 'separator'),
            (TABLE + term('bolt', '', status='context'), 'empty column'),
            (TABLE + term('**bolt**', 'болт'), 'plain EN'),
            (TABLE + term('bolt', 'болт', variants='bolts →'), 'plain EN'),
            (TABLE + term('bolt', 'болт', status='context'), 'approved selection is empty'),
        ):
            with self.subTest(diagnostic=diagnostic):
                with self.assertRaisesRegex(ValueError, rf'Glossary 1\. Synthetic terms, line \d+: .*{diagnostic}'):
                    approved_pairs(glossary)

    def test_entries_preserve_all_columns_statuses_and_explicit_forms(self):
        glossary = TABLE + ''.join([
            term('bearing shell', 'вкладыш', variants='bearing shells → вкладыши'),
            term('shaft', 'вал; ось', status='context', variants='shafts'),
            term('LH', 'LH', status='preserve'),
            term('Sprang', 'значение не установлено', status='unresolved'),
        ])
        entries = parse_entries(glossary)
        self.assertIsInstance(entries, tuple)
        self.assertEqual([entry.columns[3] for entry in entries],
                         ['approved', 'context', 'preserve', 'unresolved'])
        self.assertEqual(entries[0].line, 4)
        self.assertEqual(entries[0].section, '1. Synthetic terms')
        self.assertEqual(entries[0].columns, ('bearing shell', 'bearing shells → вкладыши',
                                            'вкладыш', 'approved', 'Explanation', 'Fixture'))
        self.assertEqual(entries[0].spellings,
                         (('bearing shell', 'вкладыш'), ('bearing shells', 'вкладыши')))
        self.assertEqual(entries[1].spellings, (('shaft', 'вал; ось'), ('shafts', 'вал; ось')))
        self.assertEqual(approved_pairs(glossary),
                         {'bearing shell': 'вкладыш', 'bearing shells': 'вкладыши'})

    def test_shared_parser_keeps_strict_failures(self):
        fixtures = [
            (TABLE, 'empty term table'),
            ('## 1. Empty\n', 'missing six-column term table'),
            ('## 1. Empty\n' + HEADER + '\n', 'missing table separator'),
            (TABLE + term('bolt', 'болт', status='candidate'), 'unknown status'),
            (TABLE + term('bolt', 'болт') + '| damaged |', 'malformed'),
            (TABLE + term('bolt', 'болт', status='context'), 'approved selection is empty'),
            (TABLE + term('bolt', 'болт') + term('BOLT', 'код', status='preserve'), 'collision'),
            (TABLE + term('bolt', 'болт') +
             term('shaft', 'вал', status='context', variants='shafts → валы'),
             'variant translations require approved'),
        ]
        for glossary, diagnostic in fixtures:
            with self.subTest(diagnostic=diagnostic):
                for parser in (parse_entries, approved_pairs):
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        parser(glossary)

    def test_snapshot_parts_preserve_exact_text_and_absolute_lines(self):
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=repr(newline)):
                glossary = (TABLE + term('bearing', 'подшипник')).replace('\n', newline)
                before = f'Rules before.{newline}{LINK}{newline}'
                after = f'{newline}Rules after.{newline}'
                snapshot = before + BEGIN + newline + glossary + newline + END + after
                self.assertEqual(snapshot_parts(snapshot), (before + after, glossary, 4))
                self.assertEqual(snapshot_pairs(snapshot), {'bearing': 'подшипник'})

    def test_snapshot_marker_errors_are_not_silently_accepted(self):
        glossary = TABLE + term('bearing', 'подшипник')
        valid = BEGIN + '\n' + glossary + '\n' + END
        for snapshot, diagnostic in (
            ('rules only', 'exactly one pair'),
            (valid + '\n' + BEGIN, 'exactly one pair'),
            (valid + '\n' + END, 'exactly one pair'),
            (valid.replace(BEGIN + '\n', BEGIN + ' '), 'Malformed'),
            ('prefix' + valid, 'Malformed'),
            (valid + 'suffix', 'Malformed'),
            (END + '\n' + glossary + '\n' + BEGIN, 'Malformed'),
        ):
            with self.subTest(snapshot=snapshot):
                for parser in (snapshot_parts, snapshot_pairs):
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        parser(snapshot)
