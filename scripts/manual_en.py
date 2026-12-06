"""Strict, hash-bound EN review packets; never a translation review schema."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
from pathlib import Path
from urllib.parse import quote

import pypdfium2 as pdfium

from scripts.docling_manual import sha256, validate_document, verify_raw_entry
from scripts.manual_context import check_source, manifest_page_count
from scripts.manual_en_materials import ImageOperation, image_index, _safe_path
from scripts.manual_pipeline_io import durable_json, durable_mkdir
from scripts.manual_review import _relative, check_rules

HEADER_KEYS = ('page_no', 'printed_page', 'stage', 'source_sha256', 'rules_sha256', 'rules',
               'native_path', 'native_sha256', 'logical_document_path', 'corrections_path',
               'corrections_sha256', 'raw_path', 'raw_sha256', 'production_en_sha256',
               'production_corrections_sha256', 'revision_id', 'packet_id')

COVERAGE = ('source_to_native', 'native_to_source', 'checked_objects', 'checked_images')
BINDINGS = ('extraction_review_schema', 'extraction_review_path', 'extraction_review_sha256',
            'extraction_critical_open', 'extraction_major_open')
STAGES = ('en_review', 'en_prepare', 'en_recheck')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _schema(value, keys):
    _require(isinstance(value, dict) and set(value) == set(keys), 'Unexpected object keys: ' + str(keys))


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _hash(value):
    return hashlib.sha256(_encoded(value)).hexdigest()


def _load(path):
    from scripts.manual_translation import load_json
    return load_json(Path(path))


def _walk(value, pointer=''):
    yield pointer, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, pointer + '/' + str(key).replace('~', '~0').replace('/', '~1'))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, pointer + '/' + str(index))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _relative_path(run, path):
    path = Path(path)
    if not path.is_absolute():
        path = run / path
    return _safe_path(run, path)


def _rel(run, path):
    return _relative_path(run, path).relative_to(run).as_posix()


def _file_hash(run, relative):
    path = _relative(run, relative)
    return sha256(path) if path.exists() else None


def _file_snapshot(run):
    """Share fresh hashes only for the lifetime of one coordinator operation."""
    hashes = {}

    def digest(relative):
        if relative not in hashes:
            hashes[relative] = _file_hash(run, relative)
        return hashes[relative]

    return digest


def source_regions(regions, width, height):
    """Require an exact, nonoverlapping rectangular tiling of the displayed page."""
    if regions is None:
        regions = [{'id': 'page', 'bbox': [0, 0, width, height], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]
    _require(isinstance(regions, list) and bool(regions), 'Source regions must be a nonempty list')
    result, ids = [], set()
    for region in regions:
        _schema(region, ('id', 'bbox', 'units', 'origin'))
        _require(_text(region['id']) and region['id'] not in ids, 'Duplicate/invalid region ID')
        ids.add(region['id'])
        _require(region['units'] == 'pdf_points' and region['origin'] in ('TOPLEFT', 'BOTTOMLEFT'), 'Invalid region frame')
        box = region['bbox']
        _require(isinstance(box, list) and len(box) == 4 and all(type(n) in (int, float) and math.isfinite(n) for n in box), 'Invalid region bbox')
        l, t, r, b = box
        if region['origin'] == 'BOTTOMLEFT':
            t, b = height - b, height - t
        _require(0 <= l < r <= width and 0 <= t < b <= height, 'Region outside displayed page')
        result.append({'id': region['id'], 'bbox': [l, t, r, b], 'units': 'pdf_points', 'origin': 'TOPLEFT'})
    xs = sorted({0, width, *(n for item in result for n in (item['bbox'][0], item['bbox'][2]))})
    ys = sorted({0, height, *(n for item in result for n in (item['bbox'][1], item['bbox'][3]))})
    for l, r in zip(xs, xs[1:]):
        for t, b in zip(ys, ys[1:]):
            _require(sum(a <= l and r <= c and d <= t and b <= e for a, d, c, e in (i['bbox'] for i in result)) == 1,
                     'Source regions leave gaps or overlap')
    return result


def _raw_entry_identity(entry):
    return {key: entry.get(key) for key in
            ('page_no', 'profile', 'raw_attempt', 'files', 'conversion_status', 'source_parse_status')}


def _revision(header, snapshot, scope, regions, materials=(), *, legacy_context=False):
    contexts = {p: (e if legacy_context else _raw_entry_identity(e))
                for p, e in snapshot['entries'].items() if p != str(header['page_no'])}
    context_paths = {path for entry in contexts.values() for path in entry.get('files', {})}
    context_paths.update(f'pages/page-{int(page):04d}/{name}' for page in contexts
                         for name in ('en.json', 'corrections.md', 'review.md'))
    extra = {path for item in materials for path in (item['path'], str(Path(item['path']).with_suffix('.json')))}
    raw_entry = snapshot['entries'][str(header['page_no'])]
    return {'page': header['page_no'], 'source': header['source_sha256'], 'rules': header['rules_sha256'],
            'raw': header['raw_sha256'], 'native': header['native_sha256'], 'corrections': header['corrections_sha256'],
            'raw_entry': _raw_entry_identity(raw_entry),
            'resource_bindings': snapshot['resource_bindings'],
            'context': contexts,
            'context_files': {p: h for p, h in snapshot['files'].items()
                              if p not in extra and (any(p.startswith(f'pages/page-{int(n):04d}/') for n in contexts)
                                                     if legacy_context else p in context_paths)},
            'regions': regions, 'scope': scope}


def _materials(run, records, page_no, source_sha256, native_sha256, files):
    from PIL import Image
    from scripts.manual_crop_geometry import _digest
    from scripts.manual_images import source_raster_name
    _require(isinstance(records, (list, tuple)), 'Materials must be a list')
    result, ids = [], set()
    manifest = _load(run / 'manifest.json')
    raster = run / 'pages' / f'page-{page_no:04d}' / source_raster_name(manifest)
    raster_hash = sha256(raster)
    common = ('kind', 'schema_version', 'page', 'backend', 'units', 'origin', 'box_points', 'padded_box_points',
              'padding_points', 'output_rotation', 'intrinsic_rotation', 'displayed_dimensions', 'cropbox',
              'source_pdf_sha256', 'source_raster_sha256', 'source_dimensions', 'native_sha256', 'ref',
              'pixel_box', 'output_dimensions', 'rounding', 'versions')
    for item in records:
        _schema(item, ('id', 'path', 'sha256', 'canonical', 'original_request', 'output_dimensions'))
        _require(_text(item['id']) and item['id'] not in ids, 'Duplicate/invalid material ID')
        ids.add(item['id'])
        canonical = item['canonical']
        _require(isinstance(canonical, dict) and canonical.get('backend') in ('pdf', 'source_raster'), 'Invalid crop backend')
        _schema(canonical, (*common, 'render_scale' if canonical['backend'] == 'pdf' else 'resize_scale'))
        _require(canonical['kind'] == 'native-en-canonical-crop' and type(canonical['schema_version']) is int
                 and canonical['schema_version'] == 1 and type(canonical['page']) is int
                 and canonical['page'] == page_no and canonical['source_pdf_sha256'] == source_sha256
                 and canonical['source_raster_sha256'] == raster_hash, 'Stale crop source')
        _require(canonical['ref'] is None or canonical['native_sha256'] == native_sha256, 'Stale crop native ref')
        dimensions = item['output_dimensions']
        _require(isinstance(dimensions, list) and len(dimensions) == 2 and
                 all(type(n) is int and n > 0 for n in dimensions) and
                 dimensions == canonical['output_dimensions'], 'Invalid crop dimensions')
        request = item['original_request']
        allowed = {'id', 'page', 'backend', 'bbox', 'ref', 'units', 'origin', 'padding_points', 'output_rotation',
                   'resize_scale', 'render_scale', 'source_sha256', 'source_dimensions'}
        required = {'id', 'page', 'backend', 'units', 'origin', 'padding_points', 'output_rotation',
                    'render_scale' if canonical['backend'] == 'pdf' else 'resize_scale'}
        _require(isinstance(request, dict) and not set(request) - allowed and required <= set(request),
                 'Invalid original crop request')
        for key in ('backend', 'units', 'origin', 'padding_points', 'output_rotation',
                    'render_scale' if canonical['backend'] == 'pdf' else 'resize_scale'):
            _require(_encoded(request[key]) == _encoded(canonical[key]), 'Crop request/canonical mismatch: ' + key)
        _require(isinstance(request, dict) and request.get('id') == item['id'] and
                 request.get('page') == page_no, 'Wrong crop request identity')
        path = _relative(run, item['path'])
        _require(path.name == _digest(canonical) + '.webp' and sha256(path) == item['sha256'], 'Corrupt crop bytes/canonical hash')
        record_path = path.with_suffix('.json')
        record = _load(record_path)
        _schema(record, ('kind', 'schema_version', 'canonical', 'sha256'))
        _require(record['kind'] == 'native-en-crop-cache' and type(record['schema_version']) is int
                 and record['schema_version'] == 1 and record['canonical'] == canonical and
                 record['sha256'] == item['sha256'], 'Corrupt crop cache authority')
        with Image.open(path) as image:
            _require(image.format == 'WEBP' and list(image.size) == dimensions and
                     getattr(image, 'n_frames', 1) == 1, 'Invalid crop image')
            image.load()
        files[item['path']] = item['sha256']
        files[_rel(run, record_path)] = sha256(record_path)
        result.append(copy.deepcopy(item))
    return result


def _check_raw_identity(run, manifest, entry):
    result = _load(_relative(run, entry['raw_attempt']) / 'result.json')
    _require(result.get('source_sha256') == manifest['source_sha256'], 'Raw source identity mismatch')
    profile = entry.get('profile')
    _require(result.get('profile') == profile and profile in manifest.get('profiles', {}) and
             _encoded(result.get('pipeline_options')) == _encoded(manifest['profiles'][profile]), 'Raw profile mismatch')
    assignment = manifest.get('profile_assignment', {})
    expected = 'schematic' if entry['page_no'] in assignment.get('schematic', []) else assignment.get('otherwise')
    _require(profile == expected, 'Raw profile assignment mismatch')


def check_snapshot(run, snapshot, *, allowed_files=None, allowed_entries=None, context_pages=()):
    run = Path(run).resolve()
    _schema(snapshot, ('files', 'entries', 'source_sha256', 'rules_sha256', 'resource_bindings'))
    manifest = _load(run / 'manifest.json')
    check_source(manifest)
    _require(not check_rules(run, manifest, require=True), 'Stale rules')
    _require(manifest['source_sha256'] == snapshot['source_sha256'] and
             manifest['translation_rules_sha256'] == snapshot['rules_sha256'], 'Stale source/rules snapshot')
    allowed_files, allowed_entries = allowed_files or {}, allowed_entries or {}
    _require(isinstance(allowed_files, dict) and isinstance(allowed_entries, dict), 'Expected exact snapshot alternatives')
    for relative, expected in snapshot['files'].items():
        alternatives = allowed_files.get(relative, [expected])
        _require(isinstance(alternatives, list) and _file_hash(run, relative) in alternatives, 'Stale input: ' + relative)
    for page, expected in snapshot['entries'].items():
        alternatives = allowed_entries.get(page, [expected])
        _require(isinstance(alternatives, list), 'Expected exact page entry alternatives')
        current = manifest['pages'][page]
        matches = (any(_raw_entry_identity(current) == _raw_entry_identity(old) for old in alternatives)
                   if int(page) in context_pages else current in alternatives)
        _require(matches, 'Stale page entry: ' + page)
        if expected.get('raw_attempt'):
            _check_raw_identity(run, manifest, manifest['pages'][page])


def build_packet(run, page_no, stage, *, directory, context_pages=(), regions=None,
                 baseline_path=None, corrections_path=None, base_report_path=None, candidate_record_path=None,
                 finding_report_path=None, materials=()):
    from scripts.manual_translation import fields
    run = Path(run).resolve()
    manifest = _load(run / 'manifest.json')
    count = manifest_page_count(manifest)
    _require(type(page_no) is int and 1 <= page_no <= count and stage in STAGES, 'Invalid page/stage')
    _require(isinstance(context_pages, (tuple, list)) and all(type(n) is int and 1 <= n <= count and n != page_no for n in context_pages)
             and len(context_pages) == len(set(context_pages)), 'Invalid context pages')
    source = check_source(manifest)
    errors = check_rules(run, manifest, require=True)
    entry = manifest['pages'][str(page_no)]
    errors += verify_raw_entry(run, entry)
    raw = _relative(run, entry['raw_attempt']) / 'document.json'
    _check_raw_identity(run, manifest, entry)
    _require(not errors, '; '.join(errors))
    for number in context_pages:
        context = manifest['pages'][str(number)]
        context_errors = verify_raw_entry(run, context)
        _require(not context_errors, f'Invalid context raw page {number}: ' + '; '.join(context_errors))
        _check_raw_identity(run, manifest, context)
    directory = _relative_path(run, directory)
    _require(not directory.exists(), 'Packet directory already exists')
    logical = run / 'pages' / f'page-{page_no:04d}' / 'en.json'
    production_corrections = logical.with_name('corrections.md')
    native = _relative_path(run, baseline_path) if baseline_path is not None else (logical if logical.exists() else directory / 'baseline.json')
    _require(baseline_path is None or native.is_file(), 'Supplied baseline is absent')
    mechanical = []
    image_operation = ImageOperation()
    payload = _load(native if native.exists() else raw)
    if not native.exists():
        original_index = image_index(run, payload, raw, operation=image_operation)
        bindings = {i['pointer']: i for i in original_index['occurrences']}
        for pointer, value in _walk(payload):
            if pointer not in bindings:
                continue
            item = bindings[pointer]
            _require(item['integrity_verified'] and item['portable'], 'Unusable raw image: ' + pointer)
            if not value['uri'].startswith('data:'):
                target = _relative(run, item['path'])
                replacement = quote(os.path.relpath(target, logical.parent), safe='/.-_')
                if replacement != value['uri']:
                    mechanical.append({'pointer': pointer + '/uri', 'before': value['uri'], 'after': replacement,
                                       'basis': 'source_verified', 'image_sha256': item['sha256']})
                    value['uri'] = replacement
        durable_mkdir(directory)
        durable_json(native, payload)
    else:
        durable_mkdir(directory)
    images = image_index(run, payload, logical, output_dir=directory / 'images', operation=image_operation)
    diagnostics = validate_document(native, page_no, run, manifest=manifest, image_base=logical)
    _schema(diagnostics, ('errors', 'findings'))
    for item in images['occurrences']:
        if not item['integrity_verified'] or not item['portable']:
            diagnostics['errors'].append('Invalid native image: ' + item['pointer'])
    with pdfium.PdfDocument(source) as pdf:
        page = pdf[page_no - 1]
        try:
            width, height = page.get_size()
        finally:
            page.close()
    regions = source_regions(regions, width, height)
    inventory = fields(payload)
    objects = {node['self_ref']: node for _, node in _walk(payload) if isinstance(node, dict) and 'self_ref' in node}
    scope = dict(zip(COVERAGE, ([r['id'] for r in regions], list(inventory), list(objects),
                                [i['occurrence_id'] for i in images['occurrences']])))
    files = dict(entry['files'])
    files.update(images['files'])
    resources = {'native:' + item['pointer']: item['sha256'] for item in images['occurrences']}
    for name in ('document.json', 'page.json', 'source-page.json'):
        raw_path = raw.parent / name
        raw_images = image_index(run, _load(raw_path), raw_path, output_dir=directory / 'images', role='raw',
                                 operation=image_operation)
        _require(all(i['integrity_verified'] and i['portable'] for i in raw_images['occurrences']), 'Invalid raw image evidence')
        files.update(raw_images['files'])
        resources.update({'raw:' + name + ':' + item['pointer']: item['sha256']
                          for item in raw_images['occurrences']})
    annotation = manifest.get('source_annotations')
    if annotation is not None:
        _require(isinstance(annotation, dict) and _file_hash(run, annotation['path']) == annotation['sha256']
                 and annotation.get('source_sha256') == manifest['source_sha256'], 'Invalid source annotation evidence')
        files[annotation['path']] = annotation['sha256']
    for path in (logical, production_corrections, logical.with_name('review.md'), logical.with_name('ru.json'),
                 logical.with_name('translation.json'), logical.with_name('coverage.json'), native,
                 run / manifest['translation_rules_snapshot']):
        relative = _rel(run, path)
        files[relative] = _file_hash(run, relative)
    if corrections_path is None and production_corrections.exists():
        corrections_path = production_corrections
    if corrections_path is not None:
        corrections_path = _relative_path(run, corrections_path)
        files[_rel(run, corrections_path)] = sha256(corrections_path)
    entries = {str(page_no): copy.deepcopy(entry)}
    for number in context_pages:
        context = manifest['pages'][str(number)]
        entries[str(number)] = copy.deepcopy(context)
        files.update(context['files'])
        context_raw = _relative(run, context['raw_attempt'])
        for name in ('document.json', 'page.json', 'source-page.json'):
            context_path = context_raw / name
            indexed = image_index(run, _load(context_path), context_path, output_dir=directory / 'images',
                                  role='raw', operation=image_operation)
            _require(all(i['integrity_verified'] and i['portable'] for i in indexed['occurrences']),
                     'Invalid context raw image evidence')
            files.update(indexed['files'])
            resources.update({f'context-raw:{number}:{name}:' + item['pointer']: item['sha256']
                              for item in indexed['occurrences']})
        for name in ('en.json', 'corrections.md', 'review.md'):
            relative = f'pages/page-{number:04d}/{name}'
            files[relative] = _file_hash(run, relative)
        context_native = run / f'pages/page-{number:04d}/en.json'
        if context_native.exists():
            indexed = image_index(run, _load(context_native), context_native, output_dir=directory / 'images',
                                  operation=image_operation)
            _require(all(i['integrity_verified'] for i in indexed['occurrences']), 'Invalid context image')
            files.update(indexed['files'])
            resources.update({f'context:{number}:' + item['pointer']: item['sha256']
                              for item in indexed['occurrences']})
    candidate = None
    if candidate_record_path is not None:
        path = _relative_path(run, candidate_record_path)
        candidate = _load(path)
        candidate = dict(candidate, record_path=_rel(run, path))
        files[_rel(run, path)] = sha256(path)
        _require(stage == 'en_recheck' and candidate['candidate_sha256'] == sha256(native), 'Candidate/native mismatch')
    _require(stage != 'en_recheck' or candidate is not None, 'Recheck requires canonical candidate')
    _require(isinstance(materials, (list, tuple)), 'Materials must be a list')
    materials = _materials(run, materials, page_no, manifest['source_sha256'], sha256(native), files) if materials else []
    snapshot = {'files': files, 'entries': entries, 'source_sha256': manifest['source_sha256'],
                'rules_sha256': manifest['translation_rules_sha256'], 'resource_bindings': resources}
    evidence = {'file-' + _hash(relative): {'path': relative, 'sha256': digest}
                for relative, digest in files.items() if digest is not None}
    header = {'page_no': page_no, 'printed_page': entry.get('printed_page'), 'stage': stage,
              'source_sha256': manifest['source_sha256'], 'rules_sha256': manifest['translation_rules_sha256'],
              'rules': str(run / manifest['translation_rules_snapshot']), 'native_path': _rel(run, native),
              'native_sha256': sha256(native), 'logical_document_path': _rel(run, logical),
              'corrections_path': _rel(run, corrections_path) if corrections_path else None,
              'corrections_sha256': sha256(corrections_path) if corrections_path else None,
              'raw_path': _rel(run, raw), 'raw_sha256': sha256(raw),
              'production_en_sha256': _file_hash(run, _rel(run, logical)),
              'production_corrections_sha256': _file_hash(run, _rel(run, production_corrections))}
    header['revision_id'] = _hash(_revision(header, snapshot, scope, regions, materials))
    continuation, required = None, copy.deepcopy(scope)
    _require(finding_report_path is None or stage == 'en_prepare' and base_report_path is None,
             'Finding evidence is only valid for full preparation')
    predecessor_path = base_report_path if base_report_path is not None else finding_report_path
    if predecessor_path is not None:
        path = _relative_path(run, predecessor_path)
        base = _load(path)
        _check_canonical(base)
        _check_evidence(run, base)
        _require(_revision(base['header'], base['snapshot'], base['scope'], base['regions'], base['materials']) ==
                 _revision(header, snapshot, scope, regions, materials), 'Continuation changed native revision')
        if base_report_path is not None:
            _require(base['header']['stage'] == stage, 'Continuation changed stage')
            required = remaining(base, scope)
            continuation = {'path': _rel(run, path), 'sha256': sha256(path), 'remaining': required}
            # Keep historical revision IDs and their original context metadata readable.
            header['revision_id'] = base['header']['revision_id']
            snapshot['entries'].update({page: copy.deepcopy(entry)
                                        for page, entry in base['snapshot']['entries'].items()
                                        if page != str(page_no)})
        _inherit_evidence(snapshot, evidence, base)
        inherited_materials = {item['id']: item for item in base['materials']}
        for item in materials:
            _require(item['id'] not in inherited_materials or inherited_materials[item['id']] == item,
                     'Conflicting inherited material')
            inherited_materials[item['id']] = item
        materials = list(inherited_materials.values())
        if finding_report_path is not None:
            relative = _rel(run, path)
            _require(relative not in files or files[relative] == sha256(path), 'Conflicting finding report binding')
            files[relative] = sha256(path)
            evidence['file-' + _hash(relative)] = {'path': relative, 'sha256': files[relative]}
    header['packet_id'] = _hash({'revision': header['revision_id'], 'stage': stage, 'required': required,
                                  'evidence': evidence, 'continuation': continuation, 'materials': materials})
    view = {'kind': 'native-en-packet', 'schema_version': 1, 'header': header, 'inventory': inventory,
            'objects': objects, 'images': images, 'regions': regions, 'scope': scope, 'required_coverage': required,
            'diagnostics': diagnostics, 'evidence': evidence, 'snapshot': snapshot,
            'continuation': continuation, 'candidate': candidate, 'mechanical_changes': mechanical, 'materials': materials}
    # The coordinator owns packet.json publication alongside its assignment.
    return view


def _coverage(value, scope):
    _schema(value, COVERAGE)
    for key in COVERAGE:
        ids = value[key]
        _require(isinstance(ids, list) and all(isinstance(i, str) for i in ids) and len(ids) == len(set(ids))
                 and set(ids) <= set(scope[key]), 'Invalid/duplicate coverage: ' + key)


def remaining(report, scope):
    _coverage(report['coverage'], scope)
    return {key: [i for i in scope[key] if i not in report['coverage'][key]] for key in COVERAGE}


def _findings(findings, view):
    _require(isinstance(findings, list), 'Findings must be a list')
    ids = set()
    for item in findings:
        _schema(item, ('id', 'target', 'category', 'severity', 'status', 'explanation', 'evidence_ids', 'recheck', 'resolution'))
        _require(_text(item['id']) and item['id'] not in ids, 'Invalid/duplicate finding ID')
        ids.add(item['id'])
        _schema(item['target'], ('kind', 'pointer'))
        kind, pointer = item['target']['kind'], item['target']['pointer']
        targets = {'field': view['scope']['native_to_source'], 'object': view['scope']['checked_objects'],
                   'region': view['scope']['source_to_native']}
        _require(isinstance(kind, str) and kind in targets and isinstance(pointer, str) and pointer in targets[kind],
                 'Unknown finding target')
        _require(item['category'] in ('extraction_error', 'source_error', 'unreadable') and
                 item['severity'] in ('critical', 'major', 'minor') and item['status'] in ('open', 'resolved'), 'Invalid finding classification')
        _require(_text(item['explanation']) and isinstance(item['evidence_ids'], list) and bool(item['evidence_ids']) and
                 all(isinstance(i, str) and i in view['evidence'] for i in item['evidence_ids']) and
                 len(item['evidence_ids']) == len(set(item['evidence_ids'])), 'Finding lacks evidence')
        _require(item['recheck'] is None or _text(item['recheck']), 'Invalid recheck')
        _require(item['resolution'] is None if item['status'] == 'open' else
                 _text(item['resolution']) and _text(item['recheck']), 'Invalid finding resolution')


def _outcome(view, coverage, findings, requests):
    complete = not any(remaining({'coverage': coverage}, view['scope']).values()) and not requests
    open_findings = [f for f in findings if f['status'] == 'open']
    if not complete:
        return False, 'incomplete'
    if view['diagnostics']['errors'] or view['diagnostics']['findings'] or any(f['category'] == 'extraction_error' for f in open_findings):
        return True, 'extraction_errors'
    if open_findings:
        return True, 'source_blocked'
    return True, 'verified'


def _requests(requests, view):
    _require(isinstance(requests, list), 'Material requests must be a list')
    ids = set()
    for request in requests:
        _schema(request, ('id', 'target', 'explanation'))
        _require(_text(request['id']) and request['id'] not in ids and _text(request['explanation']), 'Invalid material request')
        ids.add(request['id'])
        _schema(request['target'], ('kind', 'pointer'))
        target = request['target']
        scopes = {'field': 'native_to_source', 'object': 'checked_objects', 'region': 'source_to_native', 'image': 'checked_images'}
        _require(isinstance(target['kind'], str) and target['kind'] in scopes and isinstance(target['pointer'], str) and
                 target['pointer'] in view['scope'][scopes[target['kind']]], 'Unknown material target')


def _recheck_findings(candidate, findings):
    """A full fresh pass cannot silently lose known source questions."""
    reported = {finding['id']: finding for finding in findings}
    for previous in candidate.get('findings', []):
        if previous['status'] != 'open':
            continue
        current = reported.get(previous['id'])
        _require(current is not None, 'Recheck omitted predecessor finding: ' + previous['id'])
        _require(current['category'] == previous['category'], 'Recheck changed finding category')
        if previous['category'] in ('source_error', 'unreadable'):
            _require(all(current[key] == previous[key] for key in
                         ('target', 'severity', 'status', 'explanation', 'resolution')),
                     'Recheck cannot remove a source blocker; request explicit EN rereview')


def _inherit_evidence(snapshot, evidence, base):
    """Keep immutable predecessor bindings, including packet-local image previews."""
    for path, digest in base['snapshot']['files'].items():
        _require(path not in snapshot['files'] or snapshot['files'][path] == digest,
                 'Conflicting inherited evidence: ' + path)
        snapshot['files'][path] = digest
    for identity, item in base['evidence'].items():
        _require(identity not in evidence or evidence[identity] == item,
                 'Conflicting inherited evidence ID: ' + identity)
        evidence[identity] = copy.deepcopy(item)


def validate_report(report, view, *, job, attempt, worker_id, base=None):
    _encoded(report)  # Reject nonfinite in-memory values as strictly as the JSON loader.
    _schema(report, ('kind', 'schema_version', 'job', 'attempt', 'stage', 'packet_id', 'revision_id', 'page_no',
                     'mode', 'base_report_sha256', 'coverage', 'findings', 'material_requests'))
    h = view['header']
    _require(h['stage'] in ('en_review', 'en_recheck') and type(attempt) is int and attempt > 0 and _text(job),
             'Only review/recheck accepts a worker review report')
    _require(report['kind'] == 'native-en-review' and type(report['schema_version']) is int and report['schema_version'] == 1,
             'Not an EN worker report')
    _require(report['job'] == job and type(report['attempt']) is int and report['attempt'] == attempt and
             type(report['page_no']) is int and report['page_no'] == h['page_no'] and _text(worker_id), 'Wrong job/attempt/page/worker')
    for key in ('stage', 'packet_id', 'revision_id'):
        _require(report[key] == h[key], 'Wrong report ' + key)
    _coverage(report['coverage'], view['required_coverage'])
    _findings(report['findings'], view)
    _requests(report['material_requests'], view)
    candidate = view['candidate']
    if h['stage'] == 'en_recheck':
        _require(candidate is not None and worker_id != candidate['preparer_worker_id'] and
                 candidate['candidate_sha256'] == h['native_sha256'], 'Recheck is not independent/current')
    findings = copy.deepcopy(report['findings'])
    coverage = copy.deepcopy(report['coverage'])
    chain = []
    evidence = copy.deepcopy(view['evidence'])
    snapshot = copy.deepcopy(view['snapshot'])
    if view['continuation'] is None:
        _require(report['mode'] == 'full' and report['base_report_sha256'] is None and base is None, 'Unexpected supplement/base')
    else:
        continuation = view['continuation']
        _require(report['mode'] == 'supplement' and report['base_report_sha256'] == continuation['sha256'] and base is not None,
                 'Supplement requires exact base report')
        _check_canonical(base)
        _require(base['header']['revision_id'] == h['revision_id'] and base['header']['stage'] == h['stage'] and
                 remaining(base, view['scope']) == view['required_coverage'], 'Stale supplement scope')
        _require(not ({f['id'] for f in base['findings']} & {f['id'] for f in findings}), 'Supplement replaces an earlier finding')
        coverage = {k: base['coverage'][k] + coverage[k] for k in COVERAGE}
        findings = copy.deepcopy(base['findings']) + findings
        chain = copy.deepcopy(base['chain']) + [{'path': continuation['path'], 'sha256': continuation['sha256']}]
        _inherit_evidence(snapshot, evidence, base)
        _require(len({item['path'] for item in chain}) == len(chain), 'Cyclic report chain')
    complete, outcome = _outcome(view, coverage, findings, report['material_requests'])
    if complete and h['stage'] == 'en_recheck':
        _recheck_findings(candidate, findings)
    return {'kind': 'native-extraction-review', 'schema_version': 1, 'job': job, 'attempt': attempt,
            'worker_id': worker_id, 'header': copy.deepcopy(h), 'scope': copy.deepcopy(view['scope']),
            'regions': copy.deepcopy(view['regions']), 'materials': copy.deepcopy(view['materials']),
            'coverage': coverage, 'findings': findings, 'material_requests': copy.deepcopy(report['material_requests']),
            'diagnostics': copy.deepcopy(view['diagnostics']), 'evidence': evidence,
            'snapshot': snapshot, 'candidate': copy.deepcopy(candidate), 'chain': chain,
            'complete': complete, 'outcome': outcome}


def _check_canonical(report):
    _schema(report, ('kind', 'schema_version', 'job', 'attempt', 'worker_id', 'header', 'scope', 'coverage', 'findings',
                     'material_requests', 'diagnostics', 'evidence', 'snapshot', 'candidate', 'chain', 'complete', 'outcome', 'regions', 'materials'))
    _require(report['kind'] == 'native-extraction-review' and type(report['schema_version']) is int and report['schema_version'] == 1,
             'Not a canonical extraction report')
    _require(type(report['attempt']) is int and report['attempt'] > 0 and _text(report['worker_id']), 'Invalid canonical identity')
    _schema(report['header'], HEADER_KEYS)
    _schema(report['snapshot'], ('files', 'entries', 'source_sha256', 'rules_sha256', 'resource_bindings'))
    _require(all(isinstance(report['snapshot'][key], dict) for key in ('files', 'entries', 'resource_bindings')) and
             isinstance(report['evidence'], dict), 'Invalid canonical evidence/snapshot')
    _require(all(isinstance(key, str) and (value is None or isinstance(value, str) and
                 re.fullmatch(r'[0-9a-f]{64}', value))
                 for key, value in report['snapshot']['resource_bindings'].items()), 'Invalid resource bindings')
    header = report['header']
    _require(type(header['page_no']) is int and header['page_no'] > 0 and
             (header['printed_page'] is None or type(header['printed_page']) in (str, int)), 'Invalid canonical page')
    for key in ('source_sha256', 'rules_sha256', 'native_sha256', 'raw_sha256', 'revision_id', 'packet_id'):
        _require(isinstance(header[key], str) and re.fullmatch(r'[0-9a-f]{64}', header[key]), 'Invalid canonical hash: ' + key)
    for key in ('corrections_sha256', 'production_en_sha256', 'production_corrections_sha256'):
        _require(header[key] is None or isinstance(header[key], str) and re.fullmatch(r'[0-9a-f]{64}', header[key]),
                 'Invalid nullable hash: ' + key)
    _require(isinstance(report['materials'], list), 'Invalid canonical materials')
    _require(header['revision_id'] in {
        _hash(_revision(header, report['snapshot'], report['scope'], report['regions'], report['materials'])),
        _hash(_revision(header, report['snapshot'], report['scope'], report['regions'], report['materials'],
                        legacy_context=True))}, 'Canonical revision identity mismatch')
    for relative, digest in report['snapshot']['files'].items():
        _require(isinstance(relative, str) and (digest is None or isinstance(digest, str) and
                 re.fullmatch(r'[0-9a-f]{64}', digest)), 'Invalid snapshot file hash')
    for identity, evidence in report['evidence'].items():
        _schema(evidence, ('path', 'sha256'))
        _require(isinstance(identity, str) and identity == 'file-' + _hash(evidence['path']) and
                 report['snapshot']['files'].get(evidence['path']) == evidence['sha256'] and
                 evidence['sha256'] is not None, 'Invalid evidence identity')
    _require({e['path'] for e in report['evidence'].values()} ==
             {p for p, h in report['snapshot']['files'].items() if h is not None}, 'Incomplete evidence inventory')
    _schema(report['scope'], COVERAGE)
    _coverage(report['scope'], report['scope'])
    _coverage(report['coverage'], report['scope'])
    _findings(report['findings'], report)
    _requests(report['material_requests'], report)
    _schema(report['diagnostics'], ('errors', 'findings'))
    _require(all(isinstance(report['diagnostics'][k], list) and all(isinstance(v, str) for v in report['diagnostics'][k])
                 for k in ('errors', 'findings')), 'Invalid validator diagnostics')
    complete, outcome = _outcome(report, report['coverage'], report['findings'], report['material_requests'])
    _require(type(report['complete']) is bool and report['complete'] == complete and report['outcome'] == outcome, 'Forged canonical outcome')
    _require(report['header']['stage'] in ('en_review', 'en_recheck'), 'Preparation cannot be admitted as review')
    if report['header']['stage'] == 'en_recheck':
        candidate = report['candidate']
        _require(isinstance(candidate, dict) and candidate['candidate_sha256'] == report['header']['native_sha256'] and
                 candidate['preparer_worker_id'] != report['worker_id'], 'Invalid independent recheck')
        if report['complete']:
            _recheck_findings(candidate, report['findings'])
    _require(isinstance(report['chain'], list), 'Invalid evidence chain')
    for item in report['chain']:
        _schema(item, ('path', 'sha256'))
    _require(len({i['path'] for i in report['chain']}) == len(report['chain']), 'Cyclic evidence chain')


def _check_evidence(run, report, *, allowed_files=(), file_hash=None):
    file_hash = file_hash or _file_snapshot(run)
    for item in report['evidence'].values():
        _schema(item, ('path', 'sha256'))
        if item['path'] not in allowed_files:
            _require(file_hash(item['path']) == item['sha256'], 'Stale evidence: ' + item['path'])
    prior = []
    for item in report['chain']:
        path = _relative(run, item['path'])
        _require(file_hash(item['path']) == item['sha256'], 'Stale report chain')
        base = _load(path)
        _check_canonical(base)
        _require(base['header']['revision_id'] == report['header']['revision_id'] and
                 base['header']['stage'] == report['header']['stage'] and base['chain'] == prior, 'Broken report chain')
        _require(all(set(base['coverage'][k]) <= set(report['coverage'][k]) for k in COVERAGE) and
                 all(f in report['findings'] for f in base['findings']), 'Chain discarded checks/findings')
        for evidence in base['evidence'].values():
            if evidence['path'] not in allowed_files:
                _require(file_hash(evidence['path']) == evidence['sha256'], 'Stale prior evidence')
        prior.append(item)


def review_errors(run, manifest, entry, *, allow_pointer_blocked=False):
    """Read-only admission authority; a partial new binding never falls back."""
    if not any(key in entry for key in BINDINGS):
        return []
    try:
        from scripts.manual_translation import fields
        run = Path(run).resolve()
        file_hash = _file_snapshot(run)
        _require(all(key in entry for key in BINDINGS), 'Incomplete extraction review bindings')
        _require(type(entry[BINDINGS[0]]) is int and entry[BINDINGS[0]] == 1, 'Invalid extraction review schema')
        path = _relative(run, entry['extraction_review_path'])
        _require(sha256(path) == entry['extraction_review_sha256'], 'Stale extraction report hash')
        report = _load(path)
        _check_canonical(report)
        h = report['header']
        _require(type(h['page_no']) is int and h['page_no'] == entry['page_no'], 'Wrong canonical page')
        logical = run / 'pages' / f"page-{entry['page_no']:04d}" / 'en.json'
        _require(h['logical_document_path'] == _rel(run, logical) and sha256(logical) == h['native_sha256'] == entry.get('reviewed_en_sha256'), 'Stale reviewed native')
        _require(h['source_sha256'] == manifest['source_sha256'] and h['rules_sha256'] == manifest['translation_rules_sha256'], 'Stale canonical source/rules')
        source = check_source(manifest)
        _require(not check_rules(run, manifest, require=True), 'Stale canonical rules')
        checks = validate_document(logical, entry['page_no'], run, manifest=manifest, image_base=logical)
        _require(not checks['errors'] and not checks['findings'], 'Invalid reviewed native structure')
        payload = _load(logical)
        inventory = fields(payload)
        with pdfium.PdfDocument(source) as pdf:
            page = pdf[h['page_no'] - 1]
            try:
                regions = source_regions(report['regions'], *page.get_size())
            finally:
                page.close()
        occurrences = []
        for pointer, value in _walk(payload):
            if isinstance(value, dict) and {'uri', 'mimetype', 'size'} <= value.keys():
                identity = json.dumps([h['logical_document_path'], 'native', pointer],
                                      ensure_ascii=False, separators=(',', ':')).encode()
                occurrences.append('image-occurrence-' + hashlib.sha256(identity).hexdigest())
        expected = {'source_to_native': [r['id'] for r in regions], 'native_to_source': list(inventory),
                    'checked_objects': [n['self_ref'] for _, n in _walk(payload) if isinstance(n, dict) and 'self_ref' in n],
                    'checked_images': occurrences}
        _require(report['scope'] == expected, 'Incomplete native/image scope')
        # Production files legitimately replace their before-images at admission. All other dependencies remain immutable.
        published = {h['logical_document_path'], str(Path(h['logical_document_path']).with_name('corrections.md')),
                     str(Path(h['logical_document_path']).with_name('review.md')),
                     *(str(Path(h['logical_document_path']).with_name(n)) for n in ('ru.json', 'translation.json', 'coverage.json'))}
        _check_evidence(run, report, allowed_files=published, file_hash=file_hash)
        if report['materials']:
            material_files = {}
            _materials(run, report['materials'], h['page_no'], h['source_sha256'], h['native_sha256'], material_files)
            _require(all(report['snapshot']['files'].get(p) == digest for p, digest in material_files.items()),
                     'Crop materials missing from evidence snapshot')
        for relative, expected_hash in report['snapshot']['files'].items():
            if relative not in published:
                _require(file_hash(relative) == expected_hash, 'Stale canonical input: ' + relative)
        saved = report['snapshot']['entries'][str(entry['page_no'])]
        for key in ('page_no', 'profile', 'raw_attempt', 'files', 'conversion_status', 'source_parse_status'):
            _require(entry.get(key) == saved.get(key), 'Stale raw manifest: ' + key)
        _check_raw_identity(run, manifest, entry)
        for page, old in report['snapshot']['entries'].items():
            if page != str(entry['page_no']):
                _require(_raw_entry_identity(manifest['pages'][page]) == _raw_entry_identity(old),
                         'Stale canonical context entry')
                _check_raw_identity(run, manifest, manifest['pages'][page])
        corrections = logical.with_name('corrections.md')
        _require((sha256(corrections) if corrections.exists() else None) == h['corrections_sha256'], 'Stale corrections')
        _require(entry.get('review_report_sha256') == sha256(logical.with_name('review.md')), 'Stale readable report')
        counts = {severity: sum(f['status'] == 'open' and f['severity'] == severity for f in report['findings']) for severity in ('critical', 'major')}
        for severity in counts:
            key = 'extraction_' + severity + '_open'
            _require(type(entry[key]) is int and entry[key] == counts[severity], 'Wrong open finding count')
        _require(report['complete'] and report['outcome'] in ('verified', 'source_blocked'), 'Extraction review not complete/admissible')
        blockers = [f for f in report['findings'] if f['status'] == 'open']
        if blockers:
            _require(allow_pointer_blocked and entry.get('extraction_review') == 'blocked', 'Source blockers remain')
            _require(all(f['category'] in ('source_error', 'unreadable') and f['target']['kind'] == 'field'
                         and f['target']['pointer'] in inventory for f in blockers), 'Source-only blocker forbids RU')
            pointers = {f['target']['pointer'] for f in blockers}
            bound = entry.get('source_blocked_pointers', {})
            _require(isinstance(bound, dict) and set(bound) == pointers and all(_text(v) for v in bound.values()), 'Invalid pointer blockers')
        else:
            _require(entry.get('extraction_review') == 'verified' and not entry.get('source_blocked_pointers'), 'Wrong verified status')
        return []
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return ['EN extraction review: ' + str(exc)]
