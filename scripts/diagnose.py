"""Check that this computer is ready to run MeetMind AI.

Run from the project root with: python -m scripts.diagnose
The script never prints secret values.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Callable

# Distribution name -> import name.
DEPENDENCIES: dict[str, str] = {
    "PySide6": "PySide6.QtWidgets",
    "sounddevice": "sounddevice",
    "soundfile": "soundfile",
    "numpy": "numpy",
    "scipy": "scipy.signal",
    "matplotlib": "matplotlib",
    "faster-whisper": "faster_whisper",
    "anthropic": "anthropic",
    "ollama": "ollama",
    "pydantic": "pydantic",
    "rapidfuzz": "rapidfuzz",
    "supabase": "supabase",
    "python-dotenv": "dotenv",
    "reportlab": "reportlab",
    "jiwer": "jiwer",
    "pytest": "pytest",
}

# Tests and research commands run from the source code, so the .exe leaves these out.
SOURCE_ONLY = {"pytest", "jiwer"}


class Status(Enum):
    """Outcome of one diagnostic check."""

    OK = "OK"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True)
class CheckResult:
    """A named check with its outcome and a human-readable detail."""

    name: str
    status: Status
    detail: str


def check_python() -> list[CheckResult]:
    """Require Python 3.11, the version the project is pinned to."""
    version = ".".join(map(str, sys.version_info[:3]))
    status = Status.OK if sys.version_info[:2] == (3, 11) else Status.FAIL
    if getattr(sys, "frozen", False):
        return [CheckResult("Python", status, f"{version} (packaged)")]
    in_venv = sys.prefix != sys.base_prefix
    return [
        CheckResult("Python", status, f"{version} (3.11 required)"),
        CheckResult(
            "Virtual environment",
            Status.OK if in_venv else Status.WARN,
            "active" if in_venv else "run: source .venv/Scripts/activate",
        ),
    ]


def check_dependencies() -> list[CheckResult]:
    """Import every dependency, which also catches broken native libraries."""
    results = []
    for distribution, module in DEPENDENCIES.items():
        if distribution in SOURCE_ONLY and getattr(sys, "frozen", False):
            continue
        try:
            importlib.import_module(module)
            detail = importlib.metadata.version(distribution)
            results.append(CheckResult(distribution, Status.OK, detail))
        except Exception as error:  # Native libraries can raise many types.
            detail = f"{type(error).__name__}: {error}"
            results.append(CheckResult(distribution, Status.FAIL, detail))
    return results


def check_ffmpeg() -> list[CheckResult]:
    """Run FFmpeg rather than only looking for it on PATH."""
    path = shutil.which("ffmpeg")
    if path is None:
        return [CheckResult("FFmpeg", Status.FAIL, "not on PATH; restart the terminal")]
    try:
        output = subprocess.run(
            [path, "-version"], capture_output=True, text=True, timeout=20, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        return [CheckResult("FFmpeg", Status.FAIL, str(error))]
    return [CheckResult("FFmpeg", Status.OK, output.splitlines()[0][:60])]


def check_microphone() -> list[CheckResult]:
    """List input devices without recording anything."""
    import sounddevice

    from audio.recorder import default_microphone_name

    inputs = [d for d in sounddevice.query_devices() if d["max_input_channels"] > 0]
    if not inputs:
        return [CheckResult("Microphone", Status.WARN, "no input device found")]
    default = default_microphone_name()
    if not default or "stereo mix" in default.casefold():
        detail = f"the Windows default is '{default or 'not set'}'; choose a microphone to record"
        return [CheckResult("Microphone", Status.WARN, detail)]
    return [CheckResult("Microphone", Status.OK, f"{default} (default)")]


def check_whisper() -> list[CheckResult]:
    """Report CPU int8 support and whether the small model is downloaded."""
    import ctranslate2
    from faster_whisper.utils import download_model

    int8 = "int8" in ctranslate2.get_supported_compute_types("cpu")
    results = [
        CheckResult(
            "Whisper CPU int8",
            Status.OK if int8 else Status.FAIL,
            "supported" if int8 else "not supported",
        )
    ]
    try:
        download_model("small", local_files_only=True)
        results.append(CheckResult("Whisper small model", Status.OK, "downloaded"))
    except Exception:  # The hub library raises several types when absent.
        detail = "not downloaded yet; the first transcription downloads it"
        results.append(CheckResult("Whisper small model", Status.WARN, detail))
    return results


def check_configuration() -> list[CheckResult]:
    """Check Supabase with a live request and report AI provider settings."""
    from config.settings import load_settings

    settings = load_settings()
    results = []
    if settings.has_supabase:
        request = urllib.request.Request(
            f"{settings.supabase_url}/auth/v1/settings",
            headers={"apikey": settings.supabase_publishable_key},
        )
        try:
            with urllib.request.urlopen(request, timeout=15):
                detail = "auth service accepted the key"
                results.append(CheckResult("Supabase", Status.OK, detail))
        except urllib.error.HTTPError as error:
            results.append(CheckResult("Supabase", Status.FAIL, f"HTTP {error.code}"))
        except OSError as error:
            detail = f"not reachable: {error}"
            results.append(CheckResult("Supabase", Status.FAIL, detail))
    else:
        results.append(CheckResult("Supabase", Status.WARN, "not configured"))

    for name, ready in (("Claude API", settings.has_claude), ("Ollama", settings.has_ollama)):
        detail = "configured (not contacted)" if ready else "not configured (optional)"
        results.append(CheckResult(name, Status.OK if ready else Status.WARN, detail))
    return results


def run_check(check: Callable[[], list[CheckResult]]) -> list[CheckResult]:
    """Run one check, turning an unexpected crash into a FAIL result."""
    try:
        return check()
    except Exception as error:
        name = check.__name__.removeprefix("check_").capitalize()
        return [CheckResult(name, Status.FAIL, f"{type(error).__name__}: {error}")]


def collect_results() -> list[CheckResult]:
    """Run every check."""
    checks = (
        check_python,
        check_dependencies,
        check_ffmpeg,
        check_microphone,
        check_whisper,
        check_configuration,
    )
    return [result for check in checks for result in run_check(check)]


def main() -> int:
    """Print all results and return 1 if any required check failed."""
    results = collect_results()
    for result in results:
        print(f"[{result.status.value:4}] {result.name:22} {result.detail}")
    failures = sum(result.status is Status.FAIL for result in results)
    warnings = sum(result.status is Status.WARN for result in results)
    print(f"\n{failures} failed, {warnings} warnings, {len(results)} checks")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
