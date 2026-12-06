"""A/B review planning and historical reply replay. Never sends requests or runs OCR.

Use a new/empty output directory and a baseline source tree captured before editing.
The selected pages must have saved singleton review attempts with source blockers
and use the current review context format of both source trees.
"""
from __future__ import annotations

import argparse
from collections import Counter
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
# Freeze only persisted wall clocks so receipt/state byte hashes can also be
# compared. The replay has no authoritative settledAtMs; its event time is null.
FIXTURE_CLOCK = '2000-01-01T00:00:00+00:00'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def clean_path(value):
    path = Path(value)
    require('..' not in path.parts, f'Noncanonical path: {path}')
    path = path.absolute()
    require(not any(p.is_symlink() for p in (path, *path.parents)), f'Symlink path: {path}')
    return path


def regular(path):
    path = clean_path(path)
    require(path.is_file() and path.stat().st_nlink == 1, f'Expected regular, unlinked input: {path}')
    return path


def inside(root, rel):
    path = Path(rel)
    require(not path.is_absolute() and path.parts, f'Expected relative file path: {rel}')
    return clean_path(root / path)


def separate(left, right):
    def includes(parent, path):
        return path.is_relative_to(parent) or (parent.exists() and any(
            candidate.exists() and candidate.samefile(parent) for candidate in (path, *path.parents)))

    require(not (includes(left, right) or includes(right, left)),
            f'Overlapping workspace and input: {left} / {right}')


def check_bytes(path, expected):
    path = clean_path(path)
    actual = sha(regular(path)) if path.exists() else None
    require(actual == expected, f'Input hash differs: {path}')


def equivalent(expected, actual, label):
    if expected == actual:
        return
    if isinstance(expected, dict) and isinstance(actual, dict) and expected.keys() == actual.keys():
        for key in expected:
            equivalent(expected[key], actual[key], f'{label}.{key}')
    elif isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        for index, (left, right) in enumerate(zip(expected, actual)):
            equivalent(left, right, f'{label}[{index}]')
    raise ValueError(f'Outputs differ at {label}')


def code_hashes(root):
    return {str(path.relative_to(root)): sha(regular(path)) for path in
            sorted([root / 'translate.md', root / 'glossary.md', *root.glob('scripts/**/*.py')])}


def _external_image_uris(value):
    if isinstance(value, dict):
        uri = value.get('uri')
        if {'mimetype', 'uri', 'size'} <= value.keys() and isinstance(uri, str) and not uri.startswith('data:'):
            yield uri
        for item in value.values():
            yield from _external_image_uris(item)
    elif isinstance(value, list):
        for item in value:
            yield from _external_image_uris(item)


