"""Small, real-file regressions for publication-relative LaTeX projects."""
import copy
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.manual_latex_project import (
    Boundary, Fragment, Hierarchy, ProjectWriter, atomic, fragments,
    navigation_label, text,
)
from scripts.verify_full_manual_pdf import verify_tex_project
from scripts import verify_full_manual_pdf as verifier


INPUT = re.compile(r'\\input\{([A-Za-z0-9_/-]+\.tex)\}%\n')


def entry(page, ref, level):
    return {'page': page, 'ref': ref, 'level': level}


def mark(item):
    return Boundary(item, '\\manualanchor{' + navigation_label(item) + '}\n')


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.output = self.directory / 'publication'
        self.output.mkdir()

    def writer(self, entries=()):
        return ProjectWriter(self.output, 'fixture.tex', entries)

    def expanded(self, path='fixture.tex', output=None):
        output = self.output if output is None else output
        return INPUT.sub(lambda match: self.expanded(match[1], output),
                         (output / path).read_text())

    def manifest(self, writer):
        return {'output_stem': 'fixture', 'tex_project': writer.manifest()}

    def assert_valid(self, manifest, output=None):
        result = verify_tex_project(self.output if output is None else output, manifest)
        self.assertEqual(result['errors'], [])
        self.assertEqual(result['status'], 'passed')

    def assert_rejected(self, manifest, message):
        result = verify_tex_project(self.output, manifest)
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(message in error for error in result['errors']), result)

    def replace_file(self, manifest, path, content, inputs=None):
        """Keep hashes honest when testing structural, rather than digest, failures."""
        payload = content.encode('utf-8')
        (self.output / path).write_bytes(payload)
        record = next(item for item in manifest['tex_project']['files']
                      if item['path'] == path)
        record['sha256'] = hashlib.sha256(payload).hexdigest()
        if inputs is not None:
            record['inputs'] = inputs


