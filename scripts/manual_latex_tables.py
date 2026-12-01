"""Lossless native-cell placement for tabularray; content rendering belongs to callers."""
from __future__ import annotations

from collections.abc import Callable
import math
from statistics import median
import warnings


class TableLayoutWarning(UserWarning):
    """A table needs visual review because an indivisible band may exceed a page."""


def _integer(value: object, label: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}: {value!r}")
    return value


def _rectangle(cell: dict, rows: int, cols: int, label: str) -> tuple[int, int, int, int]:
    r = _integer(cell.get('start_row_offset_idx'), f'{label}.start_row_offset_idx')
    c = _integer(cell.get('start_col_offset_idx'), f'{label}.start_col_offset_idx')
    rs = _integer(cell.get('row_span'), f'{label}.row_span', minimum=1)
    cs = _integer(cell.get('col_span'), f'{label}.col_span', minimum=1)
    end_r = _integer(cell.get('end_row_offset_idx'), f'{label}.end_row_offset_idx')
    end_c = _integer(cell.get('end_col_offset_idx'), f'{label}.end_col_offset_idx')
    if end_r != r + rs or end_c != c + cs:
        raise ValueError(f'{label}: span and exclusive end offsets disagree')
    if r + rs > rows or c + cs > cols:
        raise ValueError(f'{label}: cell rectangle exceeds {rows}x{cols} table')
    return r, c, rs, cs


def _horizontal_bounds(box: object) -> tuple[float, float] | None:
    if not isinstance(box, dict):
        return None
    left, right = box.get('l'), box.get('r')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in (left, right)):
        return None
    return (left, right) if left < right else None


def _column_weights(node: dict, cells: list[dict], rectangles: list[tuple[int, int, int, int]],
                    grid: list[list[int | None]], cols: int) -> list[float]:
    """Infer separators from adjacent cell boxes, falling back to text demand."""
    boxes = [_horizontal_bounds(cell.get('bbox')) for cell in cells]
    edges: list[float] = []
    outer = None
    for provenance in node.get('prov', []):
        outer = _horizontal_bounds(provenance.get('bbox'))
        if outer is not None:
            break
    if outer is None:
        lefts = [box[0] for box, (_, c, _, _) in zip(boxes, rectangles) if box and c == 0]
        rights = [box[1] for box, (_, c, _, cs) in zip(boxes, rectangles) if box and c + cs == cols]
        if lefts and rights and min(lefts) < max(rights):
            outer = (min(lefts), max(rights))
    if outer is not None:
        edges = [outer[0]]
        for boundary in range(1, cols):
            candidates = []
            pairs = set()
            for row in grid:
                left_index, right_index = row[boundary - 1], row[boundary]
                if left_index is None or right_index is None or left_index == right_index:
                    continue
                pair = left_index, right_index
                if pair in pairs:
                    continue
                pairs.add(pair)
                left, right = boxes[left_index], boxes[right_index]
                if left and right and left[1] <= right[0]:
                    candidates.append((left[1] + right[0]) / 2)
            if not candidates:
                edges = []
                break
            edges.append(median(candidates))
        if edges:
            edges.append(outer[1])
    if edges and all(a < b for a, b in zip(edges, edges[1:])):
        weights = [b - a for a, b in zip(edges, edges[1:])]
    else:
        weights = [1.0] * cols
        for cell, (_, c, _, cs) in zip(cells, rectangles):
            text = cell.get('text', '')
            # A spanning title must not dominate every underlying narrow column.
            demand = max(1.0, math.sqrt(len(text) / cs))
            for column in range(c, c + cs):
                weights[column] = max(weights[column], demand)
    mean = sum(weights) / cols
    # Preserve useful geometry without allowing a thin OCR box to create slivers.
    return [min(4.0, max(0.5, value / mean)) for value in weights]


def _header_rows(cells: list[dict], rectangles: list[tuple[int, int, int, int]],
                 grid: list[list[int | None]]) -> int:
    """Repeat consistently flagged leading rows, preserving native blank holes."""
    count = 0
    for row in grid:
        occupied = [index for index in row if index is not None]
        if not occupied or any(cells[index].get('column_header') is not True for index in occupied):
            break
        count += 1
    if count == 0 or count == len(grid):
        return 0
    for cell, (r, _, rs, _) in zip(cells, rectangles):
        if r < count < r + rs or (cell.get('column_header') is True and r >= count):
            return 0
    return count


