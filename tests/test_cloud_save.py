"""Saving a meeting, checked against the tables and columns in schema.sql."""

import re
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from config.settings import load_settings
from database.local_store import LocalStore
from database.meetings import MeetingRepository
from database.supabase_client import DatabaseError
from dictionary.matcher import load_dictionary
from gui.context import AppContext
from gui.main_window import MainWindow
from services.meeting_service import MeetingService, is_approved

SCHEMA = (Path(__file__).parent.parent / "database" / "schema.sql").read_text(encoding="utf-8")
TABLES = {
    name: set(re.findall(r"^  ([a-z_]+) (?:uuid|text|integer|int|numeric|real|double|boolean"
                         r"|jsonb|timestamptz|smallint|bigint)", body, re.M))
    for name, body in re.findall(r"create table public\.(\w+) \((.*?)\n\);", SCHEMA, re.S)
}


class FakeQuery:
    """One request. Unknown tables or columns fail as they would in Postgres."""

    def __init__(self, database: "FakeClient", table: str) -> None:
        self.rows, self.table = database.data.setdefault(table, []), table
        self.fail, self.action, self.filters = database.fail_on == table, "select", {}

    def insert(self, rows):
        for row in rows:
            assert row.keys() <= TABLES[self.table], row.keys() - TABLES[self.table]
        self.action, self.payload = "insert", rows
        return self

    def update(self, changes):
        assert changes.keys() <= TABLES[self.table]
        self.action, self.payload = "update", changes
        return self

    def delete(self):
        self.action = "delete"
        return self

    def select(self, *_):
        return self

    order = limit = lambda self, *_, **__: self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def execute(self):
        if self.fail:
            raise DatabaseError("connection lost")
        found = [r for r in self.rows if all(r[k] == v for k, v in self.filters.items())]
        if self.action == "insert":
            found = [{"id": str(uuid.uuid4()), **row} for row in self.payload]
            self.rows.extend(found)
        elif self.action == "update":
            for row in found:
                row.update(self.payload)
        elif self.action == "delete":
            self.rows[:] = [r for r in self.rows if r not in found]
        return type("Response", (), {"data": found})


class FakeClient:
    def __init__(self, fail_on: str = "") -> None:
        self.data, self.fail_on = {}, fail_on

    def table(self, name):
        assert name in TABLES, name
        return FakeQuery(self, name)


@pytest.fixture
def shared(tmp_path: Path):
    """An approved meeting with one prepared message."""
    service = MeetingService(LocalStore(tmp_path))
    meeting = service.create_demo(load_dictionary())
    meeting.recipients = ["a@example.com"]
    return service, service.log_share(service.approve(meeting), "email", "a@example.com")


def save(client, meeting) -> str:
    current = meeting.current
    return MeetingRepository(client).save_result(
        meeting.title, meeting.segments, meeting.matches, current.minutes, meeting.report,
        current.provider, current.model, meeting.participants, meeting.original_texts,
        meeting.approval, is_approved(meeting), meeting.sharing_logs)


def test_schema_was_parsed() -> None:
    assert len(TABLES) == 15 and {"document_hash", "summary_id"} <= TABLES["approvals"]


def test_whole_meeting_is_saved_and_linked(shared) -> None:
    client, (_, meeting) = FakeClient(), shared
    meeting_id = save(client, meeting)
    data = client.data
    assert data["meetings"][0]["status"] == "approved"
    assert len(data["transcript_segments"]) == 3
    assert data["decisions"] and data["action_items"] and data["evidence"]
    assert data["approvals"][0]["summary_id"] == data["summaries"][0]["id"]
    assert data["sharing_logs"][0]["approval_id"] == data["approvals"][0]["id"]
    assert all(row["meeting_id"] == meeting_id for name, rows in data.items()
               if name != "meetings" for row in rows)


def test_outdated_approval_is_not_saved_as_approved(shared) -> None:
    client, (_, meeting) = FakeClient(), shared
    meeting.recipients = ["b@example.com"]
    save(client, meeting)
    assert client.data["approvals"][0]["status"] == "invalidated"
    assert client.data["meetings"][0]["status"] == "summarized"


def test_logs_of_an_earlier_approval_are_left_out(shared) -> None:
    client, (_, meeting) = FakeClient(), shared
    meeting.sharing_logs[0].created_at = meeting.approval.approved_at - timedelta(minutes=1)
    save(client, meeting)
    assert not client.data.get("sharing_logs")


def test_failed_save_leaves_no_meeting(shared) -> None:
    client = FakeClient(fail_on="approvals")
    with pytest.raises(DatabaseError):
        save(client, shared[1])
    assert client.data["meetings"] == []


def test_save_button_replaces_the_earlier_copy(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    context, client = AppContext(load_settings({}), tmp_path), FakeClient()
    monkeypatch.setattr(context, "confirm", lambda *a: True)
    monkeypatch.setattr(context, "require_user", lambda: True)
    monkeypatch.setattr(context, "client", lambda: client)
    window = MainWindow(context)
    window.pages["dashboard"].demo()
    window.go("history")
    history = window.pages["history"]
    for _ in range(2):
        history.local_table.selectRow(0)
        history.upload()
        end = time.monotonic() + 20
        while context.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        assert window.notice.text() == "Saved to Supabase."
    saved = context.service.store.list()[0][0]
    assert [row["id"] for row in client.data["meetings"]] == [saved.cloud_id]
    window.close()
