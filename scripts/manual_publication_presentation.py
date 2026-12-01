"""Validate explicit, source-bound publication decisions without filesystem access.

This module does not discover presentation exceptions. Unmapped content remains
visible; inspected evidence authorizes only the exact native fields it names.
Callers must verify source, EN/RU, raster and picture hashes against their files,
and source_blocked_pointers against the accepted native manifest.
"""
from __future__ import annotations

import math
import re

_SHA256 = re.compile(r"[0-9a-f]{64}")
_BLANK = re.compile(r"This page is intentionally (?:left )?blank[.]?", re.I)
_TITLE = re.compile(
    r"(?:ROYAL ENFIELD(?: - (?:SHOTGUN 650|SUPER METEOR 650|SUPER METEOR - SHOTGUN - 650))? SERVICE MANUAL"
    r"|SERVICE MANUAL ROYAL ENFIELD(?: - (?:SHOTGUN 650|SUPER METEOR 650|SUPER METEOR - SHOTGUN - 650))?)"
)
_SAFETY = re.compile(r"\b(?:warning|caution|note|danger|must|shall|ensure|remove|install|tighten|do not)\b", re.I)
_IMAGE_TOKEN = {
    'redundant_callout': re.compile(r'[\w①-⑳]+(?:[\s,./()–—+-]+[\w①-⑳]+)*'),
    'decorative_brand': re.compile(r'[A-Za-z0-9\s./®™-]+'),
    'raster_identifier': re.compile(r'(?:[+-]|[A-Za-z0-9①-⑳*][A-Za-z0-9①-⑳_./:()–—+*\s-]*)'),
    'raster_scale': re.compile(r'[0-9\s.,/°%+−–—-]+(?:CM|MM|IN(?:CH(?:ES)?)?)?', re.I),
}
_SIGNIFICANT_IMAGE_TEXT = re.compile(
    r'\b(?:use|only|check|measure|adjust|replace|torque|service limit|mm|kgf|n-m|fig(?:ure)?)\b', re.I)


def _reviewed_exception(evidence, plan):
    """An address-specific visual exception remains bound to all selected inputs."""
    _require(bool(evidence.get('reviewer')) and bool(evidence.get('reason')),
             'Image exception lacks reviewer or rationale')
    for name, expected in (
        ('en_sha256', plan['source_ids']['en_sha256']),
        ('ru_sha256', plan['source_ids']['ru_sha256']),
        ('source_raster_sha256', plan['source_raster']['sha256']),
    ):
        _require(evidence.get(name) == expected, 'Stale image exception inputs')
    _hash(evidence.get('source_pdf_sha256'))



def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _ref(node):
    return node.get('$ref', node.get('cref'))


def _nested_refs(value):
    if isinstance(value, dict):
        ref = _ref(value)
        if ref is not None:
            yield ref
        for child in value.values():
            yield from _nested_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nested_refs(child)


def _box(node, document, page):
    prov = node.get('prov', [])
    _require(len(prov) == 1 and prov[0].get('page_no') == page,
             'Decision requires one source-page provenance')
    b = prov[0]['bbox']
    size = document['pages'][str(page)]['size']
    _require(b.get('coord_origin') in ('TOPLEFT', 'BOTTOMLEFT'), 'Unknown coordinate origin')
    values = [b[k] for k in ('l', 't', 'r', 'b')]
    _require(all(isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v)
                 for v in values), 'Non-finite geometry')
    if b['coord_origin'] == 'BOTTOMLEFT':
        values = [b['l'], size['height'] - b['t'], b['r'], size['height'] - b['b']]
    l, t, r, bottom = values
    _require(0 <= l < r <= size['width'] and 0 <= t < bottom <= size['height'],
             'Invalid or out-of-page geometry')
    return values


def _hash(value):
    _require(isinstance(value, str) and _SHA256.fullmatch(value), 'Missing SHA-256 identity')


