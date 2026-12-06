"""EN lifecycle operations sharing manual_pipeline's lock, jobs and reservations."""
from __future__ import annotations

import copy
from pathlib import Path

from scripts import manual_en as en
from scripts import manual_en_candidate as candidate
from scripts.docling_manual import atomic_bytes, sha256
from scripts.manual_pipeline_io import durable_json, durable_mkdir, sync_directory

KINDS = ('en_recheck', 'en_prepare', 'en_review')
VERIFIER = 'openai-codex/gpt-6.1-terra'
EN_APPROVAL = {'extraction_review', 'reviewed_en_sha256', 'review_report_sha256', 'review_method',
               'source_blocked_pointers', *en.BINDINGS}


def api():
    # Delayed import keeps this helper usable through the CLI module as well.
    from scripts import manual_pipeline
    return manual_pipeline


def keep_json(path, value):
    p = api()
    if path.exists():
        p.require(p.read(path) == value, 'Conflicting immutable EN output: ' + path.name)
        sync_directory(path.parent)
    else:
        p.immutable(path, value)


def keep_bytes(path, data):
    p = api()
    if path.exists():
        p.require(path.read_bytes() == data, 'Conflicting immutable EN bytes: ' + path.name)
    else:
        atomic_bytes(path, data)
    sync_directory(path.parent)


def candidate_identity(view, record):
    return {'sha256': record['candidate_sha256'], 'source': view['header']['source_sha256'],
            'raw': view['header']['raw_sha256'], 'rules': view['header']['rules_sha256'],
            'regions': view['regions'],
            'materials': sorted(item['sha256'] for item in view['materials']),
            'context': {n: entry for n, entry in view['snapshot']['entries'].items()
                        if n != str(view['header']['page_no'])}}


def regions_file(args, pages):
    p = api()
    name = getattr(args, 'en_regions', None)
    if name is None:
        return {}
    envelope = p.read(Path(name))
    p.require(isinstance(envelope, dict) and set(envelope) == {'kind', 'schema_version', 'pages'} and
              envelope['kind'] == 'native-en-region-scope' and type(envelope['schema_version']) is int and
              envelope['schema_version'] == 1, 'Invalid EN region scope envelope')
    value = envelope['pages']
    p.require(isinstance(value, dict) and set(value) == set(map(str, pages)),
              '--en-regions requires an exact page-number mapping')
    p.require(all(isinstance(v, list) and v for v in value.values()), 'Invalid EN region mapping')
    # Validate geometry eagerly, even if an existing EN needs no job.
    import pypdfium2 as pdfium
    manifest = p.read(Path(args.run) / 'manifest.json')
    with pdfium.PdfDocument(manifest['source']) as pdf:
        for number in pages:
            page = pdf[number - 1]
            try:
                value[str(number)] = en.source_regions(value[str(number)], *page.get_size())
            finally:
                page.close()
    return value


