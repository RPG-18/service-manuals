"""Offline synthetic queue protocol tests, not evidence of translation quality."""
import argparse
import io
import multiprocessing
import os
from pathlib import Path
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from unittest.mock import patch

from PIL import Image

from scripts import manual_packet as packet
from scripts import manual_pipeline as pipeline
from scripts.docling_manual import atomic_bytes, atomic_json, sha256
from scripts.manual_review import review_errors
from scripts.manual_translation import load_json
from tests.test_manual_packet import PacketFixture


def hold_lock(path, ready, release):
    with pipeline.lock(Path(path), 'busy'):
        ready.set()
        release.wait(10)


def competing_dispatch(run, ready, output):
    ready.wait(10)
    try:
        output.put(pipeline.dispatch(argparse.Namespace(run=Path(run), owner='parallel', agent_slots=2, api_slots=2)))
    except ValueError as exc:
        output.put({'error': str(exc)})


def draft_worker(run, assignment, entered, release, output):
    import json
    from unittest.mock import MagicMock
    from scripts import yandex_translate
    http = MagicMock()
    def respond():
        payload = json.loads(http.request.call_args.args[2])
        entered.set()
        if not release.wait(15):
            raise RuntimeError('Test barrier timed out')
        response = MagicMock(status=200)
        response.__enter__.return_value = response
        response.read.return_value = json.dumps(
            {'translations': [{'text': 'Тест ' + text} for text in payload['texts']]}).encode()
        return response
    http.getresponse.side_effect = respond
    with patch.dict(os.environ, {'YANDEX_TRANSLATE_API_KEY': 'synthetic-only-key'}, clear=True), \
            patch.object(yandex_translate, 'HTTPSConnection', return_value=http):
        try:
            result = pipeline.run_draft(argparse.Namespace(run=Path(run), job=assignment['job'],
                                                          attempt=assignment['attempt']))
            output.put(result)
        except Exception as exc:
            output.put({'error': str(exc)})




