"""Offline future-path image validation; production bytes are not normalized."""
import base64
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from scripts.docling_manual import atomic_json, validate_document, _image_bytes
from tests.test_manual_artifacts import native_document, PAGE


class StagedNativeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name).resolve()
        self.logical = self.run / 'pages' / f'page-{PAGE:04d}' / 'en.json'
        self.logical.parent.mkdir(parents=True)
        self.staged = self.run / 'pipeline/jobs/job-000001/candidate.json'
        self.staged.parent.mkdir(parents=True)
        self.payload = native_document().export_to_dict()
        ref = self.payload['pages'][str(PAGE)]['image']
        data = base64.b64decode(ref['uri'].split(',', 1)[1])
        self.asset = self.logical.parent / 'page.png'
        self.asset.write_bytes(data)
        ref['uri'] = 'page.png'
        atomic_json(self.staged, self.payload)

    def test_logical_path_resolves_same_bytes_before_and_after_publication(self):
        before = self.staged.read_bytes()
        self.assertTrue(validate_document(self.staged, PAGE, self.run)['errors'])
        self.assertEqual(validate_document(self.staged, PAGE, self.run, image_base=self.logical),
                         {'errors': [], 'findings': []})
        self.logical.write_bytes(before)
        self.assertEqual(validate_document(self.logical, PAGE, self.run), {'errors': [], 'findings': []})
        self.assertEqual(self.staged.read_bytes(), before)
        self.assertEqual(self.logical.read_bytes(), before)

    def test_publication_rejects_file_preview_and_malformed_escapes(self):
        for uri in (self.asset.as_uri(), 'page%Q0.png', 'page%00.png', 'page%FF.png',
                    'https://example.test/a.png', '../../../outside.png'):
            with self.subTest(uri=uri):
                self.payload['pages'][str(PAGE)]['image']['uri'] = uri
                atomic_json(self.staged, self.payload)
                self.assertTrue(validate_document(self.staged, PAGE, self.run, image_base=self.logical)['errors'])

    def test_symlink_resource_is_not_immutable_evidence(self):
        alias = self.logical.parent / 'alias'
        alias.symlink_to(self.logical.parent, target_is_directory=True)
        for uri in ('alias/page.png', 'alias/../page.png'):
            with self.subTest(uri=uri):
                self.payload['pages'][str(PAGE)]['image']['uri'] = uri
                atomic_json(self.staged, self.payload)
                self.assertTrue(validate_document(self.staged, PAGE, self.run, image_base=self.logical)['errors'])

    def test_logical_path_cannot_escape_run(self):
        self.assertTrue(validate_document(self.staged, PAGE, self.run,
                                         image_base=self.run.parent / 'en.json')['errors'])


if __name__ == '__main__':
    unittest.main()