def new_job(run, state, kind, pages, group, translator, **extra):
    p = api()
    p.require(len(pages) == 1, 'EN jobs require one physical page')
    while True:
        identifier = f"job-{state['next_job_id']:06d}"
        state['next_job_id'] += 1
        if not (run / 'pipeline/jobs' / identifier).exists():
            break
    job = dict(id=identifier, kind=kind, pages=pages, context_pages=group['context_pages'],
               job_context=group['job_context'], translator_id=translator, state='ready',
               attempts=[], created_at=p.now(), **extra)
    if kind == 'en_recheck':
        predecessor = next((j for j in state['jobs'] if j['id'] == job.get('predecessor')), None)
        p.require(predecessor is not None and
                  state['pages'][str(pages[0])]['job_id'] == predecessor['id'], 'Recheck requires current predecessor')
        orphan = predecessor['state'] == 'cancelled' and predecessor['kind'] == 'en_recheck'
        if orphan:
            p.require(predecessor.get('error') == 'Orphan attempt preserved' and
                      all(a.get('worker_stopped') is True for a in predecessor['attempts']),
                      'Orphan recheck still has an unstopped worker')
            orphan_path = p.job_path(run, predecessor) / f"attempt-{len(predecessor['attempts']) + 1:04d}"
            p.require(orphan_path.is_dir() and not orphan_path.is_symlink(),
                      'Missing unpublished orphan recheck attempt')
            p.require(not p.conflicts(pages, job['context_pages'], p.reservations(state)),
                      'Orphan recheck scope is reserved')
            previous_view, _, _ = fresh_job(run, predecessor)
            accepted = previous_view['candidate']
            p.require(predecessor.get('candidate_record_path') == job['candidate_record_path'],
                      'Orphan recheck candidate changed')
        else:
            p.require(predecessor['state'] == 'succeeded' and predecessor['kind'] in {'en_prepare', 'en_recheck'},
                      'Recheck requires accepted predecessor')
            previous_intent = p.read(p.path_for(run, predecessor['attempts'][-1]['directory']) / 'commit.json')
            accepted = previous_intent['candidate'] if predecessor['kind'] == 'en_prepare' else previous_intent['report']['candidate']
        record_path = p.path_for(run, job['candidate_record_path'])
        record = p.read(record_path)
        p.require(accepted is not None and all(record.get(k) == v for k, v in accepted.items() if k != 'record_path') and
                  record_path == p.path_for(run, record['candidate_path']).with_name('candidate-record.json'),
                  'Recheck candidate is not the accepted preparer output')
    root = p.job_path(run, job)
    # Journal bytes are part of the reviewed revision, never appended at admission.
    corrections = job.get('corrections_path')
    if corrections is None and not (run / f'pages/page-{pages[0]:04d}/corrections.md').exists():
        durable_mkdir(root)
        journal = root / 'initial-corrections.md'
        atomic_bytes(journal, b'# EN corrections\n\nNo source-verified corrections.\n')
        sync_directory(root)
        corrections = p.relative(run, journal)
    kwargs = {key: job[key] for key in
              ('baseline_path', 'base_report_path', 'candidate_record_path', 'finding_report_path', 'materials')
              if key in job}
    kwargs['corrections_path'] = corrections
    view = en.build_packet(run, pages[0], kind, directory=root / 'native',
        context_pages=job['context_pages'], regions=job.get('regions'), **kwargs)
    if job.get('ru_bindings_path'):
        check_ru_before(run, job['ru_bindings_path'], job['ru_bindings_sha256'], view)
    durable_mkdir(root)
    p.immutable(root / 'packet.json', view)
    p.immutable(root / 'snapshot.json', view['snapshot'])
    job.update(packet_id=view['header']['packet_id'], packet_sha256=sha256(root / 'packet.json'),
               snapshot_sha256=sha256(root / 'snapshot.json'), input_hashes={})
    for key in ('candidate_record_path', 'base_report_path', 'finding_report_path'):
        if job.get(key):
            job['input_hashes'][job[key]] = sha256(p.path_for(run, job[key]))
    if job.get('ru_bindings_path'):
        job['input_hashes'][job['ru_bindings_path']] = job['ru_bindings_sha256']
    if view['candidate']:
        record = view['candidate']
        for key in ('candidate', 'corrections'):
            job['input_hashes'][record[key + '_path']] = record[key + '_sha256']
    job['ready_at'] = p.now()
    state['jobs'].append(job)
    state['pages'][str(pages[0])]['job_id'] = identifier
    return job


def fresh_job(run, job):
    p = api()
    root = p.job_path(run, job)
    p.require(sha256(root / 'packet.json') == job['packet_sha256'] and
              sha256(root / 'snapshot.json') == job['snapshot_sha256'], 'Damaged EN job input')
    view = p.read(root / 'packet.json')
    recorded = p.read(root / 'snapshot.json')
    p.require(view['snapshot'] == recorded and view['header']['packet_id'] == job['packet_id'], 'Substituted EN snapshot')
    for rel, expected in job.get('input_hashes', {}).items():
        p.require(p.digest(p.path_for(run, rel)) == expected, 'Changed EN predecessor input')
    en.check_snapshot(run, recorded, context_pages=job['context_pages'])
    return view, {}, recorded


def assignment(run, job, number, owner, result):
    p = api()
    root = p.job_path(run, job) / f'attempt-{number:04d}'
    view = p.read(p.job_path(run, job) / 'packet.json')
    result.update(actor='task' if job['kind'] == 'en_prepare' else 'manual-en-verifier',
                  revision_id=view['header']['revision_id'], native_path=str(p.path_for(run, view['header']['native_path'])),
                  native_sha256=view['header']['native_sha256'], logical_document_path=view['header']['logical_document_path'],
                  candidate_path=str(root / 'candidate.json'))
    if job['kind'] != 'en_prepare':
        result['model'] = VERIFIER
    if job.get('findings') is not None:
        result['findings'] = job['findings']
    return result


