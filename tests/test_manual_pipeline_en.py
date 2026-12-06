"""Offline synthetic EN queue/admission evidence; no OCR or translator API."""
import argparse
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

from scripts import manual_en as en
from scripts import manual_pipeline as pipeline
from scripts import manual_pipeline_en as en_queue
from scripts.docling_manual import atomic_bytes, atomic_json, sha256
from scripts.manual_translation import inventory_page, load_json
from tests.test_manual_packet import PacketFixture


class EnPipelineFixture(PacketFixture):
    """Public queue helpers also usable by a synthetic CLI smoke harness."""

    def args(self, **kw):
        return argparse.Namespace(run=self.run, **kw)

    def pending(self, page, *, keep_en=False):
        self.add(page)
        if not keep_en:
            (self.directory(page) / 'en.json').unlink()
        entry = self.manifest['pages'][str(page)]
        entry.update(extraction_review='pending', translation_review='pending')
        entry.pop('reviewed_en_sha256', None)
        entry.pop('review_report_sha256', None)
        self.save()

    def queue(self, pages='1', *, context=None, with_en=True, regions=None):
        return pipeline.enqueue(self.args(pages=pages, context_pages=context, model='Synthetic 42',
            edition=None, market=None, section=None, with_en=with_en, en_regions=regions))

    def dispatch(self, *, api=0, agents=2):
        return pipeline.dispatch(self.args(owner='synthetic-session', api_slots=api,
                                           agent_slots=agents))['assignments']

    def selected(self, assignment, **kw):
        return self.args(job=assignment['job'], attempt=assignment['attempt'], **kw)

    def state(self):
        return load_json(self.run / 'pipeline/state.json')

    def entry(self, page=1):
        return load_json(self.run / 'manifest.json')['pages'][str(page)]

    def view(self, assignment):
        return load_json(Path(assignment['packet_path']))

    def attach(self, assignment, worker=None):
        return pipeline.attach(self.selected(assignment, worker_id=worker or assignment['job'],
                                              actor_id=en_queue.VERIFIER))

    def review_reply(self, assignment, *, coverage=None, findings=None):
        view = self.view(assignment)
        header, continuation = view['header'], view['continuation']
        if findings is None:
            findings = deepcopy(view['candidate']['findings']) if view['candidate'] else []
            for finding in findings:
                if finding['category'] == 'extraction_error':
                    finding.update(status='resolved', recheck='Independent full source comparison',
                                   resolution='Candidate corrects the confirmed extraction error')
        return {'kind': 'native-en-review', 'schema_version': 1,
                'job': assignment['job'], 'attempt': assignment['attempt'],
                'stage': header['stage'], 'packet_id': header['packet_id'],
                'revision_id': header['revision_id'], 'page_no': header['page_no'],
                'mode': 'supplement' if continuation else 'full',
                'base_report_sha256': continuation['sha256'] if continuation else None,
                'coverage': deepcopy(view['required_coverage'] if coverage is None else coverage),
                'findings': list(findings), 'material_requests': []}

    def finding(self, assignment, *, kind='field', category='extraction_error', pointer=None):
        view = self.view(assignment)
        targets = {'field': view['scope']['native_to_source'][0],
                   'object': view['scope']['checked_objects'][0],
                   'region': view['scope']['source_to_native'][0]}
        return {'id': 'f1', 'target': {'kind': kind, 'pointer': pointer or targets[kind]},
                'category': category, 'severity': 'major', 'status': 'open',
                'explanation': 'Synthetic source evidence',
                'evidence_ids': [next(iter(view['evidence']))],
                'recheck': 'Original compared visually', 'resolution': None}

    def write_review(self, assignment, *, worker=None, **kw):
        self.attach(assignment, worker)
        reply = self.review_reply(assignment, **kw)
        atomic_json(Path(assignment['reply_path']), reply)
        return reply

    def accept(self, assignment):
        return pipeline.accept(self.selected(assignment))

    def initial(self, *, keep_en=False, context=False):
        self.pending(1, keep_en=keep_en)
        if context:
            self.add(2)
        pipeline.init(self.args())
        self.queue(context='2' if context else None)
        assignment, = self.dispatch()
        self.assertEqual(assignment['kind'], 'en_review')
        return assignment

    def prepare(self, assignment, *, structural=False):
        finding = self.finding(assignment, kind='object' if structural else 'field',
                               pointer='#/texts/0' if structural else None)
        self.write_review(assignment, findings=[finding])
        self.accept(assignment)
        preparer, = self.dispatch()
        self.assertEqual(preparer['kind'], 'en_prepare')
        return preparer, finding

    def write_candidate(self, assignment, finding, *, structural=False, worker='preparer'):
        self.attach(assignment, worker)
        view = self.view(assignment)
        native = load_json(self.run / view['header']['native_path'])
        pointer = '/texts/0/prov' if structural else '/texts/0/text'
        before = deepcopy(native['texts'][0]['prov'] if structural else native['texts'][0]['text'])
        if structural:
            native['texts'][0]['prov'] = deepcopy(self.documents[1]['texts'][0]['prov'])
            after = native['texts'][0]['prov']
        else:
            native['texts'][0]['text'] += ' corrected'
            after = native['texts'][0]['text']
        target = Path(assignment['candidate_path'])
        atomic_json(target, native)
        reply = {'kind': 'native-en-candidate', 'schema_version': 1, 'job': assignment['job'],
                 'attempt': assignment['attempt'], 'packet_id': view['header']['packet_id'],
                 'revision_id': view['header']['revision_id'], 'page_no': 1,
                 'candidate_path': target.relative_to(self.run).as_posix(),
                 'changes': [{'target': {'kind': 'object' if structural else 'field', 'pointer': pointer},
                              'before': before, 'after': after, 'basis': 'source_verified',
                              'source_region': view['scope']['source_to_native'][0],
                              'evidence_ids': [next(iter(view['evidence']))],
                              'explanation': 'Synthetic source confirms correction',
                              'finding_ids': [finding['id']]}]}
        atomic_json(Path(assignment['reply_path']), reply)
        return target.read_bytes()

    def recheck(self, assignment, *, structural=False):
        preparer, finding = self.prepare(assignment, structural=structural)
        expected = self.write_candidate(preparer, finding, structural=structural)
        self.accept(preparer)
        checker, = self.dispatch()
        self.assertEqual(checker['kind'], 'en_recheck')
        return checker, expected

    def approved_rereview(self):
        self.add(1)
        self.direct(1)
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1'].update(translation_review='verified', translation_status='verified',
            translator_id='original-translator', reviewer_id='original-reviewer',
            reviewed_ru_sha256=sha256(self.directory(1) / 'ru.json'))
        self.save()
        binding = self.entry()
        files = {name: (self.directory(1) / name).read_bytes()
                 for name in ('ru.json', 'translation.json', 'coverage.json')}
        pipeline.init(self.args())
        self.queue()
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                   reason='New source evidence', en_regions=None))
        assignment, = self.dispatch()
        return assignment, binding, files


