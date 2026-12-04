"""Durable, explicitly retried Yandex HTTP batch journal (never stores credentials)."""
from contextlib import contextmanager
from datetime import datetime, timezone
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from scripts.manual_pipeline_io import durable_json, durable_mkdir

ENDPOINT = 'https://translate.api.cloud.yandex.net/translate/v2/translate'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                     sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def make_plan(rules, batches):
    return {'kind': 'yandex-batch-journal', 'schema_version': 1,
            'rules_sha256': hashlib.sha256(rules.encode('utf-8')).hexdigest(),
            'endpoint': ENDPOINT, 'batches': [dict(index=i, start=start, end=end,
             payload=payload, request_sha256=digest(payload))
             for i, (start, end, payload) in enumerate(batches, 1)]}


def _error(message):
    raise ValueError('Yandex journal: ' + message)


def checked_path(path, *, allow_missing_parent=False):
    path = Path(path)
    if '..' in path.parts:
        _error('parent traversal is forbidden')
    path = path.absolute()
    for component in (path, *path.parents):
        if component.is_symlink():
            _error('symlinks are forbidden')
        if component.exists() and not component.is_dir():
            _error('expected a directory')
    if not allow_missing_parent and not path.parent.is_dir():
        _error('parent directory does not exist')
    return path


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            _error('duplicate JSON key')
        value[key] = item
    return value


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_object,
                          parse_constant=lambda _: _error('non-finite JSON value'))
    except (OSError, ValueError, UnicodeError, RecursionError):
        _error('invalid ' + path.name)


def _keys(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys.split()):
        _error('invalid record fields')


def _number(value):
    return type(value) is int and value > 0


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def _time(value):
    try:
        if not isinstance(value, str) or datetime.fromisoformat(value).utcoffset().total_seconds() != 0:
            _error('invalid UTC timestamp')
    except (ValueError, AttributeError, OverflowError):
        _error('invalid UTC timestamp')


def check_available(path):
    """Probe an existing lock without creating a directory or lockfile."""
    try:
        import fcntl
    except ImportError:
        _error('fcntl locking is unavailable on this platform')
    path = checked_path(path, allow_missing_parent=True)
    lock = path / '.lock'
    if lock.is_symlink():
        _error('symlinks are forbidden')
    if lock.exists():
        if not lock.is_file():
            _error('invalid lockfile')
        with lock.open('rb') as stream:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Yandex journal is in use') from None
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _entries(path, allowed):
    for child in path.iterdir():
        if child.is_symlink() or child.name not in allowed:
            _error('unexpected entry: ' + child.name)


def _validate_plan(plan):
    _keys(plan, 'kind schema_version rules_sha256 endpoint batches')
    if (plan['kind'] != 'yandex-batch-journal' or type(plan['schema_version']) is not int
            or plan['schema_version'] != 1 or not _hash(plan['rules_sha256'])
            or plan['endpoint'] != ENDPOINT or not isinstance(plan['batches'], list) or not plan['batches']):
        _error('invalid plan')
    end = 0
    for index, batch in enumerate(plan['batches'], 1):
        _keys(batch, 'index start end payload request_sha256')
        if (type(batch['index']) is not int or batch['index'] != index
                or type(batch['start']) is not int or batch['start'] != end
                or not _number(batch['end']) or batch['end'] <= end):
            _error('invalid batch range')
        payload = batch['payload']
        if not isinstance(payload, dict) or set(payload) not in (
                {'sourceLanguageCode', 'targetLanguageCode', 'format', 'texts'},
                {'sourceLanguageCode', 'targetLanguageCode', 'format', 'texts', 'glossaryConfig'}):
            _error('invalid payload')
        if (payload['sourceLanguageCode'] != 'en' or payload['targetLanguageCode'] != 'ru'
                or payload['format'] != 'PLAIN_TEXT' or not isinstance(payload['texts'], list)
                or len(payload['texts']) != batch['end'] - end
                or any(not isinstance(text, str) for text in payload['texts'])
                or sum(map(len, payload['texts'])) > 10000):
            _error('invalid payload')
        if 'glossaryConfig' in payload:
            config = payload['glossaryConfig']
            _keys(config, 'glossaryData')
            _keys(config['glossaryData'], 'glossaryPairs')
            pairs = config['glossaryData']['glossaryPairs']
            if not isinstance(pairs, list) or not pairs or len(pairs) > 50:
                _error('invalid glossary')
            for pair in pairs:
                _keys(pair, 'sourceText translatedText')
                if any(not isinstance(v, str) or not v.strip() for v in pair.values()):
                    _error('invalid glossary')
            if any(sum(len(p[k]) for p in pairs) > 10000 for k in ('sourceText', 'translatedText')):
                _error('invalid glossary size')
        try:
            valid_hash = digest(payload)
        except (ValueError, UnicodeError):
            _error('invalid payload encoding')
        if batch['request_sha256'] != valid_hash:
            _error('request hash mismatch')
        end = batch['end']


