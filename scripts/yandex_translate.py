"""Yandex Cloud Translate v2 client for explicitly requested EN→RU drafts."""
from __future__ import annotations

from contextlib import closing
from http.client import HTTPException, HTTPSConnection
import json
import os
import re
from pathlib import Path

from scripts.manual_glossary import snapshot_pairs


_HOST = 'translate.api.cloud.yandex.net'
_PATH = '/translate/v2/translate'
_TIMEOUT = 30
_KEY_ENV = 'YANDEX_TRANSLATE_API_KEY'
_MAX_CHARACTERS = 10_000
_MAX_GLOSSARY_PAIRS = 50
_TOKEN = re.compile(r'\w+|[^\w\s]')


def _tokens(text: str) -> list[tuple[str, bool]]:
    """Include whether a space precedes a token; its width is immaterial."""
    tokens = []
    end = 0
    for match in _TOKEN.finditer(text):
        tokens.append((match[0].casefold(), match.start() > end))
        end = match.end()
    return tokens


def _term_index(pairs):
    index = {}
    for source, target in pairs.items():
        for name, text in (('sourceText', source), ('translatedText', target)):
            if len(text) > _MAX_CHARACTERS:
                raise ValueError(f'Yandex Translate glossary pair exceeds 10,000 {name} characters')
        first, *tail = _tokens(source)
        index.setdefault(first[0], []).append((tail, source, target))
    for candidates in index.values():
        candidates.sort(key=lambda item: len(item[0]), reverse=True)
    return index


def _matching_pairs(text, index):
    tokens = _tokens(text)
    matches = {}
    position = 0
    while position < len(tokens):
        start = position + 1
        for tail, source, target in index.get(tokens[position][0], ()):
            end = start + len(tail)
            if end <= len(tokens) and tokens[start:end] == tail:
                matches.setdefault(source, target)
                position = end
                break
        else:
            position = start
    return matches


def _exceeded(count, source_size, target_size):
    if count > _MAX_GLOSSARY_PAIRS:
        return '50 glossary pairs'
    if source_size > _MAX_CHARACTERS:
        return '10,000 glossary sourceText characters'
    if target_size > _MAX_CHARACTERS:
        return '10,000 glossary translatedText characters'
    return None


def _plan_batches(texts, index):
    batches = []
    start = size = source_size = target_size = 0
    pairs = {}
    for offset, text in enumerate(texts):
        length = len(text)
        if length > _MAX_CHARACTERS:
            raise ValueError(f'Yandex Translate field {offset + 1} exceeds 10,000 characters')
        try:
            text.encode('utf-8')
        except UnicodeError:
            raise ValueError(f'Yandex Translate field {offset + 1} contains invalid Unicode') from None
        hits = _matching_pairs(text, index)
        hit_source = sum(map(len, hits))
        hit_target = sum(map(len, hits.values()))
        if limit := _exceeded(len(hits), hit_source, hit_target):
            raise ValueError(f'Yandex Translate field {offset + 1} exceeds {limit}')
        new = [(en, ru) for en, ru in hits.items() if en not in pairs]
        new_source = sum(len(en) for en, _ in new)
        new_target = sum(len(ru) for _, ru in new)
        if size + length > _MAX_CHARACTERS or _exceeded(
                len(pairs) + len(new), source_size + new_source, target_size + new_target):
            batches.append((start, offset, pairs))
            start, size, pairs = offset, length, hits
            source_size, target_size = hit_source, hit_target
        else:
            size += length
            pairs.update(new)
            source_size += new_source
            target_size += new_target
    batches.append((start, len(texts), pairs))
    return batches


def _batch_payload(texts, glossary):
    payload = {
        'sourceLanguageCode': 'en',
        'targetLanguageCode': 'ru',
        'format': 'PLAIN_TEXT',
        'texts': texts,
    }
    if glossary:
        payload['glossaryConfig'] = {'glossaryData': {'glossaryPairs': glossary}}
    return payload


