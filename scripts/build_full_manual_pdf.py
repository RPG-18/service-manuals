"""Assemble immutable reviewed native manuals into a separately audited publication."""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import warnings

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from scripts.manual_latex import source_contents_evidence
from scripts.manual_latex_tables import render_table
from scripts.manual_presentation import (
    blank_page_evidence, divider_evidence, footer_evidence, footer_display_text, image_text_evidence,
)
from scripts.manual_index import build_index_plan
from scripts.manual_latex_project import (
    Boundary, Fragment, Hierarchy, ProjectWriter, atomic, events, fragments, navigation_label, text as fragment_text,
)

BASE = REPO / 'artifacts/bear650-full-20261113-010323'
OVERLAY = REPO / 'artifacts/bear650-errata-reviewed-20261115-01'
MAPPINGS = REPO / 'references/layout/full-manual-layout.json'
NAVIGATION = REPO / 'references/layout/full-manual-navigation.json'
WARNING_MAP = REPO / 'references/layout/full-manual-warning-layout.json'
STYLE = REPO / 'scripts/manual-style.sty'
AUTHOR = REPO / 'author.md'
INLINE = re.compile(r'\((?:[a-z](?:\s*[,–-]\s*[a-z])*|M\d+(?:[.,]\d+)?(?:\s*[x×]\s*\d+(?:[.,]\d+)?)*)\)')
ESCAPES = {'\\': r'\textbackslash{}', '{': r'\{', '}': r'\}', '$': r'\$', '&': r'\&', '#': r'\#', '%': r'\%', '_': r'\_', '^': r'\textasciicircum{}', '~': r'\textasciitilde{}'}
ESCAPES.update({c: r'{\manualsymbols ' + c + '}' for c in '⎓'})
ESCAPES.update({c: r'{\manualunicode ' + c + '}' for c in '⁰①②③④⑤'})
ESCAPES['"'] = r'\textquotedbl{}'
WARNING_LABELS = {'ПРЕДУПРЕЖДЕНИЕ', 'ВНИМАНИЕ', 'ОСТОРОЖНО', 'ПРИМЕЧАНИЕ', 'WARNING', 'CAUTION', 'NOTE'}


def load(path):
    return json.loads(Path(path).read_text())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def relative(path):
    return str(Path(path).resolve().relative_to(REPO))


def display_text(text):
    # BEL was an extraction control marker, not a printed instruction.
    return text.replace('\x07', '').replace('\r\n', '\n').replace('\r', '\n')


def tex(text):
    text = display_text(text)
    if any(ord(c) < 32 and c not in '\n\t' for c in text):
        raise ValueError(f'Unsupported control character: {text!r}')
    return ''.join(ESCAPES.get(c, ' ' if c in '\n\t' else c) for c in text)


def styled(text):
    chunks, pos = [], 0
    for match in INLINE.finditer(display_text(text)):
        chunks.extend((tex(text[pos:match.start()]), r'\textbf{' + tex(match.group()) + '}'))
        pos = match.end()
    chunks.append(tex(text[pos:]))
    return ''.join(chunks)