class PipelineTests(PacketFixture, unittest.TestCase):
    def args(self, **kw):
        return argparse.Namespace(run=self.run, **kw)

    def setup_queue(self, pages=(1,), **limits):
        for page in pages:
            self.add(page)
        pipeline.init(self.args(**limits))

    def queue(self, pages, context=None, section=None):
        return pipeline.enqueue(self.args(pages=pages, context_pages=context, model='Synthetic 42',
                                          edition=None, market=None, section=section))

    def dispatch(self, api=2, agents=2):
        return pipeline.dispatch(self.args(owner='session', api_slots=api, agent_slots=agents))['assignments']

    def selected(self, assignment, **extra):
        return self.args(job=assignment['job'], attempt=assignment['attempt'], **extra)

    def attach_worker(self, assignment, worker=None):
        actor = pipeline.TRANSLATOR if assignment['kind'] == 'draft' else pipeline.REVIEWER if assignment['kind'] == 'review' else 'synthetic-editor'
        return pipeline.attach(self.selected(assignment, worker_id=worker or assignment['job'], actor_id=actor))

    def complete_draft(self, assignment):
        self.attach_worker(assignment)
        # Synthetic transport replies are the fixture's known native decisions.
        view = load_json(Path(assignment['packet_path']))
        result = self.reply(view, {p: self.translation(p) for p in assignment['pages']})
        output = Path(assignment['draft_path'])
        atomic_json(output, result)
        atomic_json(output.parent / 'worker-result.json', dict(status='succeeded',
            result_path=output.relative_to(self.run).as_posix(), result_sha256=sha256(output),
            started_at=pipeline.now(), finished_at=pipeline.now(), new_attempts=0,
            reused_batches=0, attempted_wire_characters=0))
        return pipeline.accept(self.selected(assignment))

    def write_reply(self, assignment, responses=None):
        self.attach_worker(assignment)
        view = load_json(Path(assignment['packet_path']))
        if responses is None:
            responses = {p: (self.review_reply(p) if assignment['kind'] == 'review' else self.translation(p))
                         for p in assignment['pages']}
        atomic_json(Path(assignment['reply_path']), self.reply(view, responses))

    def postedit(self, draft):
        self.complete_draft(draft)
        editor = next(a for a in self.dispatch(api=0) if a['pages'] == draft['pages'])
        self.write_reply(editor)
        pipeline.accept(self.selected(editor))
        return editor

    def state(self):
        return load_json(self.run / 'pipeline/state.json')

    def external_page_image(self, page) -> Path:
        en = self.directory(page) / 'en.json'
        payload = load_json(en)
        image = payload['pages'][str(page)]['image']
        asset = en.parent / 'checked.png'
        Image.new('RGB', (int(image['size']['width']), int(image['size']['height']))).save(asset)
        image['uri'] = asset.name
        atomic_json(en, payload)
        self.documents[page] = payload
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages'][str(page)]['reviewed_en_sha256'] = sha256(en)
        self.save()
        return asset

    def test_prepared_review_rejects_changed_inputs_before_publication(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch(agents=0)[0])
        prepare = packet.prepare_review_batches
        directory = self.directory(1)
        paths = (directory / 'en.json', directory / 'ru.json', directory / 'translation.json',
                 directory / 'coverage.json', directory / 'review.md', self.run / 'manifest.json')
        for path in paths:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                stat = path.stat()
                if path.name == 'manifest.json':
                    # Preserve length and leave every content hash unchanged.
                    changed = original.replace(b'"critical_open": 0', b'"critical_open": 1', 1)
                else:
                    changed = bytes([original[0] ^ 1]) + original[1:]
                self.assertNotEqual(changed, original)
                self.assertEqual(len(changed), len(original))

                def prepare_then_change(args):
                    plan, prepared = prepare(args)
                    path.write_bytes(changed)
                    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                    return plan, prepared

                try:
                    with patch.object(packet, 'prepare_review_batches', side_effect=prepare_then_change):
                        self.assertEqual(self.dispatch(api=0), [])
                    self.assertFalse(any(j['kind'] == 'review' for j in self.state()['jobs']))
                    self.assertTrue(self.state()['pages']['1']['diagnostics'])
                finally:
                    path.write_bytes(original)
                    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        review, = self.dispatch(api=0)
        self.write_reply(review)
        report = directory / 'review.md'
        report.write_bytes(report.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'review report is absent or stale'):
            pipeline.accept(self.selected(review))

    def test_refresh_rechecks_changed_inputs_between_calls(self):
        self.setup_queue()
        en = self.directory(1) / 'en.json'
        asset = self.external_page_image(1)
        self.queue('1')
        self.assertEqual(self.dispatch(api=0, agents=0), [])
        state = self.state()
        self.assertEqual(state['pages']['1']['phase'], 'draft_ready')
        manifest_path = self.run / 'manifest.json'
        invalid_manifest = load_json(manifest_path)
        invalid_manifest['image_encoding'] = {'codec': 'invalid'}
        mutations = (
            ('image changed', asset, b'not an image'),
            ('image removed', asset, None),
            ('EN changed', en, b'{}'),
            ('extraction report changed', self.directory(1) / 'review.md', b'changed'),
            ('rules snapshot changed', self.run / self.manifest['translation_rules_snapshot'], b'changed'),
            ('image policy changed', manifest_path, invalid_manifest),
        )
        for label, path, replacement in mutations:
            with self.subTest(label=label):
                original = path.read_bytes()
                try:
                    if replacement is None:
                        path.unlink()
                    elif isinstance(replacement, dict):
                        atomic_json(path, replacement)
                    else:
                        atomic_bytes(path, replacement)
                    current = deepcopy(state)
                    readiness = pipeline.refresh(self.run, current, load_json(manifest_path))
                    self.assertFalse(readiness[1])
                    self.assertEqual(current['pages']['1']['phase'], 'needs_attention')
                    self.assertTrue(current['pages']['1']['diagnostics'])
                finally:
                    atomic_bytes(path, original)

    def test_ready_pages_do_not_wait_for_pending_en_and_no_duplicate_ready(self):
        self.setup_queue((1, 2, 4))
        self.queue('1-4', section='Engine')
        first = self.dispatch(api=0)
        self.assertEqual(first, [])
        state = self.state()
        self.assertEqual(state['pages']['3']['phase'], 'waiting_en')
        self.assertEqual([j['pages'] for j in state['jobs']], [[1, 2], [4]])
        self.dispatch(api=0)
        self.assertEqual(len(self.state()['jobs']), 2)
        self.add(3)
        assignments = self.dispatch()
        self.assertEqual(len(assignments), 2)
        self.assertIn([3], [j['pages'] for j in self.state()['jobs']])

    def test_singletons_explicit_context_and_oversized(self):
        self.setup_queue((1, 2, 3), draft_max_bytes=1)
        self.queue('1-2', context='3')
        assignments = self.dispatch()
        self.assertEqual([a['pages'] for a in assignments], [[1], [2]])
        self.assertTrue(all(a['context_pages'] == [3] and a['oversized'] for a in assignments))
        self.assertFalse(any((self.directory(3) / name).exists() for name in ('ru.json',)))

    def test_two_drafts_overlap_and_second_advances_without_wave_barrier(self):
        self.setup_queue((1, 2, 3))
        self.queue('1-3')
        first, second = self.dispatch()
        self.assertEqual(first['pages'], [1])
        self.assertEqual(second['pages'], [2])
        self.complete_draft(second)
        work = self.dispatch()
        self.assertEqual({a['kind'] for a in work}, {'draft', 'postedit'})
        self.assertEqual(next(a['pages'] for a in work if a['kind'] == 'postedit'), [2])
        protected = pipeline.status(self.args())['protected']
        self.assertIn(first['job'], [p['job'] for p in protected])

    def test_target_context_conflict_and_stop_required(self):
        self.setup_queue((1, 2, 3))
        self.queue('1', context='2')
        self.queue('2', context='3')
        first = self.dispatch()
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]['pages'], [1])
        before = (self.directory(2) / 'coverage.json').read_bytes()
        self.assertEqual(self.dispatch(), [])
        self.assertEqual((self.directory(2) / 'coverage.json').read_bytes(), before)
        with self.assertRaisesRegex(ValueError, 'worker-stopped'):
            pipeline.fail(self.selected(first[0], reason='observed exit', worker_stopped=False))
        pipeline.fail(self.selected(first[0], reason='observed exit', worker_stopped=True))
        self.assertEqual(self.dispatch()[0]['pages'], [2])

    def test_full_chain_canonical_bind_and_idempotent_accept(self):
        self.setup_queue((1, 2))
        self.queue('1-2', section='Engine')
        draft = self.dispatch()[0]
        editor = self.postedit(draft)
        first_review_md = (self.run / 'review.md').read_bytes()
        accepted = pipeline.accept(self.selected(editor))
        self.assertEqual(accepted['phase'], 'review_ready')
        self.assertEqual((self.run / 'review.md').read_bytes(), first_review_md)
        review = self.dispatch(api=0)[0]
        self.assertEqual(review['pages'], [1, 2])
        with self.assertRaisesRegex(ValueError, 'separate worker'):
            pipeline.attach(self.selected(review, worker_id=editor['job'], actor_id=pipeline.REVIEWER))
        self.write_reply(review)
        accepted = pipeline.accept(self.selected(review))
        self.assertEqual(accepted['phase'], 'verified')
        self.assertEqual(pipeline.accept(self.selected(review)), accepted)
        manifest = load_json(self.run / 'manifest.json')
        for p in (1, 2):
            self.assertEqual(review_errors(self.run, manifest, manifest['pages'][str(p)]), [])

    def test_legacy_review_claim_accepts_and_recovers_without_changing_packet(self):
        self.setup_queue((1, 2))
        for page in (1, 2):
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2):
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-2')
        with patch.object(pipeline, 'CURRENT_FORMAT', 'compact-review-v2'), \
                patch.object(packet, 'CURRENT_FORMAT', 'compact-review-v2'):
            first, second = self.dispatch(api=0)
        originals = {a['job']: Path(a['packet_path']).read_bytes() for a in (first, second)}
        self.write_reply(first)
        self.assertEqual(pipeline.accept(self.selected(first))['phase'], 'verified')
        self.write_reply(second)
        with patch.object(pipeline, 'commit_review', side_effect=RuntimeError('interrupted')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                pipeline.accept(self.selected(second))
        recovered = pipeline.resume(self.args())['recovered']
        self.assertEqual(recovered[0]['phase'], 'verified')
        for assignment in (first, second):
            self.assertEqual(Path(assignment['packet_path']).read_bytes(), originals[assignment['job']])

    def test_unclaimed_legacy_review_singletons_are_replanned_together(self):
        self.setup_queue((1, 2, 3))
        for page in (1, 2, 3):
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2, 3):
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-3', section='Engine')
        selector = packet.ReviewContext
        with patch.object(packet, 'ReviewContext',
                          side_effect=lambda rules, **kw: selector(rules, format='compact-review-v2')):
            with pipeline.coordinator(self.args()) as (run, state, manifest):
                pipeline.refresh(run, state, manifest)
                group = state['groups'][0]
                for page in (1, 2, 3):
                    pipeline.new_job(run, state, 'review', [page], group, 'fixture-translator')
                pipeline.save(run, state)
        old_jobs = self.state()['jobs']
        originals = {job['id']: (self.run / f"pipeline/jobs/{job['id']}/packet.json").read_bytes()
                     for job in old_jobs}
        assignments = self.dispatch(api=0, agents=1)
        self.assertEqual([a['pages'] for a in assignments], [[1, 2, 3]])
        current = self.state()
        self.assertTrue(all(j['state'] == 'stale' for j in current['jobs'] if j['id'] in originals))
        view = load_json(Path(assignments[0]['packet_path']))
        self.assertEqual(view['header']['review_context']['format'], 'compact-review-v3')
        for identifier, original in originals.items():
            self.assertEqual((self.run / f'pipeline/jobs/{identifier}/packet.json').read_bytes(), original)

    def test_legacy_review_migration_preserves_corrected_translator_attribution(self):
        self.setup_queue((1, 2))
        for page in (1, 2):
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2):
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-2', section='Engine')
        selector = packet.ReviewContext
        with patch.object(packet, 'ReviewContext',
                          side_effect=lambda rules, **kw: selector(rules, format='compact-review-v2')):
            self.assertEqual(self.dispatch(api=0, agents=0), [])
        originals = {job['id']: (self.run / f"pipeline/jobs/{job['id']}/packet.json").read_bytes()
                     for job in self.state()['jobs']}
        en_hash = sha256(self.directory(1) / 'en.json')
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1']['translator_id'] = 'corrected-translator'
        self.save()
        assignments = self.dispatch(api=0)
        self.assertEqual([a['pages'] for a in assignments], [[1], [2]])
        for assignment in assignments:
            page = assignment['pages'][0]
            expected = 'corrected-translator' if page == 1 else 'fixture-translator'
            view = load_json(Path(assignment['packet_path']))
            self.assertEqual(view['header']['review']['translator_id'], expected)
            self.assertEqual(self.state()['pages'][str(page)]['translator_id'], expected)
            self.write_reply(assignment)
            self.assertEqual(pipeline.accept(self.selected(assignment))['phase'], 'verified')
            self.assertEqual(load_json(self.run / 'manifest.json')['pages'][str(page)]['translator_id'],
                             expected)
        self.assertEqual(sha256(self.directory(1) / 'en.json'), en_hash)
        for identifier, original in originals.items():
            self.assertEqual((self.run / f'pipeline/jobs/{identifier}/packet.json').read_bytes(), original)

    def test_independent_reviews_preserve_other_manifest_entries(self):
        self.setup_queue((1, 2))
        for p in (1, 2):
            self.direct(p)
            self.manifest['pages'][str(p)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-2')
        a, b = self.dispatch(api=0)
        for work in (b, a):
            self.write_reply(work)
            pipeline.accept(self.selected(work))
        manifest = load_json(self.run / 'manifest.json')
        self.assertTrue(all(not review_errors(self.run, manifest, manifest['pages'][str(p)]) for p in (1, 2)))

    def test_rereview_combines_completed_pages_without_rewriting_ru_or_history(self):
        self.setup_queue((1, 2, 3))
        for page in (1, 2, 3):
            self.direct(page)
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-3')
        finding = dict(id='context', field=1, severity='major', status='source_blocked',
                       explanation='Missing adjacent context', resolution=None)
        originals = {}
        for _ in range(2):
            for work in self.dispatch(api=0):
                page = work['pages'][0]
                self.write_reply(work, {page: self.review_reply(page, [finding] if page < 3 else [])})
                pipeline.accept(self.selected(work))
                originals[work['job']] = Path(work['reply_path']).read_bytes()
        before = (self.run / 'manifest.json').read_bytes()
        ru = {p: (self.directory(p) / 'ru.json').read_bytes() for p in (1, 2, 3)}
        result = pipeline.rereview(self.args(pages='1-2', context_pages='3', reason='Review page continuation'))
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before)
        work, = self.dispatch(api=0)
        self.assertEqual((work['job'], work['kind'], work['pages'], work['context_pages']),
                         (result['job'], 'review', [1, 2], [3]))
        with self.assertRaisesRegex(ValueError, 'reserved'):
            pipeline.rereview(self.args(pages='3', context_pages='1', reason='Conflict'))
        self.write_reply(work)
        self.assertEqual(pipeline.accept(self.selected(work))['phase'], 'verified')
        for page in (1, 2, 3):
            self.assertEqual((self.directory(page) / 'ru.json').read_bytes(), ru[page])
        for job, content in originals.items():
            self.assertEqual((self.run / f'pipeline/jobs/{job}/attempt-0001/reply.json').read_bytes(), content)
        self.assertEqual(self.dispatch(api=0), [])

    def test_rereview_major_findings_recover_only_the_current_owner_handoff(self):
        self.setup_queue()
        self.direct(1)
        self.manifest['pages']['1']['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1')
        original, = self.dispatch(api=0)
        self.write_reply(original)
        self.assertEqual(pipeline.accept(self.selected(original))['phase'], 'verified')
        old_reply = Path(original['reply_path']).read_bytes()
        pipeline.rereview(self.args(pages='1', context_pages=None, reason='Check again'))
        latest, = self.dispatch(api=0)
        finding = dict(id='new-defect', field=2, severity='major', status='open',
                       explanation='Newly identified defect', resolution=None)
        self.write_reply(latest, {1: self.review_reply(1, [finding])})
        with patch.object(pipeline, 'followup', side_effect=OSError('before handoff registration')):
            with self.assertRaisesRegex(OSError, 'handoff'):
                pipeline.accept(self.selected(latest))
        checkpoint = self.state()
        self.assertEqual(checkpoint['pages']['1']['job_id'], latest['job'])
        self.assertEqual(checkpoint['jobs'][-1]['state'], 'succeeded')
        repair, = self.dispatch(api=0)
        self.assertEqual((repair['kind'], repair['findings_path']), ('repair', latest['reply_path']))
        state = self.state()
        repairs = [job for job in state['jobs'] if job['kind'] == 'repair']
        self.assertEqual([job['predecessor'] for job in repairs], [latest['job']])
        self.assertEqual(state['pages']['1']['job_id'], repair['job'])
        self.assertEqual(Path(original['reply_path']).read_bytes(), old_reply)
        self.assertEqual(self.dispatch(api=0), [])

    def test_rereview_rejects_unfinished_targets_and_overlapping_context(self):
        self.setup_queue((1, 2))
        self.queue('1-2')
        before = (self.run / 'pipeline/state.json').read_bytes()
        for pages, context, reason, message in (
                ('1', None, '', 'reason'),
                ('1', '1', 'Review', 'Context'),
                ('1', '2', 'Review', 'completed review')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                pipeline.rereview(self.args(pages=pages, context_pages=context, reason=reason))
            self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before)

    def test_repair_whole_packet_and_no_progress_is_terminal(self):
        self.setup_queue((1, 2))
        self.queue('1-2', section='Engine')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        finding = dict(id='wrong', field=2, severity='major', status='open',
                       explanation='Synthetic defect', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding]), 2: self.review_reply(2)})
        self.assertEqual(pipeline.accept(self.selected(review))['phase'], 'repair_ready')
        repair = self.dispatch(api=0)[0]
        self.assertEqual(repair['kind'], 'repair')
        self.assertEqual(repair['pages'], [1, 2])
        self.assertNotEqual(repair['packet_id'], review['packet_id'])
        self.write_reply(repair)
        self.assertEqual(pipeline.accept(self.selected(repair))['phase'], 'needs_attention')
        self.assertEqual(self.dispatch(api=0), [])
        self.assertEqual(self.state()['pages']['1']['diagnostics'], ['repair made no progress'])

    def test_bootstrap_existing_ru_unknown_translator_is_not_yandex(self):
        self.setup_queue((1, 2))
        self.direct(1)
        self.direct(2)
        self.manifest['pages']['1']['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1-2')
        work = self.dispatch()
        self.assertEqual([(a['kind'], a['pages']) for a in work], [('review', [1])])
        self.assertEqual(self.state()['pages']['2']['phase'], 'needs_attention')
        self.assertEqual(self.dispatch(), [])

    def test_failed_stage_requires_explicit_retry_new_attempt_path(self):
        self.setup_queue()
        self.queue('1')
        first = self.dispatch()[0]
        pipeline.fail(self.selected(first, worker_stopped=True, reason='observed failure'))
        self.assertEqual(self.dispatch(), [])
        pipeline.retry(self.args(job=first['job'], worker_stopped=True, reason='retry stopped worker'))
        second = self.dispatch()[0]
        self.assertEqual(second['job'], first['job'])
        self.assertEqual(second['attempt'], 2)
        self.assertNotEqual(first['reply_path'], second['reply_path'])
        self.assertTrue(Path(first['packet_path']).exists())

    def test_legacy_marker_retry_requires_new_profile_and_preserves_old_job(self):
        self.setup_queue()
        self.queue('1')
        self.dispatch(api=0, agents=0)
        state = self.state()
        old = state['jobs'][0]
        old.pop('wire_format')
        atomic_json(self.run / 'pipeline/state.json', state)
        first, = self.dispatch()
        self.attach_worker(first)
        with patch.object(packet, 'translate_texts', side_effect=AssertionError('network')):
            result = pipeline.run_draft(self.selected(first))
        self.assertEqual(result['status'], 'failed')
        self.assertIn('--new-wire-format', result['error'])
        pipeline.fail(self.selected(first, worker_stopped=True, reason='Legacy markers failed'))
        old_packet = Path(first['packet_path']).read_bytes()
        before = (self.run / 'pipeline/state.json').read_bytes()
        for extra in ({}, {'new_wire_format': True, 'api_batch': 1, 'api_attempt': 1}):
            with self.assertRaisesRegex(ValueError, 'new-wire-format'):
                pipeline.retry(self.args(job=first['job'], worker_stopped=True, reason='Retry', **extra))
            self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before)
        result = pipeline.retry(self.args(job=first['job'], worker_stopped=True,
                                          new_wire_format=True, reason='Approved new paid format'))
        self.assertNotEqual(result['job'], first['job'])
        self.assertEqual(Path(first['packet_path']).read_bytes(), old_packet)
        jobs = {j['id']: j for j in self.state()['jobs']}
        self.assertEqual(jobs[first['job']]['state'], 'failed')
        self.assertEqual(jobs[result['job']]['wire_format'], packet.YANDEX_WIRE_FORMAT)
        self.assertNotEqual(pipeline.draft_journal(self.run, jobs[first['job']]),
                            pipeline.draft_journal(self.run, jobs[result['job']]))
        with self.assertRaisesRegex(ValueError, 'superseded'):
            pipeline.retry(self.args(job=first['job'], worker_stopped=True,
                                     new_wire_format=True, reason='Duplicate request'))
        second, = self.dispatch()
        self.assertEqual((second['job'], second['attempt']), (result['job'], 1))

    def test_legacy_migration_releases_claimed_and_ready_predecessors_after_dependency_restore(self):
        self.setup_queue((1, 2))
        self.queue('1-2')
        self.dispatch(api=0, agents=0)
        state = self.state()
        for job in state['jobs']:
            job.pop('wire_format')
        atomic_json(self.run / 'pipeline/state.json', state)
        claimed, ready = self.dispatch()
        # A stopped attempt can already have been returned to the ready queue.
        state = self.state()
        state['jobs'][1]['state'] = 'ready'
        state['jobs'][1]['attempts'][-1]['worker_stopped'] = True
        atomic_json(self.run / 'pipeline/state.json', state)
        with patch.object(pipeline.translation, '_gate', side_effect=ValueError('Temporary evidence unavailable')):
            self.assertEqual(self.dispatch(api=0, agents=0), [])
        self.assertTrue(all(record['phase'] == 'needs_attention' for record in self.state()['pages'].values()))
        historical = {}
        for work in (claimed, ready):
            directory = Path(work['packet_path']).parent.parent
            historical[work['job']] = {path: path.read_bytes() for path in directory.rglob('*') if path.is_file()}
        replacements = [pipeline.retry(self.args(job=work['job'], worker_stopped=True,
                        new_wire_format=True, reason='Restore stopped legacy draft'))
                        for work in (claimed, ready)]
        state = self.state()
        for work in (claimed, ready):
            old = next(job for job in state['jobs'] if job['id'] == work['job'])
            self.assertEqual(old['state'], 'cancelled')
            self.assertTrue(old['attempts'][-1]['worker_stopped'])
            self.assertNotIn('wire_format', old)
            for path, content in historical[work['job']].items():
                self.assertEqual(path.read_bytes(), content)
        self.assertEqual(pipeline.status(self.args())['protected'], [])
        dispatched = self.dispatch()
        self.assertEqual({work['job'] for work in dispatched}, {item['job'] for item in replacements})
        self.assertEqual({record['job_id'] for record in self.state()['pages'].values()},
                         {item['job'] for item in replacements})
        self.assertEqual({item['job'] for item in pipeline.status(self.args())['protected']},
                         {item['job'] for item in replacements})

    def test_draft_rejects_changed_wire_profile_before_http(self):
        self.setup_queue()
        self.queue('1')
        work, = self.dispatch()
        state = self.state()
        state['jobs'][0].pop('wire_format')
        atomic_json(self.run / 'pipeline/state.json', state)
        with patch.object(packet, 'translate_texts', side_effect=AssertionError('network')):
            with self.assertRaisesRegex(ValueError, 'Changed draft wire format'):
                pipeline.run_draft(self.selected(work))

    def test_ru_created_after_claim_is_not_overwritten_and_reservation_remains(self):
        self.setup_queue()
        self.queue('1')
        draft = self.dispatch()[0]
        self.complete_draft(draft)
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        outsider = self.directory(1) / 'ru.json'
        atomic_json(outsider, {'user': 'unrelated bytes'})
        before = outsider.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Stale dependency'):
            pipeline.accept(self.selected(editor))
        self.assertEqual(outsider.read_bytes(), before)
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_apply_crash_replays_exact_bytes_and_blocks_fail_retry(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        original = pipeline.atomic_bytes
        seen = []
        def interrupted(path, content):
            original(path, content)
            if path == self.directory(1) / 'ru.json':
                seen.append(path)
                raise OSError('synthetic interruption')
        with patch.object(pipeline, 'atomic_bytes', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'synthetic interruption'):
                pipeline.accept(self.selected(editor))
        self.assertEqual(len(seen), 1)
        self.assertEqual(load_json(self.run / 'manifest.json')['pages']['1']['translation_status'], 'pending')
        for command in (pipeline.fail, pipeline.retry):
            with self.assertRaisesRegex(ValueError, 'commit intent'):
                command(self.selected(editor, worker_stopped=True, reason='stopped'))
        recovered = pipeline.resume(self.args())['recovered']
        self.assertEqual(recovered[0]['phase'], 'review_ready')
        directory = Path(editor['reply_path']).parent
        for name in ('ru.json', 'translation.json', 'coverage.json'):
            self.assertEqual((self.directory(1) / name).read_bytes(),
                             (directory / 'prepared/page-0001' / name).read_bytes())
        self.assertEqual((self.run / 'review.md').read_text().count('[pipeline '), 1)

    def test_apply_recovery_rejects_foreign_bytes(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        with patch.object(pipeline, 'commit_apply', side_effect=OSError('before apply')):
            with self.assertRaises(OSError):
                pipeline.accept(self.selected(editor))
        outsider = self.directory(1) / 'ru.json'
        outsider.write_bytes(b'foreign')
        recovered = pipeline.resume(self.args())
        self.assertEqual(recovered['recovered'], [])
        self.assertEqual(outsider.read_bytes(), b'foreign')
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_context_change_after_partial_apply_is_not_replayed(self):
        self.setup_queue((1, 2))
        self.queue('1', context='2')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        with patch.object(pipeline, 'commit_apply', side_effect=OSError('before apply')):
            with self.assertRaises(OSError):
                pipeline.accept(self.selected(editor))
        context = self.directory(2) / 'coverage.json'
        original = context.read_bytes()
        context.write_bytes(original + b' ')
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertEqual(context.read_bytes(), original + b' ')

    def test_bind_crash_before_queue_receipt_resumes_without_repeat_bind(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        with patch.object(pipeline, 'receipt', side_effect=OSError('after bind')):
            with self.assertRaisesRegex(OSError, 'after bind'):
                pipeline.accept(self.selected(review))
        before = (self.run / 'manifest.json').read_bytes()
        with patch.object(pipeline, 'bind_reports', side_effect=AssertionError('repeat binder')):
            self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'verified')
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before)

    def test_commit_checkpoint_failure_prevents_production_mutations(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        manifest = (self.run / 'manifest.json').read_bytes()
        original = pipeline.durable_json
        def fail_intent(path, value):
            if path.name == 'commit.json':
                raise OSError('directory fsync failed')
            return original(path, value)
        with patch.object(pipeline, 'durable_json', side_effect=fail_intent):
            with self.assertRaisesRegex(OSError, 'fsync'):
                pipeline.accept(self.selected(editor))
        self.assertEqual((self.run / 'manifest.json').read_bytes(), manifest)
        self.assertFalse((self.directory(1) / 'ru.json').exists())

    def test_coordinator_lock_is_nonblocking_and_readonly_status(self):
        self.setup_queue()
        self.queue('1')
        context = multiprocessing.get_context('spawn')
        ready, release = context.Event(), context.Event()
        child = context.Process(target=hold_lock, args=(self.run / 'pipeline/.lock', ready, release))
        child.start()
        try:
            self.assertTrue(ready.wait(10))
            before = (self.run / 'pipeline/state.json').read_bytes()
            with self.assertRaisesRegex(ValueError, 'coordinator is busy'):
                self.dispatch()
            self.assertEqual(pipeline.status(self.args())['state'], load_json(self.run / 'pipeline/state.json'))
            self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before)
        finally:
            release.set()
            child.join(10)
        self.assertEqual(child.exitcode, 0)

    def test_concurrent_dispatch_does_not_duplicate_targets(self):
        self.setup_queue((1, 2))
        self.queue('1-2')
        context = multiprocessing.get_context('spawn')
        ready, output = context.Event(), context.Queue()
        children = [context.Process(target=competing_dispatch, args=(self.run, ready, output)) for _ in range(2)]
        for child in children:
            child.start()
        ready.set()
        results = [output.get(timeout=15) for _ in children]
        for child in children:
            child.join(15)
            self.assertEqual(child.exitcode, 0)
        assigned = [a for result in results for a in result.get('assignments', [])]
        self.assertEqual(sorted(p for a in assigned for p in a['pages']), [1, 2])
        self.assertEqual(len({a['job'] for a in assigned}), 2)

    def test_orphan_and_active_worker_preserved_on_resume(self):
        self.setup_queue()
        self.queue('1')
        draft = self.dispatch()[0]
        self.attach_worker(draft, 'still-alive')
        orphan = self.run / 'pipeline/jobs/job-000002'
        orphan.mkdir()
        before = pipeline.status(self.args())['protected']
        result = pipeline.resume(self.args())
        self.assertTrue(result['state']['diagnostics'])
        self.assertTrue(orphan.exists())
        self.assertEqual(pipeline.status(self.args())['protected'], before)

    def test_invalid_inputs_identity_symlink_and_cli_json(self):
        self.setup_queue()
        with self.assertRaisesRegex(ValueError, 'resume'):
            pipeline.init(self.args())
        self.queue('1')
        self.assertTrue(self.queue('1')['idempotent'])
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            self.queue('1', section='different')
        for pages in ('', '0', '5'):
            with self.assertRaises(ValueError):
                self.queue(pages)
        self.assertEqual(pipeline.status(self.args())['identity_errors'], [])
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(pipeline.main(['status', '--run', str(self.run)]), 0)
        import json
        self.assertEqual(json.loads(output.getvalue())['state']['kind'], 'native-translation-pipeline')
        self.manifest['source_sha256'] = '0' * 64
        self.save()
        self.assertTrue(pipeline.status(self.args())['identity_errors'])
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            self.dispatch()
        link = self.root / 'linked-run'
        link.symlink_to(self.run, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            pipeline.status(argparse.Namespace(run=link))

    def test_empty_draft_worker_needs_no_api_key_or_journal(self):
        self.add(1, empty=True)
        pipeline.init(self.args())
        self.queue('1')
        assignment = self.dispatch()[0]
        self.attach_worker(assignment)
        state_bytes = (self.run / 'pipeline/state.json').read_bytes()
        manifest_bytes = (self.run / 'manifest.json').read_bytes()
        with patch.dict(os.environ, {}, clear=True), patch.object(packet, 'translate_texts', side_effect=AssertionError('network')):
            result = pipeline.run_draft(self.selected(assignment))
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(result['new_attempts'], 0)
        self.assertFalse(packet.yandex_journal_path(self.run, assignment['packet_id']).parent.exists())
        self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), state_bytes)
        self.assertEqual((self.run / 'manifest.json').read_bytes(), manifest_bytes)
        self.assertEqual(pipeline.accept(self.selected(assignment))['phase'], 'postedit_ready')

    def test_api_workers_overlap_and_same_attempt_worker_is_excluded(self):
        self.setup_queue((1, 2))
        self.queue('1-2')
        assignments = self.dispatch()
        before_state = (self.run / 'pipeline/state.json').read_bytes()
        before_manifest = (self.run / 'manifest.json').read_bytes()
        context = multiprocessing.get_context('spawn')
        entered = [context.Event(), context.Event()]
        release, output = context.Event(), context.Queue()
        children = [context.Process(target=draft_worker,
                    args=(self.run, assignment, event, release, output))
                    for assignment, event in zip(assignments, entered)]
        for child in children:
            child.start()
        reached_transport = False
        try:
            reached_transport = all(event.wait(20) for event in entered)
            if reached_transport:
                with self.assertRaisesRegex(ValueError, 'attempt is in use'):
                    pipeline.run_draft(self.selected(assignments[0]))
        finally:
            release.set()
            for child in children:
                child.join(20)
        self.assertTrue(all(child.exitcode == 0 for child in children))
        results = [output.get(timeout=5) for _ in children]
        self.assertTrue(reached_transport, f'Workers did not overlap at HTTP: {results}')
        self.assertEqual([r.get('status') for r in results], ['succeeded', 'succeeded'])
        self.assertTrue(all(r['new_attempts'] == 1 and r['attempted_wire_characters'] > 0 for r in results))
        self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before_state)
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before_manifest)
        for assignment in assignments:
            self.assertEqual(load_json(Path(assignment['draft_path']))['packet_id'], assignment['packet_id'])

    def test_real_repair_gets_fresh_review_and_cycle_is_stopped(self):
        self.setup_queue()
        self.queue('1', section='Engine')
        self.postedit(self.dispatch()[0])
        finding = dict(id='wrong', field=1, severity='critical', status='open',
                       explanation='Synthetic defect', resolution=None)
        first_review = self.dispatch(api=0)[0]
        self.write_reply(first_review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(first_review))
        repair = self.dispatch(api=0)[0]
        revised = self.translation(1)
        revised['translated']['1'] = 'Вал коленчатый 4.960 mm'
        self.write_reply(repair, {1: revised})
        self.assertEqual(pipeline.accept(self.selected(repair))['phase'], 'review_ready')
        second_review = self.dispatch(api=0)[0]
        self.assertNotEqual(second_review['packet_id'], first_review['packet_id'])
        self.assertNotEqual(second_review['job'], first_review['job'])
        self.write_reply(second_review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(second_review))
        second_repair = self.dispatch(api=0)[0]
        self.write_reply(second_repair)
        self.assertEqual(pipeline.accept(self.selected(second_repair))['phase'], 'needs_attention')
        self.assertEqual(self.dispatch(api=0), [])
        retried = pipeline.retry(self.args(job=second_repair['job'], worker_stopped=True,
                                          reason='Explicit new correction decision'))
        self.assertEqual(retried['state'], 'ready')
        self.assertEqual(self.dispatch(api=0)[0]['kind'], 'repair')

    def test_source_blocked_page_translates_independent_fields_without_verified(self):
        self.add(1, reason='Unreadable tolerance')
        pipeline.init(self.args())
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        finding = dict(id='source', field=1, severity='major', status='source_blocked',
                       explanation='Unreadable tolerance', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding])})
        self.assertEqual(pipeline.accept(self.selected(review))['phase'], 'source_blocked')
        self.assertEqual(self.dispatch(api=0), [])
        patch_ = load_json(self.directory(1) / 'translation.json')
        self.assertEqual(patch_['blocked'], {'/texts/0/text': 'Unreadable tolerance'})
        self.assertIn('Распределительный вал', patch_['translated'].values())
        manifest = load_json(self.run / 'manifest.json')
        self.assertNotEqual(manifest['pages']['1']['translation_status'], 'verified')
        self.assertTrue(review_errors(self.run, manifest, manifest['pages']['1']))
        pipeline.rereview(self.args(pages='1', context_pages=None, reason='Check source question again'))
        repeated, = self.dispatch(api=0)
        self.write_reply(repeated)
        self.assertEqual(pipeline.accept(self.selected(repeated))['phase'], 'source_blocked')
        self.assertEqual(load_json(self.directory(1) / 'translation.json')['blocked'],
                         {'/texts/0/text': 'Unreadable tolerance'})

    def test_blocked_review_must_still_cover_both_passes(self):
        self.add(1, reason='Unreadable tolerance')
        pipeline.init(self.args())
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        incomplete = self.review_reply(1)
        incomplete['ru_to_en'] = []
        self.write_reply(review, {1: incomplete})
        before = (self.run / 'manifest.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'incomplete review coverage'):
            pipeline.accept(self.selected(review))
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before)

    def test_succeeded_review_bootstrap_requires_real_evidence(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        pipeline.accept(self.selected(review))
        with patch.object(pipeline, 'new_job', side_effect=AssertionError('verified page replanned')):
            self.assertEqual(self.dispatch(), [])
        manifest = load_json(self.run / 'manifest.json')
        manifest['pages']['1']['translation_review_sha256'] = '0' * 64
        atomic_json(self.run / 'manifest.json', manifest)
        # A fresh queue bootstrap may not trust a forged verified status.
        other = self.run / 'pipeline-old'
        (self.run / 'pipeline').rename(other)
        pipeline.init(self.args())
        self.queue('1')
        self.assertEqual(self.dispatch(api=0)[0]['kind'], 'review')

    def test_reply_id_and_attachment_errors_do_not_mutate_production(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        view = load_json(Path(editor['packet_path']))
        response = self.reply(view, {1: self.translation(1)})
        response['packet_id'] = '0' * 64
        atomic_json(Path(editor['reply_path']), response)
        with self.assertRaisesRegex(ValueError, 'Attach'):
            pipeline.accept(self.selected(editor))
        self.attach_worker(editor)
        with self.assertRaisesRegex(ValueError, 'another identity'):
            pipeline.attach(self.selected(editor, worker_id='other-worker', actor_id='other-actor'))
        with self.assertRaisesRegex(ValueError, 'packet_id'):
            pipeline.accept(self.selected(editor))
        with self.assertRaisesRegex(ValueError, 'latest exact attempt'):
            pipeline.accept(self.args(job=editor['job'], attempt=2))
        self.assertFalse((self.directory(1) / 'ru.json').exists())

    def test_attach_binds_inline_terminal_digest_without_upgrading_async_attempt(self):
        self.setup_queue(pages=(1, 2))
        self.queue('1,2')
        for draft in self.dispatch(agents=0):
            self.complete_draft(draft)
        inline, background = self.dispatch(api=0)

        def terminal_receipt(assignment, exit_code):
            path = Path(assignment['packet_path']).with_name('omp-terminal.json')
            atomic_json(path, {'terminal': {'exitCode': exit_code}})
            return sha256(path)

        expected = terminal_receipt(inline, 0)
        options = self.selected(inline, worker_id='inline-worker', actor_id='synthetic-editor',
                                omp_terminal_sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'terminal receipt hash mismatch'):
            pipeline.attach(options)
        _, attempt = pipeline.selected(self.state(), options)
        self.assertIsNone(attempt['worker_id'])

        options.omp_terminal_sha256 = expected
        attached = pipeline.attach(options)
        self.assertEqual(attached['omp_terminal_sha256'], expected)
        self.assertEqual(pipeline.attach(options), attached)

        options.omp_terminal_sha256 = terminal_receipt(inline, 1)
        with self.assertRaisesRegex(ValueError, 'attached without this omp terminal receipt'):
            pipeline.attach(options)
        self.assertEqual(pipeline.selected(self.state(), options)[1], attached)

        self.attach_worker(background, 'background-worker')
        options = self.selected(background, worker_id='background-worker', actor_id='synthetic-editor',
                                omp_terminal_sha256=terminal_receipt(background, 0))
        with self.assertRaisesRegex(ValueError, 'attached without this omp terminal receipt'):
            pipeline.attach(options)
        self.assertNotIn('omp_terminal_sha256', pipeline.selected(self.state(), options)[1])

    def test_optional_evidence_and_assignment_tampering_are_detected(self):
        self.setup_queue()
        self.queue('1')
        assignment = self.dispatch()[0]
        self.attach_worker(assignment)
        correction = self.directory(1) / 'corrections.md'
        correction.write_text('Changed external evidence\\n', encoding='utf-8')
        self.dispatch()
        self.assertEqual(self.state()['pages']['1']['phase'], 'needs_attention')
        self.assertTrue(pipeline.status(self.args())['protected'])
        document = Path(assignment['packet_path']).parent / 'assignment.json'
        document.write_bytes(document.read_bytes() + b' ')
        pipeline.resume(self.args())
        self.assertIn('Damaged assignment', self.state()['jobs'][0]['error'])

    def test_report_recovery_rejects_noncanonical_changed_bytes(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        with patch.object(pipeline, 'bind_reports', side_effect=OSError('before bind')):
            with self.assertRaises(OSError):
                pipeline.accept(self.selected(review))
        report = Path(review['reply_path']).parent / 'reports/page-0001/translation-review.json'
        report.write_bytes(report.read_bytes() + b' ')
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertIn('bytes differ', self.state()['jobs'][-1]['error'])

    def test_prepared_outputs_reused_after_preintent_failure(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        original = pipeline.durable_json
        def interrupted(path, content):
            if path.name == 'commit.json':
                raise OSError('preintent interruption')
            original(path, content)
        with patch.object(pipeline, 'durable_json', side_effect=interrupted):
            with self.assertRaises(OSError):
                pipeline.accept(self.selected(editor))
        self.assertEqual(pipeline.accept(self.selected(editor))['phase'], 'review_ready')

    def test_cli_commands_emit_one_json_without_binder_noise(self):
        import json
        self.add(1, empty=True)
        json.loads(self.cli('manual_pipeline', 'init', '--run', self.run))
        json.loads(self.cli('manual_pipeline', 'enqueue', '--run', self.run, '--pages', '1'))
        dispatch = json.loads(self.cli('manual_pipeline', 'dispatch', '--run', self.run,
                                      '--owner', 'cli-session', '--agent-slots', '2', '--api-slots', '2'))
        assignment = dispatch['assignments'][0]
        json.loads(self.cli('manual_pipeline', 'attach', '--run', self.run, '--job', assignment['job'],
                            '--attempt', '1', '--worker-id', 'cli-worker', '--actor-id', pipeline.TRANSLATOR))
        result = pipeline.run_draft(self.selected(assignment))
        self.assertEqual(result['status'], 'succeeded')
        accepted = json.loads(self.cli('manual_pipeline', 'accept', '--run', self.run,
                                      '--job', assignment['job'], '--attempt', '1'))
        self.assertEqual(accepted['phase'], 'postedit_ready')
        json.loads(self.cli('manual_pipeline', 'resume', '--run', self.run))
        self.assertEqual(json.loads(self.cli('manual_pipeline', 'status', '--run', self.run))['identity_errors'], [])



    def test_invalid_limits_ranges_and_schema_preserve_prior_bytes(self):
        self.add(1)
        manifest_bytes = (self.run / 'manifest.json').read_bytes()
        for key in pipeline.LIMITS:
            for value in (0, -1, True):
                with self.subTest(limit=key, value=value), self.assertRaises(ValueError):
                    pipeline.init(self.args(**{key: value}))
                self.assertFalse((self.run / 'pipeline').exists())
                self.assertEqual((self.run / 'manifest.json').read_bytes(), manifest_bytes)
        pipeline.init(self.args())
        self.queue('1')
        original = (self.run / 'pipeline/state.json').read_bytes()
        for pages, context, section in (('', None, None), ('0', None, None),
                                        ('1', '1', None), ('1', None, ''),
                                        ('1-2', None, None), ('1', None, 'Different')):
            with self.subTest(pages=pages, context=context, section=section), self.assertRaises(ValueError):
                self.queue(pages, context, section)
            self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), original)
        changed = load_json(self.run / 'pipeline/state.json')
        changed['schema_version'] = 999
        atomic_json(self.run / 'pipeline/state.json', changed)
        invalid = (self.run / 'pipeline/state.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'schema_version'):
            pipeline.status(self.args())
        self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), invalid)

    def test_symlink_reply_and_outside_run_paths_are_never_accepted(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.attach_worker(editor)
        view = load_json(Path(editor['packet_path']))
        outside = self.root / 'user-reply.json'
        atomic_json(outside, self.reply(view, {1: self.translation(1)}))
        original = outside.read_bytes()
        reply = Path(editor['reply_path'])
        reply.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, '[Ss]ymlink'):
            pipeline.accept(self.selected(editor))
        self.assertEqual(outside.read_bytes(), original)
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        with self.assertRaises(ValueError):
            pipeline.path_for(self.run, '../user-reply.json')
        with self.assertRaises(ValueError):
            pipeline.path_for(self.run, str(outside))
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_partial_apply_replay_checks_every_context_file_and_ru_absence(self):
        self.setup_queue((1, 2))
        self.queue('1', context='2')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        original_write = pipeline.atomic_bytes
        def interrupted(path, content):
            original_write(path, content)
            if path == self.directory(1) / 'ru.json':
                raise OSError('after first production file')
        with patch.object(pipeline, 'atomic_bytes', side_effect=interrupted), self.assertRaises(OSError):
            pipeline.accept(self.selected(editor))
        target_before = {name: (self.directory(1) / name).read_bytes()
                         for name in ('ru.json', 'translation.json', 'coverage.json')}
        for name in ('translation.json', 'coverage.json', 'ru.json'):
            path = self.directory(2) / name
            old = path.read_bytes() if path.exists() else None
            path.write_bytes((old or b'{"external":true}') + b' ')
            try:
                with self.subTest(context=name):
                    self.assertEqual(pipeline.resume(self.args())['recovered'], [])
                    self.assertEqual({name: (self.directory(1) / name).read_bytes()
                                      for name in target_before}, target_before)
                    self.assertTrue(pipeline.status(self.args())['protected'])
                    for command in (pipeline.fail, pipeline.retry):
                        with self.assertRaisesRegex(ValueError, 'commit intent'):
                            command(self.selected(editor, worker_stopped=True, reason='Observed stopped'))
            finally:
                if old is None:
                    path.unlink()
                else:
                    path.write_bytes(old)
        self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'review_ready')

    def test_crop_appearing_after_partial_apply_invalidates_full_evidence_map(self):
        import hashlib
        from PIL import Image
        self.setup_queue()
        crop = self.directory(1) / 'raw/attempt-0001/optional.png'
        buffer = io.BytesIO()
        Image.new('RGB', (12, 8), 'red').save(buffer, format='PNG')
        raw = buffer.getvalue()
        result_path = crop.parent / 'result.json'
        result = load_json(result_path)
        result['assets'].append(dict(path=crop.relative_to(self.run).as_posix(), kind='picture_crop',
                                     self_ref='#/pictures/0', sha256=hashlib.sha256(raw).hexdigest()))
        atomic_json(result_path, result)
        self.manifest['pages']['1']['files'][result_path.relative_to(self.run).as_posix()] = sha256(result_path)
        self.save()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        original = pipeline.atomic_bytes
        def interrupted(path, content):
            original(path, content)
            if path == self.directory(1) / 'ru.json':
                raise OSError('partial apply')
        with patch.object(pipeline, 'atomic_bytes', side_effect=interrupted), self.assertRaises(OSError):
            pipeline.accept(self.selected(editor))
        before = {name: (self.directory(1) / name).read_bytes()
                  for name in ('ru.json', 'translation.json', 'coverage.json')}
        crop.write_bytes(raw)
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertEqual({name: (self.directory(1) / name).read_bytes() for name in before}, before)
        self.assertEqual(crop.read_bytes(), raw)
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_report_durability_failure_precedes_publish_and_bind(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        manifest_bytes = (self.run / 'manifest.json').read_bytes()
        reports = Path(review['reply_path']).parent / 'reports'
        seen = []
        original_sync = pipeline.sync_tree_directories
        def fail_before_rename(tree):
            if not (tree / 'bindings.json').is_file():
                return original_sync(tree)
            self.assertFalse(reports.exists())
            self.assertTrue((tree / 'bindings.json').is_file())
            seen.append(tree)
            raise OSError('staged directory fsync')
        with patch.object(pipeline, 'sync_tree_directories', side_effect=fail_before_rename), \
                patch.object(pipeline, 'bind_reports', side_effect=AssertionError('premature bind')), \
                self.assertRaisesRegex(OSError, 'fsync'):
            pipeline.accept(self.selected(review))
        self.assertEqual(len(seen), 1)
        self.assertFalse(reports.exists())
        self.assertEqual((self.run / 'manifest.json').read_bytes(), manifest_bytes)
        self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'verified')

    def test_existing_report_tree_is_synced_again_before_recovery_bind(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        with patch.object(pipeline, 'bind_reports', side_effect=OSError('before bind')), \
                self.assertRaises(OSError):
            pipeline.accept(self.selected(review))
        manifest_bytes = (self.run / 'manifest.json').read_bytes()
        with patch.object(pipeline, 'sync_tree_directories', side_effect=OSError('existing tree fsync')), \
                patch.object(pipeline, 'bind_reports', side_effect=AssertionError('unsynced bind')):
            self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertEqual((self.run / 'manifest.json').read_bytes(), manifest_bytes)
        self.assertTrue(pipeline.status(self.args())['protected'])
        self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'verified')

    def test_orphan_attempt_is_preserved_and_next_claim_uses_a_fresh_job(self):
        self.setup_queue()
        self.queue('1')
        self.dispatch(api=0, agents=0)
        old_job = self.state()['jobs'][0]['id']
        orphan = self.run / 'pipeline/jobs' / old_job / 'attempt-0001'
        orphan.mkdir()
        sentinel = orphan / 'assignment.json'
        sentinel.write_bytes(b'{"orphan":"never delivered"}\n')
        original = sentinel.read_bytes()
        resumed = pipeline.resume(self.args())
        self.assertTrue(any('Orphan preserved' in d for d in resumed['state']['diagnostics']))
        assignment = self.dispatch()[0]
        self.assertNotEqual(assignment['job'], old_job)
        self.assertEqual(sentinel.read_bytes(), original)
        self.assertEqual(assignment['attempt'], 1)

    def test_orphan_draft_recovery_preserves_legacy_and_current_wire_profiles(self):
        for page in (1, 2, 3):
            self.add(page, empty=True)
        pipeline.init(self.args(api_workers=3))
        self.queue('1-3')
        self.dispatch(api=0, agents=0)
        state = self.state()
        state['jobs'][0].pop('wire_format')
        state['jobs'][1]['wire_format'] = None
        historical = {}
        for job in state['jobs']:
            directory = pipeline.job_path(self.run, job)
            orphan = directory / 'attempt-0001'
            orphan.mkdir()
            atomic_json(orphan / 'assignment.json', {'orphan': 'never delivered'})
            historical[job['pages'][0]] = (
                deepcopy(job), pipeline.draft_journal(self.run, job),
                {path: path.read_bytes() for path in directory.rglob('*') if path.is_file()})
        atomic_json(self.run / 'pipeline/state.json', state)
        with patch.object(packet, 'translate_texts', side_effect=AssertionError('network')):
            assignments = self.dispatch(api=3)
            self.assertEqual(len(assignments), 3)
            for work in assignments:
                page = work['pages'][0]
                old, journal, files = historical[page]
                current = next(job for job in self.state()['jobs'] if job['id'] == work['job'])
                self.assertNotEqual(current['id'], old['id'])
                self.assertEqual({key: current[key] for key in ('wire_format',) if key in current},
                                 {key: old[key] for key in ('wire_format',) if key in old})
                self.assertEqual('wire_format' in work, 'wire_format' in old)
                self.assertEqual(work.get('wire_format'), old.get('wire_format'))
                self.assertEqual(pipeline.draft_journal(self.run, current), journal)
                self.assertFalse(journal.exists())
                result = pipeline.run_draft(self.selected(work))
                if page < 3:
                    self.assertEqual(result['status'], 'failed')
                    self.assertIn('--new-wire-format', result['error'])
                    pipeline.fail(self.selected(work, worker_stopped=True, reason='Legacy draft refused'))
                    with self.assertRaisesRegex(ValueError, 'new-wire-format'):
                        pipeline.retry(self.args(job=work['job'], worker_stopped=True, reason='Retry'))
                else:
                    self.assertEqual(result['status'], 'succeeded')
                self.assertFalse(journal.exists())
                for path, content in files.items():
                    self.assertEqual(path.read_bytes(), content)

    def test_new_reviewed_en_archives_previous_ru_without_resending_old_packet(self):
        self.setup_queue()
        self.direct(1)
        self.manifest['pages']['1']['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1')
        self.dispatch(api=0, agents=0)
        old_ru = (self.directory(1) / 'ru.json').read_bytes()
        old_packet = self.state()['jobs'][0]['packet_id']
        document = load_json(self.directory(1) / 'en.json')
        document['texts'][0]['text'] = 'Crankshaft 4.960 mm changed'
        atomic_json(self.directory(1) / 'en.json', document)
        self.manifest['pages']['1']['reviewed_en_sha256'] = sha256(self.directory(1) / 'en.json')
        self.save()
        assignments = self.dispatch()
        self.assertEqual(len(assignments), 1)
        self.assertEqual(assignments[0]['kind'], 'draft')
        self.assertNotEqual(assignments[0]['packet_id'], old_packet)
        histories = list((self.directory(1) / 'translation-history').glob('*/ru.json'))
        self.assertEqual([p.read_bytes() for p in histories], [old_ru])

    def test_stale_ready_postedit_redrafts_but_active_worker_keeps_claim(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        correction = self.directory(1) / 'corrections.md'
        correction.write_text('New reviewed extraction evidence\n', encoding='utf-8')
        replacements = self.dispatch()
        self.assertEqual([a['kind'] for a in replacements], ['draft'])
        active = replacements[0]
        correction.write_text('Further evidence while API worker is active\n', encoding='utf-8')
        self.assertEqual(self.dispatch(), [])
        self.assertEqual(self.state()['pages']['1']['phase'], 'needs_attention')
        self.assertIn(active['job'], [p['job'] for p in pipeline.status(self.args())['protected']])

    def test_run_draft_cli_main_uses_offline_transport_and_no_queue_writes(self):
        import json
        from unittest.mock import MagicMock
        from scripts import yandex_translate
        self.setup_queue()
        self.queue('1')
        assignment = self.dispatch()[0]
        http = MagicMock()
        def respond():
            payload = json.loads(http.request.call_args.args[2])
            response = MagicMock(status=200)
            response.__enter__.return_value = response
            response.read.return_value = json.dumps({'translations': [
                {'text': 'Тест ' + text} for text in payload['texts']]}).encode()
            return response
        http.getresponse.side_effect = respond
        output = io.StringIO()
        before = {name: (self.run / name).read_bytes()
                  for name in ('manifest.json', 'pipeline/state.json')}
        with patch.dict(os.environ, {'YANDEX_TRANSLATE_API_KEY': 'offline-only-key'}, clear=True), \
                patch.object(yandex_translate, 'HTTPSConnection', return_value=http), redirect_stdout(output):
            self.assertEqual(pipeline.main(['run-draft', '--run', str(self.run), '--job', assignment['job'],
                                            '--attempt', str(assignment['attempt'])]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(result['new_attempts'], 1)
        self.assertEqual(result['attempted_wire_characters'],
                         sum(len(text) for text in json.loads(http.request.call_args.args[2])['texts']))
        self.assertEqual({name: (self.run / name).read_bytes() for name in before}, before)
        self.attach_worker(assignment)
        self.assertEqual(pipeline.accept(self.selected(assignment))['phase'], 'postedit_ready')

    def test_existing_uncheckpointed_intent_must_sync_before_replay_mutations(self):
        from scripts import manual_pipeline_io
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        attempt_dir = Path(editor['reply_path']).parent
        original = pipeline.durable_json
        def fail_after_intent_write(path, value):
            original(path, value)
            if path.name == 'commit.json':
                raise OSError('intent parent fsync failed after rename')
        before = (self.run / 'manifest.json').read_bytes()
        with patch.object(pipeline, 'durable_json', side_effect=fail_after_intent_write), self.assertRaises(OSError):
            pipeline.accept(self.selected(editor))
        self.assertTrue((attempt_dir / 'commit.json').exists())
        original_sync = manual_pipeline_io.sync_directory
        def reject_intent_checkpoint(path):
            if Path(path) == attempt_dir:
                raise OSError('intent still not durable')
            original_sync(path)
        with patch.object(manual_pipeline_io, 'sync_directory', side_effect=reject_intent_checkpoint), \
                patch.object(pipeline, 'sync_directory', side_effect=reject_intent_checkpoint):
            self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before)
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertTrue(pipeline.status(self.args())['protected'])
        self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'review_ready')

    def test_modified_intent_cannot_write_an_unclaimed_page(self):
        self.setup_queue((1, 2))
        self.direct(2)
        self.manifest['pages']['2']['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        with patch.object(pipeline, 'commit_apply', side_effect=OSError('before apply')), self.assertRaises(OSError):
            pipeline.accept(self.selected(editor))
        before_manifest = (self.run / 'manifest.json').read_bytes()
        before_other = (self.directory(2) / 'ru.json').read_bytes()
        intent_path = Path(editor['reply_path']).parent / 'commit.json'
        intent = load_json(intent_path)
        intent['files']['pages/page-0002/ru.json'] = {
            **intent['files']['pages/page-0001/ru.json'], 'old': sha256(self.directory(2) / 'ru.json')}
        atomic_json(intent_path, intent)
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertEqual((self.directory(2) / 'ru.json').read_bytes(), before_other)
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before_manifest)
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_same_en_bytes_becoming_reviewed_are_picked_up(self):
        self.add(1)
        self.manifest['pages']['1']['extraction_review'] = 'pending'
        self.save()
        pipeline.init(self.args())
        self.queue('1')
        self.assertEqual(self.dispatch(), [])
        self.assertEqual(self.state()['pages']['1']['phase'], 'waiting_en')
        en = (self.directory(1) / 'en.json').read_bytes()
        self.manifest['pages']['1']['extraction_review'] = 'verified'
        self.save()
        assignment = self.dispatch()[0]
        self.assertEqual((assignment['kind'], assignment['pages']), ('draft', [1]))
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), en)

    def test_external_target_and_context_attribution_changes_are_not_overwritten(self):
        self.setup_queue((1, 2))
        self.queue('1', context='2')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        manifest_path = self.run / 'manifest.json'
        original = manifest_path.read_bytes()
        for page in (1, 2):
            current = load_json(manifest_path)
            current['pages'][str(page)]['translator_id'] = 'external-corrected-translator'
            atomic_json(manifest_path, current)
            before = manifest_path.read_bytes()
            with self.subTest(page=page), self.assertRaises(ValueError):
                pipeline.accept(self.selected(editor))
            self.assertEqual(manifest_path.read_bytes(), before)
            self.assertFalse((self.directory(1) / 'ru.json').exists())
            manifest_path.write_bytes(original)

    def test_modified_predecessor_draft_is_not_given_to_posteditor(self):
        self.setup_queue()
        self.queue('1')
        draft = self.dispatch()[0]
        self.complete_draft(draft)
        path = Path(draft['draft_path'])
        result = load_json(path)
        result['pages']['1']['translated']['1'] = 'Подменённый черновик 4.960 mm'
        atomic_json(path, result)
        assignments = self.dispatch()
        self.assertFalse(any(a['kind'] == 'postedit' for a in assignments))
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertEqual(load_json(path), result)

    def test_verified_phase_invalidates_when_canonical_report_changes(self):
        self.setup_queue()
        self.queue('1')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        self.write_reply(review)
        pipeline.accept(self.selected(review))
        entry = load_json(self.run / 'manifest.json')['pages']['1']
        report = self.run / entry['translation_review_path']
        report.write_bytes(report.read_bytes() + b' ')
        work = self.dispatch(api=0)
        self.assertNotEqual(self.state()['pages']['1']['phase'], 'verified')
        self.assertEqual([a['kind'] for a in work], ['review'])

    def test_repair_rereview_keeps_exact_targets_even_when_new_packet_is_oversized(self):
        self.setup_queue((1, 2))
        self.queue('1-2', section='Engine')
        self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        finding = dict(id='wrong', field=2, severity='major', status='open',
                       explanation='Synthetic defect', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding]), 2: self.review_reply(2)})
        pipeline.accept(self.selected(review))
        repair = self.dispatch(api=0)[0]
        changed = self.translation(1)
        changed['translated']['1'] = 'Вал 4.960 mm ' + 'Деталь ' * 12000
        self.write_reply(repair, {1: changed, 2: self.translation(2)})
        pipeline.accept(self.selected(repair))
        next_review = self.dispatch(api=0)
        self.assertEqual(len(next_review), 1)
        self.assertEqual((next_review[0]['kind'], next_review[0]['pages']), ('review', [1, 2]))
        self.assertEqual(next_review[0]['context_pages'], review['context_pages'])
        self.assertTrue(next_review[0]['oversized'])

    def legacy_repaired_review(self, *, independent=False, external_image_page=None,
                               registered_context=False):
        self.setup_queue((1, 2, 3, 4), review_max_pages=2)
        if external_image_page is not None:
            self.external_page_image(external_image_page)
        for page in (1, 2, 3, 4):
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2, 3, 4):
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        if registered_context:
            self.queue('4', section='Context')
            context_review = self.dispatch(api=0, agents=1)[0]
            self.assertEqual(context_review['pages'], [4])
            self.write_reply(context_review)
            self.assertEqual(pipeline.accept(self.selected(context_review))['phase'], 'verified')
            self.manifest = load_json(self.run / 'manifest.json')
        if independent:
            self.queue('1-2', context='4', section='Engine')
            self.queue('3', section='Independent section')
        else:
            self.queue('1-3', context='4', section='Engine')
        review = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(review['pages'], [1, 2])
        finding = dict(id='wrong', field=2, severity='major', status='open',
                       explanation='Synthetic defect', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding]), 2: self.review_reply(2)})
        pipeline.accept(self.selected(review))
        repair = self.dispatch(api=0, agents=1)[0]
        changed = self.translation(1)
        changed['translated']['1'] = 'Вал 4.960 mm'
        self.write_reply(repair, {1: changed, 2: self.translation(2)})
        with pipeline.coordinator(self.args()) as (run, state, manifest):
            state['limits']['review_max_bytes'] = 1
            pipeline.save(run, state)
        review_inputs = packet._review_inputs
        def legacy_inputs(*args, **kw):
            kw['context_format'] = 'compact-review-v2'
            return review_inputs(*args, **kw)
        with patch.object(packet, '_review_inputs', side_effect=legacy_inputs):
            pipeline.accept(self.selected(repair))
        with pipeline.coordinator(self.args()) as (run, state, manifest):
            old = next(job for job in state['jobs'] if job.get('predecessor') == repair['job'])
            old.pop('context_format')
            pipeline.save(run, state)
        return repair, old

    def test_legacy_repaired_packet_migrates_without_rebatching_or_stale_attribution(self):
        repair, old = self.legacy_repaired_review()
        self.assertTrue(old['oversized'])
        old_packet = self.run / f"pipeline/jobs/{old['id']}/packet.json"
        original = old_packet.read_bytes()
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2):
            self.manifest['pages'][str(page)]['translator_id'] = 'corrected-translator'
        self.save()
        replacement = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(replacement['pages'], [1, 2])
        self.assertEqual(replacement['context_pages'], [4])
        job = next(j for j in self.state()['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(job['predecessor'], repair['job'])
        self.assertTrue(job['oversized'])
        self.assertEqual(job['context_format'], 'compact-review-v3')
        self.assertEqual(job['translator_id'], 'corrected-translator')
        self.assertEqual(old_packet.read_bytes(), original)
        self.assertEqual(self.state()['pages']['3']['phase'], 'review_ready')
        self.write_reply(replacement)
        self.assertEqual(pipeline.accept(self.selected(replacement))['phase'], 'verified')
        manifest = load_json(self.run / 'manifest.json')
        self.assertTrue(all(manifest['pages'][str(p)]['translator_id'] == 'corrected-translator'
                            for p in (1, 2)))

    def test_legacy_repaired_review_releases_changed_reviewed_en_for_new_draft(self):
        _, old = self.legacy_repaired_review()
        job_dir = self.run / f"pipeline/jobs/{old['id']}"
        originals = {name: (job_dir / name).read_bytes() for name in ('packet.json', 'snapshot.json')}
        old_ru = (self.directory(1) / 'ru.json').read_bytes()
        en = self.directory(1) / 'en.json'
        payload = load_json(en)
        payload['texts'][0]['text'] = 'Camshaft'
        self.documents[1] = payload
        atomic_json(en, payload)
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1']['reviewed_en_sha256'] = sha256(en)
        self.save()
        assignments = self.dispatch(api=1, agents=0)
        self.assertEqual([(a['kind'], a['pages']) for a in assignments], [('draft', [1])])
        current = self.state()
        self.assertEqual(next(j for j in current['jobs'] if j['id'] == old['id'])['state'], 'stale')
        self.assertEqual(current['pages']['1']['translator_id'], pipeline.TRANSLATOR)
        histories = list((self.directory(1) / 'translation-history').glob('*/ru.json'))
        self.assertIn(old_ru, [path.read_bytes() for path in histories])
        for name, original in originals.items():
            self.assertEqual((job_dir / name).read_bytes(), original)
        self.assertEqual(self.complete_draft(assignments[0])['phase'], 'postedit_ready')

    def test_legacy_repaired_review_rechecks_restored_target_image_after_zero_slots(self):
        repair, old = self.legacy_repaired_review(external_image_page=1)
        old_packet = self.run / f"pipeline/jobs/{old['id']}/packet.json"
        original_packet = old_packet.read_bytes()
        asset = self.directory(1) / 'checked.png'
        original_image = asset.read_bytes()
        atomic_bytes(asset, b'corrupt target image')
        for agents in (0, 1):
            assignments = self.dispatch(api=0, agents=agents)
            self.assertEqual([a['pages'] for a in assignments], [] if agents == 0 else [[3]])
            current = self.state()
            self.assertEqual(current['pages']['1']['phase'], 'needs_attention')
            self.assertEqual(next(j for j in current['jobs'] if j['id'] == old['id'])['state'], 'ready')
        self.write_reply(assignments[0])
        self.assertEqual(pipeline.accept(self.selected(assignments[0]))['phase'], 'verified')
        atomic_bytes(asset, original_image)
        replacement = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(replacement['pages'], [1, 2])
        self.assertEqual(replacement['context_pages'], [4])
        current = self.state()
        job = next(j for j in current['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(job['predecessor'], repair['job'])
        self.assertEqual(job['context_format'], 'compact-review-v3')
        self.assertTrue(job['oversized'])
        self.assertFalse(current['pages']['1']['diagnostics'])
        self.assertEqual(old_packet.read_bytes(), original_packet)
        self.write_reply(replacement)
        self.assertEqual(pipeline.accept(self.selected(replacement))['phase'], 'verified')

    def test_legacy_repaired_review_rechecks_restored_registered_context(self):
        repair, old = self.legacy_repaired_review(
            independent=True, external_image_page=4, registered_context=True)
        job_dir = self.run / f"pipeline/jobs/{old['id']}"
        originals = {name: (job_dir / name).read_bytes() for name in ('packet.json', 'snapshot.json')}
        asset = self.directory(4) / 'checked.png'
        original_image = asset.read_bytes()
        current = self.state()
        context_record = current['pages']['4']
        self.assertEqual(context_record['phase'], 'verified')
        context_job = next(j for j in current['jobs'] if j['id'] == context_record['job_id'])
        self.assertEqual((context_job['kind'], context_job['state']), ('review', 'succeeded'))
        entry = load_json(self.run / 'manifest.json')['pages']['4']
        report = self.run / entry['translation_review_path']
        original_report = report.read_bytes()

        atomic_bytes(asset, b'corrupt context image')
        self.assertEqual(self.dispatch(api=0, agents=0), [])
        current = self.state()
        self.assertEqual(current['pages']['4']['phase'], 'needs_attention')
        self.assertTrue(current['pages']['4']['diagnostics'])
        self.assertEqual(next(j for j in current['jobs'] if j['id'] == old['id'])['state'], 'ready')
        independent = self.dispatch(api=0, agents=1)
        self.assertEqual([a['pages'] for a in independent], [[3]])
        self.write_reply(independent[0])
        self.assertEqual(pipeline.accept(self.selected(independent[0]))['phase'], 'verified')
        self.assertEqual(self.dispatch(api=0, agents=1), [])

        atomic_bytes(asset, original_image)
        replacements = self.dispatch(api=0, agents=1)
        self.assertEqual(len(replacements), 1)
        replacement = replacements[0]
        self.assertEqual((replacement['kind'], replacement['pages'], replacement['context_pages']),
                         ('review', [1, 2], [4]))
        current = self.state()
        job = next(j for j in current['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(job['predecessor'], repair['job'])
        self.assertEqual(job['context_format'], 'compact-review-v3')
        self.assertTrue(job['oversized'])
        self.assertEqual(current['pages']['4']['phase'], 'verified')
        self.assertEqual(current['pages']['4']['diagnostics'], [])
        self.assertEqual(current['pages']['4']['job_id'], context_job['id'])
        self.write_reply(replacement)
        self.assertEqual(pipeline.accept(self.selected(replacement))['phase'], 'verified')
        for name, original in originals.items():
            self.assertEqual((job_dir / name).read_bytes(), original)
        self.assertEqual(report.read_bytes(), original_report)
        self.assertEqual(load_json(self.run / 'manifest.json')['pages']['4'], entry)

    def test_ordinary_legacy_review_rechecks_restored_target_after_zero_slots(self):
        self.setup_queue((1, 2))
        asset = self.external_page_image(1)
        for page in (1, 2):
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in (1, 2):
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1', section='Engine')
        self.queue('2', section='Independent section')
        review_inputs = packet._review_inputs
        def legacy_inputs(*args, **kw):
            kw['context_format'] = 'compact-review-v2'
            return review_inputs(*args, **kw)
        with patch.object(packet, '_review_inputs', side_effect=legacy_inputs):
            with pipeline.coordinator(self.args()) as (run, state, manifest):
                pipeline.refresh(run, state, manifest)
                old = pipeline.new_job(run, state, 'review', [1], state['groups'][0], 'fixture-translator')
                pipeline.save(run, state)
        self.assertNotIn('predecessor', old)
        self.assertEqual(old['context_format'], 'compact-review-v2')
        job_dir = self.run / f"pipeline/jobs/{old['id']}"
        originals = {name: (job_dir / name).read_bytes() for name in ('packet.json', 'snapshot.json')}
        original_image = asset.read_bytes()
        atomic_bytes(asset, b'corrupt target image')
        for _ in range(2):
            self.assertEqual(self.dispatch(api=0, agents=0), [])
            current = self.state()
            deferred = next(j for j in current['jobs'] if j['id'] == old['id'])
            self.assertEqual(deferred['state'], 'ready')
            self.assertEqual(deferred['error'], 'Awaiting ready targets and context for review migration')
            self.assertEqual(deferred['attempts'], [])
            self.assertEqual(current['pages']['1']['phase'], 'needs_attention')
            self.assertEqual([j['id'] for j in current['jobs'] if 1 in j['pages']], [old['id']])
        independent = self.dispatch(api=0, agents=1)
        self.assertEqual([a['pages'] for a in independent], [[2]])
        self.write_reply(independent[0])
        self.assertEqual(pipeline.accept(self.selected(independent[0]))['phase'], 'verified')

        atomic_bytes(asset, original_image)
        replacements = self.dispatch(api=0, agents=1)
        self.assertEqual([(a['kind'], a['pages']) for a in replacements], [('review', [1])])
        replacement = replacements[0]
        current = self.state()
        self.assertEqual(next(j for j in current['jobs'] if j['id'] == old['id'])['state'], 'stale')
        job = next(j for j in current['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(job['context_format'], 'compact-review-v3')
        self.write_reply(replacement)
        self.assertEqual(pipeline.accept(self.selected(replacement))['phase'], 'verified')
        for name, original in originals.items():
            self.assertEqual((job_dir / name).read_bytes(), original)

    def test_review_context_recovery_preserves_failed_worker(self):
        self.legacy_repaired_review(independent=True, external_image_page=4, registered_context=True)
        with pipeline.coordinator(self.args()) as (run, state, manifest):
            self.assertEqual(pipeline.reservations(state), [])
            group = next(g for g in state['groups'] if g['pages'] == [4])
            job = pipeline.new_job(run, state, 'review', [4], group, 'fixture-translator')
            pipeline.save(run, state)
        assignment = self.dispatch(api=0, agents=1)[0]
        self.assertEqual((assignment['job'], assignment['pages']), (job['id'], [4]))
        self.attach_worker(assignment)
        pipeline.fail(self.selected(assignment, worker_stopped=True, reason='Observed stopped context review'))
        failed = next(j for j in self.state()['jobs'] if j['id'] == job['id'])
        self.assertEqual(len(failed['attempts']), 1)
        entry = load_json(self.run / 'manifest.json')['pages']['4']
        self.assertEqual((entry['translation_status'], entry['translation_review']), ('verified', 'verified'))
        for _ in range(2):
            assignments = self.dispatch(api=0, agents=1)
            self.assertFalse(any(4 in a['pages'] for a in assignments))
            current = self.state()
            self.assertEqual(current['pages']['4']['phase'], 'needs_attention')
            self.assertEqual(current['pages']['4']['job_id'], job['id'])
            self.assertEqual(next(j for j in current['jobs'] if j['id'] == job['id']), failed)
            self.assertFalse(any(4 in j['pages'] and j['state'] in pipeline.ACTIVE | {'ready'}
                                 for j in current['jobs']))

    def assert_legacy_migration_error_is_local(self, fault):
        repair, old = self.legacy_repaired_review(independent=True)
        old_packet = self.run / f"pipeline/jobs/{old['id']}/packet.json"
        original = old_packet.read_bytes()
        self.manifest = load_json(self.run / 'manifest.json')
        restored = None
        if fault == 'translator':
            self.manifest['pages']['1']['translator_id'] = 'different-translator'
            self.save()
        elif fault == 'pending_context':
            self.manifest['pages']['4']['extraction_review'] = 'pending'
            self.save()
        else:
            path = self.directory(4) / ('ru.json' if fault == 'missing_ru' else 'source.png')
            restored = path, path.read_bytes()
            if fault == 'missing_ru':
                path.unlink()
            else:
                atomic_bytes(path, b'corrupt source raster')
        assignments = self.dispatch(api=0)
        self.assertEqual([a['pages'] for a in assignments], [[3]])
        deferred = next(j for j in self.state()['jobs'] if j['id'] == old['id'])
        self.assertEqual(deferred['state'], 'ready')
        self.assertTrue(deferred['error'])
        self.assertEqual(deferred['pages'], [1, 2])
        self.assertEqual(deferred['context_pages'], [4])
        self.assertEqual(old_packet.read_bytes(), original)
        self.write_reply(assignments[0])
        self.assertEqual(pipeline.accept(self.selected(assignments[0]))['phase'], 'verified')
        if restored is not None:
            atomic_bytes(*restored)
        else:
            self.manifest = load_json(self.run / 'manifest.json')
            if fault == 'translator':
                self.manifest['pages']['1']['translator_id'] = 'fixture-translator'
            else:
                self.manifest['pages']['4']['extraction_review'] = 'verified'
            self.save()
        replacement = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(replacement['pages'], [1, 2])
        self.assertEqual(replacement['context_pages'], [4])
        current = next(j for j in self.state()['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(current['predecessor'], repair['job'])
        self.assertTrue(current['oversized'])
        self.assertEqual(current['context_format'], 'compact-review-v3')
        self.assertEqual(old_packet.read_bytes(), original)
        self.assertTrue(all(not self.state()['pages'][str(p)]['diagnostics'] for p in (1, 2)))

    def test_legacy_migration_translator_conflict_does_not_block_independent_group(self):
        self.assert_legacy_migration_error_is_local('translator')

    def test_legacy_migration_pending_context_does_not_block_independent_group(self):
        self.assert_legacy_migration_error_is_local('pending_context')

    def test_legacy_migration_missing_context_ru_does_not_block_independent_group(self):
        self.assert_legacy_migration_error_is_local('missing_ru')

    def test_legacy_migration_bad_context_raster_does_not_block_independent_group(self):
        self.assert_legacy_migration_error_is_local('bad_raster')

    def test_failed_legacy_repair_review_retry_preserves_format_and_exact_scope(self):
        repair, old = self.legacy_repaired_review()
        with patch.object(pipeline, 'CURRENT_FORMAT', 'compact-review-v2'), \
                patch.object(packet, 'CURRENT_FORMAT', 'compact-review-v2'):
            assignment = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(assignment['job'], old['id'])
        original = Path(assignment['packet_path']).read_bytes()
        self.attach_worker(assignment)
        pipeline.fail(self.selected(assignment, worker_stopped=True, reason='Observed stopped review'))
        for _ in range(2):
            retried = pipeline.retry(self.selected(assignment, worker_stopped=True,
                                                   reason='Retry stopped legacy review'))
            self.assertEqual(retried, {'job': old['id'], 'state': 'ready'})
            self.assertEqual(Path(assignment['packet_path']).read_bytes(), original)
        replacement = self.dispatch(api=0, agents=1)[0]
        self.assertEqual(replacement['pages'], [1, 2])
        self.assertEqual(replacement['context_pages'], [4])
        current = next(j for j in self.state()['jobs'] if j['id'] == replacement['job'])
        self.assertEqual(current['predecessor'], repair['job'])
        self.assertTrue(current['oversized'])
        self.assertEqual(current['context_format'], 'compact-review-v3')
        self.write_reply(replacement)
        self.assertEqual(pipeline.accept(self.selected(replacement))['phase'], 'verified')
        self.assertEqual(Path(assignment['packet_path']).read_bytes(), original)

    def test_bootstrapped_ru_is_the_baseline_of_repair_cycle_detection(self):
        self.setup_queue()
        self.direct(1)
        self.manifest['pages']['1']['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1')
        finding = dict(id='wrong', field=2, severity='major', status='open',
                       explanation='Synthetic defect', resolution=None)
        first_review = self.dispatch(api=0)[0]
        self.write_reply(first_review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(first_review))
        repair = self.dispatch(api=0)[0]
        changed = self.translation(1)
        changed['translated']['1'] = 'Вал коленчатый 4.960 mm'
        self.write_reply(repair, {1: changed})
        self.assertEqual(pipeline.accept(self.selected(repair))['phase'], 'review_ready')
        next_review = self.dispatch(api=0)[0]
        self.write_reply(next_review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(next_review))
        repair = self.dispatch(api=0)[0]
        self.write_reply(repair)
        self.assertEqual(pipeline.accept(self.selected(repair))['phase'], 'needs_attention')
        self.assertEqual(self.dispatch(api=0), [])

    def test_postedit_context_assignment_and_standalone_match(self):
        import json
        self.setup_queue((1, 2))
        self.queue('1', context='2')
        draft = self.dispatch()[0]
        self.assertNotIn('context_path', draft)
        self.assertNotIn('context_sha256', draft)
        self.complete_draft(draft)
        editor = self.dispatch(api=0)[0]
        context_path = Path(editor['context_path'])
        self.assertEqual(editor['context_sha256'], sha256(context_path))
        output = self.root / 'standalone-context.json'
        value = json.loads(self.cli('manual_packet', 'postedit-context', '--run', self.run,
                                    '--pages', '1', '--context-pages', '2',
                                    '--model', 'Synthetic 42', '--draft-file', editor['draft_path'],
                                    '--output', output))
        self.assertEqual(value, load_json(context_path))
        checked = json.loads(self.cli('manual_packet', 'postedit-context', '--run', self.run,
                                      '--pages', '1', '--context-pages', '2',
                                      '--model', 'Synthetic 42', '--draft-file', editor['draft_path'],
                                      '--check', output))
        self.assertEqual(checked, value)

    def context_repair(self, context='2'):
        # Review packets require native RU for explicit-context pages too;
        # refresh additionally requires confirmed attribution for existing RU.
        context_pages = packet.parse_pages(context, pipeline.manifest_page_count(self.manifest))
        for page in context_pages:
            self.direct(page)
        self.manifest = load_json(self.run / 'manifest.json')
        for page in context_pages:
            self.manifest['pages'][str(page)]['translator_id'] = 'fixture-translator'
        self.save()
        self.queue('1', context=context)
        editor = self.postedit(self.dispatch()[0])
        review = self.dispatch(api=0)[0]
        finding = dict(id='wrong', field=2, severity='major', status='open',
                       explanation='Synthetic defect', resolution=None)
        self.write_reply(review, {1: self.review_reply(1, [finding])})
        pipeline.accept(self.selected(review))
        return editor, self.dispatch(api=0)[0]

    def test_postedit_context_repair_uses_current_ru(self):
        self.setup_queue((1, 2))
        editor, repair = self.context_repair()
        context = load_json(Path(repair['context_path']))
        self.assertEqual(context['mode'], 'current_ru')
        self.assertNotIn(editor['draft_path'], context['inputs'])
        self.assertEqual(context['inputs'][str(self.directory(1) / 'ru.json')],
                         sha256(self.directory(1) / 'ru.json'))
        self.assertEqual(context['inputs'][repair['findings_path']], sha256(Path(repair['findings_path'])))
        self.assertEqual(context['inputs'][str(self.directory(2) / 'ru.json')],
                         sha256(self.directory(2) / 'ru.json'))
        state = self.state()
        job = next(j for j in state['jobs'] if j['id'] == repair['job'])
        view, states, _ = pipeline.fresh_job(self.run, job)
        self.assertEqual(packet.encoded(context), packet.encoded(packet.build_postedit_context(
            self.run, view, states, findings_path=Path(repair['findings_path']))))

    def test_postedit_context_tampering_preserves_reservations(self):
        self.setup_queue((1, 2))
        editor, repair = self.context_repair()
        self.write_reply(repair)
        directory = Path(repair['reply_path']).parent
        paths = [Path(repair['context_path']), directory / 'assignment.json',
                 Path(repair['findings_path']), Path(editor['draft_path']), self.directory(2) / 'ru.json']
        before = (self.directory(1) / 'ru.json').read_bytes()
        # The old Yandex draft is not a repair dependency. Exercise it on its
        # original succeeded assignment separately below.
        for path in (paths[0], paths[1], paths[2], paths[4]):
            old = path.read_bytes() if path.exists() else None
            mutations = [None, (old or b'{}') + b' ']
            if path.name == 'assignment.json':
                original = load_json(path)
                mutations = []
                for key in ('context_path', 'context_sha256'):
                    value = dict(original)
                    value.pop(key)
                    mutations.append(packet.encoded(value))
                value = dict(original, context_path=str(self.root / 'substituted.json'))
                mutations.append(packet.encoded(value))
            for content in mutations:
                try:
                    if content is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(content)
                    with self.subTest(path=path, absent=content is None), self.assertRaises((ValueError, OSError)):
                        pipeline.accept(self.selected(repair))
                    self.assertEqual((self.directory(1) / 'ru.json').read_bytes(), before)
                    self.assertTrue(pipeline.status(self.args())['protected'])
                finally:
                    if old is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(old)

    def test_postedit_context_legacy_assignment_and_retry(self):
        self.setup_queue((1, 2))
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        original_publish = pipeline.publish
        def legacy_publish(path, files, finish=None):
            def legacy_finish(tree):
                if finish:
                    finish(tree)
                assignment_path = tree / 'assignment.json'
                if assignment_path.exists():
                    document = load_json(assignment_path)
                    document.pop('context_path', None)
                    document.pop('context_sha256', None)
                    atomic_json(assignment_path, document)
                    (tree / 'postedit-context.json').unlink(missing_ok=True)
            return original_publish(path, files, legacy_finish)
        with patch.object(pipeline, 'publish', side_effect=legacy_publish):
            self.dispatch(api=0)
        state = self.state()
        job = next(j for j in state['jobs'] if j['kind'] == 'postedit')
        legacy = load_json(self.run / job['attempts'][-1]['directory'] / 'assignment.json')
        self.assertNotIn('context_path', legacy)
        self.write_reply(legacy)
        with patch.object(packet, 'check_postedit_context', side_effect=AssertionError('legacy rebuilt')):
            self.assertEqual(pipeline.accept(self.selected(legacy))['phase'], 'review_ready')
        # A fresh failed postedit attempt is reissued with the new contract.
        self.queue('2')
        self.complete_draft(self.dispatch(agents=0)[0])
        editor = next(a for a in self.dispatch(api=0, agents=2) if a['kind'] == 'postedit')
        pipeline.fail(self.selected(editor, worker_stopped=True, reason='Observed stopped'))
        pipeline.retry(self.selected(editor, worker_stopped=True, reason='Observed stopped; retry'))
        retry = self.dispatch(api=0)[0]
        self.assertIn('context_path', retry)
        self.assertEqual(sha256(Path(retry['context_path'])), retry['context_sha256'])

    def test_postedit_context_partial_apply_and_resume(self):
        self.setup_queue((1, 2, 3))
        editor, repair = self.context_repair(context='2-3')
        changed = self.translation(1)
        changed['translated']['1'] = 'Вал коленчатый 4.960 mm'
        self.write_reply(repair, {1: changed})
        original_write = pipeline.atomic_bytes
        def interrupted(path, content):
            original_write(path, content)
            if path == self.directory(1) / 'ru.json':
                raise OSError('after first production file')
        with patch.object(pipeline, 'atomic_bytes', side_effect=interrupted), self.assertRaises(OSError):
            pipeline.accept(self.selected(repair))
        target_before = {name: (self.directory(1) / name).read_bytes()
                         for name in ('ru.json', 'translation.json', 'coverage.json')}
        for path in (Path(repair['context_path']), Path(repair['findings_path']),
                     self.directory(2) / 'ru.json', self.directory(3) / 'ru.json'):
            old = path.read_bytes() if path.exists() else None
            try:
                path.write_bytes((old or b'{}') + b' ')
                with self.subTest(path=path):
                    self.assertEqual(pipeline.resume(self.args())['recovered'], [])
                    self.assertEqual({name: (self.directory(1) / name).read_bytes()
                                      for name in target_before}, target_before)
            finally:
                if old is None:
                    path.unlink()
                else:
                    path.write_bytes(old)
        intent = load_json(Path(repair['reply_path']).parent / 'commit.json')
        with patch.object(packet, 'build_postedit_context', side_effect=AssertionError('partial RU rebuilt')), \
                patch.object(packet, 'check_postedit_context', side_effect=AssertionError('partial RU checked')):
            recovered = pipeline.resume(self.args())['recovered']
        self.assertEqual(recovered[0]['phase'], 'review_ready')
        for rel, item in intent['files'].items():
            self.assertEqual(sha256(self.run / rel), item['new'])

    def test_postedit_context_succeeded_accept_after_later_ru(self):
        self.setup_queue((1, 2))
        editor, repair = self.context_repair()
        accepted = pipeline.accept(self.selected(editor))
        prior_ru = (self.directory(1) / 'ru.json').read_bytes()
        changed = self.translation(1)
        changed['translated']['1'] = 'Вал коленчатый 4.960 mm'
        self.write_reply(repair, {1: changed})
        pipeline.accept(self.selected(repair))
        self.assertNotEqual((self.directory(1) / 'ru.json').read_bytes(), prior_ru)
        with patch.object(packet, 'check_postedit_context', side_effect=AssertionError('historical RU checked')):
            self.assertEqual(pipeline.accept(self.selected(editor)), accepted)
        context_path = Path(editor['context_path'])
        context_path.write_bytes(context_path.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'Damaged postedit context'):
            pipeline.accept(self.selected(editor))

    def test_postedit_context_publish_failure_is_not_claimed(self):
        self.setup_queue()
        self.queue('1')
        self.complete_draft(self.dispatch()[0])
        original_json = packet.atomic_json
        for name in ('postedit-context.json', 'assignment.json'):
            def interrupted(path, content):
                if Path(path).name == name:
                    raise OSError('publication write failed')
                return original_json(path, content)
            with self.subTest(file=name), \
                    patch.object(packet, 'atomic_json', side_effect=interrupted), \
                    patch.object(pipeline, 'atomic_json', side_effect=interrupted), self.assertRaises(OSError):
                self.dispatch(api=0)
            self.assertFalse(any(j['state'] == 'claimed' for j in self.state()['jobs']))
        original_sync = pipeline.sync_directory
        def interrupted_sync(path):
            if Path(path).name.startswith('job-'):
                raise OSError('attempt parent fsync failed')
            original_sync(path)
        with patch.object(pipeline, 'sync_directory', side_effect=interrupted_sync), self.assertRaises(OSError):
            self.dispatch(api=0)
        self.assertFalse(any(j['state'] == 'claimed' for j in self.state()['jobs']))
        orphan = next((self.run / 'pipeline/jobs').glob('job-*/attempt-0001'))
        orphan_bytes = (orphan / 'assignment.json').read_bytes()
        next_editor = self.dispatch(api=0)[0]
        self.assertNotEqual(Path(next_editor['reply_path']).parent, orphan)
        self.assertEqual((orphan / 'assignment.json').read_bytes(), orphan_bytes)

    def test_postedit_context_draft_replay_checks_predecessor(self):
        self.setup_queue((1, 2))
        self.queue('1', context='2')
        self.complete_draft(self.dispatch()[0])
        editor = self.dispatch(api=0)[0]
        self.write_reply(editor)
        draft_path = Path(editor['draft_path'])
        draft_bytes = draft_path.read_bytes()
        draft_path.write_bytes(draft_bytes + b' ')
        with self.assertRaises(ValueError):
            pipeline.accept(self.selected(editor))
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertTrue(pipeline.status(self.args())['protected'])
        draft_path.write_bytes(draft_bytes)
        original_write = pipeline.atomic_bytes
        def interrupted(path, content):
            original_write(path, content)
            if path == self.directory(1) / 'ru.json':
                raise OSError('after first production file')
        with patch.object(pipeline, 'atomic_bytes', side_effect=interrupted), self.assertRaises(OSError):
            pipeline.accept(self.selected(editor))
        ru_bytes = (self.directory(1) / 'ru.json').read_bytes()
        for path in (draft_path, self.directory(2) / 'ru.json'):
            old = path.read_bytes() if path.exists() else None
            try:
                path.write_bytes((old or b'{}') + b' ')
                with self.subTest(path=path):
                    self.assertEqual(pipeline.resume(self.args())['recovered'], [])
                    self.assertEqual((self.directory(1) / 'ru.json').read_bytes(), ru_bytes)
            finally:
                if old is None:
                    path.unlink()
                else:
                    path.write_bytes(old)
        with patch.object(packet, 'build_postedit_context', side_effect=AssertionError('partial draft rebuilt')), \
                patch.object(packet, 'check_postedit_context', side_effect=AssertionError('partial draft checked')):
            self.assertEqual(pipeline.resume(self.args())['recovered'][0]['phase'], 'review_ready')

if __name__ == '__main__':
    unittest.main()