def _translate_batch(texts: list[str], glossary: list[dict[str, str]], key: str) -> list[str]:
    payload = _batch_payload(texts, glossary)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    except UnicodeError:
        raise ValueError('Yandex Translate request contains invalid Unicode') from None

    try:
        # A direct TLS connection, with no redirect, proxy or retry machinery.
        with closing(HTTPSConnection(_HOST, timeout=_TIMEOUT)) as connection:
            connection.request('POST', _PATH, body, {
                'Authorization': f'Api-Key {key}',
                'Content-Type': 'application/json; charset=utf-8',
            })
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise ValueError(f'Yandex Translate returned HTTP {response.status}')
                raw = response.read()
    except TimeoutError:
        raise ValueError('Yandex Translate request timed out') from None
    except HTTPException:
        raise ValueError('Yandex Translate returned an invalid or incomplete HTTP response') from None
    except OSError:
        raise ValueError('Yandex Translate connection failed') from None

    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError('Yandex Translate returned invalid JSON') from None
    return _validated_translations(data, len(texts))


def _validated_translations(data, expected_count):
    translations = data.get('translations') if isinstance(data, dict) else None
    if not isinstance(translations, list):
        raise ValueError('Yandex Translate response is missing its translations array')
    if len(translations) != expected_count:
        raise ValueError('Yandex Translate returned the wrong number of translations')

    result = []
    for item in translations:
        text = item.get('text') if isinstance(item, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ValueError('Yandex Translate returned a missing, non-string or blank translation')
        try:
            text.encode('utf-8')
        except UnicodeError:
            raise ValueError('Yandex Translate returned a translation with invalid Unicode') from None
        result.append(text)
    return result


def _api_key():
    key = os.environ.get(_KEY_ENV)
    if not key:
        raise ValueError(f'Set {_KEY_ENV} to a Yandex Cloud service account API key')
    if any(not '!' <= character <= '~' for character in key):
        raise ValueError(f'{_KEY_ENV} must contain only visible ASCII characters')
    return key


def _prepared_batches(texts, rules):
    if not isinstance(texts, list) or any(not isinstance(text, str) for text in texts):
        raise ValueError('Yandex Translate texts must be a list of strings')
    if not isinstance(rules, str):
        raise ValueError('Yandex Translate rules must be a string')
    batches = _plan_batches(texts, _term_index(snapshot_pairs(rules)))
    result = []
    for start, end, pairs in batches:
        glossary = [{'sourceText': en, 'translatedText': ru} for en, ru in pairs.items()]
        payload = _batch_payload(texts[start:end], glossary)
        try:
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            rules.encode('utf-8')
        except UnicodeError:
            raise ValueError('Yandex Translate request contains invalid Unicode') from None
        result.append((start, end, payload))
    return result


def preflight(texts, rules, *, journal_dir=None, allow_missing_parent=False):
    """Validate all inputs, cached batches and needed credentials, without writing."""
    if not texts:
        return None
    batches = _prepared_batches(texts, rules)
    if journal_dir is None:
        _api_key()
        return batches
    from scripts.manual_yandex_journal import make_plan, inspect, require_resolved, check_available
    check_available(journal_dir)
    plan = make_plan(rules, batches)
    _, histories = inspect(journal_dir, plan, allow_missing_parent=allow_missing_parent)
    require_resolved(plan, histories)
    if not histories or any(not h or 'success' not in h[-1] or 'rejected' in h[-1] for h in histories):
        _api_key()
    return plan


def translate_texts(texts: list[str], rules: str, *, journal_dir: Path | None = None) -> list[str]:
    """Translate complete fields in order; optionally reuse durable wire responses."""
    if not texts:
        return []
    plan = preflight(texts, rules, journal_dir=journal_dir)
    if journal_dir is not None:
        from scripts.manual_yandex_journal import execute
        def prepare_send():
            key = _api_key()
            def send(payload):
                glossary = payload.get('glossaryConfig', {}).get('glossaryData', {}).get('glossaryPairs', [])
                return _translate_batch(payload['texts'], glossary, key)
            return send
        return execute(journal_dir, plan, prepare_send)
    key = _api_key()
    result = []
    for _, _, payload in plan:
        glossary = payload.get('glossaryConfig', {}).get('glossaryData', {}).get('glossaryPairs', [])
        result.extend(_translate_batch(payload['texts'], glossary, key))
    return result
