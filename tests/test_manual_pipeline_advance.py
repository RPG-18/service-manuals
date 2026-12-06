"""Delivered completion events on synthetic EN/RU runs, without network calls."""
from copy import deepcopy
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
from docling_core.types.doc import BoundingBox, DoclingDocument, ImageRef, ProvenanceItem

from scripts import manual_en as en
from scripts import manual_pipeline as pipeline
from scripts import manual_pipeline_events as events
from scripts.docling_manual import atomic_json, sha256
from scripts.manual_translation import load_json
from tests.test_manual_pipeline_en import EnPipelineFixture


class AdvanceTests(EnPipelineFixture, unittest.TestCase):
    def start(self, count=2):
        for page in range(1, count + 1):
            self.pending(page)
        pipeline.init(self.args())
        self.queue(pages=f'1-{count}' if count > 1 else '1')
        return self.dispatch()

    def event(self, assignment, **extra):
        return dict(job=assignment['job'], attempt=assignment['attempt'],
                    worker_id=assignment['job'], outcome='completed', worker_stopped=True,
                    worker_completed_at=None, reason='', **extra)

    def advance(self, values, *, agents=0, api=0):
        path = self.run / 'events.json'
        atomic_json(path, dict(kind='native-pipeline-completions', schema_version=1, events=values))
        return pipeline.advance(self.args(completions=path, owner='collector', agent_slots=agents,
                                          api_slots=api))

    def job(self, assignment):
        return next(job for job in self.state()['jobs'] if job['id'] == assignment['job'])

    def attempt_directory(self, assignment):
        return Path(assignment['reply_path']).parent

    def test_all_independent_completions_are_collected_before_one_refill(self):
        assignments = self.start()
        for assignment in assignments:
            self.write_review(assignment)
        original = pipeline._dispatch_locked
        observations = []
        def refill(args, run, state, manifest):
            observations.append([next(job for job in state['jobs'] if job['id'] == a['job'])['state']
                                 for a in assignments])
            return original(args, run, state, manifest)
        with patch.object(pipeline, '_dispatch_locked', side_effect=refill):
            result = self.advance([self.event(a) for a in assignments], api=2)
        self.assertEqual(observations, [['succeeded', 'succeeded']])
        self.assertEqual([item['outcome'] for item in result['collections']], ['accepted', 'accepted'])
        self.assertTrue(result['assignments'])
        self.assertTrue(all(a['kind'] == 'draft' for a in result['assignments']))
        for assignment in assignments:
            attempt = self.job(assignment)['attempts'][-1]
            self.assertIsNone(attempt['worker_completed_at'])
            self.assertIsNotNone(attempt['first_collect_at'])
            self.assertIsNotNone(attempt['validated_at'])
            self.assertIsNotNone(attempt['accepted_at'])

    def test_malformed_reply_does_not_hold_other_page(self):
        bad, good = self.start()
        self.attach(bad)
        atomic_json(Path(bad['reply_path']), {'kind': 'not-a-review'})
        self.write_review(good)
        result = self.advance([self.event(bad), self.event(good)])
        self.assertEqual([c['outcome'] for c in result['collections']], ['failed', 'accepted'])
        diagnostic = result['errors'][0]['diagnostic']
        self.assertTrue(diagnostic)
        self.assertEqual(self.job(bad)['error'], diagnostic)
        self.assertEqual(self.state()['pages'][str(bad['pages'][0])]['phase'], 'needs_attention')
        self.assertEqual(self.entry(good['pages'][0])['extraction_review'], 'verified')
        self.assertEqual(load_json(self.attempt_directory(bad) / 'collection.json')['diagnostic'], diagnostic)

    def test_duplicate_is_idempotent_and_conflict_is_never_overwritten(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        first = self.advance([event])
        paths = [self.attempt_directory(assignment) / name for name in ('completion.json', 'collection.json')]
        before = [path.read_bytes() for path in paths]
        self.assertEqual(self.advance([event])['collections'], first['collections'])
        changed = dict(event, reason='different event')
        with self.assertRaisesRegex(ValueError, 'Conflicting persisted'):
            self.advance([changed])
        self.assertEqual([path.read_bytes() for path in paths], before)
        with self.assertRaisesRegex(ValueError, 'Duplicate completion'):
            self.advance([event, event])

    def test_wrong_worker_wrong_attempt_and_unattached_worker_cannot_accept(self):
        bad, good = self.start()
        self.write_review(bad)
        self.write_review(good)
        result = self.advance([dict(self.event(bad), worker_id='impostor'), self.event(good)])
        self.assertEqual(len(result['errors']), 1)
        self.assertEqual(self.job(bad)['state'], 'claimed')
        self.assertFalse((self.attempt_directory(bad) / 'completion.json').exists())
        self.assertTrue(list(self.attempt_directory(bad).glob('collection-invalid-*.json')))
        result = self.advance([dict(self.event(bad), attempt=2)])
        self.assertEqual(len(result['errors']), 1)
        self.assertEqual(self.job(bad)['state'], 'claimed')

    def test_invalid_event_retains_diagnostic_without_trusting_stop(self):
        bad, good = self.start()
        self.write_review(bad)
        self.write_review(good)
        value = dict(self.event(bad), worker_stopped=1)
        result = self.advance([value, self.event(good)])
        self.assertEqual(self.job(bad)['state'], 'claimed')
        self.assertEqual(self.job(good)['state'], 'succeeded')
        self.assertIn('boolean', result['errors'][0]['diagnostic'])
        self.assertTrue(list(self.attempt_directory(bad).glob('collection-invalid-*.json')))

    def test_not_stopped_saves_event_and_retains_reservation_even_with_reply(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        value = dict(self.event(assignment), worker_stopped=False)
        result = self.advance([value], agents=2, api=2)
        self.assertEqual(result['collections'][0]['outcome'], 'awaiting_worker_stop')
        self.assertEqual(self.job(assignment)['state'], 'claimed')
        self.assertFalse(self.job(assignment)['attempts'][-1]['worker_stopped'])
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual(result['assignments'], [])
        self.assertEqual(load_json(self.attempt_directory(assignment) / 'completion.json')['event'], value)

    def test_partial_report_releases_old_claim_and_dispatches_supplement(self):
        assignment, = self.start(1)
        coverage = deepcopy(self.view(assignment)['required_coverage'])
        coverage['native_to_source'] = []
        self.write_review(assignment, coverage=coverage)
        result = self.advance([self.event(assignment)], agents=1)
        self.assertEqual(self.job(assignment)['state'], 'succeeded')
        self.assertEqual(result['collections'][0]['result']['outcome'], 'incomplete')
        successor, = result['assignments']
        self.assertEqual(successor['kind'], 'en_review')
        self.assertNotEqual(successor['job'], assignment['job'])
        self.assertEqual(self.view(successor)['continuation']['remaining']['native_to_source'],
                         self.view(assignment)['required_coverage']['native_to_source'])
        self.assertFalse((self.directory(1) / 'en.json').exists())

    def test_stale_inputs_create_fresh_job_not_retry_old_packet(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        source = self.directory(1) / 'raw/attempt-0001/document.json'
        native = load_json(source)
        native['texts'][0]['text'] += ' changed'
        atomic_json(source, native)
        result = self.advance([self.event(assignment)], agents=1)
        self.assertEqual(self.job(assignment)['state'], 'stale')
        self.assertEqual(result['collections'][0]['outcome'], 'stale')
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertNotIn(assignment['job'], [a['job'] for a in result['assignments']])

    def test_crash_after_event_persistence_resumes_uncollected_event(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        original = pipeline.save
        def crash(run, state):
            if (self.attempt_directory(assignment) / 'completion.json').exists():
                raise OSError('synthetic checkpoint interruption')
            return original(run, state)
        with patch.object(pipeline, 'save', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'checkpoint interruption'):
                self.advance([self.event(assignment)])
        self.assertFalse((self.attempt_directory(assignment) / 'collection.json').exists())
        self.assertEqual(self.job(assignment)['state'], 'claimed')
        result = self.advance([self.event(assignment)])
        self.assertEqual(result['collections'][0]['outcome'], 'accepted')
        self.assertEqual(self.job(assignment)['state'], 'succeeded')

    def test_durable_commit_failure_keeps_claim_and_blocks_refill(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        with patch.object(pipeline.en_queue, 'commit', side_effect=ValueError('synthetic commit failure')), \
                patch.object(pipeline, '_dispatch_locked') as dispatch:
            with self.assertRaisesRegex(ValueError, 'synthetic commit failure'):
                self.advance([self.event(assignment)], api=2)
            dispatch.assert_not_called()
        self.assertIn(self.job(assignment)['state'], pipeline.ACTIVE)
        self.assertTrue((self.attempt_directory(assignment) / 'commit.json').exists())
        self.assertFalse((self.attempt_directory(assignment) / 'collection.json').exists())
        pipeline.resume(self.args())
        result = self.advance([self.event(assignment)])
        self.assertEqual(result['collections'][0]['outcome'], 'accepted')

    def test_provider_delay_is_separate_and_prevents_early_retry(self):
        assignment, = self.start(1)
        self.attach(assignment)
        deadline = '2099-01-01T00:00:00+00:00'
        event = dict(self.event(assignment), outcome='failed', reason='provider rate limit',
                     retry_not_before=deadline)
        self.advance([event])
        attempt = self.job(assignment)['attempts'][-1]
        self.assertEqual(attempt['retry_not_before'], deadline)
        self.assertIsNone(attempt['worker_completed_at'])
        with self.assertRaises(ValueError):
            pipeline.retry(self.selected(assignment, worker_stopped=True, reason='too early'))
        self.assertEqual(self.job(assignment)['state'], 'failed')
        self.assertEqual(events.retry_delay(deadline, '2098-12-31T23:59:30+00:00'), 30)
        self.assertIsNotNone(attempt['retry_delay_recorded_at'])
        row = pipeline.status(self.args())['metrics']['timings'][0]
        self.assertGreater(row['provider_delay_seconds'], 0)

    def test_strict_envelope_and_timestamp(self):
        self.start(1)
        path = self.run / 'events.json'
        args = self.args(completions=path, owner='collector', agent_slots=0, api_slots=0)
        for text in ('{"kind":"native-pipeline-completions","schema_version":true,"events":[]}',
                     '{"kind":"native-pipeline-completions","schema_version":1,"events":[],"extra":0}',
                     '{"kind":"native-pipeline-completions","schema_version":1,"events":[],"events":[]}',
                     '{"kind":"native-pipeline-completions","schema_version":1,"events":[NaN]}'):
            with self.subTest(text=text):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    pipeline.advance(args)
        for value in ('2026-01-01', '2026-01-01T12:00:00', 42, False):
            with self.subTest(value=value), self.assertRaises(ValueError):
                events.timestamp(value)

    def test_ru_draft_completion_uses_existing_contract_and_creates_postedit(self):
        self.add(1)
        self.add(2)
        pipeline.init(self.args())
        self.queue('1-2', with_en=False)
        assignment, = self.dispatch(api=1)
        pipeline.attach(self.selected(assignment, worker_id=assignment['job'], actor_id=pipeline.TRANSLATOR))
        view = load_json(Path(assignment['packet_path']))
        output = Path(assignment['draft_path'])
        atomic_json(output, self.reply(view, {p: self.translation(p) for p in assignment['pages']}))
        atomic_json(output.parent / 'worker-result.json', dict(status='succeeded',
            result_path=output.relative_to(self.run).as_posix(), result_sha256=sha256(output),
            started_at=pipeline.now(), finished_at=pipeline.now(), new_attempts=0,
            reused_batches=0, attempted_wire_characters=0))
        result = self.advance([self.event(assignment)], agents=1)
        self.assertEqual(self.job(assignment)['state'], 'succeeded')
        self.assertEqual(result['assignments'][0]['kind'], 'postedit')
        self.assertFalse((self.directory(1) / 'ru.json').exists())

    def test_completed_draft_reports_recorded_preflight_failure(self):
        self.add(1)
        pipeline.init(self.args())
        self.queue('1', with_en=False)
        assignment, = self.dispatch(api=1, agents=0)
        pipeline.attach(self.selected(assignment, worker_id=assignment['job'], actor_id=pipeline.TRANSLATOR))
        with patch.dict(os.environ, {'YANDEX_TRANSLATE_API_KEY': ''}):
            outcome = pipeline.run_draft(self.selected(assignment))
        self.assertEqual(outcome['status'], 'failed')
        self.assertIn('YANDEX_TRANSLATE_API_KEY', outcome['error'])
        self.assertFalse(Path(assignment['draft_path']).exists())

        collected = self.advance([self.event(assignment)], agents=1)
        collection, = collected['collections']
        self.assertEqual(collection['outcome'], 'failed')
        self.assertEqual(collection['diagnostic'], outcome['error'])
        self.assertEqual(collected['errors'][0]['diagnostic'], outcome['error'])
        self.assertEqual(self.state()['pages']['1']['diagnostics'], [outcome['error']])
        self.assertEqual(collected['assignments'], [])

    def test_unattached_completion_is_not_an_authority_to_collect(self):
        assignment, = self.start(1)
        atomic_json(Path(assignment['reply_path']), self.review_reply(assignment))
        result = self.advance([self.event(assignment)], agents=1)
        self.assertIn('attached worker', result['errors'][0]['diagnostic'])
        self.assertEqual(self.job(assignment)['state'], 'claimed')
        self.assertFalse((self.attempt_directory(assignment) / 'completion.json').exists())

    def test_failed_runtime_without_confirmed_stop_keeps_reservation(self):
        assignment, = self.start(1)
        self.attach(assignment)
        value = dict(self.event(assignment), outcome='failed', reason='reported failure',
                     worker_stopped=False)
        result = self.advance([value], agents=2)
        self.assertEqual(result['collections'][0]['outcome'], 'awaiting_worker_stop')
        self.assertEqual(self.job(assignment)['state'], 'claimed')
        self.assertEqual(result['assignments'], [])
        pipeline.fail(self.selected(assignment, worker_stopped=True, reason='runtime now stopped'))
        self.advance([value])
        self.assertTrue(self.job(assignment)['attempts'][-1]['worker_stopped'])

    def test_terminal_failure_checkpoint_survives_collection_write_interruption(self):
        assignment, = self.start(1)
        self.attach(assignment)
        event = dict(self.event(assignment), outcome='failed', reason='provider failure')
        original = pipeline.immutable
        def crash(path, value):
            if path.name == 'collection.json':
                raise OSError('synthetic collection interruption')
            return original(path, value)
        with patch.object(pipeline, 'immutable', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'collection interruption'):
                self.advance([event])
        self.assertEqual(self.job(assignment)['state'], 'failed')
        result = self.advance([event])
        self.assertEqual(result['collections'][0]['outcome'], 'failed')
        self.assertEqual(result['collections'][0]['diagnostic'], 'provider failure')

    def test_malformed_change_to_persisted_event_is_a_conflict(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        self.advance([event])
        with self.assertRaisesRegex(ValueError, 'Conflicting persisted'):
            self.advance([dict(event, worker_stopped='yes')])

    def test_rewritten_completion_cannot_match_a_new_conflicting_delivery(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        self.advance([event])
        path = self.attempt_directory(assignment) / 'completion.json'
        record = load_json(path)
        changed = dict(event, reason='changed after collection')
        record['event'] = changed
        atomic_json(path, record)
        with self.assertRaisesRegex(ValueError, 'immutable completion'):
            self.advance([changed])

    def test_rewritten_collection_is_not_idempotent_success(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        self.advance([event])
        path = self.attempt_directory(assignment) / 'collection.json'
        record = load_json(path)
        record['outcome'] = 'awaiting_worker_stop'
        atomic_json(path, record)
        with self.assertRaisesRegex(ValueError, 'immutable collection'):
            self.advance([event])

    def test_missing_hashed_collection_is_rejected_without_replacement(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        self.advance([event])
        path = self.attempt_directory(assignment) / 'collection.json'
        expected_hash = self.job(assignment)['attempts'][-1]['collection_sha256']
        state_before = (self.run / 'pipeline/state.json').read_bytes()
        en_before = (self.directory(1) / 'en.json').read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'immutable collection'):
            self.advance([event], agents=2, api=2)
        self.assertFalse(path.exists())
        self.assertEqual(self.job(assignment)['attempts'][-1]['collection_sha256'], expected_hash)
        self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), state_before)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), en_before)

    def test_collection_published_before_state_checkpoint_is_adopted_unchanged(self):
        assignment, = self.start(1)
        self.write_review(assignment)
        event = self.event(assignment)
        path = self.attempt_directory(assignment) / 'collection.json'
        original_save = pipeline.save

        def crash(run, state):
            job = next(item for item in state['jobs'] if item['id'] == assignment['job'])
            if path.exists() and job['attempts'][-1].get('collection_sha256'):
                raise OSError('synthetic collection checkpoint interruption')
            return original_save(run, state)

        with patch.object(pipeline, 'save', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'collection checkpoint interruption'):
                self.advance([event])
        before = path.read_bytes()
        self.assertIsNone(self.job(assignment)['attempts'][-1].get('collection_sha256'))
        result = self.advance([event])
        self.assertEqual(result['collections'][0]['outcome'], 'accepted')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.job(assignment)['attempts'][-1]['collection_sha256'], sha256(path))

    def test_stale_completion_preserves_rereview_context_and_original_ru_archive(self):
        self.add(1)
        self.add(2)
        self.direct(1)
        manifest = load_json(self.run / 'manifest.json')
        original = manifest['pages']['1']
        original.update(translation_status='verified', translation_review='verified',
                        reviewed_ru_sha256=sha256(self.directory(1) / 'ru.json'),
                        translator_id='historical-translator')
        original = deepcopy(original)
        atomic_json(self.run / 'manifest.json', manifest)
        ru_before = {name: (self.directory(1) / name).read_bytes()
                     for name in ('ru.json', 'translation.json', 'coverage.json')}
        pipeline.init(self.args())
        self.queue()
        pipeline.rereview(self.options('1', stage='en', reason='Explicit context',
                                       context_pages='2', en_regions=None))
        reviewer, = self.dispatch()
        preparer, finding = self.prepare(reviewer)
        self.write_candidate(preparer, finding)
        context_path = self.directory(2) / 'en.json'
        context = load_json(context_path)
        context['texts'][0]['text'] += ' updated context'
        atomic_json(context_path, context)
        manifest = load_json(self.run / 'manifest.json')
        manifest['pages']['2']['reviewed_en_sha256'] = sha256(context_path)
        atomic_json(self.run / 'manifest.json', manifest)

        result = self.advance([dict(self.event(preparer), worker_id='preparer')], agents=1)
        self.assertEqual(result['collections'][0]['outcome'], 'stale')
        replacement, = result['assignments']
        self.assertEqual(replacement['kind'], 'en_review')
        self.assertEqual(set(self.view(replacement)['snapshot']['entries']), {'1', '2'})
        context_binding = self.view(replacement)['snapshot']['files'][
            context_path.relative_to(self.run).as_posix()]
        self.assertEqual(context_binding, sha256(context_path))

        fresh_preparer, fresh_finding = self.prepare(replacement)
        self.write_candidate(fresh_preparer, fresh_finding)
        self.accept(fresh_preparer)
        checker, = self.dispatch()
        self.write_review(checker)
        self.accept(checker)
        history = self.directory(1) / 'translation-history' / (
            f"en-{checker['job']}-{checker['attempt']:04d}")
        self.assertEqual(load_json(history / 'bindings.json'), original)
        self.assertEqual({name: (history / name).read_bytes() for name in ru_before}, ru_before)
        self.assertEqual(self.entry()['extraction_review'], 'verified')
        self.assertFalse((self.directory(1) / 'ru.json').exists())

    def test_inspected_unreadable_source_completes_coverage_without_verification(self):
        for kind in ('field', 'region'):
            with self.subTest(kind=kind):
                fixture = AdvanceTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                assignment, = fixture.start(1)
                finding = fixture.finding(assignment, kind=kind, category='unreadable')
                fixture.write_review(assignment, findings=[finding])
                result = fixture.advance([fixture.event(assignment)], api=1)
                self.assertEqual(result['collections'][0]['result']['outcome'], 'source_blocked')
                entry = fixture.entry()
                report = load_json(fixture.run / entry['extraction_review_path'])
                self.assertTrue(report['complete'])
                self.assertEqual(report['coverage'], fixture.view(assignment)['scope'])
                self.assertEqual(report['findings'], [finding])
                self.assertEqual(entry['extraction_review'], 'blocked')
                manifest = load_json(fixture.run / 'manifest.json')
                self.assertTrue(en.review_errors(fixture.run, manifest, entry))
                ru_errors = en.review_errors(fixture.run, manifest, entry, allow_pointer_blocked=True)
                if kind == 'field':
                    self.assertEqual(ru_errors, [])
                    self.assertEqual(entry['source_blocked_pointers'],
                                     {finding['target']['pointer']: finding['explanation']})
                    self.assertEqual([item['kind'] for item in result['assignments']], ['draft'])
                else:
                    self.assertTrue(ru_errors)
                    self.assertEqual(result['assignments'], [])
                    self.assertEqual(fixture.state()['pages']['1']['phase'], 'en_source_blocked')

    def test_shifted_optional_image_candidate_does_not_hold_other_completion(self):
        self.pending(1, keep_en=True)
        self.pending(2)
        en_path = self.directory(1) / 'en.json'
        document = DoclingDocument.model_validate(load_json(en_path))
        owner_index = len(document.pictures)
        document.add_picture(prov=ProvenanceItem(
            page_no=1, bbox=BoundingBox(l=10, t=90, r=90, b=10), charspan=(0, 0)))
        atomic_json(en_path, document.export_to_dict())
        pipeline.init(self.args())
        self.queue('1-2')
        assignments = {item['pages'][0]: item for item in self.dispatch()}
        owner = self.finding(assignments[1], kind='object', pointer=f'#/pictures/{owner_index}')
        insertion = dict(self.finding(assignments[1], kind='region'), id='insert')
        self.write_review(assignments[1], findings=[owner, insertion])
        self.accept(assignments[1])
        preparer, = self.dispatch(agents=1)
        self.attach(preparer, 'preparer')
        view = self.view(preparer)
        baseline = load_json(self.run / view['header']['native_path'])
        document = DoclingDocument.model_validate(baseline)
        document.pictures[owner_index].image = ImageRef.from_pil(Image.new('RGB', (8, 8), 'blue'), dpi=72)
        document.add_picture(image=ImageRef.from_pil(Image.new('RGB', (8, 8), 'red'), dpi=72),
                             prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=100, r=100, b=0),
                                                 charspan=(0, 0)))
        candidate = document.export_to_dict()
        inserted = candidate['pictures'].pop()
        candidate['pictures'].insert(owner_index, inserted)
        for index, picture in enumerate(candidate['pictures']):
            picture['self_ref'] = '#/pictures/' + str(index)
        output = Path(preparer['candidate_path'])
        atomic_json(output, candidate)
        changes = [
            dict(target=dict(kind='object', pointer='/' + key), before=baseline[key], after=candidate[key],
                 basis='source_verified', source_region=view['scope']['source_to_native'][0],
                 evidence_ids=owner['evidence_ids'], explanation='Synthetic insertion and image restoration',
                 finding_ids=[owner['id'], insertion['id']] if key == 'pictures' else [insertion['id']])
            for key in ('pictures', 'body')]
        atomic_json(Path(preparer['reply_path']), dict(
            kind='native-en-candidate', schema_version=1, job=preparer['job'], attempt=preparer['attempt'],
            packet_id=view['header']['packet_id'], revision_id=view['header']['revision_id'], page_no=1,
            candidate_path=output.relative_to(self.run).as_posix(), changes=changes))
        self.write_review(assignments[2])
        result = self.advance([dict(self.event(preparer), worker_id='preparer'), self.event(assignments[2])])
        self.assertEqual([item['outcome'] for item in result['collections']], ['accepted', 'accepted'], result['errors'])
        self.assertEqual(self.entry(2)['extraction_review'], 'verified')
        checker, = self.dispatch(agents=1)
        self.assertEqual(checker['kind'], 'en_recheck')
        self.write_review(checker)
        self.accept(checker)
        self.assertEqual(self.entry(1)['extraction_review'], 'verified')
        self.assertEqual(en_path.read_bytes(), output.read_bytes())
