"""Displayed-page crop geometry and immutable offline material generation."""
from __future__ import annotations

from contextlib import ExitStack
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path

from PIL import Image, features, __version__ as pillow_version
import pypdfium2 as pdfium
from pypdfium2.version import PYPDFIUM_INFO, PDFIUM_INFO

from scripts.manual_images import _metadata, save_webp, source_raster_name
from scripts.manual_pipeline_io import durable_json, durable_mkdir


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected finite number')
    return value


def canonical_top_box(box, origin, height, *, normalize=False):
    """Convert ordered bounds to TOPLEFT; normalization is legacy-only."""
    if origin not in ('TOPLEFT', 'BOTTOMLEFT'):
        raise ValueError('Unknown coordinate origin')
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError('Expected four bbox coordinates')
    l, t, r, b = map(_number, box)
    _number(height)
    if origin == 'BOTTOMLEFT':
        t, b = height - t, height - b
    if normalize:
        l, r = min(l, r), max(l, r)
        t, b = min(t, b), max(t, b)
    if r <= l or b <= t:
        raise ValueError('Empty or reversed crop bounds')
    return [l, t, r, b]


def _exact_source_box(box, origin, height):
    """Interpret declared decimal pixel edges before origin/padding arithmetic."""
    if origin not in ('TOPLEFT', 'BOTTOMLEFT'):
        raise ValueError('Unknown coordinate origin')
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError('Expected four bbox coordinates')
    l, t, r, b = (Fraction(str(_number(value))) for value in box)
    if origin == 'BOTTOMLEFT':
        t, b = height - t, height - b
    if r <= l or b <= t:
        raise ValueError('Empty or reversed crop bounds')
    return [l, t, r, b]


def raster_box(box, size, raster_size, padding=0):
    """Legacy floor/ceil crop with pixel padding and boundary clipping."""
    width, height = (size['width'], size['height']) if isinstance(size, dict) else size
    rw, rh = raster_size
    if any(_number(v) <= 0 for v in (width, height, rw, rh)) or _number(padding) < 0:
        raise ValueError('Invalid raster geometry')
    l, t, r, b = box
    bounds = [max(0, math.floor(l * rw / width) - padding),
              max(0, math.floor(t * rh / height) - padding),
              min(rw, math.ceil(r * rw / width) + padding),
              min(rh, math.ceil(b * rh / height) + padding)]
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError('Empty crop box')
    return bounds


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


