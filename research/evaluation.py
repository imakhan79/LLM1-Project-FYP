"""Reference data, human review sheets and scoring."""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Iterable, Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ai.schemas import UNSPECIFIED, MeetingSummary
from audio.converter import SUPPORTED_EXTENSIONS
from dictionary.matcher import Keyword, KeywordMatcher
from dictionary.normalizer import normalize_text
from research.metrics import (
    Metrics, Ratio, keyword_metrics, match_texts, precision_recall_f1,
)
from speech.timestamps import Segment

REFERENCE_FILE = "reference.json"
REVIEW_COLUMNS = [
    "review_id", "output_id", "claim_type", "claim", "owner", "deadline", "evidence_text",
    "reference_options", "suggested_match", "human_match", "human_supported",
    "human_evidence_correct",
]
REFERENCE_FIELDS = {"decision": "decisions", "action": "actions", "condition": "conditions"}


class EvaluationError(RuntimeError):
    """Raised when the dataset or review files are not usable."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferenceAction(_Strict):
    """An action item written by a person."""

    task: str
    owner: str = UNSPECIFIED
    deadline: str = UNSPECIFIED


class Reference(_Strict):
    """Human-verified ground truth for one recording."""

    meeting_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    split: Literal["development", "held_out"]
    consent_confirmed: bool
    cloud_processing_consent: bool = False
    verified_by: str
    environment: Literal["quiet", "noisy"]
    microphone_distance_m: float = Field(gt=0)
    transcript: str
    keywords: list[str]
    decisions: list[str]
    actions: list[ReferenceAction]
    conditions: list[str]

    @field_validator("verified_by", "transcript")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be filled in")
        return value

    def texts(self, claim_type: str) -> list[str]:
        """Return the reference texts for a claim type."""
        items = getattr(self, REFERENCE_FIELDS[claim_type])
        return [item.task if isinstance(item, ReferenceAction) else item for item in items]


class Sample(BaseModel):
    """A reference and its recording."""

    reference: Reference
    audio: Path


class MethodOutput(BaseModel):
    """What one method produced for one meeting."""

    output_id: str
    meeting_id: str
    method: str
    environment: str
    microphone_distance_m: float
    latency_seconds: float
    audio_seconds: float
    segments: list[Segment]
    minutes: MeetingSummary


def load_dataset(folder: Path, split: str) -> list[Sample]:
    """Load one split. Any invalid or unconsented meeting stops the evaluation."""
    samples, problems, seen = [], [], set()
    for path in sorted(folder.glob(f"*/{REFERENCE_FILE}")):
        name = path.parent.name
        try:
            reference = Reference.model_validate_json(path.read_text(encoding="utf-8-sig"))
        except (ValidationError, OSError, UnicodeDecodeError) as error:
            first = error.errors()[0] if isinstance(error, ValidationError) else None
            detail = f"{'.'.join(map(str, first['loc']))}: {first['msg']}" if first else error
            problems.append(f"{name}: {detail}")
            continue
        recordings = [f for f in path.parent.iterdir()
                      if f.suffix.lower() in SUPPORTED_EXTENSIONS]
        if not reference.consent_confirmed:
            problems.append(f"{name}: participant consent is not confirmed")
        elif len(recordings) != 1:
            problems.append(f"{name}: needs exactly one recording, found {len(recordings)}")
        elif reference.meeting_id in seen:
            problems.append(f"{name}: duplicate meeting_id {reference.meeting_id}")
        elif reference.split == split:
            samples.append(Sample(reference=reference, audio=recordings[0]))
        seen.add(reference.meeting_id)
    if problems:
        raise EvaluationError("Fix the dataset first:\n- " + "\n- ".join(problems))
    if not samples:
        raise EvaluationError(f"No '{split}' meetings found in {folder}.")
    return samples


def claims_of(minutes: MeetingSummary) -> list[dict]:
    """List claims in a fixed order."""
    groups = (("summary", [(minutes.summary, minutes.summary_evidence)]),) + tuple(
        (name, [(c.text, c.evidence) for c in items]) for name, items in (
            ("discussion", minutes.discussion_points), ("decision", minutes.decisions),
            ("condition", minutes.conditions), ("suggestion", minutes.suggestions))
    )
    claims = [{"type": name, "text": text, "evidence": evidence, "owner": "", "deadline": ""}
              for name, items in groups for text, evidence in items]
    return claims + [
        {"type": "action", "text": a.task, "evidence": a.evidence, "owner": a.owner,
         "deadline": a.deadline} for a in minutes.actions]


def _suggestions(claims: Sequence[dict], reference: Reference) -> dict[int, int]:
    """Suggest a reference index for each scored claim."""
    result = {}
    for claim_type in REFERENCE_FIELDS:
        indexes = [i for i, c in enumerate(claims) if c["type"] == claim_type]
        matches = match_texts([claims[i]["text"] for i in indexes], reference.texts(claim_type))
        result.update({indexes[g]: r for g, r in matches.items()})
    return result


def _safe_cell(text: str) -> str:
    """Stop spreadsheet programs from running text as a formula."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def write_review_sheets(
    outputs: Sequence[MethodOutput], references: dict[str, Reference], folder: Path
) -> None:
    """Write blank human review sheets.

    The method is not shown and the outputs are shuffled, so the reviewer cannot
    tell which method wrote a claim.
    """
    shuffled = list(outputs)
    random.Random(0).shuffle(shuffled)
    rows = []
    for output in shuffled:
        reference = references[output.meeting_id]
        claims = claims_of(output.minutes)
        suggested = _suggestions(claims, reference)
        texts = {s.id: s.text for s in output.segments}
        for index, claim in enumerate(claims):
            scored = claim["type"] in REFERENCE_FIELDS
            options = reference.texts(claim["type"]) if scored else []
            rows.append([
                f"{output.output_id}-{index}", output.output_id, claim["type"],
                _safe_cell(claim["text"]), _safe_cell(claim["owner"]),
                _safe_cell(claim["deadline"]),
                _safe_cell(" | ".join(texts.get(i, f"[segment {i} does not exist]")
                                      for i in claim["evidence"])),
                _safe_cell(" | ".join(f"{i + 1}) {t}" for i, t in enumerate(options))),
                (suggested[index] + 1 if index in suggested else "none") if scored else "",
                "", "", "",
            ])
    write_csv(folder / "review_sheet.csv", REVIEW_COLUMNS, rows)
    write_csv(folder / "correction_times.csv", ["output_id", "correction_minutes"],
              [[output.output_id, ""] for output in shuffled])