class ProjectWriterTests(ProjectFixture):
    def test_exact_expansion_across_same_page_nested_boundaries(self):
        chapter = entry(10, '#/texts/0', 'section')
        first = entry(10, '#/texts/1', 'subsection')
        nested = entry(10, '#/tables/0', 'subsubsection')
        second = entry(10, '#/texts/2', 'subsection')
        writer = self.writer([chapter, first, nested, second])
        writer.part('tex/preamble.tex', 'preamble', '\\documentclass{article}\n')
        writer.root('\\begin{document}\n')
        writer.begin_page(10)
        body = Fragment(
            '\\manualanchor{src10}\n\\sourcehead{10}{note}\n',
            mark(chapter), 'Chapter intro.\n\n',
            mark(first), 'First field:  12 mm.\\par\n',
            mark(nested), '\\begin{tabular}{l}A \\\\\nB\\end{tabular}\n',
            mark(second), 'Second field.\n\n\\newpage\nEnd.\\clearpage\n',
        )
        writer.write(body)
        writer.root('\\end{document}\n')
        expected = (
            '\\documentclass{article}\n\\begin{document}\n'
            '\\manualanchor{src10}\n\\sourcehead{10}{note}\n'
            '\\manualanchor{nav10-texts-0}\nChapter intro.\n\n'
            '\\manualanchor{nav10-texts-1}\nFirst field:  12 mm.\\par\n'
            '\\manualanchor{nav10-tables-0}\n'
            '\\begin{tabular}{l}A \\\\\nB\\end{tabular}\n'
            '\\manualanchor{nav10-texts-2}\nSecond field.\n\n'
            '\\newpage\nEnd.\\clearpage\n\\end{document}\n'
        )
        self.assertEqual(self.expanded(), expected)
        self.assertEqual(self.expanded().count('\\manualanchor{src10}'), 1)
        self.assertEqual(writer.emitted, [chapter, first, nested, second])
        hierarchy = writer.hierarchy
        self.assertIn('First field:  12 mm.',
                      (self.output / hierarchy.paths[navigation_label(first)]).read_text())
        self.assertIn('B\\end{tabular}',
                      (self.output / hierarchy.paths[navigation_label(nested)]).read_text())
        self.assert_valid(self.manifest(writer))

    def test_pilot_and_discontiguous_selection_use_full_navigation_owners(self):
        chapter = entry(2, '#/texts/0', 'section')
        subsection = entry(3, '#/texts/0', 'subsection')
        skipped_chapter = entry(8, '#/texts/0', 'section')
        skipped_subsection = entry(9, '#/tables/0', 'subsection')
        entries = [chapter, subsection, skipped_chapter, skipped_subsection]
        writer = self.writer(entries)
        writer.begin_page(5)
        writer.write('\\manualanchor{src5}\nSelected first.\n\n')
        writer.begin_page(11)
        writer.write('\\manualanchor{src11}\nSelected second.\\clearpage\n')
        self.assertEqual(self.expanded(),
                         '\\manualanchor{src5}\nSelected first.\n\n'
                         '\\manualanchor{src11}\nSelected second.\\clearpage\n')
        self.assertEqual(writer.emitted, [])
        for path, page, words in (
                ('tex/chapters/nav2-texts-0/nav3-texts-0.tex', 5, 'Selected first.'),
                ('tex/chapters/nav8-texts-0/nav9-tables-0.tex', 11, 'Selected second.')):
            self.assertIn(words, (self.output / path).read_text())
            record = next(record for record in writer.manifest()['files']
                          if record['path'] == path)
            self.assertEqual(record['source_pages'], [page])
            self.assertEqual(record['navigation'], [])
        hierarchy = Hierarchy(entries)
        self.assertEqual(hierarchy.before(5), navigation_label(subsection))
        self.assertEqual(hierarchy.before(11), navigation_label(skipped_subsection))
        self.assertEqual(hierarchy.stacks[navigation_label(skipped_subsection)],
                         (navigation_label(skipped_chapter), navigation_label(skipped_subsection)))
        self.assert_valid(self.manifest(writer))

    def test_preface_and_no_navigation_keep_only_selected_text(self):
        writer = self.writer([entry(20, '#/texts/0', 'section')])
        writer.begin_page(1)
        writer.write('Preface.\n\n')
        # Page 2 is excluded: no begin_page/write calls should manufacture its text.
        writer.begin_page(3)
        writer.write('Selected preface continuation.\\par\n')
        expected = 'Preface.\n\nSelected preface continuation.\\par\n'
        self.assertEqual(self.expanded(), expected)
        self.assertEqual((self.output / 'tex/frontmatter/source-preface.tex').read_text(), expected)
        record = next(record for record in writer.manifest()['files']
                      if record['role'] == 'source-preface')
        self.assertEqual(record['source_pages'], [1, 3])
        self.assertEqual(writer.emitted, [])
        self.assert_valid(self.manifest(writer))

    def test_empty_navigation_map_preserves_paragraphs(self):
        writer = self.writer()
        writer.begin_page(6)
        writer.write('No headings.\n\nAnother paragraph.\\par\n')
        self.assertEqual(self.expanded(), 'No headings.\n\nAnother paragraph.\\par\n')
        self.assert_valid(self.manifest(writer))

    def test_atomic_blocks_preserve_arguments_wrappers_and_all_marks(self):
        chapter = entry(4, '#/texts/0', 'section')
        first = entry(4, '#/texts/1', 'subsection')
        second = entry(4, '#/tables/0', 'subsection')
        nested = entry(4, '#/pictures/0', 'subsubsection')
        writer = self.writer([chapter, first, second, nested])
        writer.begin_page(4)
        opening = '\\begin{manuallandscape}\n\\begin{multicols}{2}\n'
        closing = '\\end{multicols}\n\\end{manuallandscape}\n'
        block = atomic(Fragment(
            '\\manualwarning{danger}{Do not remove}{',
            mark(first), 'Warning text.\n',
            atomic(Fragment('\\manualcompactblock{', mark(second),
                            '\\begin{tabular}{l}Value: 42\\end{tabular}',
                            mark(nested), '\\includegraphics{images/fixture.png}}')),
            '}\n',
        ))
        writer.write(Fragment(opening, mark(chapter), block, 'After block.\n', closing))
        expected_block = (
            '\\manualwarning{danger}{Do not remove}{'
            '\\manualanchor{nav4-texts-1}\nWarning text.\n'
            '\\manualcompactblock{\\manualanchor{nav4-tables-0}\n'
            '\\begin{tabular}{l}Value: 42\\end{tabular}'
            '\\manualanchor{nav4-pictures-0}\n'
            '\\includegraphics{images/fixture.png}}}\n'
        )
        self.assertEqual(self.expanded(), opening + '\\manualanchor{nav4-texts-0}\n'
                         + expected_block + 'After block.\n' + closing)
        block_path = writer.hierarchy.paths[navigation_label(first)]
        self.assertEqual((self.output / block_path).read_text(), expected_block)
        record = next(record for record in writer.manifest()['files']
                      if record['path'] == block_path)
        self.assertEqual(record['navigation'], [first, second, nested])
        self.assertEqual(writer.emitted, [chapter, first, second, nested])
        self.assert_valid(self.manifest(writer))

    def test_embedded_metadata_marks_do_not_duplicate_rendered_commands(self):
        chapter = entry(4, '#/texts/0', 'section')
        first = entry(4, '#/pictures/0', 'subsection')
        second = entry(4, '#/tables/0', 'subsubsection')
        writer = self.writer([chapter, first, second])
        writer.begin_page(4)
        writer.write(mark(chapter))
        rendered = ('\\manualcompactblock{' + text(mark(first))
                    + 'Picture caption. ' + text(mark(second)) + 'Table field.}\n')
        writer.write(atomic(rendered, embedded=(mark(first), mark(second))))
        self.assertEqual(self.expanded(), text(mark(chapter)) + rendered)
        self.assertEqual(writer.emitted, [chapter, first, second])
        record = next(record for record in writer.manifest()['files']
                      if first in record['navigation'])
        self.assertEqual(record['navigation'], [first, second])
        self.assertEqual((self.output / record['path']).read_text(), rendered)
        self.assert_valid(self.manifest(writer))

    def test_combined_index_stays_between_body_sections_and_notes_keep_links(self):
        chapter = entry(2, '#/texts/0', 'section')
        next_section = entry(14, '#/texts/0', 'subsection')
        writer = self.writer([chapter, next_section])
        writer.begin_page(2)
        writer.write(Fragment(mark(chapter), 'Before index.\n'))
        parent = writer.hierarchy.paths[navigation_label(chapter)]
        writer.fixed('tex/backmatter/index.tex', 'index', (12, 13), parent=parent)
        index = ('\\manualanchor{src12}\n\\manualanchor{src13}\n'
                 '\\begin{multicols}{2}\nA: 7\\par\nB: 9\\par\n\\end{multicols}\n')
        writer.write(index)
        writer.begin_page(14)
        writer.write(Fragment(mark(next_section), 'After index.\n'))
        writer.fixed('tex/backmatter/translator-notes.tex', 'translator-notes')
        writer.write('Translator notes.\n')
        writer.part('tex/backmatter/notes-nav2-texts-0.tex', 'notes-group',
                    '\\manualanchor{notes-src2}\\hyperlink{src2}{Source 2}\n',
                    parent='tex/backmatter/translator-notes.tex')
        self.assertEqual(self.expanded(), text(mark(chapter)) + 'Before index.\n'
                         + index + text(mark(next_section)) + 'After index.\n'
                         + 'Translator notes.\n'
                         + '\\manualanchor{notes-src2}\\hyperlink{src2}{Source 2}\n')
        record = next(record for record in writer.manifest()['files']
                      if record['role'] == 'index')
        self.assertEqual(record['source_pages'], [12, 13])
        self.assert_valid(self.manifest(writer))

    def test_fragment_composition_preserves_nested_text_without_adding_spaces(self):
        item = entry(1, '#/texts/0', 'section')
        value = 'Prefix ' + Fragment('one', Fragment('\n\n', mark(item)))
        value = fragments([value, atomic(Fragment('{two', ' words}')), '\\par\n'])
        self.assertEqual(text(value), 'Prefix one\n\n' + text(mark(item)) + '{two words}\\par\n')


