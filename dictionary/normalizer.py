"""Text normalization for English, Roman Urdu and Urdu script."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Arabic keyboard letters that look the same as their Urdu counterparts.
_LETTER_MAP = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ـ": None})
# Arabic vowel marks are not word characters, so they are listed explicitly.
_MARKS = "\u0610-\u061a\u064b-\u065f\u0670"
_TOKEN_PATTERN = re.compile(rf"[\w{_MARKS}]+")


@dataclass(frozen=True)
class Token:
    """A normalized word with its position in the original text."""

    text: str
    start: int
    end: int


def normalize_word(word: str) -> str:
    """Normalize Unicode form, letter variants, vowel marks and case."""
    composed = unicodedata.normalize("NFKC", word).translate(_LETTER_MAP)
    return "".join(c for c in composed if unicodedata.category(c) != "Mn").casefold()


def tokenize(text: str) -> list[Token]:
    """Split text into normalized tokens that keep their original positions."""
    tokens = []
    for match in _TOKEN_PATTERN.finditer(text):
        normalized = normalize_word(match.group())
        if normalized:
            tokens.append(Token(normalized, match.start(), match.end()))
    return tokens


def normalize_text(text: str) -> str:
    """Return normalized words joined by single spaces."""
    return " ".join(token.text for token in tokenize(text))
