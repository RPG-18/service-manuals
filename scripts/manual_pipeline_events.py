"""Collect explicitly delivered runtime events under the existing coordinator lock."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace


_REQUIRED = {'job', 'attempt', 'worker_id', 'outcome', 'worker_stopped',
             'worker_completed_at', 'reason'}


def timestamp(value, nullable=True):
    """Parse an explicit timezone-aware ISO timestamp; never infer missing time."""
    if value is None and nullable:
        return None
    if not isinstance(value, str) or 'T' not in value:
        raise ValueError('Expected timezone-aware ISO timestamp')
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('Expected timezone-aware ISO timestamp') from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('Expected timezone-aware ISO timestamp')
    return parsed


def retry_delay(value, now):
    deadline = timestamp(value)
    return None if deadline is None else max(0.0, (deadline - timestamp(now, False)).total_seconds())


def _event(value):
    if not isinstance(value, dict) or not _REQUIRED <= value.keys() or value.keys() - (_REQUIRED | {'retry_not_before'}):
        raise ValueError('Invalid completion event keys')
    if any(not isinstance(value[k], str) or not value[k].strip() for k in ('job', 'worker_id')):
        raise ValueError('Completion job and worker_id must be nonempty strings')
    if type(value['attempt']) is not int or value['attempt'] < 1:
        raise ValueError('Completion attempt must be a positive integer')
    if not isinstance(value['outcome'], str) or value['outcome'] not in {'completed', 'failed'}:
        raise ValueError('Invalid completion outcome')
    if type(value['worker_stopped']) is not bool:
        raise ValueError('Completion worker_stopped must be boolean')
    if not isinstance(value['reason'], str) or (value['outcome'] == 'failed' and not value['reason'].strip()):
        raise ValueError('Failed completion requires a reason')
    timestamp(value['worker_completed_at'])
    timestamp(value.get('retry_not_before'))
    return value


def _identity(value, state, *, attached=True):
    if not isinstance(value, dict) or not isinstance(value.get('job'), str) or type(value.get('attempt')) is not int:
        raise ValueError('Unresolvable completion identity')
    jobs = [job for job in state['jobs'] if job['id'] == value['job']]
    if len(jobs) != 1:
        raise ValueError('Unknown completion job')
    job = jobs[0]
    attempts = [attempt for attempt in job['attempts'] if attempt['number'] == value['attempt']]
    if len(attempts) != 1:
        raise ValueError('Unknown completion attempt')
    attempt = attempts[0]
    if attached and (not attempt.get('worker_id') or value.get('worker_id') != attempt['worker_id']):
        raise ValueError('Completion worker does not match attached worker')
    return job, attempt


def _record(p, path, value):
    if path.exists():
        if p.read(path) != value:
            raise ValueError('Conflicting immutable collection record')
    else:
        p.immutable(path, value)
    return value


def _diagnostics(p, state, job, message):
    job['error'] = message
    # Historical or wrongly identified events must not change the current owner.
    for page in job['pages']:
        record = state['pages'][str(page)]
        if record.get('job_id') == job['id']:
            record['diagnostics'] = [message]


def advance_locked(args, run, state, manifest, p):
    """Persist events, collect independent results, then refill exactly once.

    The caller owns the coordinator lock. Files are evidence, not a way to infer
    process completion. IO failures and durable commit errors deliberately escape.
    """
    p.require(isinstance(args.owner, str) and bool(args.owner.strip()), '--owner must not be empty')
    p.require(all(type(getattr(args, key)) is int and getattr(args, key) >= 0
                  for key in ('agent_slots', 'api_slots')), 'Slots must be nonnegative integers')
    document = p.read(Path(args.completions))
    p.require(isinstance(document, dict) and set(document) == {'kind', 'schema_version', 'events'}
              and document['kind'] == 'native-pipeline-completions'
              and type(document['schema_version']) is int and document['schema_version'] == 1
              and isinstance(document['events'], list), 'Unsupported completions kind/schema')
    seen, pending, errors = set(), [], []
    # Preflight duplicates and immutable conflicts before accepting any result.
    for value in document['events']:
        if isinstance(value, dict) and isinstance(value.get('job'), str) and type(value.get('attempt')) is int:
            identity = (value['job'], value['attempt'])
            p.require(identity not in seen, 'Duplicate completion event identity')
            seen.add(identity)
        try:
            job, attempt = _identity(value, state, attached=False)
        except ValueError as exc:
            errors.append({'event': value, 'diagnostic': str(exc)})
            continue
        directory = p.path_for(run, attempt['directory'])
        completion = directory / 'completion.json'
        p.require(attempt.get('completion_sha256') is None or
                  p.digest(completion) == attempt['completion_sha256'], 'Changed immutable completion record')
        collection = directory / 'collection.json'
        p.require(attempt.get('collection_sha256') is None or
                  p.digest(collection) == attempt['collection_sha256'], 'Changed immutable collection record')
        previous = p.read(completion) if completion.exists() else None
        if previous is not None:
            p.require(isinstance(previous, dict)
                      and set(previous) == {'kind', 'schema_version', 'received_at', 'event'}
                      and previous['kind'] == 'native-pipeline-completion'
                      and type(previous['schema_version']) is int and previous['schema_version'] == 1
                      and previous['event'] == value, 'Conflicting persisted completion event')
            timestamp(previous['received_at'], False)
        try:
            event = _event(value)
            _identity(event, state)
        except ValueError as exc:
            errors.append({'event': value, 'diagnostic': str(exc)})
            continue
        pending.append((job, attempt, event, directory, previous))
    for error in errors:
        try:
            job, attempt = _identity(error['event'], state, attached=False)
        except ValueError:
            continue
        encoded = json.dumps(error['event'], sort_keys=True, ensure_ascii=False).encode()
        name = 'collection-invalid-' + hashlib.sha256(encoded).hexdigest() + '.json'
        path = p.path_for(run, attempt['directory']) / name
        if not path.exists():
            _record(p, path, dict(kind='native-pipeline-collection', schema_version=1,
                job=job['id'], attempt=attempt['number'], collected_at=p.now(),
                outcome='invalid_event', diagnostic=error['diagnostic']))
        _diagnostics(p, state, job, error['diagnostic'])
    for job, attempt, event, directory, previous in pending:
        if previous is None:
            previous = dict(kind='native-pipeline-completion', schema_version=1,
                            received_at=p.now(), event=event)
            p.immutable(directory / 'completion.json', previous)
        attempt.update(completion_path=p.relative(run, directory / 'completion.json'),
                       completion_sha256=p.digest(directory / 'completion.json'))
        if event.get('retry_not_before') is not None and attempt.get('retry_delay_recorded_at') is None:
            attempt['retry_delay_recorded_at'] = previous['received_at']
        attempt.update(worker_completed_at=event['worker_completed_at'],
                       worker_stopped=attempt.get('worker_stopped') is True or event['worker_stopped'],
                       retry_not_before=event.get('retry_not_before'))
    p.save(run, state)
    collections = []
    for job, attempt, event, directory, previous in pending:
        path = directory / 'collection.json'
        if path.exists():
            record = p.read(path)
            p.require(isinstance(record, dict) and
                      set(record) in ({'kind', 'schema_version', 'job', 'attempt', 'collected_at', 'outcome', 'diagnostic'},
                                      {'kind', 'schema_version', 'job', 'attempt', 'collected_at', 'outcome', 'diagnostic', 'result'})
                      and record['kind'] == 'native-pipeline-collection'
                      and type(record['schema_version']) is int and record['schema_version'] == 1
                      and record['job'] == job['id'] and record['attempt'] == attempt['number']
                      and record['outcome'] in {'accepted', 'failed', 'stale', 'invalid_event', 'awaiting_worker_stop'}
                      and (record['diagnostic'] is None or isinstance(record['diagnostic'], str)),
                      'Invalid persisted collection record')
            timestamp(record['collected_at'], False)
            if record['outcome'] == 'accepted':
                p.require(record.get('result') == p.read(p.path_for(run, attempt['receipt_path'])),
                          'Changed collection receipt')
            attempt.update(collection_path=p.relative(run, path), collection_sha256=p.digest(path))
            p.save(run, state)
            collections.append(record)
            continue
        if attempt.get('first_collect_at') is None:
            attempt['first_collect_at'] = p.now()
        p.save(run, state)
        diagnostic, result = None, None
        if not event['worker_stopped']:
            outcome = 'awaiting_worker_stop'
        elif (previous is not None and job['attempts'][-1] is attempt
              and job['state'] in {'failed', 'stale'}):
            # The terminal state checkpoint can precede collection publication.
            outcome, diagnostic = job['state'], job.get('error')
        elif job['attempts'][-1] is not attempt or (job['state'] != 'succeeded' and any(
                state['pages'][str(page)].get('job_id') != job['id'] for page in job['pages'])):
            outcome, diagnostic = 'invalid_event', 'Completion no longer owns the current attempt/targets'
        elif job['state'] == 'succeeded':
            outcome = 'accepted'
            result = p._accept_locked(SimpleNamespace(job=job['id'], attempt=attempt['number']),
                                      run, state, p.read(run / 'manifest.json'))
        elif job['state'] not in p.ACTIVE:
            outcome, diagnostic = 'invalid_event', 'Completion job is not active'
        elif p.intent_for(run, job, attempt) or job['state'] == 'committing':
            raise ValueError('Unfinished commit; use resume')
        elif event['outcome'] == 'failed':
            outcome, diagnostic = 'failed', event['reason']
            job['state'] = 'failed'
            attempt.update(error=diagnostic, finished_at=p.now())
            p.phases(state, job, 'needs_attention')
        else:
            try:
                prepared = p.fresh_job(run, job)
            except (ValueError, KeyError) as exc:
                outcome, diagnostic = 'stale', str(exc)
                job.update(state='stale', error=diagnostic)
                if job['kind'] in p.en_queue.KINDS:
                    try:
                        p.en_queue.replan_stale(run, state, job)
                    except (ValueError, OSError, KeyError) as changed:
                        p.phases(state, job, 'needs_attention')
                        _diagnostics(p, state, job, str(changed))
                else:
                    p.phases(state, job, 'draft_ready' if job['kind'] in {'draft', 'postedit'} else 'review_ready')
                    for page in job['pages']:
                        state['pages'][str(page)]['en_sha256'] = None
            else:
                try:
                    result = p._accept_locked(SimpleNamespace(job=job['id'], attempt=attempt['number']),
                                              run, state, p.read(run / 'manifest.json'), prepared=prepared)
                    outcome = 'accepted'
                except (ValueError, KeyError, TypeError) as exc:
                    # No production mutation may be downgraded into worker failure.
                    if p.intent_for(run, job, attempt) or job['state'] == 'committing':
                        raise
                    outcome, diagnostic = 'failed', str(exc)
                    job['state'] = 'failed'
                    attempt.update(error=diagnostic, finished_at=p.now())
                    p.phases(state, job, 'needs_attention')
        if diagnostic is not None:
            _diagnostics(p, state, job, diagnostic)
            errors.append(dict(job=job['id'], attempt=attempt['number'], diagnostic=diagnostic))
        p.save(run, state)
        record = dict(kind='native-pipeline-collection', schema_version=1, job=job['id'],
                      attempt=attempt['number'], collected_at=p.now(), outcome=outcome,
                      diagnostic=diagnostic)
        if result is not None:
            record['result'] = result
        collections.append(_record(p, path, record))
        attempt.update(collection_path=p.relative(run, path), collection_sha256=p.digest(path))
        p.save(run, state)
    # Dispatch's existing intent barrier also covers unrelated unfinished commits.
    dispatched = p._dispatch_locked(args, run, state, p.read(run / 'manifest.json'))
    return dict(collections=collections, errors=errors, assignments=dispatched['assignments'])
