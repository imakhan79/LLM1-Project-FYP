"""Tests for schemas, summarization, providers and evidence verification."""

import pytest
from pydantic import ValidationError

from ai.prompts import build_summary_prompt
from ai.providers import DEMO_SEGMENTS, DemoProvider, ProviderError, create_provider
from ai.schemas import ActionItem, Claim, MeetingSummary
from ai.summarizer import ConsentRequiredError, Summarizer, split_into_chunks
from ai.verifier import EvidenceVerifier, detect_cues
from config.settings import load_settings
from dictionary.matcher import load_dictionary
from speech.timestamps import Segment


def minutes(**changes) -> MeetingSummary:
    base = dict(summary="Discussed.", summary_evidence=[1], discussion_points=[], decisions=[],
                actions=[], conditions=[], suggestions=[], open_questions=[])
    return MeetingSummary(**{**base, **changes})


def review(text: str, **changes):
    verifier = EvidenceVerifier([Segment(1, 0, 5, text)], load_dictionary())
    return verifier.verify(minutes(**changes))


def action(task: str = "Test PCB", owner: str = "Ahmed", deadline: str = "Friday", evidence=(1,)):
    return ActionItem(task=task, owner=owner, deadline=deadline, evidence=list(evidence))


class RecordingProvider:
    """Test double that records prompts."""

    name, model = "fake", "fake"

    def __init__(self, is_cloud: bool = False) -> None:
        self.is_cloud, self.prompts = is_cloud, []

    def generate(self, prompt: str, system: str = "") -> MeetingSummary:
        self.prompts.append(prompt)
        return minutes()


@pytest.mark.parametrize("text", ["Tuesday, nahi Thursday.", "mangal, nahi jumerat", "منگل، نہیں جمعرات"])
def test_brief_correction(text: str) -> None:
    cues = detect_cues(text)
    assert cues.corrections == (("tuesday", "thursday"),)
    assert not cues.negation


def test_superseded_date_is_a_contradiction() -> None:
    text = "Design review Tuesday, nahi Thursday."
    wrong = review(text, decisions=[Claim(text="Review is on Tuesday", evidence=[1])])
    right = review(text, decisions=[Claim(text="Review is on Thursday", evidence=[1])])
    assert any("Contradiction" in w for w in wrong.claims[1].warnings)
    assert right.claims[1].warnings == []


def test_brief_negative_statement() -> None:
    text = "Report abhi send nahi karni."
    assert detect_cues(text).negation
    wrong = review(text, decisions=[Claim(text="Send the report", evidence=[1])])
    right = review(text, decisions=[Claim(text="Do not send the report yet", evidence=[1])])
    assert any("negative" in w for w in wrong.claims[1].warnings)
    assert right.claims[1].warnings == []


def test_brief_suggestion_is_not_a_decision() -> None:
    text = "We could order another board."
    report = review(text, decisions=[Claim(text="Order another board", evidence=[1])])
    assert any("suggestion" in w for w in report.claims[1].warnings)


def test_brief_condition_must_be_preserved() -> None:
    text = "Approval ke baad report send karna."
    assert review(text).omissions
    kept = [Claim(text="Send the report after approval", evidence=[1])]
    assert not review(text, conditions=kept).omissions


@pytest.mark.parametrize("evidence", [[], [99]])
def test_unsupported_claims_are_flagged(evidence: list[int]) -> None:
    report = review("PCB", decisions=[Claim(text="X", evidence=evidence)])
    assert not report.references_valid
    assert "Unsupported" in report.claims[1].warnings[0]


def test_owner_and_deadline_checks() -> None:
    text = "احمد PCB testing جمعہ tak"
    assert review(text, actions=[action()]).claims[1].warnings == []
    missing = review(text, actions=[action(owner="unspecified", deadline="unspecified")])
    assert missing.claims[1].warnings == ["Owner is missing.", "Deadline is missing."]
    invented = review(text, actions=[action(owner="Bilal", deadline="Monday")])
    assert len(invented.claims[1].warnings) == 2


def test_schema_rejects_bad_json() -> None:
    with pytest.raises(ValidationError):
        MeetingSummary.model_validate_json('{"summary": "x"}')


def test_cloud_provider_needs_consent_before_any_request() -> None:
    provider = RecordingProvider(is_cloud=True)
    with pytest.raises(ConsentRequiredError):
        Summarizer(provider).summarize(DEMO_SEGMENTS)
    assert provider.prompts == []


def test_long_meetings_overlap_and_reconcile() -> None:
    segments = [Segment(i, i, i + 1, "x" * 10) for i in range(1, 11)]
    chunks = split_into_chunks(segments, max_chars=40, overlap=1)
    assert [[s.id for s in c] for c in chunks] == [[1, 2, 3, 4], [4, 5, 6, 7], [7, 8, 9, 10]]
    provider = RecordingProvider()
    Summarizer(provider, max_chars=40, overlap=1).summarize(segments)
    assert len(provider.prompts) == 4
    assert "partial_minutes" in provider.prompts[-1]


def test_demo_refuses_real_transcripts() -> None:
    result = Summarizer(DemoProvider()).summarize(DEMO_SEGMENTS)
    report = EvidenceVerifier(DEMO_SEGMENTS, load_dictionary()).verify(result)
    assert report.references_valid and not report.omissions
    with pytest.raises(ProviderError):
        DemoProvider().generate(build_summary_prompt([Segment(1, 0, 1, "real")]))


def test_unconfigured_provider_explains_itself() -> None:
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        create_provider("claude", load_settings({}))
