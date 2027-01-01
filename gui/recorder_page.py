"""Recording, upload and audio preprocessing screens."""

from __future__ import annotations

import uuid
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QLineEdit, QProgressBar,
    QScrollArea, QVBoxLayout, QWidget,
)

from audio.converter import SUPPORTED_EXTENSIONS
from audio.preprocessing import PreprocessingConfig
from audio.recorder import (
    Recorder, RecorderState, default_microphone_name, list_microphones, play, stop_playback,
)
from database.local_store import Meeting
from gui.context import AppContext
from gui.widgets import Page, Waveform, button, card, label, row
from services.meeting_service import parse_names
from speech.timestamps import format_timestamp


class _CreatePage(Page):
    """Shared title and participant fields."""

    def __init__(self, context: AppContext, title: str, subtitle: str) -> None:
        super().__init__(context, title, subtitle)
        frame, self.card = card()
        self.form = QFormLayout()
        self.title, self.participants = QLineEdit(), QLineEdit()
        self.participants.setPlaceholderText("Ahmed, Sara (optional)")
        self.form.addRow("Meeting title", self.title)
        self.form.addRow("Participants", self.participants)
        self.card.addLayout(self.form)
        self.body.addWidget(frame)
        self.body.addStretch()

    def create_from(self, source: Path, after=None) -> None:
        """Create a meeting from a file and open the preprocessing screen."""
        title, names = self.title.text(), parse_names(self.participants.text())
        if not title.strip():
            self.context.notify("Enter a meeting title.", True)
            return

        def done(meeting: Meeting) -> None:
            if after:
                after()
            self.title.clear()
            self.participants.clear()
            self.context.open_meeting(meeting)
            self.context.library_changed.emit()
            self.context.navigate.emit("audio")

        self.context.run("Importing audio",
                         lambda _: self.context.service.create(title, source, names), done)


