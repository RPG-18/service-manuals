"""Durable, explicitly driven translation queue for the current orchestrator session.

Workers own only their attempt outputs. All production writes and queue transitions
are serialized by the short-lived coordinator lock; no worker expiry is inferred.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout, nullcontext
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys

import tempfile
from scripts import manual_packet as packet
from scripts import manual_translation as translation
from scripts import manual_pipeline_en as en_queue
from scripts import manual_pipeline_events as completion_events
from scripts import manual_pipeline_metrics as pipeline_metrics
from scripts.docling_manual import _check_images, atomic_bytes, atomic_json, bind_reports, parse_pages, sha256
from scripts.manual_context import check_source, manifest_page_count
from scripts.manual_pipeline_io import durable_json, durable_mkdir, sync_directory, sync_tree_directories
from scripts.manual_review import _relative, check_rules, review_errors
from scripts.manual_review_context import CURRENT_FORMAT, ReviewContext

REVIEWER = 'openai-codex/gpt-6.1-sol'
TRANSLATOR = 'yandex-translate-v2'
KINDS = ('repair', 'review', 'postedit', 'en_recheck', 'en_prepare', 'en_review', 'draft')
ACTIVE = {'claimed', 'committing'}
TERMINAL = {'succeeded', 'failed', 'stale', 'cancelled'}
LIMITS = dict(api_workers=2, agent_workers=2, draft_max_pages=4, draft_max_bytes=32000,
              review_max_pages=4, review_max_bytes=64000, review_max_image_pixels=12000000)
# Approval fields retained in the immutable before/intent audit record.
APPROVAL = {'translator_id', 'reviewer_id', 'translation_review_method', 'translation_review_path',
            'translation_review_sha256', 'reviewed_ru_sha256', 'translation_status',
            'translation_review', 'critical_open', 'major_open'}


def now():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    return completion_events.timestamp(value, nullable=False)


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return sha256(path) if path.is_file() else None


def safe_root(value):
    path = Path(value)
    require('..' not in path.parts, 'Noncanonical RUN path')
    path = Path(os.path.abspath(path))
    require(not any(p.is_symlink() for p in (path, *path.parents)), 'Symlink in RUN path')
    require(path.is_dir(), 'RUN must exist')
    return path


def path_for(run, relative):
    return _relative(run, relative)


def relative(run, path):
    return path.relative_to(run).as_posix()


def read(path):
    require(not path.is_symlink(), f'Symlink input: {path}')
    return translation.load_json(path)


@contextmanager
def lock(path, message):
    try:
        import fcntl
    except ImportError as exc:
        raise ValueError('Pipeline requires fcntl on macOS or Linux') from exc
    require(not path.is_symlink(), f'Symlink lock: {path}')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(message) from exc
        yield
    finally:
        os.close(descriptor)


def publish(path, files, finish=None):
    def complete(tree):
        if finish:
            finish(tree)
        sync_tree_directories(tree)
    packet.publish(path, files, complete)
    sync_directory(path.parent)


def immutable(path, value):
    require(not os.path.lexists(path), f'Output must be new: {path}')
    durable_json(path, value)


def identity(run, state=None, full=False):
    manifest = read(path_for(run, 'manifest.json'))
    manifest_page_count(manifest)
    errors = check_rules(run, manifest, require=True)
    require(not errors, '; '.join(errors))
    if state is not None:
        require(all(state[key] == manifest.get(key) for key in
                    ('source_sha256', 'translation_rules_sha256')), 'Pipeline source/rules identity mismatch')
    if full:
        check_source(manifest)
    return manifest


def validate_state(state):
    require(isinstance(state, dict) and state.get('kind') == 'native-translation-pipeline'
            and type(state.get('schema_version')) is int and state['schema_version'] == 1,
            'Unsupported pipeline kind/schema_version')
    require(isinstance(state.get('groups'), list) and isinstance(state.get('pages'), dict)
            and isinstance(state.get('jobs'), list), 'Malformed pipeline state')
    require(set(state.get('limits', {})) == set(LIMITS) and
            all(type(n) is int and n > 0 for n in state['limits'].values()), 'Invalid pipeline limits')
    require(type(state.get('next_job_id')) is int and state['next_job_id'] > 0, 'Invalid next job ID')
    ids = set()
    for job in state['jobs']:
        require(re.fullmatch(r'job-[0-9]{6,}', job['id']) and job['id'] not in ids,
                'Invalid or duplicate job ID')
        ids.add(job['id'])
        require(job['kind'] in KINDS and job['state'] in ACTIVE | TERMINAL | {'ready'}, 'Invalid job state')
        require(isinstance(job['attempts'], list), 'Invalid attempts')
        for number, attempt in enumerate(job['attempts'], 1):
            require(type(attempt['number']) is int and attempt['number'] == number, 'Invalid attempt sequence')
    return state


@contextmanager
def coordinator(args, *, full=False):
    run = safe_root(args.run)
    directory = path_for(run, 'pipeline')
    require(directory.is_dir(), 'Pipeline is absent; use init')
    with lock(directory / '.lock', 'Pipeline coordinator is busy'):
        state = validate_state(read(path_for(run, 'pipeline/state.json')))
        manifest = identity(run, state, full=full)
        yield run, state, manifest


def save(run, state):
    durable_json(path_for(run, 'pipeline/state.json'), state)


def init(args):
    run = safe_root(args.run)
    limits = {key: getattr(args, key, default) for key, default in LIMITS.items()}
    require(all(type(value) is int and value > 0 for value in limits.values()), 'Limits must be positive integers')
    manifest = identity(run, full=True)
    directory = path_for(run, 'pipeline')
    require(not os.path.lexists(directory), 'Pipeline already exists; use resume')
    state = dict(kind='native-translation-pipeline', schema_version=1,
                 source_sha256=manifest['source_sha256'], translation_rules_sha256=manifest['translation_rules_sha256'],
                 limits=limits, groups=[], pages={}, jobs=[], next_job_id=1, diagnostics=[], created_at=now())
    publish(directory, {'state.json': state}, lambda tree: (tree / 'jobs').mkdir())
    return state


def enqueue(args):
    with coordinator(args) as (run, state, manifest):
        require(isinstance(args.pages, str) and bool(args.pages.strip()), '--pages is required')
        count = manifest_page_count(manifest)
        pages = parse_pages(args.pages, count)
        context = parse_pages(args.context_pages, count) if args.context_pages is not None else []
        require(pages and not set(pages) & set(context), 'Context pages cannot be targets')
        job_context = {key: getattr(args, key, None) for key in ('model', 'edition', 'market', 'section')}
        require(job_context['section'] is None or bool(job_context['section'].strip()), '--section must not be empty')
        group = dict(pages=pages, context_pages=context, job_context=job_context)
        with_en = getattr(args, 'with_en', False)
        regions = en_queue.regions_file(args, pages)
        require(with_en or not regions, '--en-regions requires --with-en')
        for old in state['groups']:
            if all(old[key] == group[key] for key in group):
                if with_en and not old.get('with_en'):
                    require(not conflicts(pages, context, reservations(state)), 'Group upgrade dependencies are reserved')
                    old.update(with_en=True, en_regions=regions)
                    save(run, state)
                    return {'group': old}
                require(not regions or old.get('en_regions', {}) == regions, 'Change EN scope through rereview --stage en')
                return {'group': old, 'idempotent': True}
            require(not set(old['pages']) & set(pages), 'Overlapping or differently configured group')
        if with_en:
            group.update(with_en=True, en_regions=regions)
        state['groups'].append(group)
        for page in pages:
            state['pages'][str(page)] = dict(phase='waiting_en', en_sha256=None, job_id=None,
                                             diagnostics=[], translator_id=None, ru_history=[])
        save(run, state)
        return {'group': group}


def rereview(args):
    """Schedule a fresh review without rewriting accepted reports or RU."""
    require(isinstance(args.reason, str) and args.reason.strip(), '--reason must not be empty')
    with coordinator(args) as (run, state, manifest):
        count = manifest_page_count(manifest)
        pages = parse_pages(args.pages, count)
        context = parse_pages(args.context_pages, count) if args.context_pages is not None else []
        require(pages and not set(pages) & set(context), 'Context pages cannot be targets')
        require(not conflicts(pages, context, reservations(state)), 'Pages are reserved by active workers')
        if getattr(args, 'stage', 'ru') == 'en':
            return en_queue.rereview(run, state, manifest, args, pages, context)
        for page in pages + context:
            record = state['pages'].get(str(page))
            require(record is not None and record['phase'] in {'verified', 'source_blocked'},
                    f'Page {page}: rereview requires a completed review')
            require(record['en_sha256'] == digest(path_for(run, f'pages/page-{page:04d}/en.json')),
                    f'Page {page}: reviewed EN changed')
        jobs = {job['id']: job for job in state['jobs']}
        previous = [jobs[state['pages'][str(p)]['job_id']] for p in pages]
        require(all(j['kind'] == 'review' and j['state'] == 'succeeded' for j in previous),
                'Rereview requires accepted predecessor reviews')
        metadata = previous[0]['job_context']
        translator = previous[0]['translator_id']
        require(all(j['job_context'] == metadata and j['translator_id'] == translator for j in previous),
                'Rereview targets must share job context and translator')
        require(all(manifest['pages'][str(p)].get('translator_id') == translator for p in pages),
                'Rereview translator attribution changed')
        group = dict(context_pages=context, job_context=metadata)
        job = new_job(run, state, 'review', pages, group, translator,
                      rereview_reason=args.reason,
                      review_predecessors=list(dict.fromkeys(j['id'] for j in previous)))
        phases(state, job, 'review_ready')
        save(run, state)
        return {'job': job['id'], 'state': job['state'], 'pages': pages, 'context_pages': context}


def reservations(state):
    return [(job, set(job['pages']), set(job['context_pages'])) for job in state['jobs'] if job['state'] in ACTIVE]


def conflicts(pages, context, reservations_):
    w, r = set(pages), set(context)
    return any(w & (ow | ore) or r & ow for _, ow, ore in reservations_)


def options(run, job, *, role=None):
    return argparse.Namespace(run=run, pages=packet.format_page_ranges(job['pages']),
        context_pages=packet.format_page_ranges(job['context_pages']) or None,
        reuse_pages=None, reuse_all=False, draft=job['kind'] == 'repair',
        translator_id=job.get('translator_id'), reviewer_id=REVIEWER, method='independent',
        **job['job_context'])


def build(run, job):
    args = options(run, job)
    if job['kind'] == 'review' and 'packet_sha256' in job:
        # Reproduce every published review, including failed/ready retries.
        path = job_path(run, job) / 'packet.json'
        require(sha256(path) == job['packet_sha256'], 'Damaged job packet')
        args.context_format = read(path)['header']['review_context']['format']
    _, view, states = packet._build_packet(args, 'review' if job['kind'] == 'review' else 'translate')
    return view, states


def snapshot(run, job, states, *, manifest=None, check_prepared=False):
    if manifest is None:
        manifest = read(path_for(run, 'manifest.json'))
    files, entries = {}, {}
    for page, page_state in states.items():
        entry = manifest['pages'][str(page)]
        entries[str(page)] = entry
        directory = path_for(run, f'pages/page-{page:04d}')
        shown, evidence = packet.materials(run, directory, entry, manifest, job['kind'] == 'review')
        if check_prepared:
            require(entry == page_state['entry'], f'Stale manifest dependency: page {page}')
            require(evidence == page_state['evidence'], f'Stale evidence map: page {page}')
        paths = [directory / f'{key}.json' for key in ('en', 'ru', 'translation', 'coverage')]
        for key, value in shown.items():
            if key == 'crops':
                paths.extend(Path(crop['path']) for crop in value if crop['path'])
            elif isinstance(value, str):
                paths.append(Path(value))
        for path in paths:
            rel = relative(run, path)
            files[rel] = digest(path_for(run, rel))
        if check_prepared:
            revision = page_state['revision']
            for key in ('en', 'ru', 'translation', 'coverage'):
                rel = relative(run, directory / f'{key}.json')
                require(files[rel] == revision[f'{key}_sha256'], f'Stale dependency: {rel}')
            # Only external ImageRefs can have changed independently of the
            # already validated EN/RU bytes. Canonical admission also binds
            # dependencies beyond the visible packet materials.
            for name in ('en.json', 'ru.json'):
                path = directory / name
                errors = _check_images(read(path), path, run, image_encoding=manifest.get('image_encoding'),
                                       external_only=True)
                require(not errors, '; '.join(errors))
            from scripts.manual_en import review_errors as en_review_errors
            errors = en_review_errors(run, manifest, entry, allow_pointer_blocked=True)
            require(not errors, '; '.join(errors))
    return dict(files=files, entries=entries, inputs=job.get('input_hashes', {}),
                states={str(p): {k: v[k] for k in ('revision', 'evidence')} for p, v in states.items()})


def check_snapshot(run, recorded, allowed=None, entry_allowed=None):
    manifest = read(path_for(run, 'manifest.json'))
    for rel, expected in recorded.get('inputs', {}).items():
        require(digest(path_for(run, rel)) == expected, f'Stale predecessor result: {rel}')
    for page, expected in recorded['entries'].items():
        permitted_entries = entry_allowed.get(page, [expected]) if entry_allowed else [expected]
        require(manifest['pages'][page] in permitted_entries, f'Stale manifest dependency: page {page}')
        directory, entry, en, _, _, rules = translation._gate(run, int(page))
        _, evidence = packet.materials(run, directory, entry, manifest, False)
        prior = recorded['states'][page]
        require(evidence == prior['evidence'], f'Stale evidence map: page {page}')
        require(prior['revision']['en_sha256'] == en and
                prior['revision']['translation_rules_sha256'] == rules, f'Stale revision: page {page}')
    for rel, expected in recorded['files'].items():
        actual = digest(path_for(run, rel))
        permitted = allowed.get(rel, [expected]) if allowed else [expected]
        require(actual in permitted, f'Stale dependency: {rel}')


def verification_fingerprint(run, manifest, page):
    entry = manifest['pages'][str(page)]
    directory = path_for(run, f'pages/page-{page:04d}')
    _, evidence = packet.materials(run, directory, entry, manifest, False)
    report = entry.get('translation_review_path')
    proof = dict(entry=entry, evidence=evidence,
                 files={key: digest(path_for(run, relative(run, directory / f'{key}.json')))
                        for key in ('en', 'ru', 'translation', 'coverage')},
                 report=digest(path_for(run, report)) if report else None)
    return hashlib.sha256(packet.encoded(proof)).hexdigest()


def refresh(run, state, manifest):
    reserved = reservations(state)
    protected = set().union(*(w | r for _, w, r in reserved)) if reserved else set()
    registered = sorted({p for g in state['groups'] for p in g['pages'] + g['context_pages']})
    jobs = {}
    pending_review_pages, pending_review_context = set(), set()
    for job in state['jobs']:
        jobs[job['id']] = job
        if job['kind'] == 'review' and job['state'] == 'ready':
            pending_review_pages.update(job['pages'])
            pending_review_context.update(job['context_pages'])
    readiness = {}
    for page in registered:
        record = state['pages'].get(str(page))
        entry = manifest['pages'][str(page)]
        en = path_for(run, f'pages/page-{page:04d}/en.json')
        current = digest(en)
        if en_queue.refresh_page(run, state, manifest, page, record, protected):
            readiness[page] = False
            continue
        translator_changed = (record is not None and record['phase'] == 'review_ready'
                              and record.get('translator_id') != entry.get('translator_id'))
        try:
            if current is None or entry.get('extraction_review') not in {'verified', 'blocked'}:
                phase, diagnostics = 'waiting_en', ['Awaiting reviewed EN']
            else:
                translation._gate(run, page, manifest=manifest)
                if page in protected:
                    readiness[page] = True
                    continue
                verification_changed = record is not None and record['phase'] == 'verified' and \
                    verification_fingerprint(run, manifest, page) != record.get('verified_fingerprint')
                # Ready reviews have no running worker to retry. A verified
                # context may also recover, but never retry its stopped worker.
                current_job = jobs.get(record.get('job_id')) if record is not None else None
                recheck_context = (page in pending_review_context
                                   and entry.get('translation_status') == 'verified'
                                   and entry.get('translation_review') == 'verified'
                                   and record is not None
                                   and (record.get('job_id') is None
                                        or (current_job is not None
                                            and current_job['kind'] == 'review'
                                            and current_job['state'] == 'succeeded')))
                recheck_review = (record is not None and record['phase'] == 'needs_attention'
                                  and (page in pending_review_pages or recheck_context))
                if (record is None or record['en_sha256'] != current or record['phase'] == 'waiting_en'
                        or verification_changed or translator_changed or recheck_review):
                    prior_coverage = en.parent / 'coverage.json'
                    superseded = prior_coverage.is_file() and read(prior_coverage).get('en_sha256') != current
                    translation.inventory_page(run, page)
                    sync_directory(en.parent)
                    if (en.parent / 'ru.json').is_file() and not superseded:
                        allowed = {f'{p}: blocked: {r}' for p, r in entry.get('source_blocked_pointers', {}).items()}
                        errors = [e for e in translation.validate_translation(run, page) if e not in allowed]
                        require(not errors, '; '.join(errors))
                        require(isinstance(entry.get('translator_id'), str) and entry['translator_id'].strip(),
                                'Existing RU has no confirmed translator identity')
                        phase = 'verified' if not review_errors(run, manifest, entry) else 'review_ready'
                        if phase == 'verified' and record is not None:
                            record['verified_fingerprint'] = verification_fingerprint(run, manifest, page)
                    else:
                        phase = 'draft_ready'
                    diagnostics = []
                else:
                    phase, diagnostics = record['phase'], record['diagnostics']
            readiness[page] = phase not in {'waiting_en', 'needs_attention'}
        except (ValueError, OSError, KeyError, TypeError) as exc:
            phase, diagnostics = 'needs_attention', [str(exc)]
            readiness[page] = False
        if record is not None and page in protected and not readiness[page]:
            record.update(phase=phase, diagnostics=diagnostics)
        if record is not None and page not in protected:
            changed = record['en_sha256'] != current
            if (changed or record['en_sha256'] is None or record['phase'] != phase
                    or phase in {'waiting_en', 'needs_attention'} or translator_changed):
                record.update(phase=phase, en_sha256=current, diagnostics=diagnostics)
                if changed:
                    record['job_id'] = None
                    record['ru_history'] = []
                record['translator_id'] = entry.get('translator_id') if phase != 'draft_ready' else TRANSLATOR
                record.setdefault('ready_at', now())
    return readiness


def job_path(run, job):
    return path_for(run, f"pipeline/jobs/{job['id']}")


def new_job(run, state, kind, pages, group, translator, *, prepared=None, expected_packet_id=None, **extra):
    require(prepared is None or kind == 'review', 'Only planned review jobs can reuse packets')
    if kind in en_queue.KINDS:
        return en_queue.new_job(run, state, kind, pages, group, translator, **extra)
    while True:
        identifier = f"job-{state['next_job_id']:06d}"
        state['next_job_id'] += 1
        if not os.path.lexists(path_for(run, f'pipeline/jobs/{identifier}')):
            break
    job = dict(id=identifier, kind=kind, pages=pages, context_pages=group['context_pages'],
               job_context=group['job_context'], translator_id=translator, state='ready',
               attempts=[], created_at=now(), **extra)
    inputs = {}
    for key in ('draft_path', 'findings_path'):
        if key in job:
            source = path_for(run, job[key])
            value = digest(source)
            require(value is not None, f'Missing predecessor result: {source}')
            authorities = [a for j in state['jobs'] if j['state'] == 'succeeded' for a in j['attempts']
                           if job[key] == f"{a['directory']}/{'draft.json' if j['kind'] == 'draft' else 'reply.json'}"]
            require(authorities and any(a.get('result_sha256') == value for a in authorities),
                    'Changed accepted predecessor result')
            inputs[job[key]] = value
    job['input_hashes'] = inputs
    if prepared is None:
        view, states = build(run, job)
        snap = snapshot(run, job, states)
    else:
        view, states = prepared
        header = view['header']
        manifest = identity(run, state)
        require([v['page'] for v in view['pages']] == pages
                and [v['page'] for v in view['context_pages']] == group['context_pages']
                and set(states) == set(pages + group['context_pages'])
                and header['role'] == 'review' and header['version'] == 2
                and header['review_context']['format'] == CURRENT_FORMAT
                and header['job_context'] == group['job_context']
                and header['review'] == packet.review_identity(options(run, job))
                and header['rules'] == str(path_for(run, manifest['translation_rules_snapshot']))
                and header['rules_sha256'] == state['translation_rules_sha256']
                and header['packet_id'] == expected_packet_id
                and header['packet_id'] == packet.review_packet_id(view, manifest['source_sha256'], states),
                'Review planner packet mismatch')
        snap = snapshot(run, job, states, manifest=manifest, check_prepared=True)
    if kind == 'review':
        job['context_format'] = view['header']['review_context']['format']
        job['baseline_vector'] = dict(pages=pages,
            en=[states[p]['revision']['en_sha256'] for p in pages],
            rules=state['translation_rules_sha256'],
            ru=[states[p]['revision']['ru_sha256'] for p in pages])
        size = len(packet.encoded(view))
        pixels = sum(image['width'] * image['height'] for image in view['images'])
        job['exceeded'] = [key for key, actual, maximum in (
            ('max_pages', len(pages), state['limits']['review_max_pages']),
            ('max_bytes', size, state['limits']['review_max_bytes']),
            ('max_image_pixels', pixels, state['limits']['review_max_image_pixels'])) if actual > maximum]
        job['oversized'] = bool(job['exceeded'])
        job['estimated_bytes'] = size
    files = {'packet.json': view, 'snapshot.json': snap}
    publish(job_path(run, job), files)
    job.update(packet_id=view['header']['packet_id'], packet_sha256=sha256(job_path(run, job) / 'packet.json'),
               snapshot_sha256=sha256(job_path(run, job) / 'snapshot.json'))
    job['ready_at'] = now()
    state['jobs'].append(job)
    for page in pages:
        state['pages'][str(page)]['job_id'] = identifier
    return job


def check_job_files(run, job):
    directory = job_path(run, job)
    require(sha256(path_for(run, relative(run, directory / 'packet.json'))) == job['packet_sha256'], 'Damaged job packet')
    require(sha256(path_for(run, relative(run, directory / 'snapshot.json'))) == job['snapshot_sha256'], 'Damaged job snapshot')
    return directory


def fresh_job(run, job):
    if job['kind'] in en_queue.KINDS:
        return en_queue.fresh_job(run, job)
    directory = check_job_files(run, job)
    view, states = build(run, job)
    require(view['header']['packet_id'] == job['packet_id'], 'Stale packet inputs')
    recorded = read(directory / 'snapshot.json')
    check_snapshot(run, recorded)
    return view, states, recorded


def chunks(pages, maximum, section):
    current = []
    for page in pages:
        if current and (not section or len(current) == maximum or page != current[-1] + 1):
            yield current
            current = []
        current.append(page)
    if current:
        yield current


def plan_ready(run, state, readiness):
    en_queue.plan_ready(run, state, readiness)
    # Ordinary old projections may be regrouped, but a repaired packet must
    # receive a whole-packet re-review with its original targets and context.
    jobs = {job['id']: job for job in state['jobs']}
    reserved = reservations(state)
    for job in list(state['jobs']):
        if (job['kind'] == 'review' and job['state'] == 'ready'
                and job.get('context_format', 'compact-review-v2') != CURRENT_FORMAT):
            predecessor = jobs.get(job.get('predecessor'))
            if predecessor is not None and predecessor['kind'] == 'repair':
                if conflicts(job['pages'], job['context_pages'], reserved):
                    job['error'] = 'Repaired packet dependencies are reserved'
                    continue
                try:
                    require(all(readiness.get(p) for p in job['pages']),
                            'Awaiting ready targets for repaired packet')
                    path = job_path(run, job) / 'snapshot.json'
                    require(sha256(path) == job['snapshot_sha256'], 'Damaged job snapshot')
                    recorded = read(path)
                    if any(recorded['states'][str(p)]['revision']['en_sha256']
                           != state['pages'][str(p)]['en_sha256'] for p in job['pages']):
                        job.update(state='stale', error='Reviewed EN changed; replanning')
                        continue
                    require(all(readiness.get(p) for p in job['context_pages']),
                            'Awaiting ready context for repaired packet')
                    translators = {state['pages'][str(p)]['translator_id'] for p in job['pages']}
                    require(len(translators) == 1, 'Repaired packet has inconsistent translator attribution')
                    new_job(run, state, 'review', job['pages'],
                            dict(context_pages=job['context_pages'], job_context=job['job_context']),
                            next(iter(translators)), predecessor=predecessor['id'])
                except (ValueError, OSError, KeyError) as exc:
                    job['error'] = str(exc)
                    for page in job['pages']:
                        state['pages'][str(page)]['diagnostics'] = [str(exc)]
                    continue
                for page in job['pages']:
                    state['pages'][str(page)]['diagnostics'] = []
            else:
                if conflicts(job['pages'], job['context_pages'], reserved):
                    job['error'] = 'Review migration dependencies are reserved'
                    continue
                if not all(readiness.get(p) for p in job['pages'] + job['context_pages']):
                    job['error'] = 'Awaiting ready targets and context for review migration'
                    continue
            job.update(state='stale', error='Review context format changed; replanning')
    # Repair missing hand-offs after a crash between receipt and registration.
    for previous in list(state['jobs']):
        if (previous['state'] != 'succeeded'
                or any(state['pages'][str(p)]['job_id'] != previous['id'] for p in previous['pages'])
                or any(j.get('predecessor') == previous['id'] for j in state['jobs'])):
            continue
        phases_ = {state['pages'][str(p)]['phase'] for p in previous['pages']}
        old_attempt = previous['attempts'][-1]
        if previous['kind'] == 'draft' and phases_ == {'postedit_ready'}:
            followup(run, state, previous, 'postedit',
                     draft_path=f"{old_attempt['directory']}/draft.json", predecessor=previous['id'])
        elif previous['kind'] == 'review' and phases_ == {'repair_ready'}:
            followup(run, state, previous, 'repair',
                     findings_path=f"{old_attempt['directory']}/reply.json", predecessor=previous['id'])
        elif previous['kind'] == 'repair' and phases_ == {'review_ready'}:
            followup(run, state, previous, 'review', predecessor=previous['id'])
    occupied = {p for job in state['jobs'] if job['state'] in ACTIVE | {'ready'} for p in job['pages']}
    for group in state['groups']:
        for kind, phase in [('review', 'review_ready'), ('draft', 'draft_ready')]:
            candidates = [p for p in group['pages'] if p not in occupied and
                          state['pages'][str(p)]['phase'] == phase and
                          not conflicts([p], group['context_pages'], reserved)]
            if not candidates or not all(readiness.get(p) for p in group['context_pages']):
                continue
            identities = list(dict.fromkeys(state['pages'][str(p)]['translator_id'] for p in candidates))
            for translator in identities:
                pages = [p for p in candidates if state['pages'][str(p)]['translator_id'] == translator]
                try:
                    if kind == 'review':
                        prototype = dict(group, kind=kind, translator_id=translator)
                        prototype['pages'] = pages
                        args = options(run, prototype)
                        args.max_pages = state['limits']['review_max_pages']
                        args.max_bytes = state['limits']['review_max_bytes']
                        args.max_image_pixels = state['limits']['review_max_image_pixels']
                        args.output = None
                        plan, prepared = packet.prepare_review_batches(args)
                        for batch in plan['batches']:
                            targets = parse_pages(batch['pages'], manifest_page_count(read(run / 'manifest.json')))
                            packet_id = batch['packet_id']
                            new_job(run, state, kind, targets, group, translator,
                                    prepared=prepared.pop(packet_id), expected_packet_id=packet_id,
                                    oversized=batch['oversized'], exceeded=batch['exceeded'],
                                    estimated_bytes=batch['encoded_bytes'])
                            occupied.update(targets)
                    else:
                        for chunk in chunks(pages, state['limits']['draft_max_pages'], group['job_context']['section']):
                            for batch in packet.plan_batches(run, packet.format_page_ranges(chunk),
                                                            state['limits']['draft_max_bytes'])['batches']:
                                targets = parse_pages(batch['pages'], manifest_page_count(read(run / 'manifest.json')))
                                exceeded = ['draft_max_bytes'] if batch['estimated_chars'] > state['limits']['draft_max_bytes'] else []
                                new_job(run, state, kind, targets, group, TRANSLATOR,
                                        wire_format=packet.YANDEX_WIRE_FORMAT,
                                        oversized=bool(exceeded), exceeded=exceeded,
                                        estimated_bytes=batch['estimated_chars'])
                    occupied.update(pages)
                except (ValueError, OSError) as exc:
                    for p in pages:
                        state['pages'][str(p)]['diagnostics'] = [str(exc)]


def assignment(run, job, number, owner):
    directory = job_path(run, job) / f'attempt-{number:04d}'
    result = dict(kind=job['kind'], job=job['id'], attempt=number, pages=job['pages'],
        context_pages=job['context_pages'], job_context=job['job_context'], packet_id=job['packet_id'],
        packet_path=str(directory / 'packet.json'), reply_path=str(directory / 'reply.json'),
        rules_path=read(job_path(run, job) / 'packet.json')['header']['rules'],
        actor='manual-review' if job['kind'] == 'review' else 'task',
        oversized=job.get('oversized', False), exceeded=job.get('exceeded', []), owner=owner)
    if job['kind'] == 'draft':
        result['actor'] = TRANSLATOR
        result['draft_path'] = str(directory / 'draft.json')
        if 'wire_format' in job:
            result['wire_format'] = job['wire_format']
        result['argv'] = [sys.executable, '-B', '-m', 'scripts.manual_pipeline', 'run-draft',
                          '--run', str(run), '--job', job['id'], '--attempt', str(number)]
    for key in ('draft_path', 'findings_path'):
        if key in job:
            result[key] = str(path_for(run, job[key]))
    result['snapshot'] = read(job_path(run, job) / 'snapshot.json')
    if job['kind'] in en_queue.KINDS:
        result = en_queue.assignment(run, job, number, owner, result)
    return directory, result


def postedit_paths(run, job):
    if job['kind'] == 'postedit':
        return dict(draft_path=path_for(run, job['draft_path']))
    return dict(findings_path=path_for(run, job['findings_path']))


def check_context_binding(value, run, job, view, recorded):
    """Authenticate published context against historical, not live, dependencies."""
    require(isinstance(value, dict), 'Damaged postedit context')
    expected = {}
    for key in ('draft_path', 'findings_path'):
        if key in job:
            rel = job[key]
            require(recorded['inputs'].get(rel) == job['input_hashes'][rel],
                    'Damaged postedit context')
            expected[str(path_for(run, rel))] = recorded['inputs'][rel]
    pages = job['context_pages'] + (job['pages'] if job['kind'] == 'repair' else [])
    for page in pages:
        rel = f'pages/page-{page:04d}/ru.json'
        expected[str(path_for(run, rel))] = recorded['files'][rel]
    require(value.get('kind') == 'native-postedit-context' and value.get('schema_version') == 1
            and value.get('mode') == ('draft' if job['kind'] == 'postedit' else 'current_ru')
            and value.get('packet_id') == job['packet_id']
            and value.get('rules') == view['header']['rules']
            and all(value.get('rules_sha256') == item['revision']['translation_rules_sha256']
                    for item in recorded['states'].values())
            and value.get('inputs') == expected, 'Damaged postedit context')


def dispatch(args):
    with coordinator(args) as (run, state, manifest):
        return _dispatch_locked(args, run, state, manifest)


def _dispatch_locked(args, run, state, manifest):
    require(isinstance(args.owner, str) and bool(args.owner.strip()), '--owner must not be empty')
    require(all(type(getattr(args, key)) is int and getattr(args, key) >= 0 for key in ('agent_slots', 'api_slots')),
            'Slots must be nonnegative integers')
    with nullcontext((run, state, manifest)) as (run, state, manifest):
        require(not any(j['state'] == 'committing' or
                        (j['state'] in ACTIVE and j['attempts'] and intent_for(run, j, j['attempts'][-1]))
                        for j in state['jobs']), 'Unfinished commit; use resume')
        for active_job, _, _ in reservations(state):
            try:
                attempt_inputs(run, active_job, active_job['attempts'][-1])
                if not intent_for(run, active_job, active_job['attempts'][-1]):
                    fresh_job(run, active_job)
            except (ValueError, OSError, KeyError) as exc:
                active_job['error'] = str(exc)
                phases(state, active_job, 'needs_attention')
                for page in active_job['pages']:
                    state['pages'][str(page)]['diagnostics'] = [str(exc)]
        readiness = refresh(run, state, manifest)
        plan_ready(run, state, readiness)
        active = reservations(state)
        api = min(args.api_slots, max(0, state['limits']['api_workers'] - sum(j['kind'] == 'draft' for j, _, _ in active)))
        agents = min(args.agent_slots, max(0, state['limits']['agent_workers'] - sum(j['kind'] != 'draft' for j, _, _ in active)))
        assignments = []
        selectors = {}
        order = {p: i for i, g in enumerate(state['groups']) for p in g['pages']}
        pending = sorted(state['jobs'], key=lambda j: (KINDS.index(j['kind']), order[j['pages'][0]], j['pages'][0]))
        for job in pending:
            if job['state'] != 'ready' or conflicts(job['pages'], job['context_pages'], active):
                continue
            if job.get('retry_not_before') and datetime.now(timezone.utc) < timestamp(job['retry_not_before']):
                continue
            # A deferred legacy repair review still owns its exact scope;
            # do not send it through generic stale-input rebatching.
            if (job['kind'] == 'review'
                    and job.get('context_format', 'compact-review-v2') != CURRENT_FORMAT):
                continue
            if not (api if job['kind'] == 'draft' else agents):
                continue
            try:
                view, states, recorded = fresh_job(run, job)
            except (ValueError, OSError, KeyError) as exc:
                job.update(state='stale', error=str(exc))
                if job['kind'] in en_queue.KINDS:
                    try:
                        replacement = en_queue.replan_stale(run, state, job)
                        pending.append(replacement)
                    except (ValueError, OSError, KeyError) as changed:
                        phases(state, job, 'needs_attention')
                        state['pages'][str(job['pages'][0])]['diagnostics'] = [str(changed)]
                    continue
                try:
                    old_snapshot = read(job_path(run, job) / 'snapshot.json')
                    require(sha256(job_path(run, job) / 'snapshot.json') == job['snapshot_sha256'], 'Damaged job snapshot')
                    require(sha256(job_path(run, job) / 'packet.json') == job['packet_sha256'], 'Damaged job packet')
                    for rel, expected in job.get('input_hashes', {}).items():
                        require(digest(path_for(run, rel)) == expected, f'Stale predecessor result: {rel}')
                    for page in job['pages']:
                        record = state['pages'][str(page)]
                        ru_rel = f'pages/page-{page:04d}/ru.json'
                        # Current reviewed EN may already have been inventoried
                        # by refresh; do not bootstrap its retained stale RU.
                        new_en = old_snapshot['states'][str(page)]['revision']['en_sha256'] != record['en_sha256']
                        no_ru = digest(path_for(run, ru_rel)) is None
                        if record['phase'] == 'draft_ready' and (new_en or no_ru):
                            continue
                        if job['kind'] == 'postedit' and no_ru:
                            record.update(phase='draft_ready', translator_id=TRANSLATOR)
                        else:
                            record['en_sha256'] = None
                    ready_now = refresh(run, state, read(run / 'manifest.json'))
                    known = {candidate['id'] for candidate in state['jobs']}
                    plan_ready(run, state, ready_now)
                    pending.extend(candidate for candidate in state['jobs'] if candidate['id'] not in known)
                except (ValueError, OSError, KeyError) as changed:
                    for page in job['pages']:
                        state['pages'][str(page)].update(phase='needs_attention', diagnostics=[str(changed)])
                continue
            number = len(job['attempts']) + 1
            directory, document = assignment(run, job, number, args.owner)
            if os.path.lexists(directory):
                # This directory was published before a claim state checkpoint;
                # stdout was never delivered, so no worker owns it. Preserve it
                # and move the work to a fresh job, not a reused attempt path.
                old_job = job
                old_job.update(state='cancelled', error='Orphan attempt preserved')
                extras = {key: old_job[key] for key in
                          ('draft_path', 'findings_path', 'predecessor', 'oversized', 'exceeded', 'estimated_bytes',
                           'wire_format')
                          if key in old_job}
                replacement_kind = old_job['kind']
                if old_job['kind'] in en_queue.KINDS:
                    extras = {key: old_job[key] for key in
                        ('regions', 'baseline_path', 'corrections_path', 'base_report_path',
                         'candidate_record_path', 'finding_report_path', 'materials', 'findings',
                         'ru_bindings_path', 'ru_bindings_sha256') if key in old_job}
                    extras['predecessor'] = old_job['id']
                job = new_job(run, state, replacement_kind, old_job['pages'],
                              dict(context_pages=old_job['context_pages'], job_context=old_job['job_context']),
                              old_job['translator_id'], **extras)
                number = 1
                directory, document = assignment(run, job, number, args.owner)
                view, states, recorded = fresh_job(run, job)
            files = {'packet.json': view}
            finish = None
            if job['kind'] in ('postedit', 'repair'):
                rules_hash = next(iter(states.values()))['revision']['translation_rules_sha256']
                selector = selectors.get(rules_hash)
                if selector is None:
                    selector = ReviewContext(Path(view['header']['rules']).read_bytes().decode('utf-8'))
                    selectors[rules_hash] = selector
                context = packet.build_postedit_context(run, view, states,
                                                       selector=selector, **postedit_paths(run, job))
                check_context_binding(context, run, job, view, recorded)
                files['postedit-context.json'] = context
                def finish(tree):
                    document.update(context_path=str(directory / 'postedit-context.json'),
                                    context_sha256=sha256(tree / 'postedit-context.json'))
                    atomic_json(tree / 'assignment.json', document)
            else:
                files['assignment.json'] = document
            publish(directory, files, finish)
            attempt = dict(number=number, owner=args.owner, worker_id=None, actor_id=None,
                           directory=relative(run, directory), claimed_at=now(),
                           packet_id=job['packet_id'], assignment_sha256=sha256(directory / 'assignment.json'),
                           packet_sha256=sha256(directory / 'packet.json'))
            attempt.update(ready_at=job.get('ready_at'), worker_completed_at=None, first_collect_at=None,
                           validated_at=None, accepted_at=None, admitted_at=None,
                           retry_not_before=None, retry_delay_recorded_at=None)
            job['attempts'].append(attempt)
            job['state'] = 'claimed'
            for page in job['pages']:
                state['pages'][str(page)].update(phase='active', job_id=job['id'])
            active.append((job, set(job['pages']), set(job['context_pages'])))
            if job['kind'] == 'draft':
                api -= 1
            else:
                agents -= 1
            assignments.append(document)
        save(run, state)
        return {'assignments': assignments, 'pages': state['pages']}


def selected(state, args):
    matches = [job for job in state['jobs'] if job['id'] == args.job]
    require(len(matches) == 1, 'Unknown job')
    job = matches[0]
    require(job['attempts'], 'Job has no attempt')
    attempt = job['attempts'][-1]
    if hasattr(args, 'attempt'):
        require(type(args.attempt) is int and args.attempt == attempt['number'], 'Only the latest exact attempt is allowed')
    return job, attempt


def attempt_inputs(run, job, attempt):
    directory = path_for(run, attempt['directory'])
    require(directory == job_path(run, job) / f"attempt-{attempt['number']:04d}", 'Wrong attempt directory')
    require(sha256(path_for(run, relative(run, directory / 'assignment.json'))) == attempt['assignment_sha256'],
            'Damaged assignment')
    require(sha256(path_for(run, relative(run, directory / 'packet.json'))) == attempt['packet_sha256'],
            'Damaged attempt packet')
    document = read(directory / 'assignment.json')
    for key, name in [('packet_path', 'packet.json'), ('reply_path', 'reply.json')]:
        require(document[key] == str(directory / name), 'Substituted assignment output path')
    require(document['packet_id'] == job['packet_id'], 'Wrong assignment packet')
    if job['kind'] == 'draft':
        require(document.get('wire_format') == job.get('wire_format'), 'Changed draft wire format')
    has_path, has_hash = 'context_path' in document, 'context_sha256' in document
    require(has_path == has_hash and (not has_path or job['kind'] in ('postedit', 'repair')),
            'Damaged postedit context')
    if has_path:
        require(document['context_path'] == str(directory / 'postedit-context.json'),
                'Substituted postedit context path')
        try:
            context_path = path_for(run, relative(run, directory / 'postedit-context.json'))
            require(context_path.is_file() and sha256(context_path) == document['context_sha256'],
                    'Damaged postedit context')
            context = read(context_path)
            check_context_binding(context, run, job, read(directory / 'packet.json'), document['snapshot'])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError('Damaged postedit context') from exc
    return directory, document


def attach(args):
    require(all(isinstance(getattr(args, k), str) and getattr(args, k).strip() for k in ('worker_id', 'actor_id')),
            'Worker and actor identities must not be empty')
    terminal_sha256 = getattr(args, 'omp_terminal_sha256', None)
    if terminal_sha256 is not None:
        require(isinstance(terminal_sha256, str) and re.fullmatch(r'[0-9a-f]{64}', terminal_sha256),
                'Expected a SHA-256 digest for the omp terminal receipt')
    with coordinator(args) as (run, state, manifest):
        job, attempt = selected(state, args)
        require(job['state'] == 'claimed', 'Only a claimed attempt can attach')
        require(all(state['pages'][str(p)]['job_id'] == job['id'] for p in job['pages']), 'Job no longer owns targets')
        directory, _ = attempt_inputs(run, job, attempt)
        expected = REVIEWER if job['kind'] == 'review' else TRANSLATOR if job['kind'] == 'draft' else None
        if job['kind'] in {'en_review', 'en_recheck'}:
            expected = en_queue.VERIFIER
        if job['kind'] == 'en_recheck':
            view = read(job_path(run, job) / 'packet.json')
            require(args.worker_id != view['candidate']['preparer_worker_id'], 'Rechecker must be independent from preparer')
        require(expected is None or args.actor_id == expected, 'Wrong actor identity')
        if job['kind'] == 'review':
            editors = {worker for p in job['pages'] for worker in state['pages'][str(p)].get('editor_workers', [])}
            require(args.worker_id not in editors, 'Reviewer must be a separate worker from every editor')
        require(attempt['worker_id'] in (None, args.worker_id) and attempt['actor_id'] in (None, args.actor_id),
                'Attempt is attached to another identity')
        if terminal_sha256 is not None:
            require(job['kind'] != 'draft', 'Draft workers cannot bind an inline task receipt')
            require(attempt['worker_id'] is None or attempt.get('omp_terminal_sha256') == terminal_sha256,
                    'Attempt is attached without this omp terminal receipt')
            receipt = path_for(run, relative(run, directory / 'omp-terminal.json'))
            require(digest(receipt) == terminal_sha256, 'Omp terminal receipt hash mismatch')
        if attempt['worker_id'] is None:
            attempt.update(worker_id=args.worker_id, actor_id=args.actor_id, attached_at=now())
            if terminal_sha256 is not None:
                attempt['omp_terminal_sha256'] = terminal_sha256
            save(run, state)
        return attempt


def draft_journal(run, job):
    profile = job.get('wire_format')
    if profile is None:
        return path_for(run, f"yandex-batches/{job['packet_id']}")
    require(profile == packet.YANDEX_WIRE_FORMAT, 'Unsupported draft wire format')
    return path_for(run, relative(run, packet.yandex_journal_path(run, job['packet_id'])))


def journal_metrics(path):
    from scripts.manual_yandex_journal import journal_status
    if not path.exists():
        return dict(new_attempts=0, reused_batches=0, attempted_wire_characters=0, pending=[])
    return journal_status(path)


def safe_error(error):
    text = str(error)
    secret = os.environ.get('YANDEX_TRANSLATE_API_KEY')
    return text.replace(secret, '[REDACTED]') if secret else text


def run_draft(args):
    # Claims are immutable and state replacement is atomic. Workers only read
    # them; taking the coordinator lock here would reject independently starting
    # workers despite independent claims. The attempt lock excludes duplicates.
    run = safe_root(args.run)
    state = validate_state(read(path_for(run, 'pipeline/state.json')))
    identity(run, state)
    job, attempt = selected(state, args)
    require(job['state'] == 'claimed' and job['kind'] == 'draft', 'Expected claimed draft attempt')
    directory, document = attempt_inputs(run, job, attempt)
    worker_lock = lock(directory / '.worker.lock', 'Draft worker attempt is in use')
    worker_lock.__enter__()
    try:
        state = validate_state(read(path_for(run, 'pipeline/state.json')))
        job, attempt = selected(state, args)
        require(job['state'] == 'claimed' and job['kind'] == 'draft', 'Expected claimed draft attempt')
        attempt_inputs(run, job, attempt)
        require(not (directory / 'worker-result.json').exists(), 'Worker result already exists')
        started = now()
        journal = draft_journal(run, job)
        before = journal_metrics(journal)
        try:
            require(job.get('wire_format') == packet.YANDEX_WIRE_FORMAT,
                    'Legacy marker draft requires explicit retry --new-wire-format')
            identity(run, state)
            view, states, recorded = fresh_job(run, job)
            targets = {p: states[p] for p in job['pages']}
            from scripts.yandex_translate import preflight
            wires = packet.yandex_wire_texts(view, targets)
            preflight(wires, Path(view['header']['rules']).read_bytes().decode('utf-8'),
                      journal_dir=journal, allow_missing_parent=True)
            if wires:
                durable_mkdir(journal.parent)
            result = packet.yandex_draft(view, targets, journal_dir=journal)
            immutable(directory / 'draft.json', result)
            outcome = dict(status='succeeded', result_path=relative(run, directory / 'draft.json'),
                           result_sha256=sha256(directory / 'draft.json'))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            outcome = dict(status='failed', error=safe_error(exc))
        after = journal_metrics(journal)
        outcome.update(started_at=started, finished_at=now(),
            new_attempts=after['new_attempts'] - before['new_attempts'],
            reused_batches=before['reused_batches'],
            attempted_wire_characters=after['attempted_wire_characters'] - before['attempted_wire_characters'])
        immutable(directory / 'worker-result.json', outcome)
        return outcome
    finally:
        worker_lock.__exit__(None, None, None)


def result_input(run, job, attempt):
    directory, _ = attempt_inputs(run, job, attempt)
    require(attempt['worker_id'] and attempt['actor_id'], 'Attach the actual worker and actor before acceptance')
    draft = job['kind'] == 'draft'
    result = path_for(run, relative(run, directory / ('draft.json' if draft else 'reply.json')))
    outcome = None
    if draft:
        worker_result = path_for(run, relative(run, directory / 'worker-result.json'))
        if worker_result.is_file():
            outcome = read(worker_result)
            if isinstance(outcome, dict) and outcome.get('status') == 'failed':
                diagnostic = outcome.get('error')
                require(isinstance(diagnostic, str) and diagnostic.strip(), 'Draft worker failed without a diagnostic')
                raise ValueError(safe_error(diagnostic))
    require(result.is_file(), 'Worker result is absent')
    result_hash = sha256(result)
    if draft:
        require(isinstance(outcome, dict) and outcome.get('status') == 'succeeded'
                and outcome.get('result_path') == relative(run, result)
                and outcome.get('result_sha256') == result_hash, 'Worker result hash/status mismatch')
    return directory, result, result_hash


def phases(state, job, phase, **extra):
    for page in job['pages']:
        state['pages'][str(page)].update(phase=phase, diagnostics=[], **extra)


def receipt(run, state, job, attempt, result_hash, phase, **extra):
    record = dict(job=job['id'], attempt=attempt['number'], packet_id=job['packet_id'],
                  result_sha256=result_hash, accepted_at=now(), phase=phase,
                  worker_id=attempt['worker_id'], actor_id=attempt['actor_id'], **extra)
    directory = path_for(run, attempt['directory'])
    destination = directory / 'receipt.json'
    if destination.exists():
        previous = read(destination)
        require(previous['result_sha256'] == result_hash, 'Receipt result mismatch')
        record = previous
    else:
        immutable(destination, record)
    job.update(state='succeeded')
    attempt.update(accepted_at=record['accepted_at'], result_sha256=result_hash,
                   receipt_path=relative(run, destination), receipt_sha256=sha256(destination))
    attempt.update(outcome=record.get('outcome'), accepted_phase=record['phase'])
    if ((job['kind'] in en_queue.KINDS and record.get('outcome') in {'verified', 'source_blocked'})
            or (job['kind'] == 'review' and record['phase'] in {'verified', 'source_blocked'})):
        attempt['admitted_at'] = record['accepted_at']
    phases(state, job, record['phase'], translator_id=job['translator_id'])
    if record['phase'] == 'verified':
        manifest = read(run / 'manifest.json')
        for page in job['pages']:
            state['pages'][str(page)]['verified_fingerprint'] = verification_fingerprint(run, manifest, page)
    save(run, state)
    return record


def followup(run, state, job, kind, **extra):
    group = dict(context_pages=job['context_pages'], job_context=job['job_context'])
    return new_job(run, state, kind, job['pages'], group, job['translator_id'],
                   oversized=job.get('oversized', False), exceeded=job.get('exceeded', []), **extra)


def reply_patches(path, view, states, pages, *, errors=None):
    responses = packet.reply_pages(path, view, {p: states[p] for p in pages})
    for page in pages:
        try:
            response = responses[str(page)]
            require(isinstance(response, dict) and response.get('reuse') == [],
                    'Pipeline replies must not reuse historical fields')
            yield page, packet.patch_from_reply(response, states[page])
        except (ValueError, KeyError, TypeError) as exc:
            if errors is None:
                raise
            errors.append(dict(page=page, message=str(exc)))


def check_reply(args):
    """Read-only preflight of an editor's candidate, not an acceptance receipt."""
    result = dict(kind='native-pipeline-reply-check', schema_version=1, valid=False,
                  job=args.job, attempt=args.attempt, packet_id=None, pages=[], errors=[])

    def claim():
        state = validate_state(read(path_for(run, 'pipeline/state.json')))
        identity(run, state)
        job, attempt = selected(state, args)
        require(job['kind'] in {'postedit', 'repair'} and job['state'] == 'claimed',
                'Expected a claimed postedit or repair attempt')
        require(all(state['pages'][str(p)]['job_id'] == job['id'] for p in job['pages']),
                'Job no longer owns targets')
        require(not intent_for(run, job, attempt), 'Unfinished commit; use resume')
        _, document = attempt_inputs(run, job, attempt)
        return job, document

    try:
        run = safe_root(args.run)
        job, document = claim()
        result.update(packet_id=job['packet_id'], pages=job['pages'])
        view, states, recorded = fresh_job(run, job)
        check_reply_context(document, run, job, view, states)
        candidate = packet._postedit_input(args.reply)
        candidate_hash = sha256(candidate)
        for page, patch in reply_patches(candidate, view, states, job['pages'], errors=result['errors']):
            try:
                page_state = states[page]
                translation._translated_payload(page_state['document'], patch, page_state['items'])
            except (ValueError, KeyError, TypeError) as exc:
                result['errors'].append(dict(page=page, message=str(exc)))
        if not result['errors']:
            check_snapshot(run, recorded)
            current, current_document = claim()
            require(current_document == document and all(current[key] == job[key] for key in
                    ('kind', 'pages', 'context_pages', 'packet_id', 'packet_sha256', 'snapshot_sha256')),
                    'Attempt changed during reply check')
            check_job_files(run, current)
            require(sha256(packet._postedit_input(candidate)) == candidate_hash, 'Candidate changed during reply check')
            result['valid'] = True
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result['errors'].append(dict(message=str(exc)))
    return result


