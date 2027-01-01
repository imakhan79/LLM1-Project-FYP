"""Dashboard and meeting history screens."""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout

from database.local_store import Meeting
from gui.context import AppContext
from gui.widgets import Page, button, card, fill, label, row, table
from services.meeting_service import status_of
from speech.timestamps import format_timestamp


def meeting_row(meeting: Meeting) -> list[str]:
    """Return the table cells for a meeting."""
    return [meeting.title, f"{meeting.created_at.astimezone():%d %b %Y, %H:%M}",
            format_timestamp(meeting.duration), status_of(meeting)]


class DashboardPage(Page):
    """Totals calculated from the stored meetings."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Dashboard")
        self.numbers = {}
        grid = QGridLayout()
        names = ("Total meetings", "Total recording duration", "Pending approvals",
                 "Generated summaries")
        for column, name in enumerate(names):
            frame, layout = card()
            self.numbers[name] = label("0", "number")
            layout.addWidget(self.numbers[name])
            layout.addWidget(label(name, "muted"))
            grid.addWidget(frame, 0, column)
        self.body.addLayout(grid)
        self.processing = label("", "muted")
        self.body.addWidget(self.processing)
        self.body.addLayout(row(
            button("Record meeting", lambda: context.navigate.emit("record")),
            button("Upload audio/video", lambda: context.navigate.emit("upload")),
            button("Create demo meeting", self.demo), None))
        self.body.addWidget(label("Recent meetings (double-click to open)", "heading"))
        self.recent = table(["Title", "Date", "Duration", "Status"], 0)
        self.recent.cellDoubleClicked.connect(self._open)
        self.body.addWidget(self.recent)
        self.meetings: list[Meeting] = []
        context.library_changed.connect(self.refresh)
        context.busy_changed.connect(self._show_processing)

    def refresh(self) -> None:
        """Recalculate totals. Demo meetings are listed but not counted."""
        self.meetings, unreadable = self.context.service.store.list()
        real = [m for m in self.meetings if not m.is_demo]
        values = (len(real), format_timestamp(sum(m.duration for m in real)),
                  sum(status_of(m) == "Pending approval" for m in real),
                  sum(not v.edited for m in real for v in m.summaries))
        for widget, value in zip(self.numbers.values(), values):
            widget.setText(str(value))
        fill(self.recent, [meeting_row(m) for m in self.meetings[:8]])
        if unreadable:
            self.context.notify(f"{unreadable} meeting file(s) could not be read.", True)
        self._show_processing()

    def _show_processing(self) -> None:
        self.processing.setText(f"Processing status: {self.context.busy or 'nothing running'}")

    def _open(self, index: int, _column: int) -> None:
        if self.context.idle():
            self.context.open_meeting(self.meetings[index])
            self.context.navigate.emit("summary")

    def demo(self) -> None:
        """Create the labelled sample meeting."""
        if self.context.idle():
            def create() -> None:
                self.context.open_meeting(
                    self.context.service.create_demo(self.context.keywords))
                self.context.library_changed.emit()
                self.context.navigate.emit("summary")
            self.context.attempt(create)
