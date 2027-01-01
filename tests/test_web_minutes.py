"""Tests for the AI minutes function of the browser version. Claude is never called."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

import api.minutes as web
from ai.providers import ProviderError
from ai.schemas import ActionItem, Claim, MeetingSummary

SITE = "same-origin"
BODY = {
    "lines": [{"start": 0, "text": "Ahmed report approval ke baad bhejna."},
              {"start": 5, "text": "Design review Tuesday, nahi Thursday."}],
    "keywords": [{"name": "Ahmed", "aliases": ["احمد"], "category": "name"}],
    "consent": True,
}


class FakeClaude:
    """Cloud provider that records prompts and returns fixed minutes."""

    name, model, is_cloud = "claude", "fake", True

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str, system: str = "") -> MeetingSummary:
        self.prompts.append(prompt)
        return MeetingSummary(
            summary="Report and review.", summary_evidence=[1, 2], discussion_points=[],
            decisions=[Claim(text="The review is on Tuesday", evidence=[2])],
            actions=[ActionItem(task="Send the report", owner="Ahmed",
                                deadline="unspecified", evidence=[1])],
            conditions=[], suggestions=[], open_questions=["Who approves?"],
        )


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    fake = FakeClaude()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setattr(web, "limiter", web.RateLimiter())
    monkeypatch.setattr(web, "create_claude", lambda: fake)
    return fake


@pytest.fixture
def call():
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def send(method: str = "POST", body: object = BODY, site: str = SITE) -> tuple[int, dict]:
        connection = http.client.HTTPConnection(*server.server_address, timeout=10)
        data = json.dumps(body).encode() if method == "POST" else None
        connection.request(method, "/api/minutes", data, {"Sec-Fetch-Site": site})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    yield send
    server.shutdown()
    server.server_close()


def test_minutes_include_evidence_and_warnings(claude: FakeClaude, call) -> None:
    status, data = call()
    assert status == 200
    items = {item["kind"]: item for item in data["items"]}
    assert items["Task"]["text"] == "Send the report. Owner: Ahmed. Deadline: unspecified."
    assert items["Task"]["evidence"] == [1]
    assert "Deadline is missing." in items["Task"]["warnings"]
    assert items["Decision"]["warnings"] == ["Contradiction: Tuesday was corrected to Thursday."]
    assert items["Question"]["text"] == "Who approves?"
    assert data["omissions"] == ["Segment 1 states a condition that the minutes do not list."]
    assert json.loads(claude.prompts[0])["keyword_mentions"][0]["term"] == "Ahmed"


@pytest.mark.parametrize("body, site, expected", [
    (BODY, "cross-site", 403),
    (BODY, "", 403),
    ({**BODY, "consent": False}, SITE, 403),
    ({**BODY, "lines": []}, SITE, 400),
    ({**BODY, "lines": [{"start": 5, "text": "a"}, {"start": 1, "text": "b"}]}, SITE, 400),
    ({**BODY, "keywords": [{"name": "x", "category": "unknown"}]}, SITE, 400),
    ({**BODY, "lines": [{"start": 0, "text": "a" * 4000}] * 20}, SITE, 413),
    ("a" * (web.MAX_BODY_BYTES + 1), SITE, 413),
], ids=["other-site", "no-browser", "no-consent", "no-lines", "bad-order", "bad-category",
        "long-text", "large-body"])
def test_bad_requests_never_reach_claude(claude: FakeClaude, call, body, site, expected) -> None:
    try:
        status, _ = call(body=body, site=site)
        assert status == expected
    except ConnectionError:  # Windows can reset the connection when the body is refused unread.
        assert expected == 413
    assert claude.prompts == []


def test_missing_key_keeps_the_function_closed(claude: FakeClaude, call, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert call("GET") == (200, {"ready": False})
    assert call()[0] == 503
    assert claude.prompts == []


def test_visitor_limit_stops_extra_drafts(claude: FakeClaude, call, monkeypatch) -> None:
    monkeypatch.setattr(web, "limiter", web.RateLimiter(per_visitor=2))
    assert [call()[0] for _ in range(3)] == [200, 200, 429]
    assert len(claude.prompts) == 2


def test_total_limit_and_expiry() -> None:
    limits = web.RateLimiter(per_visitor=5, total=2)
    assert [limits.allow(name) for name in "abc"] == [True, True, False]
    limits.window = 0
    assert limits.allow("c")


def test_ready_and_provider_error(claude: FakeClaude, call, monkeypatch) -> None:
    assert call("GET") == (200, {"ready": True})

    def fail(*_args: object) -> None:
        raise ProviderError("Claude rate limit reached. Try again later.")

    monkeypatch.setattr(claude, "generate", fail)
    assert call() == (502, {"error": "Claude rate limit reached. Try again later."})


def test_function_versions_match_the_app() -> None:
    root = web.Path(web.__file__).parent.parent
    app = (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
    function = (root / "api" / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert all(line in app for line in function if "==" in line)
