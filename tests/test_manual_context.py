"""Source-neutral preflight/resume tests using real PDFs, without OCR/models."""
from __future__ import annotations

import copy
import io
import contextlib
import json
import tempfile
import unittest
from pathlib import Path

import pypdfium2 as pdfium

from scripts import docling_manual as runner
from scripts.manual_context import (
    LEGACY_KIND, LEGACY_PAGE_COUNT, LEGACY_SOURCE_SHA256,
    manifest_page_count, source_identity,
)
from scripts.manual_review import DEFAULT_RULES, save_rules_snapshot


class ManualContextTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.first = self.make_pdf('first.pdf', 2)
        self.second = self.make_pdf('second.pdf', 4)
        self.run = self.root / 'run'

    def make_pdf(self, name, count):
        path = self.root / name
        with pdfium.PdfDocument.new() as pdf:
            for _ in range(count):
                page = pdf.new_page(100, 120)
                page.close()
            pdf.save(path)
        return path

    def prepare(self, *, do_ocr=None):
        result = runner._preflight(self.run, None, False, source=self.second, schematic_pages=[4],
                                   do_ocr=do_ocr)
        self.manifest = result[1]
        self.run.mkdir()
        save_rules_snapshot(self.run, DEFAULT_RULES, self.manifest)
        runner.atomic_json(self.run / 'manifest.json', self.manifest)
        return result

    def snapshot(self):
        return {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob('*') if p.is_file()}

    def test_sources_determine_complete_inventory_and_profiles(self):
        for source, count, scheme in [(self.first, 2, []), (self.second, 4, [2, 4])]:
            with self.subTest(source=source):
                actual, manifest, pending, *_ = runner._preflight(
                    self.run, None, False, source=source, schematic_pages=scheme)
                self.assertEqual(actual, source.resolve())
                self.assertEqual(manifest_page_count(manifest), count)
                self.assertEqual(manifest['target_pages'], list(range(1, count + 1)))
                self.assertEqual(pending, manifest['target_pages'])
                self.assertEqual(manifest['source_sha256'], runner.sha256(source))
                self.assertEqual(manifest['source_size'], source.stat().st_size)
                self.assertEqual([int(k) for k, v in manifest['pages'].items()
                                  if v['profile'] == 'schematic'], scheme)
                self.assertFalse(self.run.exists())

    def test_invalid_source_or_page_selection_never_creates_run(self):
        cases = [{}, {'source': self.root / 'missing.pdf'},
                 {'source': self.first, 'schematic_pages': [3]},
                 {'source': self.first, 'schematic_pages': [1, 1]}]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, OSError)):
                runner._preflight(self.run, [1], False, **kwargs)
            self.assertFalse(self.run.exists())
        for pages in ['0', '3', [0], [3], [True], []]:
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                runner._preflight(self.run, pages, False, source=self.first)
            self.assertFalse(self.run.exists())

    def test_resume_uses_recorded_source_and_profile_without_writes(self):
        self.prepare()
        before = self.snapshot()
        source, manifest, pending, *_ = runner._preflight(self.run, None, True)
        self.assertEqual(source, self.second.resolve())
        self.assertEqual(pending, [1, 2, 3, 4])
        self.assertEqual(manifest['profile_assignment']['schematic'], [4])
        self.assertEqual(self.snapshot(), before)

    def test_resume_rejects_source_and_profile_substitution(self):
        self.prepare()
        alias = self.root / 'same-bytes.pdf'
        alias.write_bytes(self.second.read_bytes())
        before = self.snapshot()
        for kwargs in [{'source': self.first}, {'source': alias}, {'schematic_pages': []}, {'do_ocr': False}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                runner._preflight(self.run, None, True, **kwargs)
            self.assertEqual(self.snapshot(), before)
        with self.second.open('ab') as file:
            file.write(b'\n')
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            runner._preflight(self.run, None, True)
        self.assertEqual(self.snapshot(), before)

    def test_resume_rejects_incomplete_or_changed_settings_without_writes(self):
        self.prepare()
        for mutate in [
            lambda m: m.pop('profile_serialization'),
            lambda m: m['profiles']['standard']['ocr_options'].update(backend='onnxruntime'),
            lambda m: m['profiles']['standard']['table_structure_options'].update(do_cell_matching=False),
            lambda m: m['versions'].update(docling='different'),
        ]:
            changed = copy.deepcopy(self.manifest)
            mutate(changed)
            runner.atomic_json(self.run / 'manifest.json', changed)
            before = self.snapshot()
            with self.assertRaises(ValueError):
                runner._preflight(self.run, None, True)
            self.assertEqual(self.snapshot(), before)

    def test_resume_inherits_disabled_ocr_and_rejects_reenable_without_writes(self):
        self.prepare(do_ocr=False)
        before = self.snapshot()
        _, manifest, _, options, *_ = runner._preflight(self.run, None, True)
        self.assertTrue(all(profile['do_ocr'] is False for profile in manifest['profiles'].values()))
        self.assertTrue(all(profile.do_ocr is False for profile in options.values()))
        with self.assertRaisesRegex(ValueError, 'settings mismatch: profiles'):
            runner._preflight(self.run, None, True, do_ocr=True)
        self.assertEqual(self.snapshot(), before)

    def test_resume_cannot_infer_missing_or_conflicting_ocr_setting(self):
        self.prepare()
        for change in ('missing', 'mixed'):
            changed = copy.deepcopy(self.manifest)
            if change == 'missing':
                del changed['profiles']['standard']['do_ocr']
            else:
                changed['profiles']['standard']['do_ocr'] = False
            runner.atomic_json(self.run / 'manifest.json', changed)
            before = self.snapshot()
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'Resume OCR setting'):
                runner._preflight(self.run, None, True)
            self.assertEqual(self.snapshot(), before)

    def test_more_than_757_pages_is_a_source_property_not_a_global_limit(self):
        source = self.make_pdf('large.pdf', 758)
        _, manifest, pending, *_ = runner._preflight(self.run, '758', False, source=source)
        self.assertEqual(manifest_page_count(manifest), 758)
        self.assertEqual(pending, [758])
        self.assertEqual(len(manifest['pages']), 758)
        self.assertFalse(self.run.exists())

    def test_legacy_manifest_stays_pinned_and_is_not_migrated(self):
        legacy = {
            'kind': LEGACY_KIND, 'schema_version': 1,
            'source': 'manuals/historical.pdf', 'source_sha256': LEGACY_SOURCE_SHA256,
            'page_count': LEGACY_PAGE_COUNT, 'target_pages': list(range(1, 758)),
            'profile_assignment': {'schematic': list(range(730, 738)), 'otherwise': 'standard'},
            'pages': {str(n): runner._empty_entry(n, range(730, 738)) for n in range(1, 758)},
        }
        before = copy.deepcopy(legacy)
        runner._manifest_shape(legacy)
        self.assertEqual(legacy, before)
        for change in [{'page_count': 712}, {'source_sha256': '0' * 64}, {'schema_version': 3}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                manifest_page_count({**legacy, **change})

    def test_read_only_cli_preflight_selects_requested_pdf(self):
        before = set(self.root.iterdir())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = runner.main(['preflight', '--source', str(self.second), '--pages', '1,4',
                                '--schematic-pages', '4'])
        result = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(result['source_sha256'], source_identity(self.second)['source_sha256'])
        self.assertEqual(result['selected_pages'], [1, 4])
        self.assertEqual(result['profile_assignment']['schematic'], [4])
        self.assertEqual(set(self.root.iterdir()), before)


if __name__ == '__main__':
    unittest.main()