class RecorderPage(_CreatePage):
    """Microphone recording."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Record meeting",
                         "Record only when everyone in the meeting has agreed.")
        self.recorder = Recorder()
        self.path: Path | None = None
        self.microphone = QComboBox()
        self.form.addRow("Microphone", self.microphone)
        self.waveform = Waveform()
        self.level = QProgressBar()
        self.level.setRange(-60, 0)
        self.level.setValue(-60)
        self.level.setFormat("Level: %v dBFS")
        self.time = label("00:00", "number")
        self.start_button = button("Start", self.start)
        self.pause_button = button("Pause", self.pause)
        self.stop_button = button("Stop", self.stop)
        self.play_button = button("Play", self.play)
        self.use_button = button("Use this recording", self.use)
        self.refresh_button = button("Refresh microphones", self.load_microphones)
        self.card.addWidget(self.time)
        self.card.addWidget(self.waveform)
        self.card.addWidget(self.level)
        self.card.addLayout(row(self.start_button, self.pause_button, self.stop_button, None,
                                self.refresh_button))
        self.card.addLayout(row(self.play_button, self.use_button, None))
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._tick)
        self.load_microphones()
        self._show_state()

    def load_microphones(self) -> None:
        """Fill the device list."""
        self.microphone.clear()
        name = default_microphone_name()
        self.microphone.addItem(f"Windows default: {name}" if name else "Windows default", None)

        def load() -> None:
            for device in list_microphones():
                self.microphone.addItem(f"{device.index}: {device.name}", device.index)
                # Stereo Mix records the computer's own sound, not speech in the room.
                if ("stereo mix" in name.casefold() and self.microphone.currentIndex() == 0
                        and "microphone" in device.name.casefold()):
                    self.microphone.setCurrentIndex(self.microphone.count() - 1)
        self.context.attempt(load)

    def _show_state(self) -> None:
        idle = self.recorder.state is RecorderState.IDLE
        for widget in (self.start_button, self.microphone, self.refresh_button):
            widget.setEnabled(idle)
        self.pause_button.setEnabled(not idle)
        self.stop_button.setEnabled(not idle)
        paused = self.recorder.state is RecorderState.PAUSED
        self.pause_button.setText("Resume" if paused else "Pause")
        for widget in (self.play_button, self.use_button):
            widget.setEnabled(idle and self.path is not None)

    def _tick(self) -> None:
        self.time.setText(format_timestamp(self.recorder.duration))
        self.level.setValue(int(np.clip(self.recorder.level_dbfs, -60, 0)))
        self.waveform.set_samples(self.recorder.waveform)

    def start(self) -> None:
        """Start a new recording. An unused one is kept unless the user agrees."""
        if self.path and not self.context.confirm(
            self, "New recording", "Discard the recording you have not used yet?"
        ):
            return
        stop_playback()
        path = self.context.root / "recordings" / f"{uuid.uuid4().hex}.wav"
        if self.context.attempt(
            lambda: self.recorder.start(path, self.microphone.currentData())
        ):
            self._discard()
            self.path = path
            self.timer.start()
        self._show_state()

    def pause(self) -> None:
        """Pause or resume."""
        paused = self.recorder.state is RecorderState.PAUSED
        self.context.attempt(self.recorder.resume if paused else self.recorder.pause)
        self._show_state()

    def stop(self) -> None:
        """Finish recording."""
        self.timer.stop()
        self.context.attempt(self.recorder.stop)
        self._tick()
        self._show_state()
        if self.recorder.overflowed:
            self.context.notify("The computer was too slow and some audio was lost.", True)
        elif self.recorder.nearly_silent:
            self.context.notify("Almost no sound was recorded. Choose another microphone, check "
                                "that it is not muted, and record again.", True)

    def play(self) -> None:
        """Play the recording."""
        if self.path:
            self.context.attempt(lambda: play(self.path))

    def use(self) -> None:
        """Turn the recording into a meeting."""
        if self.path:
            stop_playback()
            self.create_from(self.path, self._used)

    def _used(self) -> None:
        # The meeting folder now holds an identical copy.
        self._discard()
        self.time.setText("00:00")
        self.waveform.set_samples(np.zeros(0))
        self._show_state()

    def _discard(self) -> None:
        if self.path:
            self.path.unlink(missing_ok=True)
            self.path = None


class UploadPage(_CreatePage):
    """Import an existing audio or video file."""

    def __init__(self, context: AppContext) -> None:
        types = ", ".join(sorted(e[1:].upper() for e in SUPPORTED_EXTENSIONS))
        super().__init__(context, "Upload audio/video",
                         f"Supported: {types}. The file is copied, never changed.")
        self.path: Path | None = None
        self.file = label("No file selected", "muted")
        self.import_button = button("Import", lambda: self.create_from(self.path, self._clear))
        self.import_button.setEnabled(False)
        self.card.addLayout(row(button("Choose file", self.choose), self.file))
        self.card.addLayout(row(self.import_button, None))

    def choose(self) -> None:
        """Select a file."""
        pattern = " ".join(f"*{extension}" for extension in sorted(SUPPORTED_EXTENSIONS))
        name, _ = QFileDialog.getOpenFileName(self, "Choose a recording", "", f"Media ({pattern})")
        if name:
            self.set_file(Path(name))

    def set_file(self, path: Path) -> None:
        """Use a chosen file."""
        self.path = path
        self.file.setText(path.name)
        self.import_button.setEnabled(True)
        if not self.title.text():
            self.title.setText(path.stem)

    def _clear(self) -> None:
        self.path = None
        self.file.setText("No file selected")
        self.import_button.setEnabled(False)


class AudioPage(Page):
    """DSP options, comparison graphs and transcription."""

    def __init__(self, context: AppContext) -> None:
        super().__init__(context, "Audio preprocessing", "Filtering does not always improve "
                         "accuracy. Compare the original and processed audio.")
        self.meeting_label = label("", "heading")
        self.body.addWidget(self.meeting_label)
        frame, layout = card()
        self.highpass = QCheckBox("High-pass filter")
        self.highpass.setChecked(True)
        self.cutoff = QDoubleSpinBox(minimum=20, maximum=1000, value=80, suffix=" Hz")
        self.noise = QCheckBox("Noise reduction")
        self.normalize = QCheckBox("Normalize volume")
        self.normalize.setChecked(True)
        self.dsp_button = button("Process audio", self.process)
        self.play_original = button("Play original", lambda: self.play(False))
        self.play_processed = button("Play processed", lambda: self.play(True))
        layout.addLayout(row(self.highpass, self.cutoff, self.noise, self.normalize, None))
        layout.addLayout(row(self.dsp_button, self.play_original, self.play_processed,
                             button("Stop", stop_playback), None))
        self.source, self.model, self.language = QComboBox(), QComboBox(), QComboBox()
        self.model.addItems(["base", "small", "medium"])
        self.model.setCurrentText(str(context.preferences.value("whisper_model", "small")))
        for text, code in (("Detect language", None), ("Urdu", "ur"), ("English", "en")):
            self.language.addItem(text, code)
        self.transcribe_button = button("Transcribe", self.transcribe)
        layout.addLayout(row(label("Transcribe", wrap=False), self.source,
                             label("Whisper", wrap=False), self.model, self.language,
                             self.transcribe_button, None))
        self.body.addWidget(frame)
        self.details = label("", "muted")
        self.body.addWidget(self.details)
        self.graphs = QVBoxLayout()
        holder = QWidget()
        holder.setLayout(self.graphs)
        area = QScrollArea(widgetResizable=True)
        area.setWidget(holder)
        self.body.addWidget(area, 1)
        context.meeting_changed.connect(self.refresh)
        context.busy_changed.connect(self._enable)

    def refresh(self) -> None:
        """Show the current meeting's audio and graphs."""
        meeting = self.context.meeting
        self.meeting_label.setText(meeting.title if meeting else "Open or record a meeting first.")
        self.details.clear()
        self.source.clear()
        self.source.addItem("Original audio", False)
        if meeting and self.context.service.audio_path(meeting, True):
            self.source.addItem("Processed audio", True)
        while item := self.graphs.takeAt(0):
            item.widget().deleteLater()
        for name in meeting.graphs if meeting else []:
            pixmap = QPixmap(str(self.context.service.store.folder(meeting.id) / name))
            if not pixmap.isNull():
                image = label()
                image.setPixmap(pixmap.scaledToWidth(820, Qt.SmoothTransformation))
                self.graphs.addWidget(image)
        self._enable()

    def _enable(self) -> None:
        meeting = self.context.meeting
        has_audio = bool(meeting and self.context.service.audio_path(meeting))
        ready = has_audio and not self.context.busy
        self.dsp_button.setEnabled(ready)
        self.transcribe_button.setEnabled(ready)
        self.play_original.setEnabled(has_audio)
        self.play_processed.setEnabled(self.source.count() > 1)

    def play(self, processed: bool) -> None:
        """Play either version."""
        meeting = self.context.meeting
        path = self.context.service.audio_path(meeting, processed) if meeting else None
        if path:
            self.context.attempt(lambda: play(path))

    def process(self) -> None:
        """Run the DSP chain."""
        meeting = self.context.meeting
        config = PreprocessingConfig(
            highpass=self.highpass.isChecked(), cutoff_hz=self.cutoff.value(),
            noise_reduction=self.noise.isChecked(), normalize=self.normalize.isChecked())
        stop_playback()

        def done(result: tuple[Meeting, str]) -> None:
            self.context.save_meeting(result[0])
            self.details.setText(result[1])

        self.context.run("Processing audio",
                         lambda _: self.context.service.run_dsp(meeting, config), done)

    def transcribe(self) -> None:
        """Run Whisper in the background."""
        meeting = self.context.meeting
        if meeting.segments and not self.context.confirm(
            self, "Transcribe again",
            "Replace the transcript, your corrections and all versions of the minutes?"
        ):
            return
        options = (self.context.keywords, self.context.threshold,
                   bool(self.source.currentData()), self.model.currentText(),
                   self.language.currentData(), self.context.settings.whisper_device)

        def done(updated: Meeting) -> None:
            self.context.save_meeting(updated)
            self.context.notify("Transcription finished.")
            self.context.navigate.emit("transcript")

        self.context.run(
            "Transcribing",
            lambda report: self.context.service.transcribe(meeting, *options, report), done)
