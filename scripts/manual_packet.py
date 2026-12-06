"""Read-only native page packets and strict expansion into canonical patches."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from PIL import Image
from docling_core.types.doc import DoclingDocument
from scripts.docling_manual import atomic_json, parse_pages, sha256
from scripts.manual_context import manifest_page_count
from scripts.manual_images import source_raster_name
from scripts.manual_presentation import page_size, top_box
from scripts.manual_review import _findings, _hash, _identity, _pointers, _relative, _text, review_errors
from scripts.manual_review_context import CURRENT_FORMAT, ReviewContext
from scripts.manual_translation import (
    _ADMONITION_MAP, _BLANK_PLACEHOLDER, _FIG_REF, _NUMBER, _admonition_pattern,
    _gate, _protected_matches, _validate_patch, fields, load_json, validate_translation,
)
from scripts.yandex_translate import translate_texts


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def materials(run, directory, entry, manifest, required):
    shown, revision = {}, {}

    def add(key, path, mandatory=False, expected=None):
        digest = sha256(path) if path is not None and path.is_file() else None
        require(not mandatory or digest is not None, f'Missing {key}: {path}')
        require(digest is None or expected is None or digest == expected, f'Stale {key}: {path}')
        shown[key] = str(path) if digest is not None else None
        revision[key] = digest

    for key, filename in [('en', 'en.json'), ('extraction_review', 'review.md'),
                          ('corrections', 'corrections.md')]:
        add(key, _relative(run, (directory / filename).relative_to(run).as_posix()),
            required or key != 'corrections')
    attempt = entry.get('raw_attempt')
    raster = (directory / source_raster_name(manifest)).relative_to(run).as_posix()
    add('source_raster', _relative(run, raster), required, entry.get('files', {}).get(raster))
    require(not required or attempt, 'Missing selected extraction attempt')
    crops = []
    native = load_json(directory / 'en.json')
    objects = {kind: native.get(kind, []) for kind in ('pictures', 'tables')}
    image_objects = {}
    for kind, nodes in objects.items():
        for node in nodes:
            uri = (node.get('image') or {}).get('uri')
            if isinstance(uri, str) and not uri.startswith('data:'):
                path = os.path.normpath(directory / uri)
                image_objects.setdefault((kind, path), []).append(node)
    if attempt:
        result = _relative(run, f'{attempt}/result.json')
        require(result.parent.parent == directory / 'raw', 'Selected attempt belongs to another page')
        add('conversion_log', _relative(run, f'{attempt}/conversion.log'),
            expected=entry.get('files', {}).get(f'{attempt}/conversion.log'))
        add('attempt_report', result, required, entry.get('files', {}).get(f'{attempt}/result.json'))
        if shown['attempt_report']:
            record = load_json(result)
            require(record.get('page_no') == entry['page_no'] and
                    record.get('source_sha256') == manifest['source_sha256'],
                    f'Attempt identity mismatch: {result}')
            for index, asset in enumerate(record.get('assets', [])):
                if asset['kind'] not in {'picture_crop', 'picture_embedded_bitmap', 'table_crop'}:
                    continue
                path = _relative(run, asset['path']) if asset['path'] else None
                require(path is None or path.is_relative_to(result.parent), f'Crop escapes selected attempt: {path}')
                key = f'crop-{index}'
                add(key, path, expected=asset.get('sha256'))
                kind = 'tables' if asset['kind'] == 'table_crop' else 'pictures'
                candidates = image_objects.get((kind, str(path)), []) if path is not None else []
                provenance = asset.get('provenance')
                if provenance:
                    candidates = [node for node in candidates if node.get('prov') == provenance]
                    if not candidates:
                        candidates = [node for node in objects[kind] if node.get('prov') == provenance]
                reference = candidates[0]['self_ref'] if len(candidates) == 1 else None
                binding = {'object': reference}
                if reference != asset.get('self_ref'):
                    binding['raw_object'] = asset.get('self_ref')
                if reference is None:
                    binding['object_unavailable'] = 'No unique current EN object for this raw asset'
                crops.append({'path': shown.pop(key), 'kind': asset['kind'], **binding,
                              **({'unavailable': asset.get('reason') or 'Missing crop'} if revision[key] is None else {})})
    shown['crops'] = crops
    return shown, revision


def projection(document, items, ids, blocked, ru=None, draft=None):
    payload = document.export_to_dict()
    nodes = {node['self_ref']: node for value in payload.values() if isinstance(value, list)
             for node in value if isinstance(node, dict) and 'self_ref' in node}
    roots = [payload[key] for key in ('body', 'furniture')]
    nodes.update((root['self_ref'], root) for root in roots)
    refs = {ref: ids.get(f'{ref[1:]}/text', ref[2:]) for ref in nodes}
    visited, emitted, objects = set(), set(), []

    def ref(value):
        if value is None:
            return None
        native = value['$ref']
        return refs.get(native, native)

    def field(pointer):
        emitted.add(pointer)
        item = {'id': ids[pointer], 'en': items[pointer]['source']}
        if ru is not None:
            item['ru'] = ru[pointer]['source']
        if pointer in blocked:
            item['blocked'] = blocked[pointer]
        if draft is not None:
            if pointer in draft['translated']:
                item['draft'] = draft['translated'][pointer]
            elif pointer in draft['unchanged'] and items[pointer]['source']:
                item['draft_unchanged'] = draft['unchanged'][pointer]
        return item

    def visit(native):
        if native in visited or native not in nodes:
            return
        visited.add(native)
        node = nodes[native]
        pointer = f'{native[1:]}/text'
        row = field(pointer) if pointer in ids else {'object': refs[native]}
        for key in ('label', 'content_layer', 'level', 'name', 'enumerated', 'marker'):
            if key in node:
                row[key] = node[key]
        if node.get('parent'):
            row['parent'] = ref(node['parent'])
        for key in ('children', 'captions', 'footnotes', 'references'):
            if node.get(key):
                row[key] = [ref(value) for value in node[key]]
        if native.startswith('#/tables/'):
            data = node['data']
            row['size'] = [data['num_rows'], data['num_cols']]
            row['cells'] = []
            for index, cell in enumerate(data['table_cells']):
                item = field(f'{native[1:]}/data/table_cells/{index}/text')
                item['row'] = [cell['start_row_offset_idx'], cell['end_row_offset_idx']]
                item['col'] = [cell['start_col_offset_idx'], cell['end_col_offset_idx']]
                for key in ('row_header', 'column_header', 'row_section'):
                    if cell.get(key):
                        item[key] = True
                if cell.get('ref'):
                    item['ref'] = ref(cell['ref'])
                row['cells'].append(item)
        objects.append(row)
        for child in node.get('children', []):
            visit(child['$ref'])

    for root in roots:
        visit(root['self_ref'])
    for pointer, item in items.items():
        if pointer not in emitted:
            visit(item['self_ref'])
    require(emitted == set(items), 'Projection did not cover native inventory')
    return objects


def page_data(run, page, manifest, role, draft=False):
    directory, entry, digest, document, items, rules = _gate(run, page)
    blocked = entry.get('source_blocked_pointers', {})
    paths = {key: _relative(run, f'pages/page-{page:04d}/{key}.json')
             for key in ('translation', 'coverage', 'ru')}
    coverage = load_json(paths['coverage'])
    patch = load_json(paths['translation'])
    require(coverage.get('page_no') == page and coverage.get('en_sha256') == digest and
            coverage.get('translation_rules_sha256') == rules and
            {p: {k: v for k, v in m.items() if k not in {'state', 'reason', 'en_sha256'}}
             for p, m in coverage['fields'].items()} == items,
            'Run inventory for current reviewed EN before show')
    require(patch.get('en_sha256') == digest and patch.get('translation_rules_sha256') == rules and
            patch.get('blocked') == blocked, 'Stale patch or source blockers')
    actual_ru = None
    revision = {'en_sha256': digest, 'translation_rules_sha256': rules,
                'translation_sha256': sha256(paths['translation']),
                'coverage_sha256': sha256(paths['coverage'])}
    shown, evidence = materials(run, directory, entry, manifest, role == 'review')
    if role == 'review' or draft:
        allowed = {f'{p}: blocked: {reason}' for p, reason in blocked.items()}
        errors = [error for error in validate_translation(run, page) if error not in allowed]
        require(not errors, '; '.join(errors))
        revision['ru_sha256'] = sha256(paths['ru'])
        shown['ru'] = str(paths['ru'])
        if role == 'review':
            actual_ru = fields(load_json(paths['ru']))
    ids = {pointer: index for index, pointer in enumerate(items, 1)}
    visible = {'page': page, 'materials': shown,
               'objects': projection(document, items, ids, blocked, actual_ru, patch if draft else None)}
    return visible, {'ids': ids, 'items': items, 'blocked': blocked, 'ru': actual_ru,
                     'revision': revision, 'evidence': evidence, 'document': document,
                     'patch': patch, 'entry': entry}


def reuse_keys(payload):
    texts = {node['self_ref']: node for node in payload['texts']}
    groups = {node['self_ref']: node for node in payload['groups'] if node['label'] == 'section'}
    excluded = {ref['$ref'] for key in ('tables', 'pictures') for node in payload[key]
                for link in ('captions', 'footnotes', 'references') for ref in node.get(link, [])}
    excluded.update(cell['ref']['$ref'] for table in payload['tables']
                    for cell in table['data']['table_cells'] if cell.get('ref'))
    height = page_size(payload)['height']
    result = {}

    def visit(parent, parent_role, headings, ancestors):
        headings = headings.copy()
        for child in parent.get('children', []):
            ref = child['$ref']
            if ref in ancestors or ref in excluded:
                continue
            node = texts.get(ref) or groups.get(ref)
            if node is None or node.get('parent', {}).get('$ref') != parent['self_ref']:
                continue
            label = node['label']
            if label == 'section':
                visit(node, (*parent_role, label), headings, ancestors | {ref})
                continue
            text, layer = node['text'], node['content_layer']
            pointer = f'{ref[1:]}/text'
            if label == 'page_footer' and text.strip():
                box = top_box(node, payload)
                if box is not None and height * .75 <= box[1] < box[3] <= height and box[0] < box[2]:
                    result[pointer] = (text, label, layer, parent_role)
            elif label == 'section_header':
                level = node['level']
                headings = {depth: title for depth, title in headings.items() if depth < level}
                # Require the entire native level chain: a continuation page
                # lacking its semantic ancestors is not evidence of a match.
                if (parent_role[0] == 'body' and level > 1 and
                        sorted(headings) == list(range(1, level)) and all(headings.values()) and text.strip()):
                    result[pointer] = (text, label, layer, parent_role, level, tuple(sorted(headings.items())))
                headings[level] = text if text.strip() else None

    for root in ('body', 'furniture'):
        visit(payload[root], (root,), {}, {payload[root]['self_ref']})
    return result


def attach_reuse(run, manifest, donors, visible_pages, states):
    matches, revisions, candidates = {}, {}, {}
    for page in donors:
        try:
            entry = manifest['pages'][str(page)]
            errors = review_errors(run, manifest, entry)
            require(entry['translation_review_method'] == 'independent' and not errors,
                    '; '.join(errors) or 'Donor review is not independent')
            report = load_json(_relative(run, entry['translation_review_path']))
            document = load_json(_relative(run, f'pages/page-{page:04d}/en.json'))
            ru = fields(load_json(_relative(run, f'pages/page-{page:04d}/ru.json')))
            patch = load_json(_relative(run, f'pages/page-{page:04d}/translation.json'))
            unresolved = {f['pointer'] for f in report['findings'] if f['status'] != 'resolved'}
            revisions[page] = {**{k: report[k] for k in ('en_sha256', 'ru_sha256', 'translation_sha256',
                                                        'coverage_sha256', 'translation_rules_sha256')},
                               'review_sha256': entry['translation_review_sha256']}
            keys = reuse_keys(document)
            for number, pointer in enumerate(ru, 1):
                if pointer in keys and pointer in patch['translated'] and pointer not in unresolved:
                    text = ru[pointer]['source']
                    if text.strip():
                        matches.setdefault(keys[pointer], {}).setdefault(text, (page, number))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f'Donor page {page}: {exc}') from exc

    for visible in visible_pages:
        state = states[visible['page']]
        state['reuse'] = {}
        for pointer, key in reuse_keys(state['document'].export_to_dict()).items():
            options = matches.get(key, {})
            if pointer in state['blocked'] or len(options) != 1:
                continue
            text, (page, number) = next(iter(options.items()))
            candidate = candidates.setdefault((page, number), {'donor': [page, number], 'ru': text})
            state['reuse'][state['ids'][pointer]] = candidate
        if state['reuse']:
            visible['reuse'] = {number: candidate['donor'] for number, candidate in state['reuse'].items()}
    return list(candidates.values()), revisions


def eligible_donors(run: Path, manifest: dict, targets: list[int]) -> list[int]:
    target_set = set(targets)
    rules_hash = manifest.get('translation_rules_sha256')
    donors = []
    for page in sorted(manifest.get('target_pages', [])):
        if page in target_set:
            continue
        entry = manifest.get('pages', {}).get(str(page), {})
        if (
            entry.get('translation_status') == 'verified'
            and entry.get('translation_review') == 'verified'
            and entry.get('translation_review_method') == 'independent'
            and entry.get('translation_rules_sha256', rules_hash) == rules_hash
            and review_errors(run, manifest, entry) == []
        ):
            donors.append(page)
    return donors


def _review_inputs(run, manifest, views, states, *, context_format=CURRENT_FORMAT):
    """Read the checked snapshot and image headers once per operation."""
    path = _relative(run, manifest['translation_rules_snapshot'])
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == manifest['translation_rules_sha256'],
            'Translation rules snapshot hash mismatch')
    context = ReviewContext(data.decode('utf-8'), format=context_format)
    images, dimensions = {}, {}
    for view in views:
        shown = view['materials']
        evidence = states[view['page']]['evidence']
        paths = [(shown['source_raster'], evidence['source_raster'])]
        paths.extend((crop['path'], digest) for crop, digest in zip(
            shown['crops'], (value for key, value in evidence.items() if key.startswith('crop-'))))
        for filename, digest in paths:
            if filename is None or filename in images:
                continue
            if digest not in dimensions:
                try:
                    with Image.open(filename) as image:
                        size = image.size
                except (OSError, ValueError) as exc:
                    raise ValueError(f'Invalid review image header: {filename}: {exc}') from exc
                require(size[0] > 0 and size[1] > 0, f'Invalid review image size: {filename}')
                dimensions[digest] = size
            images[filename] = (digest, *dimensions[digest])
    return context, images


def _finalize_review(packet, manifest, states, context, image_info):
    """Build a fresh review projection; cached views/native documents stay untouched."""
    images, identifiers = [], {}

    def image_id(path):
        if path is None:
            return None
        digest, width, height = image_info[path]
        if digest not in identifiers:
            identifier = f'image-{len(images) + 1}'
            identifiers[digest] = identifier
            images.append({'id': identifier, 'path': path, 'sha256': digest,
                           'width': width, 'height': height})
        return identifiers[digest]

    result = {'header': {**packet['header'], 'version': 2,
                         'rules_sha256': manifest['translation_rules_sha256']},
              'pages': [], 'context_pages': [], 'images': images}
    pairs = []
    selected_states = {}
    for group in ('pages', 'context_pages'):
        for view in packet[group]:
            page = view['page']
            state = states[page]
            selected_states[page] = state
            pairs.extend((item['source'], state['ru'][pointer]['source'])
                         for pointer, item in state['items'].items())
            shown = view['materials']
            material = {
                'source_raster': image_id(shown['source_raster']),
                'crops': [{key: value for key, value in crop.items() if key != 'path'}
                          | {'image': image_id(crop['path'])} for crop in shown['crops']],
                'on_demand': {key: value for key, value in shown.items()
                              if key not in {'source_raster', 'crops'}},
            }
            result[group].append({**view, 'materials': material})
    result['header']['review_context'] = context.select(pairs)
    result['header']['packet_id'] = review_packet_id(result, manifest['source_sha256'], selected_states)
    return result


def review_packet_id(view, source_sha256, states):
    header = {key: value for key, value in view['header'].items() if key != 'packet_id'}
    return hashlib.sha256(encoded([
        {**view, 'header': header}, source_sha256, {},
        {page: {key: state[key] for key in ('ids', 'revision', 'blocked', 'evidence')}
         for page, state in states.items()},
    ])).hexdigest()


def _build_packet(args, role):
    run = Path(args.run).resolve()
    manifest = load_json(run / 'manifest.json')
    count = manifest_page_count(manifest)
    targets = parse_pages(args.pages, count)
    neighbors = parse_pages(args.context_pages, count) if args.context_pages is not None else []
    reuse_all = getattr(args, 'reuse_all', False)
    require(not (reuse_all and args.reuse_pages is not None), '--reuse-all cannot be combined with --reuse-pages')
    require(not reuse_all or role == 'translate', '--reuse-all is translate-only')
    if reuse_all:
        donors = eligible_donors(run, manifest, targets)
    else:
        donors = parse_pages(args.reuse_pages, count) if args.reuse_pages is not None else []
    require(not donors or role == 'translate', '--reuse-pages is translate-only')
    require(not set(targets).intersection(neighbors), 'Context pages cannot be targets')
    context = {key: getattr(args, key) for key in ('model', 'edition', 'market', 'section')}
    require(_hash(manifest.get('source_sha256')), 'Missing source SHA-256')
    header = {'version': 1, 'role': role, 'job_context': context,
              'rules': str(_relative(run, manifest['translation_rules_snapshot']))}
    if role == 'review':
        require(not args.draft, '--draft is translate-only')
        header['review'] = review_identity(args)
    packet = {'header': header, 'pages': [], 'context_pages': []}
    states = {}
    for page, group in [(p, 'pages') for p in targets] + [(p, 'context_pages') for p in neighbors]:
        try:
            visible, states[page] = page_data(run, page, manifest, role, args.draft and group == 'pages')
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f'Page {page}: {exc}') from exc
        packet[group].append(visible)
    donor_revisions = {}
    if donors:
        packet['reuse_candidates'], donor_revisions = attach_reuse(run, manifest, donors, packet['pages'], states)
    if role == 'review':
        review_context, images = _review_inputs(
            run, manifest, packet['pages'] + packet['context_pages'], states,
            context_format=getattr(args, 'context_format', CURRENT_FORMAT))
        packet = _finalize_review(packet, manifest, states, review_context, images)
        return run, packet, states
    header['packet_id'] = hashlib.sha256(encoded([
        packet, manifest['source_sha256'], donor_revisions,
        {page: {key: state[key] for key in ('ids', 'revision', 'blocked', 'evidence')}
         for page, state in states.items()},
    ])).hexdigest()
    return run, packet, states


def build(args, role):
    run, packet, states = _build_packet(args, role)
    return run, packet, {view['page']: states[view['page']] for view in packet['pages']}


def schema(value, keys):
    keys = set(keys)
    require(isinstance(value, dict) and set(value) == set(keys), f'Expected object with keys {sorted(keys)}')


def review_identity(args):
    result = {key: getattr(args, key) for key in ('translator_id', 'reviewer_id', 'method')}
    translator, reviewer, method = result.values()
    require(_text(translator) and _text(reviewer), 'Review requires two explicit identities')
    require(method in ('self', 'independent'), 'Review requires an explicit method')
    require((_identity(translator) == _identity(reviewer)) == (method == 'self'),
            'Review identities do not match method')
    return result


def review_pass(value, pointers, inventory, direction):
    require(isinstance(value, list), f'{direction}: expected explicit ID list')
    expanded = []
    seen = set()
    for item in value:
        first, last = item if isinstance(item, list) and len(item) == 2 else (item, item)
        require(type(first) is int and type(last) is int and 1 <= first <= last <= len(pointers),
                f'{direction}: invalid ID or range: {item!r}')
        for number in range(first, last + 1):
            require(number not in seen, f'{direction}: repeated ID: {number}')
            seen.add(number)
            expanded.append(pointers[number])
    errors = _pointers(expanded, inventory, direction)
    require(not errors, '; '.join(errors))
    return expanded


def report_from_reply(reply, page, state, identity):
    schema(reply, ('en_to_ru', 'ru_to_en', 'findings'))
    pointers = by_id(state)
    en, ru = state['items'], state['ru']
    forward = review_pass(reply['en_to_ru'], pointers, en, 'en_to_ru')
    reverse = review_pass(reply['ru_to_en'], pointers, ru, 'ru_to_en')
    require(isinstance(reply['findings'], list), 'Expected findings list')
    findings = []
    for item in reply['findings']:
        schema(item, ('id', 'field', 'severity', 'status', 'explanation', 'resolution'))
        number = item['field']
        require(type(number) is int and number in pointers, 'Unknown finding field')
        pointer = pointers[number]
        findings.append({**{key: value for key, value in item.items() if key != 'field'},
                         'pointer': pointer, 'en_text': en[pointer]['source'],
                         'ru_text': ru[pointer]['source']})
    errors, counts, _ = _findings(findings, en, ru)
    require(not errors, '; '.join(errors))
    report = {'kind': 'native-translation-review', 'schema_version': 1, 'page_no': page,
              **state['revision'], **identity, 'en_to_ru': forward, 'ru_to_en': reverse,
              'findings': findings}
    binding = {'translator_id': identity['translator_id'], 'reviewer_id': identity['reviewer_id'],
               'translation_review_method': identity['method'], 'reviewed_en_sha256': report['en_sha256'],
               'reviewed_ru_sha256': report['ru_sha256'], **counts}
    return report, binding


def publish_reports(run, path, responses, states, identity, *, finish=None):
    files, bindings = {}, {}
    for page, state in states.items():
        relative = f'page-{page:04d}/translation-review.json'
        files[relative], bindings[page] = report_from_reply(responses[str(page)], page, state, identity)
        bindings[page]['translation_review_path'] = (path / relative).relative_to(run).as_posix()

    def complete(tree):
        for page, binding in bindings.items():
            binding['translation_review_sha256'] = sha256(tree / f'page-{page:04d}/translation-review.json')
        atomic_json(tree / 'bindings.json', bindings)
        if finish:
            finish(tree)

    publish(path, files, complete)


YANDEX_WIRE_FORMAT = 'literal-fragments-v1'
_LOCAL_CODE = re.compile(r'[A-Za-z]')
_PROSE_LITERALS = re.compile(
    r'(?<!\w)(?i:km|miles?|mph)(?!\w)(?:[ \t]*\([ \t]*[x×][ \t]*'
    rf'{_NUMBER.pattern}[ \t]*\))?'
    r'|(?<!\w)(?:[A-Z]{1,8}\d+[A-Z0-9]*(?:[-/][A-Za-z0-9]+)*'
    r'|OBD|DTC|HT|EOT|IAT|CPS|HEGO|MIL|MI|DOL|EOL|NACSII|ODO|SPL'
    r'|(?:ON|OFF)(?=[ \t]+(?i:position)))(?!\w)'
    r'|(?i:Royal Enfield|Shotgun 650)'
    r'|\((?:[A-Za-z]|[+−-](?:ve)?)\)'
    r'|(?<!\w)[ACILR](?=[ \t]+[-–][ \t]+(?:Adjust|Clean|Inspect|Lubricate|Replace)\b)'
    rf'|(?<!\w){_NUMBER.pattern}cc(?!\w)'
    r'|(?<!\w)[0-9]{1,2}W-[0-9]{2}(?!\w)'
    rf'|[+−-]?{_NUMBER.pattern}(?:[ \t]*[/–−±-][ \t]*{_NUMBER.pattern})*%?'
)
_Y_ADMONITIONS = tuple((re.compile(_admonition_pattern(en), re.I | re.M), en, ru)
                       for en, ru in _ADMONITION_MAP)


def yandex_journal_path(run, packet_id):
    return Path(run) / f'yandex-batches-{YANDEX_WIRE_FORMAT}' / packet_id


def _yandex_fragments(item):
    """Keep protected spans and boundary whitespace local; mark only prose for API."""
    source = item['source']
    stripped = source.strip()
    if stripped in {'ON', 'OFF'} or (
        _LOCAL_CODE.fullmatch(stripped)
        and (item['label'] == 'table_cell' or (item.get('parent') or {}).get('$ref', '').startswith('#/pictures/'))
    ):
        return [(source, False)]
    spans = [(m.start(), m.end(), m[0])
             for pattern in (_PROSE_LITERALS, _BLANK_PLACEHOLDER) for m in pattern.finditer(source)]
    spans.extend((m.start(), m.end(), m[0]) for m in _protected_matches(source))
    spans.extend((m.start(), m.end(), 'Рис.' + m[0][4:]) for m in _FIG_REF.finditer(source))
    for pattern, en, ru in _Y_ADMONITIONS:
        spans.extend((m.start(), m.end(), re.sub(en, ru, m[0], flags=re.I)) for m in pattern.finditer(source))
    groups = []
    for start, end, replacement in sorted(spans, key=lambda span: (span[0], -span[1])):
        if groups and start < groups[-1][1]:
            continue
        if groups and not source[groups[-1][1]:start].strip():
            left, right, previous = groups[-1]
            groups[-1] = (left, end, previous + source[right:start] + replacement)
        else:
            groups.append((start, end, replacement))
    fragments = []

    def prose(text):
        stripped = text.strip()
        if not any(c.isalpha() for c in stripped):
            fragments.append((text, False))
            return
        start = len(text) - len(text.lstrip())
        end = len(text.rstrip())
        fragments.extend(((text[:start], False), (stripped, True), (text[end:], False)))

    cursor = 0
    for start, end, replacement in groups:
        prose(source[cursor:start])
        fragments.append((replacement, False))
        cursor = end
    prose(source[cursor:])
    return fragments


def _yandex_inputs(packet, states):
    """Prepare local field assemblies and the exact ordered API fragments."""
    rules = Path(packet['header']['rules']).read_bytes()
    digest = hashlib.sha256(rules).hexdigest()
    require(all(state['revision']['translation_rules_sha256'] == digest for state in states.values()),
            'Translation rules snapshot changed before Yandex draft')
    pages = {}
    targets = []
    texts = []
    for page, state in states.items():
        reply = {'translated': {}, 'unchanged': {}, 'reuse': []}
        pages[str(page)] = reply
        for pointer, number in state['ids'].items():
            item = state['items'][pointer]
            source = item['source']
            if pointer in state['blocked'] or not source:
                continue
            if not source.strip():
                reply['unchanged'][str(number)] = 'Только пробельные символы'
                continue
            parts = []
            has_prose = False
            for text, send in _yandex_fragments(item):
                if send:
                    parts.append(len(texts))
                    texts.append(text)
                    has_prose = True
                else:
                    parts.append(text)
            if has_prose:
                targets.append((reply, str(number), parts))
            else:
                local = ''.join(parts)
                if local == source:
                    reply['unchanged'][str(number)] = 'Число, единица, код или знак по исходнику'
                else:
                    reply['translated'][str(number)] = local
    return pages, targets, texts, rules.decode('utf-8')


def yandex_wire_texts(view, states) -> list[str]:
    """Return exactly the draft's API fragments without API or journal I/O."""
    return _yandex_inputs(view, states)[2]


