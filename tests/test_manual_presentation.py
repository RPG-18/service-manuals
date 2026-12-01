"""Presentation omissions must not remove repair instructions or native data."""
import unittest

from scripts.manual_presentation import blank_page_evidence, divider_evidence, footer_evidence, image_text_evidence


def node(ref, text, label='text', box=(100, 400, 500, 420), origin='TOPLEFT'):
    left, top, right, bottom = box
    return {'self_ref': ref, 'text': text, 'label': label, 'children': [],
            'prov': [{'page_no': 1, 'bbox': {'l': left, 't': top, 'r': right, 'b': bottom, 'coord_origin': origin}}]}


def document(*texts):
    return {'pages': {'1': {'page_no': 1, 'size': {'width': 600, 'height': 840}}},
            'texts': list(texts), 'pictures': [], 'tables': [], 'groups': []}


class PresentationTests(unittest.TestCase):
    def test_blank_notice_cannot_hide_mixed_content(self):
        page = document(node('#/texts/0', 'This page is intentionally left blank'))
        self.assertEqual(blank_page_evidence(page)['rule'], 'intentional_blank_notice')
        page['texts'].append(node('#/texts/1', 'Disconnect battery first.'))
        self.assertIsNone(blank_page_evidence(page))
        page['texts'].pop()
        page['pictures'].append(node('#/pictures/0', ''))
        self.assertIsNone(blank_page_evidence(page))

    def test_footer_requires_bottom_geometry_even_if_mislabelled(self):
        footer = node('#/texts/0', '417 ROYAL ENFIELD - INTERCEPTOR BEAR 650 SERVICE MANUAL', box=(30, 800, 550, 815))
        page = document(footer)
        self.assertEqual(blank_page_evidence(page)['rule'], 'footer_only_blank')
        footer['prov'][0]['bbox']['t'] = 400
        self.assertIsNone(footer_evidence(footer, page))
        self.assertIsNone(blank_page_evidence(page))

    def test_only_dedicated_central_titles_are_dividers(self):
        page = document(node('#/texts/0', 'ENGINE'))
        self.assertEqual(divider_evidence(page)['refs'], ['#/texts/0'])
        page['texts'].append(node('#/texts/1', 'Remove the bolts.', box=(30, 100, 250, 130)))
        self.assertIsNone(divider_evidence(page))

    def test_contained_siblings_and_bottom_origin_callouts_are_not_body_text(self):
        page = document(node('#/texts/0', '11', box=(120, 420, 130, 430)),
                        node('#/texts/1', 'ROYAL', box=(120, 420, 180, 410), origin='BOTTOMLEFT'),
                        node('#/texts/2', '99', box=(20, 20, 40, 30)))
        page['pictures'] = [node('#/pictures/0', '', box=(100, 400, 500, 600))]
        evidence = image_text_evidence(page)
        self.assertEqual(set(evidence), {'#/texts/0', '#/texts/1'})
        self.assertEqual(evidence['#/texts/1']['picture_ref'], '#/pictures/0')

    def test_captions_steps_warnings_tables_and_protected_fields_survive(self):
        texts = [node(f'#/texts/{i}', text, label) for i, (text, label) in enumerate([
            ('Fig. 1.2', 'text'), ('Remove rear wheel chain', 'text'), ('USE ONLY DOT 4', 'text'),
            ('11', 'caption'), ('12', 'list_item'), ('13', 'text'), ('14', 'text'),
            ('Oil cooler inlet and outlet pipes', 'text'), ('15', 'text'), ('16', 'text'),
            ('BLINDNESS OR', 'text'), ('FLUSH EYES', 'text'), ('MAIN FUSE - 30A', 'text'),
        ])]
        page = document(*texts)
        page['pictures'] = [node('#/pictures/0', '', box=(90, 390, 510, 600))]
        page['pictures'][0]['captions'] = [{'$ref': '#/texts/8'}]
        page['tables'] = [{'data': {'table_cells': [{'ref': {'$ref': '#/texts/6'}, 'text': '14'}]}}]
        self.assertEqual(set(image_text_evidence(page, {'#/texts/5'})), {'#/texts/9'})
        self.assertEqual(page['texts'][9]['text'], '16')


if __name__ == '__main__':
    unittest.main()