def rereview(run, state, manifest, args, pages, context):
    p = api()
    regions = regions_file(args, pages)
    jobs = []
    for page in pages:
        record = state['pages'].get(str(page))
        p.require(record is not None, 'EN rereview requires a registered page')
        group = next(g for g in state['groups'] if page in g['pages'])
        previous = next((j for j in state['jobs'] if j['id'] == record.get('job_id')), None)
        p.require(previous is None or previous['state'] not in p.ACTIVE, 'Stop previous EN attempt first')
        original = {}
        if previous is not None and previous['kind'] in KINDS and previous.get('ru_bindings_path'):
            admitted = False
            if previous['state'] == 'succeeded':
                attempt = previous['attempts'][-1]
                intent_path = p.path_for(run, attempt['directory']) / 'commit.json'
                p.require(sha256(intent_path) == attempt['commit_sha256'], 'Changed previous EN intent')
                admitted = p.read(intent_path)['outcome'] in {'verified', 'source_blocked'}
            if not admitted:
                original = {key: previous[key] for key in ('ru_bindings_path', 'ru_bindings_sha256')}
        if previous is not None and previous['state'] == 'ready':
            previous.update(state='cancelled', error='Explicit EN rereview')
        group['with_en'] = True
        if str(page) in regions:
            group.setdefault('en_regions', {})[str(page)] = regions[str(page)]
        job = new_job(run, state, 'en_review', [page], dict(group, context_pages=context), p.TRANSLATOR,
                      regions=regions.get(str(page), group.get('en_regions', {}).get(str(page))),
                      rereview_reason=args.reason, predecessor=record.get('job_id'), **original)
        p.phases(state, job, 'en_review_ready')
        jobs.append(job['id'])
    p.save(run, state)
    return {'jobs': jobs, 'state': 'ready', 'pages': pages}


def refresh_page(run, state, manifest, page, record, protected):
    """Return true when EN owns this page and RU refresh must not touch it."""
    p = api()
    if record is None:
        return False
    job = next((j for j in state['jobs'] if j['id'] == record.get('job_id')), None)
    if job and job['kind'] in KINDS and (job['state'] in p.ACTIVE | {'ready'} or
            record['phase'] in {'en_source_blocked', 'needs_attention', 'en_review_ready', 'en_prepare_ready', 'en_recheck_ready'}):
        if record['phase'] == 'en_source_blocked':
            try:
                entry = manifest['pages'][str(page)]
                path = p.path_for(run, entry['extraction_review_path'])
                p.require(sha256(path) == entry['extraction_review_sha256'], 'Changed blocked EN report')
                report = p.read(path)
                en._check_canonical(report)
                en._check_evidence(run, report, allowed_files={f'pages/page-{page:04d}/{n}' for n in
                    ('en.json', 'corrections.md', 'review.md', 'ru.json', 'translation.json', 'coverage.json')})
                intent = p.read(p.path_for(run, job['attempts'][-1]['directory']) / 'commit.json')
                en.check_snapshot(run, report['snapshot'], context_pages=job['context_pages'],
                    allowed_files={rel: [item['new']] for rel, item in intent['files'].items()},
                    allowed_entries={str(page): [intent['final_entry']]})
                p.require(p.digest(run / f'pages/page-{page:04d}/en.json') == report['header']['native_sha256'], 'Changed blocked EN')
            except (ValueError, KeyError, OSError) as exc:
                record.update(phase='needs_attention', diagnostics=[str(exc)])
        return True
    return False


def plan_ready(run, state, readiness):
    p = api()
    # Receipts own handoff reconstruction. Never revive historical succeeded jobs.
    for job in list(state['jobs']):
        if job['kind'] not in KINDS or job['state'] != 'succeeded' or state['pages'][str(job['pages'][0])]['job_id'] != job['id']:
            continue
        if not job['attempts']:
            continue
        receipt_path = job['attempts'][-1].get('receipt_path')
        if receipt_path:
            handoff(run, state, job, p.read(p.path_for(run, receipt_path)))
    occupied = {n for j in state['jobs'] if j['state'] in p.ACTIVE | {'ready'} for n in j['pages']}
    for group in state['groups']:
        if not group.get('with_en'):
            continue
        for page in group['pages']:
            record = state['pages'][str(page)]
            if page in occupied or record['phase'] != 'waiting_en' or p.conflicts([page], group['context_pages'], p.reservations(state)):
                continue
            try:
                job = new_job(run, state, 'en_review', [page], group, p.TRANSLATOR,
                              regions=group.get('en_regions', {}).get(str(page)))
                p.phases(state, job, 'en_review_ready')
            except (ValueError, KeyError, OSError, TypeError) as exc:
                record.update(phase='needs_attention', diagnostics=[str(exc)])


