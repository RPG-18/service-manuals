"""Parse the normative Markdown tables and bind them into translation rules."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re


_LINK = '[Технический глоссарий EN→RU](glossary.md)'
_BEGIN = '<!-- glossary:begin -->'
_END = '<!-- glossary:end -->'
_BOUNDARY = re.compile(rb'^' + re.escape(_LINK.encode('utf-8')) + rb'(?=\r?$)', re.M)
_EMBEDDED = re.compile(r'^' + _BEGIN + r'\r?\n(.*?)\r?\n' + _END + r'(?=\r?$)', re.M | re.S)
_HEADER = ('EN', 'Варианты EN', 'RU', 'Статус', 'Пояснение', 'Основание')
_SEPARATOR = re.compile(r':?-{3,}:?')
_SECTION = re.compile(r'##\s+(.+)')
_NUMBERED = re.compile(r'[0-9]+\.\s+\S')
_STATUSES = {'approved', 'context', 'preserve', 'unresolved'}
_MARKUP = re.compile(r'[`*<>\[\]\\]|~~|(?<!\w)_(?=\w)|(?<=\w)_(?!\w)')


def _columns(line: str) -> tuple[str, ...]:
    if not (line.startswith('|') and line.endswith('|')):
        return ()
    return tuple(cell.strip() for cell in line[1:-1].split('|'))


@dataclass(frozen=True)
class GlossaryEntry:
    section: str
    line: int
    columns: tuple[str, str, str, str, str, str]
    spellings: tuple[tuple[str, str], ...]


@lru_cache(maxsize=4)
def parse_entries(glossary: str) -> tuple[GlossaryEntry, ...]:
    """Validate the entire glossary and retain every status and explicit form."""
    section = 'glossary'
    numbered = appendix = False
    state = 'before'
    seen: dict[str, tuple[str, int]] = {}
    entries: list[GlossaryEntry] = []
    has_approved = False

    def fail(message: str) -> None:
        raise ValueError(f'Glossary {section}, line {number}: {message}')

    def finish_section() -> None:
        if state == 'separator':
            fail('missing table separator')
        if state == 'first row':
            fail('empty term table')
        if numbered and state == 'before':
            fail('missing six-column term table')

    number = 1
    for number, raw in enumerate(glossary.splitlines(), 1):
        line = raw.strip()
        heading = _SECTION.fullmatch(line)
        if heading:
            finish_section()
            section = heading[1]
            numbered = bool(_NUMBERED.match(section))
            appendix = section.startswith(('Приложение', 'Библиография'))
            state = 'before'
            continue
        if not line and state == 'before':
            continue
        cells = _columns(line)
        if state == 'before':
            if cells == _HEADER and not appendix:
                state = 'separator'
            elif numbered or line.startswith('|'):
                fail('expected six-column glossary header')
            continue
        if state == 'separator':
            if len(cells) != len(_HEADER) or not all(_SEPARATOR.fullmatch(cell) for cell in cells):
                fail('invalid six-column Markdown table separator')
            state = 'first row'
            continue
        if not line and state in {'rows', 'after'}:
            state = 'after'
            continue
        if state == 'after' and not numbered and not line.startswith('|'):
            continue
        if state == 'after' or len(cells) != len(_HEADER) or cells == _HEADER:
            fail('malformed six-column term row')
        state = 'rows'
        source, variants, target, status, explanation, basis = cells
        if not all(cells):
            fail('empty column (use — if there are no variants)')
        if status not in _STATUSES:
            fail(f'unknown status {status!r}')
        spellings = [(source, target)]
        if variants != '—':
            for variant in variants.split(';'):
                spelling, arrow, value = variant.strip().partition(' → ')
                if arrow and status != 'approved':
                    fail('variant translations require approved status')
                spellings.append((spelling.strip(), value.strip() if arrow else target))
        for spelling, value in spellings:
            if (not spelling or not any(ch.isalnum() for ch in spelling)
                    or '→' in spelling or _MARKUP.search(spelling)):
                fail(f'invalid plain EN term {spelling!r}')
            if status == 'approved' and (not value or '→' in value or _MARKUP.search(value)):
                fail(f'invalid plain RU term for {spelling!r}')
            key = ' '.join(spelling.casefold().split())
            if key in seen:
                previous_section, previous_line = seen[key]
                fail(f'EN collision for {spelling!r} with {previous_section}, line {previous_line}')
            seen[key] = section, number
        entries.append(GlossaryEntry(section, number, cells, tuple(spellings)))
        has_approved |= status == 'approved'
    finish_section()
    if not has_approved:
        fail('approved selection is empty')
    return tuple(entries)


def approved_pairs(glossary: str) -> dict[str, str]:
    """Validate every term, returning only explicitly approved source spellings."""
    return {
        spelling: value
        for entry in parse_entries(glossary) if entry.columns[3] == 'approved'
        for spelling, value in entry.spellings
    }


def _read_input(path: Path) -> tuple[bytes, str]:
    data = path.read_bytes()
    try:
        text = data.decode('utf-8')
    except UnicodeError as exc:
        raise ValueError(f'{path}: invalid UTF-8: {exc}') from None
    if not text.strip() or '\x00' in text:
        raise ValueError(f'{path}: empty or invalid text')
    if _BEGIN in text or _END in text:
        raise ValueError(f'{path}: reserved glossary marker in source file')
    return data, text


def effective_rules(path: Path) -> bytes:
    """Embed the exact sibling glossary bytes at the one literal link line."""
    path = Path(path)
    rules, _ = _read_input(path)
    links = list(_BOUNDARY.finditer(rules))
    if len(links) != 1:
        raise ValueError(f'{path}: expected exactly one glossary link line')
    glossary_path = path.with_name('glossary.md')
    glossary, text = _read_input(glossary_path)
    try:
        approved_pairs(text)
    except ValueError as exc:
        raise ValueError(f'{glossary_path}: {exc}') from None
    end = links[0].end()
    return b'\n'.join((rules[:end], _BEGIN.encode(), glossary, _END.encode() + rules[end:]))


def snapshot_parts(rules: str) -> tuple[str, str, int]:
    """Return outside rules, exact embedded glossary, and its first snapshot line."""
    if rules.count(_BEGIN) != 1 or rules.count(_END) != 1:
        raise ValueError('Translation rules snapshot must contain exactly one pair of glossary markers')
    embedded = _EMBEDDED.search(rules)
    if embedded is None:
        raise ValueError('Malformed glossary markers in translation rules snapshot')
    first_line = rules.count('\n', 0, embedded.start(1)) + 1
    return rules[:embedded.start()] + rules[embedded.end():], embedded[1], first_line


def snapshot_pairs(rules: str) -> dict[str, str]:
    """Read only a single delimited glossary in the supplied snapshot."""
    return approved_pairs(snapshot_parts(rules)[1])
