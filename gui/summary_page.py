"""Main workspace: transcript and evidence beside the AI minutes."""

from __future__ import annotations

import re
from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHeaderView, QPlainTextEdit, QSplitter, QTabWidget, QTextBrowser,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ai.providers import create_provider
from ai.schemas import UNSPECIFIED, ActionItem, Claim, MeetingSummary
from audio.recorder import stop_playback
from database.local_store import Meeting
from gui.context import AppContext
from gui.theme import THEMES
from gui.widgets import BidiDelegate, Page, button, cell, is_rtl, label, row, table
from speech.timestamps import format_timestamp

CLAIM_TABS = (("Discussion", "discussion_points"), ("Decisions", "decisions"),
              ("Conditions", "conditions"), ("Suggestions", "suggestions"))


def parse_evidence(text: str) -> list[int]:
    """Parse segment numbers such as '1, 4'."""
    parts = [part for part in re.split(r"[,\s]+", text.strip()) if part]
    if not all(part.isascii() and part.isdigit() for part in parts):
        raise ValueError(f"Evidence must be segment numbers such as 1, 4. Found: {text}")
    return [int(part) for part in parts]


class WrappingDelegate(BidiDelegate):
    """Make tree rows tall enough to show all of their text.

    A condition such as "only after approval" must never be cut off.
    """

    def sizeHint(self, option, index) -> QSize:
        """Measure the wrapped text at the current column width."""
        tree = self.parent()
        depth = 2 if index.parent().isValid() else 1
        indent = tree.indentation() * depth if index.column() == 0 else 0
        width = max(40, tree.columnWidth(index.column()) - indent - 12)
        text = str(index.data() or "")
        font = index.data(Qt.FontRole) or option.font
        bounds = QFontMetrics(font).boundingRect(0, 0, width, 100_000, Qt.TextWordWrap, text)
        return QSize(width, bounds.height() + 8)