def _finish_yandex(packet, pages, targets, texts, rules, journal_dir):
    if texts:
        translations = (translate_texts(texts, rules, journal_dir=journal_dir)
                        if journal_dir is not None else translate_texts(texts, rules))
        require(len(translations) == len(texts), 'Yandex returned the wrong fragment count')
        for reply, key, parts in targets:
            # An echoed fragment is not evidence that the field should stay in English.
            reply['translated'][key] = ''.join(
                translations[part].strip() if isinstance(part, int) else part for part in parts)
    return {'packet_id': packet['header']['packet_id'], 'pages': pages}


def yandex_draft(packet, states, *, journal_dir: Path | None = None):
    """Translate prose fragments and assemble each field with its local literals."""
    return _finish_yandex(packet, *_yandex_inputs(packet, states), journal_dir)


def reply_pages(path, packet, states):
    reply = load_json(path)
    schema(reply, ('packet_id', 'pages'))
    require(reply['packet_id'] == packet['header']['packet_id'], 'Wrong role or stale packet_id')
    schema(reply['pages'], map(str, states))
    return reply['pages']


def by_id(state):
    return {number: pointer for pointer, number in state['ids'].items()}


def patch_from_reply(reply, state):
    schema(reply, ('translated', 'unchanged', 'reuse'))
    pointers = {str(number): pointer for number, pointer in by_id(state).items()}
    patch = {key: state['revision'][key] for key in ('en_sha256', 'translation_rules_sha256')}
    blocked = state['blocked']
    patch.update(translated={}, unchanged={}, blocked=blocked)
    seen = set()
    for group in ('translated', 'unchanged'):
        require(isinstance(reply[group], dict), f'{group} must be an object')
        for short, text in reply[group].items():
            require(short in pointers and short not in seen, f'Unknown or repeated ID: {short}')
            pointer = pointers[short]
            require(bool(state['items'][pointer]['source']) and (group != 'unchanged' or pointer not in blocked),
                    f'Invalid decision for ID: {short}')
            seen.add(short)
            patch[group][pointer] = text
    require(isinstance(reply['reuse'], list), 'reuse must be an ID list')
    offered = state.get('reuse', {})
    for number in reply['reuse']:
        require(type(number) is int and number in offered and str(number) not in seen,
                f'Unknown or repeated reuse ID: {number!r}')
        seen.add(str(number))
        patch['translated'][pointers[str(number)]] = offered[number]['ru']
    patch['unchanged'].update((p, 'исходно пустая') for p, item in state['items'].items()
                              if not item['source'] and p not in blocked)
    _validate_patch(patch, patch['en_sha256'], patch['translation_rules_sha256'], state['items'], blocked)
    return patch


