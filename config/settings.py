"""Application settings loaded from environment variables and .env files."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values

# The packaged application keeps .env.local and private/ beside the .exe file.
PROJECT_ROOT: Path = (
    Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
PRIVATE_DIR: Path = PROJECT_ROOT / "private"
REPORTS_DIR: Path = PROJECT_ROOT / "reports"

VALID_WHISPER_DEVICES = ("cpu", "cuda")
DEFAULT_CLAUDE_MODEL = "claude-opus-5-6"


class SettingsError(ValueError):
    """Raised when a configuration value is present but invalid."""


@dataclass(frozen=True)
class Settings:
    """Immutable application configuration.

    Secrets use ``repr=False`` so they never appear in logs or tracebacks that
    print this object.
    """

    supabase_url: str = ""
    supabase_publishable_key: str = field(default="", repr=False)
    anthropic_api_key: str = field(default="", repr=False)
    claude_model: str = DEFAULT_CLAUDE_MODEL
    ollama_base_url: str = ""
    ollama_model: str = ""
    whisper_device: str = "cpu"

    @property
    def has_supabase(self) -> bool:
        """Return True when both Supabase values are set."""
        return bool(self.supabase_url and self.supabase_publishable_key)

    @property
    def has_claude(self) -> bool:
        """Return True when a Claude API key is set."""
        return bool(self.anthropic_api_key)

    @property
    def has_ollama(self) -> bool:
        """Return True when the Ollama URL and model are set."""
        return bool(self.ollama_base_url and self.ollama_model)


def read_environment(root: Path = PROJECT_ROOT) -> dict[str, str]:
    """Merge .env, .env.local and process variables, later sources winning."""
    merged: dict[str, str] = {}
    for name in (".env", ".env.local"):
        path = root / name
        if path.is_file():
            values = dotenv_values(path, encoding="utf-8-sig")
            merged.update({key: value for key, value in values.items() if value})
    merged.update({key: value for key, value in os.environ.items() if value})
    return merged


def load_settings(environment: Mapping[str, str] | None = None) -> Settings:
    """Build validated settings.

    Args:
        environment: Values to use instead of the real environment (for tests).

    Raises:
        SettingsError: If a supplied value is invalid.
    """
    source = read_environment() if environment is None else environment

    def get(key: str, default: str = "") -> str:
        return source.get(key, default).strip() or default

    device = get("WHISPER_DEVICE", "cpu").lower()
    if device not in VALID_WHISPER_DEVICES:
        raise SettingsError(f"WHISPER_DEVICE must be one of {VALID_WHISPER_DEVICES}.")
    url = get("SUPABASE_URL").rstrip("/")
    if url and not url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise SettingsError("SUPABASE_URL must start with https://")

    return Settings(
        supabase_url=url,
        supabase_publishable_key=get("SUPABASE_PUBLISHABLE_KEY"),
        anthropic_api_key=get("ANTHROPIC_API_KEY"),
        claude_model=get("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL),
        ollama_base_url=get("OLLAMA_BASE_URL"),
        ollama_model=get("OLLAMA_MODEL"),
        whisper_device=device,
    )