def crops(run, requests, output_dir):
    """Validate the entire batch before rendering or publishing any material.

    PDF bbox coordinates refer to the displayed CropBox, not absolute user space.
    source_pixels requests must bind the exact raster digest and dimensions.
    """
    # Lazy import avoids a cycle with the legacy crop CLI.
    from scripts.docling_manual import read_json, sha256, _relative_file
    run = Path(run).resolve(strict=True)
    if isinstance(requests, (str, Path)):
        requests = read_json(Path(requests))
    if isinstance(requests, dict):
        if set(requests) != {'kind', 'schema_version', 'requests'} or requests['kind'] != 'native-en-crop-requests' or type(requests['schema_version']) is not int or requests['schema_version'] != 1:
            raise ValueError('Invalid crop requests envelope')
        requests = requests['requests']
    if not isinstance(requests, list) or not requests:
        raise ValueError('Expected nonempty crop request list')
    output = Path(output_dir)
    if not output.is_absolute():
        output = run / output
    output = _relative_file(run, str(output.relative_to(run)))
    manifest = read_json(run / 'manifest.json')
    source = Path(manifest['source'])
    if not source.is_absolute():
        raise ValueError('Source PDF must have an absolute recorded path')
    source_hash = sha256(source)
    if source_hash != manifest['source_sha256']:
        raise ValueError('Source PDF digest mismatch')
    versions = {'geometry': 3, 'pypdfium2': str(PYPDFIUM_INFO), 'pdfium': str(PDFIUM_INFO),
                'pillow': pillow_version, 'webp': features.version('webp'), 'encoder': 'lossless-exact-method4-quality80'}
    prepared, ids, pages = [], set(), {}
    with ExitStack() as stack:
        pdf = stack.enter_context(pdfium.PdfDocument(source))
        for request in requests:
            allowed = {'id', 'page', 'backend', 'bbox', 'ref', 'units', 'origin', 'padding_points', 'output_rotation', 'resize_scale', 'render_scale', 'source_sha256', 'source_dimensions'}
            required = {'id', 'page', 'backend', 'units', 'origin', 'padding_points', 'output_rotation'}
            if not isinstance(request, dict) or set(request) - allowed or not required <= set(request):
                raise ValueError('Invalid crop request keys')
            identity = request['id']
            if not isinstance(identity, str) or not identity or identity in ids:
                raise ValueError('Missing or duplicate crop ID')
            ids.add(identity)
            n, backend, units = request['page'], request['backend'], request['units']
            if type(n) is not int or not 1 <= n <= len(pdf) or backend not in ('pdf', 'source_raster') or units not in ('pdf_points', 'source_pixels'):
                raise ValueError('Invalid page, backend or units')
            rotation = request['output_rotation']
            if type(rotation) is not int or rotation not in (0, 90, 180, 270):
                raise ValueError('Invalid output rotation')
            padding = _number(request['padding_points'])
            scale_key = 'render_scale' if backend == 'pdf' else 'resize_scale'
            other_scale = 'resize_scale' if backend == 'pdf' else 'render_scale'
            if scale_key not in request or other_scale in request or padding < 0 or _number(request[scale_key]) <= 0:
                raise ValueError('Invalid backend scale or padding')
            scale = request[scale_key]
            if n not in pages:
                page = pdf[n - 1]
                stack.callback(page.close)
                raster_path = _relative_file(run, f'pages/page-{n:04d}/{source_raster_name(manifest)}')
                image = stack.enter_context(Image.open(raster_path))
                _metadata(image)
                raster_hash = sha256(raster_path)
                recorded = manifest['pages'][str(n)].get('files', {}).get(str(raster_path.relative_to(run)))
                if recorded is not None and recorded != raster_hash:
                    raise ValueError('Source raster digest mismatch')
                pages[n] = (page, image, raster_hash)
            page, image, raster_hash = pages[n]
            width, height = page.get_size()
            intrinsic = page.get_rotation()
            if ('bbox' in request) == ('ref' in request):
                raise ValueError('Specify exactly one bbox or ref')
            native_hash = None
            if 'ref' in request:
                if units != 'pdf_points':
                    raise ValueError('Native refs require pdf_points')
                entry = manifest['pages'][str(n)]
                en = f'pages/page-{n:04d}/en.json'
                native = _relative_file(run, en if (run / en).exists() else f"{entry['raw_attempt']}/document.json")
                payload = read_json(native)
                native_hash = sha256(native)
                matches = [node for node in _nodes(payload) if node.get('self_ref') == request['ref']]
                native_pages = payload.get('pages', {})
                if (len(matches) != 1 or len(native_pages) != 1 or intrinsic != 0
                        or tuple(page.get_cropbox()) != tuple(page.get_mediabox())):
                    raise ValueError('Ambiguous native reference frame; supply explicit bbox')
                native_page = next(iter(native_pages.values()))
                if native_page.get('page_no') != n or native_page.get('size') != {'width': width, 'height': height}:
                    raise ValueError('Native page frame mismatch')
                prov = matches[0].get('prov', [])
                if len(prov) != 1 or prov[0].get('page_no') != n:
                    raise ValueError('Ambiguous native provenance')
                box = prov[0]['bbox']
                if request['origin'] != box['coord_origin']:
                    raise ValueError('Reference origin mismatch')
                box = [box[k] for k in ('l', 't', 'r', 'b')]
            else:
                box = request['bbox']
            source_box = None
            if units == 'source_pixels':
                dimensions = request.get('source_dimensions')
                if not isinstance(dimensions, list) or any(type(v) is not int for v in dimensions) or dimensions != list(image.size) or request.get('source_sha256') != raster_hash:
                    raise ValueError('source_pixels requires exact source hash and dimensions')
                source_box = (_exact_source_box(box, request['origin'], image.height)
                              if backend == 'source_raster'
                              else canonical_top_box(box, request['origin'], image.height))
                l, t, r, b = source_box
                if l < 0 or t < 0 or r > image.width or b > image.height:
                    raise ValueError('Crop bounds outside source raster')
                box = [float(l * width / image.width), float(t * height / image.height),
                       float(r * width / image.width), float(b * height / image.height)]
            else:
                if 'source_dimensions' in request or 'source_sha256' in request:
                    raise ValueError('Raster binding only allowed for source_pixels')
                box = canonical_top_box(box, request['origin'], height)
            l, t, r, b = box
            if source_box is None and (l < 0 or t < 0 or r > width or b > height):
                raise ValueError('Crop bounds outside displayed page')
            padded = [max(0, l-padding), max(0, t-padding), min(width, r+padding), min(height, b+padding)]
            if backend == 'source_raster':
                if source_box is None:
                    pixels = raster_box(padded, (width, height), image.size)
                else:
                    # Decimal declarations define exact rational boundaries. Do
                    # not round near-integer edges: real fractional slivers must
                    # still expand the floor/ceil crop.
                    exact_padding = Fraction(str(padding))
                    px = exact_padding * image.width / Fraction(str(width))
                    py = exact_padding * image.height / Fraction(str(height))
                    l, t, r, b = source_box
                    padded_source = [max(0, l-px), max(0, t-py),
                                     min(image.width, r+px), min(image.height, b+py)]
                    pixels = [math.floor(padded_source[0]), math.floor(padded_source[1]),
                              math.ceil(padded_source[2]), math.ceil(padded_source[3])]
                expected = [max(1, round((pixels[2]-pixels[0])*scale)), max(1, round((pixels[3]-pixels[1])*scale))]
                render_crop = None
            else:
                l, t, r, b = padded
                render_crop = [l, height-b, width-r, t]
                cuts = [math.ceil(v*scale) for v in render_crop]
                full = [math.ceil(width*scale), math.ceil(height*scale)]
                pixels = [cuts[0], cuts[3], full[0]-cuts[2], full[1]-cuts[1]]
                expected = [pixels[2]-pixels[0], pixels[3]-pixels[1]]
                if min(expected) < 1:
                    raise ValueError('PDF crop rounds to empty pixels')
            if rotation in (90, 270):
                expected.reverse()
            canonical = {'kind': 'native-en-canonical-crop', 'schema_version': 1, 'page': n, 'backend': backend,
                         'units': units, 'origin': request['origin'], 'box_points': box, 'padded_box_points': padded,
                         'padding_points': padding, 'output_rotation': rotation, 'intrinsic_rotation': intrinsic,
                         'displayed_dimensions': [width, height], 'cropbox': list(page.get_cropbox()),
                         'source_pdf_sha256': source_hash, 'source_raster_sha256': raster_hash,
                         'source_dimensions': list(image.size), 'native_sha256': native_hash, 'ref': request.get('ref'),
                         scale_key: scale, 'pixel_box': pixels, 'output_dimensions': expected,
                         'rounding': 'floor-start-ceil-end' if backend == 'source_raster' else 'ceil-full-minus-ceil-margins',
                         'versions': versions}
            if source_box is not None and backend == 'source_raster':
                canonical['box_source_pixels'] = [float(v) for v in source_box]
                canonical['padded_box_source_pixels'] = [float(v) for v in padded_source]
            key = _digest(canonical)
            prepared.append((request, canonical, key, page, image, render_crop))
        # Validate all existing cache entries before producing any outputs.
        if output.exists():
            if not output.is_dir():
                raise ValueError('Cache namespace is not a directory')
            checked = set()
            for path in output.iterdir():
                if path.is_symlink() or path.suffix not in ('.json', '.webp') or len(path.stem) != 64:
                    raise ValueError('Unknown crop cache content')
                if path.stem in checked:
                    continue
                checked.add(path.stem)
                # Validate even entries from earlier requests; no unknown garbage is ignored.
                record_path, image_path = output / (path.stem+'.json'), output / (path.stem+'.webp')
                if (record_path.is_symlink() or image_path.is_symlink()
                        or not record_path.is_file() or not image_path.is_file()):
                    raise ValueError('Incomplete crop cache entry')
                record = read_json(record_path)
                if set(record) != {'kind', 'schema_version', 'canonical', 'sha256'} or record['kind'] != 'native-en-crop-cache' or type(record['schema_version']) is not int or record['schema_version'] != 1 or _digest(record['canonical']) != path.stem or sha256(image_path) != record['sha256']:
                    raise ValueError('Corrupt crop cache record')
                with Image.open(image_path) as cached:
                    if cached.format != 'WEBP' or list(cached.size) != record['canonical']['output_dimensions'] or getattr(cached, 'n_frames', 1) != 1:
                        raise ValueError('Corrupt crop cache dimensions')
                    cached.load()
        durable_mkdir(output)
        results = []
        for request, canonical, key, page, image, render_crop in prepared:
            target, record_path = output / (key+'.webp'), output / (key+'.json')
            if record_path.exists():
                record = read_json(record_path)
                if record['canonical'] != canonical:
                    raise ValueError('Cache canonical request mismatch')
            else:
                if canonical['backend'] == 'source_raster':
                    result = image.crop(canonical['pixel_box'])
                    scale = canonical['resize_scale']
                    if scale != 1:
                        resized = result.resize((max(1, round(result.width*scale)), max(1, round(result.height*scale))), Image.Resampling.LANCZOS)
                        result.close()
                        result = resized
                else:
                    bitmap = page.render(scale=canonical['render_scale'], rotation=0, crop=render_crop)
                    try:
                        result = bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                try:
                    rotation = canonical['output_rotation']
                    if rotation:
                        rotated = result.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[rotation])
                        result.close()
                        result = rotated
                    if list(result.size) != canonical['output_dimensions']:
                        raise ValueError('Renderer output dimensions mismatch')
                    save_webp(target, result)
                finally:
                    result.close()
                record = {'kind': 'native-en-crop-cache', 'schema_version': 1, 'canonical': canonical, 'sha256': sha256(target)}
                durable_json(record_path, record)
            results.append({'id': request['id'], 'path': str(target.relative_to(run)), 'sha256': record['sha256'],
                            'canonical': canonical, 'original_request': request, 'output_dimensions': canonical['output_dimensions']})
    return {'kind': 'native-en-crop-materials', 'schema_version': 1, 'crops': results}