def check_reply_context(document, run, job, view, states):
    if job['kind'] in ('postedit', 'repair') and 'context_path' in document:
        packet.check_postedit_context(read(Path(document['context_path'])), run, view, states,
                                      **postedit_paths(run, job))


def stage_apply(run, state, job, attempt, result_path, result_hash, states, recorded):
    directory = path_for(run, attempt['directory'])
    view = read(directory / 'packet.json')
    patches = {f'page-{page:04d}/translation.json': patch
               for page, patch in reply_patches(result_path, view, states, job['pages'])}
    patch_dir = directory / 'patches'
    if patch_dir.exists():
        require({relative(patch_dir, p): read(p) for p in patch_dir.rglob('*.json')} == patches, 'Published patches differ')
        for candidate in patch_dir.rglob('*'):
            path_for(run, relative(run, candidate))
    else:
        publish(patch_dir, patches)
    prepared_dir = directory / 'prepared'
    prepared = [(p, translation._prepare_apply(run, p, patch_dir / f'page-{p:04d}/translation.json')) for p in job['pages']]
    def finish(tree):
        for page, values in prepared:
            destination = tree / f'page-{page:04d}'
            destination.mkdir()
            translation._commit_apply(page, destination, destination / 'coverage.json', *values[2:])
    if prepared_dir.exists():
        with tempfile.TemporaryDirectory(prefix='.verify-', dir=directory) as temporary:
            expected = Path(temporary)
            finish(expected)
            for page in job['pages']:
                for name in ('ru.json', 'translation.json', 'coverage.json'):
                    old = path_for(run, relative(run, prepared_dir / f'page-{page:04d}' / name))
                    require(sha256(old) == sha256(expected / f'page-{page:04d}' / name), 'Prepared bytes differ')
    else:
        publish(prepared_dir, {}, finish)
    check_snapshot(run, recorded)
    files = {}
    before = directory / 'before'
    def copy_before(tree):
        for page in job['pages']:
            destination = tree / f'page-{page:04d}'
            destination.mkdir()
            for name in ('ru.json', 'translation.json', 'coverage.json'):
                source = path_for(run, f'pages/page-{page:04d}/{name}')
                new = prepared_dir / f'page-{page:04d}/{name}'
                rel = relative(run, source)
                files[rel] = dict(old=digest(source), new=sha256(new), prepared=relative(run, new))
                if source.is_file():
                    atomic_bytes(destination / name, source.read_bytes())
    if before.exists():
        # Reconstruct the complete map without replacing preserved old bytes.
        with tempfile.TemporaryDirectory(prefix='.verify-before-', dir=directory) as temporary:
            copy_before(Path(temporary))
            for rel, item in files.items():
                source = Path(temporary) / Path(rel).parent.name / Path(rel).name
                saved = path_for(run, relative(run, before / Path(rel).parent.name / Path(rel).name))
                require(digest(saved) == digest(source), 'Preserved before bytes differ')
    else:
        publish(before, {}, copy_before)
    manifest = read(run / 'manifest.json')
    intent = dict(kind='apply', phase='prepared', source_sha256=state['source_sha256'],
        translation_rules_sha256=state['translation_rules_sha256'], packet_id=job['packet_id'],
        result_sha256=result_hash, result_path=relative(run, result_path), snapshot=recorded,
        files=files, old_manifest={str(p): {k: v for k, v in manifest['pages'][str(p)].items() if k in APPROVAL}
                                  for p in job['pages']},
        planned_manifest={str(p): dict(translation_status='blocked' if states[p]['blocked'] else 'draft',
                          translation_review='pending', reviewed_ru_sha256=None, translator_id=job['translator_id'])
                          for p in job['pages']})
    immutable(directory / 'commit.json', intent)
    job['state'] = 'committing'
    save(run, state)
    return intent