def material_requests(run, view, report, directory):
    from scripts.manual_crop_geometry import crops
    p = api()
    requests = []
    regions = {r['id']: r for r in view['regions']}
    payload = p.read(p.path_for(run, view['header']['native_path']))
    for request in report['material_requests']:
        target = request['target']
        kind, pointer = target['kind'], target['pointer']
        if kind == 'image':
            occurrence = next(i for i in view['images']['occurrences'] if i['occurrence_id'] == pointer)
            p.require(occurrence['integrity_verified'] and occurrence['path'] and
                      p.digest(p.path_for(run, occurrence['path'])) == occurrence['sha256'],
                      'Requested native original is unavailable')
            raise ValueError('No material progress: exact native original is already available at ' +
                             occurrence['path'] + '; no additional native detail is available, and a source crop cannot substitute')
        if kind == 'region':
            region = regions[pointer]
            box, origin = region['bbox'], region['origin']
        else:
            if kind == 'object':
                node = view['objects'][pointer]
            else:
                parts = pointer.lstrip('/').split('/')
                node = payload
                ancestors = []
                for part in parts:
                    ancestors.append(node)
                    part = part.replace('~1', '/').replace('~0', '~')
                    node = node[int(part)] if isinstance(node, list) else node[part]
                node = next((n for n in reversed(ancestors) if isinstance(n, dict) and n.get('prov')), None)
            p.require(isinstance(node, dict) and len(node.get('prov', [])) == 1, 'Material target has ambiguous provenance')
            prov = node['prov'][0]
            p.require(prov['page_no'] == view['header']['page_no'], 'Wrong material provenance page')
            # Ref resolver enforces native frame compatibility, including rotation.
            p.require(node.get('self_ref'), 'Material target has no native reference')
            native_pages = payload.get('pages', {})
            p.require(len(native_pages) == 1, 'Ambiguous material native page frame')
            import pypdfium2 as pdfium
            manifest = p.read(run / 'manifest.json')
            with pdfium.PdfDocument(manifest['source']) as pdf:
                page = pdf[view['header']['page_no'] - 1]
                try:
                    size = next(iter(native_pages.values())).get('size')
                    p.require(page.get_rotation() == 0 and tuple(page.get_cropbox()) == tuple(page.get_mediabox()) and
                              size == dict(zip(('width', 'height'), page.get_size())), 'Ambiguous material native frame')
                finally:
                    page.close()
            bbox = prov['bbox']
            box, origin = [bbox[k] for k in ('l', 't', 'r', 'b')], bbox['coord_origin']
        requests.append(dict(id=request['id'], page=view['header']['page_no'], backend='pdf', bbox=box,
                             units='pdf_points', origin=origin, padding_points=0, output_rotation=0, render_scale=3))
    return crops(run, requests, directory)['crops'] if requests else []


def revoked(old):
    entry = copy.deepcopy(old)
    for key in EN_APPROVAL | (api().APPROVAL - {'translator_id'}):
        entry.pop(key, None)
    entry.update(extraction_review='pending', translation_status='pending', translation_review='pending', reviewed_ru_sha256=None)
    return entry


def check_ru_before(run, path, digest, view):
    p = api()
    p.require(sha256(p.path_for(run, path)) == digest, 'Changed original RU binding before-image')
    record = p.read(p.path_for(run, path))
    prefix = f"pages/page-{view['header']['page_no']:04d}"
    expected_files = {f'{prefix}/{name}': view['snapshot']['files'][f'{prefix}/{name}']
                      for name in ('ru.json', 'translation.json', 'coverage.json')}
    p.require(isinstance(record, dict) and set(record) == {'kind', 'schema_version', 'page_no', 'entry', 'files'} and
              record['kind'] == 'native-en-ru-before-image' and type(record['schema_version']) is int and
              record['schema_version'] == 1 and type(record['page_no']) is int and
              record['page_no'] == view['header']['page_no'] and record['files'] == expected_files and
              isinstance(record['entry'], dict), 'Invalid original RU binding before-image')
    return record


