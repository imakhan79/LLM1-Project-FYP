"""PDF preview, approval and sharing."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QFileDialog, QLineEdit

from export.email_sender import is_email, prepare_email
from export.pdf_generator import generate_pdf
from export.whatsapp_share import normalize_phone, whatsapp_link
from gui.context import AppContext
from gui.widgets import Page, button, label, row
from services.meeting_service import WorkflowError, is_approved, parse_names


class PdfPage(Page):
    """Approve the exact document and recipients before sharing."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "PDF and sharing", "Changing the document or the recipients "
                         "cancels the approval. The app never sends anything by itself.")
        self.meeting_label = label("", "heading")
        self.body.addWidget(self.meeting_label)
        self.recipients = QLineEdit()
        self.recipients.setPlaceholderText("name@example.com, 0300 1234567")
        self.recipients.editingFinished.connect(self._save_recipients)
        self.body.addLayout(row(label("Recipients", wrap=False), self.recipients))
        self.approve_button = button("Approve", self.approve)
        self.export_button = button("Export PDF", self.export)
        self.email_button = button("Prepare email", self.email)
        self.whatsapp_button = button("Open WhatsApp", self.whatsapp)
        self.body.addLayout(row(self.approve_button, self.export_button, self.email_button,
                                self.whatsapp_button, None))
        self.log = label("", "muted")
        self.body.addWidget(self.log)
        self.document = QPdfDocument(self)
        self._buffer = QBuffer(self)
        self.view = QPdfView(self)
        self.view.setDocument(self.document)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.body.addWidget(self.view, 1)
        context.meeting_changed.connect(self._changed)
        context.busy_changed.connect(self._enable)

    def _changed(self) -> None:
        if self.isVisible():
            self.refresh()

    @property
    def folder(self) -> Path:
        """Return the current meeting's folder."""
        return self.context.service.store.folder(self.context.meeting.id)

    @property
    def pdf(self) -> Path:
        """Return the preview file."""
        return self.folder / "minutes.pdf"

    def refresh(self) -> None:
        """Rebuild the preview."""
        meeting = self.context.meeting
        ready = bool(meeting and meeting.current)
        approved = ready and is_approved(meeting)
        self.meeting_label.setText(
            f"{meeting.title} | {'Approved' if approved else 'Not approved'}" if ready
            else "Generate the minutes first.")
        self.recipients.setText(", ".join(meeting.recipients) if meeting else "")
        logs = meeting.sharing_logs[-3:] if meeting else []
        self.log.setText("\n".join(
            f"{entry.created_at.astimezone():%d %b %Y, %H:%M}: {entry.channel} prepared for "
            f"{entry.recipient} (version {entry.version})" for entry in reversed(logs)))
        self.document.close()
        self._buffer.close()
        if ready and self.context.attempt(lambda: generate_pdf(meeting, self.pdf)):
            self.context.attempt(self._load_preview)
        self._enable()

    def _load_preview(self) -> None:
        """Show the PDF from memory. Windows cannot delete or replace an open file."""
        self._buffer.setData(self.pdf.read_bytes())
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.document.load(self._buffer)

    def _enable(self) -> None:
        meeting, free = self.context.meeting, not self.context.busy
        ready = bool(meeting and meeting.current)
        approved = ready and is_approved(meeting)
        self.recipients.setEnabled(ready and free)
        self.approve_button.setEnabled(ready and free and not approved)
        self.export_button.setEnabled(ready)
        names = meeting.recipients if meeting else []
        self.email_button.setEnabled(approved and free and any(map(is_email, names)))
        self.whatsapp_button.setEnabled(approved and free and not all(map(is_email, names)))

    def _save_recipients(self) -> None:
        meeting = self.context.meeting
        names = parse_names(self.recipients.text())
        if meeting and names != meeting.recipients and self.context.idle():
            def save() -> None:
                for name in names:
                    if not is_email(name):
                        normalize_phone(name)
                self.context.save_meeting(
                    meeting.model_copy(update={"recipients": names}, deep=True))
            try:
                save()
            except ValueError as error:
                self.context.notify(f"{error}. Enter emails or phone numbers.", True)
                self.recipients.setText(", ".join(meeting.recipients))

    def approve(self) -> None:
        """Approve after confirmation."""
        context, meeting = self.context, self.context.meeting
        claims = meeting.report.claims
        pending = sum(c.human_status == "pending" for c in claims)
        warnings = sum(len(c.warnings) for c in claims) + len(meeting.report.omissions)
        if context.confirm(
            self, "Approve minutes",
            f"Approve version {meeting.current.version}?\n\nItems you have not reviewed: {pending}"
            f"\nAutomatic warnings: {warnings}"
            f"\nRecipients: {', '.join(meeting.recipients) or 'none'}"
        ):
            context.attempt(lambda: context.save_meeting(context.service.approve(meeting)))

    def export(self) -> None:
        """Save a copy of the PDF."""
        name, _ = QFileDialog.getSaveFileName(self, "Export PDF", "meeting_minutes.pdf",
                                              "PDF (*.pdf)")
        if name and self.context.attempt(lambda: shutil.copyfile(self.pdf, name)):
            self.context.notify("PDF exported.")

    def email(self) -> None:
        """Open an unsent email draft with the PDF attached."""
        meeting = self.context.meeting
        names = [name for name in meeting.recipients if is_email(name)]
        if self.context.confirm(self, "Prepare email", "Open a draft with the PDF attached to:\n"
                                + "\n".join(names) + "\n\nYou send it yourself."):
            def prepare() -> None:
                draft = prepare_email(meeting.title, names, self.pdf, self.folder / "draft.eml")
                if not self.context.open_external(draft):
                    raise WorkflowError(f"No email program could open the draft: {draft}")
                self._log("email", names)
            self.context.attempt(prepare)

    def whatsapp(self) -> None:
        """Open WhatsApp chats. The user attaches the PDF and sends."""
        meeting = self.context.meeting
        phones = [name for name in meeting.recipients if not is_email(name)]
        if self.context.confirm(
            self, "Open WhatsApp", "Open a WhatsApp chat for:\n" + "\n".join(phones)
            + "\n\nThis shares the phone numbers with WhatsApp. The PDF folder also opens, "
            "so you can attach minutes.pdf and send it yourself."
        ):
            def share() -> None:
                for phone in phones:
                    if not self.context.open_external(whatsapp_link(phone)):
                        raise WorkflowError("Windows could not open the WhatsApp link.")
                self.context.open_external(self.folder)
                self._log("whatsapp", phones)
            self.context.attempt(share)

    def _log(self, channel: str, names: list[str]) -> None:
        meeting = self.context.meeting
        for name in names:
            meeting = self.context.service.log_share(meeting, channel, name)
        self.context.save_meeting(meeting)
