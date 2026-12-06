"""Small offline replays with generated synthetic evidence; no OCR or services."""
from contextlib import redirect_stdout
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

    def history(self):
        for page in (1, 2):
            self.add(page, reason='Unreadable tolerance')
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

    def test_adjacent_singletons_replay_with_same_section_and_relative_original(self):
        context = self.history()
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
        self.assertTrue(report['equivalence']['negative'])
        self.assertEqual(before, {path: benchmark.sha(path) for path in self.run.rglob('*') if path.is_file()})
        self.assertEqual(benchmark.sha(original), pdf_hash)
        self.assertFalse((baseline / 'source.pdf').exists())
        self.assertEqual(list(output.iterdir()), [output / 'measurements.json'])

    def test_both_code_roots_preflight_absolute_original_without_pdf_copy(self):
        self.save()
        baseline, changed = self.code_roots()
        config = self.root / 'config.json'
        benchmark.write(config, dict(source_root=str(changed), pdf=str(self.source)))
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
