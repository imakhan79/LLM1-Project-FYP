"""Tests for normalization, keyword matching and context extraction."""

from pathlib import Path

import pytest

from dictionary.context_extractor import extract_context
from dictionary.matcher import (
    DictionaryError, KeywordMatcher, load_dictionary, parse_dictionary, save_dictionary,
)
from dictionary.normalizer import normalize_text
from speech.timestamps import Segment


def found(text: str) -> dict[str, str]:
    matches = KeywordMatcher(load_dictionary()).match_segment(Segment(1, 2.0, 4.0, text))
    return {m.canonical: m.match_type for m in matches}


@pytest.mark.parametrize("text", ["PCB", "pcb ready", "P C B", "P.C.B.", "پی سی بی", "پي سي بي"])
def test_pcb_spellings_match_exactly(text: str) -> None:
    assert found(text) == {"Printed Circuit Board": "exact"}


def test_urdu_vowel_marks_and_arabic_letters_are_normalized() -> None:
    assert normalize_text("مُكمل") == normalize_text("مکمل")


def test_fuzzy_match_and_short_word_protection() -> None:
    assert found("aproval") == {"Approval": "fuzzy"}
    assert found("kar lo") == {}


def test_longer_phrase_wins_over_contained_keyword() -> None:
    assert found("printed circuit board") == {"Printed Circuit Board": "exact"}


def test_match_keeps_time_and_original_position() -> None:
    text = "Report, منظوری ke baad"
    match = KeywordMatcher(load_dictionary()).match_segment(Segment(7, 2.0, 4.0, text))[0]
    assert (match.segment_id, match.start_time, match.end_time) == (7, 2.0, 4.0)
    assert text[match.start_char : match.end_char] == "منظوری"


def test_dictionary_round_trip(tmp_path: Path) -> None:
    keywords = load_dictionary()
    save_dictionary(keywords, tmp_path / "copy.json")
    assert load_dictionary(tmp_path / "copy.json") == keywords


@pytest.mark.parametrize(
    "data",
    [[], {"A": {}}, {"A": {"canonical": "A", "aliases": [], "category": "x"}},
     {"A": {"canonical": "A", "aliases": ["!!"], "category": "general"}}],
)
def test_invalid_dictionary_is_rejected(data: object) -> None:
    with pytest.raises(DictionaryError):
        parse_dictionary(data)


def test_context_includes_neighbours() -> None:
    texts = ["hello", "one", "PCB", "two", "bye"]
    segments = [Segment(i, i, i + 1, text) for i, text in enumerate(texts, 1)]
    matches = KeywordMatcher(load_dictionary()).match(segments)
    assert extract_context(segments, matches) == {"Printed Circuit Board": [2, 3, 4]}


def test_website_uses_the_same_dictionary() -> None:
    """website/keywords.json is a copy for the browser version."""
    import json
    from pathlib import Path

    path = Path(__file__).parent.parent / "website" / "keywords.json"
    copy = json.loads(path.read_text(encoding="utf-8"))
    assert copy == [{"name": k.canonical, "aliases": list(k.aliases), "category": k.category}
                    for k in load_dictionary()]