def _postedit_input(path):
    """Keep lexical path safety checks ahead of absolute canonicalization."""
    path = Path(path)
    require('\x00' not in str(path) and '..' not in path.parts,
            f'Unsafe postedit input path: {path}')
    path = Path(os.path.abspath(path))
    require(not any(part.is_symlink() for part in (path, *path.parents)),
            f'Symlink in postedit input path: {path}')
    require(path.is_file(), f'Postedit input must be a regular file: {path}')
    return path


def _postedit_json(path):
    path = _postedit_input(path)
    data = path.read_bytes()
    return path, hashlib.sha256(data).hexdigest(), json.loads(data.decode('utf-8'))


def _postedit_draft_pairs(reply, state):
    """Validate draft structure without imposing final translation constraints."""
    schema(reply, ('translated', 'unchanged', 'reuse'))
    pointers = {str(number): pointer for number, pointer in by_id(state).items()}
    ru, seen = {}, set()
    for group in ('translated', 'unchanged'):
        require(isinstance(reply[group], dict), f'{group} must be an object')
        for short, text in reply[group].items():
            require(isinstance(short, str) and short in pointers and short not in seen,
                    f'Unknown or repeated ID: {short}')
            pointer = pointers[short]
            source = state['items'][pointer]['source']
            require(bool(source) and (group != 'unchanged' or pointer not in state['blocked']),
                    f'Invalid decision for ID: {short}')
            require(isinstance(text, str) and bool(text.strip()),
                    f'Invalid draft text for ID: {short}')
            text.encode('utf-8')
            seen.add(short)
            ru[pointer] = text if group == 'translated' else source
    require(isinstance(reply['reuse'], list), 'reuse must be an ID list')
    offered = state.get('reuse', {})
    for number in reply['reuse']:
        require(type(number) is int and number in offered and str(number) in pointers
                and str(number) not in seen, f'Unknown or repeated reuse ID: {number!r}')
        pointer = pointers[str(number)]
        require(bool(state['items'][pointer]['source']), f'Invalid decision for ID: {number}')
        seen.add(str(number))
        ru[pointer] = offered[number]['ru']
    require(all(str(number) in seen or pointer in state['blocked'] or not state['items'][pointer]['source']
                for pointer, number in state['ids'].items()), 'Incomplete draft decisions')
    return [(item['source'], ru.get(pointer, '')) for pointer, item in state['items'].items()]