class EditMinutesDialog(QDialog):
    """Edit every part of the minutes."""

    def __init__(self, minutes: MeetingSummary, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit minutes")
        self.resize(820, 560)
        self.result_minutes: MeetingSummary | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(label("Executive summary", "heading"))
        self.summary = QPlainTextEdit(minutes.summary)
        self.summary.setMaximumHeight(110)
        layout.addWidget(self.summary)
        self.tabs = QTabWidget()
        self.tables = {}
        self._add_tab("Summary evidence", "summary_evidence", ["Evidence"], 0,
                      [[", ".join(map(str, minutes.summary_evidence))]])
        self._add_tab("Action items", "actions", ["Task", "Owner", "Deadline", "Evidence"], 0,
                      [[a.task, a.owner, a.deadline, ", ".join(map(str, a.evidence))]
                       for a in minutes.actions])
        for name, field in CLAIM_TABS:
            self._add_tab(name, field, ["Text", "Evidence"], 0,
                          [[c.text, ", ".join(map(str, c.evidence))]
                           for c in getattr(minutes, field)])
        self._add_tab("Open questions", "open_questions", ["Question"], 0,
                      [[q] for q in minutes.open_questions])
        layout.addWidget(self.tabs)
        self.error = label("", "muted")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_tab(self, name: str, field: str, headers: list[str], stretch: int, rows) -> None:
        widget = table(headers, stretch)
        for values in rows:
            self._add_row(widget, values)
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(widget)
        if field != "summary_evidence":
            layout.addLayout(row(
                button("Add row", lambda: self._add_row(widget, [""] * len(headers))),
                button("Remove row", lambda: widget.removeRow(widget.currentRow())), None))
        self.tables[field] = widget
        self.tabs.addTab(tab, name)

    @staticmethod
    def _add_row(widget, values) -> None:
        index = widget.rowCount()
        widget.insertRow(index)
        for column, value in enumerate(values):
            widget.setItem(index, column, cell(value, editable=True))

    def _rows(self, field: str) -> list[list[str]]:
        widget = self.tables[field]
        rows = [[widget.item(r, c).text().strip() for c in range(widget.columnCount())]
                for r in range(widget.rowCount())]
        return [values for values in rows if any(values)]

    def collect(self) -> MeetingSummary:
        """Build validated minutes from the form."""
        summary = self.summary.toPlainText().strip()
        if not summary:
            raise ValueError("The executive summary cannot be empty.")
        claims = {field: [Claim(text=t, evidence=parse_evidence(e)) for t, e in self._rows(field)]
                  for _, field in CLAIM_TABS}
        actions = [ActionItem(task=t, owner=o or UNSPECIFIED, deadline=d or UNSPECIFIED,
                              evidence=parse_evidence(e)) for t, o, d, e in self._rows("actions")]
        if any(not item.text for items in claims.values() for item in items) or any(
            not action.task for action in actions
        ):
            raise ValueError("Every row needs text.")
        evidence = self._rows("summary_evidence")
        return MeetingSummary(
            summary=summary, summary_evidence=parse_evidence(evidence[0][0]) if evidence else [],
            actions=actions, open_questions=[q for q, in self._rows("open_questions")], **claims)

    def save(self) -> None:
        """Accept valid input or explain the problem."""
        try:
            self.result_minutes = self.collect()
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()


class SummaryPage(Page):
    """Transcript on the left, minutes on the right."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "AI summary")
        self.meeting_label = label("", "heading")
        self.version = label("", "muted")
        self.body.addWidget(self.meeting_label)
        self.body.addWidget(self.version)

        self.transcript = QTextBrowser()
        self.transcript.setOpenLinks(False)
        self.transcript.anchorClicked.connect(
            lambda url: context.play_segment(int(url.toString().removeprefix("segment:"))))
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(label("Transcript (click a time to listen)", "heading"))
        left_layout.addWidget(self.transcript)
        left_layout.addLayout(row(button("Stop audio", stop_playback), None))

        self.minutes = QTreeWidget()
        self.minutes.setHeaderLabels(["Minutes", "Evidence", "Automatic check", "Your review"])
        self.minutes.setWordWrap(True)
        self.minutes.setItemDelegate(WrappingDelegate(self.minutes))
        header = self.minutes.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in ((1, 85), (2, 150), (3, 90)):
            self.minutes.setColumnWidth(column, width)
        # Wrapped rows need new heights whenever the first column changes width.
        header.sectionResized.connect(lambda *_: self.minutes.scheduleDelayedItemsLayout())
        self.minutes.itemDoubleClicked.connect(self._play_evidence)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(label("Minutes (double-click an item to hear its evidence)",
                                     "heading"))
        right_layout.addWidget(self.minutes)
        self.confirm_button = button("Confirm item", lambda: self.review("confirmed"))
        self.reject_button = button("Reject item", lambda: self.review("rejected"))
        right_layout.addLayout(row(self.confirm_button, self.reject_button, None))

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([340, 680])
        self.body.addWidget(splitter, 1)
        self.provider = QComboBox()
        self.provider.addItem("Claude API", "claude")
        self.provider.addItem("Ollama (local)", "ollama")
        self.generate_button = button("Generate", self.generate)
        self.edit_button = button("Edit", self.edit)
        self.verify_button = button("Verify", self.verify)
        self.pdf_button = button("Export PDF / Share", lambda: context.navigate.emit("pdf"))
        self.body.addLayout(row(self.edit_button, self.provider, self.generate_button,
                                self.verify_button, self.pdf_button, None))
        context.meeting_changed.connect(self.refresh)
        context.busy_changed.connect(self._enable)
        context.theme_changed.connect(lambda _: self.refresh())

    def refresh(self) -> None:
        """Show the current meeting."""
        meeting = self.context.meeting
        self.meeting_label.setText(meeting.title if meeting else "No meeting is open.")
        self.transcript.setHtml(self._transcript_html(meeting) if meeting else "")
        self._show_minutes(meeting)
        self._enable()

    def _enable(self) -> None:
        meeting, free = self.context.meeting, not self.context.busy
        has_minutes = bool(meeting and meeting.current)
        self.generate_button.setText("Regenerate" if has_minutes else "Generate")
        self.generate_button.setEnabled(
            bool(meeting and meeting.segments and not meeting.is_demo) and free)
        for widget in (self.edit_button, self.verify_button, self.confirm_button,
                       self.reject_button):
            widget.setEnabled(has_minutes and free)
        self.pdf_button.setEnabled(has_minutes)

    def _transcript_html(self, meeting: Meeting) -> str:
        theme = THEMES.get(str(self.context.preferences.value("theme", "light")), THEMES["light"])
        parts = []
        for segment in meeting.segments:
            text, position = "", 0
            matches = (m for m in meeting.matches if m.segment_id == segment.id)
            for match in sorted(matches, key=lambda m: m.start_char):
                text += escape(segment.text[position:match.start_char])
                text += (f'<span style="background-color:{theme["mark"]}">'
                         f"{escape(segment.text[match.start_char:match.end_char])}</span>")
                position = match.end_char
            text += escape(segment.text[position:])
            direction = "rtl" if is_rtl(segment.text) else "ltr"
            parts.append(
                f'<p><a href="segment:{segment.id}">[{segment.id}] '
                f'{format_timestamp(segment.start)}</a></p><p dir="{direction}">{text}</p>')
        return "".join(parts) or "<p>Transcribe the audio first.</p>"

    def _show_minutes(self, meeting: Meeting | None) -> None:
        self.minutes.clear()
        if not meeting or not meeting.current or not meeting.report:
            self.version.setText("No minutes yet.")
            return
        current, report = meeting.current, meeting.report
        kind = "SAMPLE DATA, no AI used" if meeting.is_demo else f"{current.provider} {current.model}"
        self.version.setText(
            f"Version {current.version} | {kind}{' | edited by you' if current.edited else ''}. "
            "Automatic checks confirm that evidence exists. They cannot prove that the "
            "meaning is correct, so please review each item.")
        actions = iter(current.minutes.actions)
        sections = (("Executive summary", "summary"), ("Key discussion points", "discussion"),
                    ("Decisions", "decision"), ("Action items", "action"),
                    ("Conditions", "condition"), ("Suggestions", "suggestion"))
        times = {s.id: format_timestamp(s.start) for s in meeting.segments}
        for name, claim_type in sections:
            section = self._section(name)
            for index, claim in enumerate(report.claims):
                if claim.claim_type != claim_type:
                    continue
                text = claim.text
                if claim_type == "action":
                    action = next(actions)
                    text += f"\nOwner: {action.owner}\nDeadline: {action.deadline}"
                item = QTreeWidgetItem(section, [
                    text, ", ".join(times.get(i, f"#{i}?") for i in claim.evidence) or "none",
                    "\n".join(claim.warnings) or "Evidence exists", claim.human_status])
                item.setData(0, Qt.UserRole, index)
                item.setToolTip(2, "\n".join(claim.warnings))
            self._none_if_empty(section)
        questions = self._section("Open questions")
        for question in current.minutes.open_questions:
            QTreeWidgetItem(questions, [question])
        self._none_if_empty(questions)
        if report.omissions:
            section = self._section("Possibly missing from the minutes")
            for omission in report.omissions:
                QTreeWidgetItem(section, [omission])

    def _section(self, name: str) -> QTreeWidgetItem:
        section = QTreeWidgetItem(self.minutes, [name])
        font = section.font(0)
        font.setBold(True)
        section.setFont(0, font)
        section.setExpanded(True)
        return section

    @staticmethod
    def _none_if_empty(section: QTreeWidgetItem) -> None:
        if section.childCount() == 0:
            QTreeWidgetItem(section, ["None recorded"])

    def _play_evidence(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        index = item.data(0, Qt.UserRole)
        if index is not None:
            evidence = self.context.meeting.report.claims[index].evidence
            if evidence:
                self.context.play_segment(evidence[0])

    def review(self, status: str) -> None:
        """Record the user's judgement of the selected item."""
        item = self.minutes.currentItem()
        index = item.data(0, Qt.UserRole) if item else None
        if index is None:
            self.context.notify("Select an item in the minutes first.", True)
        elif self.context.idle():
            updated = self.context.meeting.model_copy(deep=True)
            updated.report.claims[index].human_status = status
            if status == "rejected":
                updated.approval = None
            self.context.attempt(lambda: self.context.save_meeting(updated))

    def generate(self) -> None:
        """Create a new version with the selected provider."""
        context, meeting = self.context, self.context.meeting
        created = []
        if not context.attempt(lambda: created.append(
            create_provider(self.provider.currentData(), context.settings))):
            return
        provider = created[0]
        consent = False
        if provider.is_cloud:
            consent = context.confirm(
                self, "Send transcript?",
                f"Send this meeting's transcript to the cloud service '{provider.name}'? It may "
                "contain confidential information and the provider may keep it for a limited "
                "time. Make sure the participants agree.")
            if not consent:
                return

        def done(updated: Meeting) -> None:
            context.save_meeting(updated)
            context.notify(f"Version {updated.current.version} is ready for review.")

        context.run("Generating minutes", lambda _: context.service.summarize(
            meeting, provider, context.keywords, context.threshold, consent), done)

    def edit(self) -> None:
        """Edit the minutes and save a new version."""
        context = self.context
        dialog = EditMinutesDialog(context.meeting.current.minutes, self)
        if dialog.exec() == QDialog.Accepted:
            self.apply_edit(dialog.result_minutes)

    def apply_edit(self, minutes: MeetingSummary) -> None:
        """Store edited minutes."""
        context = self.context
        if minutes != context.meeting.current.minutes and context.idle():
            context.attempt(lambda: context.save_meeting(
                context.service.edit_minutes(context.meeting, minutes, context.keywords)))

    def verify(self) -> None:
        """Repeat the automatic checks."""
        context = self.context
        reviewed = any(c.human_status != "pending" for c in context.meeting.report.claims)
        if reviewed and not context.confirm(
            self, "Verify again", "This resets your confirmed and rejected marks. Continue?"
        ):
            return

        def check() -> None:
            updated = context.service.verify(context.meeting, context.keywords)
            context.save_meeting(updated)
            warnings = sum(len(c.warnings) for c in updated.report.claims)
            context.notify(f"Checked {len(updated.report.claims)} items: "
                           f"{warnings + len(updated.report.omissions)} warning(s).")
        context.attempt(check)
