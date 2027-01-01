"""Keyword dictionary storage and matching.

A match only says that a term was mentioned. It is never evidence of a decision
or a commitment.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from rapidfuzz import fuzz

from dictionary.normalizer import normalize_text, tokenize
from speech.timestamps import Segment

DEFAULT_DICTIONARY = Path(__file__).with_name("keywords.json")
CATEGORIES = frozenset({
    "technical", "name", "abbreviation", "deadline", "condition", "action",
    "decision", "negation", "correction", "suggestion", "general",
})
# Short words such as "kal" and "kar" differ by one letter, so never fuzzy match them.
MIN_FUZZY_LENGTH = 5


class DictionaryError(ValueError):
    """Raised when dictionary data is invalid."""


@dataclass(frozen=True)
class Keyword:
    """A dictionary entry and the spellings that refer to it."""

    key: str
    canonical: str
    aliases: tuple[str, ...]
    category: str


@dataclass(frozen=True)
class KeywordMatch:
    """A keyword occurrence. start_char and end_char index the segment text."""

    key: str
    canonical: str
    category: str
    matched_text: str
    match_type: str
    confidence: float
    segment_id: int
    start_time: float
    end_time: float
    start_char: int
    end_char: int


def parse_dictionary(data: object) -> list[Keyword]:
    """Validate decoded JSON and build keyword entries."""
    if not isinstance(data, dict):
        raise DictionaryError("The dictionary must be a JSON object.")
    keywords = []
    for key, entry in data.items():
        try:
            canonical, category = entry["canonical"], entry["category"]
            aliases = entry["aliases"]
        except (KeyError, TypeError) as error:
            raise DictionaryError(f"Entry '{key}' is missing {error}.") from error
        if category not in CATEGORIES:
            raise DictionaryError(f"Entry '{key}' has unknown category '{category}'.")
        if not isinstance(canonical, str) or not canonical.strip():
            raise DictionaryError(f"Entry '{key}' needs a canonical name.")
        if not isinstance(aliases, list) or not all(
            isinstance(alias, str) and normalize_text(alias) for alias in aliases
        ):
            raise DictionaryError(f"Entry '{key}' has an invalid alias list.")
        unique = tuple(dict.fromkeys([key, *aliases]))
        keywords.append(Keyword(key, canonical.strip(), unique, category))
    return keywords


def load_dictionary(path: Path = DEFAULT_DICTIONARY) -> list[Keyword]:
    """Import a dictionary JSON file."""
    try:
        return parse_dictionary(json.loads(path.read_text(encoding="utf-8-sig")))
    except json.JSONDecodeError as error:
        raise DictionaryError(f"{path.name} is not valid JSON: {error}") from error


def save_dictionary(keywords: Iterable[Keyword], path: Path) -> None:
    """Export a dictionary to UTF-8 JSON."""
    data = {
        k.key: {"canonical": k.canonical, "aliases": list(k.aliases), "category": k.category}
        for k in keywords
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class KeywordMatcher:
    """Find exact and fuzzy keyword mentions in transcript segments."""

    def __init__(self, keywords: Sequence[Keyword], threshold: float = 86.0) -> None:
        if not 0 <= threshold <= 100:
            raise ValueError("threshold must be between 0 and 100")
        self.threshold = threshold
        self._aliases: dict[int, list[tuple[str, Keyword]]] = {}
        for keyword in keywords:
            for alias in {normalize_text(alias) for alias in keyword.aliases}:
                if alias:
                    self._aliases.setdefault(len(alias.split()), []).append((alias, keyword))

    def match_segment(self, segment: Segment) -> list[KeywordMatch]:
        """Return non-overlapping matches in reading order.

        Overlaps prefer exact matches, then longer phrases, then higher scores.
        """
        tokens = tokenize(segment.text)
        found: list[tuple[int, int, KeywordMatch]] = []
        for size, aliases in self._aliases.items():
            for first in range(len(tokens) - size + 1):
                window = tokens[first : first + size]
                phrase = " ".join(token.text for token in window)
                for alias, keyword in aliases:
                    score = self._score(phrase, alias)
                    if score is None:
                        continue
                    start, end = window[0].start, window[-1].end
                    match = KeywordMatch(
                        keyword.key, keyword.canonical, keyword.category,
                        segment.text[start:end], "exact" if phrase == alias else "fuzzy",
                        round(score, 2), segment.id, segment.start, segment.end, start, end,
                    )
                    found.append((first, first + size, match))

        found.sort(key=lambda f: (f[2].match_type != "exact", f[0] - f[1], -f[2].confidence))
        used: set[int] = set()
        accepted = []
        for first, last, match in found:
            positions = set(range(first, last))
            if not positions & used:
                used |= positions
                accepted.append(match)
        return sorted(accepted, key=lambda match: match.start_char)

    def match(self, segments: Iterable[Segment]) -> list[KeywordMatch]:
        """Match every segment."""
        return [match for segment in segments for match in self.match_segment(segment)]

    def _score(self, phrase: str, alias: str) -> float | None:
        if phrase == alias:
            return 100.0
        if min(len(phrase), len(alias)) < MIN_FUZZY_LENGTH:
            return None
        score = fuzz.ratio(phrase, alias, score_cutoff=self.threshold)
        return score if score and score >= self.threshold else None