def fixture(source, pages):
    # Import only in the harness, not before a replay worker selects its code root.
    from scripts.docling_manual import _image_bytes

    manifest_path = regular(source / 'manifest.json')
    state_path = regular(source / 'pipeline/state.json')
    manifest, state = read(manifest_path), read(state_path)
    require((state['source_sha256'], state['translation_rules_sha256']) ==
            (manifest['source_sha256'], manifest['translation_rules_sha256']), 'Historical state identity mismatch')
    selected = {'manifest.json', manifest['translation_rules_snapshot']}
    evidence = {regular(source / manifest['translation_rules_snapshot']): manifest['translation_rules_sha256']}
    historical = {manifest_path: sha(manifest_path), state_path: sha(state_path)}
    jobs = {}
    for key in pages:
        page = int(key)
        entry = manifest['pages'][key]
        report = entry['translation_review_path']
        match = re.fullmatch(r'(pipeline/jobs/(job-[0-9]{6,})/attempt-[0-9]{4,})/reports/'
                             rf'page-{page:04d}/translation-review\.json', report)
        require(match, f'Page {page}: expected a bound saved review attempt')
        base, job_id = match.groups()
        found = [j for j in state['jobs'] if j['id'] == job_id]
        require(len(found) == 1, f'Page {page}: missing historical job')
        job, = found
        attempt, = [a for a in job['attempts'] if a['directory'] == base]
        require(job['kind'] == 'review' and job['pages'] == [page] and not job['context_pages']
                and job['state'] == 'succeeded',
                f'Page {page}: expected an accepted singleton source-blocked review')
        for name, expected in [('assignment.json', attempt['assignment_sha256']),
                               ('packet.json', attempt['packet_sha256']),
                               ('reply.json', attempt['result_sha256']),
                               ('receipt.json', attempt['receipt_sha256'])]:
            historical[inside(source, f'{base}/{name}')] = expected
        receipt = read(regular(inside(source, f'{base}/receipt.json')))
        require(receipt['phase'] == 'source_blocked' and receipt['job'] == job_id
                and receipt['attempt'] == attempt['number'] and receipt['packet_id'] == job['packet_id']
                and receipt['result_sha256'] == attempt['result_sha256'],
                f'Page {page}: historical receipt identity or phase mismatch')
        assignment = read(regular(inside(source, f'{base}/assignment.json')))
        require(assignment['job'] == job_id and assignment['attempt'] == attempt['number']
                and assignment['packet_id'] == job['packet_id'], f'Page {page}: historical assignment mismatch')
        header = read(regular(inside(source, f'{base}/packet.json')))['header']
        context_format = header.get('review_context', {}).get('format')
        for rel, expected in assignment['snapshot']['files'].items():
            evidence[inside(source, rel)] = expected
            if expected is not None:
                selected.add(rel)
        evidence[inside(source, report)] = entry['translation_review_sha256']
        selected.add(report)
        if entry.get('extraction_review_path'):
            en_report = entry['extraction_review_path']
            evidence[inside(source, en_report)] = entry['extraction_review_sha256']
            en_review = read(regular(inside(source, en_report)))
            en_snapshot = en_review['snapshot']
            selected.add(en_report)
            selected.update(rel for rel in en_snapshot['files'] if inside(source, rel).exists())
            for item in en_review['chain']:
                evidence[inside(source, item['path'])] = item['sha256']
                selected.add(item['path'])
            for context in en_snapshot['entries']:
                selected.add(manifest['pages'][context]['raw_attempt'] + '/result.json')
        for name in ('en', 'ru'):
            native = inside(source, f'pages/page-{page:04d}/{name}.json')
            for uri in _external_image_uris(read(regular(native))):
                path = Path(os.path.normpath(_image_bytes(uri, native, source)))
                selected.add(path.relative_to(source).as_posix())
        jobs[key] = dict(base=base, report=report, attempt=attempt['number'], actor=attempt['actor_id'],
                         packet_id=job['packet_id'], context=assignment['job_context'],
                         context_format=context_format,
                         reply_sha256=attempt['result_sha256'], snapshot=assignment['snapshot'])
    for path, digest in (historical | evidence).items():
        check_bytes(path, digest)
    observed = historical | evidence | {inside(source, rel): sha(regular(inside(source, rel))) for rel in selected}
    return manifest, sorted(selected), jobs, observed