def _warn_layout(node: dict, cells: list[dict], rectangles: list[tuple[int, int, int, int]],
                 weights: list[float], rows: int, blocked: set[int], breakable: bool) -> None:
    """Flag conservative text-only estimates; TeX/image heights require caller review."""
    heights = [0.0] * rows
    total = sum(weights)
    for cell, (r, c, rs, cs) in zip(cells, rectangles):
        text = cell.get('text', '')
        # A full portrait text width holds roughly 95 characters at this font.
        capacity = max(3.0, 95 * sum(weights[c:c + cs]) / total)
        lines = sum(max(1, math.ceil(len(line) / capacity)) for line in text.split('\n'))
        for row in range(r, r + rs):
            heights[row] = max(heights[row], (lines * 10.5 + 4) / rs)
    band_start = 0
    for end in range(1, rows + 1):
        if end < rows and (not breakable or end in blocked):
            continue
        estimated = sum(heights[band_start:end])
        if estimated > 600:
            warnings.warn(
                f"{node.get('self_ref', '<table>')}: rows {band_start + 1}-{end} form an "
                f"indivisible band estimated at {estimated:.0f}pt; inspect page fit. "
                'No cells were omitted. Estimate excludes callback images/rich content.',
                TableLayoutWarning, stacklevel=3,
            )
        band_start = end