def build_postedit_context(run: Path, packet: dict, states: dict, *,
                           draft_path: Path | None = None,
                           findings_path: Path | None = None,
                           selector: ReviewContext | None = None,
                           context_format: str = CURRENT_FORMAT) -> dict:
    require(draft_path is None or findings_path is None, 'Findings require current RU')
    run = Path(run).absolute()
    rules = _relative(run, Path(packet['header']['rules']).relative_to(run).as_posix())
    require(rules.is_file(), 'Missing translation rules snapshot')
    data = rules.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(all(state['revision']['translation_rules_sha256'] == digest for state in states.values()),
            'Translation rules snapshot hash mismatch')
    if selector is None:
        selector = ReviewContext(data.decode('utf-8'), format=context_format)
    else:
        require(selector.rules_sha256 == digest, 'Postedit context selector mismatch')
    targets = {view['page']: states[view['page']] for view in packet['pages']}
    inputs, pairs = {}, []
    if draft_path is not None:
        path, draft_digest, _ = _postedit_json(draft_path)
        responses = reply_pages(path, packet, targets)
        require(sha256(path) == draft_digest, 'Draft changed while reading')
        inputs[str(path)] = draft_digest
        for page, state in targets.items():
            pairs.extend(_postedit_draft_pairs(responses[str(page)], state))
    for group in ('pages', 'context_pages'):
        if group == 'pages' and draft_path is not None:
            continue
        for view in packet[group]:
            page = view['page']
            state = states[page]
            path = _relative(run, f'pages/page-{page:04d}/ru.json')
            if group == 'context_pages' and not path.exists():
                inputs[str(path)] = None
                pairs.extend((item['source'], '') for item in state['items'].values())
                continue
            path, ru_digest, document = _postedit_json(path)
            if group == 'pages':
                require(ru_digest == state['revision'].get('ru_sha256'), 'Stale current RU')
            else:
                allowed = {f'{pointer}: blocked: {reason}' for pointer, reason in state['blocked'].items()}
                errors = [error for error in validate_translation(run, page) if error not in allowed]
                require(not errors, '; '.join(errors))
            ru = fields(document)
            require(ru.keys() == state['items'].keys(), 'RU inventory mismatch')
            inputs[str(path)] = ru_digest
            pairs.extend((item['source'], ru[pointer]['source'])
                         for pointer, item in state['items'].items())
    if findings_path is not None:
        path, findings_digest, findings = _postedit_json(findings_path)
        schema(findings, ('packet_id', 'pages'))
        require(_hash(findings['packet_id']), 'Invalid findings packet_id')
        schema(findings['pages'], map(str, targets))
        inputs[str(path)] = findings_digest
    context = selector.select(pairs)
    return {'kind': 'native-postedit-context', 'schema_version': 1,
            'mode': 'draft' if draft_path is not None else 'current_ru',
            'packet_id': packet['header']['packet_id'], 'rules': str(rules),
            'rules_sha256': digest, 'inputs': inputs, 'context': context,
            'metrics': {'total_terms': selector.term_count, 'selected_terms': len(context['terms']),
                        'snapshot_bytes': selector.snapshot_bytes, 'context_bytes': len(encoded(context))}}


