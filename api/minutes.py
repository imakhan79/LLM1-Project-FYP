"""Vercel function that writes AI minutes for the browser version.

The Anthropic key stays on the server. Anyone can ask for a draft, which spends
the owner's API credits, so size and rate limits apply. Transcripts are not stored.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import BaseModel, Field, ValidationError  # noqa: E402

from ai.providers import ClaudeProvider, ProviderError, SummaryProvider  # noqa: E402
from ai.schemas import UNSPECIFIED, MeetingSummary  # noqa: E402
from ai.summarizer import ConsentRequiredError, Summarizer  # noqa: E402
from ai.verifier import EvidenceVerifier  # noqa: E402
from config.settings import DEFAULT_CLAUDE_MODEL  # noqa: E402
from dictionary.matcher import DictionaryError, KeywordMatcher, parse_dictionary  # noqa: E402
from speech.timestamps import Segment, TranscriptError, validate_segments  # noqa: E402

MAX_BODY_BYTES = 400_000
MAX_TRANSCRIPT_CHARS = 40_000
TIMEOUT_SECONDS = 240.0  # Below the 300 second limit in vercel.json.


class Line(BaseModel):
    """One transcript line from the browser."""

    start: float = Field(ge=0, allow_inf_nan=False)
    text: str = Field(min_length=1, max_length=5000)


class Word(BaseModel):
    """One keyword from the browser's list."""

    name: str = Field(min_length=1, max_length=80)
    aliases: list[str] = Field(default=[], max_length=30)
    category: str


class MinutesRequest(BaseModel):
    """Body of a request for minutes."""

    lines: list[Line] = Field(min_length=1, max_length=3000)
    keywords: list[Word] = Field(default=[], max_length=300)
    consent: bool = False


def is_ready() -> bool:
    """True when the owner has set the API key."""
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


class RateLimiter:
    """Limit drafts per visitor and in total for the last hour.

    The counts live in the memory of one server instance, so they slow down
    misuse but are not a hard limit. The spend limit in the Claude Console is.
    """

    def __init__(self, per_visitor: int = 5, total: int = 30, window: float = 3600.0) -> None:
        self.per_visitor, self.total, self.window = per_visitor, total, window
        self._calls: list[tuple[float, str]] = []
        self._lock = threading.Lock()

    def allow(self, visitor: str) -> bool:
        """Count one draft, or return False when a limit is reached."""
        now = time.monotonic()
        with self._lock:
            self._calls = [call for call in self._calls if now - call[0] < self.window]
            mine = sum(1 for _, name in self._calls if name == visitor)
            if mine >= self.per_visitor or len(self._calls) >= self.total:
                return False
            self._calls.append((now, visitor))
            return True


limiter = RateLimiter()


def create_claude() -> SummaryProvider:
    """Create the Claude provider from the server's environment variables."""
    return ClaudeProvider(
        os.environ["ANTHROPIC_API_KEY"].strip(),
        os.environ.get("CLAUDE_MODEL", "").strip() or DEFAULT_CLAUDE_MODEL,
        timeout=TIMEOUT_SECONDS, max_retries=0,
    )


def write_minutes(request: MinutesRequest, provider: SummaryProvider) -> dict[str, object]:
    """Generate minutes and check them with the same rules as the desktop app."""
    starts = [line.start for line in request.lines]
    segments = [
        Segment(i, line.start, max(line.start, following), line.text)
        for i, (line, following) in enumerate(zip(request.lines, [*starts[1:], starts[-1]]), 1)
    ]
    validate_segments(segments)
    keywords = parse_dictionary({
        word.name: {"canonical": word.name, "aliases": word.aliases, "category": word.category}
        for word in request.keywords
    })
    matches = KeywordMatcher(keywords).match(segments)
    minutes = Summarizer(provider, max_chars=MAX_TRANSCRIPT_CHARS).summarize(
        segments, matches, cloud_consent=request.consent)
    report = EvidenceVerifier(segments, keywords).verify(minutes)
    return {"model": provider.model, "items": _items(minutes, report.claims),
            "omissions": report.omissions}


def _items(minutes: MeetingSummary, claims: list) -> list[dict[str, object]]:
    kinds = {"summary": "Summary", "discussion": "Discussion", "decision": "Decision",
             "action": "Task", "condition": "Condition", "suggestion": "Suggestion"}
    actions = iter(minutes.actions)
    items: list[dict[str, object]] = []
    for claim in claims:
        text = claim.text.strip()
        if claim.claim_type == "action":
            action = next(actions)
            text = f"{text.rstrip('.')}. Owner: {action.owner or UNSPECIFIED}. " \
                   f"Deadline: {action.deadline or UNSPECIFIED}."
        if text:
            items.append({"kind": kinds[claim.claim_type], "text": text,
                          "evidence": claim.evidence, "warnings": claim.warnings})
    items += [{"kind": "Question", "text": question, "evidence": [], "warnings": []}
              for question in minutes.open_questions if question.strip()]
    return items


class handler(BaseHTTPRequestHandler):  # noqa: N801 - Vercel requires this name.
    """GET tells whether AI minutes are set up. POST writes minutes."""

    def do_GET(self) -> None:  # noqa: N802
        """Report readiness without revealing any configuration value."""
        self._reply(200, {"ready": is_ready()})

    def do_POST(self) -> None:  # noqa: N802
        """Check the size, the origin, the data and the limits, then call Claude."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._reply(411, {"error": "The request has no length."})
        if not 0 < length <= MAX_BODY_BYTES:
            return self._reply(413, {"error": "This meeting is too long for the online version."})
        body = self.rfile.read(length)  # Read first, or a refusal can reset the connection.
        if not is_ready():
            return self._reply(503, {"error": "AI minutes are not set up on this website yet."})
        if self.headers.get("Sec-Fetch-Site") != "same-origin":  # Set by browsers only.
            return self._reply(403, {"error": "Use the MeetMind AI website to write minutes."})
        try:
            request = MinutesRequest.model_validate_json(body)
            if sum(len(line.text) for line in request.lines) > MAX_TRANSCRIPT_CHARS:
                return self._reply(
                    413, {"error": "This meeting is too long for the online version."})
            if not request.consent:
                raise ConsentRequiredError
            if not limiter.allow(self.headers.get("X-Real-IP", "unknown")):
                return self._reply(
                    429, {"error": "Too many AI drafts in the last hour. Try again later."})
            self._reply(200, write_minutes(request, create_claude()))
        except ConsentRequiredError:
            self._reply(403, {"error": "Agree to send the text first."})
        except (ValidationError, TranscriptError, DictionaryError):
            self._reply(400, {"error": "The text or keyword list could not be read."})
        except ProviderError as error:
            self._reply(502, {"error": str(error)})

    def _reply(self, status: int, data: dict[str, object]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
