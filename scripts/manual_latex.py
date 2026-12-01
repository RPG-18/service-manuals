"""Source-page selection rules for LuaLaTeX; native EN/RU stay unchanged."""
import re


def source_contents_evidence(document: dict) -> dict | None:
    """Recognize dedicated English contents tables, including leader-only continuations.

    Do not suppress mixed procedure pages, figures, or prose mentioning contents.
    Inspect the EN document, independent of the current Russian heading spelling.
    """
    if document['pictures'] or len(document['tables']) != 1:
        return None
    if any(item['label'] not in {'page_header', 'page_footer', 'section_header'}
           for item in document['texts']):
        return None
    table = document['tables'][0]
    data = table['data']
    if data['num_cols'] not in (2, 3) or data['num_rows'] < 2:
        return None
    cells = data['table_cells']
    if not any(cell['start_col_offset_idx'] == data['num_cols'] - 1
               and cell['text'].strip().isdigit() for cell in cells):
        return None
    page_heading = any(' '.join(item['text'].split()).casefold() == 'page'
                       for item in (*cells, *document['texts']))
    for index, cell in enumerate(cells):
        heading = ' '.join(cell['text'].split()).casefold()
        if heading == 'table of contents' or (heading == 'contents' and page_heading):
            return {'rule': 'contents_table_heading', 'table_ref': table['self_ref'],
                    'heading_pointer': f'/tables/0/data/table_cells/{index}/text',
                    'heading': cell['text']}
    # A continuation without CONTENTS must consist entirely of label/page pairs.
    if data['num_cols'] != 2 or len(cells) != data['num_rows'] * 2:
        return None
    pairs = {}
    for cell in cells:
        row, col = cell['start_row_offset_idx'], cell['start_col_offset_idx']
        if (row, col) in pairs or cell['row_span'] != 1 or cell['col_span'] != 1:
            return None
        pairs[row, col] = cell['text'].strip()
    if all(re.fullmatch(r'.*\S\.{5,}', pairs.get((row, 0), ''))
           and pairs.get((row, 1), '').isdigit() for row in range(data['num_rows'])):
        return {'rule': 'dot_leader_page_index', 'table_ref': table['self_ref']}
    return None