class EnPipelineTests(EnPipelineFixture, unittest.TestCase):
    def test_clean_raw_stages_then_admits_and_becomes_ru_ready(self):
        assignment = self.initial()
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        before = raw.read_bytes()
        view = self.view(assignment)
        expected = (self.run / view['header']['native_path']).read_bytes()
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual(view['diagnostics'], {'errors': [], 'findings': []})
        self.write_review(assignment)
        self.accept(assignment)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), expected)
        self.assertEqual(raw.read_bytes(), before)
        self.assertEqual(en.review_errors(self.run, load_json(self.run / 'manifest.json'), self.entry()), [])
        self.assertEqual(self.entry()['extraction_review'], 'verified')
        self.assertEqual(self.dispatch(agents=0), [])
        self.assertEqual(self.state()['pages']['1']['phase'], 'draft_ready')
        self.assertFalse((self.directory(1) / 'ru.json').exists())

    def test_legacy_valid_en_skips_opt_in_review(self):
        self.add(1)
        pipeline.init(self.args())
        self.queue()
        assignments = self.dispatch(api=1)
        self.assertEqual([a['kind'] for a in assignments], ['draft'])
        self.assertNotIn('extraction_review_schema', self.entry())

    def test_without_opt_in_missing_en_still_waits(self):
        self.pending(1)
        pipeline.init(self.args())
        self.queue(with_en=False)
        self.assertEqual(self.dispatch(api=1), [])
        self.assertEqual(self.state()['pages']['1']['phase'], 'waiting_en')

    def test_corrected_candidate_requires_independent_full_recheck(self):
        assignment = self.initial()
        checker, expected = self.recheck(assignment)
        self.assertFalse((self.directory(1) / 'en.json').exists())
        with self.assertRaises(ValueError):
            self.attach(checker, 'preparer')
        view = self.view(checker)
        self.assertEqual(view['required_coverage'], view['scope'])
        self.assertIsNone(view['continuation'])
        self.write_review(checker, worker='independent-checker')
        self.accept(checker)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), expected)
        self.assertIn(b'corrected', (self.directory(1) / 'corrections.md').read_bytes())
        self.assertEqual(self.entry()['extraction_review'], 'verified')

    def test_raw_structure_finding_requires_corrected_derivative(self):
        self.pending(1)
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        malformed = deepcopy(self.documents[1])
        malformed['texts'][0]['prov'] = []
        atomic_json(raw, malformed)
        self.manifest['pages']['1']['files'][raw.relative_to(self.run).as_posix()] = sha256(raw)
        self.save()
        raw_bytes = raw.read_bytes()
        pipeline.init(self.args())
        self.queue()
        assignment, = self.dispatch()
        self.assertTrue(self.view(assignment)['diagnostics']['findings'])
        checker, expected = self.recheck(assignment, structural=True)
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.write_review(checker, worker='independent')
        self.accept(checker)
        self.assertEqual(raw.read_bytes(), raw_bytes)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), expected)

    def test_partial_report_creates_immutable_successor_with_exact_remainder(self):
        assignment = self.initial()
        view = self.view(assignment)
        coverage = deepcopy(view['required_coverage'])
        coverage['source_to_native'] = []
        self.write_review(assignment, coverage=coverage)
        reply_bytes = Path(assignment['reply_path']).read_bytes()
        receipt = self.accept(assignment)
        self.assertEqual(receipt['outcome'], 'incomplete')
        self.assertFalse((self.directory(1) / 'en.json').exists())
        successor, = self.dispatch()
        self.assertNotEqual(successor['job'], assignment['job'])
        continuation = self.view(successor)
        self.assertEqual(continuation['header']['revision_id'], view['header']['revision_id'])
        self.assertEqual(continuation['required_coverage'],
                         {key: ['page'] if key == 'source_to_native' else [] for key in en.COVERAGE})
        self.assertEqual(self.state()['pages']['1']['job_id'], successor['job'])
        self.assertEqual(self.accept(assignment), receipt)
        self.assertEqual(self.state()['pages']['1']['job_id'], successor['job'])
        self.write_review(successor)
        self.accept(successor)
        self.assertEqual(Path(assignment['reply_path']).read_bytes(), reply_bytes)
        self.assertEqual(self.entry()['extraction_review'], 'verified')

    def test_supplement_cannot_claim_previously_covered_scope(self):
        assignment = self.initial()
        coverage = deepcopy(self.view(assignment)['required_coverage'])
        coverage['source_to_native'] = []
        self.write_review(assignment, coverage=coverage)
        self.accept(assignment)
        successor, = self.dispatch()
        self.write_review(successor, coverage=self.view(assignment)['scope'])
        with self.assertRaises(ValueError):
            self.accept(successor)
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual(self.state()['pages']['1']['job_id'], successor['job'])

    def test_malformed_page_does_not_prevent_independent_admission(self):
        for page in (1, 2):
            self.pending(page)
        pipeline.init(self.args())
        self.queue('1-2')
        first, second = self.dispatch()
        self.attach(first)
        atomic_json(Path(first['reply_path']), {'kind': 'wrong'})
        with self.assertRaises(ValueError):
            self.accept(first)
        self.write_review(second)
        self.accept(second)
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual(self.entry(2)['extraction_review'], 'verified')

    def test_pointer_source_blocker_allows_only_independent_ru_fields(self):
        assignment = self.initial()
        finding = self.finding(assignment, category='source_error')
        self.write_review(assignment, findings=[finding])
        receipt = self.accept(assignment)
        self.assertEqual(receipt['outcome'], 'source_blocked')
        manifest = load_json(self.run / 'manifest.json')
        self.assertTrue(en.review_errors(self.run, manifest, self.entry()))
        self.assertEqual(en.review_errors(self.run, manifest, self.entry(), allow_pointer_blocked=True), [])
        inventory = inventory_page(self.run, 1)
        self.assertIn(finding['target']['pointer'], inventory['fields'])
        self.assertEqual(self.entry()['source_blocked_pointers'],
                         {finding['target']['pointer']: finding['explanation']})
        self.assertEqual([a['kind'] for a in self.dispatch(api=1)], ['draft'])

    def test_region_only_source_blocker_persists_and_explicit_rereview_reopens(self):
        for page in (1, 2):
            self.pending(page)
        pipeline.init(self.args())
        self.queue('1-2')
        first, second = self.dispatch()
        self.write_review(first, findings=[self.finding(first, kind='region', category='unreadable')])
        self.accept(first)
        self.write_review(second)
        self.accept(second)
        self.assertEqual(self.state()['pages']['1']['phase'], 'en_source_blocked')
        historical = {p: p.read_bytes() for p in Path(first['reply_path']).parent.rglob('*') if p.is_file()}
        self.assertEqual([a['pages'] for a in self.dispatch(api=1)], [[2]])
        pipeline.resume(self.args())
        self.assertEqual(self.state()['pages']['1']['phase'], 'en_source_blocked')
        self.assertFalse(self.entry().get('source_blocked_pointers'))
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en', reason='Source clarified', en_regions=None))
        reopened, = self.dispatch()
        self.assertEqual(reopened['kind'], 'en_review')
        self.assertNotEqual(reopened['job'], first['job'])
        self.assertIsNone(self.view(reopened)['continuation'])
        self.assertEqual({p: p.read_bytes() for p in historical}, historical)

    def test_en_rereview_rejects_live_attempt_and_opt_in_upgrade_reservations(self):
        self.add(1)
        pipeline.init(self.args())
        self.queue(with_en=False)
        draft, = self.dispatch(api=1)
        for action in (lambda: self.queue(with_en=True), lambda: pipeline.rereview(self.args(
                pages='1', context_pages=None, stage='en', reason='Recheck', en_regions=None))):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(self.state()['pages']['1']['job_id'], draft['job'])

    def test_en_and_ru_target_context_reservations_conflict(self):
        self.pending(1)
        self.add(2)
        pipeline.init(self.args())
        self.queue('1', context='2')
        self.queue('2', with_en=False)
        first, = self.dispatch(api=1, agents=1)
        self.assertEqual(first['kind'], 'en_review')
        self.assertEqual(self.dispatch(api=1), [])
        pipeline.fail(self.selected(first, reason='Observed stop', worker_stopped=True))
        draft, = self.dispatch(api=1, agents=0)
        self.assertEqual(draft['pages'], [2])
        self.assertEqual(self.dispatch(), [])

    def test_invalid_region_scope_is_rejected_without_claim(self):
        self.pending(1)
        pipeline.init(self.args())
        path = self.root / 'regions.json'
        atomic_json(path, {'kind': 'native-en-region-scope', 'schema_version': 1, 'pages': {'1': [
            {'id': 'half', 'bbox': [0, 0, 50, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]}})
        with self.assertRaises(ValueError):
            self.queue(regions=path)
        self.assertFalse(self.state()['jobs'])
        self.assertFalse((self.directory(1) / 'en.json').exists())

    def test_stale_dependencies_cannot_publish_or_release_claim(self):
        assignment = self.initial(keep_en=True, context=True)
        self.write_review(assignment)
        view = self.view(assignment)
        paths = [self.directory(1) / 'corrections.md', self.directory(2) / 'en.json',
                 self.directory(1) / 'raw/attempt-0001/document.json', self.source]
        for path in paths:
            with self.subTest(path=path.name):
                before = path.read_bytes()
                try:
                    path.write_bytes(before + b' ')
                    with self.assertRaises(ValueError):
                        self.accept(assignment)
                    self.assertTrue(pipeline.status(self.args())['protected'])
                    self.assertNotIn('extraction_review_schema', self.entry())
                finally:
                    path.write_bytes(before)
        self.assertEqual(self.view(assignment), view)

    def test_stale_external_native_image_blocks_admission(self):
        self.pending(1, keep_en=True)
        path = self.directory(1) / 'en.json'
        payload = load_json(path)
        image = payload['pages']['1']['image']
        asset = path.parent / 'image.png'
        Image.new('RGB', (int(image['size']['width']), int(image['size']['height'])), 'white').save(asset)
        image['uri'] = asset.name
        atomic_json(path, payload)
        pipeline.init(self.args())
        self.queue()
        assignment, = self.dispatch()
        self.write_review(assignment)
        Image.new('RGB', (int(image['size']['width']), int(image['size']['height'])), 'black').save(asset)
        with self.assertRaises(ValueError):
            self.accept(assignment)
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_retry_uses_new_immutable_attempt_and_rejects_old_identity(self):
        assignment = self.initial()
        self.attach(assignment, 'first-worker')
        atomic_json(Path(assignment['reply_path']), {'kind': 'bad'})
        before = Path(assignment['reply_path']).read_bytes()
        with self.assertRaises(ValueError):
            self.accept(assignment)
        pipeline.fail(self.selected(assignment, reason='Malformed output; worker stopped', worker_stopped=True))
        pipeline.retry(self.selected(assignment, reason='Explicit retry', worker_stopped=True))
        next_attempt, = self.dispatch()
        self.assertEqual(next_attempt['job'], assignment['job'])
        self.assertEqual(next_attempt['attempt'], assignment['attempt'] + 1)
        self.assertNotEqual(next_attempt['reply_path'], assignment['reply_path'])
        with self.assertRaises(ValueError):
            self.accept(assignment)
        self.write_review(next_attempt, worker='replacement-worker')
        self.accept(next_attempt)
        self.assertEqual(Path(assignment['reply_path']).read_bytes(), before)

    def test_duplicate_accept_does_not_duplicate_admission_or_followup(self):
        assignment = self.initial()
        self.write_review(assignment)
        receipt = self.accept(assignment)
        files = {p: p.read_bytes() for p in self.directory(1).rglob('*') if p.is_file()}
        state = self.state()
        self.assertEqual(self.accept(assignment), receipt)
        self.assertEqual(self.state(), state)
        self.assertEqual({p: p.read_bytes() for p in files}, files)
        self.dispatch(agents=0)
        jobs = self.state()['jobs']
        self.dispatch(agents=0)
        self.assertEqual(self.state()['jobs'], jobs)

    def test_orphan_attempt_preserved_without_reusing_worker_namespace(self):
        self.pending(1)
        pipeline.init(self.args())
        self.queue()
        self.dispatch(agents=0)
        original_job, = self.state()['jobs']
        orphan = self.run / 'pipeline/jobs' / original_job['id'] / 'attempt-0001'
        orphan.mkdir()
        sentinel = orphan / 'reply.json'
        sentinel.write_bytes(b'undelivered orphan')
        self.assertTrue(pipeline.resume(self.args())['state']['diagnostics'])
        assignment, = self.dispatch()
        self.assertNotEqual(assignment['job'], original_job['id'])
        self.assertEqual(sentinel.read_bytes(), b'undelivered orphan')
        self.write_review(assignment)
        self.accept(assignment)
        self.assertEqual(self.entry()['extraction_review'], 'verified')

    def test_clean_report_cannot_override_raw_structural_diagnostics(self):
        self.pending(1)
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        native = load_json(raw)
        native['texts'][0]['prov'] = []
        atomic_json(raw, native)
        self.manifest['pages']['1']['files'][raw.relative_to(self.run).as_posix()] = sha256(raw)
        self.save()
        pipeline.init(self.args())
        self.queue()
        assignment, = self.dispatch()
        self.write_review(assignment)
        receipt = self.accept(assignment)
        self.assertEqual(receipt['outcome'], 'extraction_errors')
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual([a['kind'] for a in self.dispatch()], ['en_prepare'])

    def test_old_ru_unchanged_until_admission_then_archived_with_bindings(self):
        self.add(1)
        self.direct(1)
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1'].update(translation_review='verified', translation_status='verified',
                                          translator_id='original-translator', reviewer_id='original-reviewer',
                                          reviewed_ru_sha256=sha256(self.directory(1) / 'ru.json'))
        self.save()
        original_binding = self.entry()
        original_ru = {name: (self.directory(1) / name).read_bytes()
                       for name in ('ru.json', 'translation.json', 'coverage.json')}
        original_en = (self.directory(1) / 'en.json').read_bytes()
        pipeline.init(self.args())
        self.queue()
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                    reason='Confirmed new source evidence', en_regions=None))
        assignment, = self.dispatch()
        preparer, finding = self.prepare(assignment)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), original_en)
        self.assertEqual({name: (self.directory(1) / name).read_bytes() for name in original_ru}, original_ru)
        self.assertNotEqual(self.entry()['translation_review'], 'verified')
        self.assertNotEqual(self.entry()['extraction_review'], 'verified')
        self.assertIsNone(self.entry().get('reviewed_ru_sha256'))
        self.write_candidate(preparer, finding)
        self.accept(preparer)
        self.assertEqual({name: (self.directory(1) / name).read_bytes() for name in original_ru}, original_ru)
        checker, = self.dispatch()
        self.write_review(checker, worker='independent')
        self.accept(checker)
        self.assertFalse((self.directory(1) / 'ru.json').exists())
        self.assertFalse((self.directory(1) / 'translation.json').exists())
        archived = list((self.directory(1) / 'translation-history').glob('en-*'))
        self.assertEqual(len(archived), 1)
        self.assertEqual({name: (archived[0] / name).read_bytes() for name in original_ru}, original_ru)
        self.assertEqual(load_json(archived[0] / 'bindings.json'), original_binding)
        self.dispatch(agents=0)
        self.assertEqual(self.state()['pages']['1']['phase'], 'draft_ready')

    def test_recovery_at_admission_boundaries_replays_exact_bytes_once(self):
        for boundary in ('intent', 'revoked', 'en.json', 'corrections.md', 'review.md', 'final', 'receipt'):
            with self.subTest(boundary=boundary):
                fixture = EnPipelineTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                assignment = fixture.initial()
                checker, expected = fixture.recheck(assignment)
                fixture.write_review(checker, worker='independent')
                manifest_before = (fixture.run / 'manifest.json').read_bytes()
                tripped = []
                original_json = en_queue.durable_json
                original_bytes = en_queue.atomic_bytes
                original_immutable = pipeline.immutable

                def immutable(path, value):
                    original_immutable(path, value)
                    if boundary == 'intent' and path.name == 'commit.json':
                        tripped.append(path)
                        raise OSError('synthetic admission interruption')

                def durable(path, value):
                    original_json(path, value)
                    if path == fixture.run / 'manifest.json':
                        status = value['pages']['1'].get('extraction_review')
                        if ((boundary == 'revoked' and status == 'pending') or
                                (boundary == 'final' and status == 'verified')):
                            tripped.append(path)
                            raise OSError('synthetic admission interruption')

                def replace(path, value):
                    original_bytes(path, value)
                    if path.parent == fixture.directory(1) and path.name == boundary:
                        tripped.append(path)
                        raise OSError('synthetic admission interruption')

                def receipt(*args, **kw):
                    tripped.append('receipt')
                    raise OSError('synthetic admission interruption')

                with patch.object(pipeline, 'immutable', side_effect=immutable), \
                        patch.object(en_queue, 'durable_json', side_effect=durable), \
                        patch.object(en_queue, 'atomic_bytes', side_effect=replace):
                    if boundary == 'receipt':
                        with patch.object(pipeline, 'receipt', side_effect=receipt):
                            with self.assertRaisesRegex(OSError, 'synthetic admission'):
                                fixture.accept(checker)
                    else:
                        with self.assertRaisesRegex(OSError, 'synthetic admission'):
                            fixture.accept(checker)
                self.assertEqual(len(tripped), 1)
                if boundary == 'intent':
                    self.assertEqual((fixture.run / 'manifest.json').read_bytes(), manifest_before)
                    self.assertFalse((fixture.directory(1) / 'en.json').exists())
                self.assertTrue(pipeline.status(fixture.args())['protected'])
                recovered = pipeline.resume(fixture.args())['recovered']
                self.assertEqual(len(recovered), 1)
                self.assertEqual((fixture.directory(1) / 'en.json').read_bytes(), expected)
                self.assertEqual(fixture.entry()['extraction_review'], 'verified')
                self.assertEqual(pipeline.resume(fixture.args())['recovered'], [])
                receipt = fixture.accept(checker)
                self.assertEqual(receipt, recovered[0])

    def test_recovery_foreign_bytes_fail_closed_and_keep_reservation(self):
        assignment = self.initial()
        self.write_review(assignment)
        with patch.object(en_queue, 'commit', side_effect=OSError('before publication')):
            with self.assertRaises(OSError):
                self.accept(assignment)
        foreign = self.directory(1) / 'en.json'
        foreign.write_bytes(b'foreign current EN')
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertEqual(foreign.read_bytes(), b'foreign current EN')
        self.assertTrue(pipeline.status(self.args())['protected'])
        self.assertNotEqual(self.entry()['extraction_review'], 'verified')

    def test_recovery_cannot_handoff_from_superseded_current_owner(self):
        assignment = self.initial()
        self.write_review(assignment)
        with patch.object(en_queue, 'commit', side_effect=OSError('before publication')):
            with self.assertRaises(OSError):
                self.accept(assignment)
        state = self.state()
        state['pages']['1']['job_id'] = 'another-current-owner'
        atomic_json(self.run / 'pipeline/state.json', state)
        self.assertEqual(pipeline.resume(self.args())['recovered'], [])
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertEqual(len(self.state()['jobs']), 1)
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_region_scope_is_fixed_per_attempt_and_changes_only_via_rereview(self):
        self.pending(1)
        pipeline.init(self.args())
        regions = self.root / 'regions.json'
        atomic_json(regions, {'kind': 'native-en-region-scope', 'schema_version': 1, 'pages': {'1': [
            {'id': 'left', 'bbox': [0, 0, 50, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'},
            {'id': 'right', 'bbox': [50, 0, 100, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]}})
        self.queue(regions=regions)
        assignment, = self.dispatch()
        original = self.view(assignment)
        atomic_json(regions, {'kind': 'native-en-region-scope', 'schema_version': 1, 'pages': {'1': [
            {'id': 'page', 'bbox': [0, 0, 100, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]}})
        self.assertEqual(self.view(assignment), original)
        self.assertEqual(original['scope']['source_to_native'], ['left', 'right'])
        with self.assertRaises(ValueError):
            pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                        reason='Different tiles', en_regions=regions))
        self.write_review(assignment)
        self.accept(assignment)
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                    reason='Different tiles', en_regions=regions))
        successor, = self.dispatch()
        self.assertEqual(self.view(successor)['scope']['source_to_native'], ['page'])
        self.assertNotEqual(self.view(successor)['header']['revision_id'], original['header']['revision_id'])
        self.assertEqual(self.view(assignment), original)

    def test_existing_ru_target_reservation_prevents_new_en_context_reader(self):
        self.add(1)
        self.pending(2)
        pipeline.init(self.args())
        self.queue('1', with_en=False)
        draft, = self.dispatch(api=1)
        self.queue('2', context='1')
        self.assertEqual(self.dispatch(), [])
        self.assertFalse((self.directory(2) / 'en.json').exists())
        pipeline.fail(self.selected(draft, worker_stopped=True, reason='Observed stop'))
        assignment, = self.dispatch()
        self.assertEqual(assignment['kind'], 'en_review')
        self.assertEqual(assignment['pages'], [2])

    def test_corrupt_raw_cannot_become_successful_en_job(self):
        self.pending(1)
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        raw.write_bytes(raw.read_bytes() + b' ')
        pipeline.init(self.args())
        self.queue()
        self.assertEqual(self.dispatch(), [])
        record = self.state()['pages']['1']
        self.assertEqual(record['phase'], 'needs_attention')
        self.assertTrue(record['diagnostics'])
        self.assertFalse((self.directory(1) / 'en.json').exists())

    def test_noop_candidate_keeps_production_unpublished(self):
        assignment = self.initial()
        preparer, finding = self.prepare(assignment)
        self.write_candidate(preparer, finding)
        view = self.view(preparer)
        atomic_bytes(Path(preparer['candidate_path']), (self.run / view['header']['native_path']).read_bytes())
        with self.assertRaises(ValueError):
            self.accept(preparer)
        self.assertFalse((self.directory(1) / 'en.json').exists())
        self.assertTrue(pipeline.status(self.args())['protected'])

    def test_preintent_failure_never_revokes_and_accept_can_retry(self):
        assignment = self.initial(keep_en=True)
        self.write_review(assignment)
        before = (self.run / 'manifest.json').read_bytes()
        production = (self.directory(1) / 'en.json').read_bytes()
        original = pipeline.durable_json

        def interrupted(path, value):
            if path.name == 'commit.json':
                raise OSError('synthetic preintent fsync failure')
            original(path, value)

        with patch.object(pipeline, 'durable_json', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'preintent'):
                self.accept(assignment)
        self.assertEqual((self.run / 'manifest.json').read_bytes(), before)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), production)
        self.assertTrue(pipeline.status(self.args())['protected'])
        self.accept(assignment)
        self.assertEqual(self.entry()['extraction_review'], 'verified')

    def test_partial_report_error_revocation_recovers_before_successor_handoff(self):
        assignment = self.initial(keep_en=True)
        finding = self.finding(assignment)
        coverage = deepcopy(self.view(assignment)['required_coverage'])
        coverage['source_to_native'] = []
        self.write_review(assignment, coverage=coverage, findings=[finding])
        before_en = (self.directory(1) / 'en.json').read_bytes()
        original = en_queue.durable_json

        def interrupted(path, value):
            original(path, value)
            if path == self.run / 'manifest.json':
                raise OSError('synthetic revocation interruption')

        with patch.object(en_queue, 'durable_json', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'revocation'):
                self.accept(assignment)
        self.assertNotEqual(self.entry()['extraction_review'], 'verified')
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), before_en)
        recovered, = pipeline.resume(self.args())['recovered']
        self.assertEqual(recovered['outcome'], 'incomplete')
        successor, = self.dispatch()
        self.assertNotEqual(successor['job'], assignment['job'])
        self.assertEqual(self.state()['pages']['1']['job_id'], successor['job'])
        self.assertEqual(self.accept(assignment), recovered)
        self.assertEqual(self.state()['pages']['1']['job_id'], successor['job'])

    def test_candidate_recheck_preserves_known_pointer_source_blocker(self):
        assignment = self.initial()
        extraction = self.finding(assignment)
        blocker = self.finding(assignment, category='source_error',
                               pointer=self.view(assignment)['scope']['native_to_source'][1])
        blocker['id'] = 'source-question'
        self.write_review(assignment, findings=[extraction, blocker])
        self.accept(assignment)
        preparer, = self.dispatch()
        self.write_candidate(preparer, extraction)
        self.accept(preparer)
        checker, = self.dispatch()
        self.write_review(checker, worker='independent')
        receipt = self.accept(checker)
        self.assertEqual(receipt['outcome'], 'source_blocked')
        self.assertEqual(self.entry()['source_blocked_pointers'],
                         {blocker['target']['pointer']: blocker['explanation']})
        report = load_json(self.run / self.entry()['extraction_review_path'])
        self.assertEqual({f['id']: f['status'] for f in report['findings']},
                         {'f1': 'resolved', 'source-question': 'open'})

    def test_orphan_supplement_preserves_exact_base_and_remainder(self):
        assignment = self.initial()
        coverage = deepcopy(self.view(assignment)['required_coverage'])
        coverage['source_to_native'] = []
        self.write_review(assignment, coverage=coverage)
        self.accept(assignment)
        successor = next(job for job in self.state()['jobs'] if job['state'] == 'ready')
        packet = load_json(self.run / 'pipeline/jobs' / successor['id'] / 'packet.json')
        orphan = self.run / 'pipeline/jobs' / successor['id'] / 'attempt-0001'
        orphan.mkdir()
        sentinel = orphan / 'reply.json'
        sentinel.write_bytes(b'unknown orphan supplement output')
        replacement, = self.dispatch()
        self.assertNotEqual(replacement['job'], successor['id'])
        view = self.view(replacement)
        self.assertEqual(view['continuation'], packet['continuation'])
        self.assertEqual(view['required_coverage'], packet['required_coverage'])
        self.assertEqual(view['header']['revision_id'], packet['header']['revision_id'])
        self.assertEqual(sentinel.read_bytes(), b'unknown orphan supplement output')
        self.write_review(replacement)
        self.accept(replacement)
        self.assertEqual(self.entry()['extraction_review'], 'verified')

    def test_exact_opt_in_upgrade_preserves_existing_ru_ready_job(self):
        self.add(1)
        pipeline.init(self.args())
        self.queue(with_en=False)
        self.dispatch(agents=0)
        state = self.state()
        old_job = state['pages']['1']['job_id']
        self.queue(with_en=True)
        self.assertEqual(self.state()['pages']['1']['job_id'], old_job)
        self.assertEqual(self.state()['pages']['1']['phase'], state['pages']['1']['phase'])
        assignment, = self.dispatch(api=1)
        self.assertEqual(assignment['job'], old_job)
        self.assertEqual(assignment['kind'], 'draft')

    def test_orphan_preparer_preserves_findings_and_staged_baseline(self):
        assignment = self.initial()
        finding = self.finding(assignment)
        self.write_review(assignment, findings=[finding])
        self.accept(assignment)
        predecessor = next(job for job in self.state()['jobs'] if job['state'] == 'ready')
        packet = load_json(self.run / 'pipeline/jobs' / predecessor['id'] / 'packet.json')
        orphan = self.run / 'pipeline/jobs' / predecessor['id'] / 'attempt-0001'
        orphan.mkdir()
        sentinel = orphan / 'candidate.json'
        sentinel.write_bytes(b'unknown orphan candidate')
        preparer, = self.dispatch()
        self.assertNotEqual(preparer['job'], predecessor['id'])
        self.assertEqual(preparer['kind'], 'en_prepare')
        self.assertEqual(self.view(preparer)['header']['native_sha256'], packet['header']['native_sha256'])
        expected = self.write_candidate(preparer, finding)
        self.accept(preparer)
        checker, = self.dispatch()
        self.write_review(checker, worker='independent')
        self.accept(checker)
        self.assertEqual((self.directory(1) / 'en.json').read_bytes(), expected)
        self.assertEqual(sentinel.read_bytes(), b'unknown orphan candidate')

    def test_unchanged_en_rereview_preserves_ru_translator_attribution(self):
        self.add(1)
        self.direct(1)
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1']['translator_id'] = 'original-translator'
        self.save()
        original = {name: (self.directory(1) / name).read_bytes()
                    for name in ('en.json', 'ru.json', 'translation.json', 'coverage.json')}
        pipeline.init(self.args())
        self.queue()
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                    reason='Full fresh source pass', en_regions=None))
        assignment, = self.dispatch()
        self.write_review(assignment)
        self.accept(assignment)
        self.assertEqual(self.entry()['translator_id'], 'original-translator')
        self.assertEqual({name: (self.directory(1) / name).read_bytes() for name in original}, original)
        review, = self.dispatch()
        self.assertEqual(review['kind'], 'review')
        job = next(job for job in self.state()['jobs'] if job['id'] == review['job'])
        self.assertEqual(job['translator_id'], 'original-translator')

    def test_available_native_image_request_cannot_spin_empty_supplements(self):
        assignment = self.initial()
        self.attach(assignment)
        view = self.view(assignment)
        occurrence = view['images']['occurrences'][0]
        original = (self.run / occurrence['path']).read_bytes()
        reply = self.review_reply(assignment)
        reply['material_requests'] = [{
            'id': 'native-detail', 'target': {'kind': 'image', 'pointer': occurrence['occurrence_id']},
            'explanation': 'Need more native detail'}]
        atomic_json(Path(assignment['reply_path']), reply)
        receipt = self.accept(assignment)
        self.assertEqual(receipt['outcome'], 'incomplete')
        self.assertEqual(self.state()['pages']['1']['phase'], 'needs_attention')
        self.assertTrue(self.state()['pages']['1']['diagnostics'])
        self.assertEqual(self.dispatch(), [])
        self.assertEqual(self.dispatch(), [])
        self.assertEqual(len(self.state()['jobs']), 1)
        self.assertEqual((self.run / occurrence['path']).read_bytes(), original)
        self.assertFalse((self.directory(1) / 'en.json').exists())

    def test_orphan_recheck_recovery_preserves_first_and_stopped_retry_attempts(self):
        for previous_attempts in (0, 1):
            with self.subTest(previous_attempts=previous_attempts):
                fixture = EnPipelineTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                initial = fixture.initial()
                preparer, finding = fixture.prepare(initial)
                expected = fixture.write_candidate(preparer, finding)
                fixture.accept(preparer)
                if previous_attempts:
                    first, = fixture.dispatch()
                    fixture.attach(first, 'stopped-checker')
                    pipeline.fail(fixture.selected(first, reason='Stopped verifier', worker_stopped=True))
                    pipeline.retry(fixture.selected(first, reason='Retry verifier', worker_stopped=True))
                before = fixture.state()
                old = next(j for j in before['jobs'] if j['state'] == 'ready')
                original_publish = pipeline.publish
                orphan = pipeline.job_path(fixture.run, old) / f'attempt-{previous_attempts + 1:04d}'

                def interrupted(path, files, finish=None):
                    original_publish(path, files, finish)
                    if path == orphan:
                        raise OSError('Interrupted before claim checkpoint')

                with patch.object(pipeline, 'publish', side_effect=interrupted):
                    with self.assertRaisesRegex(OSError, 'claim checkpoint'):
                        fixture.dispatch()
                preserved = {path: path.read_bytes() for path in orphan.iterdir() if path.is_file()}
                replacement, = fixture.dispatch()
                self.assertNotEqual(replacement['job'], old['id'])
                self.assertEqual(replacement['kind'], 'en_recheck')
                self.assertEqual(fixture.view(replacement)['candidate'],
                                 load_json(pipeline.job_path(fixture.run, old) / 'packet.json')['candidate'])
                fixture.write_review(replacement, worker='independent-replacement')
                fixture.accept(replacement)
                self.assertEqual((fixture.directory(1) / 'en.json').read_bytes(), expected)
                self.assertEqual({path: path.read_bytes() for path in preserved}, preserved)

    def test_orphan_recheck_rejects_live_worker_and_changed_dependencies(self):
        checker, _ = self.recheck(self.initial())
        self.attach(checker, 'live-checker')
        original = self.state()
        job = next(j for j in original['jobs'] if j['id'] == checker['job'])
        orphan = pipeline.job_path(self.run, job) / 'attempt-0002'
        orphan.mkdir()
        for damage in ('live', 'reserved', 'candidate', 'packet'):
            with self.subTest(damage=damage):
                state = deepcopy(original)
                predecessor = next(j for j in state['jobs'] if j['id'] == checker['job'])
                predecessor.update(state='cancelled', error='Orphan attempt preserved')
                predecessor['attempts'][-1]['worker_stopped'] = damage != 'live'
                if damage == 'reserved':
                    state['jobs'].append(dict(id='live-reservation', state='claimed', pages=[1], context_pages=[]))
                path = (self.run / predecessor['baseline_path'] if damage == 'candidate' else
                        pipeline.job_path(self.run, predecessor) / 'packet.json')
                before = path.read_bytes()
                try:
                    if damage in ('candidate', 'packet'):
                        path.write_bytes(before + b' ')
                    extras = {key: predecessor[key] for key in
                              ('regions', 'baseline_path', 'corrections_path', 'candidate_record_path',
                               'ru_bindings_path', 'ru_bindings_sha256') if key in predecessor}
                    with self.assertRaises(ValueError):
                        en_queue.new_job(self.run, state, 'en_recheck', [1],
                            dict(context_pages=predecessor['context_pages'], job_context=predecessor['job_context']),
                            predecessor['translator_id'], predecessor=predecessor['id'], **extras)
                    self.assertEqual(state['pages']['1']['job_id'], predecessor['id'])
                    self.assertFalse((self.directory(1) / 'en.json').exists())
                finally:
                    path.write_bytes(before)

    def test_stale_rereview_retry_and_dispatch_preserve_explicit_scope(self):
        for retry in (False, True):
            with self.subTest(retry=retry):
                fixture = EnPipelineTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                fixture.pending(1)
                fixture.add(2)
                pipeline.init(fixture.args())
                fixture.queue()
                regions = fixture.root / 'rereview-regions.json'
                atomic_json(regions, {'kind': 'native-en-region-scope', 'schema_version': 1, 'pages': {'1': [
                    {'id': 'explicit-page', 'bbox': [0, 0, 100, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]}})
                pipeline.rereview(fixture.args(pages='1', context_pages='2', stage='en',
                    reason='Explicit context and regions', en_regions=regions))
                fixture.dispatch(agents=0)
                state = fixture.state()
                old = next(j for j in state['jobs'] if j['state'] == 'ready')
                old['job_context']['section'] = 'Explicit review context'
                atomic_json(fixture.run / 'pipeline/state.json', state)
                historical = load_json(pipeline.job_path(fixture.run, old) / 'packet.json')
                if retry:
                    first, = fixture.dispatch()
                    fixture.attach(first)
                    pipeline.fail(fixture.selected(first, worker_stopped=True, reason='Stopped'))
                context = fixture.directory(2) / 'en.json'
                context.write_bytes(context.read_bytes() + b' ')
                if retry:
                    pipeline.retry(fixture.selected(first, worker_stopped=True, reason='Changed context'))
                replacement, = fixture.dispatch()
                current = next(j for j in fixture.state()['jobs'] if j['id'] == replacement['job'])
                view = fixture.view(replacement)
                self.assertEqual(current['context_pages'], [2])
                self.assertEqual(current['job_context'], old['job_context'])
                self.assertEqual(view['regions'], historical['regions'])
                self.assertEqual(view['scope']['source_to_native'], ['explicit-page'])
                self.assertNotEqual(view['header']['revision_id'], historical['header']['revision_id'])
                self.assertIsNone(view['continuation'])
                self.assertIsNone(view['candidate'])
                self.assertEqual(load_json(pipeline.job_path(fixture.run, old) / 'packet.json'), historical)

    def test_stale_prepare_and_recheck_preserve_original_ru_bindings_until_archive(self):
        for stale_stage in ('en_prepare', 'en_recheck'):
            with self.subTest(stale_stage=stale_stage):
                fixture = EnPipelineTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                fixture.add(1)
                fixture.direct(1)
                fixture.add(2)
                fixture.manifest = load_json(fixture.run / 'manifest.json')
                fixture.manifest['pages']['1'].update(translation_review='verified', translation_status='verified',
                    translator_id='original-translator', reviewer_id='original-reviewer',
                    reviewed_ru_sha256=sha256(fixture.directory(1) / 'ru.json'))
                fixture.save()
                original_binding = fixture.entry()
                original_ru = {name: (fixture.directory(1) / name).read_bytes()
                               for name in ('ru.json', 'translation.json', 'coverage.json')}
                pipeline.init(fixture.args())
                fixture.queue(context='2')
                pipeline.rereview(fixture.args(pages='1', context_pages='2', stage='en',
                    reason='Source correction required', en_regions=None))
                first, = fixture.dispatch()
                finding = fixture.finding(first)
                fixture.write_review(first, findings=[finding])
                fixture.accept(first)
                if stale_stage == 'en_recheck':
                    preparer, = fixture.dispatch()
                    fixture.write_candidate(preparer, finding)
                    fixture.accept(preparer)
                old = next(j for j in fixture.state()['jobs'] if j['state'] == 'ready')
                self.assertEqual(old['kind'], stale_stage)
                before_image = old['ru_bindings_path']
                before_hash = old['ru_bindings_sha256']
                context = fixture.directory(2) / 'en.json'
                context.write_bytes(context.read_bytes() + b' ')
                fixture.manifest = load_json(fixture.run / 'manifest.json')
                fixture.manifest['pages']['2']['reviewed_en_sha256'] = sha256(context)
                fixture.save()
                fresh, = fixture.dispatch()
                replacement = next(j for j in fixture.state()['jobs'] if j['id'] == fresh['job'])
                self.assertEqual(replacement['ru_bindings_path'], before_image)
                self.assertEqual(replacement['ru_bindings_sha256'], before_hash)
                self.assertEqual(fixture.view(fresh)['header']['stage'], 'en_review')
                self.assertIsNone(fixture.view(fresh)['candidate'])
                preparer, finding = fixture.prepare(fresh)
                expected = fixture.write_candidate(preparer, finding)
                fixture.accept(preparer)
                checker, = fixture.dispatch()
                fixture.write_review(checker, worker='fresh-independent-checker')
                fixture.accept(checker)
                history, = (fixture.directory(1) / 'translation-history').glob('en-*')
                self.assertEqual(load_json(history / 'bindings.json'), original_binding)
                self.assertEqual({name: (history / name).read_bytes() for name in original_ru}, original_ru)
                self.assertEqual((fixture.directory(1) / 'en.json').read_bytes(), expected)

    def test_partial_open_finding_revocation_keeps_supplement_and_exact_remainder(self):
        assignment, binding, original_ru = self.approved_rereview()
        view = self.view(assignment)
        finding = self.finding(assignment)
        coverage = deepcopy(view['required_coverage'])
        coverage['source_to_native'] = []
        self.write_review(assignment, coverage=coverage, findings=[finding])
        receipt = self.accept(assignment)
        self.assertEqual(receipt['outcome'], 'incomplete')
        revoked = self.entry()
        self.assertNotEqual(revoked, binding)
        successor, = self.dispatch()
        supplement = self.view(successor)
        self.assertEqual(successor['kind'], 'en_review')
        self.assertEqual(supplement['snapshot']['entries']['1'], revoked)
        self.assertEqual(supplement['header']['revision_id'], view['header']['revision_id'])
        self.assertEqual(supplement['required_coverage'], dict.fromkeys(coverage, []) |
                         {'source_to_native': view['scope']['source_to_native']})
        self.assertIsNotNone(supplement['continuation'])
        self.write_review(successor)
        accepted = self.accept(successor)
        self.assertEqual(accepted['outcome'], 'extraction_errors')
        canonical = load_json(Path(successor['reply_path']).with_name('en-report.json'))
        self.assertEqual(canonical['findings'], [finding])
        preparer, = self.dispatch()
        self.assertEqual(preparer['kind'], 'en_prepare')
        self.assertEqual(preparer['findings'], [finding])
        self.assertEqual({name: (self.directory(1) / name).read_bytes() for name in original_ru}, original_ru)

    def test_explicit_rereview_preserves_unadmitted_ru_before_image_until_archive(self):
        for stage in ('en_prepare', 'en_recheck'):
            for stopped in (False, True):
                with self.subTest(stage=stage, stopped=stopped):
                    fixture = EnPipelineTests()
                    fixture.setUp()
                    self.addCleanup(fixture.doCleanups)
                    initial, binding, original_ru = fixture.approved_rereview()
                    finding = fixture.finding(initial)
                    fixture.write_review(initial, findings=[finding])
                    fixture.accept(initial)
                    if stage == 'en_recheck':
                        preparer, = fixture.dispatch()
                        fixture.write_candidate(preparer, finding)
                        fixture.accept(preparer)
                    previous = next(j for j in fixture.state()['jobs'] if j['state'] == 'ready')
                    self.assertEqual(previous['kind'], stage)
                    if stopped:
                        active, = fixture.dispatch()
                        fixture.attach(active, 'stopped-worker')
                        pipeline.fail(fixture.selected(active, worker_stopped=True, reason='Stopped for new scope'))
                    regions = fixture.root / 'replacement-regions.json'
                    atomic_json(regions, {'kind': 'native-en-region-scope', 'schema_version': 1, 'pages': {'1': [
                        {'id': 'new-page', 'bbox': [0, 0, 100, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'}]}})
                    pipeline.rereview(fixture.args(pages='1', context_pages=None, stage='en',
                        reason='Explicit new scope', en_regions=regions))
                    fresh, = fixture.dispatch()
                    replacement = next(j for j in fixture.state()['jobs'] if j['id'] == fresh['job'])
                    self.assertEqual(replacement['ru_bindings_path'], previous['ru_bindings_path'])
                    self.assertEqual(replacement['ru_bindings_sha256'], previous['ru_bindings_sha256'])
                    self.assertEqual(fixture.view(fresh)['scope']['source_to_native'], ['new-page'])
                    checker, expected = fixture.recheck(fresh)
                    fixture.write_review(checker, worker='replacement-independent')
                    fixture.accept(checker)
                    history, = (fixture.directory(1) / 'translation-history').glob('en-*')
                    self.assertEqual(load_json(history / 'bindings.json'), binding)
                    self.assertEqual({name: (history / name).read_bytes() for name in original_ru}, original_ru)
                    self.assertEqual((fixture.directory(1) / 'en.json').read_bytes(), expected)

    def test_explicit_rereview_rejects_changed_ru_before_image_and_live_lineage(self):
        assignment, _, _ = self.approved_rereview()
        preparer, _ = self.prepare(assignment)
        self.attach(preparer, 'live-preparer')
        args = self.args(pages='1', context_pages=None, stage='en', reason='Replacement', en_regions=None)
        before_state = (self.run / 'pipeline/state.json').read_bytes()
        with self.assertRaises(ValueError):
            pipeline.rereview(args)
        self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before_state)
        pipeline.fail(self.selected(preparer, worker_stopped=True, reason='Stopped'))
        previous = next(j for j in self.state()['jobs'] if j['id'] == preparer['job'])
        for path in (self.run / previous['ru_bindings_path'], self.directory(1) / 'ru.json'):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                before_state = (self.run / 'pipeline/state.json').read_bytes()
                path.write_bytes(original + b' ')
                try:
                    with self.assertRaises(ValueError):
                        pipeline.rereview(args)
                    self.assertEqual((self.run / 'pipeline/state.json').read_bytes(), before_state)
                    self.assertEqual(self.state()['pages']['1']['job_id'], previous['id'])
                finally:
                    path.write_bytes(original)

    def test_rereview_after_admission_archives_new_ru_bindings_not_old_lineage(self):
        assignment, old_binding, _ = self.approved_rereview()
        self.write_review(assignment)
        self.accept(assignment)
        ru = self.directory(1) / 'ru.json'
        ru.write_bytes(ru.read_bytes() + b'\n')
        self.manifest = load_json(self.run / 'manifest.json')
        self.manifest['pages']['1'].update(translation_review='verified', translation_status='verified',
            reviewer_id='subsequent-reviewer', reviewed_ru_sha256=sha256(ru))
        self.save()
        binding = self.entry()
        original_ru = {name: (self.directory(1) / name).read_bytes()
                       for name in ('ru.json', 'translation.json', 'coverage.json')}
        self.assertNotEqual(binding, old_binding)
        pipeline.rereview(self.args(pages='1', context_pages=None, stage='en',
                                   reason='Later independent review', en_regions=None))
        fresh, = self.dispatch()
        replacement = next(j for j in self.state()['jobs'] if j['id'] == fresh['job'])
        self.assertNotIn('ru_bindings_path', replacement)
        checker, _ = self.recheck(fresh)
        self.write_review(checker, worker='later-independent')
        self.accept(checker)
        history, = (self.directory(1) / 'translation-history').glob('en-*')
        self.assertEqual(load_json(history / 'bindings.json'), binding)
        self.assertEqual({name: (history / name).read_bytes() for name in original_ru}, original_ru)