def provenance(run, job, attempt, result_hash):
    path = path_for(run, 'review.md')
    marker = f"[pipeline {job['id']}/attempt-{attempt['number']:04d}]"
    previous = path.read_text(encoding='utf-8') if path.exists() else ''
    if marker not in previous:
        line = f"\n{marker} editor={attempt['actor_id']} worker={attempt['worker_id']} pages={packet.format_page_ranges(job['pages'])} result={result_hash}\n"
        atomic_bytes(path, (previous + line).encode('utf-8'))
        sync_directory(run)


def commit_apply(run, state, job, attempt, intent):
    allowed = {rel: [item['old'], item['new']] for rel, item in intent['files'].items()}
    entry_allowed = {}
    for page in job['pages']:
        key = str(page)
        old = intent['snapshot']['entries'][key]
        reset = dict(translation_status='pending', translation_review='pending', reviewed_ru_sha256=None)
        entry_allowed[key] = [old, {**old, **reset}, {**old, **intent['planned_manifest'][key]}]
    check_snapshot(run, intent['snapshot'], allowed, entry_allowed)
    require(sha256(path_for(run, intent['result_path'])) == intent['result_sha256'], 'Changed commit reply')
    for rel, item in intent['files'].items():
        require(sha256(path_for(run, item['prepared'])) == item['new'], f'Damaged prepared file: {rel}')
    if attempt.get('validated_at') is None:
        attempt['validated_at'] = now()
        save(run, state)
    manifest = read(run / 'manifest.json')
    for page in job['pages']:
        manifest['pages'][str(page)].update(translation_status='pending', translation_review='pending', reviewed_ru_sha256=None)
    durable_json(run / 'manifest.json', manifest)
    for rel, item in intent['files'].items():
        destination = path_for(run, rel)
        if digest(destination) != item['new']:
            atomic_bytes(destination, path_for(run, item['prepared']).read_bytes())
        sync_directory(destination.parent)
    for page in job['pages']:
        entry = manifest['pages'][str(page)]
        allowed_errors = {f'{p}: blocked: {r}' for p, r in entry.get('source_blocked_pointers', {}).items()}
        errors = [e for e in translation.validate_translation(run, page) if e not in allowed_errors]
        require(not errors, '; '.join(errors))
        entry.update(intent['planned_manifest'][str(page)])
    durable_json(run / 'manifest.json', manifest)
    vector = dict(pages=job['pages'], en=[intent['snapshot']['states'][str(p)]['revision']['en_sha256'] for p in job['pages']],
                  rules=state['translation_rules_sha256'], ru=[sha256(path_for(run, f'pages/page-{p:04d}/ru.json')) for p in job['pages']])
    prior = [v for j in state['jobs'] for a in j['attempts'] for v in [a.get('ru_vector')] if v is not None]
    prior.extend(j['baseline_vector'] for j in state['jobs'] if 'baseline_vector' in j)
    no_progress = job['kind'] == 'repair' and (vector in prior or all(
        intent['files'][f'pages/page-{p:04d}/ru.json']['old'] == vector['ru'][i] for i, p in enumerate(job['pages'])))
    attempt['ru_vector'] = vector
    for p in job['pages']:
        record = state['pages'][str(p)]
        workers = record.setdefault('editor_workers', [])
        if attempt['worker_id'] not in workers:
            workers.append(attempt['worker_id'])
        if vector not in record['ru_history']:
            record['ru_history'].append(vector)
    provenance(run, job, attempt, intent['result_sha256'])
    result = receipt(run, state, job, attempt, intent['result_sha256'], 'needs_attention' if no_progress else 'review_ready',
                     ru_vector=vector, editor=dict(actor=attempt['actor_id'], worker=attempt['worker_id']))
    if no_progress:
        for p in job['pages']:
            state['pages'][str(p)]['diagnostics'] = ['repair made no progress']
        save(run, state)
    elif job['kind'] == 'repair' and not any(j.get('predecessor') == job['id'] for j in state['jobs']):
        followup(run, state, job, 'review', predecessor=job['id'])
        save(run, state)
    return result


