"""Ordered LaTeX fragments and a source-navigation-bound, streaming project writer."""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import hashlib
import re
from pathlib import Path


def navigation_label(entry):
    return f'nav{entry["page"]}-' + entry['ref'].removeprefix('#/').replace('/', '-')


@dataclass(frozen=True)
class Boundary:
    entry: dict
    command: str


@dataclass(frozen=True)
class Atomic:
    parts: tuple
    embedded: tuple = ()


class Fragment:
    """Text and explicit events; no TeX parsing or routing during rendering."""
    def __init__(self, *parts):
        self.parts = tuple(part for value in parts
                           for part in (value.parts if isinstance(value, Fragment) else (value,))
                           if part != '')

    def __add__(self, other):
        return Fragment(self, other)

    def __radd__(self, other):
        return Fragment(other, self)

    def __bool__(self):
        return bool(self.parts)


def fragments(values):
    return Fragment(*(part for value in values
                      for part in (value.parts if isinstance(value, Fragment) else (value,))))


def atomic(value, *, embedded=()):
    return Fragment(Atomic(Fragment(value).parts, tuple(embedded)))


def events(parts):
    for part in parts:
        if isinstance(part, Boundary):
            yield part
        elif isinstance(part, Atomic):
            yield from part.embedded
            yield from events(part.parts)


def text(value):
    """Flatten a single rendered block, not a publication."""
    return ''.join(part.command if isinstance(part, Boundary) else
                   text(Fragment(*part.parts)) if isinstance(part, Atomic) else part
                   for part in Fragment(value).parts)


class Hierarchy:
    def __init__(self, entries):
        self.entries = list(entries)
        self.pages = [entry['page'] for entry in self.entries]
        self.parents, self.stacks, self.paths = {}, {}, {}
        self.chapters = {}
        chapter = None
        stack = []
        levels = {'section': 0, 'subsection': 1, 'subsubsection': 2}
        seen = set()
        for entry in self.entries:
            if (type(entry.get('page')) is not int or entry['page'] < 1
                    or not isinstance(entry.get('ref'), str)
                    or not re.fullmatch(r'#/[A-Za-z0-9_]+/[0-9]+', entry['ref'])
                    or entry.get('level') not in levels):
                raise ValueError(f'Invalid project navigation entry: {entry}')
            label = navigation_label(entry)
            if label in seen or (seen and entry['page'] < previous_page):
                raise ValueError('Project navigation must be unique and in source-page order')
            seen.add(label)
            previous_page = entry['page']
            depth = levels[entry['level']]
            while stack and levels[stack[-1]['level']] >= depth:
                stack.pop()
            self.parents[label] = navigation_label(stack[-1]) if stack else None
            stack.append(entry)
            self.stacks[label] = tuple(navigation_label(item) for item in stack)
            if depth == 0:
                chapter = label
            self.chapters[label] = chapter
            self.paths[label] = (
                f'tex/frontmatter/{label}.tex' if chapter is None else
                f'tex/chapters/{chapter}/chapter.tex' if depth == 0 else
                f'tex/chapters/{chapter}/{label}.tex')

    def before(self, page):
        index = bisect_left(self.pages, page) - 1
        return navigation_label(self.entries[index]) if index >= 0 else None

    def chapter(self, page):
        owner = self.before(page + 1)
        return self.chapters[owner] if owner else None


class ProjectWriter:
    def __init__(self, output, entrypoint, entries):
        self.output = Path(output)
        self.entrypoint = entrypoint
        self.hierarchy = entries if isinstance(entries, Hierarchy) else Hierarchy(entries)
        self.records, self.hashes = {}, {}
        self.owner = None
        self.current = None
        self.page = None
        self.emitted = []
        self._create(entrypoint, 'entrypoint')

    def _create(self, path, role):
        if path not in self.records:
            target = self.output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb'):
                pass
            self.records[path] = {'path': path, 'role': role, 'inputs': [],
                                  'source_pages': [], 'navigation': []}
            self.hashes[path] = hashlib.sha256()
        return path

    def _write(self, path, value):
        if not value:
            return
        payload = value.encode('utf-8')
        with (self.output / path).open('ab') as handle:
            handle.write(payload)
        self.hashes[path].update(payload)

    def _attach(self, parent, path):
        self.records[parent]['inputs'].append(path)
        # Percent removes the input command's own line ending, not source whitespace.
        self._write(parent, '\\input{' + path + '}%\n')

    def part(self, path, role, content='', *, parent=None):
        if path in self.records:
            raise ValueError(f'Part already attached: {path}')
        self._create(path, role)
        self._attach(parent or self.entrypoint, path)
        self._write(path, content)
        return path

    def root(self, value):
        self._write(self.entrypoint, value)

    def _owner_path(self, owner):
        if owner is None:
            path = 'tex/frontmatter/source-preface.tex'
            if path not in self.records:
                self.part(path, 'source-preface')
            return path
        path = self.hierarchy.paths[owner]
        if path not in self.records:
            parent = self.hierarchy.parents[owner]
            is_chapter = self.hierarchy.chapters[owner] == owner
            parent_path = self.entrypoint if is_chapter else self._owner_path(parent)
            self.part(path, 'chapter' if is_chapter else 'subsection', parent=parent_path)
        return path

    def begin_page(self, page):
        self.page = page
        self.owner = self.hierarchy.before(page)
        self.current = None

    def fixed(self, path, role, pages=(), *, parent=None, in_flow=False):
        if in_flow and self.page is not None:
            parent = self._destination()
        self.part(path, role, parent=parent)
        self.current = path
        self.records[path]['source_pages'].extend(pages)
        self.page = None

    def _destination(self):
        return self.current or self._owner_path(self.owner)

    def _metadata(self, path, boundaries=()):
        record = self.records[path]
        if self.page is not None and self.page not in record['source_pages']:
            record['source_pages'].append(self.page)
        for boundary in boundaries:
            entry = boundary.entry
            record['navigation'].append({key: entry[key] for key in ('page', 'ref', 'level')})
            self.emitted.append(entry)

    def write(self, value):
        for part in Fragment(value).parts:
            if isinstance(part, Boundary):
                self.owner, self.current = navigation_label(part.entry), None
                path = self._destination()
                self._metadata(path, [part])
                self._write(path, part.command)
            elif isinstance(part, Atomic):
                boundaries = list(events((part,)))
                if boundaries:
                    self.owner, self.current = navigation_label(boundaries[0].entry), None
                path = self._destination()
                self._metadata(path, boundaries)
                self._write(path, text(Fragment(*part.parts)))
                if boundaries:
                    self.owner = navigation_label(boundaries[-1].entry)
            elif part:
                path = self._destination()
                self._metadata(path)
                self._write(path, part)

    def manifest(self):
        return {'schema_version': 1, 'entrypoint': self.entrypoint,
                'files': [{**record, 'sha256': self.hashes[path].hexdigest()}
                          for path, record in self.records.items()]}
