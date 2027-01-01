"""Speech recognition with Faster-Whisper."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import soundfile

from audio.converter import SAMPLE_RATE
from speech.timestamps import Segment

ProgressCallback = Callable[[float], None]


class TranscriptionError(RuntimeError):
    """Raised when the model cannot be loaded or the audio cannot be read."""


def _read_audio(path: Path) -> np.ndarray:
    """Read samples directly, so decoding does not depend on the PyAV version."""
    try:
        samples, rate = soundfile.read(path, dtype="float32")
    except (RuntimeError, OSError) as error:
        raise TranscriptionError(f"Cannot read audio: {error}") from error
    if rate != SAMPLE_RATE or samples.ndim != 1:
        raise TranscriptionError("Audio must be 16 kHz mono. Convert it first.")
    return samples


class Transcriber:
    """Lazily loaded multilingual Whisper model."""

    def __init__(self, model_size: str = "small", device: str = "cpu") -> None:
        self.model_size = model_size
        self.device = device
        self._model = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            compute_type = "int8" if self.device == "cpu" else "float16"
            try:
                self._model = WhisperModel(
                    self.model_size, device=self.device, compute_type=compute_type
                )
            except (RuntimeError, ValueError, OSError) as error:
                raise TranscriptionError(f"Cannot load Whisper: {error}") from error
        return self._model

    def transcribe(
        self,
        audio_path: Path,
        language: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> list[Segment]:
        """Transcribe a file without translating it.

        Args:
            audio_path: 16 kHz mono WAV made by audio.converter.convert_to_wav.
            language: "ur", "en", or None for automatic detection.
            on_progress: Receives a fraction from 0.0 to 1.0.
        """
        if not audio_path.is_file():
            raise TranscriptionError(f"Audio file not found: {audio_path}")
        audio = _read_audio(audio_path)
        model = self._load()
        segments: list[Segment] = []
        try:
            # Whisper yields lazily, so decoding happens inside this loop. VAD
            # timestamps are mapped back to the original timeline by the library.
            stream, info = model.transcribe(
                audio, language=language, task="transcribe", vad_filter=True
            )
            for item in stream:
                text = item.text.strip()
                if text:
                    start = max(0.0, item.start)
                    segments.append(
                        Segment(
                            len(segments) + 1,
                            round(start, 3),
                            round(max(start, item.end), 3),
                            text,
                        )
                    )
                if on_progress and info.duration:
                    on_progress(min(1.0, item.end / info.duration))
        except (RuntimeError, ValueError, OSError) as error:
            raise TranscriptionError(f"Transcription failed: {error}") from error
        return segments