def stage_review(run, state, job, attempt, result_path, result_hash, states, recorded):
    directory = path_for(run, attempt['directory'])
    view = read(directory / 'packet.json')
    target_states = {p: states[p] for p in job['pages']}
    responses = packet.reply_pages(result_path, view, target_states)
    identity_ = dict(translator_id=job['translator_id'], reviewer_id=REVIEWER, method='independent')
    reports = {}
    for p in job['pages']:
        reports[str(p)] = packet.report_from_reply(responses[str(p)], p, states[p], identity_)[0]
    reports_dir = directory / 'reports'
    intent = dict(kind='review', phase='prepared', source_sha256=state['source_sha256'],
                  translation_rules_sha256=state['translation_rules_sha256'], packet_id=job['packet_id'],
                  result_sha256=result_hash, result_path=relative(run, result_path), snapshot=recorded,
                  reports=reports, reports_path=relative(run, reports_dir), identity=identity_)
    immutable(directory / 'commit.json', intent)
    job['state'] = 'committing'
    save(run, state)
    return intent


def commit_review(run, state, job, attempt, intent):
    directory = path_for(run, attempt['directory'])
    result_path = path_for(run, intent['result_path'])
    require(sha256(result_path) == intent['result_sha256'], 'Changed review reply')
    view, states = build(run, job)
    require(view['header']['packet_id'] == job['packet_id'], 'Stale review packet')
    targets = {p: states[p] for p in job['pages']}
    responses = packet.reply_pages(result_path, view, targets)
    computed = {str(p): packet.report_from_reply(responses[str(p)], p, states[p], intent['identity'])[0] for p in job['pages']}
    require(computed == intent['reports'], 'Changed canonical reports')
    # Permit the old claim entry or the exact canonical binder result, never
    # arbitrary approval/attribution edits on targets or any context edits.
    entry_allowed = {}
    reports_path = path_for(run, intent['reports_path'])
    with tempfile.TemporaryDirectory(prefix='.verify-review-entry-', dir=directory) as temporary:
        for page in job['pages']:
            key = str(page)
            report, binding = packet.report_from_reply(responses[key], page, states[page], intent['identity'])
            expected = Path(temporary) / f'{page}.json'
            atomic_json(expected, report)
            binding.update(translation_review_path=relative(run, reports_path / f'page-{page:04d}/translation-review.json'),
                           translation_review_sha256=sha256(expected))
            blocked = bool(states[page]['blocked']) or any(f['status'] == 'source_blocked' for f in report['findings'])
            status_ = 'blocked' if blocked else 'draft' if binding['critical_open'] or binding['major_open'] else 'verified'
            review_status = 'blocked' if blocked or binding['critical_open'] or binding['major_open'] else 'verified'
            old = intent['snapshot']['entries'][key]
            planned = {**old, **binding, 'translation_status': status_, 'translation_review': review_status}
            entry_allowed[key] = [old, planned]
    check_snapshot(run, intent['snapshot'], entry_allowed=entry_allowed)
    if attempt.get('validated_at') is None:
        attempt['validated_at'] = now()
        save(run, state)
    reports = path_for(run, intent['reports_path'])
    if not reports.exists():
        packet.publish_reports(run, reports, responses, targets, intent['identity'], finish=sync_tree_directories)
    # Also complete a prior failed durability checkpoint before invoking binder.
    sync_tree_directories(reports)
    sync_directory(reports.parent)
    bindings = {}
    for p in job['pages']:
        report_path = path_for(run, relative(run, reports / f'page-{p:04d}/translation-review.json'))
        require(read(report_path) == computed[str(p)], 'Published report differs')
        with tempfile.TemporaryDirectory(prefix='.verify-report-', dir=directory) as temporary:
            expected = Path(temporary) / 'report.json'
            atomic_json(expected, computed[str(p)])
            require(sha256(report_path) == sha256(expected), 'Published report bytes differ')
        _, binding = packet.report_from_reply(responses[str(p)], p, states[p], intent['identity'])
        binding.update(translation_review_path=relative(run, report_path), translation_review_sha256=sha256(report_path))
        bindings[str(p)] = binding
    require(read(path_for(run, relative(run, reports / 'bindings.json'))) == bindings, 'Published bindings differ')
    with tempfile.TemporaryDirectory(prefix='.verify-bindings-', dir=directory) as temporary:
        expected = Path(temporary) / 'bindings.json'
        atomic_json(expected, bindings)
        require(sha256(reports / 'bindings.json') == sha256(expected), 'Published bindings bytes differ')
    manifest = read(run / 'manifest.json')
    bound = all(all(manifest['pages'][p].get(k) == v for k, v in b.items()) for p, b in bindings.items())
    if not bound:
        with redirect_stdout(io.StringIO()):
            bind_reports(run, reports, packet.format_page_ranges(job['pages']))
    sync_directory(run)
    manifest = read(run / 'manifest.json')
    repair = any(f['status'] == 'open' and f['severity'] in {'critical', 'major'} and f['pointer'] not in states[int(p)]['blocked']
                 for p, report in computed.items() for f in report['findings'])
    blocked = any(states[p]['blocked'] for p in job['pages']) or any(
        f['status'] == 'source_blocked' for report in computed.values() for f in report['findings'])
    if repair:
        phase = 'repair_ready'
    elif blocked:
        phase = 'source_blocked'
    else:
        errors = [e for p in job['pages'] for e in review_errors(run, manifest, manifest['pages'][str(p)])]
        require(not errors, '; '.join(errors))
        phase = 'verified'
    result = receipt(run, state, job, attempt, intent['result_sha256'], phase,
                     reports_path=intent['reports_path'], bindings=bindings)
    if repair and not any(j.get('predecessor') == job['id'] for j in state['jobs']):
        followup(run, state, job, 'repair', findings_path=intent['result_path'], predecessor=job['id'])
        save(run, state)
    return result


