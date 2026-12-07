"""Check the complete generated PDF against its native-field/image ledger."""
from __future__ import annotations

import argparse
import ctypes
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import stat
import unicodedata
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import pypdfium2 as pdfium
from PIL import Image, ImageDraw
from scripts.manual_images import image_encoding, save_webp
from scripts.manual_latex import source_contents_evidence
from scripts.manual_presentation import blank_page_evidence, divider_evidence, footer_evidence, footer_display_text, image_text_evidence
from scripts.manual_index import build_index_plan
from scripts.build_full_manual_pdf import PublicationInputs, display_text, native_images
from scripts.manual_latex_project import navigation_label

LIGATURES = str.maketrans({'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬀ': 'ff', 'ﬃ': 'ffi', 'ﬄ': 'ffl'})
SOURCE = re.compile(r'Источник:\s*физическая\s*страница\s*(\d+)\.')
INLINE = re.compile(r'\((?:[a-z](?:\s*[,–-]\s*[a-z])*|M\d+(?:[.,]\d+)?(?:\s*[x×]\s*\d+(?:[.,]\d+)?)*)\)')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def compact(text):
    normalized = unicodedata.normalize('NFC', text).translate(LIGATURES)
    return re.sub(r'\s+', '', normalized.replace('\u00ad', '').replace('†', ''))


def find_field(text, raw_pdf_text):
    needle = compact(text)
    # PDFium uses U+FFFE for hyphens it classifies as discretionary.
    haystack = compact(raw_pdf_text).replace('\ufffe', '')
    if needle in haystack:
        return True
    # Distinguish discretionary end-line hyphens from literal source minus signs.
    marked = compact(re.sub(r'[-\u00ad]\r?\n', '\ufff0', raw_pdf_text))
    pattern = []
    for index, char in enumerate(needle):
        pattern.append('(?:-|\ufffe|\ufff0)' if char == '-' else re.escape(char))
        if index + 1 < len(needle) and char.isalpha() and needle[index + 1].isalpha():
            pattern.append('(?:\ufffe|\ufff0)?')
    return re.search(''.join(pattern), marked) is not None


def body_text(text, pdf_page, footers=(), *, page_number_offset=-1,
              header='ROYAL ENFIELD / BEAR 650 РУКОВОДСТВО ПО ОБСЛУЖИВАНИЮ'):
    """Strip running furniture only at page edges, never digits inside native data."""
    if header:
        text = re.sub(r'^' + re.escape(header) + r'\s*', '', text)
    text = re.sub(r'(?:^|\s)' + str(pdf_page + page_number_offset) + r'\s*$', '', text)
    remaining = list(footers)
    # PDFium can reverse the order of separate footer fields on rotated pages.
    while remaining:
        for index, footer in enumerate(remaining):
            pattern = r'(?:^|\s)' + r'\s+'.join(re.escape(word) for word in footer.split()) + r'\s*$'
            stripped, count = re.subn(pattern, '', text, count=1)
            if count:
                text = stripped
                remaining.pop(index)
                break
        else:
            break
    return text


def verify_render_derivative(image, output):
    """Independently compare each whole-image derivative or declared pixel crop."""
    native_path = output / image['copy']
    native_path.resolve().relative_to(output.resolve())
    if 'render_parts' in image:
        for part in image['render_parts']:
            verify_render_derivative({'copy': image['copy'], **part}, output)
        return
    if native_path.suffix.lower() != '.webp' and 'crop' not in image:
        if image.get('render_copy'):
            raise ValueError('Unexpected derivative for directly renderable native image')
        return
    target = output / image['render_copy']
    target.resolve().relative_to(output.resolve())
    if digest(target) != image['render_sha256']:
        raise ValueError('Render derivative hash mismatch')
    with Image.open(native_path) as native, Image.open(target) as rendered:
        left = native.convert('RGBA')
        if 'crop' in image:
            bounds = image['crop']
            if (len(bounds) != 4 or any(type(value) is not int for value in bounds) or
                    not (0 <= bounds[0] < bounds[2] <= native.width and
                         0 <= bounds[1] < bounds[3] <= native.height)):
                raise ValueError('Invalid native crop bounds')
            cropped = left.crop(bounds)
            left.close()
            left = cropped
        right = rendered.convert('RGBA')
        proof = {'format': 'PNG', 'mode': 'RGBA', 'size': list(left.size),
                 'rgba_sha256': hashlib.sha256(left.tobytes()).hexdigest(), 'exact_rgba_equal': True}
        matches = (rendered.format == 'PNG' and left.size == right.size and
                   left.tobytes() == right.tobytes() and image.get('render_derivative') == proof)
        left.close()
        right.close()
        if not matches:
            raise ValueError('Render derivative is not exact native RGBA')


def footer_residue(text, pdf_page, footers, *, page_number_offset=-1):
    """Only the current output counter and source-proved rendered furniture are allowed."""
    result = compact(text)
    for footer in sorted(set(footers), key=len, reverse=True):
        if footer.strip():
            result = result.replace(compact(footer), '')
    counter = str(pdf_page + page_number_offset)
    if not result.endswith(counter):
        return result or '[missing output counter]'
    return result[:-len(counter)]


def body_bottom_from_style(style_text):
    """Read the shared body boundary from the copied portrait/landscape geometry."""
    options = re.findall(r'\\(?:RequirePackage|usepackage)\[([^\]]+)\]\{geometry\}'
                         r'|\\newgeometry\{([^}]+)\}', style_text)
    margins = set()
    units = {'mm': 72 / 25.4, 'cm': 72 / 2.54, 'in': 72, 'bp': 1, 'pt': 72 / 72.27}
    for package, landscape in options:
        match = re.search(r'(?:^|,)\s*bottom\s*=\s*(\d+(?:\.\d+)?)\s*(mm|cm|in|bp|pt)\s*(?:,|$)',
                          package or landscape)
        if not match:
            raise ValueError('Every page geometry must declare an explicit bottom margin')
        margins.add(round(float(match[1]) * units[match[2]], 6))
    if len(margins) != 1 or next(iter(margins)) <= 0:
        raise ValueError('Expected one positive shared portrait/landscape bottom margin')
    return margins.pop()


