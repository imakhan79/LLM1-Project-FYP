"""Vercel function that writes AI minutes for the browser version.

The Anthropic key stays on the server. Every request needs the access code, so
visitors cannot spend the owner's API credits. Transcripts are not stored here.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote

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
MAX_TRANSCRIPT_CHARS = 60_000
MIN_CODE_LENGTH = 12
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


def setup_problems() -> list[str]:
    """Say what the owner still has to set, without revealing any value."""
    problems = []
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        problems.append("ANTHROPIC_API_KEY is empty")
    code = os.environ.get("MEETMIND_ACCESS_CODE", "").strip()
    if not code:
        problems.append("MEETMIND_ACCESS_CODE is empty")
    elif len(code) < MIN_CODE_LENGTH:
        problems.append(f"MEETMIND_ACCESS_CODE needs at least {MIN_CODE_LENGTH} characters")
    return problems


def is_ready() -> bool:
    """True when the owner has set both the API key and a long enough code."""
    return not setup_problems()


def code_is_correct(code: str) -> bool:
    """Compare the access code without leaking its content through timing."""
    expected = os.environ.get("MEETMIND_ACCESS_CODE", "").strip()
    return is_ready() and hmac.compare_digest(code.strip().encode(), expected.encode())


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
        problems = setup_problems()
        self._reply(200, {"ready": not problems, "problems": problems})

    def do_POST(self) -> None:  # noqa: N802
        """Check the size, the code and the data, then call Claude."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._reply(411, {"error": "The request has no length."})
        if not 0 < length <= MAX_BODY_BYTES:
            return self._reply(413, {"error": "This meeting is too long for the online version."})
        body = self.rfile.read(length)  # Read first, or a refusal can reset the connection.
        if not is_ready():
            return self._reply(503, {"error": "AI minutes are not set up on this website yet."})
        if not code_is_correct(unquote(self.headers.get("X-Access-Code", ""))):
            return self._reply(401, {"error": "The access code is wrong."})
        try:
            request = MinutesRequest.model_validate_json(body)
            if sum(len(line.text) for line in request.lines) > MAX_TRANSCRIPT_CHARS:
                return self._reply(
                    413, {"error": "This meeting is too long for the online version."})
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