def render_table(node: dict, render_cell: Callable[[dict, int], str], *, breakable: bool,
                 width: str = r'\linewidth',
                 image_cells: dict[tuple[int, int], dict] | None = None) -> str:
    """Render native coordinates unchanged; call render_cell once per native cell.

    Image overlays use zero-based anchors. Exact native spans retain their text
    below the image; larger overlays may cover only whole blank cells or holes.
    The caller owns overlay evidence, assets and dimension limits.
    Invalid geometry raises ValueError; estimated page-fit risks emit warnings.
    """
    data = node['data']
    rows = _integer(data.get('num_rows'), 'num_rows', minimum=1)
    cols = _integer(data.get('num_cols'), 'num_cols', minimum=1)
    cells = data['table_cells']
    if not isinstance(cells, list):
        raise ValueError('table_cells must be a list')
    rectangles = []
    grid: list[list[int | None]] = [[None] * cols for _ in range(rows)]
    for index, cell in enumerate(cells):
        label = f"{node.get('self_ref', '<table>')}/data/table_cells/{index}"
        if not isinstance(cell.get('text', ''), str):
            raise ValueError(f'{label}: text must be a string')
        for flag in ('column_header', 'row_header', 'row_section'):
            if flag in cell and type(cell[flag]) is not bool:
                raise ValueError(f'{label}: {flag} must be boolean')
        rectangle = _rectangle(cell, rows, cols, label)
        rectangles.append(rectangle)
        r, c, rs, cs = rectangle
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                if grid[rr][cc] is not None:
                    raise ValueError(f'{label}: overlap at row {rr}, column {cc}')
                grid[rr][cc] = index

    overlays = []
    overlay_coordinates = set()
    replaced = set()
    coincident = set()
    for anchor, overlay in (image_cells or {}).items():
        if not isinstance(anchor, tuple) or len(anchor) != 2:
            raise ValueError('image_cells anchors must be (row, column) tuples')
        r = _integer(anchor[0], 'image row')
        c = _integer(anchor[1], 'image column')
        rs = _integer(overlay.get('row_span', 1), 'image row_span', minimum=1)
        cs = _integer(overlay.get('col_span', 1), 'image col_span', minimum=1)
        if r + rs > rows or c + cs > cols or not isinstance(overlay.get('tex'), str):
            raise ValueError(f'image overlay {anchor}: invalid bounds or TeX body')
        covered = set()
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                if (rr, cc) in overlay_coordinates:
                    raise ValueError(f'image overlay {anchor}: overlapping overlays')
                overlay_coordinates.add((rr, cc))
                if grid[rr][cc] is not None:
                    covered.add(grid[rr][cc])
        for index in covered:
            nr, nc, nrs, ncs = rectangles[index]
            if not (r <= nr and nr + nrs <= r + rs and c <= nc and nc + ncs <= c + cs):
                raise ValueError(f'image overlay {anchor}: partially covers native cell {index}')
            if rectangles[index] == (r, c, rs, cs):
                coincident.add(index)
            elif cells[index].get('text', '').strip():
                raise ValueError(f'image overlay {anchor}: spans beyond nonblank native cell {index}')
        replaced.update(covered)
        overlays.append((r, c, rs, cs, overlay['tex'], covered))

    weights = _column_weights(node, cells, rectangles, grid, cols)
    headers = _header_rows(cells, rectangles, grid)
    if any(r < headers < r + rs for r, _, rs, _, _, _ in overlays):
        headers = 0
    maintenance = cols == 19 and any(
        c == 2 and cs == 17 and r == 0 and cell.get('column_header') is True
        for cell, (r, c, _, cs) in zip(cells, rectangles)
    )
    if maintenance:
        spec = 'Q[wd=7mm,c,m] ' + ' '.join(
            f'X[{weights[c]:.5f},{"l" if c == 1 else "c"},m]' for c in range(1, cols)
        )
    else:
        spec = ' '.join(f'X[{weight:.5f},l,m]' for weight in weights)
    font = r'\fontsize{8}{10}\selectfont' if cols >= 10 else r'\fontsize{8.5}{10.5}\selectfont'
    options = [f'width={width}', 'hspan=minimal', f'colspec={{{spec}}}', 'hlines', 'vlines',
               'colsep=2pt', 'rowsep=2pt', f'cells={{font={{{font}}}}}']
    if breakable:
        options.append(f'rowhead={headers}')
    matrix = [[''] * cols for _ in range(rows)]
    blocked: set[int] = set()

    def place(r: int, c: int, rs: int, cs: int, body: str, flags: list[str]) -> None:
        matrix[r][c] = body
        span = f'r={rs},c={cs}' if rs != 1 or cs != 1 else ''
        if span or flags:
            options.append(f'cell{{{r + 1}}}{{{c + 1}}}={{{span}}}{{{",".join(flags)}}}')
        blocked.update(range(r + 1, r + rs))

    retained_bodies = {}
    for index, cell in enumerate(cells):
        body = render_cell(cell, index)
        if not isinstance(body, str):
            raise TypeError(f'render_cell returned a non-string for native cell {index}')
        if index in replaced:
            if index in coincident:
                retained_bodies[index] = body
            elif body.strip():
                raise ValueError(f'image overlay would discard rendered content of blank cell {index}')
            continue
        flags = []
        if any(cell.get(key) is True for key in ('column_header', 'row_header', 'row_section')):
            flags.append(f'font={{{font}\\bfseries}}')
        if cell.get('column_header') is True or cell.get('row_section') is True:
            flags.append('halign=c')
        place(*rectangles[index], body, flags)
    for r, c, rs, cs, body, covered in overlays:
        for index in covered:
            if retained_bodies.get(index):
                body += r'\par ' + retained_bodies[index]
        flags = []
        if any(cells[index].get(key) is True for index in covered
               for key in ('column_header', 'row_header', 'row_section')):
            flags.append(f'font={{{font}\\bfseries}}')
        if any(cells[index].get(key) is True for index in covered
               for key in ('column_header', 'row_section')):
            flags.append('halign=c')
        place(r, c, rs, cs, body, flags)

    _warn_layout(node, cells, rectangles, weights, rows, blocked, breakable)
    lines = []
    for index, row in enumerate(matrix):
        # longtblr must never split a native/image row span across pages.
        ending = r' \\*' if breakable and index + 1 in blocked else r' \\'
        lines.append(' & '.join(row) + ending)
    environment = 'longtblr' if breakable else 'tblr'
    return ('\\begin{' + environment + '}{' + ','.join(options) + '}\n'
            + '\n'.join(lines) + '\n\\end{' + environment + '}\n')