def intent_for(run, job, attempt):
    path = path_for(run, attempt['directory']) / 'commit.json'
    return read(path) if path.exists() else None


def recover_commit(run, state, job, attempt, intent):
    if job['kind'] in en_queue.KINDS:
        return en_queue.commit(run, state, job, attempt, intent)
    require(intent['source_sha256'] == state['source_sha256'] and
            intent['translation_rules_sha256'] == state['translation_rules_sha256'] and
            intent['packet_id'] == job['packet_id'], 'Commit identity mismatch')
    directory, document = attempt_inputs(run, job, attempt)
    require(intent['kind'] == ('review' if job['kind'] == 'review' else 'apply'), 'Wrong commit kind')
    require(intent['snapshot'] == document['snapshot'], 'Substituted commit dependency snapshot')
    require(intent['result_path'] == relative(run, directory / 'reply.json'), 'Substituted commit result path')
    commit_hash = sha256(directory / 'commit.json')
    require(attempt.get('commit_sha256', commit_hash) == commit_hash, 'Changed commit intent')
    require(sha256(path_for(run, intent['result_path'])) == intent['result_sha256'], 'Changed commit result')
    if intent['kind'] == 'review':
        require(intent['reports_path'] == relative(run, directory / 'reports'), 'Substituted reports path')
        require(intent['identity'] == dict(translator_id=job['translator_id'], reviewer_id=REVIEWER,
                                          method='independent'), 'Substituted review identity')
    else:
        expected_paths = {f'pages/page-{p:04d}/{name}.json' for p in job['pages']
                          for name in ('ru', 'translation', 'coverage')}
        require(set(intent['files']) == expected_paths, 'Wrong production destination set')
        require(set(intent['planned_manifest']) == set(map(str, job['pages'])), 'Wrong manifest destination set')
        target_states = {}
        for page in job['pages']:
            _, entry, en, _, items, rules = translation._gate(run, page)
            target_states[page] = dict(ids={p: n for n, p in enumerate(items, 1)}, items=items,
                revision=dict(en_sha256=en, translation_rules_sha256=rules),
                blocked=entry.get('source_blocked_pointers', {}))
            require(intent['planned_manifest'][str(page)] == dict(
                translation_status='blocked' if target_states[page]['blocked'] else 'draft',
                translation_review='pending', reviewed_ru_sha256=None, translator_id=job['translator_id']),
                'Substituted manifest update')
        responses = packet.reply_pages(path_for(run, intent['result_path']), read(directory / 'packet.json'), target_states)
        # Revalidate native prepared bytes from the authenticated reply. This
        # also covers a crash after durable intent but before its state hash.
        with tempfile.TemporaryDirectory(prefix='.verify-intent-', dir=directory) as temporary:
            for page in job['pages']:
                require(responses[str(page)].get('reuse') == [], 'Pipeline replies must not reuse historical fields')
                patch_value = packet.patch_from_reply(responses[str(page)], target_states[page])
                expected_patch = Path(temporary) / f'patch-{page}.json'
                atomic_json(expected_patch, patch_value)
                patch_path = path_for(run, relative(run, directory / f'patches/page-{page:04d}/translation.json'))
                require(sha256(patch_path) == sha256(expected_patch), 'Changed published patch bytes')
                values = translation._prepare_apply(run, page, patch_path)
                staged = Path(temporary) / f'page-{page:04d}'
                staged.mkdir()
                translation._commit_apply(page, staged, staged / 'coverage.json', *values[2:])
                for name in ('ru.json', 'translation.json', 'coverage.json'):
                    rel = f'pages/page-{page:04d}/{name}'
                    item = intent['files'][rel]
                    require(item['old'] == document['snapshot']['files'][rel], 'Changed old-file precondition')
                    require(item['prepared'] == relative(run, directory / f'prepared/page-{page:04d}/{name}'),
                            'Substituted prepared path')
                    require(item['new'] == sha256(staged / name), 'Prepared hash differs from native result')
                    before = path_for(run, relative(run, directory / f'before/page-{page:04d}/{name}'))
                    require(digest(before) == item['old'], 'Preserved before bytes differ')
    # Existing intent may be the result of a failed directory fsync.
    # Re-establish immutable checkpoints before a production mutation.
    sync_tree_directories(directory)
    sync_directory(directory)
    sync_directory(directory.parent)
    attempt['commit_sha256'] = commit_hash
    job['state'] = 'committing'
    save(run, state)
    return (commit_apply if intent['kind'] == 'apply' else commit_review)(run, state, job, attempt, intent)