def publication(run, job, attempt, view, report, record):
    p = api()
    directory = p.path_for(run, attempt['directory'])
    page = job['pages'][0]
    outcome = report['outcome'] if report is not None else 'candidate'
    snapshot = view['snapshot']
    old = snapshot['entries'][str(page)]
    bad = report is not None and (report['diagnostics']['errors'] or report['diagnostics']['findings'] or
                                 any(f['status'] == 'open' for f in report['findings']))
    reset = revoked(old) if bad or outcome in ('verified', 'source_blocked') else copy.deepcopy(old)
    final = copy.deepcopy(reset)
    files = {}
    canonical_path = directory / 'en-report.json'
    if report is not None:
        keep_json(canonical_path, report)
    phase = 'en_recheck_ready' if record else ('en_prepare_ready' if outcome == 'extraction_errors' else job['kind'] + '_ready')
    if outcome in ('verified', 'source_blocked'):
        prefix = f'pages/page-{page:04d}'
        readable = ('# EN extraction review\n\nOutcome: ' + outcome + '\n\nCanonical report: ' +
                    p.relative(run, canonical_path) + '\n').encode()
        prepared_review = directory / 'readable-review.md'
        keep_bytes(prepared_review, readable)
        for name, source in [('en.json', view['header']['native_path']), ('corrections.md', view['header']['corrections_path']),
                             ('review.md', p.relative(run, prepared_review))]:
            p.require(source is not None, 'Missing reviewed corrections journal')
            rel = prefix + '/' + name
            files[rel] = dict(old=snapshot['files'][rel], new=sha256(p.path_for(run, source)), prepared=source)
        changed = snapshot['files'][prefix + '/en.json'] != view['header']['native_sha256']
        if changed:
            for name in ('ru.json', 'translation.json', 'coverage.json'):
                rel = prefix + '/' + name
                files[rel] = dict(old=snapshot['files'][rel], new=None, prepared=None)
        final.update(extraction_review='blocked' if outcome == 'source_blocked' else 'verified',
            reviewed_en_sha256=view['header']['native_sha256'], review_report_sha256=sha256(prepared_review),
            review_method='independent', extraction_review_schema=1, extraction_review_path=p.relative(run, canonical_path),
            extraction_review_sha256=sha256(canonical_path),
            extraction_critical_open=sum(f['status'] == 'open' and f['severity'] == 'critical' for f in report['findings']),
            extraction_major_open=sum(f['status'] == 'open' and f['severity'] == 'major' for f in report['findings']))
        blockers = [f for f in report['findings'] if f['status'] == 'open']
        pointer_only = all(f['target']['kind'] == 'field' and f['target']['pointer'] in view['inventory'] for f in blockers)
        if blockers and pointer_only:
            final['source_blocked_pointers'] = {f['target']['pointer']: f['explanation'] for f in blockers}
        else:
            final.pop('source_blocked_pointers', None)
        phase = 'en_source_blocked' if blockers and not pointer_only else 'waiting_en'
    return reset, final, files, phase, canonical_path


