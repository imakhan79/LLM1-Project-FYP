"""Tests for local storage, approval, sharing, PDF and the desktop interface."""

import shutil
import sys
import time
from email import message_from_bytes
from pathlib import Path

import numpy as np
import pytest
import soundfile
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication

from ai.schemas import Claim
from config.settings import load_settings
from database.local_store import LocalStore, StoreError
from dictionary.matcher import load_dictionary
from export.email_sender import prepare_email
from export.pdf_generator import generate_pdf, shape_text
from export.whatsapp_share import normalize_phone, whatsapp_link
from audio.recorder import Microphone
from gui import recorder_page
from gui.context import AppContext
from gui.main_window import PAGES, MainWindow
from gui.summary_page import EditMinutesDialog
from gui.theme import apply_theme
from gui.widgets import is_rtl
from scripts.diagnose import CheckResult, Status
from services.meeting_service import (
    MeetingService, WorkflowError, is_approved, parse_names, status_of,
)
from speech.timestamps import Segment
from speech.transcriber import Transcriber

KEYWORDS = load_dictionary()
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg missing")


@pytest.fixture
def service(tmp_path: Path) -> MeetingService:
    return MeetingService(LocalStore(tmp_path / "meetings"))


def test_store_round_trip_and_damaged_file(service: MeetingService) -> None:
    meeting = service.create_demo(KEYWORDS)
    assert service.store.load(meeting.id) == meeting
    (service.store.folder(meeting.id) / "meeting.json").write_text("{", encoding="utf-8")
    assert service.store.list() == ([], 1)
    with pytest.raises(StoreError):
        service.store.delete("../outside")


def test_approval_depends_on_document_and_recipients(service: MeetingService) -> None:
    meeting = service.create_demo(KEYWORDS)
    meeting.recipients = ["a@example.com"]
    with pytest.raises(WorkflowError):
        service.log_share(meeting, "email", "a@example.com")
    approved = service.approve(meeting)
    assert is_approved(approved) and not is_approved(meeting)
    assert service.log_share(approved, "email", "a@example.com").sharing_logs
    assert not is_approved(approved.model_copy(update={"recipients": ["b@example.com"]}))
    assert not is_approved(approved.model_copy(update={"title": "Other"}))
    corrected = service.correct_segment(approved, 3, "We could order two boards.", KEYWORDS, 86)
    assert not is_approved(corrected)
    assert corrected.original_texts == {3: "We could order another board."}


def test_rejected_or_unsupported_claims_block_approval(service: MeetingService) -> None:
    meeting = service.create_demo(KEYWORDS)
    meeting.report.claims[0].human_status = "rejected"
    with pytest.raises(WorkflowError, match="rejected"):
        service.approve(meeting)
    minutes = meeting.current.minutes.model_copy(deep=True)
    minutes.decisions.append(Claim(text="Invented", evidence=[]))
    edited = service.edit_minutes(meeting, minutes, KEYWORDS)
    assert (edited.current.version, edited.current.edited) == (2, True)
    with pytest.raises(WorkflowError, match="evidence"):
        service.approve(edited)


def test_pdf_handles_markup_and_urdu(service: MeetingService, tmp_path: Path) -> None:
    meeting = service.create_demo(KEYWORDS)
    meeting.title, meeting.participants = "A <b>& B", ["احمد"]
    assert shape_text("احمد") != "احمد"
    assert generate_pdf(meeting, tmp_path / "m.pdf").read_bytes().startswith(b"%PDF")


def test_email_is_an_unsent_draft(tmp_path: Path) -> None:
    pdf = tmp_path / "m.pdf"
    pdf.write_bytes(b"%PDF-test")
    draft = prepare_email("Hi\r\nBcc: x@y.zz", ["a@example.com"], pdf, tmp_path / "d.eml")
    message = message_from_bytes(draft.read_bytes())
    assert message["X-Unsent"] == "1" and message["Bcc"] is None
    assert message.get_payload()[1].get_payload(decode=True) == b"%PDF-test"
    with pytest.raises(ValueError):
        prepare_email("x", ["not an email"], pdf, tmp_path / "d.eml")