def write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    """Write a CSV that Excel opens with Urdu text intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read a CSV into dictionaries."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise EvaluationError(f"Cannot read {path.name}: {error}") from error


def _yes_no(value: str, review_id: str) -> bool | None:
    text = value.strip().casefold()
    if text in {"", "yes", "y", "no", "n"}:
        return None if not text else text.startswith("y")
    raise EvaluationError(f"{review_id}: use yes, no or blank instead of '{value}'.")


class Scorer:
    """Combine automatic measurements with human review."""

    def __init__(self, keywords: Sequence[Keyword], threshold: float = 86.0) -> None:
        self._matcher = KeywordMatcher(keywords, threshold)
        self._names = [{normalize_text(a) for a in (k.canonical, *k.aliases)}
                       for k in keywords if k.category in {"name", "deadline"}]

    def found_keywords(self, texts: Iterable[str]) -> set[str]:
        """Return standard names of dictionary terms. Phrases never span two texts."""
        return {m.canonical for text in texts
                for m in self._matcher.match_segment(Segment(1, 0, 0, text))}

    def _same(self, left: str, right: str) -> bool:
        a, b = normalize_text(left), normalize_text(right)
        return a == b or any(a in names and b in names for names in self._names)

    def score(
        self, output: MethodOutput, reference: Reference,
        reviews: dict[str, dict[str, str]], correction_minutes: float | None = None,
    ) -> Metrics:
        """Score one output. Human answers replace automatic suggestions."""
        claims = claims_of(output.minutes)
        suggested = _suggestions(claims, reference)
        matches: dict[int, int] = {}
        confirmed = scored = supported_count = supported_total = 0
        evidence_ok = evidence_total = 0
        for index, claim in enumerate(claims):
            review_id = f"{output.output_id}-{index}"
            review = reviews.get(review_id, {})
            if claim["type"] in REFERENCE_FIELDS:
                scored += 1
                answer = review.get("human_match", "").strip().casefold()
                if answer:
                    confirmed += 1
                    if answer != "none":
                        size = len(reference.texts(claim["type"]))
                        if not answer.isdecimal() or not 1 <= int(answer) <= size:
                            raise EvaluationError(
                                f"{review_id}: human_match must be 1 to {size}, or none.")
                        matches[index] = int(answer) - 1
                elif index in suggested:
                    matches[index] = suggested[index]
            supported = _yes_no(review.get("human_supported", ""), review_id)
            if supported is not None:
                supported_total += 1
                supported_count += supported
            correct = _yes_no(review.get("human_evidence_correct", ""), review_id)
            if correct is not None:
                evidence_total += 1
                evidence_ok += correct

        metrics: Metrics = {}
        for claim_type in REFERENCE_FIELDS:
            indexes = [i for i, c in enumerate(claims) if c["type"] == claim_type]
            used = [matches[i] for i in indexes if i in matches]
            # Two claims for one reference item count once. The other is an error.
            metrics |= precision_recall_f1(
                claim_type, len(set(used)), len(indexes), len(reference.texts(claim_type)))
        metrics["condition_preservation_rate"] = metrics["condition_recall"]
        pairs = [(claims[i], reference.actions[r]) for i, r in matches.items()
                 if claims[i]["type"] == "action"]
        metrics["owner_accuracy"] = Ratio(
            sum(self._same(c["owner"], r.owner) for c, r in pairs), len(pairs))
        metrics["deadline_accuracy"] = Ratio(
            sum(self._same(c["deadline"], r.deadline) for c, r in pairs), len(pairs))
        texts = [claim[part] for claim in claims for part in ("text", "owner", "deadline")]
        metrics |= keyword_metrics(reference.keywords, self.found_keywords(texts))
        metrics["hallucination_rate"] = Ratio(supported_total - supported_count, supported_total)
        metrics["evidence_accuracy"] = Ratio(evidence_ok, evidence_total)
        metrics["latency_seconds"] = Ratio(output.latency_seconds, 1)
        metrics["human_correction_minutes"] = (
            Ratio() if correction_minutes is None else Ratio(correction_minutes, 1))
        metrics["human_confirmed_matches"] = Ratio(confirmed, scored)
        return metrics


def load_reviews(folder: Path) -> tuple[dict[str, dict[str, str]], dict[str, float]]:
    """Read the review sheet and correction times."""
    reviews = {row["review_id"]: row for row in read_csv(folder / "review_sheet.csv")}
    times = {}
    for row in read_csv(folder / "correction_times.csv"):
        if text := row["correction_minutes"].strip():
            try:
                times[row["output_id"]] = float(text)
            except ValueError as error:
                raise EvaluationError(f"Invalid correction time: {text}") from error
            if not 0 <= times[row["output_id"]] < 1e6:
                raise EvaluationError(f"Invalid correction time: {text}")
    return reviews, times


def write_template(folder: Path) -> Path:
    """Create a blank reference file that cannot be used until it is filled in."""
    path = folder / REFERENCE_FILE
    if path.exists():
        raise EvaluationError(f"Already exists: {path}")
    folder.mkdir(parents=True, exist_ok=True)
    template = {
        "meeting_id": folder.name, "split": "development", "consent_confirmed": False,
        "cloud_processing_consent": False, "verified_by": "", "environment": "quiet",
        "microphone_distance_m": 0.5, "transcript": "", "keywords": [], "decisions": [],
        "actions": [], "conditions": [],
    }
    path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
