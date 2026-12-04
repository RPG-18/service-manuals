"""Offline contract tests for the Yandex Translate v2 client."""
from http.client import BadStatusLine
import json
from contextlib import contextmanager
import os
import multiprocessing
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
import unittest
from unittest.mock import MagicMock, patch

from scripts.yandex_translate import preflight, translate_texts
from scripts import manual_yandex_journal as journal
from scripts import manual_pipeline_io as durable_io
from tests.test_manual_glossary import BEGIN, END, LINK, TABLE, term


KEY = 'test-service-account-key'


def snapshot(*rows):
    glossary = TABLE + ''.join(rows)
    return (f'WARNING → ПРЕДУПРЕЖДЕНИЕ\n{LINK}\n{BEGIN}\n{glossary}\n{END}\n'
            'КОНТЕКСТ\nold term → старый термин\n')


RULES = snapshot(term('camshaft', 'распределительный вал'),
                 term('brake caliper', 'тормозной суппорт', variants='brake calliper'))


def glossary_pairs(payload):
    return payload['glossaryConfig']['glossaryData']['glossaryPairs']


def response(status=200, *, raw=b''):
    reply = MagicMock(status=status)
    reply.__enter__.return_value = reply
    reply.read.return_value = raw
    return reply


def success(*texts):
    return response(raw=json.dumps({'translations': [{'text': text} for text in texts]}).encode())


class YandexTranslateTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'YANDEX_TRANSLATE_API_KEY': KEY}, clear=True)
        connection = patch('scripts.yandex_translate.HTTPSConnection')
        self.addCleanup(env.stop)
        self.addCleanup(connection.stop)
        env.start()
        self.connection = connection.start()
        self.http = self.connection.return_value

    def test_request_contains_only_texts_and_approved_glossary(self):
        self.http.getresponse.return_value = success('  Суппорт\n')
        text = 'Brake caliper\n'
        self.assertEqual(translate_texts([text], RULES), ['  Суппорт\n'])
        self.connection.assert_called_once()
        self.assertEqual(self.connection.call_args.args, ('translate.api.cloud.yandex.net',))
        self.assertGreater(self.connection.call_args.kwargs['timeout'], 0)
        self.http.request.assert_called_once()
        method, path, body, headers = self.http.request.call_args.args
        self.assertEqual((method, path), ('POST', '/translate/v2/translate'))
        self.assertEqual(headers, {
            'Authorization': f'Api-Key {KEY}',
            'Content-Type': 'application/json; charset=utf-8',
        })
        self.assertEqual(json.loads(body), {
            'sourceLanguageCode': 'en',
            'targetLanguageCode': 'ru',
            'format': 'PLAIN_TEXT',
            'texts': [text],
            'glossaryConfig': {'glossaryData': {'glossaryPairs': [
                {'sourceText': 'brake caliper', 'translatedText': 'тормозной суппорт'},
            ]}},
        })
        self.http.close.assert_called_once()

    def test_batches_count_characters_and_preserve_order_and_texts(self):
        first, second, third, fourth = 'а' * 6000, 'ё' * 4000, 'x' * 10000, ' y '
        self.http.getresponse.side_effect = [success('a', 'b'), success('c'), success('d')]
        self.assertEqual(translate_texts([first, second, third, fourth], RULES), ['a', 'b', 'c', 'd'])
        requests = [json.loads(call.args[2]) for call in self.http.request.call_args_list]
        self.assertEqual([payload['texts'] for payload in requests], [[first, second], [third], [fourth]])
        self.assertTrue(all('glossaryConfig' not in payload for payload in requests))

    def test_late_oversized_field_prevents_all_requests(self):
        with self.assertRaisesRegex(ValueError, 'field 3 exceeds 10,000 characters'):
            translate_texts(['a' * 10000, 'b', 'c' * 10001], RULES)
        self.connection.assert_not_called()

    def test_empty_input_needs_no_key_and_alternative_credentials_are_ignored(self):
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        os.environ.update(YANDEX_IAM_TOKEN=KEY, YANDEX_FOLDER_ID='not-used')
        self.assertEqual(translate_texts([], ''), [])
        with self.assertRaisesRegex(ValueError, 'YANDEX_TRANSLATE_API_KEY'):
            translate_texts(['text'], RULES)
        self.connection.assert_not_called()

    def test_header_injection_is_rejected_before_connecting(self):
        os.environ['YANDEX_TRANSLATE_API_KEY'] = f'{KEY}\r\nX-Other: secret'
        with self.assertRaisesRegex(ValueError, 'visible ASCII') as error:
            translate_texts(['text'], RULES)
        self.assertNotIn(KEY, str(error.exception))
        self.connection.assert_not_called()

    def test_invalid_glossary_is_not_silently_omitted_or_trimmed(self):
        for rules, expected in [
            (snapshot('INVALID LINE'), 'malformed'),
            (snapshot(), 'empty'),
            (snapshot(term('source', '')), 'empty column'),
            (snapshot(term('a' * 10001, 'б')), '10,000 sourceText'),
            (snapshot(term('a', 'я' * 10001)), '10,000 translatedText'),
            (RULES.replace(BEGIN, ''), 'exactly one pair'),
            (RULES + END, 'exactly one pair'),
            (RULES.replace(BEGIN, ' ' + BEGIN), 'Malformed glossary markers'),
        ]:
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    translate_texts(['text'], rules)
        self.connection.assert_not_called()

    def test_whole_terms_longest_matches_explicit_forms_and_manual_statuses(self):
        rules = snapshot(
            term('bearing', 'подшипник'),
            term('bearing shell', 'вкладыш подшипника', variants='bearing shells → вкладыши подшипников'),
            term('wheel', 'колесо'),
            term('O-ring', 'уплотнительное кольцо'),
            term('brake caliper', 'тормозной суппорт', variants='brake calliper'),
            term('shaft', 'вал; ось', status='context'),
            term('LH', 'LH', status='preserve'),
            term('Sprang', 'значение не установлено', status='unresolved'),
        )
        texts = ['BEARING\t SHELL, bearing shells; wheelbase O ring, LH shaft Sprang',
                 'brake CALLIPER — o-ring — bearing, BRAKE CALLIPER']
        self.http.getresponse.return_value = success('один', 'два')
        self.assertEqual(translate_texts(texts, rules), ['один', 'два'])
        payload = json.loads(self.http.request.call_args.args[2])
        self.assertEqual(payload['texts'], texts)
        self.assertEqual(glossary_pairs(payload), [
            {'sourceText': 'bearing shell', 'translatedText': 'вкладыш подшипника'},
            {'sourceText': 'bearing shells', 'translatedText': 'вкладыши подшипников'},
            {'sourceText': 'brake calliper', 'translatedText': 'тормозной суппорт'},
            {'sourceText': 'O-ring', 'translatedText': 'уплотнительное кольцо'},
            {'sourceText': 'bearing', 'translatedText': 'подшипник'},
        ])

    def test_does_not_join_adjacent_fields_or_pass_unused_pairs(self):
        self.http.getresponse.return_value = success('тормоз', 'суппорт')
        translate_texts(['brake', 'caliper'], RULES)
        payload = json.loads(self.http.request.call_args.args[2])
        self.assertNotIn('glossaryConfig', payload)

    def test_51_distinct_terms_in_separate_fields_create_two_disjoint_batches(self):
        texts = [f'part{i}' for i in range(51)]
        rules = snapshot(*(term(en, f'деталь{i}') for i, en in reversed(list(enumerate(texts)))))
        expected = [f'перевод{i}' for i in range(51)]
        self.http.getresponse.side_effect = [success(*expected[:50]), success(*expected[50:])]
        self.assertEqual(translate_texts(texts, rules), expected)
        requests = [json.loads(call.args[2]) for call in self.http.request.call_args_list]
        self.assertEqual([request['texts'] for request in requests], [texts[:50], texts[50:]])
        self.assertEqual([[pair['sourceText'] for pair in glossary_pairs(request)] for request in requests],
                         [texts[:50], texts[50:]])

    def test_oversized_glossary_in_last_field_prevents_all_requests(self):
        terms = [f'match{i}' for i in range(51)]
        for glossary, text, limit in (
            (snapshot(*(term(en, 'деталь') for en in terms)), ' '.join(terms), '50 glossary pairs'),
            (snapshot(term('alpha' + ' ' * 5000 + 'item', 'а'),
                      term('beta' + ' ' * 5000 + 'item', 'б')),
             'alpha item beta item', '10,000 glossary sourceText'),
            (snapshot(term('alpha', 'а' * 5000), term('beta', 'б' * 5001)),
             'alpha beta', '10,000 glossary translatedText'),
        ):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, f'field 3 exceeds {limit}'):
                    translate_texts(['x' * 10_000, 'y', text], glossary)
                self.connection.assert_not_called()

    def test_each_glossary_character_limit_can_split_between_whole_fields(self):
        for alpha, beta in [
            (('alpha' + ' ' * 5000 + 'item', 'а'), ('beta' + ' ' * 5000 + 'item', 'б')),
            (('alpha item', 'а' * 5000), ('beta item', 'б' * 5001)),
        ]:
            with self.subTest(language='source' if len(alpha[0]) > 5000 else 'target'):
                self.http.request.reset_mock()
                self.http.getresponse.side_effect = [success('первый', 'повтор'), success('второй')]
                texts = ['Alpha item', 'ALPHA\tITEM', 'Beta item']
                self.assertEqual(translate_texts(texts, snapshot(term(*alpha), term(*beta))),
                                 ['первый', 'повтор', 'второй'])
                requests = [json.loads(call.args[2]) for call in self.http.request.call_args_list]
                self.assertEqual([request['texts'] for request in requests], [texts[:2], texts[2:]])
                self.assertEqual([glossary_pairs(request) for request in requests],
                                 [[{'sourceText': en, 'translatedText': ru}] for en, ru in (alpha, beta)])

    def test_http_failures_do_not_read_response_bodies_or_redirect(self):
        for status in (302, 401, 503):
            with self.subTest(status=status):
                reply = response(status=status, raw=KEY.encode())
                reply.getheader.return_value = 'https://other.example/collect'
                self.http.getresponse.return_value = reply
                self.http.request.reset_mock()
                with self.assertRaisesRegex(ValueError, f'HTTP {status}') as error:
                    translate_texts(['text'], RULES)
                self.assertNotIn(KEY, str(error.exception))
                reply.read.assert_not_called()
                reply.getheader.assert_not_called()
                self.http.request.assert_called_once()

    def test_transport_errors_are_sanitized_without_retry(self):
        for failure, expected in [
            (TimeoutError(KEY), 'timed out'),
            (OSError(KEY), 'connection failed'),
            (BadStatusLine(KEY), 'invalid or incomplete HTTP response'),
        ]:
            with self.subTest(expected=expected):
                self.http.getresponse.side_effect = failure
                self.http.request.reset_mock()
                with self.assertRaisesRegex(ValueError, expected) as error:
                    translate_texts(['text'], RULES)
                self.assertNotIn(KEY, ''.join(traceback.format_exception(error.exception)))
                self.http.request.assert_called_once()

    def test_response_must_contain_one_nonblank_string_per_text(self):
        for raw, expected in [
            (KEY.encode(), 'invalid JSON'),
            (b'\xff', 'invalid JSON'),
            (b'', 'invalid JSON'),
            (b'[]', 'translations array'),
            (b'{"translations": {}}', 'translations array'),
            (b'{"translations": []}', 'wrong number'),
            (b'{"translations": [{"text": "a"}, {"text": "b"}]}', 'wrong number'),
            (b'{"translations": [1]}', 'non-string'),
            (b'{"translations": [{}]}', 'missing'),
            (b'{"translations": [{"text": "\\ud800"}]}', 'invalid Unicode'),
            (b'{"translations": [{"text": 1}]}', 'non-string'),
            (b'{"translations": [{"text": ""}]}', 'blank translation'),
            (b'{"translations": [{"text": "  \\t"}]}', 'blank translation'),
        ]:
            with self.subTest(raw=raw):
                self.http.getresponse.return_value = response(raw=raw)
                with self.assertRaisesRegex(ValueError, expected) as error:
                    translate_texts(['text'], RULES)
                self.assertNotIn(KEY, ''.join(traceback.format_exception(error.exception)))