def _visual(evidence, plan):
    _require(evidence.get('reviewed_original') is True and bool(evidence.get('reason')),
             'Decision lacks inspected original and role rationale')
    _require(evidence.get('source_raster') == plan['source_raster'], 'Stale source-raster evidence')


def _node_evidence(node, evidence, en, page):
    _require(evidence.get('source_text') == node.get('text'), 'Stale source text')
    _require(evidence.get('prov') == node.get('prov'), 'Stale original provenance')
    _require(evidence.get('bbox_top_left') == _box(node, en, page), 'Stale transformed geometry')


def _footer_choice(source, translated, page):
    """Return exact RU display and source counter side; never strip arbitrary digits."""
    normal = ' '.join(source.split())
    if source == 'Edition: V1 - DEC 2023':
        return translated, 'none'
    counter = str(page)
    if normal == counter:
        _require(translated.strip() == counter, 'Separate counter translation changed')
        return '', 'separate'
    if _TITLE.fullmatch(normal):
        return translated, 'none'
    for side in ('leading', 'trailing'):
        prefix = counter + ' '
        suffix = ' ' + counter
        title = normal[len(prefix):] if side == 'leading' and normal.startswith(prefix) else (
            normal[:-len(suffix)] if side == 'trailing' and normal.endswith(suffix) else None)
        if title is not None and _TITLE.fullmatch(title):
            pattern = r'^\s*' + re.escape(counter) + r'\s+' if side == 'leading' else r'\s+' + re.escape(counter) + r'\s*$'
            result, count = re.subn(pattern, '', translated, count=1)
            _require(count == 1, 'Translated counter position differs from source')
            return result, side
    raise ValueError('Unrecognized source footer: retain for review, never guess counters')


def _illustration_cell(ref, doc):
    match = re.fullmatch(r'#/tables/(0|[1-9][0-9]*)/data/table_cells/(0|[1-9][0-9]*)', ref)
    _require(match is not None, 'Invalid illustration cell reference')
    table_index, cell_index = map(int, match.groups())
    table = doc['tables'][table_index]
    return table['self_ref'], table['data']['table_cells'][cell_index]


def validate_presentation_page(en, ru, plan, page) -> None:
    """Raise ValueError on malformed/stale semantic, role or geometry decisions.

    ``plan`` is one entry of presentation.pages, not the root mapping. Byte hashes
    are deliberately checked by the caller, not by this pure validator.
    """
    try:
        _validate(en, ru, plan, page)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f'Malformed presentation page {page}: {exc}') from exc


def _validate(en, ru, plan, page):
    _require(isinstance(page, int) and not isinstance(page, bool) and page > 0, 'Invalid source page')
    for doc in (en, ru):
        _require(set(doc['pages']) == {str(page)} and doc['pages'][str(page)]['page_no'] == page,
                 'Wrong native source page')
    _require(en['pages'][str(page)]['size'] == ru['pages'][str(page)]['size'], 'Changed RU page size')
    for lang in ('en', 'ru'):
        _require(isinstance(plan['source_ids'][lang], str) and bool(plan['source_ids'][lang]), 'Missing native path')
        _hash(plan['source_ids'][lang + '_sha256'])
    _hash(plan['source_raster']['sha256'])
    _require(bool(plan['source_raster']['path']), 'Missing original raster path')
    texts = {n['self_ref']: n for n in en['texts']}
    translated = {n['self_ref']: n for n in ru['texts']}
    pictures = {n['self_ref']: n for n in en['pictures']}
    _require(set(texts) == set(translated), 'Changed native text identities')
    blocked = {pointer.removesuffix('/text') for pointer in plan['source_blocked_pointers']}
    footers = plan['footers']
    for ref, evidence in footers.items():
        node = texts[ref]
        _require(ref[1:] not in blocked, 'Source-blocked text cannot become footer furniture')
        _node_evidence(node, evidence, en, page)
        _require(node['label'] == 'page_footer', 'Footer requires native footer role')
        b = _box(node, en, page)
        size = en['pages'][str(page)]['size']
        _require(b[1] >= size['height'] * .93, 'Footer outside bottom furniture band')
        display, side = _footer_choice(node['text'], translated[ref]['text'], page)
        _require(evidence.get('rendered_text') == display and evidence.get('counter_side') == side,
                 'Footer changes more than the proven counter')
        if side == 'separate':
            _require(b[2] < size['width'] * .12 or b[0] > size['width'] * .88,
                     'Separate counter is not in an outer footer position')
            _require(any(other != ref and 'SERVICE MANUAL' in texts[other]['text'] for other in footers),
                     'Separate counter lacks its title counterpart')
        _require(evidence.get('source_raster') == plan['source_raster'] and evidence.get('reason'),
                 'Footer lacks original binding')

    blank, divider = plan['blank'], plan['divider']
    _require(not (blank and divider), 'Page cannot be both blank and divider')
    for decision in (blank, divider):
        if decision is None:
            continue
        _visual(decision, plan)
        _require(not en['pictures'] and not en['tables'], 'Mixed page cannot be blank or divider')
        refs = decision['refs']
        _require(len(refs) == len(set(refs)), 'Duplicate page-role reference')
        _require(not any(ref[1:] in blocked for ref in refs), 'Source-blocked page role')
        _require(set(refs) == set(texts) - set(footers), 'Page role would discard meaningful native fields')
        _require(set(decision['source_texts']) == set(refs), 'Incomplete page-role texts')
        _require(set(decision['bbox_top_left']) == set(refs), 'Incomplete page-role geometry')
        for ref in refs:
            _require(decision['source_texts'][ref] == texts[ref]['text'], 'Stale page-role title')
            _require(decision['bbox_top_left'][ref] == _box(texts[ref], en, page), 'Stale page-role geometry')
        headers = decision['header_refs']
        _require(set(headers) <= set(refs), 'Unknown furniture header')
        for ref in headers:
            _require(_box(texts[ref], en, page)[3] < en['pages'][str(page)]['size']['height'] * .06,
                     'Running header is not in header band')
        if decision is blank:
            notices = decision['notice_refs']
            _require(bool(notices) and set(refs) == set(notices) | set(headers), 'Blank page contains other text')
            _require(all(_BLANK.fullmatch(texts[ref]['text'].strip()) for ref in notices), 'Missing explicit blank notice')
            # The sole blank-page header in this source is page 2; no general heading deletion.
            _require(not headers or (page == 2 and len(headers) == 1 and
                     texts[headers[0]]['text'] == 'Royal Enfield Service Manual'), 'Unproven blank-page heading')
        else:
            titles = set(refs) - set(headers)
            _require(len(titles) == 1, 'Divider requires one central section title')
            ref = next(iter(titles)); node = texts[ref]; b = _box(node, en, page)
            h = en['pages'][str(page)]['size']['height']
            _require(node['label'] in ('text', 'section_header') and not _SAFETY.search(node['text']),
                     'Divider contains procedural or safety content')
            _require(.35 * h <= b[1] < b[3] <= .60 * h, 'Divider title is not central')
            _require(decision.get('role') == 'dedicated_section_title', 'Missing divider role proof')

    related_captions = {_ref(c) for p in en['pictures'] for c in p.get('captions', [])}
    table_refs = set(_nested_refs(en['tables']))
    for ref, evidence in plan['image_text'].items():
        is_cell = ref.startswith('#/tables/')
        if is_cell:
            table, cell = _illustration_cell(ref, en)
            ru_table, ru_cell = _illustration_cell(ref, ru)
            position = (cell['start_row_offset_idx'], cell['start_col_offset_idx'])
            _require(table == ru_table and cell['bbox'] == ru_cell['bbox'] and
                     position == (ru_cell['start_row_offset_idx'], ru_cell['start_col_offset_idx']) and
                     not cell.get('ref') and not ru_cell.get('ref') and
                     not any(cell.get(key) for key in ('column_header', 'row_header', 'row_section')),
                     'Illustration omission cannot hide native table data or a rich cell')
            _require(ref[1:] not in blocked and evidence.get('review_method') == 'direct_source_visual' and
                     evidence.get('role') in ('raster_identifier', 'raster_scale') and
                     evidence.get('table_ref') == table and evidence.get('cell_position') == list(position) and
                     evidence.get('cell_bbox') == cell['bbox'], 'Unverified illustration-cell token')
            if evidence['role'] == 'raster_scale':
                _require(len(re.findall(r'\d+', cell['text'])) >= 3,
                         'Illustration-cell scale must be a series of markings, not a standalone dimension')
            node = {'text': cell['text'], 'label': 'text',
                    'prov': [{'page_no': page, 'bbox': cell['bbox']}]}
            target = ru_cell
        else:
            node = texts[ref]
            target = translated[ref]
        _require(ref not in footers, 'Footer text cannot be image suppression')
        if ref[1:] in blocked:
            _require(evidence.get('source_blocker_preserved') is True and
                     evidence.get('source_blocker_reason') ==
                     plan['source_blocked_pointers'][ref[1:] + '/text'],
                     'Source-blocked image text needs an explicit preserved blocker')
            _require(evidence.get('review_method') == 'direct_source_visual' and evidence.get('reviewer'),
                     'Source-blocked image omission lacks an address-specific visual review')
        _require(node['label'] == 'text' and not node.get('children') and ref not in related_captions,
                 'Significant child, caption, heading or subtree cannot be suppressed')
        _require(ref not in table_refs, 'Table data or table-associated text cannot be suppressed')
        _require(not _SAFETY.search(node['text']), 'Safety text cannot be suppressed')
        if is_cell:
            _require(evidence.get('source_text') == node['text'] and
                     evidence.get('bbox_top_left') == _box(node, en, page), 'Stale illustration-cell evidence')
        else:
            _node_evidence(node, evidence, en, page)
        _visual(evidence, plan)
        _require(evidence.get('pointer') == ref[1:] + '/text', 'Wrong suppression pointer')
        _require(evidence.get('source_ids') == plan['source_ids'], 'Stale suppression inputs')
        _hash(evidence['picture_sha256'])
        picture = pictures[evidence['picture_ref']]
        _require(evidence.get('picture_prov') == picture['prov'], 'Stale picture provenance')
        pb = _box(picture, en, page); b = _box(node, en, page)
        _require(evidence.get('picture_bbox_top_left') == pb, 'Stale picture geometry')
        contained = b[0] >= pb[0] and b[1] >= pb[1] and b[2] <= pb[2] and b[3] <= pb[3]
        exception = evidence.get('geometry_exception')
        if not contained:
            _require(isinstance(exception, dict), 'Ambiguous image overlap must stay visible')
            _reviewed_exception(exception, plan)
            _require(exception.get('picture_sha256') == evidence['picture_sha256'],
                     'Stale image exception picture')
        role = evidence.get('role')
        if evidence.get('review_method') == 'direct_source_visual':
            _require(bool(evidence.get('reviewer')), 'Image decision lacks its visual reviewer')
            token = node['text'].strip()
            _require(role in _IMAGE_TOKEN and _IMAGE_TOKEN[role].fullmatch(token),
                     'Not a reviewed non-prose image token')
            ruler_units = role == 'raster_scale' and len(re.findall(r'\d+', token)) >= 3
            _require(ruler_units or not _SIGNIFICANT_IMAGE_TEXT.search(token),
                     'Meaningful technical image text must remain')
            if role == 'raster_identifier':
                _require(all(len(part) <= 3 or any(c.isdigit() for c in part)
                             for part in re.split(r'[\s-]+', token)) or (len(token.split()) == 1 and token.isupper()),
                         'Identifier cannot conceal prose or component names')
            if role == 'redundant_callout':
                _require(all(len(part) <= 3 for part in re.findall(r'\w+', token)),
                         'Callout must not conceal a component name')
        else:
            # Historical source55 proofs remain valid, without broadening their authority.
            _require(contained and _ref(node.get('parent', {})) == picture['self_ref'],
                     'No native picture association')
            _require(role == 'redundant_callout' and re.fullmatch(r'[a-z]', node['text']),
                     'Only explicitly reviewed redundant callout tokens may be suppressed')
            _require(bool(evidence.get('referenced_by')), 'Callout lacks its retained procedure')
        _require(target['text'] == node['text'], 'Meaningful translated label must remain visible')
        parents = evidence.get('referenced_by', [])
        _require(all(texts[p]['label'] in ('text', 'list_item') and
                 '(' + node['text'] + ')' in texts[p]['text'] for p in parents),
                 'Callout is not linked to retained procedure text')
        _require(not any(p in plan['image_text'] for p in parents), 'Callout loses its retained procedure')


def validate_tool_layout(en, ru, layout, plan, page, source_sha256, *,
                         warning_layout=None, navigation_refs=()):
    """Validate source-bound layouts against both native languages.

    Table duplicates retain every native field but render the complete text through
    its ordered cells. Picture groups only reposition complete translated leaves.
    External warning/navigation ownership must be supplied by the publication.
    """
    try:
        _validate_tool_layout(en, layout, plan, page, source_sha256)
        _validate_text_layout(en, ru, layout, plan, page, source_sha256,
                              warning_layout or {}, navigation_refs)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f'Malformed publication layout page {page}: {exc}') from exc


def _validate_tool_layout(en, layout, plan, page, source_sha256):
    texts = {node['self_ref']: node for node in en['texts']}
    pictures = {node['self_ref']: node for node in en['pictures']}
    consumed = set()
    table_refs = set(_nested_refs(en['tables']))
    rows = layout.get('tool_rows', {})
    for ref, refs in rows.items():
        refs = [refs] if isinstance(refs, str) else refs
        _require(bool(refs) and len(refs) == len(set(refs)), 'Empty or repeated tool label')
        _require(not consumed.intersection(refs) and not table_refs.intersection(refs),
                 'Tool label is already consumed by another row or native table')
        consumed.update(refs)
        proof = layout['mapping_proofs'][ref]
        legacy = 'text_ref' in proof
        _require(proof.get('picture_ref', ref) == ref and
                 ([proof['text_ref']] if legacy else proof.get('text_refs')) == refs,
                 'Tool proof refers to a different pair')
        _require(proof.get('source_ids', layout['source_ids']) == plan['source_ids'] == layout['source_ids'],
                 'Stale tool-row inputs')
        _require(proof.get('source_pdf_sha256') == source_sha256, 'Foreign tool-row source')
        visual = ({**proof, 'source_raster': {'path': proof['source_raster'],
                                           'sha256': proof['source_raster_sha256']},
                   'reviewed_original': proof.get('method') == 'independent_visual',
                   'reason': proof.get('basis')} if legacy else proof)
        _visual(visual, plan)
        _require(bool(proof.get('reviewer')), 'Tool pair lacks its source reviewer')
        _require(proof.get('picture_prov') == pictures[ref]['prov'], 'Stale tool picture provenance')
        source_texts = [proof['source_text']] if legacy else proof.get('source_texts')
        text_prov = [proof['text_prov']] if legacy else proof.get('text_prov')
        _require(source_texts == [texts[t]['text'] for t in refs] and
                 text_prov == [texts[t]['prov'] for t in refs], 'Stale tool label evidence')
        if not legacy:
            _hash(proof.get('picture_sha256'))
    table_pictures = {entry['picture_ref'] for key in ('native_table_layouts', 'native_table_nonblank_images')
                      for entry in layout.get(key, [])}
    _require(not set(rows).intersection(table_pictures), 'Tool picture consumed by two layouts')
    illustration_cells = {(entry['table_ref'], entry.get('row', 0), entry.get('col', 0), entry['picture_ref'])
                          for key in ('native_table_layouts', 'native_table_nonblank_images')
                          for entry in layout.get(key, [])
                          if entry.get('kind') == 'source_verified_illustration_cell'}
    for ref, proof in plan.get('image_text', {}).items():
        if ref.startswith('#/tables/'):
            key = (proof['table_ref'], *proof['cell_position'], proof['picture_ref'])
            _require(key in illustration_cells and proof['picture_ref'] not in layout.get('tool_image_parts', {}),
                     'Omitted illustration-cell token lacks its retained whole illustration')
    for ref, parts in layout.get('tool_image_parts', {}).items():
        _require(ref in rows or ref in table_pictures, 'Cropped tool picture lacks its Russian row')
        proof = parts['evidence']
        _visual(proof, plan)
        _require(proof.get('reviewer') and proof.get('source_ids') == plan['source_ids'] and
                 proof.get('source_pdf_sha256') == source_sha256, 'Stale tool crop authority')
        _require(proof.get('picture_prov') == pictures[ref]['prov'], 'Stale cropped picture provenance')
        _hash(proof.get('picture_sha256'))
        _require(bool(parts.get('omitted_region_reason')), 'Crop needs an explicit remainder decision')
        _require(set(parts['crops']) >= {'icon'} and
                 all(name == 'icon' or re.fullmatch(r'figure[0-9]+', name) for name in parts['crops']),
                 'Unknown tool crop role')
        width, height = (pictures[ref]['image']['size'][key] for key in ('width', 'height'))
        for bounds in parts['crops'].values():
            _require(isinstance(bounds, list) and len(bounds) == 4 and
                     all(type(value) is int for value in bounds), 'Crop requires integer pixel bounds')
            l, t, r, b = bounds
            _require(0 <= l < r <= width and 0 <= t < b <= height, 'Tool crop outside native image')
    source_ids = set()
    tables = {node['self_ref']: node for node in en['tables']}
    for row in layout.get('source_tool_rows', []):
        _require(re.fullmatch(rf'source-tool-{page}-[0-9]+', row['id']) and row['id'] not in source_ids,
                 'Invalid or duplicate publication-only tool asset')
        source_ids.add(row['id'])
        proof = row['evidence']
        _visual(proof, plan)
        _require(proof.get('reviewer') and proof.get('source_ids') == plan['source_ids'] and
                 proof.get('source_pdf_sha256') == source_sha256, 'Stale source-only tool evidence')
        refs = row.get('text_refs', [])
        _require(bool(refs) != bool(row.get('table_ref')), 'Source tool needs one text row or native table')
        if refs:
            _require(len(refs) == len(set(refs)) and not consumed.intersection(refs) and
                     not table_refs.intersection(refs), 'Source tool label consumed elsewhere')
            consumed.update(refs)
            _require(proof.get('source_texts') == [texts[t]['text'] for t in refs] and
                     proof.get('text_prov') == [texts[t]['prov'] for t in refs], 'Stale source-only tool text')
        else:
            table = tables[row['table_ref']]
            _require(proof.get('table_prov') == table['prov'], 'Stale source tool table')
            _require(0 <= row['row'] < table['data']['num_rows'] and
                     0 <= row['col'] < table['data']['num_cols'], 'Source tool cell outside table')
        bounds = row['crop']
        width, height = row['source_image_size']
        _require(len(bounds) == 4 and all(type(value) is int for value in bounds) and
                 0 <= bounds[0] < bounds[2] <= width and 0 <= bounds[1] < bounds[3] <= height,
                 'Source tool crop outside original raster')


def _validate_text_layout(en, ru, layout, plan, page, source_sha256,
                          warning_layout, navigation_refs):
    duplicates = layout.get('table_text_duplicates', {})
    groups = layout.get('picture_text_groups', [])
    _require(isinstance(duplicates, dict) and isinstance(groups, list), 'Malformed text layouts')
    if not duplicates and not groups:
        return
    _hash(source_sha256)
    _require(layout.get('source_ids') == plan['source_ids'], 'Stale text-layout inputs')
    _require(not plan.get('blank') and not plan.get('divider'), 'Text layouts on protected page role')
    texts = {node['self_ref']: node for node in en['texts']}
    translated = {node['self_ref']: node for node in ru['texts']}
    pictures = {node['self_ref']: node for node in en['pictures']}
    nodes = {node['self_ref']: node for kind in ('texts', 'pictures', 'tables', 'groups')
             for node in en.get(kind, [])}
    forbidden = set(plan['footers']) | set(plan['image_text']) | set(navigation_refs)
    consumed_pictures = set()
    illustration_cells = set()
    pending = [table['self_ref'] for table in en['tables']]
    for table in en['tables']:
        pending.extend(_nested_refs(table.get('data', {})))
        pending.extend(_nested_refs(table.get('captions', [])))
    for mapping in (layout, warning_layout):
        warnings = mapping.get('warning_groups', {})
        pending.extend(warnings)
        pending.extend(ref for refs in warnings.values() for ref in refs)
        for refs in mapping.get('tool_rows', {}).values():
            pending.extend([refs] if isinstance(refs, str) else refs)
        for row in mapping.get('source_tool_rows', []):
            pending.extend(row.get('text_refs', []))
        for block in mapping.get('special_tool_blocks', {}).values():
            pending.extend(ref for refs in block['rows'] for ref in refs)
        for key in ('native_table_layouts', 'native_table_nonblank_images'):
            for entry in mapping.get(key, []):
                picture = entry['picture_ref']
                consumed_pictures.add(picture)
                if (entry.get('kind') == 'source_verified_illustration_cell'
                        and picture not in mapping.get('tool_image_parts', {})):
                    illustration_cells.add(picture)
        for entry in mapping.get('appended_image_columns', []):
            consumed_pictures.update(picture['picture_ref'] for picture in entry['pictures'])
    visited = set()
    while pending:
        ref = pending.pop()
        if ref in visited:
            continue
        visited.add(ref)
        forbidden.add(ref)
        pending.extend(_nested_refs(nodes.get(ref, {}).get('children', [])))

    def authority(proof):
        _require(isinstance(proof, dict), 'Missing text-layout proof')
        _visual(proof, plan)
        _require(bool(proof.get('reviewer')), 'Text layout lacks source reviewer')
        _require(proof.get('source_ids') == plan['source_ids'] and
                 proof.get('source_pdf_sha256') == source_sha256, 'Stale text-layout authority')

    consumed = set()

    def leaf(ref):
        _require(isinstance(ref, str) and re.fullmatch(r'#/texts/(?:0|[1-9][0-9]*)', ref),
                 'Text layout needs a native text reference')
        _require(ref not in forbidden and ref not in consumed, 'Text layout overlaps protected or consumed field')
        node, target = texts[ref], translated[ref]
        _require(node['label'] in ('text', 'list_item', 'caption') and not node.get('children') and
                 target['label'] == node['label'] and not target.get('children'),
                 'Text layout requires an unprotected native leaf')
        _require(target.get('prov') == node['prov'], 'Changed translated text provenance')
        _box(node, en, page)
        _require(isinstance(node['text'], str) and node['text'].strip() and
                 isinstance(target['text'], str) and target['text'].strip(), 'Empty text-layout leaf')
        consumed.add(ref)
        return node, target

    consumed_cells = set()
    for ref, proof in duplicates.items():
        authority(proof)
        node, target = leaf(ref)
        _require(proof.get('source_text') == node['text'] and
                 proof.get('translated_text') == target['text'] and
                 proof.get('text_prov') == node['prov'], 'Stale duplicate text evidence')
        pointers = proof['cell_pointers']
        _require(isinstance(pointers, list) and bool(pointers) and
                 all(isinstance(pointer, str) for pointer in pointers) and
                 len(pointers) == len(set(pointers)) and not consumed_cells.intersection(pointers),
                 'Empty or multiply consumed duplicate cells')
        _require(not any('#' + pointer.removesuffix('/text') in plan['image_text'] for pointer in pointers),
                 'Duplicate table target is omitted from the PDF')
        source_cells, translated_cells, addresses = [], [], []
        for pointer in pointers:
            match = re.fullmatch(r'/tables/(0|[1-9][0-9]*)/data/table_cells/(0|[1-9][0-9]*)/text', pointer)
            _require(match is not None, 'Duplicate target is not a native cell pointer')
            table_index, cell_index = map(int, match.groups())
            table, ru_table = en['tables'][table_index], ru['tables'][table_index]
            _require(table['self_ref'] == ru_table['self_ref'] == f'#/tables/{table_index}' and
                     table['prov'] == ru_table['prov'], 'Changed duplicate table identity')
            _box(table, en, page)
            cell = table['data']['table_cells'][cell_index]
            ru_cell = ru_table['data']['table_cells'][cell_index]
            for key in ('bbox', 'start_row_offset_idx', 'end_row_offset_idx',
                        'start_col_offset_idx', 'end_col_offset_idx', 'row_span', 'col_span'):
                _require(cell[key] == ru_cell[key], 'Changed translated duplicate cell geometry')
            _box({'prov': [{'page_no': page, 'bbox': cell['bbox']}]}, en, page)
            addresses.append((table_index, cell['start_row_offset_idx'], cell['end_row_offset_idx'],
                              cell['start_col_offset_idx'], cell['end_col_offset_idx']))
            source_cells.append(cell)
            translated_cells.append(ru_cell)
        _require(all(address[:3] == addresses[0][:3] for address in addresses) and
                 all(left[4] <= right[3] for left, right in zip(addresses, addresses[1:])),
                 'Duplicate cells must follow one original table row')
        _require(proof.get('cell_source_texts') == [cell['text'] for cell in source_cells] and
                 proof.get('cell_translated_texts') == [cell['text'] for cell in translated_cells] and
                 proof.get('cell_bboxes') == [cell['bbox'] for cell in source_cells],
                 'Stale duplicate cell evidence')
        for original, cells in ((node['text'], source_cells), (target['text'], translated_cells)):
            _require(' '.join(original.split()) == ' '.join(' '.join(cell['text'] for cell in cells).split()),
                     'Incomplete or reordered duplicate text')
        consumed_cells.update(pointers)

    grouped_pictures = set()
    for group in groups:
        _require(isinstance(group, dict) and group.get('position') in ('before', 'after'),
                 'Invalid picture-text group position')
        ref = group['picture_ref']
        in_illustration_cell = ref in illustration_cells and group['position'] == 'after'
        _require((ref not in consumed_pictures or in_illustration_cell)
                 and ref not in grouped_pictures and ref not in forbidden,
                 'Picture-text group overlaps another layout')
        picture = pictures[ref]
        _box(picture, en, page)
        proof = group['evidence']
        authority(proof)
        _require(proof.get('picture_prov') == picture['prov'], 'Stale grouped picture provenance')
        refs = group['text_refs']
        _require(isinstance(refs, list) and bool(refs), 'Empty picture-text group')
        leaves = [leaf(text_ref)[0] for text_ref in refs]
        _require(proof.get('source_texts') == [node['text'] for node in leaves] and
                 proof.get('text_prov') == [node['prov'] for node in leaves], 'Stale picture-text group evidence')
        grouped_pictures.add(ref)
