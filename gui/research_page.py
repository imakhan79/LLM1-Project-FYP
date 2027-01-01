"""Measurements from processed meetings and research result files."""

from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtWidgets import QComboBox

from config.settings import REPORTS_DIR
from gui.context import AppContext
from gui.widgets import Page, button, fill, label, row, table


class ResearchPage(Page):
    """Show measured values only. Nothing is estimated."""

    def __init__(self, context: AppContext, reports: Path = REPORTS_DIR) -> None:
        super().__init__(context, "Research analytics")
        self.reports = reports
        self.body.addWidget(label("Processing measurements on this computer", "heading"))
        self.measurements = table(["Meeting", "Audio (s)", "Transcription (s)",
                                   "Real-time factor", "Summary (s)", "Keywords", "Warnings"], 0)
        self.body.addWidget(self.measurements)
        self.body.addWidget(label("Evaluation results (CSV files in the reports folder)",
                                  "heading"))
        self.files = QComboBox()
        self.files.currentIndexChanged.connect(lambda _: self._show_file())
        self.body.addLayout(row(self.files, button("Refresh", self.refresh),
                                button("Open folder",
                                       lambda: context.open_external(self.reports)), None))
        self.state = label("", "muted")
        self.body.addWidget(self.state)
        self.results = table([""], 0)
        self.body.addWidget(self.results)
        context.library_changed.connect(self.refresh)

    def refresh(self) -> None:
        """Reload measurements and the file list."""
        rows = []
        for meeting in self.context.service.store.list()[0]:
            if meeting.is_demo or not meeting.segments:
                continue
            seconds = meeting.measurements.get("transcription_seconds")
            summary = meeting.measurements.get("summary_seconds")
            report = meeting.report
            rows.append([
                meeting.title, f"{meeting.duration:.1f}",
                f"{seconds:.1f}" if seconds else "-",
                f"{seconds / meeting.duration:.2f}" if seconds and meeting.duration else "-",
                f"{summary:.1f}" if summary else "-", len(meeting.matches),
                sum(len(c.warnings) for c in report.claims) + len(report.omissions)
                if report else "-"])
        fill(self.measurements, rows)
        self.files.blockSignals(True)
        self.files.clear()
        for path in sorted(self.reports.glob("**/*.csv")):
            self.files.addItem(str(path.relative_to(self.reports)), path)
        self.files.blockSignals(False)
        self._show_file()

    def _show_file(self) -> None:
        path = self.files.currentData()
        rows: list[list[str]] = []
        if path:
            try:
                with open(path, encoding="utf-8-sig", newline="") as file:
                    rows = list(csv.reader(file))
                self.state.setText("")
            except (OSError, UnicodeDecodeError, csv.Error) as error:
                self.state.setText(f"Cannot read the file: {error}")
        else:
            self.state.setText("No evaluation has been run yet. Results appear here after "
                               "the research phase, using consented recordings.")
        headers = rows[0] if rows else []
        self.results.setColumnCount(len(headers))
        self.results.setHorizontalHeaderLabels(headers)
        fill(self.results, [r[:len(headers)] for r in rows[1:]])