def accept(args):
    with coordinator(args) as (run, state, manifest):
        return _accept_locked(args, run, state, manifest)


def _accept_locked(args, run, state, manifest, *, prepared=None):
    with nullcontext((run, state, manifest)) as (run, state, manifest):
        job, attempt = selected(state, args)
        if job['state'] in ACTIVE and attempt.get('first_collect_at') is None:
            attempt['first_collect_at'] = now()
            save(run, state)
        directory, result_path, result_hash = result_input(run, job, attempt)
        if job['state'] == 'succeeded':
            record = read(path_for(run, attempt['receipt_path']))
            require(result_hash == record['result_sha256'] and sha256(path_for(run, attempt['receipt_path'])) == attempt['receipt_sha256'],
                    'Accepted result was changed')
            return record
        require(job['state'] in ACTIVE, 'Only claimed/committing results may be accepted')
        require(all(state['pages'][str(p)]['job_id'] == job['id'] for p in job['pages']), 'Job no longer owns targets')
        intent = intent_for(run, job, attempt)
        if intent:
            return recover_commit(run, state, job, attempt, intent)
        try:
            view, states, recorded = fresh_job(run, job) if prepared is None else prepared
            check_reply_context(read(directory / 'assignment.json'), run, job, view, states)
        except (ValueError, OSError, KeyError) as exc:
            # A stale output alone does not establish that its runtime stopped.
            # Keep its reservation until explicit fail/retry acknowledgement.
            job.update(error=str(exc))
            phases(state, job, 'needs_attention')
            save(run, state)
            raise
        if job['kind'] in en_queue.KINDS:
            try:
                intent = en_queue.stage(run, state, job, attempt, result_path, result_hash, view)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                phases(state, job, 'needs_attention')
                job['error'] = str(exc)
                state['pages'][str(job['pages'][0])]['diagnostics'] = [str(exc)]
                save(run, state)
                raise
            return recover_commit(run, state, job, attempt, intent)
        if job['kind'] == 'draft':
            packet.reply_pages(result_path, view, {p: states[p] for p in job['pages']})
            if attempt.get('validated_at') is None:
                attempt['validated_at'] = now()
                save(run, state)
            result = receipt(run, state, job, attempt, result_hash, 'postedit_ready',
                             metrics=read(directory / 'worker-result.json'))
            followup(run, state, job, 'postedit', draft_path=relative(run, result_path), predecessor=job['id'])
            save(run, state)
            return result
        intent = (stage_review if job['kind'] == 'review' else stage_apply)(
            run, state, job, attempt, result_path, result_hash, states, recorded)
        return recover_commit(run, state, job, attempt, intent)