def stage(run, state, job, attempt, result_path, result_hash, view):
    p = api()
    directory = p.path_for(run, attempt['directory'])
    page = job['pages'][0]
    if job['kind'] == 'en_prepare':
        record = candidate.validate_candidate(run, p.read(result_path), view, job=job['id'], attempt=attempt['number'],
            candidate_path=directory / 'candidate.json', record_dir=directory / 'candidate-record',
            preparer_worker_id=attempt['worker_id'], findings=job['findings'])
        previous = [a.get('candidate_identity') for j in state['jobs'] for a in j['attempts']]
        identity = candidate_identity(view, record)
        p.require(identity not in previous, 'Repeated unadmitted candidate without new evidence')
        report = None
        outcome = 'candidate'
    else:
        base = p.read(p.path_for(run, job['base_report_path'])) if job.get('base_report_path') else None
        report = en.validate_report(p.read(result_path), view, job=job['id'], attempt=attempt['number'],
                                    worker_id=attempt['worker_id'], base=base)
        record = None
        outcome = report['outcome']
    snapshot = view['snapshot']
    old = snapshot['entries'][str(page)]
    reset, final, files, phase, canonical_path = publication(run, job, attempt, view, report, record)
    before = directory / 'before-en'
    durable_mkdir(before)
    for rel, item in files.items():
        if item['old'] is not None:
            saved = before / Path(rel).name
            keep_bytes(saved, p.path_for(run, rel).read_bytes())
            p.require(sha256(saved) == item['old'], 'Changed EN before image')
            item['before'] = p.relative(run, saved)
    keep_json(before / 'entry.json', old)
    ru_bindings_path = job.get('ru_bindings_path')
    if ru_bindings_path is None:
        original = dict(kind='native-en-ru-before-image', schema_version=1, page_no=page, entry=old,
                        files={f'pages/page-{page:04d}/{name}': snapshot['files'][f'pages/page-{page:04d}/{name}']
                               for name in ('ru.json', 'translation.json', 'coverage.json')})
        keep_json(before / 'ru-bindings.json', original)
        ru_bindings_path = p.relative(run, before / 'ru-bindings.json')
        ru_bindings_sha256 = sha256(before / 'ru-bindings.json')
    else:
        ru_bindings_sha256 = job['ru_bindings_sha256']
        check_ru_before(run, ru_bindings_path, ru_bindings_sha256, view)
    intent = dict(kind='en', schema_version=1, job=job['id'], attempt=attempt['number'],
                  source_sha256=state['source_sha256'], translation_rules_sha256=state['translation_rules_sha256'],
                  packet_id=job['packet_id'], result_path=p.relative(run, result_path), result_sha256=result_hash,
                  snapshot=snapshot, old_entry=old, revoked_entry=reset, final_entry=final,
                  files=files, report=report, candidate=record, outcome=outcome, phase=phase,
                  ru_bindings_path=ru_bindings_path, ru_bindings_sha256=ru_bindings_sha256,
                  report_path=p.relative(run, canonical_path) if report else None)
    keep_json(directory / 'commit.json', intent)
    return intent


