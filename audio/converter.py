"""Convert media files to 16 kHz mono PCM WAV using FFmpeg."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

SAMPLE_RATE = 16_000
SUPPORTED_EXTENSIONS = frozenset({".wav", ".mp3", ".m4a", ".mp4", ".flac", ".ogg"})


class ConversionError(RuntimeError):
    """Raised when a media file cannot be converted."""


def convert_to_wav(source: Path, destination: Path) -> Path:
    """Create a 16 kHz mono 16-bit WAV. The source file is never changed.

    Raises:
        ConversionError: For unsupported, missing or unreadable files, or when
            the destination already exists.
    """
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ConversionError(f"Unsupported file type: {source.suffix or 'none'}")
    if not source.is_file():
        raise ConversionError(f"File not found: {source}")
    if destination.exists():
        raise ConversionError(f"Will not overwrite existing file: {destination}")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise ConversionError("FFmpeg is not on PATH. See docs/INSTALLATION.md.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg, "-nostdin", "-v", "error", "-n", "-i", str(source),
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(destination),
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        destination.unlink(missing_ok=True)
        raise ConversionError(f"FFmpeg failed: {result.stderr.strip()[-400:]}")
    return destination