def advance(args):
    with coordinator(args) as (run, state, manifest):
        return completion_events.advance_locked(args, run, state, manifest, sys.modules[__name__])


def fail(args):
    require(getattr(args, 'worker_stopped', False) is True, '--worker-stopped is required')
    require(isinstance(args.reason, str) and args.reason.strip(), '--reason must not be empty')
    retry_time = getattr(args, 'retry_not_before', None)
    if retry_time is not None:
        timestamp(retry_time)
    with coordinator(args) as (run, state, manifest):
        job, attempt = selected(state, args)
        require(all(state['pages'][str(p)]['job_id'] == job['id'] for p in job['pages']), 'Job no longer owns targets')
        require(not intent_for(run, job, attempt), 'Unfinished commit intent; use resume')
        require(job['state'] in {'claimed', 'failed', 'stale'}, 'Attempt cannot be failed in this state')
        job.update(state='failed', error=args.reason)
        attempt.update(error=args.reason, finished_at=now(), worker_stopped=True)
        if retry_time is not None:
            if attempt.get('retry_not_before') != retry_time:
                attempt.update(retry_not_before=retry_time, retry_delay_recorded_at=now())
            job.update(retry_not_before=retry_time, retry_delay_recorded_at=attempt['retry_delay_recorded_at'])
        phases(state, job, 'needs_attention')
        for p in job['pages']:
            state['pages'][str(p)]['diagnostics'] = [args.reason]
        save(run, state)
        return {'job': job['id'], 'state': 'failed'}


