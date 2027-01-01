"""Microphone recording with pause and resume, and timed playback."""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import numpy as np
import sounddevice
import soundfile

from audio.converter import SAMPLE_RATE


class RecordingError(RuntimeError):
    """Raised when the microphone or output file cannot be used."""


class RecorderState(Enum):
    """Recorder lifecycle."""

    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"


@dataclass(frozen=True)
class Microphone:
    """An input device."""

    index: int
    name: str
    default_rate: int


def list_microphones() -> list[Microphone]:
    """Return devices that can record."""
    try:
        devices = sounddevice.query_devices()
    except sounddevice.PortAudioError as error:
        raise RecordingError(f"Cannot list microphones: {error}") from error
    return [
        Microphone(d["index"], d["name"], int(d["default_samplerate"]))
        for d in devices if d["max_input_channels"] > 0
    ]


def default_microphone_name() -> str:
    """Return the name of the Windows default input, or an empty string."""
    try:
        return str(sounddevice.query_devices(kind="input")["name"])
    except (sounddevice.PortAudioError, ValueError):
        return ""


class Recorder:
    """Record mono 16-bit WAV.

    Uses 16 kHz when the device supports it. Otherwise it records at the device's
    own rate, and audio.converter resamples a copy for processing.
    """

    WAVEFORM_SECONDS = 2

    def __init__(self) -> None:
        self.state = RecorderState.IDLE
        self.sample_rate = SAMPLE_RATE
        self.overflowed = False
        self._level = 0.0
        self._loudest = 0.0
        self._frames = 0
        self._waveform = np.zeros(0, dtype=np.float32)
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue()
        self._stream = None
        self._writer: threading.Thread | None = None
        self._write_error: Exception | None = None
        self._path: Path | None = None

    @property
    def duration(self) -> float:
        """Recorded seconds, excluding pauses."""
        return self._frames / self.sample_rate

    @property
    def level_dbfs(self) -> float:
        """RMS level of the latest block. Silence is -120."""
        return max(-120.0, 20 * float(np.log10(self._level + 1e-9)))

    @property
    def nearly_silent(self) -> bool:
        """Return True if no block was louder than -50 dBFS, far below normal speech."""
        return self._loudest < 10 ** (-50 / 20)

    @property
    def waveform(self) -> np.ndarray:
        """The most recent samples, for a live display."""
        return self._waveform

    def start(self, path: Path, device: int | None = None) -> None:
        """Start recording to a new file."""
        if self.state is not RecorderState.IDLE:
            raise RecordingError("A recording is already running.")
        try:
            self.sample_rate = self._supported_rate(device)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Mode "x" fails if the file exists, so nothing is overwritten.
            file = soundfile.SoundFile(
                path, mode="x", samplerate=self.sample_rate, channels=1,
                subtype="PCM_16", format="WAV",
            )
        except FileExistsError as error:
            raise RecordingError(f"Will not overwrite existing file: {path}") from error
        except (sounddevice.PortAudioError, ValueError, RuntimeError, OSError) as error:
            raise RecordingError(f"Cannot start recording: {error}") from error

        self._path, self._frames, self._level = path, 0, 0.0
        self._loudest = 0.0
        self._waveform = np.zeros(0, dtype=np.float32)
        self._write_error, self.overflowed = None, False
        self._queue = queue.Queue()
        self._writer = threading.Thread(target=self._write, args=(file,), daemon=True)
        self._writer.start()
        self.state = RecorderState.RECORDING
        try:
            self._stream = sounddevice.InputStream(
                samplerate=self.sample_rate, device=device, channels=1,
                dtype="float32", callback=self._on_audio,
            )
            self._stream.start()
        except sounddevice.PortAudioError as error:
            self._finish()
            path.unlink(missing_ok=True)
            raise RecordingError(f"Cannot open the microphone: {error}") from error

    def pause(self) -> None:
        """Stop storing audio until resume is called."""
        if self.state is not RecorderState.RECORDING:
            raise RecordingError("There is no active recording to pause.")
        self.state = RecorderState.PAUSED

    def resume(self) -> None:
        """Continue a paused recording."""
        if self.state is not RecorderState.PAUSED:
            raise RecordingError("The recording is not paused.")
        self.state = RecorderState.RECORDING

    def stop(self) -> Path:
        """Finish writing and return the WAV path."""
        if self.state is RecorderState.IDLE or self._path is None:
            raise RecordingError("There is no recording to stop.")
        self._finish()
        if self._write_error:
            raise RecordingError(f"The recording was not fully saved: {self._write_error}")
        return self._path

    def _finish(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        self._queue.put(None)
        if self._writer is not None:
            self._writer.join()
        self.state = RecorderState.IDLE

    @staticmethod
    def _supported_rate(device: int | None) -> int:
        try:
            sounddevice.check_input_settings(device=device, channels=1, samplerate=SAMPLE_RATE)
            return SAMPLE_RATE
        except sounddevice.PortAudioError:
            return int(sounddevice.query_devices(device, "input")["default_samplerate"])

    def _on_audio(self, data: np.ndarray, frames: int, time, status) -> None:
        # Runs on the audio thread, so it must not do slow work such as disk access.
        if status.input_overflow:
            self.overflowed = True
        samples = data[:, 0].copy()
        self._level = float(np.sqrt(np.mean(samples**2)))
        self._loudest = max(self._loudest, self._level)
        keep = self.WAVEFORM_SECONDS * self.sample_rate
        self._waveform = np.concatenate((self._waveform, samples))[-keep:]
        if self.state is RecorderState.RECORDING:
            self._frames += frames
            self._queue.put(samples)

    def _write(self, file: soundfile.SoundFile) -> None:
        with file:
            while (block := self._queue.get()) is not None:
                if self._write_error is None:
                    try:
                        file.write(block)
                    except (RuntimeError, OSError) as error:
                        self._write_error = error


def play(path: Path, start: float = 0.0, end: float | None = None) -> None:
    """Play part of a recording in the background, for evidence playback."""
    try:
        with soundfile.SoundFile(path) as file:
            rate = file.samplerate
            first = min(max(0, int(start * rate)), file.frames)
            last = file.frames if end is None else min(int(end * rate), file.frames)
            file.seek(first)
            samples = file.read(max(0, last - first), dtype="float32")
        sounddevice.play(samples, rate)
    except (sounddevice.PortAudioError, RuntimeError, OSError) as error:
        raise RecordingError(f"Cannot play audio: {error}") from error


def stop_playback() -> None:
    """Stop any playback."""
    sounddevice.stop()
