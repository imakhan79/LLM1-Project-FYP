"""Tests for research code. All data here is artificial and only checks the arithmetic."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import soundfile

from ai.prompts import GENERAL_PROMPT
from ai.providers import DEMO_SEGMENTS, DemoProvider, ProviderError
from ai.schemas import ActionItem, Claim, MeetingSummary
from dictionary.matcher import load_dictionary
from research import experiments
from research.evaluation import (
    EvaluationError, load_dataset, read_csv, write_csv, write_template,
)
from research.experiments import METHODS, run_methods, run_whisper, score_methods
from research.metrics import (
    Ratio, combine, keyword_metrics, match_texts, precision_recall_f1, word_error_rate,
)
from speech.timestamps import Segment

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg missing")
KEYWORDS = load_dictionary()
TRANSCRIPT = " ".join(s.text for s in DEMO_SEGMENTS)


def test_word_error_rate() -> None:
    assert word_error_rate("a b c d", "A, x c").value == 0.5
    assert word_error_rate("پي سي", "پی سی").value == 0
    assert word_error_rate("a", "a b c").value == 2
    with pytest.raises(ValueError):
        word_error_rate("...", "a")


def test_precision_recall_and_micro_average() -> None:
    one = precision_recall_f1("x", 1, 2, 4)
    assert [r.value for r in one.values()] == [0.5, 0.25, pytest.approx(1 / 3)]
    total = combine([one, precision_recall_f1("x", 2, 2, 2)])
    assert total["x_precision"].value == 0.75
    assert Ratio().value is None
    assert precision_recall_f1("x", 0, 0, 0)["x_f1"].value is None


def test_keyword_sets() -> None:
    result = keyword_metrics(["Friday", "Approval"], {"friday", "Sara"})
    assert result["keyword_precision"].value == result["keyword_recall"].value == 0.5


def test_matching_is_one_to_one() -> None:
    assert match_texts(["test the pcb", "test pcb", "buy lunch"], ["test the pcb"]) == {0: 0}


def reference(**changes) -> dict:
    return {
        "meeting_id": "m1", "split": "development", "consent_confirmed": True,
        "cloud_processing_consent": False, "verified_by": "tester", "environment": "quiet",
        "microphone_distance_m": 0.5, "transcript": TRANSCRIPT, "keywords": ["Friday"],
        "decisions": ["The design review is on Thursday"],
        "actions": [{"task": "Complete PCB testing", "owner": "احمد", "deadline": "juma"}],
        "conditions": ["Send the report to the client only after approval"], **changes}


def add_meeting(dataset: Path, **changes) -> None:
    data = reference(**changes)
    folder = dataset / data["meeting_id"]
    folder.mkdir(parents=True)
    (folder / "reference.json").write_text(json.dumps(data), encoding="utf-8")
    rate = 16_000
    soundfile.write(folder / "a.wav", 0.1 * np.sin(np.arange(rate) / 9), rate)


def test_dataset_rules(tmp_path: Path) -> None:
    add_meeting(tmp_path)
    add_meeting(tmp_path, meeting_id="m2", split="held_out")
    assert [s.reference.meeting_id for s in load_dataset(tmp_path, "development")] == ["m1"]
    add_meeting(tmp_path, meeting_id="m3", consent_confirmed=False)
    with pytest.raises(EvaluationError, match="consent"):
        load_dataset(tmp_path, "development")


def test_blank_template_is_not_accepted(tmp_path: Path) -> None:
    write_template(tmp_path / "m1")
    with pytest.raises(EvaluationError, match="filled in"):
        load_dataset(tmp_path, "development")
    with pytest.raises(EvaluationError, match="exists"):
        write_template(tmp_path / "m1")


class FakeTranscriber:
    model_size, device = "fake", "cpu"

    def __init__(self, *_):
        pass

    def transcribe(self, *_):
        return list(DEMO_SEGMENTS)


class FakeProvider:
    """Returns fixed minutes and records each request."""

    name, model, is_cloud = "fake", "fake", False

    def __init__(self, fail_general: bool = False):
        self.calls, self.fail_general = [], fail_general

    def generate(self, prompt, system=""):
        self.calls.append((json.loads(prompt), system))
        if self.fail_general and system == GENERAL_PROMPT:
            raise ProviderError("down")
        return MeetingSummary(
            summary="Testing was discussed.", summary_evidence=[1], discussion_points=[],
            decisions=[Claim(text="The design review is on Thursday", evidence=[2]),
                       Claim(text="Lunch was ordered", evidence=[3])],
            actions=[ActionItem(task="Complete PCB testing", owner="Ahmed", deadline="Monday",
                                evidence=[1])],
            conditions=[], suggestions=[], open_questions=[])


def run_fake(tmp_path: Path, provider) -> Path:
    samples = load_dataset(tmp_path / "data", "development")
    return run_methods(samples, provider, FakeTranscriber(), KEYWORDS, 86.0, None,
                       tmp_path / "out", say=lambda _: None)


@needs_ffmpeg
def test_methods_receive_only_their_own_inputs(tmp_path: Path) -> None:
    add_meeting(tmp_path / "data")
    provider = FakeProvider()
    run_fake(tmp_path, provider)
    drafts = [(data, system) for data, system in provider.calls if "draft_minutes" not in data]
    kinds = sorted(("keyword_mentions" in d, "keyword_context_segments" in d,
                    s == GENERAL_PROMPT) for d, s in drafts)
    assert kinds == sorted([(False, False, True), (False, False, False),
                            (True, False, False), (True, True, False)])
    assert len(provider.calls) == 5  # Method D also asks for one revision.
    transcripts = [d["transcript"] for d, _ in provider.calls]
    assert all(t == transcripts[0] for t in transcripts)


@needs_ffmpeg
def test_review_is_blind_and_scores_are_correct(tmp_path: Path) -> None:
    add_meeting(tmp_path / "data")
    folder = run_fake(tmp_path, FakeProvider())
    sheet = read_csv(folder / "review_sheet.csv")
    assert "method" not in sheet[0]
    assert all(row["human_supported"] == "" for row in sheet)

    score_methods(folder, KEYWORDS)
    first = read_csv(folder / "summary.csv")
    assert [row["method"] for row in first] == list(METHODS)
    assert float(first[0]["decision_precision"]) == 0.5
    assert float(first[0]["decision_recall"]) == 1
    assert float(first[0]["action_f1"]) == 1
    assert float(first[0]["owner_accuracy"]) == 1
    assert float(first[0]["deadline_accuracy"]) == 0
    assert float(first[0]["condition_preservation_rate"]) == 0
    assert first[0]["hallucination_rate"] == first[0]["human_correction_minutes"] == ""
    assert "Provisional" in (folder / "report.md").read_text(encoding="utf-8")

    for row in sheet:
        lunch = row["claim"] == "Lunch was ordered"
        row["human_supported"] = row["human_evidence_correct"] = "no" if lunch else "yes"
        row["human_match"] = row["suggested_match"]
    write_csv(folder / "review_sheet.csv", list(sheet[0]), [list(r.values()) for r in sheet])
    score_methods(folder, KEYWORDS)
    second = read_csv(folder / "summary.csv")[0]
    assert float(second["hallucination_rate"]) == 0.25
    assert float(second["evidence_accuracy"]) == 0.75
    assert "Provisional" not in (folder / "report.md").read_text(encoding="utf-8")

    sheet[0]["human_supported"] = "maybe"
    write_csv(folder / "review_sheet.csv", list(sheet[0]), [list(r.values()) for r in sheet])
    with pytest.raises(EvaluationError, match="yes, no"):
        score_methods(folder, KEYWORDS)


@needs_ffmpeg
def test_incomplete_meetings_are_excluded(tmp_path: Path) -> None:
    add_meeting(tmp_path / "data")
    folder = run_fake(tmp_path, FakeProvider(fail_general=True))
    with pytest.raises(EvaluationError, match="all four"):
        score_methods(folder, KEYWORDS)


def test_cloud_consent_and_demo_rules(tmp_path: Path) -> None:
    add_meeting(tmp_path / "data")
    provider = FakeProvider()
    provider.is_cloud = True
    with pytest.raises(EvaluationError, match="consent"):
        run_fake(tmp_path, provider)
    assert provider.calls == []
    with pytest.raises(EvaluationError, match="Demo"):
        run_fake(tmp_path, DemoProvider())


@needs_ffmpeg
def test_whisper_comparison(tmp_path: Path) -> None:
    add_meeting(tmp_path / "data")
    add_meeting(tmp_path / "data", meeting_id="m2", environment="noisy",
                microphone_distance_m=2)
    samples = load_dataset(tmp_path / "data", "development")
    folder = run_whisper(samples, ["base", "small"], [20, 5], "cpu", None, KEYWORDS, 86.0,
                         tmp_path / "out", make=FakeTranscriber, say=lambda _: None)
    assert [float(r["word_error_rate"]) for r in read_csv(folder / "summary.csv")] == [0, 0]
    assert len(read_csv(folder / "per_recording.csv")) == 2 * 2 * 3
    for name in ("models", "environments", "noise", "distance"):
        assert (folder / f"{name}.png").stat().st_size > 5000
    assert not list((folder / "work").iterdir())


def test_held_out_needs_final_flag(tmp_path: Path) -> None:
    parser = experiments.build_parser()
    with pytest.raises(EvaluationError, match="final"):
        experiments._check_final(parser.parse_args(["whisper", "--split", "held_out"]), tmp_path)
    experiments._check_final(
        parser.parse_args(["whisper", "--split", "held_out", "--final"]), tmp_path)
    assert "whisper" in (tmp_path / "held_out_runs.log").read_text(encoding="utf-8")
