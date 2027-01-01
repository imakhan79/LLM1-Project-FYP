"""Collect the transcript segments surrounding keyword matches."""

from __future__ import annotations

from typing import Iterable, Sequence

from dictionary.matcher import KeywordMatch
from speech.timestamps import Segment

# Common verbs and negations would select almost the whole meeting.
CONTEXT_CATEGORIES = frozenset({
    "technical", "name", "abbreviation", "deadline", "condition",
    "decision", "correction", "suggestion",
})


def extract_context(
    segments: Sequence[Segment], matches: Iterable[KeywordMatch], window: int = 1
) -> dict[str, list[int]]:
    """Map each canonical keyword to the segment ids around its mentions.

    Args:
        segments: Transcript in chronological order.
        matches: Keyword matches from the same transcript.
        window: Number of neighbouring segments to include on each side.
    """
    if window < 0:
        raise ValueError("window cannot be negative")
    position = {segment.id: index for index, segment in enumerate(segments)}
    selected: dict[str, set[int]] = {}
    for match in matches:
        if match.category not in CONTEXT_CATEGORIES or match.segment_id not in position:
            continue
        index = position[match.segment_id]
        nearby = segments[max(0, index - window) : index + window + 1]
        selected.setdefault(match.canonical, set()).update(s.id for s in nearby)
    return {name: sorted(ids, key=position.__getitem__) for name, ids in selected.items()}