def commit(run, state, job, attempt, intent):
    p = api()
    directory, document = p.attempt_inputs(run, job, attempt)
    page = job['pages'][0]
    p.require(intent['kind'] == 'en' and intent['job'] == job['id'] and intent['attempt'] == attempt['number'] and
              intent['packet_id'] == job['packet_id'] and intent['snapshot'] == document['snapshot'], 'Substituted EN intent')
    p.require(state['pages'][str(page)]['job_id'] == job['id'], 'EN job no longer owns page')
    p.require(job['state'] in p.ACTIVE, 'Only current active EN intent can commit')
    p.require(intent['result_path'] == p.relative(run, directory / 'reply.json') and
              sha256(directory / 'reply.json') == intent['result_sha256'], 'Changed EN result')
    intent_hash = sha256(directory / 'commit.json')
    p.require(attempt.get('commit_sha256', intent_hash) == intent_hash, 'Changed EN intent')
    view = p.read(directory / 'packet.json')
    p.require(intent['old_entry'] == view['snapshot']['entries'][str(page)], 'Changed EN before entry')
    p.require(p.read(directory / 'before-en/entry.json') == intent['old_entry'], 'Damaged EN before entry')
    expected_bindings_path = job.get('ru_bindings_path', p.relative(run, directory / 'before-en/ru-bindings.json'))
    p.require(intent['ru_bindings_path'] == expected_bindings_path and
              (not job.get('ru_bindings_path') or intent['ru_bindings_sha256'] == job['ru_bindings_sha256']),
              'Substituted original RU bindings')
    ru_before = check_ru_before(run, intent['ru_bindings_path'], intent['ru_bindings_sha256'], view)
    if not job.get('ru_bindings_path'):
        p.require(ru_before['entry'] == intent['old_entry'], 'Changed initial RU binding before-image')
    if intent['report'] is not None:
        base = p.read(p.path_for(run, job['base_report_path'])) if job.get('base_report_path') else None
        computed = en.validate_report(p.read(directory / 'reply.json'), view, job=job['id'], attempt=attempt['number'],
                                      worker_id=attempt['worker_id'], base=base)
        p.require(computed == intent['report'] and p.read(p.path_for(run, intent['report_path'])) == computed, 'Changed canonical EN report')
    reset, final, expected_files, phase, canonical_path = publication(run, job, attempt, view, intent['report'], intent['candidate'])
    for rel, item in expected_files.items():
        if item['old'] is not None:
            item['before'] = p.relative(run, directory / 'before-en' / Path(rel).name)
    p.require(intent['revoked_entry'] == reset and intent['final_entry'] == final and
              intent['files'] == expected_files and intent['phase'] == phase and
              intent['outcome'] == (intent['report']['outcome'] if intent['report'] else 'candidate') and
              intent['report_path'] == (p.relative(run, canonical_path) if intent['report'] else None),
              'Substituted EN publication plan')
    if intent['candidate'] is not None:
        p.require(job['kind'] == 'en_prepare' and intent['candidate']['preparer_worker_id'] == attempt['worker_id'] and
                  p.read(directory / 'candidate-record/candidate-record.json') == intent['candidate'], 'Substituted canonical candidate')
        computed_candidate = candidate.validate_candidate(run, p.read(directory / 'reply.json'), view,
            job=job['id'], attempt=attempt['number'], candidate_path=directory / 'candidate.json',
            record_dir=directory / 'candidate-record', preparer_worker_id=attempt['worker_id'], findings=job['findings'])
        p.require(computed_candidate == intent['candidate'], 'Changed prepared candidate authority')
    for rel, item in intent['files'].items():
        p.require(rel in view['snapshot']['files'] and item['old'] == view['snapshot']['files'][rel], 'Changed EN file precondition')
        if item['old'] is not None:
            p.require(p.digest(p.path_for(run, item['before'])) == item['old'], 'Damaged EN before image')
        if item['new'] is not None:
            p.require(p.digest(p.path_for(run, item['prepared'])) == item['new'], 'Damaged reviewed EN bytes')
    allowed = {rel: [item['old'], item['new']] for rel, item in intent['files'].items()}
    en.check_snapshot(run, intent['snapshot'], allowed_files=allowed, context_pages=job['context_pages'],
                      allowed_entries={str(page): [intent['old_entry'], intent['revoked_entry'], intent['final_entry']]})
    if attempt.get('validated_at') is None:
        attempt['validated_at'] = p.now()
    attempt['commit_sha256'] = intent_hash
    job['state'] = 'committing'
    p.save(run, state)
    manifest = p.read(run / 'manifest.json')
    manifest['pages'][str(page)] = intent['revoked_entry']
    durable_json(run / 'manifest.json', manifest)
    # Immutable history uses the existing per-page history namespace, preserving bindings too.
    if intent['files'] and any(item['new'] is None and item['old'] is not None for item in intent['files'].values()):
        history = run / f'pages/page-{page:04d}/translation-history' / ('en-' + job['id'] + f"-{attempt['number']:04d}")
        durable_mkdir(history)
        for rel, item in intent['files'].items():
            if Path(rel).name in ('ru.json', 'translation.json', 'coverage.json') and item['old'] is not None:
                destination = history / Path(rel).name
                data = p.path_for(run, item['before']).read_bytes()
                if destination.exists():
                    p.require(sha256(destination) == item['old'], 'Changed archived RU')
                else:
                    atomic_bytes(destination, data)
        old_manifest = history / 'bindings.json'
        if old_manifest.exists():
            p.require(p.read(old_manifest) == ru_before['entry'], 'Changed archived bindings')
        else:
            durable_json(old_manifest, ru_before['entry'])
        sync_directory(history)
    for rel, item in intent['files'].items():
        destination = p.path_for(run, rel)
        if p.digest(destination) != item['new']:
            if item['new'] is None:
                destination.unlink()
            else:
                atomic_bytes(destination, p.path_for(run, item['prepared']).read_bytes())
        sync_directory(destination.parent)
    manifest['pages'][str(page)] = intent['final_entry']
    durable_json(run / 'manifest.json', manifest)
    job.update(ru_bindings_path=intent['ru_bindings_path'], ru_bindings_sha256=intent['ru_bindings_sha256'])
    job['input_hashes'][intent['ru_bindings_path']] = intent['ru_bindings_sha256']
    if intent['candidate']:
        record = intent['candidate']
        attempt['candidate_identity'] = candidate_identity(view, record)
    if intent['report'] and intent['report']['complete'] and view['candidate']:
        # Resolve the prospective audit pointer without changing reviewed journal bytes.
        audit_path = p.path_for(run, view['candidate']['audit']['recheck_report_path'])
        if audit_path.exists():
            p.require(p.read(audit_path) == intent['report'], 'Conflicting candidate recheck report')
        else:
            p.immutable(audit_path, intent['report'])
    result = p.receipt(run, state, job, attempt, intent['result_sha256'], intent['phase'],
                       outcome=intent['outcome'], en_intent=p.relative(run, directory / 'commit.json'))
    state['pages'][str(page)]['en_sha256'] = p.digest(run / f'pages/page-{page:04d}/en.json')
    handoff(run, state, job, result)
    p.save(run, state)
    return result


