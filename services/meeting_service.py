"""Meeting workflow shared by the screens. Contains no GUI code.

Methods return an updated copy. They never change the meeting passed in, so they
can run on a background thread while the screen shows the old version.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from ai.providers import DEMO_SEGMENTS, DemoProvider, SummaryProvider
from ai.schemas import MeetingSummary
from ai.summarizer import Summarizer
from ai.verifier import EvidenceVerifier
from audio.converter import SUPPORTED_EXTENSIONS, ConversionError, convert_to_wav
from audio.preprocessing import PreprocessingConfig, preprocess_file
from audio.visualization import save_graphs
from database.local_store import Approval, LocalStore, Meeting, SharingLog, SummaryVersion
from dictionary.matcher import Keyword, KeywordMatcher
from speech.timestamps import Segment
from speech.transcriber import Transcriber


class WorkflowError(RuntimeError):
    """Raised when a step is not possible yet."""


def parse_names(text: str) -> list[str]:
    """Split a comma-separated list, removing blanks and duplicates."""
    return list(dict.fromkeys(part.strip() for part in re.split("[,،;\n]", text) if part.strip()))


def _hash(data: object) -> str:
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def document_hash(meeting: Meeting) -> str:
    """Fingerprint everything the approved document depends on."""
    if meeting.current is None:
        raise WorkflowError("Generate the minutes first.")
    return _hash([
        meeting.title, meeting.created_at.isoformat(), meeting.participants,
        meeting.current.version, meeting.current.minutes.model_dump(),
        [[s.id, s.start, s.end, s.text] for s in meeting.segments],
    ])


def recipients_hash(recipients: Sequence[str]) -> str:
    """Fingerprint the recipients, ignoring order and letter case."""
    return _hash(sorted(r.casefold() for r in recipients))


def is_approved(meeting: Meeting) -> bool:
    """True only while the document and recipients match what was approved."""
    return (
        meeting.approval is not None and meeting.current is not None
        and meeting.approval.document_hash == document_hash(meeting)
        and meeting.approval.recipients_hash == recipients_hash(meeting.recipients)
    )


def status_of(meeting: Meeting) -> str:
    """Return a readable workflow status."""
    if is_approved(meeting):
        return "Approved"
    if meeting.summaries:
        return "Pending approval"
    return "Transcribed" if meeting.segments else "Not transcribed"


class MeetingService:
    """Run each step of the workflow."""

    def __init__(self, store: LocalStore) -> None:
        self.store = store
        self._transcriber: Transcriber | None = None

    def create(self, title: str, source: Path, participants: Sequence[str] = ()) -> Meeting:
        """Copy a recording into a new meeting and convert it for processing."""
        if not title.strip():
            raise WorkflowError("Enter a meeting title.")
        if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ConversionError(f"Unsupported file type: {source.suffix or 'none'}")
        if not source.is_file():
            raise ConversionError(f"File not found: {source}")
        meeting = Meeting(title=title.strip(), participants=list(participants))
        folder = self.store.folder(meeting.id)
        try:
            folder.mkdir(parents=True)
            original = folder / f"original{source.suffix.lower()}"
            shutil.copy2(source, original)
            wav = convert_to_wav(original, folder / "audio_16k.wav")
            import soundfile

            meeting.original_file, meeting.wav_file = original.name, wav.name
            meeting.duration = soundfile.info(wav).duration
            self.store.save(meeting)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return meeting

    def create_demo(self, keywords: Sequence[Keyword]) -> Meeting:
        """Create a clearly labelled sample meeting without audio or AI."""
        meeting = Meeting(
            title="DEMO - sample data, not a real meeting", participants=["Ahmed (sample)"],
            segments=list(DEMO_SEGMENTS), duration=DEMO_SEGMENTS[-1].end,
        )
        meeting = self.summarize(meeting, DemoProvider(), keywords)
        self.store.save(meeting)
        return meeting

    def audio_path(self, meeting: Meeting, processed: bool = False) -> Path | None:
        """Return the audio file, or None if there is none."""
        name = meeting.processed_file if processed else meeting.wav_file
        path = self.store.folder(meeting.id) / name if name else None
        return path if path and path.is_file() else None

    def run_dsp(self, meeting: Meeting, config: PreprocessingConfig) -> tuple[Meeting, str]:
        """Create processed audio and graphs, replacing earlier processed output."""
        source = self.audio_path(meeting)
        if source is None:
            raise WorkflowError("This meeting has no audio.")
        folder = self.store.folder(meeting.id)
        temporary, target = folder / "processing.wav", folder / "audio_processed.wav"
        temporary.unlink(missing_ok=True)
        try:
            audio = preprocess_file(source, temporary, config)
            temporary.replace(target)
        except (ValueError, OSError) as error:
            temporary.unlink(missing_ok=True)
            raise WorkflowError(f"Cannot process audio: {error}") from error
        graphs = save_graphs(audio, config, folder / "graphs")
        updated = meeting.model_copy(deep=True)
        updated.processed_file = target.name
        updated.graphs = [f"graphs/{path.name}" for path in graphs]
        text = " → ".join(audio.steps) + f"\nClipped samples: {audio.clipping_ratio:.3%}"
        return updated, text

    def transcribe(
        self, meeting: Meeting, keywords: Sequence[Keyword], threshold: float,
        use_processed: bool, model_size: str, language: str | None, device: str,
        on_progress: Callable[[float], None] | None = None,
    ) -> Meeting:
        """Transcribe and match keywords. Minutes of an older transcript are removed."""
        source = self.audio_path(meeting, use_processed)
        if source is None:
            raise WorkflowError("The selected audio does not exist. Process it first.")
        cached = self._transcriber
        if cached is None or (cached.model_size, cached.device) != (model_size, device):
            cached = self._transcriber = Transcriber(model_size, device)
        started = time.perf_counter()
        segments = cached.transcribe(source, language, on_progress)
        if not segments:
            raise WorkflowError("No speech was detected.")
        updated = meeting.model_copy(deep=True)
        updated.segments, updated.original_texts = segments, {}
        updated.matches = KeywordMatcher(keywords, threshold).match(segments)
        updated.summaries, updated.report, updated.approval = [], None, None
        updated.measurements = {"transcription_seconds": time.perf_counter() - started}
        return updated

    def correct_segment(
        self, meeting: Meeting, segment_id: int, text: str,
        keywords: Sequence[Keyword], threshold: float,
    ) -> Meeting:
        """Correct a segment, keep the original text and check the minutes again."""
        if not text.strip():
            raise WorkflowError("The corrected text cannot be empty.")
        updated = meeting.model_copy(deep=True)
        for index, segment in enumerate(updated.segments):
            if segment.id == segment_id:
                updated.original_texts.setdefault(segment_id, segment.text)
                updated.segments[index] = Segment(
                    segment.id, segment.start, segment.end, text.strip()
                )
                break
        else:
            raise WorkflowError(f"Segment {segment_id} does not exist.")
        updated.matches = KeywordMatcher(keywords, threshold).match(updated.segments)
        return self.verify(updated, keywords) if updated.current else updated

    def summarize(
        self, meeting: Meeting, provider: SummaryProvider, keywords: Sequence[Keyword],
        threshold: float = 86.0, cloud_consent: bool = False,
    ) -> Meeting:
        """Generate a new version of the minutes and verify it."""
        if not meeting.segments:
            raise WorkflowError("Transcribe the meeting first.")
        updated = meeting.model_copy(deep=True)
        updated.matches = KeywordMatcher(keywords, threshold).match(updated.segments)
        started = time.perf_counter()
        minutes = Summarizer(provider).summarize(
            updated.segments, updated.matches, cloud_consent=cloud_consent
        )
        updated.measurements["summary_seconds"] = time.perf_counter() - started
        self._add_version(updated, minutes, provider.name, provider.model, edited=False)
        return self.verify(updated, keywords)

    def edit_minutes(
        self, meeting: Meeting, minutes: MeetingSummary, keywords: Sequence[Keyword]
    ) -> Meeting:
        """Save user edits as a new version and verify it."""
        if meeting.current is None:
            raise WorkflowError("Generate the minutes first.")
        updated = meeting.model_copy(deep=True)
        source = meeting.current
        self._add_version(updated, minutes, source.provider, source.model, edited=True)
        return self.verify(updated, keywords)

    def verify(self, meeting: Meeting, keywords: Sequence[Keyword]) -> Meeting:
        """Check evidence again. Human review statuses go back to pending."""
        if meeting.current is None:
            raise WorkflowError("Generate the minutes first.")
        updated = meeting.model_copy(deep=True)
        verifier = EvidenceVerifier(updated.segments, keywords)
        updated.report = verifier.verify(updated.current.minutes)
        return updated

    def approve(self, meeting: Meeting) -> Meeting:
        """Approve the current document for the current recipients."""
        if meeting.current is None or meeting.report is None:
            raise WorkflowError("Generate the minutes first.")
        if not meeting.report.references_valid:
            raise WorkflowError("Some claims have no valid evidence. Edit the minutes first.")
        if any(claim.human_status == "rejected" for claim in meeting.report.claims):
            raise WorkflowError("You rejected a claim. Edit the minutes first.")
        updated = meeting.model_copy(deep=True)
        updated.approval = Approval(
            document_hash=document_hash(updated),
            recipients_hash=recipients_hash(updated.recipients),
            version=updated.current.version, approved_at=datetime.now(timezone.utc),
        )
        return updated

    def log_share(self, meeting: Meeting, channel: str, recipient: str) -> Meeting:
        """Record a prepared message. Requires a valid approval."""
        if not is_approved(meeting):
            raise WorkflowError("Approve this version and recipient list first.")
        updated = meeting.model_copy(deep=True)
        updated.sharing_logs.append(SharingLog(
            channel=channel, recipient=recipient, version=updated.current.version,
            created_at=datetime.now(timezone.utc),
        ))
        return updated

    @staticmethod
    def _add_version(
        meeting: Meeting, minutes: MeetingSummary, provider: str, model: str, edited: bool
    ) -> None:
        meeting.summaries.append(SummaryVersion(
            version=len(meeting.summaries) + 1, provider=provider, model=model,
            edited=edited, created_at=datetime.now(timezone.utc), minutes=minutes,
        ))