def check_postedit_context(value: dict, run: Path, packet: dict, states: dict, *,
                           draft_path: Path | None = None,
                           findings_path: Path | None = None,
                           selector: ReviewContext | None = None) -> dict:
    expected = build_postedit_context(run, packet, states, draft_path=draft_path,
                                      findings_path=findings_path, selector=selector,
                                      context_format=value['context']['format'])
    require(encoded(value) == encoded(expected), 'Postedit context mismatch')
    return expected


def postedit_context(args) -> dict:
    from scripts.manual_pipeline_io import sync_directory

    run, packet, states = _build_packet(args, 'translate')
    options = {'draft_path': args.draft_file, 'findings_path': args.findings}
    if args.check is not None:
        _, _, value = _postedit_json(args.check)
        return check_postedit_context(value, run, packet, states, **options)
    result = build_postedit_context(run, packet, states, **options)
    path = output_path(args.output, run)
    with tempfile.TemporaryDirectory(prefix='.postedit-', dir=path.parent) as staging:
        source = Path(staging) / 'context.json'
        atomic_json(source, result)
        rename_new(source, path)
        sync_directory(path.parent)
    return result


def output_path(path, run, *, report=False):
    require('..' not in path.parts, f'Noncanonical output path: {path}')
    path = Path(os.path.abspath(path))
    require(not os.path.lexists(path), f'Output must be new: {path}')
    require(all(not p.is_symlink() for p in path.parents), f'Symlink in output path: {path}')
    require(path.parent.is_dir(), f'Output parent must exist: {path.parent}')
    require(not any(part.casefold() in {'pages', 'rules', 'raw'} for part in path.parts),
            f'Protected output path: {path}')
    if report:
        require(path.is_relative_to(run), 'Report output must be inside RUN')
        _relative(run, path.relative_to(run).as_posix())
    return path


