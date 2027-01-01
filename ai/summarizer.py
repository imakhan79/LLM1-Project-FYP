"""Summarize transcripts of any length with the selected provider."""

from __future__ import annotations

from typing import Sequence

from ai.prompts import SYSTEM_PROMPT, build_reconcile_prompt, build_summary_prompt
from ai.providers import SummaryProvider
from ai.schemas import MeetingSummary
from dictionary.context_extractor import extract_context
from dictionary.matcher import KeywordMatch
from speech.timestamps import Segment


class ConsentRequiredError(PermissionError):
    """Raised when a transcript would leave the computer without consent."""


def split_into_chunks(
    segments: Sequence[Segment], max_chars: int, overlap: int
) -> list[list[Segment]]:
    """Split by text length, repeating `overlap` segments between chunks."""
    if max_chars < 1 or overlap < 0:
        raise ValueError("max_chars must be positive and overlap cannot be negative")
    chunks: list[list[Segment]] = []
    start = 0
    while start < len(segments):
        end, size = start, 0
        while end < len(segments) and (end == start or size + len(segments[end].text) <= max_chars):
            size += len(segments[end].text)
            end += 1
        chunks.append(list(segments[start:end]))
        if end == len(segments):
            break
        start = max(start + 1, end - overlap)
    return chunks


def cited_ids(summary: MeetingSummary) -> set[int]:
    """Return every segment id cited anywhere in the minutes."""
    claims = [*summary.discussion_points, *summary.decisions, *summary.actions,
              *summary.conditions, *summary.suggestions]
    return set(summary.summary_evidence).union(*(claim.evidence for claim in claims))


class Summarizer:
    """Coordinate consent, chunking and reconciliation."""

    def __init__(
        self, provider: SummaryProvider, max_chars: int = 24_000, overlap: int = 4,
        system: str = SYSTEM_PROMPT, use_context: bool = True,
    ) -> None:
        self.provider = provider
        self.max_chars = max_chars
        self.overlap = overlap
        self.system = system
        self.use_context = use_context

    def summarize(
        self,
        segments: Sequence[Segment],
        matches: Sequence[KeywordMatch] = (),
        cloud_consent: bool = False,
    ) -> MeetingSummary:
        """Create minutes.

        Raises:
            ConsentRequiredError: If the provider is remote and the user has not
                agreed to send this transcript.
        """
        if not segments:
            raise ValueError("The transcript is empty.")
        if self.provider.is_cloud and not cloud_consent:
            raise ConsentRequiredError("Consent is required to send this transcript.")

        partials = []
        for chunk in split_into_chunks(segments, self.max_chars, self.overlap):
            ids = {segment.id for segment in chunk}
            chunk_matches = [match for match in matches if match.segment_id in ids]
            context = extract_context(chunk, chunk_matches) if self.use_context else None
            partials.append(
                self.provider.generate(
                    build_summary_prompt(chunk, chunk_matches, context), self.system
                )
            )
        if len(partials) == 1:
            return partials[0]
        cited = set().union(*(cited_ids(partial) for partial in partials))
        sources = [segment for segment in segments if segment.id in cited]
        return self.provider.generate(build_reconcile_prompt(partials, sources), self.system)