def child(code, config, action, run):
    start = perf_counter_ns()
    sys.path.insert(0, str(code))
    from scripts import docling_manual as docling, manual_context as context, manual_packet as packet, manual_pipeline as pipeline
    require(all(Path(m.__file__).resolve().is_relative_to(code) for m in (pipeline, packet, docling, context)),
            f'Ineffective source-root isolation: {code}')
    imports_ns = perf_counter_ns() - start
    settings = read(config)
    jobs = settings['jobs']
    for page, data in jobs.items():
        saved = data['context_format']
        require(saved == packet.CURRENT_FORMAT,
                f'Page {page}: unsupported saved review context format {saved!r}; '
                f'{code.name} plans {packet.CURRENT_FORMAT!r}')
    # Code stays isolated; relative source paths belong to the original tree,
    # not to a code-only baseline checkout. Never rewrite the historical manifest.
    context.ROOT = clean_path(settings['source_root'])
    pdf = regular(Path(settings['pdf']))
    manifest = read(run / 'manifest.json')
    require(context.manifest_source(manifest) == pdf, 'Replay source path differs from the original PDF')
    check_bytes(pdf, manifest['source_sha256'])
    if action == 'preflight':
        manifest = pipeline.identity(run, full=True)
        return dict(import_ns=imports_ns, translation_rules_sha256=manifest['translation_rules_sha256'],
                    source_sha256=manifest['source_sha256'])

    work = config.parent
    source = clean_path(settings['source'])
    separate(run, source)
    require(run == work / 'run' and work.name.startswith('.pipeline-ab-') and not (run / 'pipeline').exists(),
            'Replay requires the harness’s fresh sandbox')
    pipeline.now = docling._now = lambda: FIXTURE_CLOCK
    args = SimpleNamespace(run=run, owner='offline-replay', api_slots=0, agent_slots=0)
    pipeline.init(args)
    for rel in settings['prior_reports']:
        destination = inside(run, rel)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb') as stream:
            stream.write(regular(inside(work / 'prior', rel)).read_bytes())
    for page, data in jobs.items():
        pipeline.enqueue(SimpleNamespace(run=run, pages=page, context_pages=None, **data['context']))

    counts = Counter()
    recording = False
    plans = []

    def instrument(module, name, key, record_plan=False):
        original = getattr(module, name)

        @wraps(original)
        def traced(*argv, **kw):
            if recording:
                counts[key] += 1
            result = original(*argv, **kw)
            if record_plan and recording:
                plans.append(result[0] if isinstance(result, tuple) else result)
            return result
        setattr(module, name, traced)

    instrument(pipeline, 'fresh_job', 'fresh_job')
    instrument(packet, '_build_packet', 'full_packet_build')
    instrument(packet, '_finalize_review', 'review_projection')
    instrument(packet, 'page_data', 'page_data')
    planner = 'prepare_review_batches' if hasattr(packet, 'prepare_review_batches') else 'plan_review_batches'
    instrument(packet, planner, 'review_plan', record_plan=True)
    count_keys = ('fresh_job', 'full_packet_build', 'review_projection', 'page_data', 'review_plan')

    with pipeline.coordinator(args) as (_, state, manifest):
        readiness = pipeline.refresh(run, state, manifest)
        plan_setup_ns = perf_counter_ns() - start - imports_ns
        recording = True
        timer = perf_counter_ns()
        pipeline.plan_ready(run, state, readiness)
        plan_ns = perf_counter_ns() - timer
        recording = False
        pipeline.save(run, state)
    require(all(job['kind'] == 'review' for job in state['jobs']) and len(state['jobs']) == len(jobs),
            f'Unexpected ready jobs: {state["pages"]}')
    plan_counts = {k: counts[k] for k in count_keys}
    planned_paths = [pipeline.job_path(run, job) / name for job in state['jobs']
                     for name in ('packet.json', 'snapshot.json')]
    output_plan = dict(plan=plans, jobs=state['jobs'],
                       files={str(path.relative_to(run)): sha(path) for path in planned_paths})
    plan_bytes = sum(len(packet.encoded(plan)) + 1 for plan in plans) + sum(p.stat().st_size for p in planned_paths)

    tsetup = perf_counter_ns()
    args.agent_slots = pipeline.LIMITS['agent_workers']
    assignments = pipeline.dispatch(args)['assignments']
    require(len(assignments) == len(jobs), 'Replay pages must fit in one review dispatch')
    events, proof, replay_paths = [], {}, []
    for assignment in assignments:
        page, = assignment['pages']
        key = str(page)
        saved = jobs[key]
        require(assignment['job_context'] == saved['context'], f'Page {page}: historical section metadata differs')
        hist_dir = inside(source, saved['base'])
        old = read(regular(hist_dir / 'packet.json'))
        old_id = old['header']['packet_id']
        new = read(Path(assignment['packet_path']))
        new_id = new['header']['packet_id']
        historical_root = Path(old['header']['rules']).parent.parent
        path_maps = []

        def rebase(container, name):
            if container[name] is not None:
                path_maps.append(str(Path(container[name]).relative_to(historical_root)))
                container[name] = str(run / path_maps[-1])

        rebase(old['header'], 'rules')
        for image in old['images']:
            rebase(image, 'path')
        for group in ('pages', 'context_pages'):
            for view in old[group]:
                demand = view['materials']['on_demand']
                for name in demand:
                    rebase(demand, name)
        old['header']['packet_id'] = new_id
        require(old_id == saved['packet_id'] and old == new,
                f'Page {page}: historical projection, field mapping, rules or materials differ from the new packet')
        snapshot = assignment['snapshot']
        require(all(saved['snapshot'][k] == snapshot[k] for k in ('files', 'states', 'inputs')),
                f'Page {page}: historical revision or evidence hashes differ')
        source_reply = regular(hist_dir / 'reply.json')
        body = source_reply.read_bytes()
        require(hashlib.sha256(body).hexdigest() == saved['reply_sha256'] and
                json.loads(body)['packet_id'] == old_id and body.count(old_id.encode()) == 1,
                f'Page {page}: saved reply does not bind to historical packet')
        rebased = body.replace(old_id.encode(), new_id.encode(), 1)
        transported = work / f'replay-{page}.json'
        transported.write_bytes(rebased)
        worker = f'local-replay-{page}'
        pipeline.attach(SimpleNamespace(run=run, job=assignment['job'], attempt=assignment['attempt'],
                                         worker_id=worker, actor_id=saved['actor']))
        replay_paths.append((transported, Path(assignment['reply_path'])))
        events.append(dict(job=assignment['job'], attempt=assignment['attempt'], worker_id=worker,
                           worker_stopped=True, outcome='completed', worker_completed_at=None, reason=''))
        proof[key] = dict(historical_attempt=saved['base'], source_reply_sha256=saved['reply_sha256'],
                          source_packet_sha256=sha(hist_dir / 'packet.json'), historical_packet_id=old_id,
                          replay_packet_id=new_id, replay_reply_sha256=hashlib.sha256(rebased).hexdigest(),
                          only_reply_edit='packet_id', rebased_packet_paths=path_maps,
                          same_field_mapping_rules_and_material_bytes=True)
    # The only worker is an ordinary local subprocess. It copies already
    # authenticated reply bytes to new attempt files and exits before collection.
    subprocess.run([sys.executable, '-I', '-B', '-c',
        'from pathlib import Path; import sys\nfor src, dst in zip(sys.argv[1::2], sys.argv[2::2]):\n'
        '    with Path(dst).open("xb") as output: output.write(Path(src).read_bytes())',
        *(str(path) for pair in replay_paths for path in pair)], check=True, timeout=15)
    envelope = work / 'events.json'
    write(envelope, dict(kind='native-pipeline-completions', schema_version=1, events=events))
    args.completions = envelope
    args.agent_slots = 0
    negative_page = None
    if action == 'negative':
        negative_page = min(map(int, jobs))
        dependency = run / f'pages/page-{negative_page:04d}/review.md'
        with dependency.open('ab') as stream:
            stream.write(b'\nOffline stale-dependency control\n')
    advance_setup_ns = perf_counter_ns() - tsetup
    attempt_dirs = [Path(a['packet_path']).parent for a in assignments]
    old_paths = {path for directory in attempt_dirs for path in directory.rglob('*') if path.is_file()}
    counts.clear()
    recording = True
    timer = perf_counter_ns()
    result = pipeline.advance(args)
    advance_ns = perf_counter_ns() - timer
    recording = False

    advance_counts = {k: counts[k] for k in count_keys}
    final_state = read(run / 'pipeline/state.json')
    final_manifest = read(run / 'manifest.json')
    require(final_manifest['source_sha256'] == manifest['source_sha256'] and
            final_manifest['translation_rules_sha256'] == manifest['translation_rules_sha256'],
            'Replay changed source/rules identity')
    phases = {}
    for assignment, collection in zip(assignments, result['collections'], strict=True):
        page, = assignment['pages']
        key = str(page)
        entry = final_manifest['pages'][key]
        state_page = final_state['pages'][key]
        expected = jobs[key]['snapshot']['files']
        for name in ('ru', 'coverage', 'translation', 'en'):
            rel = f'pages/page-{page:04d}/{name}.json'
            require(sha(run / rel) == expected[rel], f'Replay modified {rel}')
        phases[key] = state_page['phase']
        if page == negative_page:
            require(collection['outcome'] == 'stale' and 'review report is absent or stale' in collection['diagnostic']
                    and not (Path(assignment['reply_path']).parent / 'reports').exists(), 'Changed evidence was not rejected')
        else:
            require(collection['outcome'] == 'accepted' and collection['result']['phase'] == 'source_blocked'
                    and entry['translation_status'] == 'blocked' and state_page['phase'] == 'source_blocked',
                    f'Page {page}: source blockers did not survive replay')
            require(sha(run / entry['translation_review_path']) == sha(source / jobs[key]['report']),
                    f'Page {page}: findings or both-pass coverage changed from the saved canonical report')
    new_paths = sorted({path for directory in attempt_dirs for path in directory.rglob('*') if path.is_file()}
                       - old_paths | {run / 'pipeline/state.json', run / 'manifest.json'})
    output_advance = dict(result=result, phases=phases, proof=proof,
                          files={str(path.relative_to(run)): sha(path) for path in new_paths})
    result_bytes = len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) + 1
    advance_bytes = sum(p.stat().st_size for p in new_paths)
    return dict(import_ns=imports_ns, setup_ns=dict(planning=plan_setup_ns, advance=advance_setup_ns),
                planning=dict(elapsed_ns=plan_ns, counts=plan_counts, bytes=plan_bytes, output=output_plan),
                advance=dict(elapsed_ns=advance_ns, counts=advance_counts, bytes=advance_bytes,
                             cli_json_bytes=result_bytes, output=output_advance))