def rename_new(source, destination):
    # Unlike os.rename, these calls also refuse a concurrently created empty directory.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        result = libc.renamex_np(os.fsencode(source), os.fsencode(destination), 4)  # RENAME_EXCL
    elif sys.platform.startswith('linux'):
        result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(destination), 1)  # RENAME_NOREPLACE
    else:
        raise OSError('Exclusive directory publication requires macOS or Linux')
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


def publish(path, files, finish=None):
    with tempfile.TemporaryDirectory(prefix='.packet-', dir=path.parent) as staging:
        tree = Path(staging) / 'output'
        tree.mkdir()
        for relative, value in files.items():
            dest = tree / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(dest, value)
        if finish:
            finish(tree)
        rename_new(tree, path)



def format_page_ranges(pages: list[int]) -> str:
    if not pages:
        return ''
    ranges = []
    start = prev = pages[0]
    for page in pages[1:]:
        if page == prev + 1:
            prev = page
        else:
            ranges.append(f'{start}-{prev}' if start != prev else str(start))
            start = prev = page
    ranges.append(f'{start}-{prev}' if start != prev else str(start))
    return ','.join(ranges)


def plan_batches(run: Path, pages_spec: str | None, max_chars: int, output: Path | None = None) -> dict:
    require(max_chars > 0, '--max-chars must be positive')
    run = run.resolve()
    manifest = load_json(run / 'manifest.json')
    count = manifest_page_count(manifest)
    pages = parse_pages(pages_spec, count) if pages_spec is not None else list(range(1, count + 1))
    sizes = []
    for page_no in pages:
        entry = manifest['pages'][str(page_no)]
        en_path = _relative(run, f'pages/page-{page_no:04d}/en.json')
        if en_path.is_file():
            doc_path = en_path
        else:
            attempt = entry.get('raw_attempt')
            require(attempt, f'Page {page_no}: missing en.json and raw_attempt')
            doc_path = _relative(run, f'{attempt}/document.json')
        document = DoclingDocument.model_validate(load_json(doc_path))
        items = fields(document)
        ids = {pointer: i for i, pointer in enumerate(items, 1)}
        blocked = entry.get('source_blocked_pointers', {})
        est = len(encoded(projection(document, items, ids, blocked)))
        sizes.append((page_no, est))
    batches_pages = []
    current = []
    current_chars = 0
    for page_no, est in sizes:
        if current and (page_no != current[-1] + 1 or current_chars + est > max_chars):
            batches_pages.append((current, current_chars))
            current = []
            current_chars = 0
        current.append(page_no)
        current_chars += est
    if current:
        batches_pages.append((current, current_chars))
    batches = []
    for idx, (batch_pages, est_chars) in enumerate(batches_pages, 1):
        start, end = batch_pages[0], batch_pages[-1]
        batch_set = set(batch_pages)
        ctx = [p for p in (start - 1, end + 1) if 1 <= p <= count and p not in batch_set]
        batches.append({
            'id': f'batch-{idx:04d}',
            'pages': format_page_ranges(batch_pages),
            'context_pages': format_page_ranges(ctx),
            'estimated_chars': est_chars,
        })
    result = {'kind': 'native-work-queue', 'schema_version': 1, 'max_chars': max_chars, 'batches': batches}
    if output is not None:
        atomic_json(output_path(output, run), result)
    return result

