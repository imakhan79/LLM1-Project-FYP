"""Transcript viewer and correction screen."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog
from pathlib import Path

from audio.recorder import stop_playback
from gui.context import AppContext
from gui.widgets import Page, button, cell, label, row, table
from speech.timestamps import format_timestamp, save_transcript


class TranscriptPage(Page):
    """Edit text and play each segment."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Transcript", "Double-click text to correct it. "
                         "The original recognition result is kept.")
        self.meeting_label = label("", "heading")
        self.table = table(["#", "Time", "Text", "Keywords", "Corrected"], 2)
        self.table.itemChanged.connect(self._edited)
        self.body.addWidget(self.meeting_label)
        self.body.addWidget(self.table)
        self.body.addLayout(row(
            button("Play selected", self.play), button("Stop", stop_playback),
            button("Export JSON", self.export),
            button("Go to AI summary", lambda: context.navigate.emit("summary")), None))
        context.meeting_changed.connect(self.refresh)

    def refresh(self) -> None:
        """Show all segments."""
        meeting = self.context.meeting
        self.meeting_label.setText(meeting.title if meeting else "No meeting is open.")
        segments = meeting.segments if meeting else []
        found: dict[int, list[str]] = {}
        for match in meeting.matches if meeting else []:
            names = found.setdefault(match.segment_id, [])
            if match.canonical not in names:
                names.append(match.canonical)
        self.table.blockSignals(True)
        self.table.setRowCount(len(segments))
        for index, segment in enumerate(segments):
            corrected = segment.id in meeting.original_texts
            values = (segment.id, format_timestamp(segment.start), segment.text,
                      ", ".join(found.get(segment.id, [])), "Yes" if corrected else "")
            for column, value in enumerate(values):
                item = cell(value, editable=column == 2)
                item.setData(Qt.UserRole, segment.id)
                if corrected:
                    item.setToolTip(f"Original: {meeting.original_texts[segment.id]}")
                self.table.setItem(index, column, item)
        self.table.blockSignals(False)

    def _edited(self, item) -> None:
        context = self.context
        segment_id, text = item.data(Qt.UserRole), item.text()
        if context.idle():
            context.attempt(lambda: context.save_meeting(context.service.correct_segment(
                context.meeting, segment_id, text, context.keywords, context.threshold)))
        self.refresh()

    def play(self) -> None:
        """Play the selected segment."""
        item = self.table.item(self.table.currentRow(), 0)
        if item is None:
            self.context.notify("Select a segment first.", True)
        else:
            self.context.play_segment(item.data(Qt.UserRole))

    def export(self) -> None:
        """Save the transcript as JSON."""
        meeting = self.context.meeting
        if not meeting or not meeting.segments:
            self.context.notify("There is no transcript to export.", True)
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export", "transcript.json", "JSON (*.json)")
        if name and self.context.attempt(lambda: save_transcript(meeting.segments, Path(name))):
            self.context.notify("Transcript exported.")