def _process_translate(path, pipe, release):
    """Block inside the synthetic transport, after the durable started marker."""
    try:
        with patch.dict(os.environ, {'YANDEX_TRANSLATE_API_KEY': KEY}, clear=True):
            with patch('scripts.yandex_translate.HTTPSConnection') as connection:
                http = connection.return_value
                def request(*args):
                    pipe.send(('started', json.loads(args[2])))
                    if not release.wait(5):
                        raise RuntimeError('test barrier timed out')
                http.request.side_effect = request
                http.getresponse.return_value = success('ответ')
                result = translate_texts(['camshaft'], RULES, journal_dir=Path(path))
                pipe.send(('result', result))
    except BaseException as error:
        pipe.send(('error', str(error)))
    finally:
        pipe.close()


class YandexJournalTest(unittest.TestCase):
    def setUp(self):
        YandexTranslateTest.setUp(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / 'journal'

    def translate(self, texts=None, rules=RULES):
        return translate_texts(['camshaft'] if texts is None else texts, rules, journal_dir=self.path)

    def saved(self, batch=1, attempt=1, name='success'):
        return self.path / f'batch-{batch:04d}' / f'attempt-{attempt:04d}' / f'{name}.json'

    def files(self):
        return {str(p.relative_to(self.path)): p.read_bytes() for p in self.path.rglob('*') if p.is_file()}

    def cache(self):
        self.http.getresponse.return_value = success('вал')
        self.assertEqual(self.translate(), ['вал'])
        self.connection.reset_mock()
        self.http.request.reset_mock()

    def test_rejected_success_requires_grant_then_only_its_batch_is_sent_and_cached(self):
        texts = ['x' * 10000, 'y']
        self.http.getresponse.side_effect = [success('первый'), success('непригодный')]
        self.assertEqual(self.translate(texts), ['первый', 'непригодный'])
        first = self.saved().read_bytes()
        rejected_success = self.saved(2).read_bytes()
        self.connection.reset_mock()
        self.http.request.reset_mock()
        with self.assertRaisesRegex(ValueError, 'last unresolved'):
            journal.authorize_retry(self.path, 2, 1, 'not rejected yet')
        rejection = journal.reject_success(self.path, 2, 1, 'protected marker lost')
        before = self.files()
        self.assertEqual(journal.reject_success(self.path, 2, 1, 'protected marker lost'), rejection)
        self.assertEqual(before, self.files())
        self.assertEqual(rejection['success_sha256'], journal.digest(json.loads(rejected_success)))
        self.assertEqual(journal.journal_status(self.path), {
            'pending': [{'batch': 2, 'attempt': 1}], 'new_attempts': 2,
            'reused_batches': 1, 'attempted_wire_characters': 10001})
        with self.assertRaisesRegex(ValueError, 'batch 2 attempt 1'):
            self.translate(texts)
        self.connection.assert_not_called()
        self.assertEqual(before, self.files())
        grant = journal.authorize_retry(self.path, 2, 1, 'repeat payment approved')
        self.assertEqual(grant['rejection_sha256'], journal.digest(rejection))
        before = self.files()
        self.assertEqual(journal.authorize_retry(self.path, 2, 1, 'repeat payment approved'), grant)
        self.assertEqual(journal.reject_success(self.path, 2, 1, 'protected marker lost'), rejection)
        self.assertEqual(before, self.files())
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            journal.authorize_retry(self.path, 2, 1, 'different permission')
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        with self.assertRaisesRegex(ValueError, 'YANDEX_TRANSLATE_API_KEY'):
            self.translate(texts)
        self.assertEqual(before, self.files())
        self.connection.assert_not_called()
        os.environ['YANDEX_TRANSLATE_API_KEY'] = KEY
        self.http.getresponse.side_effect = [success('новый')]
        self.assertEqual(self.translate(texts), ['первый', 'новый'])
        self.http.request.assert_called_once()
        self.assertEqual(json.loads(self.http.request.call_args.args[2])['texts'], ['y'])
        self.assertEqual(self.saved().read_bytes(), first)
        self.assertEqual(self.saved(2).read_bytes(), rejected_success)
        self.assertTrue(self.saved(2, 2).is_file())
        self.assertEqual(journal.journal_status(self.path), {
            'pending': [], 'new_attempts': 3, 'reused_batches': 2,
            'attempted_wire_characters': 10002})
        with self.assertRaisesRegex(ValueError, 'last successful'):
            journal.reject_success(self.path, 2, 1, 'protected marker lost')
        self.connection.reset_mock()
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        before = self.files()
        self.assertEqual(self.translate(texts), ['первый', 'новый'])
        self.assertEqual(before, self.files())
        self.connection.assert_not_called()

    def test_rejection_rejects_wrong_identity_conflicts_and_non_success(self):
        self.cache()
        for batch, attempt, reason in [(True, 1, 'x'), (0, 1, 'x'), (2, 1, 'x'),
                                       (1, 0, 'x'), (1, 2, 'x'), (1, 1, ' ')]:
            before = self.files()
            with self.assertRaises(ValueError):
                journal.reject_success(self.path, batch, attempt, reason)
            self.assertEqual(before, self.files())
        journal.reject_success(self.path, 1, 1, 'marker lost')
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            journal.reject_success(self.path, 1, 1, 'different reason')
        self.assertEqual(before, self.files())
        self.connection.assert_not_called()
        self.path = self.root / 'interrupted'
        self.http.getresponse.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.translate()
        journal.authorize_retry(self.path, 1, 1, 'approved')
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'last successful'):
            journal.reject_success(self.path, 1, 1, 'not a success')
        self.assertEqual(before, self.files())

    def test_rejection_and_bound_authorization_detect_tampering_before_http(self):
        self.cache()
        journal.reject_success(self.path, 1, 1, 'marker lost')
        journal.authorize_retry(self.path, 1, 1, 'approved')
        original_files = self.files()
        changes = [
            ('rejected', 'batch', 2), ('rejected', 'attempt', 2),
            ('rejected', 'request_sha256', '0' * 64),
            ('rejected', 'success_sha256', '0' * 64),
            ('rejected', 'rejected_at', 'invalid'), ('rejected', 'reason', ''),
            ('rejected', 'reason', 'substituted rejection'),
            ('retry', 'rejection_sha256', '0' * 64),
            ('success', 'completed_at', '2026-01-01T00:00:00+00:00')]
        for name, field, value in changes:
            with self.subTest(name=name, field=field):
                path = self.saved(name=name)
                original = path.read_bytes()
                record = json.loads(original)
                record[field] = value
                path.write_text(json.dumps(record))
                before = self.files()
                with self.assertRaises(ValueError):
                    journal.inspect(self.path)
                with self.assertRaises(ValueError):
                    journal.journal_status(self.path)
                with self.assertRaises(ValueError):
                    self.translate()
                with self.assertRaises(ValueError):
                    journal.authorize_retry(self.path, 1, 1, 'approved')
                with self.assertRaises(ValueError):
                    journal.reject_success(self.path, 1, 1, 'marker lost')
                self.assertEqual(before, self.files())
                path.write_bytes(original)
        self.assertEqual(original_files, self.files())
        self.connection.assert_not_called()

    def test_reject_success_cli_is_idempotent_and_does_not_authorize_http(self):
        self.cache()
        command = [sys.executable, '-B', '-m', 'scripts.manual_yandex_journal',
                   'reject-success', '--journal', str(self.path), '--batch', '1',
                   '--attempt', '1', '--reason', 'protected marker lost']
        first = subprocess.run(command, capture_output=True, text=True, timeout=5)
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.files()
        second = subprocess.run(command, capture_output=True, text=True, timeout=5)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(first.stdout), json.loads(second.stdout))
        self.assertEqual(before, self.files())
        with self.assertRaisesRegex(ValueError, 'batch 1 attempt 1'):
            self.translate()
        self.connection.assert_not_called()

    def test_partial_resume_reuses_exact_first_payload_and_retries_only_second(self):
        texts = ['camshaft ' + 'x' * 6000, 'brake caliper ' + 'y' * 6000]
        failure = response(503, raw=KEY.encode())
        self.http.getresponse.side_effect = [success('первый'), failure]
        with self.assertRaisesRegex(ValueError, 'HTTP 503'):
            self.translate(texts)
        first_bytes = self.saved().read_bytes()
        requests = [json.loads(c.args[2]) for c in self.http.request.call_args_list]
        self.assertEqual([p['texts'] for p in requests], [[texts[0]], [texts[1]]])
        self.assertEqual(glossary_pairs(requests[0]), [{'sourceText': 'camshaft', 'translatedText': 'распределительный вал'}])
        self.assertEqual(glossary_pairs(requests[1]), [{'sourceText': 'brake caliper', 'translatedText': 'тормозной суппорт'}])
        failure.read.assert_not_called()
        self.connection.reset_mock()
        with self.assertRaisesRegex(ValueError, 'batch 2 attempt 1'):
            self.translate(texts)
        self.connection.assert_not_called()
        grant = journal.authorize_retry(self.path, 2, 1, 'operator approved')
        self.assertEqual(journal.authorize_retry(self.path, 2, 1, 'operator approved'), grant)
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            journal.authorize_retry(self.path, 2, 1, 'different reason')
        self.http.getresponse.side_effect = [success('второй')]
        self.http.request.reset_mock()
        self.assertEqual(self.translate(texts), ['первый', 'второй'])
        self.assertEqual(json.loads(self.http.request.call_args.args[2]), requests[1])
        self.http.request.assert_called_once()
        self.assertEqual(self.saved().read_bytes(), first_bytes)
        stats = journal.journal_status(self.path)
        self.assertEqual(stats, dict(pending=[], new_attempts=3, reused_batches=2,
                                    attempted_wire_characters=len(texts[0]) + 2 * len(texts[1])))
        self.assertNotIn(KEY, ''.join(p.read_text() for p in self.path.rglob('*.json')))

    def test_interruption_requires_new_one_shot_grant_after_each_started(self):
        self.http.getresponse.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.translate()
        self.connection.reset_mock()
        for attempt in (1, 2):
            with self.assertRaisesRegex(ValueError, f'batch 1 attempt {attempt}'):
                self.translate()
            self.connection.assert_not_called()
            journal.authorize_retry(self.path, 1, attempt, 'approved')
            with self.assertRaises(KeyboardInterrupt):
                self.translate()
            self.connection.reset_mock()
        self.assertEqual(journal.journal_status(self.path)['pending'], [{'batch': 1, 'attempt': 3}])
        with self.assertRaisesRegex(ValueError, 'last unresolved'):
            journal.authorize_retry(self.path, 1, 1, 'approved')

    def test_cached_results_need_no_key_or_connection(self):
        self.cache()
        self.connection.side_effect = AssertionError('network is forbidden')
        before = self.files()
        for key in (None, 'invalid\nkey'):
            with self.subTest(key=key):
                if key is None:
                    os.environ.pop('YANDEX_TRANSLATE_API_KEY', None)
                else:
                    os.environ['YANDEX_TRANSLATE_API_KEY'] = key
                self.assertEqual(self.translate(), ['вал'])
                self.connection.assert_not_called()
                self.assertEqual(before, self.files())

    def test_rejection_after_preflight_checks_credentials_before_consuming_grant(self):
        original_lock = journal.locked
        for index, key in enumerate((None, 'invalid\nkey')):
            with self.subTest(key=key):
                self.path = self.root / f'journal-{index}'
                os.environ['YANDEX_TRANSLATE_API_KEY'] = KEY
                self.cache()
                if key is None:
                    del os.environ['YANDEX_TRANSLATE_API_KEY']
                else:
                    os.environ['YANDEX_TRANSLATE_API_KEY'] = key
                before = {}
                armed = True

                @contextmanager
                def reject_before_lock(path, *, create=False):
                    nonlocal armed
                    if armed:
                        armed = False
                        journal.reject_success(path, 1, 1, 'marker lost')
                        journal.authorize_retry(path, 1, 1, 'approved')
                        before['files'] = self.files()
                        before['tree'] = set(self.path.rglob('*'))
                    with original_lock(path, create=create) as locked_path:
                        yield locked_path

                with patch.object(journal, 'locked', side_effect=reject_before_lock):
                    with self.assertRaisesRegex(ValueError, 'YANDEX_TRANSLATE_API_KEY'):
                        self.translate()
                self.assertFalse(armed)
                self.assertEqual(before['files'], self.files())
                self.assertEqual(before['tree'], set(self.path.rglob('*')))
                self.connection.assert_not_called()
                self.http.request.assert_not_called()
                grant = self.saved(name='retry').read_bytes()
                os.environ['YANDEX_TRANSLATE_API_KEY'] = KEY
                self.http.getresponse.return_value = success('новый')
                self.assertEqual(self.translate(), ['новый'])
                self.http.request.assert_called_once()
                self.assertTrue(self.saved(attempt=2).is_file())
                self.assertEqual(grant, self.saved(name='retry').read_bytes())

    def test_sender_captures_credentials_before_started_record(self):
        self.cache()
        journal.reject_success(self.path, 1, 1, 'marker lost')
        journal.authorize_retry(self.path, 1, 1, 'approved')
        original_json = journal.durable_json

        def remove_key_after_started(path, value):
            original_json(path, value)
            if Path(path).name == 'started.json':
                del os.environ['YANDEX_TRANSLATE_API_KEY']

        self.http.getresponse.return_value = success('новый')
        with patch.object(journal, 'durable_json', side_effect=remove_key_after_started):
            self.assertEqual(self.translate(), ['новый'])
        self.http.request.assert_called_once()
        self.assertEqual(self.http.request.call_args.args[3]['Authorization'], f'Api-Key {KEY}')
        self.assertNotIn(KEY, ''.join(p.read_text() for p in self.path.rglob('*.json')))

    def test_partial_cache_without_key_never_creates_next_started(self):
        texts = ['x' * 10000, 'y']
        original = journal.durable_json
        def stop(path, value):
            if Path(path).name == 'started.json' and 'batch-0002' in str(path):
                raise OSError('synthetic disk failure')
            original(path, value)
        self.http.getresponse.return_value = success('первый')
        with patch.object(journal, 'durable_json', side_effect=stop):
            with self.assertRaises(OSError):
                self.translate(texts)
        before = self.files()
        self.connection.reset_mock()
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        with self.assertRaisesRegex(ValueError, 'YANDEX_TRANSLATE_API_KEY'):
            self.translate(texts)
        self.connection.assert_not_called()
        self.assertEqual(before, self.files())
        os.environ['YANDEX_TRANSLATE_API_KEY'] = KEY
        self.http.getresponse.return_value = success('второй')
        self.assertEqual(self.translate(texts), ['первый', 'второй'])
        self.assertTrue(self.saved(2, 1).exists())
        self.assertFalse(self.saved(2, 2).exists())

    def test_preflight_has_no_side_effects_and_validates_key_before_parent_creation(self):
        missing = self.root / 'absent' / 'journal'
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        with self.assertRaisesRegex(ValueError, 'YANDEX_TRANSLATE_API_KEY'):
            preflight(['camshaft'], RULES, journal_dir=missing, allow_missing_parent=True)
        self.assertFalse(missing.parent.exists())
        os.environ['YANDEX_TRANSLATE_API_KEY'] = KEY
        self.assertEqual(preflight(['camshaft'], RULES, journal_dir=missing, allow_missing_parent=True)['kind'],
                         'yandex-batch-journal')
        self.assertFalse(missing.parent.exists())
        with self.assertRaisesRegex(ValueError, 'parent directory'):
            preflight(['camshaft'], RULES, journal_dir=missing)
        self.connection.assert_not_called()

    def test_empty_input_creates_nothing(self):
        del os.environ['YANDEX_TRANSLATE_API_KEY']
        self.assertEqual(self.translate([], ''), [])
        self.assertIsNone(preflight([], '', journal_dir=self.path))
        self.assertFalse(self.path.exists())
        self.connection.assert_not_called()

    def test_late_invalid_inputs_cannot_create_journal(self):
        for texts, rules in [
                (['x' * 10000, 'y', 'z' * 10001], RULES),
                (['x' * 10000, 'y', chr(0xd800)], RULES),
                (['x'], snapshot('INVALID LINE')),
                (['x'], RULES + chr(0xd800)),
                (['x', 5], RULES)]:
            with self.subTest(texts=repr(texts)[:40]):
                with self.assertRaises(ValueError):
                    self.translate(texts, rules)
                self.assertFalse(self.path.exists())
        self.connection.assert_not_called()

    def test_plan_cannot_be_rebound_even_for_unused_rules(self):
        self.cache()
        before = self.files()
        for texts, rules in [(['camshaft', 'other'], RULES), (['other'], RULES),
                             (['camshaft'], RULES + 'unused rule\\n')]:
            with self.assertRaisesRegex(ValueError, 'plan mismatch'):
                self.translate(texts, rules)
            self.assertEqual(before, self.files())
        self.connection.assert_not_called()

    def test_corrupt_cached_result_cannot_be_retried_or_sent(self):
        self.cache()
        path = self.saved()
        original = json.loads(path.read_text())
        for translations, hash_value in [
                (['вал'], '0' * 64), ([], journal.digest([])), ([''], journal.digest([''])),
                ([7], journal.digest([7])), ([chr(0xd800)], '0' * 64), ('вал', '0' * 64)]:
            with self.subTest(translations=repr(translations)):
                altered = dict(original, translations=translations, translations_sha256=hash_value)
                path.write_text(json.dumps(altered), encoding='utf-8')
                before = self.files()
                with self.assertRaises(ValueError):
                    self.translate()
                with self.assertRaises(ValueError):
                    journal.authorize_retry(self.path, 1, 1, 'cannot bypass corruption')
                self.assertEqual(before, self.files())
        self.connection.assert_not_called()

    def test_late_corrupt_cache_prevents_earlier_new_http(self):
        texts = ['x' * 10000, 'y']
        self.http.getresponse.side_effect = [success('первый'), success('второй')]
        self.translate(texts)
        # Turn the first batch into an explicitly authorized ambiguous request.
        self.saved().unlink()
        journal.authorize_retry(self.path, 1, 1, 'approved')
        second = json.loads(self.saved(2).read_text())
        self.saved(2).write_text(json.dumps(dict(second, translations=[' '])))
        self.connection.reset_mock()
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'blank translation'):
            self.translate(texts)
        self.connection.assert_not_called()
        self.assertEqual(before, self.files())

    def test_invalid_plan_fields_hashes_language_and_format_are_rejected(self):
        self.cache()
        path = self.path / 'plan.json'
        original = json.loads(path.read_text())
        for field, value in [('sourceLanguageCode', 'de'), ('targetLanguageCode', 'en'),
                             ('format', 'HTML'), ('texts', ['changed'])]:
            changed = json.loads(json.dumps(original))
            changed['batches'][0]['payload'][field] = value
            changed['batches'][0]['request_sha256'] = journal.digest(changed['batches'][0]['payload'])
            path.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                self.translate()
        for value in [{}, dict(original, schema_version=True), dict(original, batches=[])]:
            path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                self.translate()
        path.write_text('{\"kind\": 1, \"kind\": 2}')
        with self.assertRaises(ValueError):
            self.translate()
        self.connection.assert_not_called()

    def test_unknown_entries_and_inconsistent_attempts_are_rejected(self):
        self.cache()
        for extra in [self.path / 'batch-0002', self.saved().parent / 'other.json',
                      self.path / 'batch-0001' / 'attempt-0003']:
            extra.mkdir()
            with self.assertRaises(ValueError):
                self.translate()
            extra.rmdir()
        error = self.saved(name='error')
        error.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            self.translate()
        self.connection.assert_not_called()

    def test_symlinks_traversal_and_foreign_directory_are_rejected(self):
        self.path.mkdir()
        with self.assertRaisesRegex(ValueError, 'complete plan'):
            self.translate()
        self.path.rmdir()
        self.path.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            self.translate()
        self.path.unlink()
        with self.assertRaisesRegex(ValueError, 'traversal'):
            translate_texts(['camshaft'], RULES, journal_dir=self.root / 'a' / '..' / 'b')
        self.cache()
        saved = self.saved()
        saved.rename(self.root / 'saved.json')
        saved.symlink_to(self.root / 'saved.json')
        with self.assertRaisesRegex(ValueError, 'unexpected entry'):
            self.translate()
        self.connection.assert_not_called()

    def test_started_write_and_directory_sync_failures_forbid_http(self):
        original = journal.durable_json
        def fail_started(path, value):
            if Path(path).name == 'started.json':
                raise OSError('synthetic started failure')
            original(path, value)
        with patch.object(journal, 'durable_json', side_effect=fail_started):
            with self.assertRaises(OSError):
                self.translate()
        self.connection.assert_not_called()
        self.assertFalse(self.saved(name='started').exists())
        other = self.root / 'other'
        with patch.object(durable_io, 'sync_directory', side_effect=OSError('synthetic fsync failure')):
            with self.assertRaises(OSError):
                translate_texts(['camshaft'], RULES, journal_dir=other)
        self.connection.assert_not_called()

    def test_success_write_failure_leaves_ambiguous_started(self):
        original = journal.durable_json
        def fail_success(path, value):
            if Path(path).name == 'success.json':
                raise OSError('synthetic success failure')
            original(path, value)
        self.http.getresponse.return_value = success('вал')
        with patch.object(journal, 'durable_json', side_effect=fail_success):
            with self.assertRaises(OSError):
                self.translate()
        self.assertTrue(self.saved(name='started').is_file())
        self.assertFalse(self.saved().exists())
        self.connection.reset_mock()
        with self.assertRaisesRegex(ValueError, 'batch 1 attempt 1'):
            self.translate()
        self.connection.assert_not_called()

    def test_durable_checkpoint_order_precedes_http_and_next_started(self):
        events = []
        original = journal.durable_json
        def record(path, value):
            original(path, value)
            events.append((Path(path).parent.parent.name, Path(path).name))
        self.http.request.side_effect = lambda *a: events.append(('http', json.loads(a[2])['texts'][0][0]))
        self.http.getresponse.side_effect = [success('первый'), success('второй')]
        with patch.object(journal, 'durable_json', side_effect=record):
            self.translate(['x' * 10000, 'y'])
        self.assertEqual(events[1:], [('batch-0001', 'started.json'), ('http', 'x'),
                                    ('batch-0001', 'success.json'), ('batch-0002', 'started.json'),
                                    ('http', 'y'), ('batch-0002', 'success.json')])

    def test_error_records_and_exceptions_do_not_contain_secret(self):
        for failure in [OSError(KEY), TimeoutError(KEY), BadStatusLine(KEY)]:
            with tempfile.TemporaryDirectory(dir=self.root) as directory:
                self.path = Path(directory).resolve() / 'journal'
                self.http.getresponse.side_effect = failure
                with self.assertRaises(ValueError) as error:
                    self.translate()
                self.assertNotIn(KEY, ''.join(traceback.format_exception(error.exception)))
                self.assertNotIn(KEY, ''.join(p.read_text() for p in self.path.rglob('*.json')))

    def test_retry_cli_and_invalid_authorizations_never_send_http(self):
        self.http.getresponse.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.translate()
        for batch, attempt, reason in [(True, 1, 'x'), (1, 0, 'x'), (1, 1, ' '), (2, 1, 'x')]:
            with self.assertRaises(ValueError):
                journal.authorize_retry(self.path, batch, attempt, reason)
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.manual_yandex_journal',
                                 'authorize-retry', '--journal', str(self.path), '--batch', '1',
                                 '--attempt', '1', '--reason', 'explicit permission'],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['reason'], 'explicit permission')
        self.http.request.assert_called_once()

    def start_worker(self, path):
        context = multiprocessing.get_context('spawn')
        receive, send = context.Pipe(duplex=False)
        release = context.Event()
        process = context.Process(target=_process_translate, args=(str(path), send, release))
        process.start()
        send.close()
        def cleanup():
            release.set()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join()
            receive.close()
        self.addCleanup(cleanup)
        self.assertTrue(receive.poll(5), 'worker never reached synthetic transport')
        message = receive.recv()
        self.assertEqual(message[0], 'started', message)
        self.assertEqual(message[1]['texts'], ['camshaft'])
        return process, receive, release

    def test_process_lock_rejects_second_writer_and_retry_without_network(self):
        process, pipe, release = self.start_worker(self.path)
        with self.assertRaisesRegex(ValueError, 'Yandex journal is in use'):
            self.translate()
        with self.assertRaisesRegex(ValueError, 'Yandex journal is in use'):
            journal.authorize_retry(self.path, 1, 1, 'not permitted while running')
        self.connection.assert_not_called()
        release.set()
        self.assertTrue(pipe.poll(5))
        self.assertEqual(pipe.recv(), ('result', ['ответ']))
        process.join(5)
        self.assertEqual(process.exitcode, 0)

    def test_independent_journals_overlap_in_two_worker_processes(self):
        first, pipe1, release1 = self.start_worker(self.path)
        second, pipe2, release2 = self.start_worker(self.root / 'other-journal')
        self.assertTrue(first.is_alive())
        self.assertTrue(second.is_alive())
        release2.set()
        self.assertTrue(pipe2.poll(5))
        self.assertEqual(pipe2.recv(), ('result', ['ответ']))
        self.assertTrue(first.is_alive())
        release1.set()
        self.assertTrue(pipe1.poll(5))
        self.assertEqual(pipe1.recv(), ('result', ['ответ']))

    def test_exact_input_order_and_duplicates_are_part_of_plan(self):
        self.http.getresponse.return_value = success('один', 'два', 'повтор')
        texts = ['camshaft', 'brake caliper', 'camshaft']
        self.assertEqual(self.translate(texts), ['один', 'два', 'повтор'])
        self.connection.reset_mock()
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'plan mismatch'):
            self.translate(list(reversed(texts[:2])) + texts[2:])
        self.connection.assert_not_called()
        self.assertEqual(before, self.files())

    def test_absent_status_is_read_only_even_before_default_parent_exists(self):
        absent = self.root / 'not-created' / 'journal'
        self.assertEqual(journal.journal_status(absent), {
            'pending': [], 'new_attempts': 0, 'reused_batches': 0, 'attempted_wire_characters': 0})
        self.assertFalse(absent.parent.exists())

    def test_unavailable_locking_fails_before_creating_journal(self):
        with patch.dict(sys.modules, {'fcntl': None}):
            with self.assertRaisesRegex(ValueError, 'fcntl locking is unavailable'):
                self.translate()
        self.assertFalse(self.path.exists())
        self.connection.assert_not_called()

    def test_records_are_revalidated_after_lock_acquisition(self):
        self.cache()
        original_lock = journal.locked
        @contextmanager
        def altered_lock(path, **kwargs):
            with original_lock(path, **kwargs) as held:
                cached = json.loads(self.saved().read_text())
                self.saved().write_text(json.dumps(dict(cached, translations=[''])))
                yield held
        with patch.object(journal, 'locked', altered_lock):
            with self.assertRaisesRegex(ValueError, 'blank translation'):
                self.translate()
        self.connection.assert_not_called()

    def test_attempt_identity_timestamps_and_retry_chain_are_strict(self):
        self.http.getresponse.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.translate()
        started = self.saved(name='started')
        original = json.loads(started.read_text())
        self.connection.reset_mock()
        for field, value in [('attempt', True), ('request_sha256', '0' * 64),
                             ('retry_of', 0), ('started_at', 'not a timestamp'),
                             ('started_at', '2026-01-01T00:00:00'),
                             ('started_at', '2026-01-01T00:00:00+01:00')]:
            started.write_text(json.dumps(dict(original, **{field: value})))
            with self.assertRaises(ValueError):
                self.translate()
            with self.assertRaises(ValueError):
                journal.authorize_retry(self.path, 1, 1, 'approved')
        started.write_text(json.dumps(original))
        second = self.path / 'batch-0001' / 'attempt-0002'
        second.mkdir()
        with self.assertRaisesRegex(ValueError, 'no retry authorization'):
            self.translate()
        self.connection.assert_not_called()



    def test_retry_resyncs_existing_attempt_after_mkdir_fsync_failure_before_http(self):
        events = []
        original_sync = durable_io.sync_directory
        original_json = journal.durable_json
        attempt = self.saved(name='started').parent
        failed = False
        def sync(path):
            nonlocal failed
            path = Path(path)
            events.append(('sync', path))
            if path == attempt and not failed:
                failed = True
                raise OSError('synthetic failure after attempt mkdir')
            original_sync(path)
        def record(path, value):
            original_json(path, value)
            events.append(('record', Path(path).name))
        self.http.getresponse.return_value = success('вал')
        self.http.request.side_effect = lambda *args: events.append(('http', None))
        with patch.object(durable_io, 'sync_directory', side_effect=sync), patch.object(
                journal, 'durable_json', side_effect=record):
            with self.assertRaisesRegex(OSError, 'after attempt mkdir'):
                self.translate()
            self.connection.assert_not_called()
            self.assertTrue(attempt.is_dir())
            self.assertFalse(self.saved(name='started').exists())
            events.clear()
            self.assertEqual(self.translate(), ['вал'])
        started = events.index(('record', 'started.json'))
        http = events.index(('http', None))
        self.assertLess(events.index(('sync', attempt)), started)
        self.assertLess(events.index(('sync', attempt.parent)), started)
        self.assertLess(started, http)

