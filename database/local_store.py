"""Meetings stored on this computer, so the app works offline.

Each meeting has its own folder under private/meetings, which Git ignores. Files
are readable by anyone who can use this Windows account.
"""

from __future__ import annotations

import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from ai.schemas import MeetingSummary
from ai.verifier import VerificationReport
from dictionary.matcher import KeywordMatch
from speech.timestamps import Segment


class StoreError(RuntimeError):
    """Raised when a meeting cannot be read or written."""


class SummaryVersion(BaseModel):
    """One generated or edited version of the minutes."""

    version: int
    provider: str
    model: str
    edited: bool = False
    created_at: datetime
    minutes: MeetingSummary


class Approval(BaseModel):
    """Approval of one exact document for one exact recipient list."""

    document_hash: str
    recipients_hash: str
    version: int
    approved_at: datetime


class SharingLog(BaseModel):
    """A message that was prepared for the user to send."""

    channel: str
    recipient: str
    version: int
    created_at: datetime


class Meeting(BaseModel):
    """Everything known about one meeting."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, pattern="^[0-9a-f]{32}$")
    title: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    participants: list[str] = []
    duration: float = 0.0
    original_file: str | None = None
    wav_file: str | None = None
    processed_file: str | None = None
    graphs: list[str] = []
    segments: list[Segment] = []
    original_texts: dict[int, str] = {}
    matches: list[KeywordMatch] = []
    summaries: list[SummaryVersion] = []
    report: VerificationReport | None = None
    recipients: list[str] = []
    approval: Approval | None = None
    sharing_logs: list[SharingLog] = []
    measurements: dict[str, float] = {}
    cloud_id: str | None = None

    @property
    def current(self) -> SummaryVersion | None:
        """Return the latest minutes."""
        return self.summaries[-1] if self.summaries else None

    @property
    def is_demo(self) -> bool:
        """True when the minutes are built-in sample data."""
        return bool(self.summaries) and self.summaries[0].provider == "demo"


class LocalStore:
    """Read and write meeting folders."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def folder(self, meeting_id: str) -> Path:
        """Return a meeting's folder, rejecting ids that could escape the root."""
        if not re.fullmatch("[0-9a-f]{32}", meeting_id):
            raise StoreError("Invalid meeting id.")
        return self.root / meeting_id

    def save(self, meeting: Meeting) -> None:
        """Write atomically, so a crash cannot leave a half-written file."""
        folder = self.folder(meeting.id)
        temporary = folder / "meeting.json.tmp"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            temporary.write_text(meeting.model_dump_json(indent=2), encoding="utf-8")
            os.replace(temporary, folder / "meeting.json")
        except OSError as error:
            raise StoreError(f"Cannot save the meeting: {error}") from error

    def load(self, meeting_id: str) -> Meeting:
        """Read one meeting."""
        try:
            text = (self.folder(meeting_id) / "meeting.json").read_text(encoding="utf-8")
            return Meeting.model_validate_json(text)
        except (OSError, ValidationError) as error:
            raise StoreError(f"Cannot open meeting {meeting_id}.") from error

    def list(self) -> tuple[list[Meeting], int]:
        """Return meetings, newest first, and the number of unreadable ones."""
        meetings, unreadable = [], 0
        for path in self.root.glob("*/meeting.json"):
            if path.parent.suffix == ".deleted":
                continue
            try:
                meetings.append(self.load(path.parent.name))
            except StoreError:
                unreadable += 1
        return sorted(meetings, key=lambda m: m.created_at, reverse=True), unreadable

    def delete(self, meeting_id: str) -> None:
        """Permanently delete a meeting, including its recordings.

        Windows refuses to rename a folder that holds an open file, so renaming first
        means that a meeting in use is kept whole instead of being half deleted.
        """
        folder = self.folder(meeting_id)
        try:
            shutil.rmtree(folder.rename(folder.with_name(f"{meeting_id}.deleted")))
        except OSError as error:
            raise StoreError(f"Cannot delete the meeting: {error}") from error