def execute(args):
    source, baseline, output = map(clean_path, (args.run, args.baseline_root, args.output))
    require(source.is_dir() and baseline.is_dir() and args.repeats > 0, 'Expected input directories and positive repeats')
    for read_only in (source, baseline, ROOT / 'scripts'):
        separate(output, read_only)
    require(baseline != ROOT, 'Baseline must be a separate source root')
    if output.exists():
        require(output.is_dir() and next(output.iterdir(), None) is None, 'Output directory must be new or empty')
    pages = args.pages.split(',')
    require(all(re.fullmatch(r'[1-9][0-9]*', p) for p in pages) and len(pages) == len(set(pages)),
            '--pages must list distinct physical page numbers separated by commas')
    require(len(pages) <= 2, 'Offline replay uses one batch of at most two saved review workers')
    manifest, inputs, jobs, observed = fixture(source, pages)
    pdf = clean_path(ROOT / manifest['source'])
    separate(output, pdf)
    observed[regular(pdf)] = manifest['source_sha256']
    check_bytes(pdf, manifest['source_sha256'])
    variants = dict(baseline=baseline, changed=ROOT)
    codes = {name: code_hashes(path) for name, path in variants.items()}
    for name in variants:
        require('scripts/manual_pipeline.py' in codes[name], f'Missing {name} pipeline code')
    if not output.exists():
        output.mkdir()

    def invoke(variant, config, mode, run):
        start = perf_counter_ns()
        process = subprocess.run([sys.executable, '-I', '-B', __file__, '_worker', str(variants[variant]),
                                  str(config), mode, str(run)], text=True, capture_output=True,
                                 check=False, timeout=120)
        require(process.returncode == 0, f'{variant} {mode}: {process.stderr.strip() or process.stdout.strip()}')
        return json.loads(process.stdout) | {'process_wall_ns': perf_counter_ns() - start}

    report = dict(kind='native-pipeline-ab-measurements', schema_version=1, source_run=str(source),
                  source_sha256=manifest['source_sha256'], rules_sha256=manifest['translation_rules_sha256'],
                  python=sys.executable, pages=list(map(int, pages)), code_sha256=codes, scope=dict(
                      replay='External local process replays saved decisions; no model, API or OCR',
                      historical_packet_rebase='Only path roots and the new packet ID; revisions/evidence unchanged',
                      normalized_timestamps=[], frozen_fixture_wall_clock=FIXTURE_CLOCK,
                      worker_completed_at=None, copy_and_setup_excluded=True), repeats=[])
    try:
        with TemporaryDirectory(prefix='.pipeline-ab-', dir=output) as temporary:
            work = clean_path(temporary)
            run = work / 'run'
            config = work / 'config.json'
            prior = [rel for rel in inputs if rel.startswith('pipeline/')]
            write(config, dict(source=str(source), source_root=str(ROOT), pdf=str(pdf),
                               jobs=jobs, prior_reports=prior))
            report['preflight'] = {name: invoke(name, config, 'preflight', source) for name in variants}
            for rel in prior:
                path = inside(work / 'prior', rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(regular(inside(source, rel)), path)

            def replay(variant, mode):
                tcopy = perf_counter_ns()
                run.mkdir()
                for rel in inputs:
                    if rel in prior:
                        continue
                    path = inside(run, rel)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(regular(inside(source, rel)), path)
                copy_ns = perf_counter_ns() - tcopy
                try:
                    sample = invoke(variant, config, mode, run)
                finally:
                    shutil.rmtree(run)
                    (work / 'events.json').unlink(missing_ok=True)
                    for page in pages:
                        (work / f'replay-{page}.json').unlink(missing_ok=True)
                return sample | {'copy_ns': copy_ns}

            reference = {}
            for i in range(args.repeats):
                order = list(variants) if i % 2 == 0 else list(reversed(variants))
                pair = dict(order=order)
                for variant in order:
                    sample = replay(variant, 'positive')
                    for scenario in ('planning', 'advance'):
                        output_value = sample[scenario].pop('output')
                        equivalent(reference.setdefault(scenario, output_value), output_value,
                                   f'{variant} repeat {i + 1}: {scenario}')
                    pair[variant] = sample
                report['repeats'].append(pair)
            a, b = (replay(variant, 'negative') for variant in variants)
            equivalent(a['advance']['output'], b['advance']['output'], 'changed dependency refusal')
            report['negative'] = {name: sample['advance'] for name, sample in zip(variants, (a, b), strict=True)}
            report['equivalence'] = dict(planning=True, advance=True, negative=True, reference=reference)
    finally:
        for path, digest in observed.items():
            check_bytes(path, digest)
        require(codes == {name: code_hashes(path) for name, path in variants.items()}, 'Code changed during A/B run')
    report['input_sha256_before_after'] = {str(path): digest for path, digest in observed.items()}
    report['medians'] = {scenario: {variant: median(r[variant][scenario]['elapsed_ns'] for r in report['repeats'])
                                  for variant in variants} for scenario in ('planning', 'advance')}
    path = output / 'measurements.json'
    write(path, report)
    print('| Operation | Baseline median, ms | Changed median, ms | Baseline / changed |')
    print('|---|---:|---:|---:|')
    for scenario, values in report['medians'].items():
        a, b = values.values()
        print(f'| {scenario} | {a / 1e6:.2f} | {b / 1e6:.2f} | {a / b:.3f}× |')
    print(path)


def main():
    if sys.argv[1:2] == ['_worker']:
        code, config, action, run = sys.argv[2:]
        print(json.dumps(child(clean_path(code), Path(config), action, clean_path(run)), ensure_ascii=False, allow_nan=False))
        return
    if not __package__:
        sys.path.insert(0, str(ROOT))
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('run', 'pages', 'baseline-root', 'output'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    try:
        execute(args)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')


if __name__ == '__main__':
    main()