def prepare_review_batches(args):
    """Return the public plan and operation-local projections of selected batches."""
    limits = {key: getattr(args, key) for key in ('max_pages', 'max_bytes', 'max_image_pixels')}
    for key, value in limits.items():
        require(type(value) is int and value > 0, f'--{key.replace("_", "-")} must be a positive integer')
    require(args.pages is not None, '--pages is required')
    require(args.section is None or _text(args.section), '--section must not be empty')
    require(args.method == 'independent', 'Review planning requires method independent')
    identity = review_identity(args)
    run = Path(args.run).resolve()
    manifest = load_json(run / 'manifest.json')
    count = manifest_page_count(manifest)
    targets = parse_pages(args.pages, count)
    neighbors = parse_pages(args.context_pages, count) if args.context_pages is not None else []
    require(not set(targets).intersection(neighbors), 'Context pages cannot be targets')
    require(_hash(manifest.get('source_sha256')), 'Missing source SHA-256')
    header = {'version': 2, 'role': 'review',
              'job_context': {key: getattr(args, key) for key in ('model', 'edition', 'market', 'section')},
              'rules': str(_relative(run, manifest['translation_rules_snapshot'])), 'review': identity}
    views, states = {}, {}
    for page in targets + neighbors:
        try:
            views[page], states[page] = page_data(run, page, manifest, 'review')
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f'Page {page}: {exc}') from exc
    context, images = _review_inputs(
        run, manifest, list(views.values()), states,
        context_format=getattr(args, 'context_format', CURRENT_FORMAT))

    def candidate(pages):
        packet = _finalize_review(
            {'header': header, 'pages': [views[p] for p in pages],
             'context_pages': [views[p] for p in neighbors]},
            manifest, states, context, images)
        size = len(encoded(packet))
        pixels = sum(image['width'] * image['height'] for image in packet['images'])
        exceeded = [key for key, value in (
            ('max_pages', len(pages)), ('max_bytes', size), ('max_image_pixels', pixels))
                    if value > limits[key]]
        return {'pages': format_page_ranges(pages), 'context_pages': format_page_ranges(neighbors),
                'job_context': packet['header']['job_context'], 'review': identity,
                'context_format': context.format,
                'packet_id': packet['header']['packet_id'], 'encoded_bytes': size,
                'image_pixels': pixels, 'oversized': bool(exceeded), 'exceeded': exceeded}, packet

    batches, prepared, current, pending = [], {}, [], None

    def flush():
        if pending is not None:
            batch, view = pending
            batches.append({'id': f'review-{len(batches) + 1:04d}', **batch})
            prepared[batch['packet_id']] = (view, {p: states[p] for p in current + neighbors})

    for page in targets:
        if current and (args.section is None or page != current[-1] + 1):
            flush()
            current, pending = [], None
        proposed = candidate(current + [page])
        if current and proposed[0]['exceeded']:
            flush()
            current, pending = [], None
            proposed = candidate([page])
        current.append(page)
        pending = proposed
        if proposed[0]['oversized']:
            flush()
            current, pending = [], None
    flush()
    return {'kind': 'native-review-queue', 'schema_version': 1, 'limits': limits, 'batches': batches}, prepared