def test_whatsapp_numbers() -> None:
    assert normalize_phone("0300 1234567") == "923001234567"
    assert whatsapp_link("+92 300-1234567").startswith("https://wa.me/923001234567?text=")
    with pytest.raises(ValueError):
        normalize_phone("123")


def test_text_direction() -> None:
    assert is_rtl("احمد PCB") and is_rtl("1. احمد")
    assert not is_rtl("PCB کی testing") and not is_rtl("")


def test_parse_names() -> None:
    assert parse_names("Ahmed, Sara، علی, Ahmed,") == ["Ahmed", "Sara", "علی"]


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = QApplication.instance() or QApplication([])
    context = AppContext(load_settings({}), tmp_path)
    context.opened, context.questions = [], []
    monkeypatch.setattr(context, "open_external", lambda t: context.opened.append(t) or True)
    monkeypatch.setattr(context, "confirm", lambda *a: context.questions.append(a[2]) or True)
    apply_theme(app, "light")
    window = MainWindow(context)
    window.show()
    yield window
    window.close()


def wait(window: MainWindow, seconds: float = 30) -> None:
    end = time.monotonic() + seconds
    while window.context.busy and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert not window.context.busy
    QApplication.processEvents()


def test_every_page_opens_without_a_meeting(window: MainWindow) -> None:
    for key, *_ in PAGES:
        window.go(key)
        QApplication.processEvents()
        assert window.stack.currentWidget() is window.pages[key]
    assert window.pages["dashboard"].numbers["Total meetings"].text() == "0"


def test_demo_review_approve_and_share(window: MainWindow) -> None:
    context = window.context
    window.pages["dashboard"].demo()
    summary = window.pages["summary"]
    assert window.stack.currentWidget() is summary
    assert "SAMPLE DATA" in summary.version.text()
    assert not summary.generate_button.isEnabled()
    window.pages["dashboard"].refresh()
    assert window.pages["dashboard"].numbers["Total meetings"].text() == "0"

    summary.minutes.setCurrentItem(summary.minutes.topLevelItem(2).child(0))
    summary.review("confirmed")
    assert context.meeting.report.claims[2].human_status == "confirmed"

    window.go("pdf")
    pdf = window.pages["pdf"]
    assert pdf.document.pageCount() >= 1
    assert not pdf.email_button.isEnabled()
    pdf.recipients.setText("a@example.com, 03001234567")
    pdf._save_recipients()
    pdf.approve()
    assert status_of(context.meeting) == "Approved"
    pdf.email()
    pdf.whatsapp()
    assert [log.channel for log in context.meeting.sharing_logs] == ["email", "whatsapp"]
    assert context.opened[0].name == "draft.eml"
    pdf.recipients.setText("b@example.com")
    pdf._save_recipients()
    assert not is_approved(context.meeting) and not pdf.email_button.isEnabled()


def test_declining_confirmation_shares_nothing(window: MainWindow, monkeypatch) -> None:
    context = window.context
    window.pages["dashboard"].demo()
    window.go("pdf")
    pdf = window.pages["pdf"]
    pdf.recipients.setText("a@example.com")
    pdf._save_recipients()
    pdf.approve()
    monkeypatch.setattr(context, "confirm", lambda *a: False)
    pdf.email()
    assert context.opened == [] and context.meeting.sharing_logs == []


def test_edit_dialog_round_trip_and_validation(window: MainWindow) -> None:
    window.pages["dashboard"].demo()
    minutes = window.context.meeting.current.minutes
    dialog = EditMinutesDialog(minutes, window)
    assert dialog.collect() == minutes
    dialog.tables["decisions"].item(0, 1).setText("two")
    dialog.save()
    assert dialog.result_minutes is None and "segment numbers" in dialog.error.text()


