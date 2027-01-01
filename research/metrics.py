"""Evaluation metrics.

Every metric is a Ratio, so results from several meetings are combined by adding
numerators and denominators (micro-averaging). A metric that was not measured has
a zero denominator and is reported as blank, never as 0 or an estimate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import jiwer
import numpy as np
from rapidfuzz import fuzz
from scipy.optimize import linear_sum_assignment

from dictionary.normalizer import normalize_text


@dataclass(frozen=True)
class Ratio:
    """A fraction that can be added across meetings."""

    numerator: float = 0.0
    denominator: float = 0.0

    @property
    def value(self) -> float | None:
        """Return the quotient, or None if nothing was measured."""
        return self.numerator / self.denominator if self.denominator else None

    def __add__(self, other: "Ratio") -> "Ratio":
        return Ratio(
            self.numerator + other.numerator, self.denominator + other.denominator
        )


Metrics = dict[str, Ratio]


def combine(rows: Iterable[Metrics]) -> Metrics:
    """Add metrics from several meetings."""
    total: Metrics = {}
    for row in rows:
        for name, ratio in row.items():
            total[name] = total.get(name, Ratio()) + ratio
    return total


def word_error_rate(reference: str, hypothesis: str) -> Ratio:
    """Return (substitutions + deletions + insertions) / reference words.

    Case, punctuation and Urdu letter variants are normalized first. Words written
    in a different script count as errors.
    """
    expected = normalize_text(reference)
    if not expected:
        raise ValueError("The reference transcript is empty.")
    result = jiwer.process_words(expected, normalize_text(hypothesis))
    errors = result.substitutions + result.deletions + result.insertions
    return Ratio(errors, result.substitutions + result.deletions + result.hits)


def precision_recall_f1(
    prefix: str, true_positives: int, predicted: int, expected: int
) -> Metrics:
    """Return precision, recall and F1 = 2TP / (predicted + expected)."""
    if not 0 <= true_positives <= min(predicted, expected):
        raise ValueError("Impossible number of true positives.")
    return {
        f"{prefix}_precision": Ratio(true_positives, predicted),
        f"{prefix}_recall": Ratio(true_positives, expected),
        f"{prefix}_f1": Ratio(2 * true_positives, predicted + expected),
    }


def keyword_metrics(expected: Iterable[str], found: Iterable[str]) -> Metrics:
    """Compare sets of standard keyword names."""
    reference = {normalize_text(k) for k in expected}
    detected = {normalize_text(k) for k in found}
    return precision_recall_f1(
        "keyword", len(reference & detected), len(detected), len(reference)
    )


def match_texts(
    generated: Sequence[str], reference: Sequence[str], threshold: float = 65.0
) -> dict[int, int]:
    """Suggest one-to-one matches by word similarity.

    Similar words do not guarantee the same meaning ("send" and "do not send"), so
    a person must confirm these suggestions before results are reported.
    """
    if not generated or not reference:
        return {}
    scores = np.array([
        [fuzz.token_sort_ratio(normalize_text(g), normalize_text(r)) for r in reference]
        for g in generated
    ])
    usable = np.where(scores >= threshold, scores, 0.0)
    rows, columns = linear_sum_assignment(usable, maximize=True)
    return {int(r): int(c) for r, c in zip(rows, columns) if usable[r, c] > 0}
