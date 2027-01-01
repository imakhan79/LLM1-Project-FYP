"""State and background jobs shared by all screens."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QWidget

from ai.providers import ProviderError
from ai.summarizer import ConsentRequiredError
from audio.converter import ConversionError
from audio.recorder import RecordingError, play, stop_playback
from config.settings import PRIVATE_DIR, Settings
from database.local_store import LocalStore, Meeting, StoreError
from database.supabase_client import DatabaseError, create_supabase
from dictionary.matcher import DictionaryError, Keyword, load_dictionary, save_dictionary
from export.pdf_generator import PdfError
from services.meeting_service import MeetingService, WorkflowError
from speech.transcriber import TranscriptionError

log = logging.getLogger("meetmind")

EXPECTED_ERRORS = (
    ProviderError, ConsentRequiredError, ConversionError, RecordingError, StoreError,
    DatabaseError, DictionaryError, PdfError, WorkflowError, TranscriptionError,
)


def describe_error(error: Exception) -> str:
    """Return a user-facing message, logging anything unexpected."""
    if isinstance(error, EXPECTED_ERRORS):
        return str(error)
    log.error("Unexpected error", exc_info=error)
    return f"Unexpected {type(error).__name__}. Details are in private/app.log."


class Job(QThread):
    """Run one function on a background thread."""

    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(float)

    def __init__(self, function: Callable[[Callable[[float], None]], Any], parent: QObject):
        super().__init__(parent)
        self._function = function

    def run(self) -> None:
        """Execute the function and report its result."""
        try:
            result = self._function(self.progress.emit)
        except Exception as error:
            self.failed.emit(describe_error(error))
        else:
            self.succeeded.emit(result)


class AppContext(QObject):
    """Connect screens to services. Only one background job runs at a time."""

    meeting_changed = Signal()
    library_changed = Signal()
    account_changed = Signal()
    dictionary_changed = Signal()
    busy_changed = Signal()
    progress_changed = Signal(float)
    notice = Signal(str, bool)
    navigate = Signal(str)
    theme_changed = Signal(str)

    def __init__(self, settings: Settings, root: Path = PRIVATE_DIR) -> None:
        super().__init__()
        self.settings = settings
        self.root = root
        self.preferences = QSettings(str(root / "preferences.ini"), QSettings.IniFormat)
        self.service = MeetingService(LocalStore(root / "meetings"))
        self.meeting: Meeting | None = None
        self.user_email = ""
        self.busy = ""
        self._client = None
        self._job: Job | None = None
        self._on_done: Callable[[Any], None] | None = None
        self.dictionary_path = root / "keywords.json"
        self.keywords: list[Keyword] = self._load_keywords()

    # Preferences and dictionary

    @property
    def threshold(self) -> float:
        """Fuzzy matching threshold from 0 to 100."""
        return float(self.preferences.value("threshold", 86.0))

    def _load_keywords(self) -> list[Keyword]:
        if self.dictionary_path.exists():
            try:
                return load_dictionary(self.dictionary_path)
            except (DictionaryError, OSError) as error:
                log.error("Using the default dictionary: %s", error)
        return load_dictionary()

    def set_keywords(self, keywords: list[Keyword]) -> None:
        """Save the user's dictionary."""
        save_dictionary(keywords, self.dictionary_path)
        self.keywords = keywords
        self.dictionary_changed.emit()

    # Meetings

    def open_meeting(self, meeting: Meeting | None) -> None:
        """Make a meeting current."""
        stop_playback()
        self.meeting = meeting
        self.meeting_changed.emit()

    def save_meeting(self, meeting: Meeting) -> None:
        """Store a changed meeting and refresh the screens."""
        self.service.store.save(meeting)
        if self.meeting is None or self.meeting.id == meeting.id:
            self.meeting = meeting
            self.meeting_changed.emit()
        self.library_changed.emit()

    def play_segment(self, segment_id: int) -> None:
        """Play the original recording for a transcript segment."""
        if self.meeting is None:
            return
        segment = next((s for s in self.meeting.segments if s.id == segment_id), None)
        path = self.service.audio_path(self.meeting)
        if segment is None:
            self.notify(f"Segment {segment_id} does not exist.", True)
        elif path is None:
            self.notify("This meeting has no audio to play.", True)
        else:
            self.attempt(lambda: play(path, segment.start, segment.end))

    # Account

    def client(self):
        """Return the Supabase client, creating it on first use."""
        if self._client is None:
            self._client = create_supabase(self.settings)
        return self._client

    def set_user(self, email: str) -> None:
        """Record who is signed in."""
        self.user_email = email
        self.account_changed.emit()

    def require_user(self) -> bool:
        """Return True if signed in. Otherwise open the account screen."""
        if not self.user_email:
            self.notify("Sign in first.", True)
            self.navigate.emit("account")
        return bool(self.user_email)

    # Messages

    def notify(self, text: str, error: bool = False) -> None:
        """Show a temporary message."""
        self.notice.emit(text, error)

    def confirm(self, parent: QWidget, title: str, text: str) -> bool:
        """Ask a question whose default answer is No."""
        answer = QMessageBox.question(
            parent, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        return answer == QMessageBox.Yes

    def open_external(self, target: str | Path) -> bool:
        """Open a file, folder or link with the default Windows program."""
        url = QUrl.fromLocalFile(str(target)) if isinstance(target, Path) else QUrl(target)
        return QDesktopServices.openUrl(url)

    def attempt(self, action: Callable[[], Any]) -> bool:
        """Run a quick action and show any error."""
        try:
            action()
            return True
        except Exception as error:
            self.notify(describe_error(error), True)
            return False

    # Background jobs

    def idle(self) -> bool:
        """Return True if data may be changed now."""
        if self.busy:
            self.notify(f"Please wait: {self.busy}", True)
        return not self.busy

    def run(
        self, label: str, function: Callable[[Callable[[float], None]], Any],
        on_done: Callable[[Any], None],
    ) -> bool:
        """Run function(report_progress) in the background, then on_done(result)."""
        if not self.idle():
            return False
        self.busy, self._on_done = label, on_done
        self._job = Job(function, self)
        # Queued connections to this object run on the GUI thread.
        self._job.succeeded.connect(self._succeeded, Qt.QueuedConnection)
        self._job.failed.connect(self._failed, Qt.QueuedConnection)
        self._job.progress.connect(self.progress_changed, Qt.QueuedConnection)
        self.busy_changed.emit()
        self._job.start()
        return True

    @Slot(object)
    def _succeeded(self, result: Any) -> None:
        callback = self._on_done
        self._finish()
        self.attempt(lambda: callback(result))

    @Slot(str)
    def _failed(self, message: str) -> None:
        self._finish()
        self.notify(message, True)

    def _finish(self) -> None:
        job, self._job, self._on_done, self.busy = self._job, None, None, ""
        job.wait()
        job.deleteLater()
        self.busy_changed.emit()

    def wait_for_job(self) -> None:
        """Block until the running job has ended. Used when closing."""
        if self._job is not None:
            self._job.wait()