@needs_ffmpeg
def test_upload_dsp_transcribe_and_correct(window: MainWindow, tmp_path: Path, monkeypatch) -> None:
    context = window.context
    source = tmp_path / "talk.wav"
    soundfile.write(source, 0.2 * np.sin(np.arange(44_100) / 10), 44_100)
    upload = window.pages["upload"]
    upload.set_file(source)
    upload.import_button.click()
    wait(window)
    audio = window.pages["audio"]
    assert window.stack.currentWidget() is audio
    assert context.meeting.duration == pytest.approx(1, abs=0.01)
    audio.dsp_button.click()
    wait(window)
    assert audio.graphs.count() == 4 and audio.source.count() == 2

    monkeypatch.setattr(Transcriber, "transcribe",
                        lambda self, *_: [Segment(1, 0, 1, "aaj PCB test hoga")])
    audio.transcribe_button.click()
    wait(window)
    page = window.pages["transcript"]
    assert window.stack.currentWidget() is page
    page.table.item(0, 2).setText("کل PCB test hoga")
    saved = context.service.store.load(context.meeting.id)
    assert saved.segments[0].text == "کل PCB test hoga"
    assert saved.original_texts == {1: "aaj PCB test hoga"}

    window.pages["summary"].generate()
    assert "ANTHROPIC_API_KEY" in window.notice.text()
    window.go("history")
    history = window.pages["history"]
    history.local_table.selectRow(0)
    history.delete()
    assert context.meeting is None and context.service.store.list() == ([], 0)


def test_job_errors_are_shown(window: MainWindow) -> None:
    def fail(_progress):
        raise WorkflowError("clear message")
    window.context.run("Test", fail, lambda _: None)
    wait(window)
    assert window.notice.text() == "clear message"


def test_dictionary_edit_is_validated_and_saved(window: MainWindow) -> None:
    page = window.pages["dictionary"]
    before = len(window.context.keywords)
    page.add()
    assert not page.save()
    page.table.item(before, 0).setText("Relay")
    page.table.item(before, 2).setText("relays, ریلے")
    assert page.save()
    assert load_dictionary(window.context.dictionary_path)[-1].aliases == ("Relay", "relays", "ریلے")


def test_selecting_a_sidebar_item_opens_its_page(window: MainWindow) -> None:
    """Screen readers change the selection without changing the current row."""
    index = window.sidebar.model().index(window.sidebar.count() - 1, 0)
    window.sidebar.selectionModel().select(index, QItemSelectionModel.ClearAndSelect)
    assert window.stack.currentWidget() is window.pages["settings"]


def test_system_check_shows_problems_first(window: MainWindow) -> None:
    page = window.pages["settings"]
    page._show_results([CheckResult("a", Status.OK, ""), CheckResult("b", Status.FAIL, ""),
                        CheckResult("c", Status.WARN, "")])
    assert [page.results.item(row, 0).text() for row in range(3)] == ["b", "c", "a"]


def test_meeting_can_be_deleted_after_its_pdf_was_shown(window: MainWindow) -> None:
    window.pages["dashboard"].demo()
    window.go("pdf")
    pdf = window.pages["pdf"]
    pdf.recipients.setText("a@example.com")
    pdf._save_recipients()
    pdf.approve()
    assert pdf.document.pageCount() >= 1
    window.go("history")
    window.pages["history"].local_table.selectRow(0)
    window.pages["history"].delete()
    assert window.context.service.store.list() == ([], 0)


def test_real_microphone_is_preferred_to_stereo_mix(window: MainWindow, monkeypatch) -> None:
    devices = [Microphone(1, "Stereo Mix", 44_100), Microphone(2, "Microphone Array", 44_100)]
    monkeypatch.setattr(recorder_page, "list_microphones", lambda: devices)
    page = window.pages["record"]
    for default, expected in (("Stereo Mix", 2), ("Headset", None)):
        monkeypatch.setattr(recorder_page, "default_microphone_name", lambda name=default: name)
        page.load_microphones()
        assert page.microphone.currentData() == expected


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locking")
def test_meeting_in_use_is_not_half_deleted(service: MeetingService) -> None:
    meeting = service.create_demo(KEYWORDS)
    with open(service.store.folder(meeting.id) / "in_use.txt", "w"):
        with pytest.raises(StoreError):
            service.store.delete(meeting.id)
    assert service.store.load(meeting.id) == meeting
    service.store.delete(meeting.id)
    assert list(service.store.root.iterdir()) == []
