"""Small offline replays with generated synthetic evidence; no OCR or services."""
from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import benchmark_manual_pipeline as benchmark
from scripts import manual_en as en
from scripts import manual_packet
from scripts import manual_pipeline as pipeline
from scripts.docling_manual import atomic_json
from tests.test_manual_packet import PacketFixture


class BenchmarkTests(PacketFixture, unittest.TestCase):
    def code_roots(self):
        roots = [self.root / name for name in ('baseline', 'changed')]
        for root in roots:
            shutil.copytree(benchmark.ROOT / 'scripts', root / 'scripts',
                            ignore=shutil.ignore_patterns('__pycache__'))
            for name in ('translate.md', 'glossary.md'):
                shutil.copyfile(benchmark.ROOT / name, root / name)
        return roots

    def history(self, *, supplemental=False, shared_image=False):
        for page in (1, 2):
            self.add(page, reason='Unreadable tolerance')
        if shared_image:
            shared = self.directory(2) / 'shared image.png'
            shutil.copyfile(shared.with_name('source.png'), shared)
            self.documents[1]['pages']['1']['image']['uri'] = '../page-0002/shared%20image.png'
            native = self.directory(1) / 'en.json'
            atomic_json(native, self.documents[1])
            self.manifest['pages']['1']['reviewed_en_sha256'] = benchmark.sha(native)
            self.save()
        for page in (1, 2):
            if supplemental:
                self.supplemental_en_history(page)
            self.direct(page)
        self.manifest = benchmark.read(self.run / 'manifest.json')
        for page in (1, 2):
            self.manifest['pages'][str(page)]['translator_id'] = 'synthetic-translator'
        self.save()
        pipeline.init(SimpleNamespace(run=self.run))
        context = dict(model='Synthetic 42', edition='2026', market='Test', section='Engine')
        for page in (1, 2):
            pipeline.enqueue(SimpleNamespace(run=self.run, pages=str(page), context_pages=None, **context))
        assignments = pipeline.dispatch(SimpleNamespace(run=self.run, owner='fixture', api_slots=0,
                                                         agent_slots=2))['assignments']
        self.assertEqual([a['pages'] for a in assignments], [[1], [2]])
        for assignment in assignments:
            page, = assignment['pages']
            selected = dict(run=self.run, job=assignment['job'], attempt=assignment['attempt'])
            pipeline.attach(SimpleNamespace(**selected, worker_id=f'fixture-{page}', actor_id=pipeline.REVIEWER))
            view = benchmark.read(Path(assignment['packet_path']))
            finding = dict(id='source', field=1, severity='major', status='source_blocked',
                           explanation='Unreadable tolerance', resolution=None)
            atomic_json(Path(assignment['reply_path']), self.reply(view, {page: self.review_reply(page, [finding])}))
            self.assertEqual(pipeline.accept(SimpleNamespace(**selected))['phase'], 'source_blocked')
        return context

    def supplemental_en_history(self, page):
        directory = self.run / 'en-history' / f'page-{page:04d}'
        directory.mkdir(parents=True)
        base = None
        path = None
        for number in range(1, 4):
            view = en.build_packet(self.run, page, 'en_review',
                                   directory=directory / f'packet-{number}', base_report_path=path)
            coverage = copy.deepcopy(view['required_coverage'])
            if number < 3:
                coverage['source_to_native'] = []
            if number == 1:
                coverage['checked_objects'] = []
            findings = []
            if number == 1:
                findings.append(dict(
                    id='source', target=dict(kind='field', pointer='/texts/0/text'),
                    category='source_error', severity='major', status='open',
                    explanation='Unreadable tolerance', evidence_ids=[next(iter(view['evidence']))],
                    recheck='Original checked', resolution=None))
            header = view['header']
            reply = dict(
                kind='native-en-review', schema_version=1, job='synthetic-en', attempt=number,
                stage=header['stage'], packet_id=header['packet_id'], revision_id=header['revision_id'],
                page_no=page, mode='supplement' if base else 'full',
                base_report_sha256=view['continuation']['sha256'] if base else None,
                coverage=coverage, findings=findings, material_requests=[])
            base = en.validate_report(reply, view, job='synthetic-en', attempt=number,
                                      worker_id='synthetic-en-reviewer', base=base)
            path = directory / f'report-{number}.json'
            atomic_json(path, base)
        self.assertEqual(base['outcome'], 'source_blocked')
        self.assertEqual(len(base['chain']), 2)
        entry = self.manifest['pages'][str(page)]
        entry.update(extraction_review_schema=1, extraction_review_path=path.relative_to(self.run).as_posix(),
                     extraction_review_sha256=benchmark.sha(path), extraction_critical_open=0,
                     extraction_major_open=1, extraction_review='blocked',
                     reviewed_en_sha256=benchmark.sha(self.directory(page) / 'en.json'),
                     review_report_sha256=benchmark.sha(self.directory(page) / 'review.md'),
                     source_blocked_pointers={'/texts/0/text': 'Unreadable tolerance'})
        self.save()

    def test_supplemental_en_chain_replay_and_stale_hash_refusal(self):
        self.history(supplemental=True)
        baseline, changed = self.code_roots()
        before = {path: benchmark.sha(path) for path in self.run.rglob('*') if path.is_file()}
        pdf_hash = benchmark.sha(self.source)
        output = self.root / 'supplemental-measurements'
        with patch.object(benchmark, 'ROOT', changed), redirect_stdout(io.StringIO()):
            benchmark.execute(SimpleNamespace(run=self.run, baseline_root=baseline, output=output,
                                               pages='1,2', repeats=1))
        report = benchmark.read(output / 'measurements.json')
        self.assertTrue(report['equivalence']['planning'])
        self.assertTrue(report['equivalence']['advance'])
        self.assertTrue(report['equivalence']['negative'])
        self.assertEqual(report['equivalence']['reference']['advance']['phases'],
                         {'1': 'source_blocked', '2': 'source_blocked'})
        entry = benchmark.read(self.run / 'manifest.json')['pages']['1']
        canonical = benchmark.read(self.run / entry['extraction_review_path'])
        for item in canonical['chain']:
            self.assertEqual(report['input_sha256_before_after'][str(self.run / item['path'])], item['sha256'])
        self.assertEqual(before, {path: benchmark.sha(path) for path in self.run.rglob('*') if path.is_file()})
        self.assertEqual(benchmark.sha(self.source), pdf_hash)
        self.assertFalse((baseline / 'source.pdf').exists())
        self.assertFalse((changed / 'source.pdf').exists())
        for item in canonical['chain']:
            path = self.run / item['path']
            original = path.read_bytes()
            try:
                path.write_bytes(original + b'\n')
                with self.assertRaisesRegex(ValueError, 'Input hash differs'):
                    benchmark.fixture(self.run, ['1', '2'])
            finally:
                path.write_bytes(original)

    def test_adjacent_singletons_replay_with_same_section_and_relative_original(self):
        context = self.history(shared_image=True)
        baseline, changed = self.code_roots()
        original = changed / 'source.pdf'
        self.source.rename(original)
        manifest = benchmark.read(self.run / 'manifest.json')
        manifest['source'] = 'source.pdf'
        atomic_json(self.run / 'manifest.json', manifest)
        before = {path: benchmark.sha(path) for path in self.run.rglob('*') if path.is_file()}
        pdf_hash = benchmark.sha(original)
        output = self.root / 'measurements'
        with patch.object(benchmark, 'ROOT', changed), redirect_stdout(io.StringIO()):
            benchmark.execute(SimpleNamespace(run=self.run, baseline_root=baseline, output=output,
                                               pages='1,2', repeats=1))
        report = benchmark.read(output / 'measurements.json')
        for variant in ('baseline', 'changed'):
            self.assertEqual(report['preflight'][variant]['source_sha256'], pdf_hash)
        reference = report['equivalence']['reference']
        self.assertEqual([job['pages'] for job in reference['planning']['jobs']], [[1], [2]])
        self.assertTrue(all(job['job_context'] == context for job in reference['planning']['jobs']))
        self.assertEqual(reference['advance']['phases'], {'1': 'source_blocked', '2': 'source_blocked'})
        for proof in reference['advance']['proof'].values():
            self.assertEqual(proof['only_reply_edit'], 'packet_id')
            self.assertTrue(proof['same_field_mapping_rules_and_material_bytes'])
            self.assertIn(manifest['translation_rules_snapshot'], proof['rebased_packet_paths'])
        shared = self.directory(2) / 'shared image.png'
        self.assertEqual(report['input_sha256_before_after'][str(shared)], benchmark.sha(shared))
        self.assertTrue(report['equivalence']['negative'])
        self.assertEqual(before, {path: benchmark.sha(path) for path in self.run.rglob('*') if path.is_file()})
        self.assertEqual(benchmark.sha(original), pdf_hash)
        self.assertFalse((baseline / 'source.pdf').exists())
        self.assertEqual(list(output.iterdir()), [output / 'measurements.json'])

    def test_external_image_references_cannot_escape_or_follow_symlinks(self):
        self.history()
        link = self.directory(2) / 'alias.png'
        link.symlink_to(link.with_name('source.png'))
        native = self.directory(1) / 'en.json'
        for uri, diagnostic in (('../../../source.pdf', 'Path escapes RUN'),
                                ('../page-0002/alias.png', 'Symlink is not immutable evidence')):
            with self.subTest(uri=uri):
                self.documents[1]['pages']['1']['image']['uri'] = uri
                atomic_json(native, self.documents[1])
                with self.assertRaisesRegex(ValueError, diagnostic):
                    benchmark.fixture(self.run, ['1'])

    def test_legacy_review_context_is_rejected_before_replay(self):
        legacy = 'compact-review-v2'
        with patch.object(pipeline, 'CURRENT_FORMAT', legacy), patch.object(manual_packet, 'CURRENT_FORMAT', legacy):
            self.history()
        baseline, changed = self.code_roots()
        output = self.root / 'measurements'
        args = SimpleNamespace(run=self.run, baseline_root=baseline, output=output, pages='1', repeats=1)
        with patch.object(benchmark, 'ROOT', changed), self.assertRaises(ValueError) as rejected:
            benchmark.execute(args)
        error = str(rejected.exception)
        self.assertTrue(error.startswith('baseline preflight:'), error)
        self.assertIn(f"Page 1: unsupported saved review context format {legacy!r}; "
                      f"baseline plans {manual_packet.CURRENT_FORMAT!r}", error)
        self.assertEqual(list(output.iterdir()), [])

    def test_both_code_roots_preflight_absolute_original_without_pdf_copy(self):
        self.save()
        baseline, changed = self.code_roots()
        config = self.root / 'config.json'
        benchmark.write(config, dict(source_root=str(changed), pdf=str(self.source), jobs={}))
        before = benchmark.sha(self.source)
        for code in (baseline, changed):
            with self.subTest(code=code.name):
                result = subprocess.run([sys.executable, '-I', '-B', benchmark.__file__, '_worker',
                                         str(code), str(config), 'preflight', str(self.run)],
                                        capture_output=True, text=True, timeout=30, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['source_sha256'], before)
                self.assertFalse((code / 'source.pdf').exists())
        self.assertEqual(benchmark.sha(self.source), before)


if __name__ == '__main__':
    unittest.main()
