"""Meeting history on this computer and in Supabase."""

from __future__ import annotations

from PySide6.QtWidgets import QInputDialog, QTabWidget, QVBoxLayout, QWidget

from database.local_store import Meeting
from database.meetings import MeetingRepository
from gui.context import AppContext
from gui.dashboard import meeting_row
from gui.widgets import Page, button, fill, row, table
from services.meeting_service import is_approved


class HistoryPage(Page):
    """Open, rename, delete and upload meetings."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Meeting history")
        self.meetings: list[Meeting] = []
        self.cloud: list[dict] = []
        self.local_table = table(["Title", "Date", "Duration", "Status", "Supabase"], 0)
        self.local_table.cellDoubleClicked.connect(lambda *_: self.open())
        self.cloud_table = table(["Title", "Date", "Status"], 0)
        tabs = QTabWidget()
        for name, widget, buttons in (
            ("This computer", self.local_table, (
                button("Open", self.open), button("Rename", self.rename),
                button("Save to Supabase", self.upload), button("Delete", self.delete), None)),
            ("Supabase", self.cloud_table, (
                button("Load list", self.load_cloud),
                button("Delete from Supabase", self.delete_cloud), None)),
        ):
            tab = QWidget()
            layout = QVBoxLayout(tab)
            layout.addWidget(widget)
            layout.addLayout(row(*buttons))
            tabs.addTab(tab, name)
        self.body.addWidget(tabs)
        context.library_changed.connect(self.refresh)
        context.account_changed.connect(lambda: self._show_cloud([]))

    def refresh(self) -> None:
        """Reload the local list."""
        self.meetings, _ = self.context.service.store.list()
        fill(self.local_table, [
            meeting_row(m) + ["Saved copy" if m.cloud_id else "No"] for m in self.meetings])

    def _selected(self) -> Meeting | None:
        index = self.local_table.currentRow()
        if not 0 <= index < len(self.meetings):
            self.context.notify("Select a meeting first.", True)
            return None
        return self.meetings[index] if self.context.idle() else None

    def open(self) -> None:
        """Open the selected meeting."""
        if meeting := self._selected():
            self.context.open_meeting(meeting)
            self.context.navigate.emit("summary")

    def rename(self) -> None:
        """Change the title."""
        if meeting := self._selected():
            title, accepted = QInputDialog.getText(
                self, "Rename", "Meeting title", text=meeting.title)
            if accepted and title.strip():
                changed = meeting.model_copy(update={"title": title.strip()}, deep=True)
                self.context.attempt(lambda: self._store(changed))

    def _store(self, meeting: Meeting) -> None:
        if self.context.meeting and self.context.meeting.id == meeting.id:
            self.context.save_meeting(meeting)
        else:
            self.context.service.store.save(meeting)
            self.context.library_changed.emit()

    def delete(self) -> None:
        """Delete the local meeting after confirmation."""
        meeting = self._selected()
        if meeting and self.context.confirm(
            self, "Delete meeting", f"Permanently delete '{meeting.title}' and its recording "
            "from this computer? A copy in Supabase is not deleted."
        ):
            def remove() -> None:
                if self.context.meeting and self.context.meeting.id == meeting.id:
                    self.context.open_meeting(None)
                self.context.service.store.delete(meeting.id)
                self.context.library_changed.emit()
            self.context.attempt(remove)

    def upload(self) -> None:
        """Save the transcript and minutes, but not the audio, to Supabase."""
        meeting = self._selected()
        if not meeting or not self.context.require_user():
            return
        if meeting.current is None or meeting.report is None:
            self.context.notify("Generate the minutes before saving to Supabase.", True)
            return
        replace = " It replaces the copy saved earlier." if meeting.cloud_id else ""
        if not self.context.confirm(self, "Save to Supabase", "Save the transcript, participants, "
                                    "minutes, approval and recipients of prepared messages to "
                                    f"Supabase? Audio is not uploaded.{replace}"):
            return

        def work(_progress) -> str:
            repository = MeetingRepository(self.context.client())
            current = meeting.current
            # An approval of an older version does not belong to the saved minutes.
            approval = meeting.approval
            if approval and approval.version != current.version:
                approval = None
            new_id = repository.save_result(
                meeting.title, meeting.segments, meeting.matches, current.minutes,
                meeting.report, current.provider, current.model, meeting.participants,
                meeting.original_texts, approval, is_approved(meeting), meeting.sharing_logs)
            # The old copy goes only after the new one is complete.
            old = {row["id"] for row in repository.history(1000)} & {meeting.cloud_id}
            for meeting_id in old:
                repository.delete(meeting_id, confirmed=True)
            return new_id

        def done(cloud_id: str) -> None:
            self._store(meeting.model_copy(update={"cloud_id": cloud_id}, deep=True))
            self.context.notify("Saved to Supabase.")

        self.context.run("Saving to Supabase", work, done)

    def _show_cloud(self, rows: list[dict]) -> None:
        self.cloud = rows
        fill(self.cloud_table,
             [[r["title"], r["meeting_date"][:16].replace("T", " "), r["status"]] for r in rows])

    def load_cloud(self) -> None:
        """Load the signed-in user's meetings."""
        if self.context.require_user():
            self.context.run(
                "Loading from Supabase",
                lambda _: MeetingRepository(self.context.client()).history(), self._show_cloud)

    def delete_cloud(self) -> None:
        """Delete the selected Supabase copy after confirmation."""
        index = self.cloud_table.currentRow()
        if not 0 <= index < len(self.cloud):
            self.context.notify("Select a meeting first.", True)
            return
        chosen = self.cloud[index]
        if self.context.confirm(self, "Delete from Supabase",
                                f"Permanently delete '{chosen['title']}' from Supabase?"):
            def done(_result) -> None:
                self._show_cloud([r for r in self.cloud if r["id"] != chosen["id"]])
                for meeting in self.context.service.store.list()[0]:
                    if meeting.cloud_id == chosen["id"]:
                        self._store(meeting.model_copy(update={"cloud_id": None}, deep=True))
            self.context.run(
                "Deleting from Supabase",
                lambda _: MeetingRepository(self.context.client())
                .delete(chosen["id"], confirmed=True), done)
