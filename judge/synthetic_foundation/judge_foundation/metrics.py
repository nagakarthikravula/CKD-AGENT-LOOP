"""Independent pure-stdlib binary metrics & non-fitting calibration diagnostics (M3-A17).

Provisional synthetic conventions:
- Positive class: 1, Negative class: 0
- Default synthetic threshold: 0.5 (predicted positive iff probability >= threshold)
- Confusion matrix orientation: ((TN, FP), (FN, TP))
- Average Precision: tie-grouped step-function integral (NOT trapezoidal PR-AUC)
- Undefined values represented explicitly as None with reasons recorded.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from judge_foundation.errors import FoundationInputError
from judge_foundation.numeric_validation import (
    validate_binary_inputs,
    validate_finite_float,
)


PROVISIONAL_DEFAULT_THRESHOLD = 0.5


@dataclass(frozen=True)
class MetricSummary:
    """Immutable synthetic metric summary produced by pure-stdlib evaluation."""

    convention_version: str
    synthetic_only: bool
    threshold: float
    observation_count: int
    positive_prevalence: float
    confusion_matrix: tuple[tuple[int, int], tuple[int, int]]  # ((TN, FP), (FN, TP))
    auroc: float | None
    average_precision: float | None
    accuracy: float
    precision: float | None
    recall: float | None
    specificity: float | None
    f1_score: float | None
    balanced_accuracy: float | None
    brier_score: float
    undefined_reasons: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "convention_version": self.convention_version,
            "synthetic_only": self.synthetic_only,
            "threshold": self.threshold,
            "observation_count": self.observation_count,
            "positive_prevalence": self.positive_prevalence,
            "confusion_matrix": [list(self.confusion_matrix[0]), list(self.confusion_matrix[1])],
            "auroc": self.auroc,
            "average_precision": self.average_precision,
            "accuracy": self.accuracy,
            "precision": self.precision,
            "recall": self.recall,
            "specificity": self.specificity,
            "f1_score": self.f1_score,
            "balanced_accuracy": self.balanced_accuracy,
            "brier_score": self.brier_score,
            "undefined_reasons": dict(self.undefined_reasons),
        }


@dataclass(frozen=True)
class CalibrationDiagnostics:
    """Non-fitting calibration diagnostics summary (synthetic diagnostic only)."""

    n_bins: int
    non_empty_bins: int
    expected_calibration_error: float
    maximum_calibration_error: float
    brier_score: float
    reference_brier_score: float | None
    brier_skill_score: float | None
    undefined_reasons: dict[str, str]


def _compute_auroc_tie_aware(
    labels: tuple[int, ...],
    probs: tuple[float, ...],
) -> tuple[float | None, str | None]:
    """Compute exact Mann-Whitney U / Wilcoxon rank-sum AUROC with average tie ranks."""
    n = len(labels)
    n_pos = sum(labels)
    n_neg = n - n_pos
    if n_pos == 0:
        return None, "single_class_zero_actual_positives"
    if n_neg == 0:
        return None, "single_class_zero_actual_negatives"

    # Pair probabilities with binary label and sort ascending by probability
    paired = sorted(zip(probs, labels), key=lambda pair: pair[0])
    rank_sum_pos = 0.0
    i = 0
    while i < n:
        j = i + 1
        p_i = paired[i][0]
        while j < n and paired[j][0] == p_i:
            j += 1
        # Ranks are 1-indexed from (i+1) to j inclusive; average rank = (i + 1 + j) / 2
        avg_rank = (i + 1 + j) / 2.0
        pos_in_group = sum(paired[k][1] for k in range(i, j))
        rank_sum_pos += pos_in_group * avg_rank
        i = j

    u_stat = rank_sum_pos - (n_pos * (n_pos + 1)) / 2.0
    return u_stat / (n_pos * n_neg), None


def _compute_average_precision_tie_aware(
    labels: tuple[int, ...],
    probs: tuple[float, ...],
) -> tuple[float | None, str | None]:
    """Compute exact tie-grouped step-function Average Precision (not trapezoidal PR-AUC).

    Observations with identical score are grouped into a single step threshold, ensuring
    exact permutation invariance regardless of input order.
    """
    n = len(labels)
    n_pos = sum(labels)
    if n_pos == 0:
        return None, "single_class_zero_actual_positives"

    paired = sorted(zip(probs, labels), key=lambda pair: pair[0], reverse=True)
    ap_sum = 0.0
    cum_tp = 0
    cum_total = 0
    i = 0
    while i < n:
        j = i + 1
        p_i = paired[i][0]
        while j < n and paired[j][0] == p_i:
            j += 1
        group_tp = sum(paired[k][1] for k in range(i, j))
        group_total = j - i
        cum_tp += group_tp
        cum_total += group_total
        if group_tp > 0:
            precision_at_threshold = cum_tp / cum_total
            recall_delta = group_tp / n_pos
            ap_sum += precision_at_threshold * recall_delta
        i = j

    return ap_sum, None


def compute_binary_metrics(
    y_true: Any,
    y_prob: Any,
    *,
    threshold: Any = PROVISIONAL_DEFAULT_THRESHOLD,
) -> MetricSummary:
    """Validate synthetic inputs and compute all 12 provisional binary metrics."""
    labels, probs, thresh = validate_binary_inputs(y_true, y_prob, threshold=threshold)
    n = len(labels)
    n_pos = sum(labels)
    n_neg = n - n_pos

    tn = fp = fn = tp = 0
    brier_sum = 0.0
    for y, p in zip(labels, probs):
        pred = 1 if p >= thresh else 0
        if y == 1 and pred == 1:
            tp += 1
        elif y == 0 and pred == 1:
            fp += 1
        elif y == 0 and pred == 0:
            tn += 1
        else:
            fn += 1
        diff = p - y
        brier_sum += diff * diff

    undefined_reasons: dict[str, str] = {}

    auroc, auroc_reason = _compute_auroc_tie_aware(labels, probs)
    if auroc_reason:
        undefined_reasons["auroc"] = auroc_reason

    ap, ap_reason = _compute_average_precision_tie_aware(labels, probs)
    if ap_reason:
        undefined_reasons["average_precision"] = ap_reason

    accuracy = (tp + tn) / n
    prevalence = n_pos / n
    brier_score = brier_sum / n

    if (tp + fp) == 0:
        precision: float | None = None
        undefined_reasons["precision"] = "zero_predicted_positives"
    else:
        precision = tp / (tp + fp)

    if (tp + fn) == 0:
        recall: float | None = None
        undefined_reasons["recall"] = "zero_actual_positives"
    else:
        recall = tp / (tp + fn)

    if (tn + fp) == 0:
        specificity: float | None = None
        undefined_reasons["specificity"] = "zero_actual_negatives"
    else:
        specificity = tn / (tn + fp)

    if precision is None or recall is None:
        f1_score: float | None = None
        undefined_reasons["f1_score"] = (
            "undefined_precision_or_recall:"
            + "+".join(k for k in ("precision", "recall") if k in undefined_reasons)
        )
    elif (precision + recall) == 0.0:
        f1_score = 0.0
    else:
        f1_score = (2.0 * tp) / (2.0 * tp + fp + fn)

    if recall is None or specificity is None:
        balanced_accuracy: float | None = None
        undefined_reasons["balanced_accuracy"] = (
            "single_class_undefined:"
            + "+".join(k for k in ("recall", "specificity") if k in undefined_reasons)
        )
    else:
        balanced_accuracy = 0.5 * (recall + specificity)

    return MetricSummary(
        convention_version="provisional-foundation-0.1.0",
        synthetic_only=True,
        threshold=thresh,
        observation_count=n,
        positive_prevalence=prevalence,
        confusion_matrix=((tn, fp), (fn, tp)),
        auroc=auroc,
        average_precision=ap,
        accuracy=accuracy,
        precision=precision,
        recall=recall,
        specificity=specificity,
        f1_score=f1_score,
        balanced_accuracy=balanced_accuracy,
        brier_score=brier_score,
        undefined_reasons=undefined_reasons,
    )


def compute_calibration_diagnostics(
    y_true: Any,
    y_prob: Any,
    *,
    n_bins: int = 10,
    reference_brier_score: float | None = None,
) -> CalibrationDiagnostics:
    """Compute non-fitting equal-width ECE, MCE, and Brier Skill Score (synthetic diagnostics).

    Bins partition [0.0, 1.0] uniformly: bin 0 is [0.0, 1/M], bins 1..M-1 are (k/M, (k+1)/M].
    Empty bins contribute 0 weight to ECE and are skipped in MCE.
    """
    if isinstance(n_bins, bool) or not isinstance(n_bins, int) or n_bins < 1:
        raise FoundationInputError("n_bins must be a positive integer >= 1", field_id="n_bins")

    labels, probs, _ = validate_binary_inputs(y_true, y_prob, threshold=0.5)
    n = len(labels)

    ref_brier: float | None = None
    undefined_reasons: dict[str, str] = {}
    if reference_brier_score is not None:
        ref_brier = validate_finite_float(reference_brier_score, field_id="reference_brier_score", min_value=0.0)

    bin_counts = [0] * n_bins
    bin_pos_sums = [0.0] * n_bins
    bin_prob_sums = [0.0] * n_bins
    brier_sum = 0.0

    for y, p in zip(labels, probs):
        if p == 0.0:
            b = 0
        elif p == 1.0:
            b = n_bins - 1
        else:
            # Uniform bins: bin 0 covers [0, 1/M]; k/M falls into bin k-1 if >0
            raw_idx = int(p * n_bins)
            if p * n_bins == float(raw_idx) and raw_idx > 0:
                raw_idx -= 1
            b = min(n_bins - 1, max(0, raw_idx))
        bin_counts[b] += 1
        bin_pos_sums[b] += float(y)
        bin_prob_sums[b] += p
        diff = p - y
        brier_sum += diff * diff

    ece = 0.0
    mce = 0.0
    non_empty = 0
    for b in range(n_bins):
        cnt = bin_counts[b]
        if cnt == 0:
            continue
        non_empty += 1
        acc_b = bin_pos_sums[b] / cnt
        conf_b = bin_prob_sums[b] / cnt
        gap = abs(acc_b - conf_b)
        ece += (cnt / n) * gap
        if gap > mce:
            mce = gap

    brier = brier_sum / n
    if ref_brier is None:
        bss: float | None = None
        undefined_reasons["brier_skill_score"] = "no_reference_brier_score_supplied"
    elif ref_brier == 0.0:
        bss = None
        undefined_reasons["brier_skill_score"] = "zero_reference_brier_denominator"
    else:
        bss = 1.0 - (brier / ref_brier)

    return CalibrationDiagnostics(
        n_bins=n_bins,
        non_empty_bins=non_empty,
        expected_calibration_error=ece,
        maximum_calibration_error=mce,
        brier_score=brier,
        reference_brier_score=ref_brier,
        brier_skill_score=bss,
        undefined_reasons=undefined_reasons,
    )
