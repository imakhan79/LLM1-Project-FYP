"""Validated structure of AI-generated meeting minutes."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

UNSPECIFIED = "unspecified"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Claim(_Strict):
    """A statement with the ids of the segments that support it."""

    text: str
    evidence: list[int]


class ActionItem(_Strict):
    """A commitment. Unknown owner or deadline is 'unspecified'."""

    task: str
    owner: str = Field(description="Name stated in the transcript, or 'unspecified'")
    deadline: str = Field(description="Deadline stated in the transcript, or 'unspecified'")
    evidence: list[int]


class MeetingSummary(_Strict):
    """Complete English minutes for one meeting."""

    summary: str
    summary_evidence: list[int]
    discussion_points: list[Claim]
    decisions: list[Claim]
    actions: list[ActionItem]
    conditions: list[Claim]
    suggestions: list[Claim]
    open_questions: list[str]
