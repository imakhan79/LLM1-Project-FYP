"""Tests for conversion, transcript files and database safety rules."""

import base64
import json
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
import soundfile

from audio.converter import ConversionError, convert_to_wav
from config.settings import load_settings
from database.meetings import MeetingRepository
from database.supabase_client import DatabaseError, create_supabase
from speech.timestamps import (
    Segment, TranscriptError, format_timestamp, load_transcript, save_transcript,
)
from speech.transcriber import Transcriber, TranscriptionError

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg missing")


@needs_ffmpeg
def test_conversion_to_16k_mono_keeps_duration_and_source(tmp_path: Path) -> None:
    source = tmp_path / "in put.flac"
    time = np.arange(44_100 * 2) / 44_100
    tone = 0.2 * np.sin(2 * np.pi * 440 * time)
    soundfile.write(source, np.column_stack([tone, tone]), 44_100)
    before = source.read_bytes()
    info = soundfile.info(convert_to_wav(source, tmp_path / "out.wav"))
    assert (info.samplerate, info.channels, info.subtype) == (16_000, 1, "PCM_16")
    assert info.duration == pytest.approx(2.0, abs=0.01)
    assert source.read_bytes() == before
    with pytest.raises(ConversionError, match="overwrite"):
        convert_to_wav(source, tmp_path / "out.wav")


@needs_ffmpeg
def test_corrupt_media_is_reported(tmp_path: Path) -> None:
    source = tmp_path / "bad.mp3"
    source.write_bytes(b"not audio")
    with pytest.raises(ConversionError):
        convert_to_wav(source, tmp_path / "out.wav")
    assert not (tmp_path / "out.wav").exists()


def test_unsupported_type(tmp_path: Path) -> None:
    with pytest.raises(ConversionError, match="Unsupported"):
        convert_to_wav(tmp_path / "notes.txt", tmp_path / "out.wav")


def test_transcript_round_trip_keeps_urdu(tmp_path: Path) -> None:
    segments = [Segment(1, 0.0, 5.5, "احمد PCB ki testing")]
    path = tmp_path / "t.json"
    save_transcript(segments, path)
    assert load_transcript(path) == segments
    assert "احمد" in path.read_text(encoding="utf-8")


def test_bad_transcripts_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "t.json"
    path.write_text('{"segments": [{"id": 1}]}', encoding="utf-8")
    with pytest.raises(TranscriptError):
        load_transcript(path)
    with pytest.raises(TranscriptError):
        Segment(1, 5.0, 2.0, "x")


def test_timestamp_format() -> None:
    assert format_timestamp(65) == "01:05"
    assert format_timestamp(3661) == "1:01:01"


def test_service_role_key_is_refused() -> None:
    payload = base64.urlsafe_b64encode(json.dumps({"role": "service_role"}).encode()).decode()
    for key in (f"a.{payload.rstrip('=')}.b", "sb_secret_x"):
        settings = load_settings(
            {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_PUBLISHABLE_KEY": key}
        )
        with pytest.raises(DatabaseError, match="never"):
            create_supabase(settings)


def test_delete_needs_confirmation() -> None:
    client = MagicMock()
    with pytest.raises(ValueError):
        MeetingRepository(client).delete("id", confirmed=False)
    client.table.assert_not_called()


def test_transcriber_rejects_unconverted_audio(tmp_path: Path) -> None:
    path = tmp_path / "stereo.wav"
    soundfile.write(path, np.zeros((100, 2)), 44_100)
    with pytest.raises(TranscriptionError, match="16 kHz"):
        Transcriber().transcribe(path)