def handoff(run, state, job, receipt):
    p = api()
    try:
        return _handoff(run, state, job, receipt)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        p.phases(state, job, 'needs_attention')
        job['error'] = str(exc)
        state['pages'][str(job['pages'][0])]['diagnostics'] = [str(exc)]


def _handoff(run, state, job, receipt):
    p = api()
    page = job['pages'][0]
    if state['pages'][str(page)]['job_id'] != job['id'] or any(j.get('predecessor') == job['id'] and j['kind'] in KINDS for j in state['jobs']):
        return
    intent = p.read(p.path_for(run, receipt['en_intent']))
    group = dict(context_pages=job['context_pages'], job_context=job['job_context'])
    view = p.read(p.job_path(run, job) / 'packet.json')
    extra = dict(predecessor=job['id'], regions=view['regions'], materials=view['materials'])
    extra.update(ru_bindings_path=intent['ru_bindings_path'], ru_bindings_sha256=intent['ru_bindings_sha256'])
    outcome = intent['outcome']
    if outcome == 'candidate':
        record = intent['candidate']
        extra.update(baseline_path=record['candidate_path'], corrections_path=record['corrections_path'],
                     candidate_record_path=str(Path(record['candidate_path']).with_name('candidate-record.json')))
        kind = 'en_recheck'
    elif outcome == 'extraction_errors':
        extra.update(baseline_path=view['header']['native_path'], corrections_path=view['header']['corrections_path'],
                     findings=intent['report']['findings'], finding_report_path=intent['report_path'])
        kind = 'en_prepare'
    elif outcome == 'incomplete':
        extra.update(baseline_path=view['header']['native_path'], corrections_path=view['header']['corrections_path'],
                     base_report_path=intent['report_path'])
        if job.get('candidate_record_path'):
            extra['candidate_record_path'] = job['candidate_record_path']
        materials = material_requests(run, view, intent['report'], p.path_for(run, job['attempts'][-1]['directory']) / 'crops')
        by_id = {item['id']: item for item in view['materials']}
        for item in materials:
            p.require(item['id'] not in by_id or by_id[item['id']] == item, 'Conflicting material ID')
            by_id[item['id']] = item
        extra['materials'] = list(by_id.values())
        kind = job['kind']
    else:
        return
    successor = new_job(run, state, kind, [page], group, job['translator_id'], **extra)
    p.phases(state, successor, kind + '_ready')


def replan_stale(run, state, job):
    """Restart the current scope without carrying stale coverage or candidates."""
    p = api()
    p.require(job['state'] == 'stale' and
              state['pages'][str(job['pages'][0])]['job_id'] == job['id'],
              'Cannot replace historical EN owner')
    root = p.job_path(run, job)
    p.require(sha256(root / 'packet.json') == job['packet_sha256'] and
              sha256(root / 'snapshot.json') == job['snapshot_sha256'], 'Damaged stale EN input')
    view = p.read(root / 'packet.json')
    p.require(view['snapshot'] == p.read(root / 'snapshot.json'), 'Substituted stale EN snapshot')
    original = {key: job[key] for key in ('ru_bindings_path', 'ru_bindings_sha256') if key in job}
    replacement = new_job(run, state, 'en_review', job['pages'],
                          dict(context_pages=job['context_pages'], job_context=job['job_context']),
                          job['translator_id'], predecessor=job['id'], regions=view['regions'], **original)
    p.phases(state, replacement, 'en_review_ready')
    return replacement


def retry(run, state, job, attempt, args):
    p = api()
    p.require(state['pages'][str(job['pages'][0])]['job_id'] == job['id'], 'Cannot retry historical EN owner')
    attempt['worker_stopped'] = True
    try:
        fresh_job(run, job)
    except (ValueError, OSError, KeyError):
        job.update(state='stale', error='EN inputs changed; fresh review required')
        replacement = replan_stale(run, state, job)
        p.save(run, state)
        return {'job': replacement['id'], 'state': 'ready', 'predecessor': job['id']}
    job.update(state='ready', retry_reason=args.reason, ready_at=p.now())
    p.phases(state, job, job['kind'] + '_ready')
    p.save(run, state)
    return {'job': job['id'], 'state': 'ready'}