def inspect(path, expected=None, *, allow_missing_parent=False):
    """Validate the entire journal without changing it; return plan and batch histories."""
    path = checked_path(path, allow_missing_parent=allow_missing_parent)
    if not path.exists():
        return expected, []
    if not path.is_dir():
        _error('expected journal directory')
    if any(p.is_symlink() for p in path.iterdir()):
        _error('symlinks are forbidden')
    if not (path / 'plan.json').is_file():
        _error('existing directory has no complete plan')
    plan = _read(path / 'plan.json')
    _validate_plan(plan)
    if expected is not None and plan != expected:
        _error('plan mismatch')
    names = {'.lock', 'plan.json'} | {f'batch-{b["index"]:04d}' for b in plan['batches']}
    _entries(path, names)
    if (path / '.lock').exists() and not (path / '.lock').is_file():
        _error('invalid lockfile')
    histories = []
    from scripts.yandex_translate import _validated_translations
    for batch in plan['batches']:
        directory = path / f'batch-{batch["index"]:04d}'
        history = []
        if directory.exists():
            if not directory.is_dir():
                _error('invalid batch directory')
            children = sorted(directory.iterdir())
            _entries(directory, {f'attempt-{n:04d}' for n in range(1, len(children) + 1)})
            for n, attempt_path in enumerate(children, 1):
                if not attempt_path.is_dir():
                    _error('invalid attempt directory')
                _entries(attempt_path, {'started.json', 'success.json', 'error.json', 'retry.json', 'rejected.json'})
                records = {p.stem: _read(p) for p in attempt_path.iterdir()}
                if n > 1 and (not history[-1].get('retry') or
                              ('success' in history[-1] and 'rejected' not in history[-1])):
                    _error('attempt has no retry authorization')
                if not records:
                    history.append(records)
                    continue
                if 'started' not in records or ('success' in records and 'error' in records):
                    _error('inconsistent attempt records')
                if 'rejected' in records and 'success' not in records:
                    _error('rejection requires a success')
                for name, record in records.items():
                    fields = {'started': 'started_at retry_of', 'success': 'translations translations_sha256 completed_at',
                              'error': 'failed_at message', 'retry': 'reason',
                              'rejected': 'batch success_sha256 rejected_at reason'}[name]
                    if name == 'retry' and 'rejected' in records:
                        fields += ' rejection_sha256'
                    _keys(record, 'request_sha256 attempt ' + fields)
                    if (record['request_sha256'] != batch['request_sha256']
                            or type(record['attempt']) is not int or record['attempt'] != n):
                        _error('attempt identity mismatch')
                    if name == 'started':
                        retry_of = record['retry_of']
                        if (n == 1 and retry_of is not None) or (n > 1 and (type(retry_of) is not int or retry_of != n - 1)):
                            _error('invalid retry chain')
                        _time(record['started_at'])
                    elif name == 'success':
                        texts = record['translations']
                        if not isinstance(texts, list):
                            _error('invalid cached translations')
                        _validated_translations({'translations': [{'text': t} for t in texts]}, batch['end'] - batch['start'])
                        if record['translations_sha256'] != digest(texts):
                            _error('translations hash mismatch')
                        _time(record['completed_at'])
                    elif name == 'error':
                        _time(record['failed_at'])
                        if not isinstance(record['message'], str) or not record['message']:
                            _error('invalid error message')
                    elif name == 'rejected':
                        if (type(record['batch']) is not int or record['batch'] != batch['index']
                                or record['success_sha256'] != digest(records['success'])
                                or not isinstance(record['reason'], str) or not record['reason'].strip()):
                            _error('invalid success rejection')
                        _time(record['rejected_at'])
                    elif (not isinstance(record['reason'], str) or not record['reason'].strip()
                          or ('success' in records and 'rejected' not in records)
                          or ('rejected' in records and record['rejection_sha256'] != digest(records['rejected']))):
                        _error('invalid retry authorization')
                history.append(records)
        histories.append(history)
    return plan, histories


def pending(plan, histories):
    return [{'batch': b['index'], 'attempt': len(h)} for b, h in zip(plan['batches'], histories)
            if h and 'started' in h[-1] and ('success' not in h[-1] or 'rejected' in h[-1])
            and 'retry' not in h[-1]]


def require_resolved(plan, histories):
    unresolved = pending(plan, histories)
    if unresolved:
        _error('explicit retry required for ' + ', '.join(f'batch {p["batch"]} attempt {p["attempt"]}' for p in unresolved))


