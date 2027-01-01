"""Tests for configuration loading and secret handling."""

from pathlib import Path

import pytest

from config.settings import SettingsError, load_settings, read_environment


def test_empty_environment_uses_safe_defaults() -> None:
    settings = load_settings({})
    assert settings.whisper_device == "cpu"
    assert not settings.has_supabase
    assert not settings.has_claude
    assert not settings.has_ollama


def test_secrets_are_hidden_from_repr() -> None:
    settings = load_settings(
        {"ANTHROPIC_API_KEY": "secret-a", "SUPABASE_PUBLISHABLE_KEY": "secret-b"}
    )
    assert "secret-a" not in repr(settings)
    assert "secret-b" not in repr(settings)


@pytest.mark.parametrize(
    "environment", [{"WHISPER_DEVICE": "tpu"}, {"SUPABASE_URL": "example.com"}]
)
def test_invalid_values_are_rejected(environment: dict[str, str]) -> None:
    with pytest.raises(SettingsError):
        load_settings(environment)


def test_env_local_overrides_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    (tmp_path / ".env").write_text("CLAUDE_MODEL=first\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("CLAUDE_MODEL=second\n", encoding="utf-8")
    assert read_environment(tmp_path)["CLAUDE_MODEL"] == "second"