def _cover_attribution(text):
    """Render plain credit lines with inline Markdown links, not arbitrary Markdown."""
    lines = []
    for line in text.strip().splitlines():
        chunks, pos = [], 0
        for match in re.finditer(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', line):
            chunks.extend((tex(line[pos:match.start()]),
                           r'\href{' + tex(match[2]) + r'}{\underline{' + tex(match[1]) + '}}'))
            pos = match.end()
        chunks.append(tex(line[pos:]))
        content = ''.join(chunks)
        if not lines:
            content = r'{\fontsize{14}{18}\selectfont\bfseries ' + content + '}'
        lines.append(content + r'\par' if line.strip() else r'\vspace{2mm}')
    return '\n'.join(lines)


def native_fields(doc):
    result = {f'/texts/{i}/text': n['text'] for i, n in enumerate(doc['texts'])}
    for i, node in enumerate(doc['tables']):
        result.update({f'/tables/{i}/data/table_cells/{j}/text': c['text']
                       for j, c in enumerate(node['data']['table_cells'])})
    return result


def native_images(value, pointer=''):
    """Inventory every selected ImageRef, including reference-only page rasters."""
    result = {}
    if isinstance(value, dict):
        if {'uri', 'mimetype', 'dpi', 'size'} <= value.keys():
            return {pointer: value}
        for key, child in value.items():
            escaped = str(key).replace('~', '~0').replace('/', '~1')
            result.update(native_images(child, pointer + '/' + escaped))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.update(native_images(child, pointer + '/' + str(index)))
    return result



def child_refs(node):
    return list(dict.fromkeys(c.get('$ref', c.get('cref')) for key in ('children', 'captions', 'footnotes', 'references')
                             for c in node.get(key, [])))


def selected_pages(value, count, index_pages=()):
    """Parse physical IDs, including both halves of a shared alphabetical index."""
    if value is None:
        return list(range(1, count + 1))
    pages = set()
    for part in value.split(','):
        bounds = part.strip().split('-')
        if len(bounds) not in (1, 2) or any(not v.isdecimal() for v in bounds):
            raise ValueError(f'Invalid physical page selection: {part}')
        first, last = int(bounds[0]), int(bounds[-1])
        if not 1 <= first <= last <= count:
            raise ValueError(f'Physical page outside 1..{count}: {part}')
        pages.update(range(first, last + 1))
    if pages.intersection(index_pages):
        pages.update(index_pages)
    return sorted(pages)


def render_image_copy(source, output, native_copy):
    """Keep the native bytes; only WebP requires an exact RGBA PNG derivative."""
    if source.suffix.lower() != '.webp':
        return {}
    target = output / (native_copy + '.png')
    with Image.open(source) as native:
        rgba = native.convert('RGBA')
        if not target.exists():
            rgba.save(target, format='PNG')
        with Image.open(target) as rendered:
            decoded = rendered.convert('RGBA')
            if decoded.size != rgba.size or decoded.tobytes() != rgba.tobytes():
                raise ValueError(f'Render derivative changes RGBA pixels: {source}')
        return {'render_copy': str(target.relative_to(output)), 'render_sha256': digest(target),
                'render_derivative': {'format': 'PNG', 'mode': 'RGBA', 'size': list(rgba.size),
                                      'rgba_sha256': hashlib.sha256(rgba.tobytes()).hexdigest(),
                                      'exact_rgba_equal': True}}


def render_image_crop(source, output, native_copy, bounds):
    """Publication-only pixel crop; never resample or alter the native image."""
    with Image.open(source) as native:
        if (len(bounds) != 4 or any(type(value) is not int for value in bounds) or
                not (0 <= bounds[0] < bounds[2] <= native.width and
                     0 <= bounds[1] < bounds[3] <= native.height)):
            raise ValueError(f'Invalid native pixel crop: {bounds}')
        rgba = native.convert('RGBA').crop(bounds)
        target = output / (native_copy + '-' + '-'.join(map(str, bounds)) + '.png')
        if not target.exists():
            rgba.save(target, format='PNG')
        with Image.open(target) as rendered:
            if rendered.size != rgba.size or rendered.convert('RGBA').tobytes() != rgba.tobytes():
                raise ValueError(f'Render crop changes native RGBA pixels: {source}')
        result = {'crop': bounds, 'render_copy': str(target.relative_to(output)),
                  'render_sha256': digest(target),
                  'render_derivative': {'format': 'PNG', 'mode': 'RGBA', 'size': list(rgba.size),
                                        'rgba_sha256': hashlib.sha256(rgba.tobytes()).hexdigest(),
                                        'exact_rgba_equal': True}}
        rgba.close()
        return result


class PublicationInputs:
    """Validate identities before creating any output; also used by the verifier."""

    def __init__(self, config_path=None, pages=None):
        self.config_path = Path(config_path).resolve() if config_path else None
        self.config = load(self.config_path) if self.config_path else {
            'base_run': relative(BASE), 'overlay': relative(OVERLAY), 'output_stem': 'bear650-ru',
            'title': 'Royal Enfield Bear 650 — руководство по обслуживанию на русском',
            'model': 'BEAR 650', 'market': 'EURO V, ROW & USA', 'edition': '',
            'footer': 'ROYAL ENFIELD - INTERCEPTOR BEAR 650 СЕРВИСНОЕ РУКОВОДСТВО',
            'layout_mapping': relative(MAPPINGS), 'navigation': relative(NAVIGATION),
            'warning_mapping': relative(WARNING_MAP), 'acceptance_file': 'source-exceptions-acceptance.json',
            'index': {'source_pages': [752, 753], 'heading_picture_refs': [[753, '#/pictures/0'], [753, '#/pictures/1']]},
        }
        c = self.config
        if self.config_path and (c.get('kind') != 'native-manual-publication' or c.get('schema_version') != 1):
            raise ValueError('Unsupported publication configuration')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', c['output_stem']):
            raise ValueError('Unsafe output stem')
        for key in ('title', 'model', 'market', 'footer'):
            if not isinstance(c[key], str) or not c[key].strip():
                raise ValueError(f'Missing publication metadata: {key}')
        self.paths = {}
        self.base_dir = self.path(c['base_run'])
        self.base = self.read(self.base_dir / 'manifest.json')
        self.overlay_dir = self.path(c['overlay']) if c.get('overlay') else None
        self.overlay = self.read(self.overlay_dir / 'manifest.json') if self.overlay_dir else {'target_pages': []}
        self.count = self.base['page_count']
        self.index_pages = c['index']['source_pages']
        if (len(set(self.index_pages)) != len(self.index_pages)
                or any(type(p) is not int or not 1 <= p <= self.count for p in self.index_pages)):
            raise ValueError('Invalid shared index source pages')
        self.requested = selected_pages(pages, self.count, self.index_pages)
        self.mode = 'pilot' if pages is not None else 'full'
        if self.base['target_pages'] != list(range(1, self.count + 1)):
            raise ValueError('Publication requires a complete source RUN')
        self.source = self.path(self.base['source'])
        self.check(self.source, self.base['source_sha256'])
        self.mapping = self.read(self.path(c['layout_mapping']))
        self.warning_map = self.read(self.path(c['warning_mapping']))
        self.navigation = self.read(self.path(c['navigation']))
        self.presentation = self.read(self.path(c['presentation_mapping'])) if c.get('presentation_mapping') else None
        if self.config_path and not self.presentation:
            raise ValueError('Configured publication needs an explicit presentation map')
        if self.config_path:
            self.paths[relative(self.config_path)] = digest(self.config_path)
        for mapping in (self.mapping, self.warning_map, self.navigation, self.presentation):
            if mapping and mapping.get('source_sha256', self.base['source_sha256']) != self.base['source_sha256']:
                raise ValueError('Mapping belongs to a different source PDF')
            for proof in (mapping or {}).get('review_sources', []):
                self.check(self.path(proof['path']), proof['sha256'])
        for name, sha in self.overlay.get('inputs', {}).items():
            self.check(self.path(name), sha)
        for name, sha in self.overlay.get('outputs', {}).items():
            self.check(self.overlay_dir / name, sha)
        self.questions = self.read(self.base_dir / 'source-questions.json')
        self.acceptance_path = self.base_dir / c['acceptance_file']
        acceptance = self.read(self.acceptance_path)
        if self.config_path:
            self.validate_acceptance(acceptance)
        if c.get('accepted_revision_questions'):
            approved = self.read(self.path(c['accepted_revision_questions']))
            if (not self.config_path or not self.overlay_dir
                    or approved['overlay_manifest_sha256'] != digest(self.overlay_dir / 'manifest.json')
                    or approved['decision'] != 'accepted_with_documented_source_exceptions'):
                raise ValueError('Revision question acceptance does not bind the selected overlay')
            for q in approved['questions']:
                page, pointer = q['page_no'], q['pointer']
                if page not in self.overlay['target_pages'] or q['status'] != 'source_blocked' or not q['reason'].strip():
                    raise ValueError('Invalid accepted revision source question')
                directory = self.directory(page)
                values = {}
                for language in ('en', 'ru'):
                    path = directory / f'{language}.json'
                    self.check(path, q['input_hashes'][f'{language}_sha256'])
                    values[language] = native_fields(load(path))[pointer]
                blocked = self.base['pages'][str(page)].setdefault('source_blocked_pointers', {})
                if pointer in blocked or values != {lang: q[lang] for lang in values}:
                    raise ValueError('Revision source question is repeated or stale')
                blocked[pointer] = q['reason']
                self.questions['questions'].append(q)
        self.documents = {}
        for page in self.requested:
            directory = self.directory(page)
            docs = {}
            for language in ('en', 'ru'):
                path = directory / f'{language}.json'
                if page not in self.overlay['target_pages']:
                    self.check(path, self.base['pages'][str(page)][f'reviewed_{language}_sha256'])
                docs[language] = self.read(path)
            self.documents[page] = docs
            for label, mapping in (('layout', self.mapping), ('warning', self.warning_map), ('presentation', self.presentation)):
                if mapping is None:
                    continue
                row = mapping.get('pages', {}).get(str(page))
                if row is None:
                    if label == 'presentation':
                        raise ValueError(f'Missing presentation page: {page}')
                    continue
                self.validate_ids(row['source_ids'], page)
                if self.config_path and label == 'warning':
                    groups, proofs = row.get('warning_groups', {}), row.get('warning_proofs', {})
                    if set(groups) != set(proofs):
                        raise ValueError(f'Warning groups lack exact source proofs: {page}')
                    nodes = {node['self_ref']: node for node in docs['en']['texts']}
                    for ref, refs in groups.items():
                        proof = proofs[ref]
                        if (proof['body_refs'] != refs or proof['source_pdf_sha256'] != self.base['source_sha256']
                                or proof['heading_text'] != nodes[ref]['text']
                                or proof.get('source_visual_checked') is not True or not proof.get('border_shapes')):
                            raise ValueError(f'Invalid warning source proof: {page}, {ref}')
                        for key in ('source_parse', 'source_raster'):
                            self.check(self.path(proof[key]['path']), proof[key]['sha256'])
            if self.presentation:
                from scripts.manual_publication_presentation import validate_presentation_page, validate_tool_layout
                plan = self.presentation['pages'][str(page)]
                if plan.get('source_blocked_pointers') != self.base['pages'][str(page)].get('source_blocked_pointers', {}):
                    raise ValueError(f'Presentation source blockers differ from RUN: {page}')
                validate_presentation_page(docs['en'], docs['ru'], plan, page)
                self.check(self.path(plan['source_raster']['path']), plan['source_raster']['sha256'])
                layout = self.mapping['pages'][str(page)]
                validate_tool_layout(
                    docs['en'], docs['ru'], layout, plan, page, self.base['source_sha256'],
                    warning_layout=self.warning_map.get('pages', {}).get(str(page), {}),
                    navigation_refs=[entry['ref'] for entry in self.navigation['entries'] if entry['page'] == page])
                pictures = {p['self_ref']: p for p in docs['en']['pictures']}
                for evidence in plan['image_text'].values():
                    image_path = (directory / pictures[evidence['picture_ref']]['image']['uri']).resolve()
                    if self.path(evidence['picture_path']) != image_path:
                        raise ValueError(f'Presentation image path differs from native reference: {page}')
                    self.check(image_path, evidence['picture_sha256'])
                    exception = evidence.get('geometry_exception')
                    if exception and exception['source_pdf_sha256'] != self.base['source_sha256']:
                        raise ValueError(f'Foreign image geometry exception: {page}')
                tool_proofs = [(ref, layout['mapping_proofs'][ref]) for ref in layout.get('tool_rows', {})]
                tool_proofs.extend((ref, parts['evidence']) for ref, parts in layout.get('tool_image_parts', {}).items())
                for ref, proof in tool_proofs:
                    if 'text_ref' in proof:
                        # Historical single-label proof binds its image through the accepted EN/raw inventory.
                        continue
                    image_path = (directory / pictures[ref]['image']['uri']).resolve()
                    if self.path(proof['picture_path']) != image_path:
                        raise ValueError(f'Tool image path differs from native reference: {page}')
                    self.check(image_path, proof['picture_sha256'])
                for row in layout.get('source_tool_rows', []):
                    with Image.open(self.path(plan['source_raster']['path'])) as raster:
                        if list(raster.size) != row['source_image_size']:
                            raise ValueError(f'Source tool raster size differs: {page}')
            image_refs = native_images(docs['ru'])
            if image_refs != native_images(docs['en']):
                raise ValueError(f'EN/RU native image identities differ: {page}')
            image_hashes = self.accepted_image_hashes(page, directory, image_refs) if self.config_path else {}
            for pointer, image_ref in image_refs.items():
                image = (directory / image_ref['uri']).resolve()
                image.relative_to(directory.resolve())
                if self.config_path:
                    expected = image_hashes.get(image)
                    if expected is None:
                        raise ValueError(f'Native image absent from accepted RUN hashes: {page}, {image}')
                    self.check(image, expected)
                else:
                    self.paths[relative(image)] = digest(image)
                with Image.open(image) as decoded:
                    if decoded.size != (image_ref['size']['width'], image_ref['size']['height']):
                        raise ValueError(f'Native image dimensions disagree: {page}, {pointer}')
        self.entries = []
        seen = set()
        for entry in self.navigation['entries']:
            if entry['page'] not in self.requested:
                continue
            source_page = entry['title_source']['page']
            self.validate_ids(self.navigation['source_ids'][str(source_page)], source_page)
            self.validate_ids(self.navigation['source_ids'][str(entry['page'])], entry['page'])
            title_doc = self.read(self.directory(source_page) / 'ru.json')
            title = native_fields(title_doc)[entry['title_source']['pointer']]
            transform = entry.get('title_transform')
            if transform not in (None, 'remove_dot_leaders'):
                raise ValueError(f'Unknown navigation title transform: {transform}')
            clean = re.sub(r'\s*\.{2,}.*$', '', title).strip() if transform or not self.config_path else title
            if (entry['title'] != clean if self.config_path else entry['title'] not in clean):
                raise ValueError(f'Navigation title is not source-backed: {entry}')
            refs = {n['self_ref'] for key in ('texts', 'tables', 'pictures', 'groups')
                    for n in self.documents[entry['page']]['ru'][key]}
            key = (entry['page'], entry['ref'])
            if key in seen or entry['ref'] not in refs or entry['level'] not in ('section', 'subsection', 'subsubsection'):
                raise ValueError(f'Invalid navigation target: {entry}')
            if self.config_path and entry['synthetic'] and (transform != 'remove_dot_leaders' or not entry.get('evidence')):
                raise ValueError('Synthetic navigation requires an explicit source-title transform and boundary evidence')
            if self.config_path and entry['synthetic']:
                evidence = entry['evidence']
                report = self.read(self.path(evidence['report']))
                decision = next((d for d in report['decisions'] if d['id'] == evidence['decision']), None)
                if (not decision or report['source_pdf_sha256'] != self.base['source_sha256']
                        or entry.get('source_title') != title
                        or decision['status'] != 'explicitly_authorized_presentation_only'
                        or (decision['source_page'], decision['source_pointer'], decision['source_ru'], decision['title'],
                            decision['transform'], decision['target_page'], decision['target_ref'])
                        != (source_page, entry['title_source']['pointer'], title, entry['title'], transform, entry['page'], entry['ref'])):
                    raise ValueError('Synthetic heading lacks matching reviewed boundary decision')
                for boundary in evidence['boundary_pages']:
                    self.validate_ids(report['source_ids'][str(boundary)], boundary)
            seen.add(key)
            self.entries.append(entry)
        self.index_plan = None
        if set(self.requested).intersection(self.index_pages):
            for split in c['index'].get('entry_parts', ()):
                if split['page'] not in self.index_pages:
                    raise ValueError('Index entry split refers to a non-index source page')
                for language in ('en', 'ru'):
                    self.check(self.directory(split['page']) / f'{language}.json', split[f'{language}_sha256'])
                evidence = split['evidence']
                if (evidence['source_pdf_sha256'] != self.base['source_sha256']
                        or evidence.get('native_inputs_unchanged') is not True or not evidence.get('reason')):
                    raise ValueError('Index entry split lacks source-bound visual evidence')
                self.check(self.path(evidence['source_raster']), evidence['source_raster_sha256'])
            self.index_plan = build_index_plan(
                {p: self.documents[p]['en'] for p in self.index_pages},
                {p: self.documents[p]['ru'] for p in self.index_pages},
                heading_picture_refs=[tuple(item) for item in c['index']['heading_picture_refs']],
                entry_parts=c['index'].get('entry_parts', ()))

    def path(self, name):
        path = (REPO / name).resolve()
        path.relative_to(REPO)
        return path

    def check(self, path, expected):
        actual = digest(path)
        if actual != expected:
            raise ValueError(f'Stale publication input: {path}')
        self.paths[relative(path)] = actual

    def read(self, path):
        self.paths[relative(path)] = digest(path)
        return load(path)

    def directory(self, page):
        return (self.overlay_dir if page in self.overlay['target_pages'] else self.base_dir) / f'pages/page-{page:04d}'

    def validate_ids(self, ids, page):
        for language in ('en', 'ru'):
            path = self.directory(page) / f'{language}.json'
            if self.path(ids[language]) != path:
                raise ValueError(f'Mapping source path mismatch: {page}, {language}')
            self.check(path, ids[f'{language}_sha256'])

    def validate_acceptance(self, acceptance):
        expected = {'manifest_sha256': digest(self.base_dir / 'manifest.json'),
                    'source_sha256': self.base['source_sha256'],
                    'translation_rules_sha256': self.base['translation_rules_sha256']}
        if any(acceptance.get(k) != v for k, v in expected.items()):
            raise ValueError('Acceptance does not bind current RUN/source/rules')
        if (acceptance.get('decision') != 'accepted_with_documented_source_exceptions'
                or acceptance.get('technical_statuses_unchanged') is not True
                or acceptance.get('independent_review') is not True):
            raise ValueError('Explicit source exception acceptance is required')
        registry = acceptance['source_registry']
        if registry['path'] != 'source-questions.json':
            raise ValueError('Unexpected accepted source registry')
        self.check(self.base_dir / registry['path'], registry['sha256'])
        if any(self.questions.get(k) != expected[k] for k in ('source_sha256', 'translation_rules_sha256')):
            raise ValueError('Source question registry identity mismatch')
        for name, sha in acceptance['verification_evidence'].items():
            self.check(self.base_dir / name, sha)
        review = self.read(self.base_dir / 'review-validation.json')
        classification = self.read(self.base_dir / 'verification-classification.json')
        for report in (review, classification):
            if (report.get('manifest_sha256') != expected['manifest_sha256']
                    or report.get('source_registry_sha256') != registry['sha256'] or report.get('unexpected_errors') != []):
                raise ValueError('Review report does not bind accepted inputs')
        if review.get('evidence_integrity_and_exact_coverage_passed') is not True:
            raise ValueError('Review evidence integrity did not pass')
        for row in review['pages']:
            self.check(self.base_dir / row['report_path'], row['report_sha256'])
            directory = self.base_dir / f'pages/page-{row["page_no"]:04d}'
            for name in ('en', 'ru', 'translation', 'coverage'):
                self.check(directory / f'{name}.json', row['input_hashes'][f'{name}_sha256'])
        questions = {(q['page_no'], q['pointer']): q for q in self.questions['questions']}
        blocked = {(int(p), pointer) for p, row in self.base['pages'].items() for pointer in row.get('source_blocked_pointers', {})}
        if set(questions) != blocked or len(questions) != len(self.questions['questions']):
            raise ValueError('Accepted source questions do not cover exact blocked fields')
        for (page, pointer), q in questions.items():
            if q['status'] != 'source_blocked' or not q['reason'].strip():
                raise ValueError(f'Invalid source question: {q["id"]}')
            for language in ('en', 'ru'):
                path = self.base_dir / f'pages/page-{page:04d}/{language}.json'
                self.check(path, q['input_hashes'][f'{language}_sha256'])
            self.check(self.base_dir / q['review_path'], q['review_sha256'])

    def accepted_image_hashes(self, page, directory, images):
        """Bind raw and reviewed recovery images by exact path, never digest membership."""
        row = self.base['pages'][str(page)]
        bindings = {(self.base_dir / path).resolve(): sha for path, sha in row.get('files', {}).items()}
        if self.overlay_dir:
            bindings.update({(self.overlay_dir / path).resolve(): sha
                             for path, sha in self.overlay.get('outputs', {}).items()})
        if all((directory / image['uri']).resolve() in bindings for image in images.values()):
            return bindings
        if row.get('extraction_handoff_path'):
            path = self.base_dir / row['extraction_handoff_path']
            self.check(path, row['extraction_handoff_sha256'])
            handoff = self.read(path)
            if handoff['en_sha256'] != digest(directory / 'en.json'):
                raise ValueError(f'Stale extraction image evidence: {page}')
            for evidence in handoff.get('visual_evidence', []):
                path = (self.base_dir / evidence['path']).resolve()
                path.relative_to(self.base_dir.resolve())
                expected = evidence['sha256']
                if path in bindings and bindings[path] != expected:
                    raise ValueError(f'Conflicting extraction image evidence: {page}, {path}')
                bindings[path] = expected
        return bindings

PREAMBLE = r'''\documentclass[a4paper,10pt]{article}
\usepackage{manual-style}
\usepackage[english,russian]{babel}
\usepackage{hyperref}
\hypersetup{unicode=true,hidelinks,pdftitle={Royal Enfield Bear 650 — руководство по обслуживанию на русском},pdfauthor={Неофициальный русский перевод},bookmarksdepth=3}
\setcounter{tocdepth}{2}
\makeatletter
\renewcommand{\@pnumwidth}{2.2em}
\renewcommand{\@tocrmarg}{3em}
% Bind the PDF destination, hyperref's current target, and LaTeX label together.
\newcommand{\manualanchor}[1]{%
  \def\@currentHref{#1}%
  \Hy@raisedlink{\hyper@anchorstart{#1}\hyper@anchorend}%
  \label{#1}%
}
\makeatother
% needspace's measured \Needspace uses the outer page goal, not the available
% multicolumn column. Penalty-based reservations let multicol choose the break.
\AddToHook{env/multicols/begin}{\let\Needspace\needspace}
\newsavebox{\manualcompactbox}
\newcommand{\manualcompactblock}[1]{%
  \par\begingroup
  \setbox\manualcompactbox=\vbox{\hsize=\linewidth\let\Needspace\needspace #1\par}%
  \ifdim\dimexpr\ht\manualcompactbox+\dp\manualcompactbox\relax>.8\textheight
    \unvbox\manualcompactbox
  \else
    \box\manualcompactbox
  \fi
  \endgroup\par
}
'''

COVER = r'''\selectlanguage{russian}
\begin{manualcover}
\begin{flushright}
{\fontsize{16}{18}\selectfont\bfseries INTERCEPTOR\par}
{\fontsize{42}{46}\selectfont\bfseries BEAR 650\par}
\end{flushright}
\vspace{22mm}
{\manualdisplay\fontsize{44}{48}\selectfont\bfseries ROYAL\par ENFIELD\par}
\vspace{6mm}
{\manualdisplay\fontsize{28}{34}\selectfont\bfseries СЕРВИСНОЕ\par РУКОВОДСТВО\par}
\vspace{3mm}
\noindent\rule{0.84\linewidth}{7pt}\par\vspace{-4pt}
\noindent\rule{0.84\linewidth}{1.5pt}\par
\vspace{3mm}
{\fontsize{13}{16}\selectfont\bfseries Русский перевод\par}
EURO V, ROW \& USA\par
\vfill
\begin{minipage}{0.94\linewidth}
\fontsize{11}{15}\selectfont
% AUTHOR_BLOCK
\end{minipage}\par\vspace{8mm}
Неофициальный перевод исходного сервисного руководства.\par
Исходные технические неоднозначности сохранены и отмечены знаком †.
Перед использованием отмеченных данных сверяйтесь с оригиналом и актуальными указаниями производителя.\par
\end{manualcover}
'''

ABOUT = r'''\section*{Об этой сборке}
\addcontentsline{toc}{section}{Об этой сборке}
Текст собран из проверенных русских документов всех 757 физических страниц исходного PDF,
за исключением отдельных страниц исходного оглавления Contents и пустых страниц.
Новое оглавление ведёт на страницы этой русской сборки.\par
У каждого фрагмента указан номер физической страницы исходного PDF. Напечатанная нумерация
оригинала может отличаться. Название руководства сохранено в нижнем колонтитуле без исходного
номера; номер страницы русской сборки указан справа. Исходные ссылки в тексте не перенумерованы.\par
Растровые иллюстрации сохранены без перекодирования. Отдельно не выводятся только доказанно декоративные
или дублирующие OCR-метки. Значимые и неоднозначные подписи, шаги и предупреждения сохранены в тексте.
Английские надписи внутри растров не перерисованы.\par
Предметный указатель пересортирован по русским названиям. Исходный указатель не содержит
ссылок на страницы; в этой сборке такие ссылки также не добавлены.\par
Знак † добавлен редакционно: он ведёт к разделу «Замечания переводчика» с перечнем
неуточнённых фрагментов исходника. Этот знак не меняет значения или единицы измерения.
Сборка PDF не означает устранения противоречий исходного руководства.\par
Числа, единицы, допуски и обозначения LH/RH сохранены; LH/RH относятся к мотоциклу, а не к изображению.
\clearpage
'''

CONTENTS = r'''\tableofcontents
\clearpage
\fontsize{9.5}{11.5}\selectfont
'''




class Assembly:
    def __init__(self, output, config=None, pages=None):
        target = Path(output)
        if target.exists() or target.is_symlink():
            raise ValueError('Publication output must not already exist')
        self.output = target.resolve()
        self.output.relative_to(REPO / 'artifacts')
        self.inputs = PublicationInputs(config, pages)
        self.config = self.inputs.config
        self.base, self.overlay = self.inputs.base, self.inputs.overlay
        self.mapping, self.warning_map = self.inputs.mapping, self.inputs.warning_map
        self.presentation = self.inputs.presentation
        self.navigation_data = self.inputs.navigation
        self.hierarchy = Hierarchy(self.navigation_data['entries'])
        self.navigation = defaultdict(list)
        for entry in self.inputs.entries:
            self.navigation[(entry['page'], entry['ref'])].append(entry)
        self.questions = self.inputs.questions
        self.notes = defaultdict(list)
        self.navigation_seen = []
        self.assets_seen = set()
        self.image_records = {}
        self.manifest = {
            'kind': 'native-manual-russian-lualatex', 'created_at': datetime.now(timezone.utc).isoformat(),
            'config': relative(self.inputs.config_path) if self.inputs.config_path else None,
            'mode': self.inputs.mode, 'output_stem': self.config['output_stem'],
            'page_number_offset': 0 if self.inputs.config_path else -1,
            'metadata': {k: self.config.get(k, '') for k in ('title', 'model', 'market', 'edition', 'footer')},
            'source': relative(self.inputs.source), 'source_sha256': self.base['source_sha256'],
            'source_page_count': self.inputs.count, 'base_run': relative(self.inputs.base_dir),
            'overlay': relative(self.inputs.overlay_dir) if self.inputs.overlay_dir else None,
            'requested_physical_pages': self.inputs.requested, 'physical_pages': [], 'excluded_pages': [],
            'inputs': dict(self.inputs.paths), 'fields': [], 'images': [], 'pages': [], 'tables': [], 'normalizations': [],
            'source_tool_images': [],
            'source_blocks_resolved': False, 'source_exceptions_accepted': True,
            'source_exception_register': 'source-questions.json',
            'acceptance_file': self.inputs.acceptance_path.name, 'translator_notes': [],
            'layout_warnings': [], 'layout_mapping': self.config['layout_mapping'],
            'presentation_mapping': self.config.get('presentation_mapping'),
            'navigation': self.inputs.entries, 'navigation_mapping': self.config['navigation'],
            'warning_mapping': self.config['warning_mapping'],
            'warning_layout_residuals': self.warning_map.get('unresolved', []) + self.warning_map.get('unframed', []),
            'presentation': {'dividers': [], 'footers': [], 'image_text': []},
            'style': {'name': 'source-inspired-v1', 'file': STYLE.name,
                      'source': relative(STYLE), 'sha256': digest(STYLE),
                      'body_font': 'Arial Narrow', 'divider_font': 'Georgia Bold',
                      'body_size_pt': 9.5, 'divider_size_pt': 19, 'column_gap_mm': 12},
            'attribution': {'source': relative(AUTHOR), 'file': AUTHOR.name, 'sha256': digest(AUTHOR)},
        }
        for path in (Path(__file__), REPO / 'scripts/manual_latex_project.py',
                     REPO / 'scripts/manual_latex_tables.py', REPO / 'scripts/manual_latex.py',
                     REPO / 'scripts/manual_presentation.py', REPO / 'scripts/manual_index.py', STYLE, AUTHOR):
            self.remember(path)
        if self.presentation:
            self.remember(REPO / 'scripts/manual_publication_presentation.py')
        for question in self.questions['questions']:
            self.notes[question.get('page_no', question.get('physical_page'))].append(question)
        preamble = (PREAMBLE + COVER + ABOUT + CONTENTS).replace('% AUTHOR_BLOCK', _cover_attribution(AUTHOR.read_text()))
        preamble = preamble.replace('Royal Enfield Bear 650 — руководство по обслуживанию на русском', tex(self.config['title']))
        if self.inputs.config_path:
            preamble = preamble.replace(r'{\fontsize{16}{18}\selectfont\bfseries INTERCEPTOR\par}', '')
            preamble = preamble.replace(r'\setcounter{tocdepth}{2}', r'\setcounter{tocdepth}{3}')
            preamble = preamble.replace(r'\end{manualcover}', r'\end{manualcover}' + '\n' + r'\setcounter{page}{2}')
        preamble = preamble.replace('BEAR 650', tex(self.config['model']))
        preamble = preamble.replace(r'EURO V, ROW \& USA', tex(self.config['market']) + r'\par ' + tex(self.config.get('edition', '')))
        preamble = preamble.replace('всех 757 физических страниц', f'{len(self.inputs.requested)} выбранных физических страниц')
        preamble = preamble.replace('Растровые иллюстрации сохранены без перекодирования.',
                                    'Native-копии растров сохранены побайтно. Для набора WebP созданы PNG-копии с точно теми же RGBA-пикселями. '
                                    'В составных блоках инструментов использованы проверенные пиксельные кропы: рисунок сохранён отдельно, '
                                    'значок руки и русский текст инструмента помещены в одну двухколоночную таблицу.')
        preamble_end = preamble.index(r'\selectlanguage{russian}')
        cover_end = preamble.index(r'\section*{Об этой сборке}')
        about_end = preamble.index(r'\tableofcontents')
        footer = tex(self.config['footer'])
        self.images = self.output / 'images'
        self.output.mkdir(parents=True, exist_ok=False)
        self.images.mkdir(exist_ok=False)
        self.writer = ProjectWriter(self.output, self.config['output_stem'] + '.tex',
                                    self.hierarchy)
        self.writer.part('tex/preamble.tex', 'preamble',
                         preamble[:preamble_end] + r'\manualfooter{' + footer + '}\n')
        self.writer.root('\\begin{document}\n')
        self.writer.part('tex/frontmatter/cover.tex', 'cover', preamble[preamble_end:cover_end])
        self.writer.part('tex/frontmatter/about.tex', 'about', preamble[cover_end:about_end])
        self.writer.part('tex/frontmatter/contents.tex', 'contents', preamble[about_end:])
        if self.config.get('accepted_revision_questions'):
            (self.output / 'source-questions.json').write_text(json.dumps(self.questions, ensure_ascii=False, indent=2) + '\n')
            revision_acceptance = self.inputs.path(self.config['accepted_revision_questions'])
            shutil.copyfile(revision_acceptance, self.output / revision_acceptance.name)
        else:
            shutil.copyfile(self.inputs.base_dir / 'source-questions.json', self.output / 'source-questions.json')
        for path in (self.inputs.acceptance_path, STYLE, AUTHOR):
            shutil.copyfile(path, self.output / path.name)

    def remember(self, path):
        self.manifest['inputs'][relative(path)] = digest(path)

    def field(self, pointer, text, representation='text', *, preserve_lines=False, **extra):
        if pointer in self.recorded:
            raise ValueError(f'Duplicate field: page {self.page} {pointer}')
        self.recorded.add(pointer)
        item = {'page': self.page, 'pointer': pointer, 'text': text, 'source_blocked': pointer in self.blocked,
                'display_text': display_text(text), 'representation': representation, **extra}
        self.manifest['fields'].append(item)
        if text != display_text(text):
            self.manifest['normalizations'].append({'page': self.page, 'pointer': pointer,
                                                   'before': text, 'after': display_text(text),
                                                   'reason': 'Nonprinting BEL/control line-end presentation only; native JSON unchanged.'})
        return self._field_content(pointer, text, representation, preserve_lines=preserve_lines)

    def _field_content(self, pointer, text, representation='text', *, preserve_lines=False):
        """Format a physical placement without recording the native field again."""
        lines = display_text(text).split('\n') if preserve_lines else [display_text(text)]
        result = r'\par '.join(styled(line) for line in lines)
        if pointer in self.blocked and representation in ('text', 'index_entry'):
            result += rf'\fieldnote{{{self.page}}}'
        return result

    def footer_field(self, pointer, text, source_text, **extra):
        ref = '#' + pointer.removesuffix('/text')
        evidence = (self.presentation['pages'][str(self.page)]['footers'].get(ref) if self.presentation else None)
        if self.presentation and evidence is None:
            raise ValueError(f'Unreviewed footer: {self.page} {ref}')
        rendered = evidence['rendered_text'] if evidence else footer_display_text(source_text, text)
        self.field(pointer, text, 'running_footer', rendered_text=rendered,
                   presentation_rule='omit_source_footer_counter', **extra)
        return styled(rendered)

    def graphic(self, ref, *, cell=False, part=None):
        node = self.nodes[ref]
        image = node['image']
        path = (self.directory / image['uri']).resolve()
        # Native references must stay inside the selected immutable page directory.
        path.relative_to(self.directory.resolve())
        sha = digest(path)
        name = f'images/{sha}{path.suffix.lower()}'
        target = self.output / name
        if not target.exists():
            shutil.copyfile(path, target)
        if digest(target) != sha:
            raise ValueError(f'Image copy differs: {path}')
        parts = getattr(self, 'tool_image_parts', {}).get(ref)
        if parts:
            part = part or ('icon' if cell else 'figure0')
            derivative = render_image_crop(path, self.output, name, parts['crops'][part])
        else:
            if part is not None:
                raise ValueError(f'Unknown image part: {self.page} {ref} {part}')
            derivative = render_image_copy(path, self.output, name)
        key = (self.page, ref)
        if key not in self.assets_seen:
            self.assets_seen.add(key)
            record = {'page': self.page, 'ref': ref, 'source': relative(path),
                      'copy': name, 'sha256': sha, 'native_image': image}
            record.update({'part_plan': parts, 'render_parts': []} if parts else derivative)
            self.manifest['images'].append(record)
            self.image_records[key] = record
        if parts:
            record = self.image_records[key]
            if any(item['part'] == part for item in record['render_parts']):
                raise ValueError(f'Image crop rendered twice: {self.page} {ref} {part}')
            record['render_parts'].append({'part': part, **derivative})
        name = derivative.get('render_copy', name)
        size = derivative['render_derivative']['size'] if parts else [image['size']['width'], image['size']['height']]
        width, height = (value / image.get('dpi', 144) * 25.4 for value in size)
        if cell:
            max_height = min(height, 32 if height > 15 else 10)
            return rf'\includegraphics[width=\linewidth,height={max_height}mm,keepaspectratio]{{{name}}}'
        max_width = min(width, 182 if not self.columns else 85)
        max_height = 225 if not self.columns else 95
        return rf'\includegraphics[width={max_width:.3f}mm,height={max_height}mm,keepaspectratio]{{{name}}}'

    def cell_graphic(self, ref, planned_labels):
        result = self.graphic(ref, cell=True)
        labels = []
        for child in planned_labels:
            node = self.nodes[child]
            navigation = self.add_toc(node) if child not in self.seen else ''
            self.seen.add(child)
            pointer = child[1:] + '/text'
            caption = (self._field_content(pointer, node['text']) if pointer in self.recorded
                       else self.field(pointer, node['text'], rendered_in_picture_cell=ref))
            labels.append(navigation + caption)
        if labels:
            result += r'\par{\fontsize{7}{9}\selectfont ' + fragments(
                item for i, label in enumerate(labels) for item in (('; ' if i else ''), label)) + '}'
        return result + self.picture_group_text(ref, 'after')

    def add_toc(self, node):
        boundaries = []
        for entry in getattr(self, 'navigation', {}).get((self.page, node.get('self_ref')), []):
            command = (r'\Needspace{5\baselineskip}'
                       + rf'\manualanchor{{{navigation_label(entry)}}}'
                       + rf'\addcontentsline{{toc}}{{{entry["level"]}}}{{{tex(entry["title"])}}}' + '\n')
            if entry['synthetic']:
                command += r'\blockhead{' + tex(entry['title']) + '}\n'
            boundaries.append(Boundary(entry, command))
        return Fragment(*boundaries)

    def table(self, node):
        table_ref = node['self_ref']
        embedded = []
        def table_text(value):
            embedded.extend(events(Fragment(value).parts))
            return fragment_text(value)
        original_data = node['data']
        image_cells = {}
        actions = []
        associated = self.table_images.get(table_ref, [])
        for entry in associated:
            position = (entry.get('row', 0), entry.get('col', 0))
            image_cells.setdefault(position, {'tex': '', 'row_span': entry.get('row_span', 1),
                                              'col_span': entry.get('col_span', 1)})
            actions.append((position, 0, 'image', entry))
        for row in getattr(self, 'source_tool_rows', []):
            if row.get('table_ref') == table_ref:
                position = (row['row'], row['col'])
                if position in image_cells:
                    raise ValueError(f'Two tool icons occupy one native cell: {self.page}, {table_ref}, {position}')
                image_cells[position] = {'tex': '', 'row_span': 1, 'col_span': 1}
                actions.append((position, 0, 'source_tool', row))
        presentation_node = node
        extension = self.appended_columns.get(table_ref)
        if extension:
            presentation_node = deepcopy(node)
            presentation_node['data']['num_cols'] += 1
            for entry in extension['pictures']:
                position = (entry['row'], extension['column_index'])
                image_cells.setdefault(position, {'tex': '', 'row_span': entry.get('row_span', 1),
                                                  'col_span': 1})
                actions.append((position, 0, 'appended_image', entry))
        # Caption retention follows the original image-preparation order and
        # entry state, independently of first physical navigation consumption.
        planned_seen = set()
        planned_labels = {}
        for index, entry in enumerate(associated + (extension['pictures'] if extension else [])):
            ref = entry['picture_ref']
            planned_seen.add(ref)
            labels = []
            if not (index < len(associated) and (entry.get('kind') == 'source_verified_hand_cell'
                                                or ref in getattr(self, 'tool_image_parts', {}))):
                for child in child_refs(self.nodes[ref]):
                    if (child.startswith('#/texts/') and not child_refs(self.nodes[child])
                            and child not in self.seen and child not in planned_seen
                            and child not in self.deferred_texts):
                        labels.append(child)
                        planned_seen.add(child)
            planned_labels[id(entry)] = labels
        rich_children = {}
        def cell_body(cell, index):
            pointer = table_ref[1:] + f'/data/table_cells/{index}/text'
            evidence = getattr(self, 'cell_image_text', {}).get('#' + pointer.removesuffix('/text'))
            if evidence:
                self.field(pointer, cell['text'], 'image_internal_text',
                           evidence=evidence, picture_ref=evidence['picture_ref'])
                return ''
            body = self.field(pointer, cell['text'], preserve_lines=True)
            marked = pointer in self.blocked
            if cell.get('ref'):
                ref = cell['ref'].get('$ref', cell['ref'].get('cref'))
                rich_node = self.nodes[ref]
                if rich_node['text'] != cell['text']:
                    raise ValueError(f'Rich cell/node disagreement: {self.page} {pointer}')
                if ref not in self.seen:
                    body = self.add_toc(rich_node) + body
                self.seen.add(ref)
                alias = ref[1:] + '/text'
                if alias in self.blocked and pointer not in self.blocked:
                    body += rf'\fieldnote{{{self.page}}}'
                    marked = True
                if alias not in self.recorded:
                    self.field(alias, rich_node['text'], 'rich_cell_alias', rendered_pointer=pointer)
                rich_children[index] = child_refs(rich_node)
            aliases = getattr(self, 'table_duplicate_targets', {}).get(pointer, [])
            if not marked and any(alias in self.blocked for alias in aliases):
                body += rf'\fieldnote{{{self.page}}}'
            return table_text(body)

        for index, cell in enumerate(original_data['table_cells']):
            position = (cell['start_row_offset_idx'], cell['start_col_offset_idx'])
            actions.append((position, 1, 'native', index))
        # Render once in physical order: both consumption state and atomic
        # navigation metadata must describe the same first visible occurrence.
        cell_bodies = {}
        for position, _, kind, payload in sorted(actions, key=lambda action: (action[0], action[1])):
            if kind == 'native':
                cell_bodies[payload] = cell_body(original_data['table_cells'][payload], payload)
                continue
            if kind == 'source_tool':
                graphic = self.source_tool_graphic(payload)
            else:
                ref = payload['picture_ref']
                self.seen.add(ref)
                graphic = (self.graphic(ref, cell=True)
                           if kind == 'image' and (payload.get('kind') == 'source_verified_hand_cell'
                                                   or ref in getattr(self, 'tool_image_parts', {}))
                           else self.cell_graphic(ref, planned_labels[id(payload)]))
            overlay = image_cells[position]
            if overlay['tex']:
                overlay['tex'] += r'\par '
            overlay['tex'] += table_text(graphic)

        breakable = not self.columns and (original_data['num_rows'] > 5 or not associated)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            result = render_table(presentation_node, lambda cell, index: cell_bodies[index],
                                  breakable=breakable, image_cells=image_cells)
        self.manifest['layout_warnings'].extend({'page': self.page, 'ref': table_ref, 'message': str(w.message)} for w in caught)
        self.manifest['tables'].append({'page': self.page, 'ref': table_ref, 'rows': original_data['num_rows'],
                                       'cols': original_data['num_cols'], 'breakable': breakable,
                                       'image_cells': associated, 'appended_image_column': extension,
                                       'cells': [{k: c[k] for k in ('start_row_offset_idx', 'end_row_offset_idx',
                                                   'start_col_offset_idx', 'end_col_offset_idx', 'row_span', 'col_span',
                                                   'column_header', 'row_header', 'row_section')} for c in original_data['table_cells']]})
        picture_refs = list(dict.fromkeys(entry['picture_ref'] for entry in associated))
        before = ''.join(self.figure_parts(ref) for ref in picture_refs)
        after = ''.join(self.figure_parts(ref, after=True) for ref in picture_refs)
        result = before + '\n\\par\n' + result + '\n\\par\n' + after
        if (before or after) and not breakable:
            result = r'\manualcompactblock{' + result + '}\n'
        result = atomic(result, embedded=embedded)
        for entry in associated + (extension['pictures'] if extension else []):
            for child in child_refs(self.nodes[entry['picture_ref']]):
                if child != table_ref:
                    result += self.render(child)
        children = child_refs(node) + [child for index in range(len(original_data['table_cells']))
                                      for child in rich_children.get(index, ())]
        for child in dict.fromkeys(children):
            result += self.render(child)
        return result

    def tool_row(self, graphic, refs):
        refs = [refs] if isinstance(refs, str) else refs
        label = fragments(item for i, ref in enumerate(refs)
                          for item in ((r'\par ' if i else ''), self.text_inline(ref)))
        return atomic(r'\par\Needspace{16mm}\begin{tblr}{width=\linewidth,colspec={Q[10mm,c,m] X[l,m]},'
                      r'hlines,vlines,cells={font=\fontsize{9}{11}\selectfont},rowsep=1pt}' + '\n'
                      + graphic + ' & ' + label + r' \\' + '\n\\end{tblr}\\par\n')

    def figure_parts(self, ref, *, after=False):
        parts = getattr(self, 'tool_image_parts', {}).get(ref, {}).get('crops', {})
        return ''.join('\n\\par\\Needspace{16mm}{\\centering ' + self.graphic(ref, part=part) + '\\par}\n'
                       for part, bounds in parts.items()
                       if part != 'icon' and (bounds[1] >= parts['icon'][3]) == after)

    def source_tool_graphic(self, row):
        """Recover only a proven hand icon omitted from native picture inventory."""
        evidence = row['evidence']
        source = REPO / evidence['source_raster']['path']
        sha = evidence['source_raster']['sha256']
        name = f'images/{sha}{source.suffix.lower()}'
        target = self.output / name
        if not target.exists():
            shutil.copyfile(source, target)
        if digest(target) != sha:
            raise ValueError(f'Source tool raster copy differs: {source}')
        if any(item['id'] == row['id'] for item in self.manifest['source_tool_images']):
            raise ValueError(f'Source tool icon rendered twice: {row["id"]}')
        derivative = render_image_crop(source, self.output, name, row['crop'])
        self.manifest['source_tool_images'].append({
            'id': row['id'], 'page': self.page, 'source': relative(source), 'sha256': sha,
            'copy': name, 'plan': row, **derivative})
        return (r'\includegraphics[width=\linewidth,height=10mm,keepaspectratio]{'
                + derivative['render_copy'] + '}')

    def picture(self, node):
        ref = node['self_ref']
        if ref in self.picture_tables:
            return fragments(self.render(table) for table in self.picture_tables[ref])
        special = self.special_tools.get(ref)
        if special:
            graphic = self.graphic(ref, cell=True)
            rows = []
            for refs in special['rows']:
                rows.append(fragments(item for i, text_ref in enumerate(refs)
                                      for item in ((' ' if i else ''), self.text_inline(text_ref))))
            result = atomic(r'\par\Needspace{36mm}\begin{tblr}{width=\linewidth,colspec={X[1,c,m] X[2,l,m]},'
                            r'hlines,vlines,cell{1}{1}={r=2}{},cells={font=\fontsize{8.5}{10.5}\selectfont}}' + '\n'
                            + graphic + ' & ' + rows[0] + r' \\' + '\n & ' + rows[1] + r' \\' + '\n\\end{tblr}\\par\n')
        elif ref in self.tool_rows:
            result = (self.figure_parts(ref) + self.tool_row(self.graphic(ref, cell=True), self.tool_rows[ref])
                      + self.figure_parts(ref, after=True))
        else:
            result = '\n\\par\\Needspace{16mm}{\\centering ' + self.graphic(ref) + '\\par}\n'
        groups = getattr(self, 'picture_text_groups', {}).get(ref, [])
        result = (self.picture_group_text(ref, 'before') + result
                  + self.picture_group_text(ref, 'after'))
        children = [child for child in child_refs(node) if child not in self.seen]
        label_columns = (not self.columns and len(children) >= 20
                         and all(child.startswith('#/texts/') and not child_refs(self.nodes[child])
                                 for child in children))
        if label_columns:
            result += (r'\par\blockhead{Подписи к изображению:}'
                       + '\n{\\fontsize{8}{9.5}\\selectfont\\begin{multicols}{3}\\raggedcolumns\n')
        for child in child_refs(node):
            result += self.render(child)
        if label_columns:
            result += '\\end{multicols}}\n'
        if (ref in getattr(self, 'tool_image_parts', {}) or groups) and all(
                child.startswith('#/texts/') and not child_refs(self.nodes[child])
                for child in children):
            result = atomic(r'\manualcompactblock{' + result + '}\n')
        return result

    def picture_group_text(self, ref, position):
        paragraphs = []
        for group in getattr(self, 'picture_text_groups', {}).get(ref, []):
            if group['position'] != position:
                continue
            refs = group['text_refs']
            metadata = {'picture_ref': ref, 'position': position,
                        'text_refs': refs, 'evidence': group['evidence']}
            rendered = [self.text_inline(text_ref, picture_text_group=metadata) for text_ref in refs]
            if all(self.nodes[text_ref]['label'] == 'list_item' for text_ref in refs):
                paragraphs.extend(self.paragraph(self.nodes[text_ref], fragment)
                                  for text_ref, fragment in zip(refs, rendered))
            else:
                paragraphs.append('\\par ' + fragments(
                    item for i, fragment in enumerate(rendered)
                    for item in ((' ' if i else ''), fragment)) + '\\par\n')
        return fragments(paragraphs)

    def text_inline(self, ref, **metadata):
        if ref in self.seen:
            raise ValueError(f'Inline text consumed twice: {self.page} {ref}')
        node = self.nodes[ref]
        if not ref.startswith('#/texts/') or child_refs(node):
            raise ValueError(f'Unsupported inline text: {self.page} {ref}')
        self.seen.add(ref)
        return self.add_toc(node) + self.field(ref[1:] + '/text', node['text'], **metadata)

    def render(self, ref, *, warning_body=False):
        if ref not in self.seen and ref in getattr(self, 'source_tool_triggers', {}):
            row = self.source_tool_triggers[ref]
            return self.tool_row(self.source_tool_graphic(row), row['text_refs'])
        if ref in self.seen or ref in self.deferred_texts or (ref in self.deferred_warning_refs and not warning_body):
            return ''
        self.seen.add(ref)
        node = self.nodes[ref]
        if ref.startswith('#/tables/'):
            return self.add_toc(node) + self.table(node)
        if ref.startswith('#/pictures/'):
            return self.add_toc(node) + self.picture(node)
        if ref.startswith('#/texts/'):
            content = self.field(ref[1:] + '/text', node['text'])
            label = node['label']
            navigation = self.add_toc(node)
            if label == 'section_header' or ref in self.warning_groups:
                if ref in self.warning_groups:
                    body = fragments(self.render(child, warning_body=True) for child in self.warning_groups[ref])
                    result = atomic(rf'\manualwarning{{{self.warning_styles[ref]}}}{{{content}}}{{' + body + '}\n')
                else:
                    chapter = any(entry['level'] == 'section' for entry in self.navigation.get((self.page, ref), []))
                    heading = 'sectionhead' if chapter else ('procedurehead' if re.match(r'^\d+(?:\.\d+)*\.?\s', node['text']) else 'blockhead')
                    result = '\\' + heading + '{' + content + '}\n'
            elif label in ('page_header', 'page_footer'):
                # Unproved furniture remains visible native body content, including blockers.
                result = '\\par ' + content + '\\par\n'
            elif re.match(r'^(?:Рис\.|Fig\.)\s*\d', node['text']):
                result = r'\manualfigurelabel{' + content + '}\n'
            elif label == 'caption':
                result = r'\nopagebreak{\fontsize{8}{10}\selectfont\bfseries ' + content + '}\\par\n'
            else:
                result = self.paragraph(node, content)
            return navigation + result + fragments(self.render(child) for child in child_refs(node))
        return self.add_toc(node) + fragments(self.render(child) for child in child_refs(node))

    @staticmethod
    def paragraph(node, content):
        marker = node.get('marker', '') if node['label'] == 'list_item' else ''
        if marker and not node['text'].lstrip().startswith(marker):
            return atomic(r'\manualstep{' + tex(marker) + '}{' + content + '}\n')
        return '\\par ' + content + '\\par\n'

    def page_mapping(self, n):
        return self.mapping.get('pages', {}).get(str(n), {})

    def build_page(self, n):
        self.page = n
        self.directory = self.inputs.directory(n)
        self.doc = self.inputs.documents[n]['ru']
        en = self.inputs.documents[n]['en']
        base_row = self.base['pages'][str(n)]
        presentation = self.presentation['pages'][str(n)] if self.presentation else None
        self.nodes = {node['self_ref']: node for key in ('texts', 'tables', 'pictures', 'groups') for node in self.doc[key]}
        self.nodes.update({'#/body': self.doc['body'], '#/furniture': self.doc['furniture']})
        self.recorded, self.seen = set(), set()
        self.blocked = base_row.get('source_blocked_pointers', {})
        excluded = source_contents_evidence(en)
        blank = presentation['blank'] if presentation else blank_page_evidence(en)
        explicit = self.mapping.get('additional_contents_exclusions', [])
        extra = next((entry for entry in explicit if entry.get('physical_page') == n), None)
        if excluded or extra or blank:
            representation = 'excluded_blank_page' if blank else 'excluded_source_contents'
            self.manifest['excluded_pages'].append({'physical_page': n, 'source_en': relative(self.directory / 'en.json'),
                                                    'representation': representation, 'evidence': excluded or extra or blank})
            for pointer, text in native_fields(self.doc).items():
                self.field(pointer, text, representation)
            return
        pm = self.page_mapping(n)
        self.tool_rows = pm.get('tool_rows', {})
        self.tool_image_parts = pm.get('tool_image_parts', {})
        self.source_tool_rows = pm.get('source_tool_rows', [])
        self.source_tool_triggers = {row['text_refs'][0]: row for row in self.source_tool_rows if row.get('text_refs')}
        self.special_tools = pm.get('special_tool_blocks', {})
        self.table_text_duplicates = pm.get('table_text_duplicates', {})
        self.table_duplicate_targets = defaultdict(list)
        for ref, proof in self.table_text_duplicates.items():
            self.table_duplicate_targets[proof['cell_pointers'][0]].append(ref[1:] + '/text')
        self.picture_text_groups = defaultdict(list)
        for group in pm.get('picture_text_groups', []):
            self.picture_text_groups[group['picture_ref']].append(group)
        wm = self.warning_map.get('pages', {}).get(str(n), {})
        self.warning_groups = {**pm.get('warning_groups', {}), **wm.get('warning_groups', {})}
        en_texts = {node['self_ref']: node['text'] for node in en['texts']}
        self.warning_styles = {}
        for ref in self.warning_groups:
            category = en_texts[ref].strip().casefold()
            if category not in {'warning', 'caution', 'note'}:
                raise ValueError(f'Unknown source warning category: {n}, {ref}, {category}')
            self.warning_styles[ref] = category
        self.deferred_warning_refs = {ref for refs in self.warning_groups.values() for ref in refs}
        self.deferred_texts = {ref for refs in self.tool_rows.values()
                               for ref in ([refs] if isinstance(refs, str) else refs)}
        self.deferred_texts.update(ref for block in self.special_tools.values()
                                  for refs in block['rows'] for ref in refs)
        self.deferred_texts.update(ref for row in self.source_tool_rows for ref in row.get('text_refs', [])[1:])
        self.deferred_texts.update(self.table_text_duplicates)
        self.deferred_texts.update(ref for group in pm.get('picture_text_groups', []) for ref in group['text_refs'])
        self.table_images = defaultdict(list)
        self.picture_tables = defaultdict(list)
        for key in ('native_table_layouts', 'native_table_nonblank_images'):
            entries = pm.get(key, []) + wm.get(key, [])
            for entry in entries:
                self.table_images[entry['table_ref']].append(entry)
                self.picture_tables[entry['picture_ref']].append(entry['table_ref'])
        page_height = next(iter(self.doc['pages'].values()))['size']['height']
        def image_order(entry):
            box = self.nodes[entry['picture_ref']]['prov'][0]['bbox']
            top = box['t'] if box['coord_origin'] == 'TOPLEFT' else page_height - box['t']
            return entry['row'], entry['col'], top, box['l']
        for entries in self.table_images.values():
            entries.sort(key=image_order)
        self.appended_columns = {entry['table_ref']: entry for entry in pm.get('appended_image_columns', [])}
        for table, entry in self.appended_columns.items():
            for picture in entry['pictures']:
                self.picture_tables[picture['picture_ref']].append(table)
        self.columns = not any(t['data']['num_cols'] > 3 or t['data']['num_rows'] > 6 or
                               max((len(c['text']) for c in t['data']['table_cells']), default=0) > 330
                               for t in self.doc['tables'])
        if any(p['image']['size']['width'] > 850 and
               (len(child_refs(p)) > 15 or p['image']['size']['height'] > 950) for p in self.doc['pictures']):
            self.columns = False
        landscape = any(t['data']['num_cols'] > 7 for t in self.doc['tables'])
        if landscape:
            self.columns = False
        divider = presentation['divider'] if presentation else divider_evidence(en)
        if divider:
            self.columns = False
            self.manifest['presentation']['dividers'].append({'page': n, **divider})
        footer_texts = []
        for source_node in en['texts']:
            evidence = (presentation['footers'].get(source_node['self_ref']) if presentation
                        else footer_evidence(source_node, en))
            if evidence:
                ref = source_node['self_ref']
                node = self.nodes[ref]
                content = self.footer_field(ref[1:] + '/text', node['text'], source_node['text'], evidence=evidence)
                if content:
                    footer_texts.append(content)
                self.seen.add(ref)
                self.manifest['presentation']['footers'].append({'page': n, 'ref': ref, **evidence})
        protected = self.deferred_texts | set(self.warning_groups)
        protected.update(ref for row in self.source_tool_rows for ref in row.get('text_refs', []))
        protected.update('#' + pointer.removesuffix('/text') for pointer in self.blocked
                         if not presentation or not presentation['image_text'].get(
                             '#' + pointer.removesuffix('/text'), {}).get('source_blocker_preserved'))
        protected.update(ref for (page, ref) in self.navigation if page == n)
        def protect_tree(ref):
            protected.add(ref)
            for child in child_refs(self.nodes[ref]):
                protect_tree(child)
        for refs in self.warning_groups.values():
            for ref in refs:
                protect_tree(ref)
        image_decisions = presentation['image_text'] if presentation else image_text_evidence(en, protected)
        self.cell_image_text = {}
        for ref, evidence in image_decisions.items():
            if ref in protected:
                raise ValueError(f'Presentation suppresses protected field: {n} {ref}')
            if ref.startswith('#/tables/'):
                self.cell_image_text[ref] = evidence
            else:
                self.seen.add(ref)
                self.field(ref[1:] + '/text', self.nodes[ref]['text'], 'image_internal_text', evidence=evidence,
                           picture_ref=evidence['picture_ref'])
            self.manifest['presentation']['image_text'].append({'page': n, 'ref': ref, **evidence})
        for ref, evidence in self.table_text_duplicates.items():
            self.seen.add(ref)
            self.field(ref[1:] + '/text', self.nodes[ref]['text'], 'table_text_duplicate',
                       rendered_pointers=evidence['cell_pointers'], evidence=evidence)
        self.manifest['physical_pages'].append(n)
        self.manifest['pages'].append({'physical_page': n, 'input_directory': relative(self.directory),
                                       'overlay': n in self.overlay['target_pages'], 'columns': 2 if self.columns else 1,
                                       'landscape': landscape, 'mapping': pm,
                                       'source_blocked_fields': len(self.blocked)})
        self.writer.begin_page(n)
        label = r'\manualanchor{src' + str(n) + '}'
        note = rf'\hyperref[notes-src{n}]{{Замечания переводчика: †.}}' if self.blocked else ''
        footer = r'\par '.join(footer_texts) if footer_texts else tex(self.config['footer'])
        self.writer.write(r'\manualfooter{' + footer.replace('650 ', r'650 \manualsep\ ') + '}\n')
        self.writer.write(('\\begin{manuallandscape}\n' if landscape else '') + label + '\n' + rf'\sourcehead{{{n}}}{{{note}}}' + '\n')
        if self.columns:
            self.writer.write('\\begin{multicols}{2}\n\\raggedcolumns\n')
        if divider:
            if not presentation:
                for node in en['texts']:
                    if node['label'] == 'page_header':
                        self.writer.write(self.render(node['self_ref']))
            titles = []
            for ref in divider['refs']:
                self.seen.add(ref)
                self.writer.write(self.add_toc(self.nodes[ref]))
                titles.append(self.field(ref[1:] + '/text', self.nodes[ref]['text']))
            self.writer.write(r'\vspace*{\fill}{\centering\manualdisplay\fontsize{19}{23}\selectfont\bfseries '
                              + r'\par '.join(titles) + '\\par}\\vfill\\null\n')
        self.writer.write(self.render('#/body') + self.render('#/furniture'))
        # Native children of furniture/title nodes still need their own traversal.
        for ref in self.nodes:
            if ref not in self.seen:
                self.writer.write(self.render(ref))
        if self.columns:
            self.writer.write('\\end{multicols}\n')
        self.writer.write('\\end{manuallandscape}\n' if landscape else '\\clearpage\n')
        missing_nodes = set(self.nodes) - self.seen
        missing_fields = set(native_fields(self.doc)) - self.recorded
        if missing_nodes or missing_fields:
            raise ValueError(f'Unrendered native content on page {n}: {missing_nodes}; {missing_fields}')

    def build_index(self):
        source_pages = self.inputs.index_pages
        self.writer.fixed('tex/backmatter/index.tex', 'index', source_pages, in_flow=True)
        documents = {language: {p: self.inputs.documents[p][language] for p in source_pages}
                     for language in ('en', 'ru')}
        plan = self.inputs.index_plan
        self.manifest['index'] = plan
        self.manifest['physical_pages'].extend(source_pages)
        footer_texts = []
        rendered = {}
        for page in source_pages:
            self.page, self.recorded = page, set()
            self.blocked = self.base['pages'][str(page)].get('source_blocked_pointers', {})
            for field in plan.get('field_parts', []):
                if field['page'] == page:
                    self.field(field['pointer'], field['text'], 'index_entry_parts', rendered_parts=field['parts'])
            for category, representation in (('entries', 'index_entry'), ('source_headings', 'replaced_index_heading'),
                                             ('furniture', 'running_footer')):
                for entry in plan[category]:
                    if entry['page'] == page:
                        if category == 'furniture':
                            content = self.footer_field(entry['pointer'], entry['text'], entry['source_text'])
                            if content:
                                footer_texts.append(content)
                        else:
                            if 'part' in entry:
                                content = styled(entry['text'])
                                if entry['pointer'] in self.blocked:
                                    content += rf'\fieldnote{{{page}}}'
                            else:
                                content = self.field(entry['pointer'], entry['text'], representation)
                            if category == 'entries':
                                rendered[(page, entry['pointer'], entry.get('part'))] = content
            if self.recorded != set(native_fields(documents['ru'][page])):
                raise ValueError(f'Index field accounting incomplete: {page}')
            self.manifest['pages'].append({'physical_page': page, 'columns': 2,
                                           'landscape': False, 'shared_index_sources': list(source_pages)})
        footer = r'\par '.join(dict.fromkeys(footer_texts)) or tex(self.config['footer'])
        self.writer.write(r'\manualfooter{' + footer.replace('650 ', r'650 \manualsep\ ') + '}\n')
        for page in source_pages:
            note = rf'\hyperref[notes-src{page}]{{Замечания переводчика: †.}}' if self.notes[page] else ''
            self.writer.write(r'\manualanchor{src' + str(page) + '}\n'
                              + rf'\sourcehead{{{page}}}{{{note}}}' + '\n')
        self.writer.write('\\begin{multicols}{2}\\raggedcolumns\n')
        for group in plan['groups']:
            self.writer.write(r'\par\medskip{\bfseries ' + tex(group['group']) + r'}\par\nopagebreak' + '\n')
            for entry in plan['entries'][group['start']:group['stop']]:
                self.writer.write(rendered[(entry['page'], entry['pointer'], entry.get('part'))] + '\\par\n')
        self.writer.write('\\end{multicols}\n')
        for item in plan['pictures']:
            self.page = item['page']
            self.directory = self.inputs.directory(self.page)
            self.nodes = {item['ref']: item['node']}
            self.columns = False
            self.writer.write(self.graphic(item['ref']) + '\\par\n')
        self.writer.write('\\clearpage\n')

    def translator_notes(self):
        self.writer.fixed('tex/backmatter/translator-notes.tex', 'translator-notes')
        self.writer.write(r'\clearpage\section*{Замечания переводчика}\manualanchor{translator-notes}\addcontentsline{toc}{section}{Замечания переводчика}' + '\n')
        self.writer.write(r'\manualfooter{' + tex(self.config['footer']) + '}\n')
        self.writer.write(tex('Замечания отделены от текста производителя. Неуточнённые фрагменты ниже воспроизводят текущий русский документ; числа и единицы не исправлялись по предположению. Полные причины и идентификаторы сохранены также в сопровождающем реестре source-questions.json.') + '\\par\n')
        explicit = [
            (345, '«cub washers» прочитано как «cup washers»: в переводе — «чашеобразные шайбы». Это согласованное редакционное прочтение опечатки, а не подтверждение конструкции шайбы изготовителем.'),
            (499, 'В описании специнструмента предполагается tapper → taper. Возможное чтение: «Специнструмент для снятия наружной обоймы верхнего шарикового подшипника и наружной обоймы нижнего конического роликового подшипника рулевой колонки». Это предположение переводчика: противоречие в названиях типов подшипников исходника не устранено; не использовать его для самостоятельного выбора подшипника.'),
            (515, '«RHS ower yoke» прочитано как «RHS lower yoke»: правая сторона нижней траверсы. Прочтение lower согласовано; исходная опечатка учтена в отдельном справочнике исправлений.'),
            (251, 'Единицы N-m и исходные числа сохранены. По пояснению заказчика, значения относятся к настройке динамометрического ключа. Заголовки исходных таблиц, описывающие нагрузку пружины, не изменены; методика измерения не дополнена догадкой.'),
        ]
        if self.inputs.config_path:
            explicit = []
        if explicit:
            self.writer.write('\\subsection*{Согласованные прочтения и предположения}\n')
        previous_chapter = None
        for page, text in explicit:
            chapter = self.writer.hierarchy.chapter(page) or 'source-preface'
            if chapter != previous_chapter:
                group_path = f'tex/backmatter/editorial-notes-{chapter}-src{page}.tex'
                previous_chapter = chapter
            if page not in self.inputs.requested:
                continue
            if group_path not in self.writer.records:
                self.writer.part(group_path, 'editorial-notes-group',
                                 parent='tex/backmatter/translator-notes.tex')
            self.writer.current = group_path
            self.writer.page = page
            self.writer.write(r'\blockhead{Источник, физическая страница ' + str(page) + '}\n' + tex(text) + '\\par\n')
            self.manifest['translator_notes'].append({'physical_page': page, 'text': text, 'kind': 'editorial_note'})
        self.writer.current = 'tex/backmatter/translator-notes.tex'
        self.writer.page = None
        self.writer.write('\\subsection*{Перечень неуточнённых фрагментов}\n')
        self.writer.write(tex('Знак † относится к конкретному полю, а не обязательно ко всей инструкции. Перечень сохраняет статус ограничений исходника; исправление написания слова само по себе не разрешает связанное техническое противоречие.') + '\\par\n')
        for page in sorted(self.notes):
            if page not in self.inputs.requested or not self.notes[page]:
                continue
            chapter = self.writer.hierarchy.chapter(page) or 'source-preface'
            group_path = f'tex/backmatter/notes-{chapter}.tex'
            if group_path not in self.writer.records:
                self.writer.part(group_path, 'notes-group', parent='tex/backmatter/translator-notes.tex')
            self.writer.current = group_path
            self.writer.page = page
            title = 'Источник, физическая страница ' + str(page)
            included = page in self.manifest['physical_pages']
            heading = rf'\hyperref[src{page}]{{{title}}}' if included else tex(title + ' (исключена из основного набора)')
            self.writer.write(r'\Needspace{5\baselineskip}\manualanchor{notes-src' + str(page) + '}\n'
                              + r'\blockhead{' + heading + '}\n')
            values = native_fields(self.inputs.documents[page]['ru'])
            entries = []
            for question in self.notes[page]:
                fields = [{'pointer': question['pointer']}] if 'pointer' in question else question['fields']
                for field in fields:
                    pointer = field['pointer']
                    text = values[pointer]
                    reason = question.get('reason') or field.get('reason') or self.base['pages'][str(page)]['source_blocked_pointers'][pointer]
                    record = {'id': question.get('id'), 'pointer': pointer, 'text': text, 'reason': reason,
                              'status': 'source_blocked'}
                    entries.append(record)
                    self.writer.write(tex(pointer) + '\\par\n' + styled(text or '[Пустое поле исходника]') + '\\par\n'
                                      + tex('Причина: ' + reason) + '\\par\\medskip\n')
            self.manifest['translator_notes'].append({'physical_page': page, 'kind': 'source_block_register',
                                                     'excluded_source': not included, 'fields': entries})
        self.writer.current = 'tex/backmatter/translator-notes.tex'
        self.writer.page = None
        self.writer.write('\\clearpage\n')

    def inventory_images(self):
        rendered = {(item['page'], item['ref']): item for item in self.manifest['images']}
        excluded = {item['physical_page']: item for item in self.manifest['excluded_pages']}
        omitted = {(item['page'], item['ref']): item for item in self.manifest.get('index', {}).get('omitted_pictures', [])}
        inventory = []
        for page in self.inputs.requested:
            for pointer, image in native_images(self.inputs.documents[page]['ru']).items():
                path = (self.inputs.directory(page) / image['uri']).resolve()
                sha = digest(path)
                name = f'images/{sha}{path.suffix.lower()}'
                target = self.output / name
                if not target.exists():
                    shutil.copyfile(path, target)
                if digest(target) != sha:
                    raise ValueError(f'Native image reference copy differs: {page}, {pointer}')
                ref = '#' + pointer.removesuffix('/image')
                shown = rendered.get((page, ref))
                if shown:
                    role, reason = 'rendered_picture', 'Native picture rendered; meaningful children are independently accounted as native fields.'
                elif pointer.startswith('/pages/'):
                    role, reason = 'page_reference_evidence', 'Full-page native raster retained as reference; native text/tables/pictures are reflowed rather than duplicating the source page.'
                elif pointer.startswith('/tables/'):
                    role, reason = 'native_table_reconstruction', 'Native table cells and spans are rendered; redundant table crop retained as reference.'
                elif page in excluded:
                    role, reason = excluded[page]['representation'], 'Whole source page explicitly excluded with manifest evidence; native image copy retained.'
                elif (page, ref) in omitted:
                    role, reason = 'replaced_index_heading', omitted[(page, ref)]['reason']
                else:
                    raise ValueError(f'Unaccounted native image reference: {page}, {pointer}')
                inventory.append({'page': page, 'pointer': pointer, 'languages': ['en', 'ru'], 'native_image': image,
                                  'source': relative(path), 'copy': name, 'sha256': sha, 'role': role, 'reason': reason})
        self.manifest['native_image_refs'] = inventory
        self.manifest['native_image_ref_count'] = len(inventory)

    def build(self):
        for page in self.inputs.requested:
            if self.inputs.index_pages and page == min(self.inputs.index_pages):
                self.build_index()
            elif page not in self.inputs.index_pages:
                self.build_page(page)
        self.navigation_seen = self.writer.emitted
        if self.navigation_seen != self.inputs.entries:
            raise ValueError('Navigation entries were not emitted once in source order')
        self.translator_notes()
        self.inventory_images()
        expected = sum(len(native_fields(self.inputs.documents[n]['ru'])) for n in self.inputs.requested)
        if expected != len(self.manifest['fields']):
            raise ValueError('Native field ledger incomplete')
        self.manifest['native_field_count'] = expected
        self.manifest['field_representations'] = dict(__import__('collections').Counter(f['representation'] for f in self.manifest['fields']))
        self.manifest['image_count'] = len(self.manifest['images'])
        self.writer.root('\\end{document}\n')
        self.manifest['tex_project'] = self.writer.manifest()
        (self.output / 'layout-manifest.json').write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({k: self.manifest[k] for k in ('native_field_count', 'field_representations', 'image_count')}, ensure_ascii=False))
        print(f'Included source pages: {len(self.manifest["physical_pages"])}; excluded source pages: {len(self.manifest["excluded_pages"])}')
        print(self.output / (self.config['output_stem'] + '.tex'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--config', type=Path, help='Source-specific publication configuration; default is historical Bear.')
    parser.add_argument('--pages', help='Pilot physical source IDs/ranges, e.g. 1,13,707-708; omitted means full source.')
    args = parser.parse_args()
    Assembly(args.output, args.config, args.pages).build()


if __name__ == '__main__':
    main()