class ProjectVerificationTests(ProjectFixture):
    def project(self):
        writer = self.writer()
        writer.part('tex/preamble.tex', 'preamble', '\\documentclass{article}\n')
        writer.root('\\begin{document}\n')
        writer.begin_page(1)
        writer.write('Body.\n\n\\clearpage\n')
        writer.root('\\end{document}\n')
        return self.manifest(writer)

    def test_regular_project_passes_integrity_validation(self):
        self.assert_valid(self.project())

    def test_relocation_preserves_expansion_and_integrity(self):
        manifest = self.project()
        expected = self.expanded()
        relocated = self.directory / 'relocated'
        shutil.move(self.output, relocated)
        self.assertEqual(self.expanded(output=relocated), expected)
        self.assert_valid(manifest, relocated)

    def test_missing_part_is_rejected(self):
        manifest = self.project()
        (self.output / 'tex/frontmatter/source-preface.tex').unlink()
        self.assert_rejected(manifest, 'source-preface.tex')

    def test_exact_on_disk_spelling_is_required_for_every_path_component(self):
        manifest = self.project()
        for original, renamed in (
                ('tex/frontmatter/source-preface.tex', 'tex/frontmatter/Source-Preface.tex'),
                ('tex', 'Tex')):
            with self.subTest(component=original):
                source, destination = self.output / original, self.output / renamed
                source.rename(destination)
                try:
                    self.assert_rejected(manifest, 'Missing or case-mismatched TeX path:')
                finally:
                    destination.rename(source)

    def test_exact_uppercase_paths_pass_and_remain_relocatable(self):
        manifest = self.project()
        expected = self.expanded()
        (self.output / 'tex/frontmatter/source-preface.tex').rename(
            self.output / 'tex/frontmatter/Source-Preface.tex')
        (self.output / 'tex').rename(self.output / 'Tex')

        def renamed(path):
            return path.replace('tex/', 'Tex/').replace('source-preface.tex', 'Source-Preface.tex')

        for record in manifest['tex_project']['files']:
            record['path'] = renamed(record['path'])
            record['inputs'] = [renamed(path) for path in record['inputs']]
        root = (self.output / 'fixture.tex').read_text()
        self.replace_file(manifest, 'fixture.tex', renamed(root))
        self.assert_valid(manifest)
        relocated = self.directory / 'relocated-uppercase'
        shutil.move(self.output, relocated)
        self.assert_valid(manifest, relocated)
        self.assertEqual(self.expanded(output=relocated), expected)

    def test_changed_part_is_rejected(self):
        manifest = self.project()
        (self.output / 'tex/frontmatter/source-preface.tex').write_text('Changed body.\n')
        self.assert_rejected(manifest, 'hash mismatch')

    def test_cycle_is_rejected_even_with_matching_hashes_and_inputs(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        self.replace_file(manifest, path, '\\input{fixture.tex}%\n', ['fixture.tex'])
        self.assert_rejected(manifest, 'cycle')

    def test_duplicate_include_is_rejected_even_with_matching_hash(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        self.replace_file(manifest, 'fixture.tex',
                          root.replace('\\end{document}', '\\input{tex/preamble.tex}%\n\\end{document}'),
                          ['tex/preamble.tex', 'tex/frontmatter/source-preface.tex', 'tex/preamble.tex'])
        self.assert_rejected(manifest, 'Repeated TeX input')

    def test_unreachable_registered_content_is_rejected(self):
        manifest = self.project()
        payload = 'Unreachable useful content.\n'
        (self.output / 'tex/orphan.tex').write_text(payload)
        manifest['tex_project']['files'].append({
            'path': 'tex/orphan.tex', 'role': 'subsection', 'inputs': [],
            'sha256': hashlib.sha256(payload.encode()).hexdigest(),
            'source_pages': [4], 'navigation': [],
        })
        self.assert_rejected(manifest, 'Unreachable TeX files')

    def test_input_order_mismatch_is_rejected(self):
        manifest = self.project()
        manifest['tex_project']['files'][0]['inputs'].reverse()
        self.assert_rejected(manifest, 'input order mismatch')

    def test_last_input_after_document_end_is_not_a_reachable_edge(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        command = '\\input{tex/frontmatter/source-preface.tex}%\n'
        moved = root.replace(command, '') + command
        self.replace_file(manifest, 'fixture.tex', moved)
        result = verify_tex_project(self.output, manifest)
        self.assertIn('TeX input after end of document: fixture.tex', result['errors'])
        self.assertIn('TeX input order mismatch: fixture.tex', result['errors'])
        self.assertIn('Unreachable TeX files: tex/frontmatter/source-preface.tex', result['errors'])
        self.assert_cli_source_failure(manifest, 'TeX input after end of document: fixture.tex')

    def test_updated_manifest_cannot_authorize_input_after_document_end(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        command = '\\input{tex/preamble.tex}%\n'
        self.replace_file(manifest, 'fixture.tex', root.replace(command, '') + command,
                          ['tex/frontmatter/source-preface.tex', 'tex/preamble.tex'])
        result = verify_tex_project(self.output, manifest)
        self.assertIn('TeX input after end of document: fixture.tex', result['errors'])
        self.assertIn('Unreachable TeX files: tex/preamble.tex', result['errors'])

    def test_only_lexically_active_literal_end_marker_cuts_off_inputs(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for prefix in (
                '% \\end{document}\n',
                '\\\\end{document}\n',
                '\\\\\\\\end{document}\n',
                '\\endexample{document}\n',
                '\\end{other}\n',
                '\\\\% \\end{document}\n',
                '% Example\u2028\\end{document}\n'):
            with self.subTest(prefix=prefix):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex', prefix + root)
                self.assert_valid(changed)
        for count in (1, 3, 5):
            with self.subTest(active_backslashes=count):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  '\\' * count + 'end{document}\n' + root)
                self.assert_rejected(changed, 'TeX input after end of document')

    def test_post_end_directives_remain_strict_and_escaped_examples_are_inert(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for directive in ('\\include{tex/preamble.tex}\n', '\\input tex/preamble.tex\n'):
            with self.subTest(directive=directive):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex', root + directive)
                result = verify_tex_project(self.output, changed)
                self.assertIn('TeX input after end of document: fixture.tex', result['errors'])
                self.assertIn('Unsupported TeX input syntax: fixture.tex', result['errors'])
        self.replace_file(manifest, 'fixture.tex',
                          root + '\\\\input{tex/missing.tex}%\n% \\include{tex/missing.tex}\n')
        self.assert_valid(manifest)

    def test_commented_actual_input_is_rejected_with_refreshed_hash(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        self.replace_file(manifest, 'fixture.tex',
                          root.replace('\\input{tex/preamble.tex}%\n',
                                       '% \\input{tex/preamble.tex}%\n'))
        result = verify_tex_project(self.output, manifest)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('TeX input order mismatch: fixture.tex', result['errors'])
        self.assertIn('Unreachable TeX files: tex/preamble.tex', result['errors'])

    def test_nonphysical_separators_cannot_reactivate_commented_input(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        command = '\\input{tex/preamble.tex}%\n'
        for separator in ('\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'):
            with self.subTest(separator=repr(separator)):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  root.replace(command, '% Disabled' + separator + command))
                result = verify_tex_project(self.output, changed)
                self.assertEqual(result['status'], 'failed')
                self.assertIn('TeX input order mismatch: fixture.tex', result['errors'])
                self.assertIn('Unreachable TeX files: tex/preamble.tex', result['errors'])

    def test_nonphysical_separators_remain_inside_ordinary_comments(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for separator in ('\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'):
            with self.subTest(separator=repr(separator)):
                changed = copy.deepcopy(manifest)
                comments = (
                    '% Example' + separator + '\\input{tex/missing.tex}%\n'
                    '% Example' + separator + '\\input tex/missing.tex\n'
                    '% Example' + separator + '\\include{tex/missing.tex}\n'
                )
                self.replace_file(changed, 'fixture.tex', comments + root)
                self.assert_valid(changed)

    def test_physical_line_endings_end_comments_without_changing_input_dialect(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for ending in ('\n', '\r', '\r\n'):
            with self.subTest(ending=repr(ending)):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  '% Disabled \\input tex/missing.tex' + ending + root)
                self.assert_valid(changed)

    def test_commented_input_examples_do_not_create_edges_or_syntax_errors(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        comments = (
            '% Ordinary comment.\n'
            '% \\input{tex/missing.tex}%\n'
            '% \\input tex/missing.tex\n'
            '% \\include{tex/missing.tex}\n'
            '% \\input{\\jobname.tex}%\n'
            'Text. % \\input{tex/missing.tex}%\n'
            '\\% literal percent % \\include{tex/missing.tex}\n'
            '\\\\% \\input tex/missing.tex\n'
            '\\\\\\\\% \\include{tex/missing.tex}\n'
        )
        self.replace_file(manifest, 'fixture.tex', comments + root)
        self.assert_valid(manifest)

    def test_backslash_parity_controls_whether_real_input_is_active(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        command = '\\input{tex/preamble.tex}%\n'
        for count in range(6):
            with self.subTest(backslashes=count):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  root.replace(command, '\\' * count + '% ' + command))
                if count % 2:
                    self.assert_valid(changed)
                else:
                    result = verify_tex_project(self.output, changed)
                    self.assertEqual(result['status'], 'failed')
                    self.assertIn('TeX input order mismatch: fixture.tex', result['errors'])
                    self.assertIn('Unreachable TeX files: tex/preamble.tex', result['errors'])

    def test_control_sequence_lexer_consumes_backslash_pairs_before_input(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        command = '\\input{tex/preamble.tex}%\n'
        for count in range(1, 7):
            with self.subTest(backslashes=count):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  root.replace(command, '\\' * count + command[1:]))
                if count % 2:
                    self.assert_valid(changed)
                else:
                    result = verify_tex_project(self.output, changed)
                    self.assertEqual(result['status'], 'failed')
                    self.assertIn('TeX input order mismatch: fixture.tex', result['errors'])
                    self.assertIn('Unreachable TeX files: tex/preamble.tex', result['errors'])
                    self.assertNotIn('Unsupported TeX input syntax: fixture.tex', result['errors'])

    def test_escaped_input_and_include_examples_are_not_active_primitives(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for count in (2, 4, 6):
            with self.subTest(backslashes=count):
                changed = copy.deepcopy(manifest)
                prefix = '\\' * count
                examples = (
                    prefix + 'input{tex/missing.tex}%\n'
                    + prefix + 'input tex/missing.tex\n'
                    + prefix + 'include{tex/missing.tex}\n'
                    + '\\inputexample{tex/missing.tex}\n'
                    + '\\includeexample{tex/missing.tex}\n'
                )
                self.replace_file(changed, 'fixture.tex', examples + root)
                self.assert_valid(changed)

    def test_active_include_after_backslash_pairs_is_unsupported(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for count in (1, 3, 5):
            with self.subTest(backslashes=count):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  root + '\\' * count + 'include{tex/missing.tex}\n')
                self.assert_rejected(changed, 'Unsupported TeX input syntax: fixture.tex')

    def test_escaped_percent_does_not_hide_unsupported_active_inputs(self):
        manifest = self.project()
        root = (self.output / 'fixture.tex').read_text()
        for count in (1, 3):
            with self.subTest(backslashes=count):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  root + '\\' * count + '% \\input tex/missing.tex\n')
                self.assert_rejected(changed, 'Unsupported TeX input syntax: fixture.tex')

    def test_unsupported_input_dialects_are_rejected(self):
        manifest = self.project()
        original = (self.output / 'fixture.tex').read_text()
        for unsupported in ('\\input{tex/preamble.tex}\n', '\\input tex/preamble.tex\n',
                            '\\include{tex/preamble.tex}\n',
                            '\\input{tex/preamble.tex}%\r',
                            '\\input{tex/preamble.tex}%\r\n',
                            '\\input{\\jobname.tex}%\n'):
            with self.subTest(syntax=unsupported):
                changed = copy.deepcopy(manifest)
                self.replace_file(changed, 'fixture.tex',
                                  original.replace('\\input{tex/preamble.tex}%\n', unsupported))
                self.assert_rejected(changed, 'Unsupported TeX input syntax')

    def test_unsafe_record_and_include_paths_are_rejected(self):
        manifest = self.project()
        for path in ('../outside.tex', '/outside.tex', 'tex/../outside.tex'):
            with self.subTest(path=path):
                changed = copy.deepcopy(manifest)
                changed['tex_project']['files'][1]['path'] = path
                self.assert_rejected(changed, 'Unsafe TeX path')
        changed = copy.deepcopy(manifest)
        self.replace_file(changed, 'fixture.tex', '\\input{../outside.tex}%\n', ['../outside.tex'])
        self.assert_rejected(changed, 'Unsupported TeX input syntax')

    def test_external_file_symlink_is_rejected(self):
        manifest = self.project()
        target = self.output / 'tex/preamble.tex'
        outside = self.directory / 'outside.tex'
        target.replace(outside)
        target.symlink_to(outside)
        self.assert_rejected(manifest, 'Symlinked TeX path: tex/preamble.tex')

    def test_external_directory_symlink_is_rejected(self):
        manifest = self.project()
        target = self.output / 'tex/frontmatter'
        outside = self.directory / 'outside'
        target.rename(outside)
        target.symlink_to(outside, target_is_directory=True)
        result = verify_tex_project(self.output, manifest)
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['errors'])

    def test_internal_symlink_is_not_accepted_as_an_independent_part(self):
        manifest = self.project()
        path = self.output / 'tex/frontmatter/source-preface.tex'
        content = path.read_text()
        real = self.output / 'body-copy.tex'
        real.write_text(content)
        path.unlink()
        path.symlink_to(real)
        self.assert_rejected(manifest, 'Symlinked TeX path')

    def assert_cli_source_failure(self, manifest, message):
        (self.output / 'layout-manifest.json').write_text(json.dumps(manifest))
        completed = subprocess.run(
            [sys.executable, '-B', str(Path(verifier.__file__).resolve()), str(self.output)],
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = json.loads((self.output / 'checks.json').read_text())
        self.assertFalse(report['passed'])
        self.assertEqual(report['pdf_checks'], 'not_run')
        self.assertEqual(report['tex_project']['status'], 'failed')
        self.assertIn(message, report['tex_project']['errors'])
        self.assertEqual(json.loads(completed.stdout), report)

    def test_mount_point_components_are_rejected_from_no_follow_metadata(self):
        manifest = self.project()
        original_lstat = Path.lstat
        junction_tag = 0xA0000003
        root = self.output.resolve()
        for component in ('tex', 'tex/frontmatter'):
            with self.subTest(component=component):
                junction = root / component

                def lstat(path, *args, **kwargs):
                    metadata = original_lstat(path, *args, **kwargs)
                    if path == junction:
                        return SimpleNamespace(st_mode=metadata.st_mode, st_reparse_tag=junction_tag)
                    return metadata

                with patch.object(Path, 'lstat', lstat), patch.object(
                        verifier.stat, 'IO_REPARSE_TAG_MOUNT_POINT', junction_tag, create=True):
                    self.assert_rejected(
                        manifest, 'Directory junction in TeX path: tex/frontmatter/source-preface.tex')

    @unittest.skipUnless(os.name == 'nt', 'NTFS junctions require Windows')
    def test_external_directory_junction_reports_structured_cli_failure(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        junction = self.output / 'tex/frontmatter'
        outside = self.directory / 'outside-frontmatter'
        junction.rename(outside)
        # Relative ASCII arguments keep cmd.exe independent of TMPDIR spelling.
        completed = subprocess.run(
            ['cmd.exe', '/d', '/c', 'mklink', '/J',
             str(junction.relative_to(self.directory)), str(outside.relative_to(self.directory))],
            cwd=self.directory, capture_output=True, timeout=5,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        try:
            self.assertFalse(junction.is_symlink())
            self.assertEqual(junction.resolve(), outside.resolve())
            self.assert_rejected(manifest, f'Directory junction in TeX path: {path}')
            self.assert_cli_source_failure(manifest, f'Directory junction in TeX path: {path}')
        finally:
            junction.rmdir()
            outside.rename(junction)

    def test_self_looping_file_symlink_reports_structured_cli_failure(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / path
        target.unlink()
        target.symlink_to(target.name)
        self.assert_cli_source_failure(manifest, f'Symlinked TeX path: {path}')
        self.assert_rejected(manifest, f'Symlinked TeX path: {path}')

    def test_two_link_file_cycle_reports_structured_cli_failure(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / path
        target.unlink()
        target.symlink_to('cycle.tex')
        target.with_name('cycle.tex').symlink_to(target.name)
        self.assert_cli_source_failure(manifest, f'Symlinked TeX path: {path}')
        self.assert_rejected(manifest, f'Symlinked TeX path: {path}')

    def test_looping_ancestor_directory_reports_structured_cli_failure(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / 'tex/frontmatter'
        target.rename(self.output / 'tex/saved-frontmatter')
        target.symlink_to(target.name, target_is_directory=True)
        self.assert_cli_source_failure(manifest, f'Symlinked TeX path: {path}')
        self.assert_rejected(manifest, f'Symlinked TeX path: {path}')

    def test_directory_target_is_rejected_as_an_ordinary_error(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / path
        target.unlink()
        target.mkdir()
        self.assert_rejected(manifest, f'Non-regular TeX file: {path}')

    @unittest.skipUnless(hasattr(socket, 'AF_UNIX'), 'Unix sockets unavailable')
    def test_socket_target_is_rejected_as_an_ordinary_error(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / path
        target.unlink()
        socket_directory = self.directory / ('socket-parent-' + 'x' * 160)
        socket_directory.mkdir()
        socket_path = socket_directory / 's'
        self.assertGreater(len(os.fsencode(socket_path)), 108)
        completed = subprocess.run(
            [sys.executable, '-B', '-c',
             "import socket\n"
             "with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:\n"
             "    listener.bind('s')\n"],
            cwd=socket_directory, capture_output=True, text=True, timeout=5,
        )
        self.addCleanup(socket_path.unlink, missing_ok=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        socket_path.rename(target)
        try:
            self.assert_rejected(manifest, f'Non-regular TeX file: {path}')
        finally:
            target.unlink()

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFOs unavailable')
    def test_fifo_target_reports_cli_failure_without_blocking(self):
        manifest = self.project()
        path = 'tex/frontmatter/source-preface.tex'
        target = self.output / path
        target.unlink()
        os.mkfifo(target)
        (self.output / 'layout-manifest.json').write_text(json.dumps(manifest))
        completed = subprocess.run(
            [sys.executable, '-B', str(Path(verifier.__file__).resolve()), str(self.output)],
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = json.loads((self.output / 'checks.json').read_text())
        self.assertFalse(report['passed'])
        self.assertEqual(report['pdf_checks'], 'not_run')
        self.assertEqual(report['tex_project']['status'], 'failed')
        self.assertIn(f'Non-regular TeX file: {path}', report['tex_project']['errors'])
        self.assertEqual(json.loads(completed.stdout), report)

    def test_broken_project_reports_failure_before_native_or_pdf_checks(self):
        manifest = self.project()
        (self.output / 'tex/frontmatter/source-preface.tex').unlink()
        (self.output / 'layout-manifest.json').write_text(json.dumps(manifest))
        with patch('sys.argv', ['verify_full_manual_pdf.py', str(self.output)]), patch('builtins.print'):
            with self.assertRaises(SystemExit) as stopped:
                verifier.main()
        self.assertEqual(stopped.exception.code, 1)
        report = json.loads((self.output / 'checks.json').read_text())
        self.assertFalse(report['passed'])
        self.assertEqual(report['pdf_checks'], 'not_run')
        self.assertTrue(any('source-preface.tex' in error for error in report['errors'][0]['tex_project']))

    def test_legacy_manifest_reports_unchecked_source_integrity(self):
        result = verify_tex_project(self.output, {'output_stem': 'fixture'})
        self.assertEqual(result['status'], 'not_checked_legacy')
        self.assertEqual(result['errors'], [])
        self.assertIn('not checked', result['message'])

    def test_present_but_invalid_project_does_not_get_legacy_exemption(self):
        for project in (None, {}, {'schema_version': 2}):
            with self.subTest(project=project):
                self.assert_rejected({'output_stem': 'fixture', 'tex_project': project},
                                     'Unsupported tex_project schema')


if __name__ == '__main__':
    unittest.main()
