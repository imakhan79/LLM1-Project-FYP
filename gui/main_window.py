"""Application window with sidebar navigation."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QSize, QTimer
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow, QProgressBar,
    QStackedWidget, QVBoxLayout, QWidget,
)

from audio.recorder import RecorderState, stop_playback
from config.settings import PRIVATE_DIR, load_settings
from gui.context import AppContext
from gui.dashboard import DashboardPage
from gui.dictionary_page import DictionaryPage
from gui.history_page import HistoryPage
from gui.login import LoginPage
from gui.pdf_page import PdfPage
from gui.recorder_page import AudioPage, RecorderPage, UploadPage
from gui.research_page import ResearchPage
from gui.settings_page import SettingsPage
from gui.summary_page import SummaryPage
from gui.theme import apply_theme, icon
from gui.transcript_page import TranscriptPage
from gui.widgets import label

PAGES = (
    ("dashboard", "Dashboard", 0xE80F, DashboardPage),
    ("record", "Record meeting", 0xE720, RecorderPage),
    ("upload", "Upload audio/video", 0xE898, UploadPage),
    ("audio", "Audio preprocessing", 0xE9E9, AudioPage),
    ("transcript", "Transcript", 0xE8A5, TranscriptPage),
    ("dictionary", "Keyword dictionary", 0xE82D, DictionaryPage),
    ("summary", "AI summary", 0xEA80, SummaryPage),
    ("history", "Meeting history", 0xE81C, HistoryPage),
    ("pdf", "PDF and sharing", 0xE8A1, PdfPage),
    ("research", "Research analytics", 0xE9D9, ResearchPage),
    ("account", "Account", 0xE77B, LoginPage),
    ("settings", "Settings", 0xE713, SettingsPage),
)


ICON_FILE = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"


class MainWindow(QMainWindow):
    """Sidebar, pages, notices and progress."""

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.setWindowTitle("MeetMind AI")
        self.resize(1240, 800)
        self.setMinimumSize(980, 620)
        self.sidebar = QListWidget(objectName="sidebar")
        self.sidebar.setIconSize(QSize(18, 18))
        self.stack = QStackedWidget()
        self.pages = {}
        for key, name, code, page_class in PAGES:
            self.pages[key] = page_class(context)
            self.stack.addWidget(self.pages[key])
            self.sidebar.addItem(QListWidgetItem(icon(code), name))
        self.sidebar.currentRowChanged.connect(self._show_page)
        self.sidebar.itemSelectionChanged.connect(self._follow_selection)

        side = QWidget()
        side.setFixedWidth(220)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)
        side_layout.addWidget(label("MeetMind AI", "brand"))
        side_layout.addWidget(self.sidebar)
        self.notice = label("", "notice")
        self.notice.hide()
        self.progress = QProgressBar()
        self.progress.hide()
        content = QWidget(objectName="page")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.addWidget(self.notice)
        content_layout.addWidget(self.progress)
        content_layout.addWidget(self.stack)
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(side)
        layout.addWidget(content, 1)
        self.setCentralWidget(root)

        self._notice_timer = QTimer(self, singleShot=True)
        self._notice_timer.timeout.connect(self.notice.hide)
        context.notice.connect(self.show_notice)
        context.navigate.connect(self.go)
        context.busy_changed.connect(self._show_busy)
        context.progress_changed.connect(self._show_progress)
        context.theme_changed.connect(lambda name: apply_theme(QApplication.instance(), name))
        self.sidebar.setCurrentRow(0)

    def go(self, key: str) -> None:
        """Open a page by its key."""
        self.sidebar.setCurrentRow([page[0] for page in PAGES].index(key))

    def _follow_selection(self) -> None:
        """Open the selected page when a screen reader selects it directly."""
        for index in self.sidebar.selectedIndexes():
            self.sidebar.setCurrentRow(index.row())

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.stack.currentWidget().refresh()

    def show_notice(self, text: str, error: bool) -> None:
        """Show a message. Errors stay longer."""
        self.notice.setText(text)
        self.notice.setProperty("error", "true" if error else "false")
        self.notice.style().polish(self.notice)
        self.notice.show()
        self._notice_timer.start(12_000 if error else 5_000)

    def _show_busy(self) -> None:
        busy = self.context.busy
        self.progress.setVisible(bool(busy))
        if busy:
            self.progress.setRange(0, 0)
            self.progress.setFormat(f"{busy}...")

    def _show_progress(self, fraction: float) -> None:
        if self.context.busy:
            self.progress.setRange(0, 100)
            self.progress.setValue(int(fraction * 100))
            self.progress.setFormat(f"{self.context.busy}: %p%")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Avoid losing a recording, dictionary edits or a running job."""
        recorder = self.pages["record"].recorder
        reasons = []
        if recorder.state is not RecorderState.IDLE:
            reasons.append("A recording is running. It will be stopped and kept in "
                           "private/recordings.")
        if self.pages["dictionary"].dirty:
            reasons.append("The dictionary has unsaved changes.")
        if self.context.busy:
            reasons.append(f"'{self.context.busy}' is running and its result will be lost. "
                           "Closing waits until it ends.")
        if reasons and not self.context.confirm(
            self, "Close MeetMind AI?", "\n\n".join(reasons)
        ):
            event.ignore()
            return
        if recorder.state is not RecorderState.IDLE:
            self.context.attempt(recorder.stop)
        stop_playback()
        self.context.wait_for_job()
        event.accept()


def run_app() -> int:
    """Start the desktop application."""
    PRIVATE_DIR.mkdir(exist_ok=True)
    logging.basicConfig(filename=PRIVATE_DIR / "app.log", encoding="utf-8",
                        level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MeetMind AI")
    app.setWindowIcon(QIcon(str(ICON_FILE)))
    context = AppContext(load_settings())
    apply_theme(app, str(context.preferences.value("theme", "light")))
    window = MainWindow(context)
    window.show()
    return app.exec()