def retry(args):
    require(getattr(args, 'worker_stopped', False) is True, '--worker-stopped is required')
    require(isinstance(args.reason, str) and args.reason.strip(), '--reason must not be empty')
    batch, api_attempt = getattr(args, 'api_batch', None), getattr(args, 'api_attempt', None)
    require((batch is None) == (api_attempt is None), '--api-batch and --api-attempt are required together')
    new_format = getattr(args, 'new_wire_format', False)
    require(not new_format or batch is None, '--new-wire-format cannot authorize an old API attempt')
    with coordinator(args) as (run, state, manifest):
        job, attempt = selected(state, args)
        deadline = attempt.get('retry_not_before') or job.get('retry_not_before')
        require(deadline is None or datetime.now(timezone.utc) >= timestamp(deadline),
                'Provider retry-not-before has not elapsed')
        require(job['state'] == 'succeeded' or not intent_for(run, job, attempt), 'Unfinished commit intent; use resume')
        require(job['state'] in {'failed', 'stale', 'ready'} or all(
            state['pages'][str(p)]['phase'] == 'needs_attention' for p in job['pages']), 'Job is not retryable')
        if job['kind'] in en_queue.KINDS:
            return en_queue.retry(run, state, job, attempt, args)
        if new_format:
            require(job['kind'] == 'draft' and job.get('wire_format') is None,
                    '--new-wire-format requires a legacy draft')
            require(all(state['pages'][str(p)]['job_id'] == job['id'] for p in job['pages']),
                    'Legacy draft has already been superseded')
        elif job['kind'] == 'draft':
            require(job.get('wire_format') == packet.YANDEX_WIRE_FORMAT,
                    'Legacy marker draft requires explicit retry --new-wire-format')
        if job['state'] == 'succeeded' and job['kind'] == 'repair':
            replacement = followup(run, state, job, 'repair', findings_path=job['findings_path'],
                                   predecessor=job['id'])
            phases(state, replacement, 'repair_ready')
            save(run, state)
            return {'job': replacement['id'], 'state': 'ready'}
        if batch is not None:
            require(job['kind'] == 'draft', 'API retry is draft-only')
            from scripts.manual_yandex_journal import authorize_retry
            authorize_retry(draft_journal(run, job), batch, api_attempt, args.reason)
        # Never change an old packet or its dependencies. A stale input requires
        # a new job, preserving the old journal and result paths.
        try:
            fresh_job(run, job)
        except (ValueError, OSError, KeyError):
            require(batch is None, 'Cannot reuse an API journal for changed packet inputs')
            job['state'] = 'stale'
            phases(state, job, 'draft_ready' if job['kind'] in {'draft', 'postedit'} else 'review_ready')
            for p in job['pages']:
                state['pages'][str(p)]['en_sha256'] = None
            refresh(run, state, manifest)
            save(run, state)
            return {'job': job['id'], 'state': 'stale', 'replan': True}
        if new_format:
            replacement = new_job(run, state, 'draft', job['pages'],
                                  dict(context_pages=job['context_pages'], job_context=job['job_context']),
                                  job['translator_id'], predecessor=job['id'], retry_reason=args.reason,
                                  wire_format=packet.YANDEX_WIRE_FORMAT)
            attempt.update(worker_stopped=True)
            if job['state'] in ACTIVE | {'ready'}:
                job.update(state='cancelled', error='Legacy draft superseded by explicit wire-format retry')
            phases(state, replacement, 'draft_ready')
            save(run, state)
            return {'job': replacement['id'], 'state': 'ready', 'predecessor': job['id']}
        job.update(state='ready', retry_reason=args.reason, ready_at=now())
        attempt.update(worker_stopped=True)
        phases(state, job, {'draft': 'draft_ready', 'postedit': 'postedit_ready', 'review': 'review_ready', 'repair': 'repair_ready'}[job['kind']])
        save(run, state)
        return {'job': job['id'], 'state': 'ready'}


def scan_orphans(run, state):
    known = {job['id'] for job in state['jobs']}
    diagnostics = []
    for path in path_for(run, 'pipeline/jobs').iterdir():
        require(not path.is_symlink(), 'Symlink job directory')
        if path.name not in known:
            diagnostics.append(f'Orphan preserved: {relative(run, path)}')
        else:
            job = next(j for j in state['jobs'] if j['id'] == path.name)
            known_attempts = {f"attempt-{a['number']:04d}" for a in job['attempts']}
            for child in path.iterdir():
                if child.name.startswith('attempt-') and child.name not in known_attempts:
                    diagnostics.append(f'Orphan preserved: {relative(run, child)}')
    return diagnostics


def resume(args):
    with coordinator(args, full=True) as (run, state, manifest):
        state['diagnostics'] = scan_orphans(run, state)
        recovered = []
        for job in list(state['jobs']):
            if not job['attempts']:
                continue
            attempt = job['attempts'][-1]
            intent = intent_for(run, job, attempt)
            if intent and job['state'] != 'succeeded':
                if job['state'] not in ACTIVE:
                    job['error'] = 'Inactive commit intent preserved; publication refused'
                    continue
                job['state'] = 'committing'
                try:
                    recovered.append(recover_commit(run, state, job, attempt, intent))
                except (ValueError, OSError, KeyError) as exc:
                    job['error'] = str(exc)
                    phases(state, job, 'needs_attention')
                    for p in job['pages']:
                        state['pages'][str(p)]['diagnostics'] = [str(exc)]
            elif job['state'] in ACTIVE:
                try:
                    attempt_inputs(run, job, attempt)
                except (ValueError, OSError, KeyError) as exc:
                    phases(state, job, 'needs_attention')
                    job['error'] = str(exc)
        save(run, state)
        return {'recovered': recovered, 'state': state}


def status(args):
    run = safe_root(args.run)
    state = validate_state(read(path_for(run, 'pipeline/state.json')))
    errors = []
    try:
        manifest = identity(run, state)
        for page, record in state['pages'].items():
            if record['phase'] == 'verified':
                try:
                    require(verification_fingerprint(run, manifest, int(page)) == record.get('verified_fingerprint'),
                            'Verified dependencies changed; dispatch must reclassify this page')
                except (ValueError, OSError, KeyError) as changed:
                    record.update(phase='needs_attention', diagnostics=[str(changed)])
    except (ValueError, OSError, KeyError) as exc:
        errors.append(str(exc))
    protected = [{'job': j['id'], 'targets': sorted(w), 'context_pages': sorted(r),
                  'owner': j['attempts'][-1]['owner'], 'worker_id': j['attempts'][-1]['worker_id']}
                 for j, w, r in reservations(state)]
    journals = {}
    for job in state['jobs']:
        if job['kind'] == 'draft':
            path = draft_journal(run, job)
            try:
                journals[job['id']] = journal_metrics(path)
            except (ValueError, OSError) as exc:
                journals[job['id']] = {'error': str(exc)}
    timings = pipeline_metrics.timings(state)
    unique_journals = {(job['packet_id'], job.get('wire_format')): journals[job['id']]
                       for job in state['jobs'] if job['kind'] == 'draft'}
    new_attempts = sum(record.get('new_attempts', 0) for record in unique_journals.values())
    saved_batches = sum(record.get('reused_batches', 0) for record in unique_journals.values())
    reused_batches = 0
    for job in state['jobs']:
        if job['kind'] == 'draft':
            for attempt in job['attempts']:
                output = path_for(run, f"{attempt['directory']}/worker-result.json")
                if output.is_file():
                    reused_batches += read(output).get('reused_batches', 0)
    return dict(state=state, identity_errors=errors, protected=protected, journals=journals,
                metrics=dict(timings=timings, intervals=pipeline_metrics.statistics(timings),
                             new_api_attempts=new_attempts, saved_batches=saved_batches,
                             reused_batches=reused_batches, repair_cycles=sum(j['kind'] == 'repair' and j['state'] == 'succeeded'
                                                               for j in state['jobs'])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'enqueue', 'rereview', 'dispatch', 'advance', 'attach', 'run-draft',
                 'check-reply', 'accept', 'fail', 'retry', 'resume', 'status'):
        command = commands.add_parser(name)
        command.add_argument('--run', type=Path, required=True)
        if name == 'init':
            for key, value in LIMITS.items():
                command.add_argument('--' + key.replace('_', '-'), type=int, default=value)
        if name in {'enqueue', 'rereview'}:
            command.add_argument('--pages', required=True)
            command.add_argument('--context-pages')
            command.add_argument('--en-regions', type=Path)
        if name == 'enqueue':
            command.add_argument('--with-en', action='store_true')
            for key in ('model', 'edition', 'market', 'section'):
                command.add_argument('--' + key)
        if name == 'rereview':
            command.add_argument('--reason', required=True)
            command.add_argument('--stage', choices=('ru', 'en'), default='ru')
        if name in {'dispatch', 'advance'}:
            command.add_argument('--owner', required=True)
            command.add_argument('--agent-slots', type=int, required=True)
            command.add_argument('--api-slots', type=int, required=True)
        if name == 'advance':
            command.add_argument('--completions', type=Path, required=True)
        if name == 'check-reply':
            command.add_argument('--reply', type=Path, required=True)
        if name in {'attach', 'run-draft', 'check-reply', 'accept', 'fail', 'retry'}:
            command.add_argument('--job', required=True)
            if name != 'retry':
                command.add_argument('--attempt', type=int, required=True)
        if name == 'attach':
            command.add_argument('--worker-id', required=True)
            command.add_argument('--actor-id', required=True)
            command.add_argument('--omp-terminal-sha256')
        if name in {'fail', 'retry'}:
            command.add_argument('--worker-stopped', action='store_true', required=True)
            command.add_argument('--reason', required=True)
        if name == 'fail':
            command.add_argument('--retry-not-before')
        if name == 'retry':
            command.add_argument('--api-batch', type=int)
            command.add_argument('--api-attempt', type=int)
            command.add_argument('--new-wire-format', action='store_true')
    args = parser.parse_args(argv)
    try:
        result = globals()[args.command.replace('-', '_')](args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(safe_error(exc), file=sys.stderr)
        return 1
    return int(args.command == 'check-reply' and not result['valid'])


if __name__ == '__main__':
    raise SystemExit(main())