@contextmanager
def locked(path, *, create=False):
    try:
        import fcntl
    except ImportError:
        _error('fcntl locking is unavailable on this platform')
    path = checked_path(path)
    if not path.exists():
        if not create:
            _error('journal does not exist')
        durable_mkdir(path)
    if (path / '.lock').is_symlink():
        _error('symlinks are forbidden')
    with (path / '.lock').open('a+b') as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Yandex journal is in use') from None
        try:
            yield path
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def execute(path, plan, prepare_send):
    """Prepare the sender under lock, only if validated histories need HTTP."""
    new = not Path(path).exists()
    with locked(path, create=True) as path:
        if new and set(p.name for p in path.iterdir()) == {'.lock'}:
            durable_json(path / 'plan.json', plan)
        _, histories = inspect(path, plan)
        require_resolved(plan, histories)
        needs_send = any(not h or 'success' not in h[-1] or 'rejected' in h[-1] for h in histories)
        send = prepare_send() if needs_send else None
        result = []
        for batch, history in zip(plan['batches'], histories):
            if history and 'success' in history[-1] and 'rejected' not in history[-1]:
                result.extend(history[-1]['success']['translations'])
                continue
            n = len(history) + 1 if history and history[-1] else max(1, len(history))
            directory = path / f'batch-{batch["index"]:04d}' / f'attempt-{n:04d}'
            durable_mkdir(directory)
            identity = {'request_sha256': batch['request_sha256'], 'attempt': n}
            durable_json(directory / 'started.json', dict(identity, started_at=timestamp(), retry_of=n-1 or None))
            try:
                texts = send(batch['payload'])
            except Exception as error:
                # Only the client's fixed diagnostic messages are eligible for persistence.
                message = str(error) if isinstance(error, ValueError) and str(error).startswith('Yandex Translate ') else 'Yandex Translate request failed'
                durable_json(directory / 'error.json', dict(identity, failed_at=timestamp(), message=message))
                raise
            durable_json(directory / 'success.json', dict(identity, translations=texts,
                         translations_sha256=digest(texts), completed_at=timestamp()))
            result.extend(texts)
        return result


def reject_success(journal_dir: Path, batch_index: int, attempt_index: int, reason: str) -> dict:
    """Reject an intact latest wire success without authorizing another request."""
    if not _number(batch_index) or not _number(attempt_index) or not isinstance(reason, str) or not reason.strip():
        _error('rejection requires positive batch/attempt and a nonempty reason')
    inspect(journal_dir)
    with locked(journal_dir) as path:
        plan, histories = inspect(path)
        if batch_index > len(histories):
            _error('unknown batch')
        history = histories[batch_index - 1]
        if len(history) != attempt_index or not history or 'success' not in history[-1]:
            _error('rejection must name the last successful attempt')
        latest = history[-1]
        existing = latest.get('rejected')
        if existing is not None:
            if existing['reason'] != reason:
                _error('success rejection mismatch')
            return existing
        if 'retry' in latest:
            _error('success already has retry authorization')
        record = {'request_sha256': plan['batches'][batch_index - 1]['request_sha256'],
                  'batch': batch_index, 'attempt': attempt_index,
                  'success_sha256': digest(latest['success']), 'rejected_at': timestamp(), 'reason': reason}
        durable_json(path / f'batch-{batch_index:04d}' / f'attempt-{attempt_index:04d}' / 'rejected.json', record)
        return record


def authorize_retry(journal_dir: Path, batch_index: int, attempt_index: int, reason: str) -> dict:
    if not _number(batch_index) or not _number(attempt_index) or not isinstance(reason, str) or not reason.strip():
        _error('retry requires positive batch/attempt and a nonempty reason')
    inspect(journal_dir)
    with locked(journal_dir) as path:
        plan, histories = inspect(path)
        if batch_index > len(histories):
            _error('unknown batch')
        history = histories[batch_index - 1]
        if (len(history) != attempt_index or not history or 'started' not in history[-1]
                or ('success' in history[-1] and 'rejected' not in history[-1])):
            _error('retry must name the last unresolved started attempt')
        record = {'request_sha256': plan['batches'][batch_index - 1]['request_sha256'],
                  'attempt': attempt_index, 'reason': reason}
        if 'rejected' in history[-1]:
            record['rejection_sha256'] = digest(history[-1]['rejected'])
        existing = history[-1].get('retry')
        if existing is not None and existing != record:
            _error('retry authorization mismatch')
        if existing is None:
            durable_json(path / f'batch-{batch_index:04d}' / f'attempt-{attempt_index:04d}' / 'retry.json', record)
        return record


def journal_status(journal_dir: Path) -> dict:
    plan, histories = inspect(journal_dir, allow_missing_parent=True)
    if not histories:
        return {'pending': [], 'new_attempts': 0, 'reused_batches': 0, 'attempted_wire_characters': 0}
    return {'pending': pending(plan, histories),
            'new_attempts': sum('started' in a for h in histories for a in h),
            'reused_batches': sum(bool(h and 'success' in h[-1] and 'rejected' not in h[-1]) for h in histories),
            'attempted_wire_characters': sum(sum(map(len, b['payload']['texts'])) * sum('started' in a for a in h)
                                            for b, h in zip(plan['batches'], histories))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('authorize-retry', 'reject-success'):
        action = commands.add_parser(command)
        action.add_argument('--journal', type=Path, required=True)
        action.add_argument('--batch', type=int, required=True)
        action.add_argument('--attempt', type=int, required=True)
        action.add_argument('--reason', required=True)
    args = parser.parse_args(argv)
    try:
        action = authorize_retry if args.command == 'authorize-retry' else reject_success
        print(json.dumps(action(args.journal, args.batch, args.attempt, args.reason), ensure_ascii=False))
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
