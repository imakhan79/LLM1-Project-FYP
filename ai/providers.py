"""Interchangeable AI providers."""

from __future__ import annotations

from typing import Protocol

from pydantic import ValidationError

from ai.prompts import SYSTEM_PROMPT
from ai.schemas import ActionItem, Claim, MeetingSummary
from config.settings import Settings
from speech.timestamps import Segment


class ProviderError(RuntimeError):
    """Raised when a provider cannot return valid minutes."""


class SummaryProvider(Protocol):
    """Interface shared by all providers."""

    name: str
    model: str
    is_cloud: bool

    def generate(self, prompt: str, system: str = SYSTEM_PROMPT) -> MeetingSummary:
        """Return validated minutes for a serialized prompt."""
        ...


class ClaudeProvider:
    """Anthropic Claude API. Requires API credits."""

    name = "claude"
    is_cloud = True

    def __init__(self, api_key: str, model: str, timeout: float = 600.0,
                 max_retries: int = 2) -> None:
        import anthropic

        self.model = model
        self._client = anthropic.Anthropic(
            api_key=api_key, timeout=timeout, max_retries=max_retries)

    def generate(self, prompt: str, system: str = SYSTEM_PROMPT) -> MeetingSummary:
        """Request structured output and translate SDK errors."""
        import anthropic

        try:
            # Fallbacks let another Claude model answer if a safety classifier
            # declines a harmless meeting by mistake.
            response = self._client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "medium"},
                output_format=MeetingSummary,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except ValidationError as error:
            raise ProviderError("Claude returned incomplete minutes. Try again.") from error
        except anthropic.AuthenticationError as error:
            raise ProviderError("The Anthropic API key was rejected.") from error
        except anthropic.NotFoundError as error:
            raise ProviderError(f"Claude model not found: {self.model}") from error
        except anthropic.RateLimitError as error:
            raise ProviderError("Claude rate limit reached. Try again later.") from error
        except anthropic.APIStatusError as error:
            raise ProviderError(f"Claude API error: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise ProviderError("Cannot reach the Claude API. Check the internet.") from error
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ProviderError(f"Claude gave no usable output: {response.stop_reason}")
        return response.parsed_output


class OllamaProvider:
    """Local Ollama model. The transcript stays on the configured host."""

    name = "ollama"

    def __init__(self, base_url: str, model: str) -> None:
        from urllib.parse import urlparse

        import ollama

        self.model = model
        self.is_cloud = urlparse(base_url).hostname not in {"localhost", "127.0.0.1", "::1"}
        self._client = ollama.Client(host=base_url)

    def generate(self, prompt: str, system: str = SYSTEM_PROMPT) -> MeetingSummary:
        """Request output constrained to the JSON schema."""
        import ollama

        try:
            response = self._client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                format=MeetingSummary.model_json_schema(),
                options={"temperature": 0, "num_ctx": 16384},
            )
            return MeetingSummary.model_validate_json(response.message.content or "")
        except ValidationError as error:
            raise ProviderError("The local model returned invalid minutes.") from error
        except ollama.ResponseError as error:
            raise ProviderError(f"Ollama error: {error.error}") from error
        except (ConnectionError, OSError) as error:
            raise ProviderError("Cannot reach Ollama. Is it running?") from error


DEMO_SEGMENTS: tuple[Segment, ...] = (
    Segment(1, 0.0, 6.0, "Ahmed PCB ki testing Friday tak complete kar lena lekin "
                         "report client ko approval ke baad bhejni hai."),
    Segment(2, 6.0, 9.5, "Design review Tuesday, nahi Thursday."),
    Segment(3, 9.5, 12.0, "We could order another board."),
)


class DemoProvider:
    """Hand-written sample minutes for DEMO_SEGMENTS. No AI is involved."""

    name = "demo"
    model = "SAMPLE DATA"
    is_cloud = False

    def generate(self, prompt: str, system: str = SYSTEM_PROMPT) -> MeetingSummary:
        """Return the sample, refusing any transcript it was not written for."""
        from ai.prompts import _segment_data
        import json

        if json.loads(prompt).get("transcript") != _segment_data(DEMO_SEGMENTS):
            raise ProviderError("Demo mode only works with the built-in sample meeting.")
        return MeetingSummary(
            summary="PCB testing, report approval and the design review were discussed.",
            summary_evidence=[1, 2],
            discussion_points=[Claim(text="PCB testing schedule", evidence=[1])],
            decisions=[Claim(text="The design review is on Thursday", evidence=[2])],
            actions=[ActionItem(task="Complete PCB testing", owner="Ahmed",
                                deadline="Friday", evidence=[1])],
            conditions=[Claim(text="Send the report to the client only after approval",
                              evidence=[1])],
            suggestions=[Claim(text="Order another board", evidence=[3])],
            open_questions=["Who will approve the report?"],
        )


def create_provider(name: str, settings: Settings) -> SummaryProvider:
    """Create a provider, explaining what is missing if it is not configured."""
    if name == "demo":
        return DemoProvider()
    if name == "claude":
        if not settings.has_claude:
            raise ProviderError("Set ANTHROPIC_API_KEY in .env.local to use Claude.")
        return ClaudeProvider(settings.anthropic_api_key, settings.claude_model)
    if name == "ollama":
        if not settings.has_ollama:
            raise ProviderError("Set OLLAMA_BASE_URL and OLLAMA_MODEL in .env.local.")
        return OllamaProvider(settings.ollama_base_url, settings.ollama_model)
    raise ProviderError(f"Unknown AI provider: {name}")
