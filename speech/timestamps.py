"""Timestamped transcript segments and their JSON storage."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Sequence


class TranscriptError(ValueError):
    """Raised when transcript data is malformed."""


@dataclass(frozen=True)
class Segment:
    """One transcript segment. Times are seconds in the original recording."""

    id: int
    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if self.id < 1:
            raise TranscriptError(f"Segment id must be positive, got {self.id}.")
        if not 0 <= self.start <= self.end:
            raise TranscriptError(f"Segment {self.id} has invalid times.")


def format_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS, or H:MM:SS for long recordings."""
    total = int(seconds)
    hours, minutes, secs = total // 3600, total % 3600 // 60, total % 60
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes:02}:{secs:02}"


def validate_segments(segments: Iterable[Segment]) -> None:
    """Check that segment ids are unique and start times are in order."""
    seen: set[int] = set()
    previous_start = 0.0
    for segment in segments:
        if segment.id in seen:
            raise TranscriptError(f"Duplicate segment id {segment.id}.")
        if segment.start < previous_start:
            raise TranscriptError(f"Segment {segment.id} is out of order.")
        seen.add(segment.id)
        previous_start = segment.start


def save_transcript(segments: Sequence[Segment], path: Path) -> None:
    """Write segments as readable UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"segments": [asdict(segment) for segment in segments]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_transcript(path: Path) -> list[Segment]:
    """Read and validate a transcript JSON file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        segments = [
            Segment(int(s["id"]), float(s["start"]), float(s["end"]), str(s["text"]))
            for s in data["segments"]
        ]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise TranscriptError(f"Invalid transcript file {path.name}: {error}") from error
    validate_segments(segments)
    return segments