def footer_band_top(page, body_bottom):
    """Use the rendered full-width footer rule, not a band that includes body glyphs."""
    if page.get_rotation():
        raise ValueError('Running footer must be horizontal on an unrotated physical page')
    rules = []
    for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_PATH]):
        left, bottom, right, top = obj.get_bounds()
        if (0 < bottom <= top < body_bottom and top - bottom <= 1
                and right - left >= page.get_width() * 0.8):
            rules.append(bottom)
    if len(rules) != 1:
        raise ValueError(f'Expected one horizontal footer rule below the body; found {len(rules)}')
    return rules[0]

def destination_location(pdf, dest):
    if not dest:
        return None
    flags = [ctypes.c_int() for _ in range(3)]
    coords = [ctypes.c_float() for _ in range(3)]
    pdfium.raw.FPDFDest_GetLocationInPage(dest, *(ctypes.byref(v) for v in flags + coords))
    return {'page': pdfium.raw.FPDFDest_GetDestPageIndex(pdf.raw, dest) + 1,
            'x': round(coords[0].value, 2) if flags[0].value else None,
            'y': round(coords[1].value, 2) if flags[1].value else None}


def named_destinations(pdf, names):
    """Read exact PDF names; TeX labels and auxiliary-file aliases are not destinations."""
    return {name: destination_location(pdf, pdfium.raw.FPDF_GetNamedDestByName(pdf.raw, name.encode('ascii')))
            for name in names}



def pdf_links(pdf, page, number):
    links = []
    position = ctypes.c_int(0)
    handle = pdfium.raw.FPDF_LINK()
    while pdfium.raw.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(handle)):
        dest = pdfium.raw.FPDFLink_GetDest(pdf.raw, handle)
        action = pdfium.raw.FPDFLink_GetAction(handle)
        action_type = pdfium.raw.FPDFAction_GetType(action) if action else 0
        if not dest and action_type == pdfium.raw.PDFACTION_GOTO:
            dest = pdfium.raw.FPDFAction_GetDest(pdf.raw, action)
        if dest:
            target = pdfium.raw.FPDFDest_GetDestPageIndex(pdf.raw, dest)
            links.append({'pdf_page': number, 'target': target + 1, 'internal': True, 'destination': destination_location(pdf, dest)})
        elif action_type != pdfium.raw.PDFACTION_URI:
            links.append({'pdf_page': number, 'target': None, 'internal': True})
    return links


def mask_tex_comments(content):
    """Hide comment text, retaining the writer's percent/newline input suffix."""
    lines = re.split(r'(\r\n|\r|\n)', content)
    for index in range(0, len(lines), 2):
        line = lines[index]
        for match in re.finditer(r'(\\*)%', line):
            if len(match[1]) % 2 == 0:
                lines[index] = line[:match.end()] + ' ' * (len(line) - match.end())
                break
    return ''.join(lines)


