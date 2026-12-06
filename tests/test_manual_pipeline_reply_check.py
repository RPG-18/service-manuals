"""Offline preflight checks against real queue claims and native patch validation."""
import json
from pathlib import Path
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from scripts import manual_pipeline as pipeline
from scripts.docling_manual import atomic_json, sha256
from scripts.manual_translation import fields
from tests import test_manual_pipeline as fixtures
from tests.test_manual_packet import PacketFixture


class ReplyCheckTests(PacketFixture, unittest.TestCase):
    args = fixtures.PipelineTests.args
    queue = fixtures.PipelineTests.queue
    dispatch = fixtures.PipelineTests.dispatch
    selected = fixtures.PipelineTests.selected
    attach_worker = fixtures.PipelineTests.attach_worker
    complete_draft = fixtures.PipelineTests.complete_draft
    write_reply = fixtures.PipelineTests.write_reply

    def editor(self, *pages, repair=False):
        pipeline.init(self.args())
        self.queue(','.join(map(str, pages)), section='Engine')
        draft, = self.dispatch(agents=0)
        self.complete_draft(draft)
        editor, = self.dispatch(api=0)
        if not repair:
            return editor
        self.write_reply(editor)
        pipeline.accept(self.selected(editor))
        review, = self.dispatch(api=0)
        finding = dict(id='wrong', field=1, severity='major', status='open',
                       explanation='Wrong term', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(review))
        repair, = self.dispatch(api=0)
        return repair

    def candidate(self, editor, responses=None):
        return dict(packet_id=editor['packet_id'], pages={str(p): decision for p, decision in
                    (responses or {p: self.translation(p) for p in editor['pages']}).items()})

    def tree(self):
        return {p.relative_to(self.run): (p.stat().st_ino, p.stat().st_mtime_ns,
                sha256(p) if p.is_file() else None) for p in self.run.rglob('*')}

    def check(self, editor, reply, *, valid, attempt=None):
        candidate = self.root / 'candidate.json'
        atomic_json(candidate, reply)
        before = self.tree()
        stdout = StringIO()
        with redirect_stdout(stdout):
            code = pipeline.main(['check-reply', '--run', str(self.run), '--job', editor['job'],
                                  '--attempt', str(attempt if attempt is not None else editor['attempt']),
                                  '--reply', str(candidate)])
        result = json.loads(stdout.getvalue())
        self.assertEqual(self.tree(), before)
        self.assertEqual(code, int(not valid))
        self.assertEqual(result['valid'], valid)
        self.assertEqual(result['kind'], 'native-pipeline-reply-check')
        self.assertEqual(result['schema_version'], 1)
        return result

    def test_valid_unattached_postedit_with_empty_and_blocked_pages(self):
        self.add(1, reason='Unreadable tolerance')
        self.add(2, empty=True)
        editor = self.editor(1, 2)
        page = self.translation(1)
        del page['translated']['1']  # A blocked field can be left unresolved.
        candidate = self.candidate(editor, {1: page, 2: self.translation(2)})
        result = self.check(editor, candidate, valid=True)
        self.assertEqual(result['pages'], [1, 2])
        self.assertEqual(result['packet_id'], editor['packet_id'])
        self.assertFalse(Path(editor['reply_path']).exists())
        self.attach_worker(editor)
        atomic_json(Path(editor['reply_path']), candidate)
        pipeline.accept(self.selected(editor))
        coverage = pipeline.read(self.directory(1) / 'coverage.json')
        self.assertEqual(coverage['fields']['/texts/0/text']['state'], 'blocked')

    def test_repair_and_stale_findings(self):
        self.add(1)
        editor = self.editor(1, repair=True)
        self.assertEqual(editor['kind'], 'repair')
        candidate = self.candidate(editor)
        candidate['pages']['1']['translated']['1'] = 'Вал коленчатый 4.960 mm'
        self.check(editor, candidate, valid=True)
        findings = Path(editor['findings_path'])
        findings.write_bytes(findings.read_bytes() + b' ')
        result = self.check(editor, candidate, valid=False)
        self.assertIn('Stale predecessor result', result['errors'][0]['message'])

    def test_stale_attempt_draft_and_context(self):
        self.add(1)
        editor = self.editor(1)
        candidate = self.candidate(editor)
        result = self.check(editor, candidate, valid=False, attempt=2)
        self.assertIn('latest exact attempt', result['errors'][0]['message'])
        for key, message in [('draft_path', 'Stale predecessor result'),
                             ('context_path', 'Damaged postedit context')]:
            with self.subTest(key=key):
                path = Path(editor[key])
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                self.assertIn(message, self.check(editor, candidate, valid=False)['errors'][0]['message'])
                path.write_bytes(original)

    def test_identity_coverage_numbers_units_warnings_and_stage_parity(self):
        self.add(1)
        node = self.documents[1]['texts'][0]
        node['text'] = node['orig'] = 'WARNING: Crankshaft 4.960 mm'
        en = self.directory(1) / 'en.json'
        atomic_json(en, self.documents[1])
        self.manifest['pages']['1']['reviewed_en_sha256'] = sha256(en)
        self.save()
        editor = self.editor(1)
        candidate = self.candidate(editor)
        good = 'ПРЕДУПРЕЖДЕНИЕ: Коленчатый вал 4.960 mm'
        candidate['pages']['1']['unchanged'].pop('1')
        candidate['pages']['1']['translated']['1'] = good
        self.check(editor, candidate, valid=True)
        self.assertIn('packet_id', self.check(editor, candidate | {'packet_id': 'wrong'},
                                             valid=False)['errors'][0]['message'])
        self.assertIn('Expected object', self.check(editor, candidate | {'pages': {}},
                                                   valid=False)['errors'][0]['message'])
        translated = candidate['pages']['1']['translated']
        translated['999'] = 'Лишнее поле'
        self.assertIn('Unknown or repeated ID', self.check(editor, candidate, valid=False)['errors'][0]['message'])
        del translated['999'], translated['1']
        self.assertIn('Incomplete coverage', self.check(editor, candidate, valid=False)['errors'][0]['message'])
        for altered, message in [(good.replace('4.960', '4.961'), 'numeric spelling/order'),
                                 (good.replace('mm', 'cm'), 'protected unit'),
                                 (good.replace('ПРЕДУПРЕЖДЕНИЕ', 'ВНИМАНИЕ'), 'admonition category')]:
            with self.subTest(message=message):
                translated['1'] = altered
                error, = self.check(editor, candidate, valid=False)['errors']
                self.assertEqual(error['page'], 1)
                self.assertIn(message, error['message'])
        self.attach_worker(editor)
        atomic_json(Path(editor['reply_path']), candidate)
        with self.assertRaises(ValueError) as failed:
            pipeline.accept(self.selected(editor))
        self.assertEqual(str(failed.exception), error['message'])

    def test_native_rich_reference_disagreement_matches_accept(self):
        self.add(1)
        self.add(2)
        editor = self.editor(1, 2)
        candidate = self.candidate(editor)
        cell = '/tables/0/data/table_cells/1/text'
        field_id = next(str(n) for n, pointer in enumerate(fields(self.documents[2]), 1) if pointer == cell)
        candidate['pages']['2']['translated'][field_id] = 'Шатун'

        error, = self.check(editor, candidate, valid=False)['errors']
        self.assertEqual(error['page'], 2)
        self.assertIn(f'{cell}: disagrees with rich reference', error['message'])
        self.attach_worker(editor)
        atomic_json(Path(editor['reply_path']), candidate)
        with self.assertRaises(ValueError) as failed:
            pipeline.accept(self.selected(editor))
        self.assertEqual(str(failed.exception), error['message'])

    def test_final_recheck_ignores_other_jobs_but_not_own_claim_or_dependency(self):
        self.add(1)
        self.add(2)
        editor = self.editor(1)
        candidate = self.root / 'candidate.json'
        atomic_json(candidate, self.candidate(editor))
        check = self.selected(editor, reply=candidate)
        patches = pipeline.reply_patches

        def changed_after_validation(change):
            def run(*args, **kwargs):
                yield from patches(*args, **kwargs)
                change()
            with patch.object(pipeline, 'reply_patches', side_effect=run):
                return pipeline.check_reply(check)

        self.assertTrue(changed_after_validation(lambda: self.queue('2'))['valid'])
        draft = Path(editor['draft_path'])
        saved = draft.read_bytes()
        result = changed_after_validation(lambda: draft.write_bytes(saved + b' '))
        self.assertFalse(result['valid'])
        self.assertIn('Stale predecessor result', result['errors'][0]['message'])
        draft.write_bytes(saved)
        snapshot = Path(editor['packet_path']).parent.parent / 'snapshot.json'
        original = snapshot.read_bytes()
        result = changed_after_validation(lambda: snapshot.write_bytes(original + b' '))
        self.assertFalse(result['valid'])
        self.assertIn('Damaged job snapshot', result['errors'][0]['message'])
        snapshot.write_bytes(original)
        result = changed_after_validation(lambda: pipeline.fail(self.selected(
            editor, worker_stopped=True, reason='Stopped synthetic worker')))
        self.assertFalse(result['valid'])
        self.assertIn('Expected a claimed', result['errors'][0]['message'])
