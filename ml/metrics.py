"""Approved binary classification metrics & probability diagnostics (Phase 7, local research).

Implements exact metric definitions aligned with `configs/ml/development.yaml`
(`scientific_metrics`), `ml/config/schemas.py` (`REQUIRED_METRIC_INVENTORY`,
`ScientificMetricsConfig`, `UndefinedMetricPolicyConfig`), `docs/ml/phase2/metric_definitions.md`,
and `ml/contracts_proposal.py` (`MetricsReport`, `ConfusionMatrix`, `CalibrationSummary`).

Strict guarantees:
- Pure evaluation over supplied synthetic or validated prediction arrays.
- Zero estimator fitting, zero probability calibrator fitting, zero threshold tuning.
- Undefined metrics (zero denominator / single-class slice) are emitted as `None`
  with an explicit non-empty entry in `undefined_metric_reasons` (never `0.0`,
  `NaN`, or `Infinity`), except `average_precision` on an all-positive slice which
  returns `1.0` per `configs/ml/development.yaml` (`all_positive_average_precision: 1.0`).
- Preserves full IEEE-754 float64 precision internally.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, confusion_matrix, roc_auc_score

from ml.config import EXPECTED_EVALUATION_PROTOCOL_VERSION, REQUIRED_METRIC_INVENTORY, load_development_config
from ml.contracts_proposal import (
    CalibrationMethod,
    CalibrationSummary,
    ConfusionMatrix,
    EvaluationScope,
    MetricsReport,
)
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricErrorCode,
    MetricValidationError,
    validate_metric_inputs,
)

METRIC_DEFINITION_PROTOCOL_VERSION = "m1-metrics-v1"
RESEARCH_PROVENANCE_MODE = "LOCAL_SUPERVISED_RESEARCH_ONLY"

APPROVED_SCALAR_METRIC_KEYS: tuple[str, ...] = (
    "auroc",
    "average_precision",
    "accuracy",
    "balanced_accuracy",
    "precision",
    "recall",
    "specificity",
    "f1",
    "brier_score",
)

_CONTRACTS_PROPOSAL_NULLABLE_METRICS: frozenset[str] = frozenset(
    {
        "auroc",
        "average_precision",
        "accuracy",
        "precision",
        "recall",
        "f1",
        "specificity",
        "brier_score",
    }
)


def build_approved_metric_inventory() -> list[dict[str, Any]]:
    """Return authoritative inventory of approved, diagnostic, and non-applicable candidate metrics."""
    return [
        {
            "identifier": "auroc",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "Area under ROC curve (TPR vs FPR) over continuous positive-class probabilities.",
            "required_input_type": "y_true (int {0,1}), y_prob_positive (float64 in [0,1])",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Fewer than 2 distinct classes in y_true (positive_count == 0 or negative_count == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['auroc']",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.required_metrics + ml/contracts_proposal.py:MetricsReport.auroc + docs/ml/phase2/metric_definitions.md",
            "library_mapping": "sklearn.metrics.roc_auc_score(y_true, y_prob_pos)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "average_precision",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "Step-function average precision sum_n (R_n - R_{n-1}) * P_n over positive-class probabilities (NOT trapezoidal PR-AUC).",
            "required_input_type": "y_true (int {0,1}), y_prob_positive (float64 in [0,1])",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero actual positives (positive_count == 0) -> None + reason; all-positive slice (negative_count == 0) -> 1.0 per development.yaml.",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['average_precision']; 1.0 when all positive",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics + ml/config/schemas.py:UndefinedMetricPolicyConfig + ml/contracts_proposal.py:MetricsReport.average_precision",
            "library_mapping": "sklearn.metrics.average_precision_score(y_true, y_prob_pos)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "accuracy",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "(TP + TN) / N",
            "required_input_type": "confusion_matrix counts {tn, fp, fn, tp}",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Empty slice (N == 0 rejected at validation boundary).",
            "undefined_representation": "None (JSON null) + reason if N == 0",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.required_metrics + ml/contracts_proposal.py:MetricsReport.accuracy",
            "library_mapping": "Exact analytical formula from sklearn.metrics.confusion_matrix(..., labels=[0, 1])",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "balanced_accuracy",
            "status": "APPROVED_LOCAL_DEVELOPMENT_REQUIRED",
            "mathematical_definition": "0.5 * (Recall + Specificity) = 0.5 * (TP / (TP + FN) + TN / (TN + FP))",
            "required_input_type": "confusion_matrix counts {tn, fp, fn, tp}",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero actual positives (TP + FN == 0) or zero actual negatives (TN + FP == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['balanced_accuracy'] (local result; omitted from frozen MetricsReport v2.0.0 proposal)",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.required_metrics (omitted from Phase 2.1 contracts_proposal.MetricsReport; surfaced in local evaluation result without modifying Shared V4)",
            "library_mapping": "Exact analytical 0.5 * (recall + specificity)",
            "member2_compatible": "REQUIRES_SHARED_SCHEMA_ALIGNMENT_FOR_V5",
            "member3_compatible": "REQUIRES_SHARED_SCHEMA_ALIGNMENT_FOR_V5",
            "required": True,
        },
        {
            "identifier": "precision",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "TP / (TP + FP)",
            "required_input_type": "confusion_matrix counts",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero predicted positives (TP + FP == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['precision']",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml + ml/contracts_proposal.py:MetricsReport.precision",
            "library_mapping": "Exact analytical TP / (TP + FP)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "recall",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "TP / (TP + FN)",
            "required_input_type": "confusion_matrix counts",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero actual positives (TP + FN == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['recall']",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml + ml/contracts_proposal.py:MetricsReport.recall",
            "library_mapping": "Exact analytical TP / (TP + FN)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "specificity",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "TN / (TN + FP)",
            "required_input_type": "confusion_matrix counts",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero actual negatives (TN + FP == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['specificity']",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml + ml/contracts_proposal.py:MetricsReport.specificity",
            "library_mapping": "Exact analytical TN / (TN + FP)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "f1",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "2 * TP / (2 * TP + FP + FN)",
            "required_input_type": "confusion_matrix counts",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "maximize",
            "undefined_conditions": "Zero denominator (2 * TP + FP + FN == 0).",
            "undefined_representation": "None (JSON null) + undefined_metric_reasons['f1']",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml + ml/contracts_proposal.py:MetricsReport.f1",
            "library_mapping": "Exact analytical 2 * TP / (2 * TP + FP + FN)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "brier_score",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "mean((p_i - y_i)^2) for p_i = P(y=1 | x_i) in [0, 1].",
            "required_input_type": "y_true (int {0,1}), y_prob_positive (float64 in [0,1])",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "minimize",
            "undefined_conditions": "Empty slice only (brier_score_valid_nonempty='defined').",
            "undefined_representation": "N/A on valid non-empty inputs",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml + ml/contracts_proposal.py:MetricsReport.brier_score",
            "library_mapping": "sklearn.metrics.brier_score_loss(y_true, y_prob_pos)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "confusion_matrix_counts",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "Binary confusion matrix counts {tn, fp, fn, tp} with explicit label order [0, 1].",
            "required_input_type": "y_true, y_pred (strict binary {0,1})",
            "positive_class_convention": 1,
            "expected_range": "nonnegative ints summing to N",
            "direction": "count_summary",
            "undefined_conditions": "Empty input rejected.",
            "undefined_representation": "N/A",
            "fold_aggregation_eligible": False,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.required_metrics + ml/contracts_proposal.py:ConfusionMatrix",
            "library_mapping": "sklearn.metrics.confusion_matrix(y_true, y_pred, labels=[0, 1])",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "fold_stability",
            "status": "APPROVED_REQUIRED",
            "mathematical_definition": "Cross-fold unweighted arithmetic mean & population std (ddof=0) across 5 patient-grouped folds.",
            "required_input_type": "5 valid BinaryEvaluationResult objects",
            "positive_class_convention": 1,
            "expected_range": "metric-dependent mean & std >= 0.0",
            "direction": "minimize dispersion",
            "undefined_conditions": "Any fold undefined for a metric -> aggregate marked undefined / incomplete.",
            "undefined_representation": "None + explicit defined_fold_count & undefined_fold_ids",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": False,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.fold_std_convention='population_ddof_0' + ml/contracts_proposal.py:FoldSummaryMetrics",
            "library_mapping": "numpy.mean & numpy.std(..., ddof=0)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": True,
        },
        {
            "identifier": "expected_calibration_error",
            "status": "APPROVED_DIAGNOSTIC_ONLY",
            "mathematical_definition": "sum_{b: n_b>0} (n_b / N) * |acc(B_b) - conf(B_b)| across B=10 equal-width bins in [0.0, 1.0].",
            "required_input_type": "y_true, y_prob_positive",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "minimize (diagnostic_only)",
            "undefined_conditions": "Empty input rejected.",
            "undefined_representation": "N/A",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.ece_mce_diagnostic_only + CalibrationSummary",
            "library_mapping": "Local vectorized 10-bin histogram (zero calibrator fitting)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": False,
        },
        {
            "identifier": "maximum_calibration_error",
            "status": "APPROVED_DIAGNOSTIC_ONLY",
            "mathematical_definition": "max_{b: n_b>0} |acc(B_b) - conf(B_b)| across B=10 equal-width bins in [0.0, 1.0].",
            "required_input_type": "y_true, y_prob_positive",
            "positive_class_convention": 1,
            "expected_range": [0.0, 1.0],
            "direction": "minimize (diagnostic_only)",
            "undefined_conditions": "Empty input rejected.",
            "undefined_representation": "N/A",
            "fold_aggregation_eligible": True,
            "pooled_oof_eligible": True,
            "source_reference": "configs/ml/development.yaml:scientific_metrics.ece_mce_diagnostic_only + CalibrationSummary",
            "library_mapping": "Local vectorized 10-bin histogram (zero calibrator fitting)",
            "member2_compatible": True,
            "member3_compatible": True,
            "required": False,
        },
        {
            "identifier": "log_loss",
            "status": "NOT_APPLICABLE_NOT_APPROVED",
            "mathematical_definition": "Negative log-likelihood cross-entropy.",
            "source_reference": "Excluded from configs/ml/development.yaml:scientific_metrics.required_metrics and ml/contracts_proposal.py:MetricsReport.",
            "required": False,
        },
        {
            "identifier": "negative_predictive_value",
            "status": "NOT_APPLICABLE_NOT_APPROVED",
            "mathematical_definition": "TN / (TN + FN)",
            "source_reference": "Excluded from configs/ml/development.yaml:scientific_metrics.required_metrics and ml/contracts_proposal.py:MetricsReport.",
            "required": False,
        },
        {
            "identifier": "calibration_slope_and_intercept",
            "status": "DEFERRED_PROHIBITED_IN_PHASE7",
            "mathematical_definition": "Logistic recalibration slope & intercept (fitted model on logit(p)).",
            "source_reference": "Requires fitting a logistic recalibrator; Phase 7 prohibits fitting models or calibrators (`None` in CalibrationSummary).",
            "required": False,
        },
    ]


def compute_binary_confusion_matrix(y_true: Any, y_pred: Any) -> dict[str, int]:
    """Compute binary confusion matrix {tn, fp, fn, tp} with explicit label order [0, 1]."""
    from ml.metric_validation import validate_binary_predicted_labels, validate_binary_target_labels

    y_t = validate_binary_target_labels(y_true)
    y_p = validate_binary_predicted_labels(y_pred, expected_sample_count=len(y_t))
    mat = confusion_matrix(y_t, y_p, labels=[0, 1])
    if mat.shape != (2, 2):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Unexpected confusion matrix shape.",
        )
    tn, fp, fn, tp = (int(x) for x in mat.ravel())
    if tn + fp + fn + tp != len(y_t):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Confusion matrix count sum does not match sample_count.",
        )
    return {"tn": tn, "fp": fp, "fn": fn, "tp": tp}


def compute_binary_classification_metrics(
    cm: Mapping[str, int],
) -> tuple[dict[str, float | None], dict[str, str]]:
    """Compute full-precision accuracy, balanced_accuracy, precision, recall, specificity, and f1."""
    required_keys = {"tn", "fp", "fn", "tp"}
    if not isinstance(cm, Mapping) or set(cm.keys()) != required_keys:
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Confusion matrix mapping must contain exact keys {'tn', 'fp', 'fn', 'tp'}.",
        )
    tn = int(cm["tn"])
    fp = int(cm["fp"])
    fn = int(cm["fn"])
    tp = int(cm["tp"])
    if any(isinstance(cm[k], bool) or cm[k] < 0 for k in required_keys):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Confusion matrix counts must be nonnegative integers.",
        )
    total = tn + fp + fn + tp
    if total <= 0:
        raise MetricValidationError(
            MetricErrorCode.SAMPLE_COUNT_MISMATCH,
            "Confusion matrix total sample count must be > 0.",
        )

    metrics: dict[str, float | None] = {}
    reasons: dict[str, str] = {}

    metrics["accuracy"] = float((tp + tn) / total)

    if (tp + fp) > 0:
        metrics["precision"] = float(tp / (tp + fp))
    else:
        metrics["precision"] = None
        reasons["precision"] = "Zero predicted positive samples (TP + FP == 0)."

    if (tp + fn) > 0:
        metrics["recall"] = float(tp / (tp + fn))
    else:
        metrics["recall"] = None
        reasons["recall"] = "Zero actual positive samples (TP + FN == 0)."

    if (tn + fp) > 0:
        metrics["specificity"] = float(tn / (tn + fp))
    else:
        metrics["specificity"] = None
        reasons["specificity"] = "Zero actual negative samples (TN + FP == 0)."

    if metrics["recall"] is not None and metrics["specificity"] is not None:
        metrics["balanced_accuracy"] = float(0.5 * (metrics["recall"] + metrics["specificity"]))
    else:
        metrics["balanced_accuracy"] = None
        reasons["balanced_accuracy"] = "Undefined on single-class target slice (recall or specificity undefined)."

    if (2 * tp + fp + fn) > 0:
        metrics["f1"] = float((2 * tp) / (2 * tp + fp + fn))
    else:
        metrics["f1"] = None
        reasons["f1"] = "Zero F1 denominator (2 * TP + FP + FN == 0)."

    return metrics, reasons


def compute_discrimination_metrics(
    y_true: Any,
    y_prob_positive: Any,
) -> tuple[dict[str, float | None], dict[str, str]]:
    """Compute AUROC & average_precision strictly per approved undefined-value rules."""
    from ml.metric_validation import validate_binary_target_labels, validate_positive_class_probability_vector

    y_t = validate_binary_target_labels(y_true)
    p_pos = validate_positive_class_probability_vector(y_prob_positive, expected_sample_count=len(y_t))

    pos = int(np.sum(y_t == 1))
    neg = int(len(y_t) - pos)

    metrics: dict[str, float | None] = {}
    reasons: dict[str, str] = {}

    if pos == 0 or neg == 0:
        metrics["auroc"] = None
        reasons["auroc"] = "auroc is undefined on single-class evaluation slice (positive_count == 0 or negative_count == 0)."
    else:
        metrics["auroc"] = float(roc_auc_score(y_t, p_pos))

    if pos == 0:
        metrics["average_precision"] = None
        reasons["average_precision"] = "average_precision is undefined when positive_count == 0."
    elif neg == 0:
        # configs/ml/development.yaml: undefined_metric_policy.all_positive_average_precision = 1.0
        metrics["average_precision"] = 1.0
    else:
        metrics["average_precision"] = float(average_precision_score(y_t, p_pos))

    return metrics, reasons


def compute_brier_score(y_true: Any, y_prob_positive: Any) -> float:
    """Compute binary Brier score mean((p_i - y_i)^2) for positive class 1."""
    from ml.metric_validation import validate_binary_target_labels, validate_positive_class_probability_vector

    y_t = validate_binary_target_labels(y_true)
    p_pos = validate_positive_class_probability_vector(y_prob_positive, expected_sample_count=len(y_t))
    val = float(brier_score_loss(y_t, p_pos))
    if not math.isfinite(val):
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_VALUES,
            "Non-finite Brier score computed.",
        )
    return val


def compute_calibration_diagnostics(
    y_true: Any,
    y_prob_positive: Any,
    *,
    num_bins: int = 10,
) -> dict[str, Any]:
    """Compute diagnostic-only 10-bin ECE & MCE without fitting any calibrator."""
    from ml.metric_validation import validate_binary_target_labels, validate_positive_class_probability_vector

    if isinstance(num_bins, bool) or not isinstance(num_bins, int) or not (2 <= num_bins <= 50):
        raise MetricValidationError(
            MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
            "num_bins must be an int in [2, 50].",
        )
    y_t = validate_binary_target_labels(y_true).astype(np.float64)
    p_pos = validate_positive_class_probability_vector(y_prob_positive, expected_sample_count=len(y_t))

    n = len(y_t)
    edges = np.linspace(0.0, 1.0, num_bins + 1)
    ece = 0.0
    mce = 0.0
    non_empty_bins = 0

    for b in range(num_bins):
        low = edges[b]
        high = edges[b + 1]
        if b < num_bins - 1:
            mask = (p_pos >= low) & (p_pos < high)
        else:
            mask = (p_pos >= low) & (p_pos <= high)
        cnt = int(np.sum(mask))
        if cnt == 0:
            continue
        non_empty_bins += 1
        acc = float(np.mean(y_t[mask]))
        conf = float(np.mean(p_pos[mask]))
        gap = abs(acc - conf)
        ece += (cnt / n) * gap
        if gap > mce:
            mce = gap

    return {
        "method": "none",
        "num_bins": int(num_bins),
        "non_empty_bins": non_empty_bins,
        "expected_calibration_error": float(min(max(ece, 0.0), 1.0)),
        "maximum_calibration_error": float(min(max(mce, 0.0), 1.0)),
        "calibration_slope": None,
        "calibration_intercept": None,
        "diagnostic_only": True,
    }


@dataclass(frozen=True)
class BinaryEvaluationResult:
    """Immutable full-precision local evaluation result (Phase 7 research scope)."""

    evaluation_scope: str
    evaluation_protocol_version: str
    metric_definition_protocol_version: str
    fold_index: int | None
    sample_count: int
    positive_count: int
    negative_count: int
    decision_threshold: float
    threshold_rule: str
    prediction_source: str
    metrics: Mapping[str, float | None]
    confusion_matrix: Mapping[str, int]
    calibration_summary: Mapping[str, Any]
    undefined_metric_reasons: Mapping[str, str]
    split_fingerprint: str | None = None
    provenance_mode: str = RESEARCH_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != RESEARCH_PROVENANCE_MODE:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "BinaryEvaluationResult cannot claim production lineage eligibility.",
            )
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))
        object.__setattr__(self, "confusion_matrix", MappingProxyType(dict(self.confusion_matrix)))
        object.__setattr__(self, "calibration_summary", MappingProxyType(dict(self.calibration_summary)))
        object.__setattr__(self, "undefined_metric_reasons", MappingProxyType(dict(self.undefined_metric_reasons)))

    def to_contracts_proposal_metrics_report(self) -> MetricsReport:
        """Project cleanly onto Member 1's proposed Phase 2.1 MetricsReport Pydantic contract."""
        filtered_reasons = {
            k: v
            for k, v in self.undefined_metric_reasons.items()
            if k in _CONTRACTS_PROPOSAL_NULLABLE_METRICS
        }
        cal = CalibrationSummary(
            method=CalibrationMethod.NONE,
            num_bins=int(self.calibration_summary["num_bins"]),
            expected_calibration_error=float(self.calibration_summary["expected_calibration_error"]),
            maximum_calibration_error=float(self.calibration_summary["maximum_calibration_error"]),
            calibration_slope=None,
            calibration_intercept=None,
        )
        return MetricsReport(
            evaluation_scope=EvaluationScope(self.evaluation_scope),
            evaluation_protocol_version=self.evaluation_protocol_version,
            fold_index=self.fold_index,
            sample_count=self.sample_count,
            positive_count=self.positive_count,
            negative_count=self.negative_count,
            decision_threshold=self.decision_threshold,
            auroc=self.metrics["auroc"],
            average_precision=self.metrics["average_precision"],
            accuracy=self.metrics["accuracy"],
            precision=self.metrics["precision"],
            recall=self.metrics["recall"],
            f1=self.metrics["f1"],
            specificity=self.metrics["specificity"],
            brier_score=self.metrics["brier_score"],
            confusion_matrix=ConfusionMatrix(**self.confusion_matrix),
            calibration_summary=cal,
            undefined_metric_reasons=filtered_reasons,
        )

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "evaluation_scope": self.evaluation_scope,
            "evaluation_protocol_version": self.evaluation_protocol_version,
            "metric_definition_protocol_version": self.metric_definition_protocol_version,
            "fold_index": self.fold_index,
            "sample_count": self.sample_count,
            "positive_count": self.positive_count,
            "negative_count": self.negative_count,
            "decision_threshold": self.decision_threshold,
            "threshold_rule": self.threshold_rule,
            "prediction_source": self.prediction_source,
            "metrics": dict(self.metrics),
            "confusion_matrix": dict(self.confusion_matrix),
            "calibration_summary": dict(self.calibration_summary),
            "undefined_metric_reasons": dict(self.undefined_metric_reasons),
            "split_fingerprint": self.split_fingerprint,
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def evaluate_binary_predictions(
    *,
    y_true: Any,
    y_pred: Any = None,
    y_proba: Any = None,
    classes: Any = None,
    y_prob_positive: Any = None,
    expected_sample_count: int | None = None,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
    derive_predictions_from_probabilities: bool = False,
    evaluation_scope: str = EvaluationScope.DEVELOPMENT_CV_FOLD.value,
    fold_index: int | None = None,
    split_fingerprint: str | None = None,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> BinaryEvaluationResult:
    """Validate inputs and compute complete approved binary evaluation metrics."""
    allowed_dev_scopes = {
        EvaluationScope.DEVELOPMENT_CV_FOLD.value,
        EvaluationScope.DEVELOPMENT_CV_OOF.value,
    }
    if evaluation_scope not in allowed_dev_scopes:
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            f"Phase 7 permits only development CV evaluation scopes {sorted(allowed_dev_scopes)}; got {evaluation_scope!r}.",
        )
    if evaluation_scope == EvaluationScope.DEVELOPMENT_CV_FOLD.value:
        if isinstance(fold_index, bool) or not isinstance(fold_index, int) or not (0 <= fold_index <= 4):
            raise MetricValidationError(
                MetricErrorCode.INVALID_FOLD_IDENTIFIER,
                f"fold_index must be int in 0..4 for development_cv_fold; got {fold_index!r}.",
            )
    elif fold_index is not None:
        raise MetricValidationError(
            MetricErrorCode.INVALID_FOLD_IDENTIFIER,
            "fold_index must be None for development_cv_oof.",
        )

    validated = validate_metric_inputs(
        y_true=y_true,
        y_pred=y_pred,
        y_proba=y_proba,
        classes=classes,
        y_prob_positive=y_prob_positive,
        expected_sample_count=expected_sample_count,
        decision_threshold=decision_threshold,
        derive_predictions_from_probabilities=derive_predictions_from_probabilities,
        row_sum_tolerance=row_sum_tolerance,
    )

    cm = compute_binary_confusion_matrix(validated.y_true, validated.y_pred)
    cls_metrics, cls_reasons = compute_binary_classification_metrics(cm)
    disc_metrics, disc_reasons = compute_discrimination_metrics(validated.y_true, validated.y_prob_positive)
    brier = compute_brier_score(validated.y_true, validated.y_prob_positive)
    cal = compute_calibration_diagnostics(validated.y_true, validated.y_prob_positive, num_bins=10)

    all_metrics: dict[str, float | None] = {
        "auroc": disc_metrics["auroc"],
        "average_precision": disc_metrics["average_precision"],
        "accuracy": cls_metrics["accuracy"],
        "balanced_accuracy": cls_metrics["balanced_accuracy"],
        "precision": cls_metrics["precision"],
        "recall": cls_metrics["recall"],
        "specificity": cls_metrics["specificity"],
        "f1": cls_metrics["f1"],
        "brier_score": brier,
    }
    all_reasons = {**disc_reasons, **cls_reasons}

    # Ensure zero NaN/Inf escape into structured outputs
    for m_name, m_val in all_metrics.items():
        if m_val is not None and not math.isfinite(m_val):
            raise MetricValidationError(
                MetricErrorCode.INVALID_PROBABILITY_VALUES,
                f"Computed non-finite metric value for {m_name!r}.",
                safe_context={"metric_name": m_name},
            )

    return BinaryEvaluationResult(
        evaluation_scope=evaluation_scope,
        evaluation_protocol_version=EXPECTED_EVALUATION_PROTOCOL_VERSION,
        metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
        fold_index=fold_index,
        sample_count=validated.sample_count,
        positive_count=validated.positive_count,
        negative_count=validated.negative_count,
        decision_threshold=validated.decision_threshold,
        threshold_rule=validated.threshold_rule,
        prediction_source=validated.prediction_source,
        metrics=all_metrics,
        confusion_matrix=cm,
        calibration_summary=cal,
        undefined_metric_reasons=all_reasons,
        split_fingerprint=split_fingerprint,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )
