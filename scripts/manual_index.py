"""Plan a translated alphabetical index without changing native documents.

Call only for explicitly selected index-entry pages, not for title/glossary
covers. The plan combines their entries into one sorted flow. ``page`` always
means original physical provenance, NEVER an index destination page number.
Emit all source anchors at the combined flow's start and associate each with
its entire output range; do not assign sorted entries to their former page
budgets. Native footer fields remain furniture, not index entries.

Entries, source_headings and furniture cover every native text field. Explicit
field_parts preserve whole merged fields while their reviewed entry fragments
are sorted separately. Record source_headings in the ledger but do not print them.
``groups`` contains generated display headings and half-open slices of ``entries``; these
headings are layout, not invented native fields. Preserve duplicate entries.
Render retained pictures without recursively re-emitting their text children.
Only explicitly reviewed heading pictures may be omitted; record their full
nodes in the image omission ledger. No filesystem, rendering or locale state
is used, and input documents are not mutated.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
import re
import unicodedata


LATIN_GROUP = 'A–Z'
NUMBER_GROUP = '0–9'
OTHER_GROUP = 'Прочее'
_SOURCE_HEADING = re.compile(r'[A-Z]')


def _sort_text(text: str) -> str:
    """Normalize only the comparison key, never the displayed entry."""
    normalized = unicodedata.normalize('NFC', text).casefold().replace('ё', 'е')
    start = next((i for i, char in enumerate(normalized) if char.isalnum()), len(normalized))
    return normalized[start:]


def index_group(text: str) -> str:
    """Russian initial (Ё with Е), then explicit Latin/digit/other groups."""
    first = _sort_text(text)[:1]
    if first and 'а' <= first <= 'я':
        return first.upper()
    if first and 'a' <= first <= 'z':
        return LATIN_GROUP
    if first and first.isdecimal():
        return NUMBER_GROUP
    return OTHER_GROUP


def russian_index_key(text: str) -> tuple[int, str]:
    """Locale-independent order: Russian, Latin identifiers, numbers, others.

    Alphabetize the complete title as supplied, including a leading identifier
    such as LH; never reorder its words to guess a preferred Russian keyword.
    Equal keys deliberately stay equal so sorting retains source occurrence
    order (including identical strings and Е/Ё spelling variants).
    """
    group = index_group(text)
    category = {LATIN_GROUP: 1, NUMBER_GROUP: 2, OTHER_GROUP: 3}.get(group, 0)
    return category, _sort_text(text)


def _paired_nodes(en: dict, ru: dict, kind: str, page: int):
    english, russian = en.get(kind, []), ru.get(kind, [])
    if len(english) != len(russian):
        raise ValueError(f'Index page {page}: EN/RU {kind} count differs')
    for number, (source, translated) in enumerate(zip(english, russian)):
        ref = f'#/{kind}/{number}'
        if source.get('self_ref') != ref or translated.get('self_ref') != ref:
            raise ValueError(f'Index page {page}: inconsistent native reference {ref}')
        if source.get('prov', []) != translated.get('prov', []):
            raise ValueError(f'Index page {page}: EN/RU provenance differs at {ref}')
        for provenance in translated.get('prov', []):
            if provenance.get('page_no') != page:
                raise ValueError(f'Index page {page}: foreign provenance at {ref}')
        yield number, source, translated


def _split_entry(row: dict, definition: dict) -> list[dict]:
    """Split only explicitly reviewed independent lines, preserving every character."""
    for key in ('text', 'source_text'):
        if definition.get(key) != row[key]:
            raise ValueError(f"Stale index entry parts: {row['page']} {row['pointer']}")
    parts = definition.get('parts')
    if not isinstance(parts, list) or len(parts) < 2:
        raise ValueError('Index entry parts require at least two reviewed lines')
    result = []
    previous = {'source_text': 0, 'text': 0}
    for number, part in enumerate(parts):
        fragment = deepcopy(row)
        fragment['part'] = number
        for key, span_key in (('source_text', 'source_span'), ('text', 'text_span')):
            span = part.get(span_key)
            if (not isinstance(span, list) or len(span) != 2
                    or any(type(value) is not int for value in span)):
                raise ValueError('Invalid index entry part span')
            start, stop = span
            text = row[key]
            if not previous[key] <= start < stop <= len(text):
                raise ValueError('Overlapping or out-of-range index entry part span')
            gap = text[previous[key]:start]
            if gap.strip() or (number and '\n' not in gap):
                raise ValueError('Index entry parts omit content or split a single line')
            fragment[key] = text[start:stop]
            if not fragment[key].strip():
                raise ValueError('Empty index entry part')
            fragment[span_key] = list(span)
            previous[key] = stop
        fragment['group'] = index_group(fragment['text'])
        result.append(fragment)
    if any(row[key][stop:].strip() for key, stop in previous.items()):
        raise ValueError('Index entry parts omit trailing content')
    return result


def build_index_plan(
    en_pages: Mapping[int, dict],
    ru_pages: Mapping[int, dict],
    *,
    heading_picture_refs: Iterable[tuple[int, str]] = (),
    entry_parts: Iterable[dict] = (),
) -> dict:
    """Return a JSON-serializable plan for selected EN/RU native page pairs.

    Each text row retains ``page``, JSON ``pointer``, native ``ref``, exact RU
    ``text``, ``source_text``, ``label`` and all ``prov`` records. Entries add
    ``group``. Source Latin single-letter headings are recognized from EN text
    or section_header nodes only, regardless of RU spelling or OCR order.
    Furniture is classified from the EN page_header/page_footer label.

    ``heading_picture_refs`` is an explicit reviewed allowlist of (page, ref).
    The planner additionally requires each omitted picture to have exactly one
    child which is a suppressed source heading, and no captions, footnotes or
    references. A tiny picture alone is never evidence for deletion. Retained
    and omitted pictures carry ``page``, ``ref`` and the complete native ``node``.

    Tables are rejected rather than flattened or silently lost: their row and
    page-reference semantics need an explicit adapter. Page keys must be positive
    integer physical page numbers; EN/RU pointers and provenance must agree.
    Explicit ``entry_parts`` may separate independently reviewed original entries
    merged into one native field. Exact EN/RU strings and disjoint line spans
    are required; native fields remain unchanged and ``field_parts`` retains
    their full text alongside the separately sorted fragments.
    """
    if not en_pages or set(en_pages) != set(ru_pages):
        raise ValueError('Select the same nonempty set of EN/RU index pages')
    if any(type(page) is not int or page < 1 for page in en_pages):
        raise ValueError('Index page keys must be positive physical page integers')
    requested_omissions = list(heading_picture_refs)
    omissions = set(requested_omissions)
    if len(omissions) != len(requested_omissions):
        raise ValueError('Duplicate heading picture omission')
    plan = {
        'source_pages': sorted(en_pages),
        'entries': [], 'source_headings': [], 'furniture': [],
        'groups': [], 'pictures': [], 'omitted_pictures': [],
    }
    found_omissions = set()
    splits = {}
    for definition in entry_parts:
        key = (definition.get('page'), definition.get('pointer'))
        if type(key[0]) is not int or key[0] not in en_pages or not isinstance(key[1], str):
            raise ValueError('Invalid index entry parts selector')
        if key in splits:
            raise ValueError('Duplicate index entry parts selector')
        splits[key] = definition
    found_splits = set()
    if splits:
        plan['field_parts'] = []
    for page in plan['source_pages']:
        en, ru = en_pages[page], ru_pages[page]
        if en.get('tables') or ru.get('tables'):
            raise ValueError(f'Index page {page}: tables require an explicit index adapter')
        heading_refs = set()
        for number, source, translated in _paired_nodes(en, ru, 'texts', page):
            text, source_text = translated['text'], source['text']
            if not isinstance(text, str) or not isinstance(source_text, str):
                raise ValueError(f'Index page {page}: non-string text at /texts/{number}')
            row = {
                'page': page, 'pointer': f'/texts/{number}/text',
                'ref': translated['self_ref'], 'text': text,
                'source_text': source_text, 'label': translated.get('label'),
                'prov': deepcopy(translated.get('prov', [])),
            }
            if source.get('label') in ('page_footer', 'page_header'):
                plan['furniture'].append(row)
            elif (source.get('label') in ('text', 'section_header')
                  and _SOURCE_HEADING.fullmatch(source_text.strip())):
                heading_refs.add(row['ref'])
                row['reason'] = 'Source Latin alphabetical heading replaced by Russian grouping'
                plan['source_headings'].append(row)
            else:
                key = (page, row['pointer'])
                if key in splits:
                    fragments = _split_entry(row, splits[key])
                    found_splits.add(key)
                    plan['field_parts'].append({
                        'page': page, 'pointer': row['pointer'], 'text': text,
                        'source_text': source_text,
                        'parts': [{key: fragment[key] for key in
                                   ('part', 'text', 'source_text', 'source_span', 'text_span')}
                                  for fragment in fragments],
                    })
                    plan['entries'].extend(fragments)
                else:
                    row['group'] = index_group(text)
                    plan['entries'].append(row)
        for _, source, translated in _paired_nodes(en, ru, 'pictures', page):
            ref = translated['self_ref']
            picture = {'page': page, 'ref': ref, 'node': deepcopy(translated)}
            if (page, ref) in omissions:
                for node in (source, translated):
                    children = node.get('children', [])
                    if (len(children) != 1
                            or children[0].get('$ref') not in heading_refs
                            or any(node.get(key) for key in ('captions', 'footnotes', 'references'))):
                        raise ValueError(f'Index page {page}: {ref} is not a heading-only picture')
                picture['reason'] = 'Explicitly reviewed source Latin heading glyph crop'
                plan['omitted_pictures'].append(picture)
                found_omissions.add((page, ref))
            else:
                plan['pictures'].append(picture)
    if omissions != found_omissions:
        raise ValueError(f'Unknown heading picture omissions: {sorted(omissions - found_omissions)}')
    if found_splits != set(splits):
        raise ValueError(f'Unknown or non-entry index parts: {sorted(set(splits) - found_splits)}')
    plan['entries'].sort(key=lambda entry: russian_index_key(entry['text']))
    for position, entry in enumerate(plan['entries']):
        if not plan['groups'] or plan['groups'][-1]['group'] != entry['group']:
            plan['groups'].append({'group': entry['group'], 'start': position, 'stop': position + 1})
        else:
            plan['groups'][-1]['stop'] = position + 1
    return plan
