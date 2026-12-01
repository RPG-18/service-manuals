"""Guard against dropping repair content while excluding original page indexes."""
import unittest

from scripts.manual_latex import source_contents_evidence


def document(rows):
    return {'texts': [], 'pictures': [], 'tables': [{
        'self_ref': '#/tables/0', 'data': {
            'num_rows': len(rows), 'num_cols': 2,
            'table_cells': [
                {'text': text, 'start_row_offset_idx': row, 'start_col_offset_idx': col,
                 'row_span': 1, 'col_span': 1}
                for row, values in enumerate(rows) for col, text in enumerate(values)
            ],
        },
    }]}


class SourceContentsTests(unittest.TestCase):
    def test_heading_need_not_be_first_cell(self):
        page = document([['CONTENTS', 'PAGE'], ['Engine', '48']])
        page['tables'][0]['data']['table_cells'].reverse()
        self.assertEqual(source_contents_evidence(page)['heading'], 'CONTENTS')
        page['tables'][0]['data']['table_cells'][-1]['text'] = 'TABLE OF CONTENTS'
        self.assertIsNotNone(source_contents_evidence(page))

    def test_headerless_continuation_requires_all_page_pairs(self):
        page = document([['Lighting System........', '680'], ['ABS System........', '680']])
        self.assertEqual(source_contents_evidence(page)['rule'], 'dot_leader_page_index')
        page['tables'][0]['data']['table_cells'][-1]['text'] = '10 N-m'
        self.assertIsNone(source_contents_evidence(page))

    def test_mixed_pages_and_unrelated_contents_are_preserved(self):
        for extra in ({'texts': [{'label': 'text', 'text': 'Disconnect the battery.'}]},
                      {'pictures': [{'self_ref': '#/pictures/0'}]}):
            with self.subTest(extra=extra):
                page = document([['CONTENTS', 'PAGE'], ['Engine', '48']])
                page.update(extra)
                self.assertIsNone(source_contents_evidence(page))
        self.assertIsNone(source_contents_evidence(document([['Kit contents', 'Quantity'], ['Bolts', '2']])))
        self.assertIsNone(source_contents_evidence(document([['CONTENTS', 'Quantity'], ['Bolts', '2']])))
        self.assertIsNone(source_contents_evidence(document([['Torque', 'N-m'], ['Bolt', '10']])))


if __name__ == '__main__':
    unittest.main()
