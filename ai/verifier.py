"""Rule-based checks of AI minutes against the transcript.

Two kinds of result are kept apart:
- Reference validation: the cited segments exist. This is certain.
- Content warnings: simple language rules found something suspicious. They can
  miss errors and raise false alarms.
Neither proves that a claim is semantically correct, so every claim starts as
"pending" human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from ai.schemas import UNSPECIFIED, MeetingSummary
from dictionary.matcher import Keyword
from dictionary.normalizer import normalize_text
from speech.timestamps import Segment

_DAY_NAMES = {
    "monday": ("monday", "peer", "somwar", "پیر", "سوموار"),
    "tuesday": ("tuesday", "mangal", "منگل"),
    "wednesday": ("wednesday", "budh", "بدھ"),
    "thursday": ("thursday", "jumerat", "jumeraat", "جمعرات"),
    "friday": ("friday", "juma", "jumma", "جمعہ"),
    "saturday": ("saturday", "hafta", "ہفتہ"),
    "sunday": ("sunday", "itwar", "اتوار"),
    "tomorrow": ("tomorrow", "kal", "کل"),
}
_DAYS = {normalize_text(a): day for day, names in _DAY_NAMES.items() for a in names}
_DAY = "|".join(sorted(map(re.escape, _DAYS), key=len, reverse=True))
_CORRECTION = re.compile(
    rf"\b({_DAY})\b(?: ko| tak)? (?:nahi|nahin|no|not|sorry|balke|نہیں|بلکہ)(?: balke| بلکہ)? ({_DAY})\b"
)
_NEGATION = re.compile(r"\b(?:nahi|nahin|mat|not|never|don t|do not|نہیں|مت)\b")
_CONDITION = re.compile(
    r"\b(?:k[ae]y? baad|agar|jab tak|after|if|unless|until|only when|کے بعد|اگر|جب تک)\b"
)
_SUGGESTION = re.compile(
    r"\b(?:we could|could we|maybe|perhaps|shayad|kar sakte|suggest|mashwara|شاید|مشورہ)\b"
)
_ENGLISH_NEGATION = re.compile(r"\b(?:not|no|never|don t|avoid|hold|withhold|wait|until|only)\b")


@dataclass(frozen=True)
class Cues:
    """Language cues found in one segment."""

    negation: bool
    condition: bool
    suggestion: bool
    corrections: tuple[tuple[str, str], ...]


@dataclass
class ClaimReview:
    """Verification result for one claim."""

    claim_type: str
    text: str
    evidence: list[int]
    reference_valid: bool
    warnings: list[str] = field(default_factory=list)
    human_status: str = "pending"


@dataclass
class VerificationReport:
    """Results for all claims plus transcript content the minutes may have lost."""

    claims: list[ClaimReview]
    omissions: list[str]

    @property
    def references_valid(self) -> bool:
        """True when every claim cites existing segments."""
        return all(claim.reference_valid for claim in self.claims)


def detect_cues(text: str) -> Cues:
    """Find corrections, negation, conditions and suggestions in a segment."""
    normalized = normalize_text(text)
    corrections = tuple(
        (_DAYS[old], _DAYS[new]) for old, new in _CORRECTION.findall(normalized)
    )
    # The "nahi" in "Tuesday, nahi Thursday" corrects a date. It negates no task.
    remaining = _CORRECTION.sub(" ", normalized)
    return Cues(
        bool(_NEGATION.search(remaining)),
        bool(_CONDITION.search(normalized)),
        bool(_SUGGESTION.search(normalized)),
        corrections,
    )


def _days_in(text: str) -> set[str]:
    return {_DAYS[word] for word in normalize_text(text).split() if word in _DAYS}


class EvidenceVerifier:
    """Check minutes against the transcript they were generated from."""

    def __init__(self, segments: Sequence[Segment], keywords: Iterable[Keyword] = ()) -> None:
        self._segments = {segment.id: segment for segment in segments}
        self._cues = {segment.id: detect_cues(segment.text) for segment in segments}
        self._names = [
            {normalize_text(alias) for alias in (k.canonical, *k.aliases)}
            for k in keywords if k.category == "name"
        ]

    def verify(self, minutes: MeetingSummary) -> VerificationReport:
        """Check every claim and look for dropped conditions."""
        claims = [self._review("summary", minutes.summary, minutes.summary_evidence)]
        groups = (
            ("discussion", minutes.discussion_points), ("decision", minutes.decisions),
            ("condition", minutes.conditions), ("suggestion", minutes.suggestions),
        )
        for claim_type, items in groups:
            claims += [self._review(claim_type, item.text, item.evidence) for item in items]
        for action in minutes.actions:
            review = self._review("action", action.task, action.evidence)
            self._check_owner(review, action.owner)
            self._check_deadline(review, action.deadline)
            claims.append(review)

        conditional = {i for item in minutes.conditions for i in item.evidence}
        omissions = [
            f"Segment {i} states a condition that the minutes do not list."
            for i, cues in self._cues.items() if cues.condition and i not in conditional
        ]
        return VerificationReport(claims, omissions)

    def _review(self, claim_type: str, text: str, evidence: list[int]) -> ClaimReview:
        unknown = [i for i in evidence if i not in self._segments]
        review = ClaimReview(claim_type, text, evidence, bool(evidence) and not unknown)
        if not evidence:
            review.warnings.append("Unsupported: no evidence is cited.")
        if unknown:
            review.warnings.append(f"Unsupported: segments {unknown} do not exist.")

        cues = [self._cues[i] for i in evidence if i in self._cues]
        if claim_type in {"decision", "action"} and cues:
            if all(cue.suggestion for cue in cues):
                review.warnings.append("The evidence sounds like a suggestion.")
            if all(cue.negation for cue in cues) and not _ENGLISH_NEGATION.search(
                normalize_text(text)
            ):
                review.warnings.append("The evidence is negative but the claim is not.")
        self._check_superseded(review, text)
        return review

    def _check_superseded(self, review: ClaimReview, text: str) -> None:
        mentioned = _days_in(text)
        for segment_id in review.evidence:
            cues = self._cues.get(segment_id)
            for old, new in cues.corrections if cues else ():
                if old in mentioned and new not in mentioned:
                    message = f"Contradiction: {old.title()} was corrected to {new.title()}."
                    if message not in review.warnings:
                        review.warnings.append(message)

    def _evidence_text(self, review: ClaimReview) -> str:
        texts = (self._segments[i].text for i in review.evidence if i in self._segments)
        return f" {normalize_text(' '.join(texts))} "

    def _check_owner(self, review: ClaimReview, owner: str) -> None:
        name = normalize_text(owner)
        if not name or name == UNSPECIFIED:
            review.warnings.append("Owner is missing.")
            return
        spellings = {name}.union(*(names for names in self._names if name in names))
        text = self._evidence_text(review)
        if not any(f" {spelling} " in text for spelling in spellings):
            review.warnings.append(f"Owner '{owner}' is not in the cited evidence.")

    def _check_deadline(self, review: ClaimReview, deadline: str) -> None:
        value = normalize_text(deadline)
        if not value or value == UNSPECIFIED:
            review.warnings.append("Deadline is missing.")
            return
        text = self._evidence_text(review)
        days = _days_in(deadline)
        if not (f" {value} " in text or (days and days <= _days_in(text))):
            review.warnings.append(f"Deadline '{deadline}' is not in the cited evidence.")
        self._check_superseded(review, deadline)
