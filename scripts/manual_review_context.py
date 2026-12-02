"""Deterministic, non-normative glossary navigation for complete EN/RU review."""
from __future__ import annotations

from collections.abc import Iterable
import hashlib
import re

from scripts.manual_glossary import _SECTION, parse_entries, snapshot_parts
from scripts.yandex_translate import _tokens


_WORD = re.compile(r'[^\W\d_]+')
_RUSSIAN_WORD = re.compile(r'[А-Яа-яЁё]{4,}')
CURRENT_FORMAT = 'compact-review-v3'
_FORMATS = {'compact-review-v2', CURRENT_FORMAT}
_RUSSIAN_TOKEN = re.compile(r'[А-Яа-яЁё]+')
_PHRASE_TOKEN = re.compile(r'\w+|[^\w\s]')
# Finite suffix normalization, not a morphological dictionary: no derivation,
# word reordering, stop-word removal or irregular stem recovery.
_ENDINGS = tuple(sorted({
    'ыми', 'ими', 'ого', 'его', 'ому', 'ему', 'ами', 'ями',
    'ый', 'ий', 'ой', 'ая', 'яя', 'ое', 'ее', 'ые', 'ие',
    'ым', 'им', 'ом', 'ем', 'ую', 'юю', 'ых', 'их',
    'ах', 'ях', 'ов', 'ев', 'ей', 'ам', 'ям', 'ью',
    'а', 'я', 'у', 'ю', 'е', 'и', 'ы', 'о', 'ь',
}, key=lambda ending: (-len(ending), ending)))


def _ru_keys(word: str) -> tuple[str, ...]:
    word = word.casefold().replace('ё', 'е')
    # Keep consonant-ending nouns such as "разъем"/"зажим" intact too.
    return (word, *(word[:-len(ending)] for ending in _ENDINGS
                    if word.endswith(ending) and len(word) - len(ending) >= 2))


def _phrase_tokens(text: str) -> list[tuple[str, ...]]:
    return [_ru_keys(token) if _RUSSIAN_TOKEN.fullmatch(token) else (token,)
            for token in _PHRASE_TOKEN.findall(text)]


def _ru_phrases(target: str):
    for alternative in target.split(';'):
        tokens = _PHRASE_TOKEN.findall(alternative)
        # Russian words supply stems; codes, numbers and punctuation stay
        # literal. A standalone Latin alternative is not a Russian lookup key.
        if any(_RUSSIAN_TOKEN.fullmatch(token) for token in tokens):
            yield tuple(_ru_keys(token) if _RUSSIAN_TOKEN.fullmatch(token) else (token,)
                        for token in tokens)


def _word_keys(text: str):
    for match in _WORD.finditer(text):
        if _RUSSIAN_WORD.fullmatch(match[0]):
            yield match[0].casefold().replace('ё', 'е')[:4]

class ReviewContext:
    """Build indexes once; select hints without modifying the checked snapshot."""

    def __init__(self, rules: str, *, format: str = CURRENT_FORMAT):
        if format not in _FORMATS:
            raise ValueError(f'Unknown review context format: {format!r}')
        self.format = format
        snapshot = rules.encode('utf-8')
        self.rules_sha256 = hashlib.sha256(snapshot).hexdigest()
        self.snapshot_bytes = len(snapshot)
        self._rules, glossary, first_line = snapshot_parts(rules)
        self._entries = parse_entries(glossary)
        self.term_count = len(self._entries)
        self._first_line = first_line
        self._exact = {}
        self._candidates: dict[str, set[int]] = {}
        self._russian: dict = {}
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
                if self.format == 'compact-review-v2':
                    keys.update(_word_keys(target))
                else:
                    for phrase in _ru_phrases(target):
                        for key in phrase[0]:
                            self._russian.setdefault(key, []).append((phrase, index))
            for key in keys:
                self._candidates.setdefault(key, set()).add(index)

    def select(self, pairs: Iterable[tuple[str, str]]) -> dict:
        """Return complete rules/notes and all matching rows in snapshot order.

        Rows are broad navigation candidates, not evidence of equivalence or of
        the absence of other meanings. Fields never form cross-field phrases.
        V3 requires every word and punctuation token of a Russian alternative
        in order. Suffixes are only a navigation heuristic: homonymous stems
        can collide and irregular inflections can be missed. Explicit glossary
        variants and exact EN matches remain preferable for those cases.
        """
        selected = set()
        for pair in pairs:
            for text in pair:
                if self.format == 'compact-review-v2':
                    for key in set(_word_keys(text)):
                        selected.update(self._candidates.get(key, ()))
                else:
                    russian = _phrase_tokens(text)
                    for position, token in enumerate(russian):
                        for key in token:
                            for phrase, index in self._russian.get(key, ()):
                                if (index not in selected and position + len(phrase) <= len(russian)
                                        and all(any(key in russian[position + offset] for key in expected)
                                                for offset, expected in enumerate(phrase))):
                                    selected.add(index)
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
            'format': self.format,
            'rules_text': self._rules,
            'glossary_notes': self._notes,
            'terms': [
                {'section': entry.section, 'line': self._first_line + entry.line - 1,
                 'columns': entry.columns}
                for index, entry in enumerate(self._entries) if index in selected
            ],
            'sections': [dict(section) for section in self._sections],
        }
