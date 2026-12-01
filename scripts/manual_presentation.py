"""Evidence-based presentation rules; never edit native documents or image bytes."""
from __future__ import annotations

import re


BLANK_NOTICE = re.compile(r'this page is intentionally (?:left )?blank[.]?', re.I)
BEAR_FOOTER = re.compile(r'(?:\d+\s+)?ROYAL ENFIELD\s*-?\s*INTERCEPTOR BEAR 650\s+SERVICE MANUAL(?:\s+\d+)?', re.I)
SAFETY_TEXT = re.compile(r'\b(?:warning|caution|note|danger|do not|must|shall|never|always|ensure|before|after|if|recharge|rechrge|use only)\b', re.I)
ACTION_TEXT = re.compile(r'^(?:check|remove|assemble|disassemble|connect|disconnect|install|tighten|loosen|replace|apply|drain|fill|bleed|refer|part no|part name)\b', re.I)
CALLOUT = re.compile(r'(?:[A-Za-z]|ROYAL(?: ENFIELD)?|ENFIELD|SPL|[0-9+\-−–./:()°×=,;\s]+|[A-Z]+\d[A-Z0-9/.-]*)')


def page_size(document):
    if len(document['pages']) != 1:
        raise ValueError('Presentation classification requires one native source page')
    return next(iter(document['pages'].values()))['size']


def top_box(node, document):
    """Return original PDF-point bounds, not raster pixels; ambiguous prov stays unknown."""
    provenance = node.get('prov', [])
    if len(provenance) != 1:
        return None
    page = next(iter(document['pages'].values()))
    if provenance[0]['page_no'] != page['page_no']:
        return None
    box = provenance[0]['bbox']
    if box['coord_origin'] == 'TOPLEFT':
        return [box['l'], box['t'], box['r'], box['b']]
    if box['coord_origin'] == 'BOTTOMLEFT':
        height = page['size']['height']
        return [box['l'], height - box['t'], box['r'], height - box['b']]
    return None


def footer_evidence(node, document):
    box = top_box(node, document)
    if box is None or box[1] < page_size(document)['height'] * .88:
        return None
    # The explicit Bear signature covers its mislabelled footer on source 434.
    # Other manuals use their native page_footer label, not this product name.
    if node['label'] != 'page_footer' and not BEAR_FOOTER.fullmatch(' '.join(node['text'].split())):
        return None
    return {'rule': 'source_bottom_footer', 'ref': node['self_ref'], 'bbox_top_left': box}


def footer_display_text(source_text, translated_text):
    """Omit only source-proven page counters from already classified footers."""
    source_text = ' '.join(source_text.split())
    if source_text.isdecimal():
        return ''
    if 'INTERCEPTOR BEAR 650' not in source_text or 'SERVICE MANUAL' not in source_text:
        return translated_text
    number = re.search(r'^\d+(?=\s)|(?<=\s)\d+$', source_text)
    if number is None:
        return translated_text
    counter = re.escape(number.group())
    title, count = re.subn(r'^\s*' + counter + r'\s+|\s+' + counter + r'\s*$', '',
                          translated_text, count=1)
    if count != 1:
        raise ValueError('Source footer counter is not at a translated footer edge')
    return title


def blank_page_evidence(document):
    """Never exclude a mixed page, illustration, table, or unrecognized short text."""
    if document['pictures'] or document['tables']:
        return None
    body = [node for node in document['texts']
            if node['label'] != 'page_header' and not footer_evidence(node, document)]
    if body and not all(BLANK_NOTICE.fullmatch(' '.join(node['text'].split())) for node in body):
        return None
    if not body and not any(footer_evidence(node, document) for node in document['texts']):
        return None
    return {'rule': 'intentional_blank_notice' if body else 'footer_only_blank',
            'refs': [node['self_ref'] for node in document['texts']]}


def divider_evidence(document):
    """Recognize a dedicated central title, never a heading on a procedure page."""
    if document['pictures'] or document['tables'] or blank_page_evidence(document):
        return None
    body = [node for node in document['texts']
            if node['label'] != 'page_header' and not footer_evidence(node, document)]
    if not 1 <= len(body) <= 3 or sum(len(n['text']) for n in body) > 400:
        return None
    size = page_size(document)
    boxes = []
    for node in body:
        box = top_box(node, document)
        if (node['label'] not in {'text', 'section_header'} or box is None
                or not size['height'] * .25 <= box[1] < box[3] <= size['height'] * .70
                or abs((box[0] + box[2]) / 2 - size['width'] / 2) > size['width'] * .15):
            return None
        boxes.append(box)
    return {'rule': 'dedicated_central_title', 'refs': [n['self_ref'] for n in body],
            'bbox_top_left': boxes}


def image_text_evidence(document, protected_refs=()):
    """Identify leaf labels physically inside a retained raster, including body siblings.

    Parentage alone is insufficient: pictures can own real tables and procedures.
    Descriptive labels and all word fragments remain translated text: even an
    uppercase fragment may belong to a safety instruction. Candidates are only
    callout symbols, numeric scales, alphanumeric codes and explicit logo tokens.
    """
    protected = set(protected_refs)
    for key in ('pictures', 'tables', 'texts', 'groups'):
        for node in document[key]:
            for relation in ('captions', 'footnotes', 'references'):
                protected.update(ref['$ref'] for ref in node.get(relation, []))
    for table in document['tables']:
        protected.update(cell['ref']['$ref'] for cell in table['data']['table_cells'] if cell.get('ref'))
    pictures = [(node, top_box(node, document)) for node in document['pictures']]
    result = {}
    for node in document['texts']:
        text = node['text'].strip()
        if (node['self_ref'] in protected or node['label'] != 'text' or node.get('children')
                or re.match(r'^(?:Fig\.|Figure)\s*\d', text, re.I)
                or SAFETY_TEXT.search(text) or ACTION_TEXT.search(text)
                or not CALLOUT.fullmatch(text) or len(text.split()) > 10
                or re.search(r'[.!?](?:\s|$)', text)):
            continue
        box = top_box(node, document)
        if box is None:
            continue
        candidates = [(picture, bounds) for picture, bounds in pictures if bounds is not None
                      and bounds[0] - .5 <= box[0] < box[2] <= bounds[2] + .5
                      and bounds[1] - .5 <= box[1] < box[3] <= bounds[3] + .5]
        if not candidates:
            continue
        picture, bounds = min(candidates, key=lambda item: (item[1][2] - item[1][0]) * (item[1][3] - item[1][1]))
        result[node['self_ref']] = {'rule': 'leaf_text_inside_retained_picture',
                                   'picture_ref': picture['self_ref'], 'bbox_top_left': box,
                                   'picture_bbox_top_left': bounds}
    return result