def plan_review_batches(args) -> dict:
    """Greedily group only explicitly ready targets within an authored section."""
    result = prepare_review_batches(args)[0]
    run = Path(args.run).resolve()
    if args.output is not None:
        with output_path(Path(args.output), run).open('xb') as stream:
            stream.write(encoded(result) + b'\n')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('show', 'expand', 'report', 'yandex-draft'):
        command = commands.add_parser(name, help='Send target EN text to Yandex Translate (billable)'
                                      if name == 'yandex-draft' else None)
        command.add_argument('--run', type=Path, required=True)
        command.add_argument('--pages', required=True)
        command.add_argument('--context-pages')
        if name == 'yandex-draft':
            command.set_defaults(reuse_pages=None, draft=False)
            command.add_argument('--journal-dir', type=Path)
        else:
            command.add_argument('--reuse-pages')
            command.add_argument('--draft', action='store_true')
        for key in ('model', 'edition', 'market', 'section'):
            command.add_argument(f'--{key}')
        if name == 'show':
            command.add_argument('--role', choices=('translate', 'review'), required=True)
            command.add_argument('--reuse-all', action='store_true')
        elif name != 'yandex-draft':
            command.add_argument('--reply', type=Path, required=True)
            command.add_argument('--output', type=Path, required=True)
            if name == 'expand':
                command.add_argument('--reuse-all', action='store_true')
        if name in ('show', 'report'):
            command.add_argument('--translator-id')
            command.add_argument('--context-format', choices=('compact-review-v2', CURRENT_FORMAT),
                                 default=CURRENT_FORMAT)
            command.add_argument('--reviewer-id')
            command.add_argument('--method', choices=('independent', 'self'))
    plan = commands.add_parser('plan-batches')
    plan.add_argument('--run', type=Path, required=True)
    plan.add_argument('--pages')
    plan.add_argument('--max-chars', type=int, default=32000)
    plan.add_argument('--output', type=Path)
    review_plan = commands.add_parser('plan-review-batches')
    review_plan.add_argument('--run', type=Path, required=True)
    review_plan.add_argument('--pages', required=True)
    review_plan.add_argument('--context-pages')
    for key in ('model', 'edition', 'market', 'section'):
        review_plan.add_argument(f'--{key}')
    for key in ('translator-id', 'reviewer-id'):
        review_plan.add_argument(f'--{key}', required=True)
    review_plan.add_argument('--method', choices=('independent',), required=True)
    review_plan.add_argument('--max-pages', type=int, default=4)
    review_plan.add_argument('--max-bytes', type=int, default=64000)
    review_plan.add_argument('--max-image-pixels', type=int, default=12000000)
    review_plan.add_argument('--context-format', choices=('compact-review-v2', CURRENT_FORMAT),
                             default=CURRENT_FORMAT)
    review_plan.add_argument('--output', type=Path)
    postedit = commands.add_parser('postedit-context')
    postedit.add_argument('--run', type=Path, required=True)
    postedit.add_argument('--pages', required=True)
    postedit.add_argument('--context-pages')
    for key in ('model', 'edition', 'market', 'section'):
        postedit.add_argument(f'--{key}')
    reuse = postedit.add_mutually_exclusive_group()
    reuse.add_argument('--reuse-pages')
    reuse.add_argument('--reuse-all', action='store_true')
    source = postedit.add_mutually_exclusive_group(required=True)
    source.add_argument('--draft-file', type=Path)
    source.add_argument('--draft', action='store_true')
    postedit.add_argument('--findings', type=Path)
    destination = postedit.add_mutually_exclusive_group(required=True)
    destination.add_argument('--output', type=Path)
    destination.add_argument('--check', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'postedit-context':
            sys.stdout.buffer.write(encoded(postedit_context(args)) + b'\n')
            return 0
        if args.command == 'plan-review-batches':
            sys.stdout.buffer.write(encoded(plan_review_batches(args)) + b'\n')
            return 0
        if args.command == 'plan-batches':
            result = plan_batches(args.run, args.pages, args.max_chars, args.output)
            sys.stdout.buffer.write(encoded(result) + b'\n')
            return 0
        role = args.role if args.command == 'show' else 'review' if args.command == 'report' else 'translate'
        if args.command == 'show' and role == 'translate':
            require(not any((args.translator_id, args.reviewer_id, args.method)), 'Review identities are review-only')
        run, packet, states = build(args, role)
        if args.command == 'show':
            sys.stdout.buffer.write(encoded(packet) + b'\n')
        elif args.command == 'yandex-draft':
            from scripts.yandex_translate import preflight
            from scripts.manual_pipeline_io import durable_mkdir

            pages, targets, texts, rules = _yandex_inputs(packet, states)
            journal = args.journal_dir
            if journal is None:
                journal = yandex_journal_path(run, packet['header']['packet_id'])
            preflight(texts, rules, journal_dir=journal,
                      allow_missing_parent=args.journal_dir is None)
            if targets and args.journal_dir is None:
                durable_mkdir(journal.parent)
            sys.stdout.buffer.write(encoded(_finish_yandex(packet, pages, targets, texts, rules, journal)) + b'\n')
        elif args.command == 'report':
            responses = reply_pages(args.reply, packet, states)
            publish_reports(run, output_path(args.output, run, report=True), responses, states,
                            packet['header']['review'])
        else:
            responses = reply_pages(args.reply, packet, states)
            files = {f'page-{page:04d}/translation.json': patch_from_reply(responses[str(page)], state)
                     for page, state in states.items()}
            publish(output_path(args.output, run), files)
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError) as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