class PipelineDurabilityTest(unittest.TestCase):
    def test_new_directories_sync_each_child_and_parent_before_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            path = root / 'one' / 'two'
            calls = []
            with patch.object(durable_io, 'sync_directory', side_effect=lambda p: calls.append(Path(p))):
                durable_io.durable_mkdir(path)
                self.assertEqual(calls, [root, root.parent, root / 'one', root, path, root / 'one'])
                calls.clear()
                durable_io.durable_mkdir(path)
                self.assertEqual(calls, [path, path.parent])
                calls.clear()
                durable_io.durable_json(path / 'value.json', {'value': 'я'})
                self.assertEqual(calls, [path])
            self.assertEqual(json.loads((path / 'value.json').read_text()), {'value': 'я'})

    def test_tree_syncs_bottom_up_and_directory_errors_are_not_suppressed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            leaf = root / 'one' / 'two'
            leaf.mkdir(parents=True)
            calls = []
            with patch.object(durable_io, 'sync_directory', side_effect=lambda p: calls.append(Path(p))):
                durable_io.sync_tree_directories(root)
            self.assertEqual(calls, [leaf, leaf.parent, root])
            with patch.object(durable_io.os, 'fsync', side_effect=OSError('synthetic fsync failure')):
                with self.assertRaisesRegex(OSError, 'fsync failure'):
                    durable_io.sync_directory(root)
            with self.assertRaisesRegex(ValueError, 'parent does not exist'):
                durable_io.durable_json(root / 'missing' / 'value.json', {})
            with self.assertRaises(OSError):
                durable_io.sync_tree_directories(root / 'missing')
