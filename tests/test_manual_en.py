"""Offline EN contract and fresh-evidence boundary tests."""
import copy
import json
import unittest

from scripts import manual_en as en
from scripts.docling_manual import atomic_json, sha256
from tests.test_manual_packet import PacketFixture


class EnContractsTests(PacketFixture, unittest.TestCase):
    def packet(self, **kw):
        self.serial = getattr(self, 'serial', 0) + 1
        return en.build_packet(self.run, 1, kw.pop('stage', 'en_review'),
                               directory=self.run / 'jobs' / str(self.serial), **kw)

    def reply(self, view, **kw):
        h = view['header']
        return {'kind': 'native-en-review', 'schema_version': 1, 'job': 'j', 'attempt': 1,
                'stage': h['stage'], 'packet_id': h['packet_id'], 'revision_id': h['revision_id'],
                'page_no': 1, 'mode': 'supplement' if view['continuation'] else 'full',
                'base_report_sha256': view['continuation']['sha256'] if view['continuation'] else None,
                'coverage': copy.deepcopy(view['required_coverage']), 'findings': [], 'material_requests': [], **kw}

    def validate(self, view, reply=None, **kw):
        return en.validate_report(reply or self.reply(view), view, job='j', attempt=1, worker_id=kw.pop('worker_id', 'verifier'), **kw)

    def finding(self, view, *, kind='field', category='source_error'):
        pointer = {'field': view['scope']['native_to_source'][0], 'region': 'page',
                   'object': view['scope']['checked_objects'][0]}[kind]
        return {'id': 'f1', 'target': {'kind': kind, 'pointer': pointer}, 'category': category,
                'severity': 'major', 'status': 'open', 'explanation': 'Synthetic original ambiguity',
                'evidence_ids': [next(iter(view['evidence']))], 'recheck': 'Original checked', 'resolution': None}

    def bind(self, report):
        path = self.run / 'canonical.json'
        atomic_json(path, report)
        entry = self.manifest['pages']['1']
        blockers = [f for f in report['findings'] if f['status'] == 'open']
        entry.update(extraction_review_schema=1, extraction_review_path='canonical.json',
                     extraction_review_sha256=sha256(path), extraction_critical_open=0,
                     extraction_major_open=sum(f['severity'] == 'major' for f in blockers),
                     extraction_review='blocked' if blockers else 'verified',
                     reviewed_en_sha256=sha256(self.directory(1) / 'en.json'),
                     review_report_sha256=sha256(self.directory(1) / 'review.md'),
                     source_blocked_pointers={f['target']['pointer']: f['explanation'] for f in blockers
                                              if f['target']['kind'] == 'field'})
        self.save()
        return entry

    def test_complete_native_inventory_does_not_cover_source_omission(self):
        self.add(1)
        view = self.packet()
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        report = self.validate(view, reply)
        self.assertEqual(report['outcome'], 'incomplete')
        entry = self.bind(report)
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))
        self.assertEqual(view['scope']['native_to_source'], list(view['inventory']))
        self.assertEqual(len(view['scope']['checked_images']), len(view['images']['occurrences']))

    def test_full_clean_review_readonly_and_stale_corrections(self):
        self.add(1)
        view = self.packet()
        report = self.validate(view)
        self.assertEqual(report['outcome'], 'verified')
        entry = self.bind(report)
        before = {p.relative_to(self.run): p.read_bytes() for p in self.run.rglob('*') if p.is_file()}
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])
        after = {p.relative_to(self.run): p.read_bytes() for p in self.run.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        (self.directory(1) / 'corrections.md').write_text('external change')
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))

    def test_binding_absence_only_fallback(self):
        self.add(1)
        entry = self.manifest['pages']['1']
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])
        for field in en.BINDINGS:
            with self.subTest(field=field):
                self.assertTrue(en.review_errors(self.run, self.manifest, dict(entry, **{field: None})))

    def test_strict_envelope_and_coverage(self):
        self.add(1)
        view = self.packet()
        for change in ({'kind': 'native-en-candidate'}, {'schema_version': True}, {'attempt': True},
                       {'page_no': True}, {'stage': 'en_recheck'}, {'revision_id': 'wrong'},
                       {'packet_id': 'wrong'}, {'extra': 1}, {'mode': 'supplement'},
                       {'base_report_sha256': 'wrong'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(view, self.reply(view, **change))
        for key in en.COVERAGE:
            reply = self.reply(view)
            if reply['coverage'][key]:
                reply['coverage'][key].append(reply['coverage'][key][0])
                with self.assertRaises(ValueError):
                    self.validate(view, reply)
            reply = self.reply(view)
            reply['coverage'][key] = ['unknown']
            with self.assertRaises(ValueError):
                self.validate(view, reply)

    def test_supplement_exact_remainder_preserves_findings_and_chain(self):
        self.add(1)
        view = self.packet()
        finding = self.finding(view)
        reply = self.reply(view, findings=[finding])
        reply['coverage']['source_to_native'] = []
        base = self.validate(view, reply)
        path = self.run / 'base.json'
        atomic_json(path, base)
        continuation = self.packet(base_report_path=path)
        self.assertEqual(continuation['header']['revision_id'], view['header']['revision_id'])
        self.assertEqual(continuation['required_coverage']['source_to_native'], ['page'])
        report = self.validate(continuation, base=base)
        self.assertEqual(report['findings'], [finding])
        self.assertEqual(report['outcome'], 'source_blocked')
        entry = self.bind(report)
        self.assertEqual(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True), [])
        duplicate = self.reply(continuation, findings=[finding])
        with self.assertRaises(ValueError):
            self.validate(continuation, duplicate, base=base)
        overlap = self.reply(continuation)
        overlap['coverage']['native_to_source'] = view['scope']['native_to_source']
        with self.assertRaises(ValueError):
            self.validate(continuation, overlap, base=base)
        atomic_json(path, dict(base, worker_id='tampered'))
        self.assertTrue(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True))

    def test_changed_native_rejects_old_coverage(self):
        self.add(1)
        view = self.packet()
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        path = self.run / 'base.json'
        atomic_json(path, self.validate(view, reply))
        payload = copy.deepcopy(self.documents[1])
        payload['texts'][0]['text'] += ' changed'
        atomic_json(self.directory(1) / 'en.json', payload)
        with self.assertRaises(ValueError):
            self.packet(base_report_path=path)

    def test_source_regions_exact_tiling_and_frame(self):
        valid = [{'id': 'a', 'bbox': [0, 0, 50, 100], 'units': 'pdf_points', 'origin': 'TOPLEFT'},
                 {'id': 'b', 'bbox': [50, 0, 100, 100], 'units': 'pdf_points', 'origin': 'BOTTOMLEFT'}]
        self.assertEqual(len(en.source_regions(valid, 100, 100)), 2)
        for regions in (valid[:1], valid + valid[:1], [dict(valid[0], bbox=[0, 0, 101, 100])],
                        [dict(valid[0], bbox=[0, 0, float('nan'), 100])], [dict(valid[0], origin='unknown')],
                        [dict(valid[0], bbox=[False, 0, 100, 100])]):
            with self.subTest(regions=regions), self.assertRaises(ValueError):
                en.source_regions(regions, 100, 100)

    def test_source_only_blocker_cannot_pass_ru(self):
        self.add(1)
        view = self.packet()
        report = self.validate(view, self.reply(view, findings=[self.finding(view, kind='region')]))
        entry = self.bind(report)
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))
        self.assertTrue(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True))

    def test_pointer_blocker_is_not_strict_verified(self):
        self.add(1)
        view = self.packet()
        report = self.validate(view, self.reply(view, findings=[self.finding(view)]))
        entry = self.bind(report)
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))
        self.assertEqual(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True), [])
        entry['source_blocked_pointers'] = {}
        self.assertTrue(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True))

    def test_structural_findings_force_prepare(self):
        self.add(1)
        payload = copy.deepcopy(self.documents[1])
        payload['texts'][0]['prov'] = []
        atomic_json(self.directory(1) / 'en.json', payload)
        view = self.packet()
        self.assertTrue(view['diagnostics']['findings'])
        self.assertEqual(self.validate(view)['outcome'], 'extraction_errors')

    def test_staged_raw_baseline_without_production_write(self):
        self.add(1)
        production = self.directory(1) / 'en.json'
        production.unlink()
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        before = raw.read_bytes()
        view = self.packet()
        self.assertFalse(production.exists())
        self.assertEqual(raw.read_bytes(), before)
        self.assertEqual(view['header']['production_en_sha256'], None)
        self.assertTrue((self.run / view['header']['native_path']).is_file())
        self.assertEqual(view['diagnostics']['errors'], [])

    def test_snapshot_stale_context_native_and_manifest(self):
        self.add(1)
        self.add(2)
        view = self.packet(context_pages=[2])
        en.check_snapshot(self.run, view['snapshot'])
        context = self.directory(2) / 'corrections.md'
        context.write_text('Changed context')
        with self.assertRaisesRegex(ValueError, 'Stale input'):
            en.check_snapshot(self.run, view['snapshot'])
        allowed = {context.relative_to(self.run).as_posix(): [sha256(context)]}
        en.check_snapshot(self.run, view['snapshot'], allowed_files=allowed)
        self.manifest['pages']['1']['extraction_review'] = 'pending'
        self.save()
        with self.assertRaisesRegex(ValueError, 'Stale page'):
            en.check_snapshot(self.run, view['snapshot'], allowed_files=allowed)
        en.check_snapshot(self.run, view['snapshot'], allowed_files=allowed,
                          allowed_entries={'1': [self.manifest['pages']['1']]})
        context.write_text('Unauthorized third version')
        with self.assertRaisesRegex(ValueError, 'Stale input'):
            en.check_snapshot(self.run, view['snapshot'], allowed_files=allowed,
                              allowed_entries={'1': [self.manifest['pages']['1']]})

    def test_context_ru_progress_preserves_snapshot_revision_and_admitted_review(self):
        self.add(1)
        self.add(2)
        view = self.packet(context_pages=[2])
        report = self.validate(view)
        entry = self.bind(report)
        self.manifest['pages']['2'].update(translation_status='translated', translation_review='verified',
                                           translation_review_path='context-ru-review.json',
                                           translation_review_sha256='1' * 64, major_open=0)
        self.save()
        en.check_snapshot(self.run, view['snapshot'], context_pages=[2], allowed_entries={'1': [entry]})
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])
        current = self.packet(context_pages=[2])
        self.assertEqual(view['header']['revision_id'], current['header']['revision_id'])
        self.manifest['pages']['2']['source_parse_status'] = 'failed'
        self.save()
        with self.assertRaisesRegex(ValueError, 'Stale page'):
            en.check_snapshot(self.run, view['snapshot'], context_pages=[2], allowed_entries={'1': [entry]})
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))

    def test_legacy_context_revision_remains_readable_and_continuable(self):
        self.add(1)
        self.add(2)
        view = self.packet(context_pages=[2])
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        report = self.validate(view, reply)
        report['header']['revision_id'] = en._hash(en._revision(
            report['header'], report['snapshot'], report['scope'], report['regions'], report['materials'],
            legacy_context=True))
        en._check_canonical(report)
        path = self.run / 'legacy-base.json'
        atomic_json(path, report)
        self.manifest['pages']['2']['translation_status'] = 'translated'
        self.save()
        continuation = self.packet(context_pages=[2], base_report_path=path)
        self.assertEqual(continuation['header']['revision_id'], report['header']['revision_id'])
        final = self.validate(continuation, base=report)
        entry = self.bind(final)
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])

    def test_supplement_keeps_current_target_and_historical_legacy_context(self):
        self.add(1)
        self.add(2)
        view = self.packet(context_pages=[2])
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        finding = self.finding(view, category='extraction_error')
        reply['findings'] = [finding]
        original = self.validate(view, reply)
        self.manifest['pages']['1'].update(extraction_review='pending', translation_review='pending')
        self.manifest['pages']['1'].pop('reviewed_en_sha256', None)
        self.manifest['pages']['2']['translation_status'] = 'translated'
        self.save()
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                report = copy.deepcopy(original)
                if legacy:
                    report['header']['revision_id'] = en._hash(en._revision(
                        report['header'], report['snapshot'], report['scope'], report['regions'],
                        report['materials'], legacy_context=True))
                path = self.run / ('legacy-partial.json' if legacy else 'partial.json')
                atomic_json(path, report)
                supplement = self.packet(context_pages=[2], base_report_path=path)
                self.assertEqual(supplement['snapshot']['entries']['1'], self.manifest['pages']['1'])
                self.assertEqual(supplement['snapshot']['entries']['2'], report['snapshot']['entries']['2'])
                self.assertEqual(supplement['header']['revision_id'], report['header']['revision_id'])
                en.check_snapshot(self.run, supplement['snapshot'], context_pages=[2])
                complete = self.validate(supplement, base=report)
                self.assertEqual(complete['outcome'], 'extraction_errors')
                self.assertEqual(complete['findings'], [finding])

    def test_context_native_raw_and_resource_mutations_invalidate_review(self):
        from PIL import Image
        self.add(1)
        self.add(2)
        native = self.directory(2) / 'en.json'
        payload = json.loads(native.read_text())
        payload['pages']['2']['image']['uri'] = 'external.png'
        asset = native.with_name('external.png')
        Image.new('RGB', (100, 100), 'white').save(asset)
        atomic_json(native, payload)
        view = self.packet(context_pages=[2])
        entry = self.bind(self.validate(view))
        for path in (native, asset, self.directory(2) / 'raw/attempt-0001/conversion.log'):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b'changed')
                self.assertTrue(en.review_errors(self.run, self.manifest, entry))
                with self.assertRaisesRegex(ValueError, 'Stale input'):
                    en.check_snapshot(self.run, view['snapshot'], context_pages=[2], allowed_entries={'1': [entry]})
                path.write_bytes(original)

    def test_context_raw_corruption_or_deletion_is_not_rehashed_into_packet(self):
        self.add(1)
        self.add(2)
        raw = self.directory(2) / 'raw/attempt-0001/conversion.log'
        original = raw.read_bytes()
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    raw.unlink()
                else:
                    raw.write_bytes(b'changed context raw')
                with self.assertRaisesRegex(ValueError, 'Invalid context raw'):
                    self.packet(context_pages=[2])
                raw.write_bytes(original)

    def test_context_invalid_native_schema_and_recorded_evidence_are_rejected(self):
        self.add(1)
        self.add(2)
        context = self.manifest['pages']['2']
        for name, change in (
                ('document.json', lambda payload: payload.update(schema_name='invalid-native')),
                ('result.json', lambda payload: payload.update(checks={'errors': ['Synthetic structural error']})),
                ('result.json', lambda payload: payload.update(source_sha256='0' * 64))):
            with self.subTest(name=name, change=change):
                path = self.directory(2) / 'raw/attempt-0001' / name
                original = path.read_bytes()
                payload = json.loads(original)
                change(payload)
                atomic_json(path, payload)
                context['files'][path.relative_to(self.run).as_posix()] = sha256(path)
                self.save()
                with self.assertRaises(ValueError):
                    self.packet(context_pages=[2])
                path.write_bytes(original)
                context['files'][path.relative_to(self.run).as_posix()] = sha256(path)
                self.save()

    def test_multihop_supplement_preserves_packet_local_finding_evidence(self):
        self.add(1)
        view = self.packet()
        image_path = next(item['path'] for item in view['images']['occurrences'] if item['path'])
        identity = 'file-' + en._hash(image_path)
        finding = self.finding(view)
        finding['evidence_ids'] = [identity]
        reply = self.reply(view, findings=[finding])
        reply['coverage']['source_to_native'] = []
        base = self.validate(view, reply)
        first_path = self.run / 'first-base.json'
        atomic_json(first_path, base)
        middle = self.packet(base_report_path=first_path)
        self.assertIn(identity, middle['evidence'])
        reply = self.reply(middle)
        reply['coverage']['source_to_native'] = []
        intermediate = self.validate(middle, reply, base=base)
        second_path = self.run / 'second-base.json'
        atomic_json(second_path, intermediate)
        final_view = self.packet(base_report_path=second_path)
        final = self.validate(final_view, base=intermediate)
        self.assertEqual(final['header']['revision_id'], view['header']['revision_id'])
        self.assertEqual(final['findings'][0]['evidence_ids'], [identity])
        self.assertIn(image_path, final['snapshot']['files'])
        entry = self.bind(final)
        self.assertEqual(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True), [])
        (self.run / image_path).write_bytes(b'corrupt predecessor preview')
        self.assertTrue(en.review_errors(self.run, self.manifest, entry, allow_pointer_blocked=True))
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.packet(base_report_path=second_path)

    def test_inherited_context_directory_previews_do_not_change_revision(self):
        self.add(1)
        self.add(2)
        view = en.build_packet(self.run, 1, 'en_review', context_pages=[2],
                               directory=self.directory(2) / 'en-jobs/first')
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        base = self.validate(view, reply)
        path = self.run / 'context-preview-base.json'
        atomic_json(path, base)
        continuation = en.build_packet(self.run, 1, 'en_review', context_pages=[2],
                                       directory=self.directory(2) / 'en-jobs/second', base_report_path=path)
        self.assertEqual(view['header']['revision_id'], continuation['header']['revision_id'])
        final = self.validate(continuation, base=base)
        entry = self.bind(final)
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])

    def test_supplement_conflicting_predecessor_evidence_is_rejected(self):
        self.add(1)
        view = self.packet()
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        base = self.validate(view, reply)
        path = self.run / 'base-conflict.json'
        atomic_json(path, base)
        continuation = self.packet(base_report_path=path)
        conflicting = copy.deepcopy(base)
        identity = next(iter(conflicting['evidence']))
        relative = conflicting['evidence'][identity]['path']
        conflicting['evidence'][identity]['sha256'] = '0' * 64
        conflicting['snapshot']['files'][relative] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Conflicting inherited evidence'):
            self.validate(continuation, base=conflicting)

    def test_preparation_inherits_finding_evidence_without_review_coverage(self):
        self.add(1)
        view = self.packet()
        finding = self.finding(view, category='extraction_error')
        image_path = next(item['path'] for item in view['images']['occurrences'] if item['path'])
        identity = 'file-' + en._hash(image_path)
        finding['evidence_ids'] = [identity]
        report = self.validate(view, self.reply(view, findings=[finding]))
        path = self.run / 'findings.json'
        atomic_json(path, report)
        preparation = self.packet(stage='en_prepare', finding_report_path=path)
        self.assertIsNone(preparation['continuation'])
        self.assertEqual(preparation['required_coverage'], preparation['scope'])
        self.assertEqual(preparation['header']['revision_id'], view['header']['revision_id'])
        self.assertIn(identity, preparation['evidence'])
        self.assertEqual(preparation['snapshot']['files']['findings.json'], sha256(path))
        (self.run / image_path).write_bytes(b'corrupt original preview')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.packet(stage='en_prepare', finding_report_path=path)

    def test_raw_profile_and_source_identity_not_inferred_from_hashes(self):
        self.add(1)
        path = self.directory(1) / 'raw/attempt-0001/result.json'
        for field, value in (('source_sha256', '0' * 64), ('pipeline_options', {'do_ocr': True}), ('profile', 'schematic')):
            with self.subTest(field=field):
                result = json.loads(path.read_text())
                original = copy.deepcopy(result)
                result[field] = value
                atomic_json(path, result)
                self.manifest['pages']['1']['files'][path.relative_to(self.run).as_posix()] = sha256(path)
                self.save()
                with self.assertRaises(ValueError):
                    self.packet()
                atomic_json(path, original)
                self.manifest['pages']['1']['files'][path.relative_to(self.run).as_posix()] = sha256(path)
                self.save()

    def test_candidate_requires_independent_full_recheck(self):
        self.add(1)
        view = self.packet()
        record = {'candidate_sha256': view['header']['native_sha256'], 'preparer_worker_id': 'preparer'}
        path = self.run / 'candidate-record.json'
        atomic_json(path, record)
        recheck = self.packet(stage='en_recheck', baseline_path=self.directory(1) / 'en.json', candidate_record_path=path)
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.validate(recheck, worker_id='preparer')
        self.assertEqual(self.validate(recheck)['outcome'], 'verified')
        self.assertEqual(recheck['required_coverage'], recheck['scope'])

    def test_full_recheck_cannot_drop_findings_or_resolve_source_blockers(self):
        self.add(1)
        original = self.packet()
        extraction = self.finding(original, category='extraction_error')
        source = self.finding(original, category='unreadable')
        source['id'] = 'source-question'
        record = {'candidate_sha256': original['header']['native_sha256'],
                  'preparer_worker_id': 'preparer', 'findings': [extraction, source]}
        path = self.run / 'candidate-record.json'
        atomic_json(path, record)
        view = self.packet(stage='en_recheck', baseline_path=self.directory(1) / 'en.json',
                           candidate_record_path=path)
        with self.assertRaisesRegex(ValueError, 'omitted predecessor'):
            self.validate(view)
        resolved = dict(extraction, status='resolved', recheck='Full source pass confirms correction',
                        resolution='Candidate matches source')
        report = self.validate(view, self.reply(view, findings=[resolved, source]))
        self.assertEqual(report['outcome'], 'source_blocked')
        cleared = dict(source, status='resolved', resolution='Guessed resolved')
        with self.assertRaisesRegex(ValueError, 'source blocker'):
            self.validate(view, self.reply(view, findings=[resolved, cleared]))

    def test_partial_recheck_defers_finding_resolution_until_supplement(self):
        self.add(1)
        original = self.packet()
        finding = self.finding(original, category='extraction_error')
        path = self.run / 'candidate-record.json'
        atomic_json(path, {'candidate_sha256': original['header']['native_sha256'],
                           'preparer_worker_id': 'preparer', 'findings': [finding]})
        view = self.packet(stage='en_recheck', baseline_path=self.directory(1) / 'en.json',
                           candidate_record_path=path)
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        self.assertEqual(self.validate(view, reply)['outcome'], 'incomplete')

    def test_external_image_bytes_change_revision_without_changing_native_json(self):
        from PIL import Image
        self.add(1)
        path = self.directory(1) / 'en.json'
        payload = json.loads(path.read_text())
        payload['pages']['1']['image']['uri'] = 'external.png'
        asset = path.with_name('external.png')
        Image.new('RGB', (100, 100), 'white').save(asset)
        atomic_json(path, payload)
        first = self.packet()
        native_bytes = path.read_bytes()
        Image.new('RGB', (100, 100), 'navy').save(asset)
        second = self.packet()
        self.assertEqual(native_bytes, path.read_bytes())
        self.assertEqual(first['scope'], second['scope'])
        self.assertNotEqual(first['header']['revision_id'], second['header']['revision_id'])

    def test_selected_raw_attempt_is_part_of_revision(self):
        import shutil
        self.add(1)
        first = self.packet()
        entry = self.manifest['pages']['1']
        previous = entry['raw_attempt']
        replacement = previous.replace('attempt-0001', 'attempt-0002')
        shutil.copytree(self.run / previous, self.run / replacement)
        entry['raw_attempt'] = replacement
        entry['files'] = {key.replace(previous + '/', replacement + '/'): value
                          for key, value in entry['files'].items()}
        self.save()
        second = self.packet()
        self.assertEqual(first['header']['raw_sha256'], second['header']['raw_sha256'])
        self.assertNotEqual(first['header']['revision_id'], second['header']['revision_id'])

    def test_raw_relative_uri_rebases_with_byte_proof(self):
        self.add(1)
        raw = self.directory(1) / 'raw/attempt-0001/document.json'
        payload = json.loads(raw.read_text())
        import base64
        image = payload['pages']['1']['image']
        data = base64.b64decode(image['uri'].split(',', 1)[1])
        asset = raw.parent / 'page-image.png'
        asset.write_bytes(data)
        image['uri'] = asset.name
        atomic_json(raw, payload)
        entry = self.manifest['pages']['1']
        for path in (raw, asset):
            entry['files'][path.relative_to(self.run).as_posix()] = sha256(path)
        self.save()
        (self.directory(1) / 'en.json').unlink()
        before = raw.read_bytes()
        view = self.packet()
        baseline = json.loads((self.run / view['header']['native_path']).read_text())
        self.assertEqual(baseline['pages']['1']['image']['uri'], 'raw/attempt-0001/page-image.png')
        self.assertEqual(view['mechanical_changes'][0]['image_sha256'], sha256(asset))
        self.assertEqual(raw.read_bytes(), before)
        self.assertEqual(view['diagnostics']['errors'], [])
        asset.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Stale input'):
            en.check_snapshot(self.run, view['snapshot'])

    def test_profile_changes_invalidate_bound_review_and_snapshot(self):
        self.add(1)
        view = self.packet()
        report = self.validate(view)
        entry = self.bind(report)
        self.manifest['profiles']['standard']['do_ocr'] = True
        self.save()
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))
        with self.assertRaisesRegex(ValueError, 'profile'):
            en.check_snapshot(self.run, view['snapshot'], allowed_entries={'1': [entry]})

    def test_image_omissions_and_bad_binding_counts_never_downgrade(self):
        self.add(1)
        view = self.packet()
        reply = self.reply(view)
        reply['coverage']['checked_images'] = []
        self.assertEqual(self.validate(view, reply)['outcome'], 'incomplete')
        report = self.validate(view)
        entry = self.bind(report)
        for key in ('extraction_critical_open', 'extraction_major_open'):
            modified = dict(entry, **{key: False})
            self.assertTrue(en.review_errors(self.run, self.manifest, modified))
        modified = dict(entry)
        del modified['extraction_review_path']
        self.assertTrue(en.review_errors(self.run, self.manifest, modified))

    def test_material_request_is_not_visual_coverage(self):
        self.add(1)
        view = self.packet()
        request = {'id': 'detail', 'target': {'kind': 'region', 'pointer': 'page'}, 'explanation': 'Need source detail'}
        report = self.validate(view, self.reply(view, material_requests=[request]))
        self.assertEqual(report['outcome'], 'incomplete')
        for target in ({'kind': 'region', 'pointer': 'absent'}, {'kind': [], 'pointer': 'page'}):
            with self.assertRaises(ValueError):
                self.validate(view, self.reply(view, material_requests=[dict(request, target=target)]))

    def test_supplemental_crops_change_packet_not_revision_or_coverage(self):
        from pathlib import Path
        from scripts.manual_crop_geometry import crops
        self.add(1)
        view = self.packet()
        reply = self.reply(view)
        reply['coverage']['source_to_native'] = []
        base = self.validate(view, reply)
        path = self.run / 'base.json'
        atomic_json(path, base)
        request = {'id': 'detail', 'page': 1, 'backend': 'source_raster', 'bbox': [0, 0, 50, 50],
                   'units': 'pdf_points', 'origin': 'TOPLEFT', 'padding_points': 0,
                   'output_rotation': 0, 'resize_scale': 2}
        materials = crops(self.run, [request], self.run / 'crop-cache')['crops']
        baseline = self.run / 'new-staging.json'
        baseline.write_bytes((self.directory(1) / 'en.json').read_bytes())
        continuation = self.packet(base_report_path=path, baseline_path=baseline, materials=materials)
        self.assertEqual(view['header']['revision_id'], continuation['header']['revision_id'])
        self.assertNotEqual(view['header']['packet_id'], continuation['header']['packet_id'])
        self.assertEqual(continuation['required_coverage'], en.remaining(base, view['scope']))
        self.assertEqual(continuation['materials'], materials)
        material = materials[0]
        self.assertEqual(continuation['snapshot']['files'][material['path']], material['sha256'])
        self.assertIn(str(Path(material['path']).with_suffix('.json')), continuation['snapshot']['files'])
        report = self.validate(continuation, base=base)
        entry = self.bind(report)
        self.assertEqual(en.review_errors(self.run, self.manifest, entry), [])
        corrupted = copy.deepcopy(materials)
        corrupted[0]['output_dimensions'] = [materials[0]['output_dimensions'][0] + 1,
                                             materials[0]['output_dimensions'][1]]
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            self.packet(materials=corrupted)
        (self.run / material['path']).write_bytes(b'corrupted crop')
        self.assertTrue(en.review_errors(self.run, self.manifest, entry))
        with self.assertRaisesRegex(ValueError, 'crop'):
            self.packet(materials=materials)

    def test_duplicate_json_and_nonfinite_rejected(self):
        path = self.run / 'bad.json'
        for content in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}'):
            path.write_text(content)
            with self.assertRaises(ValueError):
                en._load(path)


if __name__ == '__main__':
    unittest.main()
