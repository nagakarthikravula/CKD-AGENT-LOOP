"""Independent metric consistency verification engine (M3-A17).

Compares supplied synthetic metric summaries against independently recomputed metrics
without leaking raw labels or prediction arrays.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from judge_foundation.errors import FoundationErrorCode
from judge_foundation.metrics import MetricSummary, compute_binary_metrics


DEFAULT_METRIC_TOLERANCE = 1e-6

REQUIRED_SUMMARY_FIELDS: tuple[str, ...] = (
    "threshold",
    "observation_count",
    "positive_prevalence",
    "confusion_matrix",
    "auroc",
    "average_precision",
    "accuracy",
    "precision",
    "recall",
    "specificity",
    "f1_score",
    "balanced_accuracy",
    "brier_score",
)

FLOAT_UNIT_RANGE_METRICS: tuple[str, ...] = (
    "positive_prevalence",
    "auroc",
    "average_precision",
    "accuracy",
    "precision",
    "recall",
    "specificity",
    "f1_score",
    "balanced_accuracy",
    "brier_score",
)

OPTIONAL_ALLOWED_EXTRA_KEYS: frozenset[str] = frozenset(
    {"convention_version", "synthetic_only", "undefined_reasons"}
)


@dataclass(frozen=True)
class ConsistencyFinding:
    """Deterministic, array-safe internal metric consistency finding."""

    finding_code: str
    severity: str
    metric_id: str
    disposition: str
    message: str


@dataclass(frozen=True)
class ConsistencyReport:
    """Result of independent metric summary consistency verification."""

    passed: bool
    tolerance: float
    findings: tuple[ConsistencyFinding, ...]
    checked_fields: tuple[str, ...]


def verify_metric_consistency(
    supplied_summary: dict[str, Any],
    *,
    y_true: Any,
    y_prob: Any,
    threshold: Any = 0.5,
    tolerance: float = DEFAULT_METRIC_TOLERANCE,
    strict_unexpected: bool = True,
) -> ConsistencyReport:
    """Compare supplied synthetic summary against independently recomputed MetricSummary."""
    findings: list[ConsistencyFinding] = []
    expected: MetricSummary = compute_binary_metrics(y_true, y_prob, threshold=threshold)
    exp_dict = expected.to_dict()

    if not isinstance(supplied_summary, dict):
        findings.append(
            ConsistencyFinding(
                finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                severity="HIGH",
                metric_id="summary",
                disposition="FAILED",
                message="Supplied summary must be a dictionary",
            )
        )
        return ConsistencyReport(passed=False, tolerance=tolerance, findings=tuple(findings), checked_fields=())

    allowed_all = set(REQUIRED_SUMMARY_FIELDS) | OPTIONAL_ALLOWED_EXTRA_KEYS
    if strict_unexpected:
        for key in sorted(supplied_summary.keys()):
            if key not in allowed_all:
                findings.append(
                    ConsistencyFinding(
                        finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                        severity="MEDIUM",
                        metric_id=str(key),
                        disposition="UNEXPECTED_METRIC",
                        message="Unexpected metric or field key under strict verification",
                    )
                )

    for req_field in REQUIRED_SUMMARY_FIELDS:
        if req_field not in supplied_summary:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                    severity="HIGH",
                    metric_id=req_field,
                    disposition="MISSING_METRIC",
                    message=f"Required summary field '{req_field}' is missing",
                )
            )

    # Check threshold correspondence
    if "threshold" in supplied_summary:
        sup_th = supplied_summary["threshold"]
        if isinstance(sup_th, bool) or not isinstance(sup_th, (int, float)) or not math.isfinite(float(sup_th)):
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                    severity="HIGH",
                    metric_id="threshold",
                    disposition="NONFINITE_OR_INVALID",
                    message="Supplied threshold must be finite numeric",
                )
            )
        elif abs(float(sup_th) - expected.threshold) > tolerance:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                    severity="HIGH",
                    metric_id="threshold",
                    disposition="THRESHOLD_MISMATCH",
                    message=f"Supplied threshold does not match verification threshold ({expected.threshold})",
                )
            )

    # Check observation count exact integer equality
    if "observation_count" in supplied_summary:
        sup_n = supplied_summary["observation_count"]
        if isinstance(sup_n, bool) or not isinstance(sup_n, int):
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                    severity="HIGH",
                    metric_id="observation_count",
                    disposition="INVALID_TYPE",
                    message="observation_count must be strict integer",
                )
            )
        elif sup_n != expected.observation_count:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                    severity="HIGH",
                    metric_id="observation_count",
                    disposition="COUNT_MISMATCH",
                    message=f"observation_count ({sup_n}) != expected ({expected.observation_count})",
                )
            )

    # Check confusion matrix exact orientation ((TN, FP), (FN, TP)) and totals
    if "confusion_matrix" in supplied_summary:
        cm = supplied_summary["confusion_matrix"]
        exp_cm = exp_dict["confusion_matrix"]
        valid_shape = (
            isinstance(cm, (list, tuple))
            and len(cm) == 2
            and all(
                isinstance(r, (list, tuple))
                and len(r) == 2
                and all(not isinstance(v, bool) and isinstance(v, int) and v >= 0 for v in r)
                for r in cm
            )
        )
        if not valid_shape:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                    severity="HIGH",
                    metric_id="confusion_matrix",
                    disposition="INVALID_SHAPE_OR_VALUES",
                    message="confusion_matrix must be 2x2 non-negative strict integers",
                )
            )
        else:
            cm_list = [list(cm[0]), list(cm[1])]
            cm_sum = sum(cm_list[0]) + sum(cm_list[1])
            if cm_sum != expected.observation_count:
                findings.append(
                    ConsistencyFinding(
                        finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                        severity="HIGH",
                        metric_id="confusion_matrix",
                        disposition="CONFUSION_MATRIX_TOTAL_MISMATCH",
                        message=f"Confusion matrix sum ({cm_sum}) != observation_count ({expected.observation_count})",
                    )
                )
            if cm_list != exp_cm:
                tn, fp = exp_cm[0]
                fn, tp = exp_cm[1]
                # Detect common orientation mistakes without exposing raw vectors
                hint = "values_mismatch"
                if cm_list == [[tp, fn], [fp, tn]]:
                    hint = "suspected_TP_first_orientation_swap"
                elif cm_list == [[tn, fn], [fp, tp]]:
                    hint = "suspected_transposed_matrix_orientation"
                findings.append(
                    ConsistencyFinding(
                        finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                        severity="HIGH",
                        metric_id="confusion_matrix",
                        disposition="CONFUSION_MATRIX_MISMATCH",
                        message=f"Confusion matrix mismatch against expected [[TN,FP],[FN,TP]] ({hint})",
                    )
                )

    # Check unit-range numeric & defined/undefined state correspondence
    for metric in FLOAT_UNIT_RANGE_METRICS:
        if metric not in supplied_summary:
            continue
        sup_val = supplied_summary[metric]
        exp_val = exp_dict[metric]

        if sup_val is None and exp_val is None:
            continue
        if sup_val is None and exp_val is not None:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_UNDEFINED_METRIC.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="DEFINED_STATE_MISMATCH_SUPPLIED_NONE",
                    message=f"Metric '{metric}' supplied as undefined (None) when defined independently",
                )
            )
            continue
        if sup_val is not None and exp_val is None:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_UNDEFINED_METRIC.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="DEFINED_STATE_MISMATCH_EXPECTED_NONE",
                    message=f"Metric '{metric}' supplied as defined when independently undefined",
                )
            )
            continue

        if isinstance(sup_val, bool) or not isinstance(sup_val, (int, float)):
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="INVALID_TYPE",
                    message=f"Metric '{metric}' must be numeric or None",
                )
            )
            continue

        fval = float(sup_val)
        if not math.isfinite(fval):
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_INVALID_INPUT.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="NONFINITE_VALUE",
                    message=f"Metric '{metric}' is non-finite (NaN/inf)",
                )
            )
            continue

        if fval < 0.0 or fval > 1.0:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="OUT_OF_RANGE",
                    message=f"Metric '{metric}' is outside valid [0.0, 1.0] bounds",
                )
            )
            continue

        if abs(fval - float(exp_val)) > tolerance:
            findings.append(
                ConsistencyFinding(
                    finding_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
                    severity="HIGH",
                    metric_id=metric,
                    disposition="VALUE_DISCREPANCY",
                    message=f"Metric '{metric}' differs beyond tolerance ({tolerance})",
                )
            )

    return ConsistencyReport(
        passed=(len(findings) == 0),
        tolerance=tolerance,
        findings=tuple(findings),
        checked_fields=tuple(sorted(k for k in REQUIRED_SUMMARY_FIELDS if k in supplied_summary)),
    )