def verify_tex_project(output, manifest):
    """Validate only the writer's literal, publication-relative input dialect."""
    project = manifest.get('tex_project')
    if 'tex_project' not in manifest:
        return {'status': 'not_checked_legacy', 'errors': [],
                'message': 'Historical manifest: multifile TeX source integrity was not checked.'}
    errors = []
    result = {'status': 'failed', 'errors': errors}
    if not isinstance(project, dict) or project.get('schema_version') != 1:
        errors.append('Unsupported tex_project schema')
        return result
    output = Path(output).resolve()
    directory_names = {}
    input_pattern = re.compile(r'\\input\{([A-Za-z0-9_/-]+\.tex)\}%\n')
    control_pattern = re.compile(r'\\([A-Za-z]+|[^\r\n])')

    def local_path(value):
        if (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_/-]+\.tex', value)
                or any(part in ('', '.', '..') for part in value.split('/'))
                or value.startswith('/')):
            raise ValueError(f'Unsafe TeX path: {value!r}')
        parent = output
        for component in value.split('/'):
            if parent not in directory_names:
                directory_names[parent] = {entry.name for entry in parent.iterdir()}
            if component not in directory_names[parent]:
                raise ValueError(f'Missing or case-mismatched TeX path: {value}')
            parent = parent / component
            metadata = parent.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                raise ValueError(f'Symlinked TeX path: {value}')
            if (hasattr(metadata, 'st_reparse_tag')
                    and metadata.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT):
                raise ValueError(f'Directory junction in TeX path: {value}')
        return parent

    files = project.get('files')
    if not isinstance(files, list):
        errors.append('Missing TeX file inventory')
        return result
    records, graph = {}, {}
    entrypoint = project.get('entrypoint')
    for record in files:
        try:
            if not isinstance(record, dict):
                raise ValueError('Invalid TeX file record')
            path = record.get('path')
            target = local_path(path)
            if path in records:
                raise ValueError(f'Duplicate TeX file record: {path}')
            records[path] = record
            if not target.is_file():
                raise ValueError(f'Non-regular TeX file: {path}')
            payload = target.read_bytes()
            if hashlib.sha256(payload).hexdigest() != record.get('sha256'):
                errors.append(f'TeX file hash mismatch: {path}')
            content = mask_tex_comments(payload.decode('utf-8'))
            includes = []
            document_ended = False
            for control in control_pattern.finditer(content):
                if (path == entrypoint and control[1] == 'end'
                        and content.startswith(r'\end{document}', control.start())):
                    document_ended = True
                if control[1] not in ('input', 'include'):
                    continue
                if document_ended:
                    errors.append(f'TeX input after end of document: {path}')
                literal = input_pattern.match(content, control.start())
                if literal is None:
                    errors.append(f'Unsupported TeX input syntax: {path}')
                elif not document_ended:
                    includes.append(literal[1])
            if includes != record.get('inputs'):
                errors.append(f'TeX input order mismatch: {path}')
            for child in includes:
                local_path(child)
            graph[path] = includes
        except (OSError, UnicodeError, ValueError) as error:
            errors.append(str(error))
    expected = manifest.get('output_stem', 'bear650-ru') + '.tex'
    if entrypoint != expected or entrypoint not in records:
        errors.append('Missing or inconsistent TeX entrypoint')
    reached, visiting, incoming = set(), set(), defaultdict(int)

    def visit(path):
        if path in visiting:
            errors.append(f'TeX input cycle: {path}')
            return
        if path in reached:
            return
        if path not in records:
            errors.append(f'Unregistered TeX input: {path}')
            return
        reached.add(path)
        visiting.add(path)
        for child in graph.get(path, []):
            incoming[child] += 1
            if incoming[child] > 1:
                errors.append(f'Repeated TeX input: {child}')
            visit(child)
        visiting.remove(path)

    if isinstance(entrypoint, str):
        visit(entrypoint)
    if set(records) - reached:
        errors.append('Unreachable TeX files: ' + ', '.join(sorted(set(records) - reached)))
    result['status'] = 'failed' if errors else 'passed'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--render', action='store_true', help='Save selected actual PDF pages and contact sheets.')
    parser.add_argument('--render-directory', default='rendered-review')
    args = parser.parse_args()
    output = args.output.resolve()
    manifest = load(output / 'layout-manifest.json')
    errors = []
    tex_project = verify_tex_project(output, manifest)
    if tex_project['errors']:
        errors.append({'tex_project': tex_project['errors']})
        result = {'passed': False, 'tex_project': tex_project, 'errors': errors,
                  'pdf_checks': 'not_run'}
        (output / 'checks.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        raise SystemExit(1)
    if tex_project['status'] == 'not_checked_legacy':
        print(tex_project['message'])
    requested = manifest['requested_physical_pages']
    selection = ','.join(map(str, requested)) if manifest.get('mode') == 'pilot' else None
    inputs = PublicationInputs(REPO / manifest['config'] if manifest.get('config') else None, selection)
    page_number_offset = manifest.get('page_number_offset', -1)
    if type(page_number_offset) is not int or page_number_offset not in (-1, 0):
        raise ValueError('Invalid publication page_number_offset')
    if 'page_number_offset' in manifest and page_number_offset != (0 if inputs.config_path else -1):
        errors.append({'publication_configuration_mismatch': 'page_number_offset'})
    if requested != inputs.requested or manifest.get('mode') not in ('pilot', 'full'):
        errors.append({'requested_source_pages': 'invalid or incomplete shared index'})
    stem = manifest.get('output_stem', 'bear650-ru')
    if stem != inputs.config['output_stem']:
        raise ValueError('Manifest output stem disagrees with selected configuration')
    for key, actual in (('source', str(inputs.source.relative_to(REPO))), ('base_run', str(inputs.base_dir.relative_to(REPO))),
                        ('overlay', str(inputs.overlay_dir.relative_to(REPO)) if inputs.overlay_dir else None),
                        ('source_page_count', inputs.count), ('navigation', inputs.entries),
                        ('layout_mapping', inputs.config['layout_mapping']), ('warning_mapping', inputs.config['warning_mapping']),
                        ('presentation_mapping', inputs.config.get('presentation_mapping'))):
        if manifest.get(key) != actual:
            errors.append({'publication_configuration_mismatch': key})
    if any(manifest['inputs'].get(path) != sha for path, sha in inputs.paths.items()):
        errors.append({'input_binding_ledger': 'incomplete or changed'})
    if load(output / 'source-questions.json') != inputs.questions:
        errors.append({'acceptance_copy_mismatch': 'source-questions.json'})
    acceptance_paths = [inputs.acceptance_path]
    if inputs.config.get('accepted_revision_questions'):
        acceptance_paths.append(inputs.path(inputs.config['accepted_revision_questions']))
    for path in acceptance_paths:
        if digest(output / path.name) != digest(path):
            errors.append({'acceptance_copy_mismatch': path.name})
    presentation = inputs.presentation
    style = manifest.get('style')
    if style and digest(output / style['file']) != style['sha256']:
        errors.append({'stylesheet_copy_hash': 'mismatch'})
    body_bottom = body_bottom_from_style((output / style['file']).read_text())
    changed = [path for path, sha in manifest['inputs'].items() if not (REPO / path).is_file() or digest(REPO / path) != sha]
    if changed:
        errors.append({'changed_inputs': changed})
    source = REPO / manifest['source']
    if digest(source) != manifest['source_sha256']:
        errors.append({'source_pdf_hash': 'mismatch'})
    included = manifest['physical_pages']
    excluded = {item['physical_page'] for item in manifest['excluded_pages']}
    if sorted(included + list(excluded)) != requested or len(excluded) != len(manifest['excluded_pages']):
        errors.append({'source_page_partition': 'does not equal requested physical IDs exactly once'})
    for item in manifest['excluded_pages']:
        native_en = load(REPO / item['source_en'])
        evidence = ((presentation['pages'][str(item['physical_page'])]['blank'] if presentation else blank_page_evidence(native_en))
                    if item.get('representation') == 'excluded_blank_page' else source_contents_evidence(native_en))
        if evidence is None:
            evidence = next((row for row in inputs.mapping.get('additional_contents_exclusions', [])
                             if row['physical_page'] == item['physical_page']), None)
        if evidence != item['evidence']:
            errors.append({'invalid_page_exclusion': item['physical_page']})
    field_map = defaultdict(dict)
    for field in manifest['fields']:
        page = field['page']
        if field['pointer'] in field_map[page]:
            errors.append({'duplicate_field': [page, field['pointer']]})
        field_map[page][field['pointer']] = field
    if set(field_map) - set(requested) or manifest.get('native_field_count') != len(manifest['fields']):
        errors.append({'native_field_page_or_count_mismatch': True})
    overlay = inputs.overlay
    expected_images = set()
    index_plan = manifest.get('index')
    index_docs = {'en': {}, 'ru': {}}
    omitted_images = {(item['page'], item['ref']) for item in (index_plan or {}).get('omitted_pictures', [])}
    divider_map = {item['page']: item for item in manifest.get('presentation', {}).get('dividers', [])}
    for page in requested:
        directory = inputs.directory(page)
        native = inputs.documents[page]['ru']
        native_en = inputs.documents[page]['en']
        plan = presentation['pages'][str(page)] if presentation else None
        if index_plan and page in index_plan['source_pages']:
            index_docs['en'][page], index_docs['ru'][page] = native_en, native
        divider = plan['divider'] if plan else divider_evidence(native_en)
        if page not in excluded and page not in (index_plan or {}).get('source_pages', []):
            if ({'page': page, **divider} if divider else None) != divider_map.get(page):
                errors.append({'divider_evidence_mismatch': page})
        image_evidence = plan['image_text'] if plan else image_text_evidence(native_en)
        duplicate_evidence = inputs.mapping['pages'].get(str(page), {}).get('table_text_duplicates', {})
        fields = {f'/texts/{i}/text': node['text'] for i, node in enumerate(native['texts'])}
        for i, table in enumerate(native['tables']):
            fields.update({f'/tables/{i}/data/table_cells/{j}/text': cell['text'] for j, cell in enumerate(table['data']['table_cells'])})
        aliases = {}
        for i, table in enumerate(native['tables']):
            for j, cell in enumerate(table['data']['table_cells']):
                if cell.get('ref'):
                    ref = cell['ref'].get('$ref', cell['ref'].get('cref'))
                    aliases[ref[1:] + '/text'] = f'/tables/{i}/data/table_cells/{j}/text'
        if fields != {p: f['text'] for p, f in field_map[page].items()}:
            errors.append({'native_field_ledger_mismatch': page})
        if page not in excluded:
            expected_images.update((page, picture['self_ref']) for picture in native['pictures']
                                   if (page, picture['self_ref']) not in omitted_images)
        for field in field_map[page].values():
            if field.get('display_text') != display_text(field['text']):
                errors.append({'changed_display_text': [page, field['pointer']]})
            blocked = field['pointer'] in inputs.base['pages'][str(page)].get('source_blocked_pointers', {})
            if field.get('source_blocked') != blocked:
                errors.append({'source_block_status_mismatch': [page, field['pointer']]})
            representation = field['representation']
            if representation not in {'text', 'excluded_source_contents', 'excluded_blank_page',
                                       'image_internal_text', 'rich_cell_alias', 'table_text_duplicate',
                                       'running_footer', 'index_entry', 'index_entry_parts', 'replaced_index_heading'}:
                errors.append({'unknown_field_representation': [page, field['pointer'], representation]})
            if (representation in {'excluded_source_contents', 'excluded_blank_page'}) != (page in excluded):
                errors.append({'invalid_field_exclusion': [page, field['pointer']]})
            if representation == 'rich_cell_alias' and aliases.get(field['pointer']) != field.get('rendered_pointer'):
                errors.append({'alias_not_bound_to_native_cell': [page, field['pointer']]})
            duplicate = duplicate_evidence.get('#' + field['pointer'].removesuffix('/text'))
            if (representation == 'table_text_duplicate') != (duplicate is not None):
                errors.append({'table_duplicate_decision_mismatch': [page, field['pointer']]})
            if representation == 'table_text_duplicate':
                if (duplicate is None or field.get('evidence') != duplicate or
                        field.get('rendered_pointers') != duplicate['cell_pointers']):
                    errors.append({'invalid_table_duplicate_evidence': [page, field['pointer']]})
            if representation in ('index_entry', 'index_entry_parts', 'replaced_index_heading') and page not in inputs.index_pages:
                errors.append({'index_representation_outside_index': [page, field['pointer']]})
            if plan and page not in excluded and page not in inputs.index_pages:
                ref = '#' + field['pointer'].removesuffix('/text')
                required = ('running_footer' if ref in plan['footers'] else
                            'image_internal_text' if ref in plan['image_text'] else
                            'rich_cell_alias' if field['pointer'] in aliases else
                            'table_text_duplicate' if duplicate is not None else 'text')
                if representation != required:
                    errors.append({'field_presentation_decision_mismatch': [page, field['pointer'], required]})
            if representation == 'image_internal_text':
                ref = '#' + field['pointer'].removesuffix('/text')
                if image_evidence.get(ref) != field.get('evidence'):
                    errors.append({'invalid_image_text_evidence': [page, field['pointer']]})
            if representation == 'running_footer':
                node = native_en['texts'][int(field['pointer'].split('/')[2])]
                evidence = plan['footers'].get(node['self_ref']) if plan else footer_evidence(node, native_en)
                if not evidence:
                    errors.append({'invalid_footer_evidence': [page, field['pointer']]})
                expected = evidence['rendered_text'] if plan and evidence else footer_display_text(node['text'], field['text'])
                if field.get('rendered_text') != expected:
                    errors.append({'invalid_footer_counter_omission': [page, field['pointer']]})
    if index_plan:
        rebuilt = build_index_plan(index_docs['en'], index_docs['ru'],
                                   heading_picture_refs=[tuple(item) for item in inputs.config['index']['heading_picture_refs']],
                                   entry_parts=inputs.config['index'].get('entry_parts', ()))
        if rebuilt != index_plan:
            errors.append({'index_plan_mismatch': True})
        for key, representation in (('entries', 'index_entry'), ('source_headings', 'replaced_index_heading')):
            for entry in index_plan[key]:
                expected_representation = 'index_entry_parts' if 'part' in entry else representation
                if field_map[entry['page']][entry['pointer']]['representation'] != expected_representation:
                    errors.append({'invalid_index_representation': [entry['page'], entry['pointer']]})
        for field in rebuilt.get('field_parts', []):
            item = field_map[field['page']][field['pointer']]
            if item.get('rendered_parts') != field['parts'] or item['text'] != field['text']:
                errors.append({'invalid_index_entry_parts': [field['page'], field['pointer']]})
    elif set(requested).intersection(inputs.index_pages):
        errors.append({'missing_shared_index_plan': True})
    images = {(item['page'], item['ref']): item for item in manifest['images']}
    if set(images) != expected_images:
        errors.append({'image_ledger_mismatch': {'missing': sorted(expected_images - set(images)), 'extra': sorted(set(images) - expected_images)}})
    if len(images) != len(manifest['images']):
        errors.append({'duplicate_image_ledger_entries': True})
    all_refs = {(page, pointer): image for page in requested
                for pointer, image in native_images(inputs.documents[page]['ru']).items()}
    inventory = {(item['page'], item['pointer']): item for item in manifest.get('native_image_refs', [])}
    if set(inventory) != set(all_refs) or len(inventory) != len(manifest.get('native_image_refs', [])):
        errors.append({'native_image_ref_ledger_mismatch': True})
    for key, item in inventory.items():
        page, pointer = key
        native_image = all_refs.get(key)
        if native_image != item['native_image'] or item.get('languages') != ['en', 'ru']:
            errors.append({'native_image_ref_identity': key})
            continue
        path = (inputs.directory(page) / native_image['uri']).resolve()
        if (str(path.relative_to(REPO)) != item['source'] or digest(path) != item['sha256']
                or digest(output / item['copy']) != item['sha256']):
            errors.append({'native_image_ref_bytes': key})
        ref = '#' + pointer.removesuffix('/image')
        if (page, ref) in images:
            expected_role = 'rendered_picture'
            picture = images[(page, ref)]
            if any(picture[k] != item[k] for k in ('source', 'copy', 'sha256', 'native_image')):
                errors.append({'rendered_picture_ref_identity': key})
        elif pointer.startswith('/pages/'):
            expected_role = 'page_reference_evidence'
        elif pointer.startswith('/tables/'):
            expected_role = 'native_table_reconstruction'
        elif page in excluded:
            expected_role = next(row['representation'] for row in manifest['excluded_pages'] if row['physical_page'] == page)
        elif (page, ref) in omitted_images:
            expected_role = 'replaced_index_heading'
        else:
            expected_role = None
        if item['role'] != expected_role or not item.get('reason'):
            errors.append({'native_image_ref_unsupported_omission': key})
    for image in images.values():
        if digest(output / image['copy']) != image['sha256'] or digest(REPO / image['source']) != image['sha256']:
            errors.append({'image_integrity_mismatch': [image['page'], image['ref']]})
        expected_parts = inputs.mapping['pages'].get(str(image['page']), {}).get('tool_image_parts', {}).get(image['ref'])
        if image.get('part_plan') != expected_parts:
            errors.append({'image_crop_plan_mismatch': [image['page'], image['ref']]})
        if expected_parts:
            actual_parts = {part['part']: part['crop'] for part in image.get('render_parts', [])}
            if actual_parts != expected_parts['crops'] or len(actual_parts) != len(image.get('render_parts', [])):
                errors.append({'image_crop_coverage_mismatch': [image['page'], image['ref']]})
        elif 'render_parts' in image or 'crop' in image:
            errors.append({'unapproved_image_crop': [image['page'], image['ref']]})
        try:
            verify_render_derivative(image, output)
        except (ValueError, KeyError, OSError) as exc:
            errors.append({'render_derivative_mismatch': [image['page'], image['ref'], str(exc)]})
    expected_source_tools = {row['id']: (page, row) for page in requested
                             for row in inputs.mapping['pages'].get(str(page), {}).get('source_tool_rows', [])}
    source_tools = {item['id']: item for item in manifest.get('source_tool_images', [])}
    if set(source_tools) != set(expected_source_tools) or len(source_tools) != len(manifest.get('source_tool_images', [])):
        errors.append({'source_tool_image_coverage': True})
    for identity, item in source_tools.items():
        page, expected = expected_source_tools.get(identity, (None, None))
        if expected is None or item.get('page') != page or item.get('plan') != expected or item.get('crop') != expected.get('crop'):
            errors.append({'source_tool_plan_mismatch': identity})
            continue
        raster = presentation['pages'][str(page)]['source_raster']
        if (item['source'] != raster['path'] or item['sha256'] != raster['sha256'] or
                digest(REPO / item['source']) != item['sha256'] or digest(output / item['copy']) != item['sha256']):
            errors.append({'source_tool_raster_mismatch': identity})
        try:
            verify_render_derivative(item, output)
        except (ValueError, KeyError, OSError) as exc:
            errors.append({'source_tool_crop_mismatch': [identity, str(exc)]})
    for fields in field_map.values():
        for field in fields.values():
            if field['representation'] == 'image_internal_text' and (field['page'], field['picture_ref']) not in images:
                errors.append({'callout_without_image': field})
            if field['representation'] == 'rich_cell_alias':
                target = fields.get(field['rendered_pointer'])
                if not target or target['text'] != field['text']:
                    errors.append({'invalid_rich_cell_alias': field})
            if field['representation'] == 'table_text_duplicate':
                pointers = field.get('rendered_pointers')
                if (not isinstance(pointers, list) or not pointers or
                        any(not isinstance(pointer, str) for pointer in pointers) or
                        len(pointers) != len(set(pointers))):
                    errors.append({'invalid_table_duplicate_targets': [field['page'], field['pointer']]})
                    continue
                targets = [fields.get(pointer) for pointer in pointers]
                if (any(not target or target['representation'] != 'text' or
                        not re.fullmatch(r'/tables/\d+/data/table_cells/\d+/text', pointer)
                        for pointer, target in zip(pointers, targets)) or
                        ' '.join(field['text'].split()) !=
                        ' '.join(' '.join(target['text'] for target in targets).split())):
                    errors.append({'incomplete_table_duplicate_targets': [field['page'], field['pointer']]})
    texts, pages, source_starts = [], [], {}
    footer_bands = []
    bold_failures, bold_matches = [], 0
    bookmarks = []
    links = []
    pdf_path = output / (stem + '.pdf')
    with pdfium.PdfDocument(pdf_path) as pdf:
        for bookmark in pdf.get_toc():
            dest = bookmark.get_dest()
            bookmarks.append({'title': bookmark.get_title(), 'pdf_page': dest.get_index() + 1 if dest else None,
                              'destination': destination_location(pdf, dest.raw if dest else None)})
        notes_candidates = [b['pdf_page'] for b in bookmarks if b['title'] == 'Замечания переводчика']
        notes_start = notes_candidates[0] if len(notes_candidates) == 1 else len(pdf) + 1
        if len(notes_candidates) != 1:
            errors.append({'translator_notes_bookmark': notes_candidates})
        for index in range(len(pdf)):
            page = pdf[index]
            tp = page.get_textpage()
            links.extend(pdf_links(pdf, page, index + 1))
            text = tp.get_text_range()
            texts.append(text)
            band_top = None
            if index:
                try:
                    band_top = footer_band_top(page, body_bottom)
                except ValueError as error:
                    errors.append({'footer_geometry': {'pdf_page': index + 1, 'reason': str(error)}})
            footer_bands.append(tp.get_text_bounded(bottom=0, top=band_top) if band_top is not None else '')
            markers = SOURCE.findall(text)
            for marker in markers:
                physical = int(marker)
                if physical in source_starts:
                    errors.append({'duplicate_source_marker': physical})
                source_starts[physical] = index + 1
            left, bottom, right, top = page.get_bbox()
            outside = []
            for ci in range(tp.count_chars()):
                box = tp.get_charbox(ci)
                if box[0] < left - 1 or box[1] < bottom - 1 or box[2] > right + 1 or box[3] > top + 1:
                    outside.append({'index': ci, 'box': box, 'text': tp.get_text_range(ci, 1)})
            pdf_images = []
            for image in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
                box = image.get_bounds()
                pdf_images.append({'bounds': box, 'pixel_size': image.get_px_size(),
                                   'outside_page': box[0] < left - 1 or box[1] < bottom - 1 or
                                   box[2] > right + 1 or box[3] > top + 1})
            if index + 1 < notes_start and source_starts:
                for match in INLINE.finditer(text):
                    weights = [pdfium.raw.FPDFText_GetFontWeight(tp, i) for i in range(match.start(), match.end())
                               if not text[i].isspace()]
                    bold_matches += 1
                    if not weights or min(weights) < 600:
                        bold_failures.append({'pdf_page': index + 1, 'text': match.group(), 'weights': weights})
            pages.append({'pdf_page': index + 1, 'width_pt': page.get_width(), 'height_pt': page.get_height(),
                          'rotation': page.get_rotation(), 'characters': tp.count_chars(),
                          'footer_band_top_pt': band_top,
                          'out_of_page_characters': outside, 'source_markers': markers,
                          'images': pdf_images})
            tp.close()
            page.close()
        if sorted(source_starts) != included:
            errors.append({'source_markers': {'missing': sorted(set(included) - set(source_starts)),
                                              'extra': sorted(set(source_starts) - set(included))}})
        ranges = {}
        for index, physical in enumerate(included):
            if physical not in source_starts:
                continue
            start = source_starts[physical]
            next_starts = [source_starts[p] for p in included[index + 1:] if p in source_starts and source_starts[p] > start]
            end = min(next_starts) - 1 if next_starts else notes_start - 1
            ranges[physical] = [start, end]
        if index_plan:
            shared = [ranges.get(p) for p in index_plan['source_pages']]
            if not shared or any(value != shared[0] for value in shared):
                errors.append({'index_source_ranges_not_shared': shared})
        rendered_image_count = sum(len(page['images']) for page in pages)
        expected_image_count = sum(len(image.get('render_parts', [image])) for image in images.values()) + len(source_tools)
        if rendered_image_count != expected_image_count:
            errors.append({'rendered_image_count': {'expected': expected_image_count, 'actual': rendered_image_count}})
        outside_images = [page['pdf_page'] for page in pages if any(image['outside_page'] for image in page['images'])]
        if outside_images:
            errors.append({'out_of_page_image_pages': outside_images})
        missing_text = []
        for physical, (start, end) in ranges.items():
            footers = [field.get('rendered_text', field['text']) for page, fields in field_map.items()
                       if ranges.get(page) == [start, end] for field in fields.values()
                       if field['representation'] == 'running_footer'
                       and field.get('rendered_text', field['text']).strip()]
            local_text = '\n'.join(body_text(texts[number - 1], number, footers, header='' if inputs.config_path else
                                           'ROYAL ENFIELD / BEAR 650 РУКОВОДСТВО ПО ОБСЛУЖИВАНИЮ',
                                           page_number_offset=page_number_offset)
                                   for number in range(start, end + 1))
            for field in field_map[physical].values():
                if field['representation'] in {'text', 'index_entry'} and field['display_text'].strip() and not find_field(field['display_text'], local_text):
                    missing_text.append({'page': physical, 'pdf_range': [start, end], 'pointer': field['pointer'], 'text': field['display_text']})
                if field['representation'] == 'index_entry_parts':
                    for part in field['rendered_parts']:
                        if not find_field(part['text'], local_text):
                            missing_text.append({'page': physical, 'pdf_range': [start, end], 'pointer': field['pointer'],
                                                 'part': part['part'], 'text': part['text']})
            for number in range(start, end + 1):
                for footer in footers:
                    if not find_field(footer, footer_bands[number - 1]):
                        errors.append({'footer_not_at_bottom': physical, 'pdf_page': number, 'text': footer})
                if presentation:
                    expected_footers = footers or [inputs.config['footer']]
                    residue = footer_residue(footer_bands[number - 1], number, expected_footers,
                                             page_number_offset=page_number_offset)
                    if residue:
                        errors.append({'unexpected_footer_content_or_source_counter': {'source': physical, 'pdf_page': number, 'text': residue}})
        presentation_checks = []
        for physical, evidence in divider_map.items():
            start, end = ranges[physical]
            if start != end:
                errors.append({'divider_spans_pages': physical})
            page = pdf[start - 1]
            tp = page.get_textpage()
            large_text, bounds, weights = [], [], []
            for ci in range(tp.count_chars()):
                if pdfium.raw.FPDFText_GetFontSize(tp, ci) < 18.9:
                    continue
                char = tp.get_text_range(ci, 1)
                large_text.append(char)
                if char.strip():
                    box = tp.get_charbox(ci)
                    bounds.append(box)
                    weights.append(pdfium.raw.FPDFText_GetFontWeight(tp, ci))
            titles = [field_map[physical][ref[1:] + '/text']['display_text'] for ref in evidence['refs']]
            # Font metrics differ by glyph; line extents are checked visually too.
            centered = bool(bounds) and abs((min(b[0] for b in bounds) + max(b[2] for b in bounds)) / 2 - page.get_width() / 2) < 6
            vertical = bool(bounds) and abs((min(b[1] for b in bounds) + max(b[3] for b in bounds)) / 2 - page.get_height() / 2) < 85
            passed = centered and vertical and bool(weights) and min(weights) >= 600 and all(find_field(t, ''.join(large_text)) for t in titles)
            presentation_checks.append({'source_page': physical, 'pdf_page': start, 'centered_bold_double_size': passed})
            if not passed:
                errors.append({'divider_typography': physical})
            tp.close()
            page.close()
        bad_bookmarks = [b for b in bookmarks if b['pdf_page'] is None or not 1 <= b['pdf_page'] <= len(pdf)
                         or not find_field(b['title'], texts[b['pdf_page'] - 1])]
        if missing_text:
            errors.append({'missing_pdf_text_fields': missing_text})
        if bad_bookmarks:
            errors.append({'bookmark_target_text_mismatch': bad_bookmarks})
        for entry in manifest['navigation']:
            matches = [b for b in bookmarks if b['title'] == entry['title'] and b['pdf_page'] is not None
                       and entry['page'] in ranges and ranges[entry['page']][0] <= b['pdf_page'] <= ranges[entry['page']][1]]
            if not matches:
                errors.append({'navigation_bookmark_wrong_source_target': entry})
        bad_links = [link for link in links if link['target'] is None or not 1 <= link['target'] <= len(pdf)]
        if bad_links:
            errors.append({'invalid_internal_link_destination': bad_links})
        # Inspect exact names in the PDF itself; .aux title fields may contain nested braces.
        anchor_names = (['src' + str(p) for p in included]
                        + ['notes-src' + str(p) for p in requested if inputs.base['pages'][str(p)].get('source_blocked_pointers')]
                        + [navigation_label(entry) for entry in inputs.entries] + ['translator-notes'])
        destinations = named_destinations(pdf, anchor_names)
        for name, location in destinations.items():
            target = location['page'] if location else None
            if target is None or not 1 <= target <= len(pdf):
                errors.append({'missing_named_destination': name})
            elif name.startswith('src') and target != source_starts.get(int(name[3:])):
                errors.append({'source_anchor_wrong_target': name})
            elif name.startswith('notes-src') and target < notes_start:
                errors.append({'notes_anchor_wrong_target': name})
        if not any(b['title'] == 'Замечания переводчика' and b['destination'] == destinations['translator-notes']
                   for b in bookmarks) or destinations['translator-notes'] is None:
            errors.append({'translator_notes_bookmark_not_bound_to_anchor': True})
        for entry in inputs.entries:
            target = destinations.get(navigation_label(entry))
            if target and not (entry['page'] in ranges and ranges[entry['page']][0] <= target['page'] <= ranges[entry['page']][1]):
                errors.append({'navigation_anchor_outside_source_range': entry})
            if target is None or not any(b['title'] == entry['title'] and b['destination'] == target for b in bookmarks):
                errors.append({'bookmark_not_bound_to_native_anchor': entry})
            if target is None or not any(l['pdf_page'] < min(source_starts.values(), default=notes_start)
                       and l.get('destination') == target for l in links):
                errors.append({'toc_link_not_bound_to_native_anchor': entry})
        notes_ledger = {row['physical_page']: row for row in manifest['translator_notes'] if row['kind'] == 'source_block_register'}
        for physical in requested:
            blocked = inputs.base['pages'][str(physical)].get('source_blocked_pointers', {})
            if not blocked:
                continue
            row = notes_ledger.get(physical)
            actual = {f['pointer']: f for f in row['fields']} if row else {}
            if set(actual) != set(blocked):
                errors.append({'source_question_notes_coverage': physical})
                continue
            for question in inputs.questions['questions']:
                if question.get('page_no') == physical:
                    f = actual[question['pointer']]
                    if f['reason'] != question['reason'] or f['text'] != question['ru']:
                        errors.append({'source_question_note_changed': question['id']})
            note_target = destinations.get('notes-src' + str(physical))
            note_first = note_target['page'] if note_target else notes_start
            note_last = min((d['page'] for name, d in destinations.items()
                             if name.startswith('notes-src') and d and d['page'] > note_first), default=len(pdf))
            note_text = '\n'.join(body_text(texts[number - 1], number, [inputs.config['footer']],
                                            header='', page_number_offset=page_number_offset)
                                  for number in range(note_first, note_last + 1))
            if any(not find_field(f['reason'], note_text) or not find_field(f['text'], note_text) for f in actual.values()):
                errors.append({'source_question_notes_missing_pdf_text': physical})
            if physical in ranges:
                start, end = ranges[physical]
                marked = {f['pointer'] for f in field_map[physical].values()
                          if f['source_blocked'] and f['representation'] in ('text', 'index_entry')}
                marked.update(f['rendered_pointer'] for f in field_map[physical].values()
                              if f['source_blocked'] and f['representation'] == 'rich_cell_alias')
                marked.update(f['rendered_pointers'][0] for f in field_map[physical].values()
                              if f['source_blocked'] and f['representation'] == 'table_text_duplicate'
                              and isinstance(f.get('rendered_pointers'), list) and f['rendered_pointers']
                              and isinstance(f['rendered_pointers'][0], str))
                required = len(marked) + 1 + sum(len(f['rendered_parts']) for f in field_map[physical].values()
                                                if f['source_blocked'] and f['representation'] == 'index_entry_parts')
                actual_links = sum(note_target is not None and start <= l['pdf_page'] <= end and l.get('destination') == note_target for l in links)
                if actual_links < required:
                    errors.append({'source_dagger_links_missing_or_wrong_target': {'source': physical, 'expected': required, 'actual': actual_links}})
                if destinations.get('src' + str(physical)) is None or not any(l['pdf_page'] >= notes_start and l.get('destination') == destinations.get('src' + str(physical)) for l in links):
                    errors.append({'notes_backlink_missing_or_wrong_target': physical})
        if inputs.config_path:
            for key in ('model', 'market', 'edition'):
                value = inputs.config.get(key)
                if value and not find_field(value, texts[0]):
                    errors.append({'cover_metadata_missing': key})
            if pdf.get_metadata_dict().get('Title') != inputs.config['title']:
                errors.append({'pdf_title_metadata_mismatch': True})
            body_numbers = {number for start, end in ranges.values() for number in range(start, end + 1)}
            for number in range(2, len(pdf) + 1):
                if number not in body_numbers and footer_residue(footer_bands[number - 1], number, [inputs.config['footer']],
                                                               page_number_offset=page_number_offset):
                    errors.append({'frontmatter_or_notes_footer_counter': number})
        if bold_failures:
            errors.append({'nonbold_inline_references': bold_failures})
        outside_pages = [page for page in pages if page['out_of_page_characters']]
        if outside_pages:
            errors.append({'out_of_page_character_pages': [page['pdf_page'] for page in outside_pages]})
        rendered = []
        if args.render:
            review = output / args.render_directory
            review.resolve().relative_to(output)
            review.mkdir(exist_ok=False)
            selected_sources = tuple(inputs.config.get('pilot_pages', ())) if inputs.config_path else (
                9, 18, 23, 35, 43, 57, 62, 63, 132, 142, 173, 201, 251, 354, 434,
                543, 557, 570, 588, 639, 690, 730, 731, 738, 751, 752, 753, 754, 755)
            selected_sources += tuple(divider_map)
            selected = set(range(1, source_starts.get(1, 3) + 1)) | {notes_start, len(pdf)}
            for physical in selected_sources:
                if physical in ranges:
                    start, end = ranges[physical]
                    selected.update(range(start, end + 1))
            thumbs = []
            for number in sorted(selected):
                if not 1 <= number <= len(pdf):
                    continue
                page = pdf[number - 1]
                bitmap = page.render(scale=1.5)
                image = bitmap.to_pil()
                path = review / f'pdf-{number:04d}.webp'
                save_webp(path, image)
                thumbnail = image.convert('RGB')
                thumbnail.thumbnail((290, 410))
                thumbs.append((number, thumbnail))
                rendered.append(str(path.relative_to(output)))
                image.close()
                bitmap.close()
                page.close()
            for offset in range(0, len(thumbs), 12):
                sheet = Image.new('RGB', (900, 1760), 'white')
                draw = ImageDraw.Draw(sheet)
                for local, (number, thumb) in enumerate(thumbs[offset:offset + 12]):
                    x, y = (local % 3) * 300, (local // 3) * 440
                    draw.text((x + 6, y + 5), f'PDF {number}', fill='black')
                    sheet.paste(thumb, (x + 5, y + 25))
                save_webp(review / f'contact-{offset // 12 + 1:02d}.webp', sheet)
                sheet.close()
            for _, thumb in thumbs:
                thumb.close()
    log = (output / (stem + '.log')).read_text(errors='replace')
    log_issues = [line for line in log.splitlines() if any(token in line for token in ('Overfull', 'Missing character', 'Warning:', 'Error:'))]
    if any('Missing character' in line or 'Error:' in line for line in log_issues):
        errors.append({'fatal_log_issues': [line for line in log_issues if 'Missing character' in line or 'Error:' in line]})
    result = {'passed': not errors, 'pdf_sha256': digest(pdf_path), 'source_pdf_sha256': digest(source),
              'tex_project': tex_project,
              'pdf_pages': len(pages), 'included_source_pages': len(included),
              'excluded_contents_pages': sorted(item['physical_page'] for item in manifest['excluded_pages'] if item['representation'] == 'excluded_source_contents'),
              'excluded_blank_pages': sorted(item['physical_page'] for item in manifest['excluded_pages'] if item['representation'] == 'excluded_blank_page'),
              'divider_checks': presentation_checks,
              'native_fields': len(manifest['fields']), 'field_representations': manifest['field_representations'],
              'native_images': len(images), 'native_image_refs': len(inventory),
              'rendered_image_parts': expected_image_count, 'source_only_tool_icons': len(source_tools),
              'changed_inputs': changed, 'source_pdf_ranges': ranges,
              'bookmarks': bookmarks, 'internal_links': links, 'named_destinations': destinations,
              'bold_reference_matches': bold_matches, 'pages': pages,
              'log_issues': log_issues, 'errors': errors, 'rendered_pages': rendered,
              'render_encoding': image_encoding() if args.render else None,
              'visual_review_status': 'pending' if args.render else 'not_run',
              'limits': 'Checks cover every PDF page and every native field/image. Text presence and page bounds do not prove visual cell alignment, warning scope, or technical correctness. Selected actual renders require visual inspection; no new independent translation review.'}
    (output / 'extracted.txt').write_text('\n\n'.join(texts))
    (output / 'checks.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k not in ('pages', 'bookmarks', 'internal_links', 'named_destinations', 'source_pdf_ranges', 'errors', 'rendered_pages', 'log_issues')}, ensure_ascii=False, indent=2))
    print('Error categories:', [(list(error)[0], len(next(iter(error.values()))) if isinstance(next(iter(error.values())), list) else '') for error in errors])
    print('Log issues:', len(log_issues), 'Rendered pages:', len(rendered))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
