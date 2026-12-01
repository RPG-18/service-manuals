"""Deterministic, non-normative glossary navigation for complete EN/RU review."""
from __future__ import annotations

from collections.abc import Iterable
import hashlib
import re

from scripts.manual_glossary import _SECTION, parse_entries, snapshot_parts
from scripts.yandex_translate import _tokens


_WORD = re.compile(r'[^\W\d_]+')
_RUSSIAN_WORD = re.compile(r'[А-Яа-яЁё]{4,}')


def _word_keys(text: str):
    for match in _WORD.finditer(text):
        if _RUSSIAN_WORD.fullmatch(match[0]):
            yield match[0].casefold().replace('ё', 'е')[:4]

class ReviewContext:
    """Build indexes once; select hints without modifying the checked snapshot."""

    def __init__(self, rules: str):
        snapshot = rules.encode('utf-8')
        self.rules_sha256 = hashlib.sha256(snapshot).hexdigest()
        self.snapshot_bytes = len(snapshot)
        self._rules, glossary, first_line = snapshot_parts(rules)
        self._entries = parse_entries(glossary)
        self.term_count = len(self._entries)
        self._first_line = first_line
        self._exact = {}
        self._candidates: dict[str, set[int]] = {}
        table_lines = {entry.line for entry in self._entries}
        excluded = set(table_lines)
        for number in table_lines:
            if number - 1 not in table_lines:
                excluded.update((number - 2, number - 1))
        lines = glossary.splitlines(keepends=True)
        sections = []
        notes = []
        omit = False
        for number, line in enumerate(lines, 1):
            heading = _SECTION.fullmatch(line.strip())
            if heading:
                if sections:
                    sections[-1]['last_line'] = first_line + number - 2
                title = heading[1]
                sections.append({'title': title, 'first_line': first_line + number - 1,
                                 'last_line': first_line + len(lines) - 1})
                omit = title == 'Разделы' or title.startswith('Библиография')
            if not omit and number not in excluded:
                notes.append(line)
        self._notes = ''.join(notes)
        self._sections = sections

        for index, entry in enumerate(self._entries):
            keys = set()
            for source, target in entry.spellings:
                tokens = _tokens(source)
                # Ignore only the leading-space flag, just as Yandex does.
                node = self._exact.setdefault(tokens[0][0], {})
                for token in tokens[1:]:
                    node = node.setdefault(token, {})
                node.setdefault(None, set()).add(index)
                keys.update(_word_keys(target))
            for key in keys:
                self._candidates.setdefault(key, set()).add(index)

    def select(self, pairs: Iterable[tuple[str, str]]) -> dict:
        """Return complete rules/notes and all matching rows in snapshot order.

        Rows are broad navigation candidates, not evidence of equivalence or of
        the absence of other meanings. Fields never form cross-field phrases.
        """
        selected = set()
        for pair in pairs:
            for text in pair:
                for key in set(_word_keys(text)):
                    selected.update(self._candidates.get(key, ()))
                tokens = _tokens(text)
                for position, token in enumerate(tokens):
                    node = self._exact.get(token[0])
                    end = position + 1
                    while node is not None:
                        selected.update(node.get(None, ()))
                        if end == len(tokens):
                            break
                        node = node.get(tokens[end])
                        end += 1
        return {
            'format': 'compact-review-v2',
            'rules_text': self._rules,
            'glossary_notes': self._notes,
            'terms': [
                {'section': entry.section, 'line': self._first_line + entry.line - 1,
                 'columns': entry.columns}
                for index, entry in enumerate(self._entries) if index in selected
            ],
            'sections': [dict(section) for section in self._sections],
        }
