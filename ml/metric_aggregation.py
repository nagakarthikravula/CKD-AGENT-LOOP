"""Grouped cross-validation metric aggregation & pooled OOF evaluation (Phase 7).

Preserves Phase 5 protocol identities (`v2-sgkf5-dev-1.0`, `v2-train-pipeline-1.0`,
`m1-split-fingerprint-v1`) and Phase 3/2.1 statistical conventions (`population_ddof_0`,
explicit `defined_fold_count`, separated `FoldSummaryMetrics` vs `development_cv_oof`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

import numpy as np

from ml.contracts_proposal import EvaluationScope, FoldSummaryMetrics
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricErrorCode,
    MetricValidationError,
    validate_binary_labels,
)
from ml.metrics import (
    APPROVED_SCALAR_METRIC_KEYS,
    METRIC_DEFINITION_PROTOCOL_VERSION,
    RESEARCH_PROVENANCE_MODE,
    BinaryEvaluationResult,
    evaluate_binary_predictions,
)

CV_PROTOCOL_VERSION = "v2-sgkf5-dev-1.0"
EXPECTED_FOLD_COUNT = 5
FOLD_STD_CONVENTION = "population_ddof_0"


@dataclass(frozen=True)
class AggregatedMetricSummary:
    """Fold-level summary statistics (arithmetic mean + population ddof=0 std) for one metric."""

    metric_name: str
    fold_count: int
    defined_fold_count: int
    undefined_fold_ids: tuple[int, ...]
    mean: float | None
    std: float | None
    std_convention: str
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "fold_count": self.fold_count,
            "defined_fold_count": self.defined_fold_count,
            "undefined_fold_ids": list(self.undefined_fold_ids),
            "mean": self.mean,
            "std": self.std,
            "std_convention": self.std_convention,
            "status": self.status,
        }


@dataclass(frozen=True)
class GroupedCVAggregationResult:
    """Complete 5-fold grouped CV aggregation result (distinct from pooled OOF)."""

    cv_protocol_version: str
    evaluation_protocol_version: str
    metric_definition_protocol_version: str
    fold_count: int
    fold_ids: tuple[int, ...]
    total_sample_count: int
    total_positive_count: int
    total_negative_count: int
    decision_threshold: float
    std_convention: str
    split_fingerprint: str | None
    is_complete_cv_result: bool
    eligible_for_cv_reporting: bool
    metric_summaries: Mapping[str, AggregatedMetricSummary]
    diagnostic_summaries: Mapping[str, AggregatedMetricSummary]
    summed_confusion_matrix: Mapping[str, int]
    provenance_mode: str = RESEARCH_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != RESEARCH_PROVENANCE_MODE:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "GroupedCVAggregationResult cannot claim production lineage eligibility.",
            )
        object.__setattr__(self, "metric_summaries", MappingProxyType(dict(self.metric_summaries)))
        object.__setattr__(self, "diagnostic_summaries", MappingProxyType(dict(self.diagnostic_summaries)))
        object.__setattr__(self, "summed_confusion_matrix", MappingProxyType(dict(self.summed_confusion_matrix)))

    def to_contracts_proposal_fold_summary(self) -> FoldSummaryMetrics:
        """Convert to Member 1 proposed Phase 2.1 FoldSummaryMetrics contract."""
        return FoldSummaryMetrics(
            evaluation_protocol_version=self.evaluation_protocol_version,
            fold_count=self.fold_count,
            auroc_mean=self.metric_summaries["auroc"].mean,
            auroc_std=self.metric_summaries["auroc"].std,
            average_precision_mean=self.metric_summaries["average_precision"].mean,
            average_precision_std=self.metric_summaries["average_precision"].std,
            brier_score_mean=self.metric_summaries["brier_score"].mean,
            brier_score_std=self.metric_summaries["brier_score"].std,
        )

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "cv_protocol_version": self.cv_protocol_version,
            "evaluation_protocol_version": self.evaluation_protocol_version,
            "metric_definition_protocol_version": self.metric_definition_protocol_version,
            "fold_count": self.fold_count,
            "fold_ids": list(self.fold_ids),
            "total_sample_count": self.total_sample_count,
            "total_positive_count": self.total_positive_count,
            "total_negative_count": self.total_negative_count,
            "decision_threshold": self.decision_threshold,
            "std_convention": self.std_convention,
            "split_fingerprint": self.split_fingerprint,
            "is_complete_cv_result": self.is_complete_cv_result,
            "eligible_for_cv_reporting": self.eligible_for_cv_reporting,
            "metric_summaries": {k: v.to_dict() for k, v in self.metric_summaries.items()},
            "diagnostic_summaries": {k: v.to_dict() for k, v in self.diagnostic_summaries.items()},
            "summed_confusion_matrix": dict(self.summed_confusion_matrix),
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def evaluate_fold_predictions(
    *,
    fold_id: int,
    y_true: Any,
    y_pred: Any = None,
    y_proba: Any = None,
    classes: Any = None,
    y_prob_positive: Any = None,
    expected_held_out_count: int | None = None,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
    derive_predictions_from_probabilities: bool = False,
    split_fingerprint: str | None = None,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> BinaryEvaluationResult:
    """Evaluate supplied held-out predictions & probabilities for one grouped fold (zero model fitting)."""
    return evaluate_binary_predictions(
        y_true=y_true,
        y_pred=y_pred,
        y_proba=y_proba,
        classes=classes,
        y_prob_positive=y_prob_positive,
        expected_sample_count=expected_held_out_count,
        decision_threshold=decision_threshold,
        derive_predictions_from_probabilities=derive_predictions_from_probabilities,
        evaluation_scope=EvaluationScope.DEVELOPMENT_CV_FOLD.value,
        fold_index=fold_id,
        split_fingerprint=split_fingerprint,
        row_sum_tolerance=row_sum_tolerance,
    )


def _summarize_metric_series(
    *,
    metric_name: str,
    fold_pairs: list[tuple[int, float | None]],
    expected_fold_count: int,
) -> AggregatedMetricSummary:
    defined_vals = [val for _, val in fold_pairs if val is not None]
    undef_ids = tuple(fid for fid, val in fold_pairs if val is None)
    def_cnt = len(defined_vals)

    if len(fold_pairs) == expected_fold_count and def_cnt == expected_fold_count and not undef_ids:
        arr = np.asarray(defined_vals, dtype=np.float64)
        mean_v = float(np.mean(arr))
        std_v = float(np.std(arr, ddof=0))
        if not (math.isfinite(mean_v) and math.isfinite(std_v)):
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                f"Non-finite aggregate computed for metric {metric_name!r}.",
                safe_context={"metric_name": metric_name},
            )
        status = "DEFINED_ALL_5_FOLDS"
    else:
        mean_v = None
        std_v = None
        status = "INCOMPLETE_FOLD_COLLECTION" if len(fold_pairs) != expected_fold_count else "UNDEFINED_IN_ONE_OR_MORE_FOLDS"

    return AggregatedMetricSummary(
        metric_name=metric_name,
        fold_count=len(fold_pairs),
        defined_fold_count=def_cnt,
        undefined_fold_ids=undef_ids,
        mean=mean_v,
        std=std_v,
        std_convention=FOLD_STD_CONVENTION,
        status=status,
    )


def _validate_fold_result_sequence(
    fold_results: Sequence[BinaryEvaluationResult],
    *,
    expected_n_splits: int,
    expected_cv_protocol_version: str,
    expected_split_fingerprint: str | None,
    require_complete_5_folds: bool,
) -> list[BinaryEvaluationResult]:
    if not isinstance(fold_results, Sequence) or isinstance(fold_results, (str, bytes)):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "fold_results must be a sequence of BinaryEvaluationResult instances.",
        )
    if len(fold_results) == 0:
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            "fold_results cannot be empty.",
        )
    if require_complete_5_folds and len(fold_results) != expected_n_splits:
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            f"Grouped CV aggregation strictly requires {expected_n_splits} fold results; got {len(fold_results)}.",
            safe_context={"expected_count": expected_n_splits, "observed_count": len(fold_results)},
        )

    seen_ids: set[int] = set()
    ref_threshold: float | None = None
    ref_metric_proto: str | None = None
    ref_pred_source: str | None = None
    ref_split_fp: str | None = expected_split_fingerprint

    for item in fold_results:
        if not isinstance(item, BinaryEvaluationResult):
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "Every fold result must be a validated BinaryEvaluationResult.",
            )
        if item.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_FOLD.value:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                f"Expected fold evaluation scope 'development_cv_fold', got {item.evaluation_scope!r}.",
            )
        if item.evaluation_protocol_version != expected_cv_protocol_version:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                f"Evaluation protocol mismatch: expected {expected_cv_protocol_version!r}, got {item.evaluation_protocol_version!r}.",
            )
        if item.fold_index is None or not (0 <= item.fold_index < expected_n_splits):
            raise MetricValidationError(
                MetricErrorCode.INVALID_FOLD_IDENTIFIER,
                f"Fold index must be in 0..{expected_n_splits - 1}; got {item.fold_index!r}.",
            )
        if item.fold_index in seen_ids:
            raise MetricValidationError(
                MetricErrorCode.DUPLICATE_FOLD_RESULT,
                f"Duplicate fold_index={item.fold_index} detected in fold_results.",
                safe_context={"fold_id": item.fold_index},
            )
        seen_ids.add(item.fold_index)

        if ref_threshold is None:
            ref_threshold = item.decision_threshold
        elif item.decision_threshold != ref_threshold:
            raise MetricValidationError(
                MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
                "Inconsistent decision_threshold across fold results.",
            )

        if ref_metric_proto is None:
            ref_metric_proto = item.metric_definition_protocol_version
        elif item.metric_definition_protocol_version != ref_metric_proto:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "Inconsistent metric_definition_protocol_version across fold results.",
            )

        if ref_pred_source is None:
            ref_pred_source = item.prediction_source
        elif item.prediction_source != ref_pred_source:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "Mixed prediction_source semantics across fold results.",
            )

        if item.split_fingerprint is not None:
            if ref_split_fp is None:
                ref_split_fp = item.split_fingerprint
            elif item.split_fingerprint != ref_split_fp:
                raise MetricValidationError(
                    MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                    "Inconsistent split_fingerprint detected across fold results.",
                )
        elif expected_split_fingerprint is not None:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                "Fold result missing expected split_fingerprint.",
            )

        for mk in APPROVED_SCALAR_METRIC_KEYS:
            if mk not in item.metrics:
                raise MetricValidationError(
                    MetricErrorCode.MISSING_REQUIRED_METRIC,
                    f"Fold {item.fold_index} missing required metric {mk!r}.",
                    safe_context={"metric_name": mk, "fold_id": item.fold_index},
                )

    if require_complete_5_folds and seen_ids != set(range(expected_n_splits)):
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            f"Expected complete fold IDs {list(range(expected_n_splits))}, got {sorted(seen_ids)}.",
        )

    # Canonical sort by fold_index guarantees fold-collection order invariance
    return sorted(fold_results, key=lambda r: int(r.fold_index))  # type: ignore[arg-type]


def aggregate_grouped_cv_metrics(
    fold_results: Sequence[BinaryEvaluationResult],
    *,
    expected_n_splits: int = EXPECTED_FOLD_COUNT,
    expected_cv_protocol_version: str = CV_PROTOCOL_VERSION,
    expected_split_fingerprint: str | None = None,
) -> GroupedCVAggregationResult:
    """Strictly aggregate 5 validated grouped fold results using unweighted arithmetic mean & ddof=0 std."""
    if isinstance(expected_n_splits, bool) or not isinstance(expected_n_splits, int) or expected_n_splits != EXPECTED_FOLD_COUNT:
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            f"Approved v2-sgkf5-dev-1.0 strictly enforces expected_n_splits={EXPECTED_FOLD_COUNT}; got {expected_n_splits!r}.",
            safe_context={"expected_count": EXPECTED_FOLD_COUNT},
        )
    ordered = _validate_fold_result_sequence(
        fold_results,
        expected_n_splits=expected_n_splits,
        expected_cv_protocol_version=expected_cv_protocol_version,
        expected_split_fingerprint=expected_split_fingerprint,
        require_complete_5_folds=True,
    )

    metric_summaries: dict[str, AggregatedMetricSummary] = {}
    for m_key in APPROVED_SCALAR_METRIC_KEYS:
        pairs = [(int(r.fold_index), r.metrics[m_key]) for r in ordered]  # type: ignore[arg-type]
        metric_summaries[m_key] = _summarize_metric_series(
            metric_name=m_key,
            fold_pairs=pairs,
            expected_fold_count=expected_n_splits,
        )

    diag_summaries: dict[str, AggregatedMetricSummary] = {}
    for d_key in ("expected_calibration_error", "maximum_calibration_error"):
        pairs = [(int(r.fold_index), float(r.calibration_summary[d_key])) for r in ordered]  # type: ignore[arg-type]
        diag_summaries[d_key] = _summarize_metric_series(
            metric_name=d_key,
            fold_pairs=pairs,
            expected_fold_count=expected_n_splits,
        )

    sum_cm = {
        k: sum(int(r.confusion_matrix[k]) for r in ordered)
        for k in ("tn", "fp", "fn", "tp")
    }

    split_fps = [r.split_fingerprint for r in ordered if r.split_fingerprint is not None]
    resolved_fp = split_fps[0] if split_fps else expected_split_fingerprint

    return GroupedCVAggregationResult(
        cv_protocol_version=expected_cv_protocol_version,
        evaluation_protocol_version=ordered[0].evaluation_protocol_version,
        metric_definition_protocol_version=ordered[0].metric_definition_protocol_version,
        fold_count=len(ordered),
        fold_ids=tuple(int(r.fold_index) for r in ordered),  # type: ignore[misc]
        total_sample_count=sum(r.sample_count for r in ordered),
        total_positive_count=sum(r.positive_count for r in ordered),
        total_negative_count=sum(r.negative_count for r in ordered),
        decision_threshold=ordered[0].decision_threshold,
        std_convention=FOLD_STD_CONVENTION,
        split_fingerprint=resolved_fp,
        is_complete_cv_result=True,
        eligible_for_cv_reporting=True,
        metric_summaries=metric_summaries,
        diagnostic_summaries=diag_summaries,
        summed_confusion_matrix=sum_cm,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )


def summarize_partial_folds_diagnostic(
    fold_results: Sequence[BinaryEvaluationResult],
    *,
    expected_n_splits: int = EXPECTED_FOLD_COUNT,
    expected_cv_protocol_version: str = CV_PROTOCOL_VERSION,
    expected_split_fingerprint: str | None = None,
) -> GroupedCVAggregationResult:
    """Explicitly non-eligible partial diagnostic summary when fewer than 5 folds are provided (Section 24)."""
    if isinstance(expected_n_splits, bool) or not isinstance(expected_n_splits, int) or expected_n_splits != EXPECTED_FOLD_COUNT:
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            f"Partial diagnostic summary strictly preserves expected_n_splits={EXPECTED_FOLD_COUNT}; got {expected_n_splits!r}.",
            safe_context={"expected_count": EXPECTED_FOLD_COUNT},
        )
    ordered = _validate_fold_result_sequence(
        fold_results,
        expected_n_splits=expected_n_splits,
        expected_cv_protocol_version=expected_cv_protocol_version,
        expected_split_fingerprint=expected_split_fingerprint,
        require_complete_5_folds=False,
    )
    if len(ordered) == expected_n_splits:
        return aggregate_grouped_cv_metrics(
            ordered,
            expected_n_splits=expected_n_splits,
            expected_cv_protocol_version=expected_cv_protocol_version,
            expected_split_fingerprint=expected_split_fingerprint,
        )

    metric_summaries = {
        m_key: _summarize_metric_series(
            metric_name=m_key,
            fold_pairs=[(int(r.fold_index), r.metrics[m_key]) for r in ordered],  # type: ignore[arg-type]
            expected_fold_count=expected_n_splits,
        )
        for m_key in APPROVED_SCALAR_METRIC_KEYS
    }
    diag_summaries = {
        d_key: _summarize_metric_series(
            metric_name=d_key,
            fold_pairs=[(int(r.fold_index), float(r.calibration_summary[d_key])) for r in ordered],  # type: ignore[arg-type]
            expected_fold_count=expected_n_splits,
        )
        for d_key in ("expected_calibration_error", "maximum_calibration_error")
    }
    sum_cm = {
        k: sum(int(r.confusion_matrix[k]) for r in ordered)
        for k in ("tn", "fp", "fn", "tp")
    }
    split_fps = [r.split_fingerprint for r in ordered if r.split_fingerprint is not None]
    resolved_fp = split_fps[0] if split_fps else expected_split_fingerprint

    return GroupedCVAggregationResult(
        cv_protocol_version=expected_cv_protocol_version,
        evaluation_protocol_version=ordered[0].evaluation_protocol_version,
        metric_definition_protocol_version=ordered[0].metric_definition_protocol_version,
        fold_count=len(ordered),
        fold_ids=tuple(int(r.fold_index) for r in ordered),  # type: ignore[misc]
        total_sample_count=sum(r.sample_count for r in ordered),
        total_positive_count=sum(r.positive_count for r in ordered),
        total_negative_count=sum(r.negative_count for r in ordered),
        decision_threshold=ordered[0].decision_threshold,
        std_convention=FOLD_STD_CONVENTION,
        split_fingerprint=resolved_fp,
        is_complete_cv_result=False,
        eligible_for_cv_reporting=False,
        metric_summaries=metric_summaries,
        diagnostic_summaries=diag_summaries,
        summed_confusion_matrix=sum_cm,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )


@dataclass(frozen=True)
class OOFAndCVEvaluationBundle:
    """Combined development_cv_oof pooled evaluation and optional 5-fold FoldSummaryMetrics bundle."""

    pooled_oof_evaluation: BinaryEvaluationResult
    grouped_cv_aggregation: GroupedCVAggregationResult | None
    oof_row_count: int
    unique_oof_row_count: int
    canonical_reordered: bool
    split_fingerprint: str | None
    patient_overlap_checked_by_upstream_split: bool
    provenance_mode: str = RESEARCH_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != RESEARCH_PROVENANCE_MODE:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "OOFAndCVEvaluationBundle cannot claim production lineage eligibility.",
            )

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "pooled_oof_evaluation": self.pooled_oof_evaluation.to_sanitized_dict(),
            "grouped_cv_aggregation": (
                self.grouped_cv_aggregation.to_sanitized_dict()
                if self.grouped_cv_aggregation is not None
                else None
            ),
            "oof_row_count": self.oof_row_count,
            "unique_oof_row_count": self.unique_oof_row_count,
            "canonical_reordered": self.canonical_reordered,
            "split_fingerprint": self.split_fingerprint,
            "patient_overlap_checked_by_upstream_split": self.patient_overlap_checked_by_upstream_split,
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def evaluate_aligned_oof_predictions(
    *,
    y_true: Any,
    oof_row_indices: Any,
    y_pred: Any = None,
    y_proba: Any = None,
    classes: Any = None,
    y_prob_positive: Any = None,
    expected_total_rows: int | None = None,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
    derive_predictions_from_probabilities: bool = False,
    expected_split_fingerprint: str | None = None,
    fold_results: Sequence[BinaryEvaluationResult] | None = None,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> OOFAndCVEvaluationBundle:
    """Validate complete unique OOF row coverage 0..N-1, canonically align, and evaluate pooled OOF scope."""
    if oof_row_indices is None:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "oof_row_indices is required for aligned OOF evaluation.",
        )

    try:
        idx_arr_obj = np.asarray(oof_row_indices, dtype=object)
    except Exception:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "oof_row_indices could not be parsed as a 1D index sequence.",
        ) from None
    if idx_arr_obj.ndim != 1 or idx_arr_obj.shape[0] == 0:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "oof_row_indices must be a non-empty 1D index array.",
        )

    idx_list: list[int] = []
    for x in idx_arr_obj.tolist():
        if isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, np.integer)):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "oof_row_indices must contain strict integers only.",
            )
        idx_list.append(int(x))

    n_rows = len(idx_list) if expected_total_rows is None else int(expected_total_rows)
    if len(idx_list) != n_rows:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            f"OOF row count {len(idx_list)} mismatches expected total rows {n_rows}.",
            safe_context={"expected_count": n_rows, "observed_count": len(idx_list)},
        )
    idx_set = set(idx_list)
    if len(idx_set) != n_rows:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Duplicate OOF row indices detected.",
            safe_context={"expected_count": n_rows, "observed_count": len(idx_set)},
        )
    if idx_set != set(range(n_rows)):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            f"OOF row indices do not form exhaustive coverage 0..{n_rows - 1}.",
            safe_context={"expected_count": n_rows},
        )

    # First validate inputs cleanly in supplied order, then canonically sort to 0..N-1 without mutating caller inputs
    from ml.metric_validation import validate_metric_inputs

    validated = validate_metric_inputs(
        y_true=y_true,
        y_pred=y_pred,
        y_proba=y_proba,
        classes=classes,
        y_prob_positive=y_prob_positive,
        expected_sample_count=n_rows,
        decision_threshold=decision_threshold,
        derive_predictions_from_probabilities=derive_predictions_from_probabilities,
        row_sum_tolerance=row_sum_tolerance,
    )

    order = np.argsort(np.asarray(idx_list, dtype=np.int64))
    y_t_canon = validated.y_true[order]
    y_p_canon = validated.y_pred[order]
    p_canon = validated.y_prob_positive[order]

    pooled_res = evaluate_binary_predictions(
        y_true=y_t_canon,
        y_pred=y_p_canon if y_pred is not None else None,
        y_prob_positive=p_canon,
        expected_sample_count=n_rows,
        decision_threshold=decision_threshold,
        derive_predictions_from_probabilities=derive_predictions_from_probabilities,
        evaluation_scope=EvaluationScope.DEVELOPMENT_CV_OOF.value,
        fold_index=None,
        split_fingerprint=expected_split_fingerprint,
    )

    agg_res: GroupedCVAggregationResult | None = None
    if fold_results is not None:
        agg_res = aggregate_grouped_cv_metrics(
            fold_results,
            expected_split_fingerprint=expected_split_fingerprint,
        )
        if agg_res.total_sample_count != n_rows:
            raise MetricValidationError(
                MetricErrorCode.SAMPLE_COUNT_MISMATCH,
                f"Summed fold sample count ({agg_res.total_sample_count}) != pooled OOF sample count ({n_rows}).",
            )
        if dict(agg_res.summed_confusion_matrix) != dict(pooled_res.confusion_matrix):
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "Summed fold confusion matrix disagrees with pooled OOF confusion matrix.",
            )

    return OOFAndCVEvaluationBundle(
        pooled_oof_evaluation=pooled_res,
        grouped_cv_aggregation=agg_res,
        oof_row_count=n_rows,
        unique_oof_row_count=len(idx_set),
        canonical_reordered=not np.array_equal(np.asarray(idx_list, dtype=np.int64), np.arange(n_rows, dtype=np.int64)),
        split_fingerprint=expected_split_fingerprint or (agg_res.split_fingerprint if agg_res is not None else None),
        patient_overlap_checked_by_upstream_split=False,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )


def evaluate_verified_split_oof_predictions(
    *,
    dataset_context: Any,
    split_collection: Any,
    oof_row_indices: Any,
    y_true: Any,
    y_pred: Any = None,
    y_proba: Any = None,
    classes: Any = None,
    y_prob_positive: Any = None,
    fold_results: Sequence[BinaryEvaluationResult],
    per_fold_held_out_indices: Mapping[int, Sequence[int] | np.ndarray] | None = None,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
    derive_predictions_from_probabilities: bool = False,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> OOFAndCVEvaluationBundle:
    """Strict Phase 8 OOF & CV aggregation bound to genuinely re-validated split + dataset context (P7-OBS-04)."""
    from ml.cross_validation import GroupedCVSplitCollection, validate_grouped_cv_splits
    from ml.research_dataset import ResearchDatasetContext

    if not isinstance(dataset_context, ResearchDatasetContext) or not isinstance(split_collection, GroupedCVSplitCollection):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Verified OOF evaluation requires valid ResearchDatasetContext and GroupedCVSplitCollection.",
        )

    try:
        split_diag = validate_grouped_cv_splits(split_collection, dataset_context=dataset_context)
    except Exception as exc:
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            f"Upstream split validation failed: {exc}",
        ) from None

    if not split_diag.get("zero_patient_overlap_all_folds") or not split_diag.get("zero_row_overlap_all_folds"):
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            "Split validation did not establish zero patient and row overlap.",
        )

    n_rows = int(len(dataset_context.X))
    bundle = evaluate_aligned_oof_predictions(
        y_true=y_true,
        oof_row_indices=oof_row_indices,
        y_pred=y_pred,
        y_proba=y_proba,
        classes=classes,
        y_prob_positive=y_prob_positive,
        expected_total_rows=n_rows,
        decision_threshold=decision_threshold,
        derive_predictions_from_probabilities=derive_predictions_from_probabilities,
        expected_split_fingerprint=split_collection.split_fingerprint,
        fold_results=fold_results,
        row_sum_tolerance=row_sum_tolerance,
    )

    # Enforce canonical y_true exact identity against validated dataset_context.y
    expected_y = dataset_context.y.to_numpy(dtype=np.int64, copy=False)
    idx_arr = np.asarray(oof_row_indices, dtype=np.int64)
    order = np.argsort(idx_arr)
    supplied_y = validate_binary_labels(y_true, label_role="y_true", expected_sample_count=n_rows)[order]
    if not np.array_equal(supplied_y, expected_y):
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            "Supplied OOF y_true does not align with validated dataset_context.y.",
        )

    # Verify per-fold indices, sample counts, and target counts against validated splits
    fold_by_id = {int(f.fold_id): f for f in split_collection.folds}
    for fr in fold_results:
        fid = int(fr.fold_id) if hasattr(fr, "fold_id") else int(fr.fold_index)  # type: ignore[arg-type]
        if fid not in fold_by_id:
            raise MetricValidationError(
                MetricErrorCode.INVALID_FOLD_IDENTIFIER,
                f"Fold {fid} does not exist in validated split_collection.",
            )
        sp_fold = fold_by_id[fid]
        exp_ho = sp_fold.held_out_indices
        if fr.sample_count != len(exp_ho):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                f"Fold {fid} sample_count {fr.sample_count} mismatches split held-out count {len(exp_ho)}.",
                safe_context={"fold_id": fid, "expected_count": int(len(exp_ho)), "observed_count": fr.sample_count},
            )
        exp_pos = int(np.sum(expected_y[exp_ho] == 1))
        if fr.positive_count != exp_pos:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} positive_count {fr.positive_count} mismatches split held-out positives {exp_pos}.",
                safe_context={"fold_id": fid},
            )
        if per_fold_held_out_indices is not None:
            if fid not in per_fold_held_out_indices:
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    f"Missing per_fold_held_out_indices entry for fold {fid}.",
                    safe_context={"fold_id": fid},
                )
            supplied_ho = np.asarray(per_fold_held_out_indices[fid], dtype=np.int64)
            if not np.array_equal(supplied_ho, exp_ho):
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    f"Supplied held-out positions for fold {fid} mismatch validated split held_out_indices.",
                    safe_context={"fold_id": fid},
                )

    return OOFAndCVEvaluationBundle(
        pooled_oof_evaluation=bundle.pooled_oof_evaluation,
        grouped_cv_aggregation=bundle.grouped_cv_aggregation,
        oof_row_count=bundle.oof_row_count,
        unique_oof_row_count=bundle.unique_oof_row_count,
        canonical_reordered=bundle.canonical_reordered,
        split_fingerprint=split_collection.split_fingerprint,
        patient_overlap_checked_by_upstream_split=True,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )


def assemble_and_evaluate_trusted_oof_from_records(
    *,
    dataset_context: Any,
    split_collection: Any,
    fold_records: Sequence[Any],
    expected_config_fingerprint: str,
    expected_effective_config_sha256: str,
    expected_fold_resolved_fingerprint: str | None = None,
    expected_fold_identities: Mapping[int, Any] | None = None,
    allow_synthetic_nonfitting_test: bool = False,
    external_prediction_override: Any = None,
) -> tuple[OOFAndCVEvaluationBundle, list[BinaryEvaluationResult]]:
    """Trusted P8-OBS-05 / P8-A15-05 OOF assembler consuming 5 immutable TrustedFoldPredictionRecord instances directly.

    - Rejects any caller-supplied external_prediction_override (no external array bypass).
    - Revalidates grouped splits & dataset_context via validate_grouped_cv_splits.
    - Verifies per-fold expected identity correspondence (requested, fold_resolved, effective, held_out positions).
    - Requires non-null verified fold_resolved_fingerprint for genuine execution records.
    """
    from ml.cross_validation import GroupedCVSplitCollection, validate_grouped_cv_splits
    from ml.research_dataset import ResearchDatasetContext
    from ml.training_results import ExpectedFoldIdentity, TrustedFoldPredictionRecord

    if external_prediction_override is not None:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Trusted OOF assembly prohibits caller-supplied external prediction arrays.",
        )
    if not isinstance(dataset_context, ResearchDatasetContext) or not isinstance(split_collection, GroupedCVSplitCollection):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Trusted OOF assembly requires valid ResearchDatasetContext and GroupedCVSplitCollection.",
        )
    if not isinstance(fold_records, Sequence) or isinstance(fold_records, (str, bytes)) or len(fold_records) != EXPECTED_FOLD_COUNT:
        raise MetricValidationError(
            MetricErrorCode.INCOMPLETE_FOLD_COLLECTION,
            f"Trusted OOF assembly strictly requires {EXPECTED_FOLD_COUNT} fold prediction records.",
            safe_context={"expected_count": EXPECTED_FOLD_COUNT},
        )

    try:
        split_diag = validate_grouped_cv_splits(split_collection, dataset_context=dataset_context)
    except Exception as exc:
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            f"Upstream split validation failed: {exc}",
        ) from None

    if not split_diag.get("zero_patient_overlap_all_folds") or not split_diag.get("zero_row_overlap_all_folds"):
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            "Split validation failed zero patient or row overlap.",
        )

    n_rows = int(len(dataset_context.X))
    expected_y = dataset_context.y.to_numpy(dtype=np.int64, copy=False)
    fold_by_id = {int(f.fold_id): f for f in split_collection.folds}

    if expected_fold_identities is not None:
        if (
            not isinstance(expected_fold_identities, Mapping)
            or set(expected_fold_identities.keys()) != set(range(EXPECTED_FOLD_COUNT))
        ):
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                "expected_fold_identities must provide canonical entries for folds 0..4.",
            )
        for exp_fid in range(EXPECTED_FOLD_COUNT):
            exp_obj = expected_fold_identities[exp_fid]
            if not isinstance(exp_obj, ExpectedFoldIdentity) or exp_obj.fold_id != exp_fid:
                raise MetricValidationError(
                    MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                    "Invalid ExpectedFoldIdentity entry.",
                    safe_context={"fold_id": exp_fid},
                )
            exp_split_ho = tuple(int(x) for x in fold_by_id[exp_fid].held_out_indices.tolist())
            if (
                exp_obj.dataset_canonical_fingerprint != dataset_context.canonical_dataset_fingerprint
                or exp_obj.split_fingerprint != split_collection.split_fingerprint
                or exp_obj.ordered_held_out_indices != exp_split_ho
            ):
                raise MetricValidationError(
                    MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                    f"ExpectedFoldIdentity[{exp_fid}] disagrees with validated dataset/split.",
                    safe_context={"fold_id": exp_fid},
                )
    elif not allow_synthetic_nonfitting_test:
        if (
            not isinstance(expected_fold_resolved_fingerprint, str)
            or len(expected_fold_resolved_fingerprint) != 64
        ):
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                "Trusted OOF assembly requires expected_fold_identities or a non-null fold_resolved_fingerprint.",
            )

    assignment_counts = np.zeros(n_rows, dtype=np.int64)
    oof_probs = np.full(n_rows, np.nan, dtype=np.float64)
    oof_preds = np.full(n_rows, -1, dtype=np.int64)

    seen_folds: set[int] = set()
    ref_pred_source: str | None = None
    ordered_records: dict[int, TrustedFoldPredictionRecord] = {}

    for rec in fold_records:
        if not isinstance(rec, TrustedFoldPredictionRecord):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "Every element of fold_records must be a TrustedFoldPredictionRecord instance.",
            )
        rec.verify_integrity(allow_synthetic_nonfitting_test=allow_synthetic_nonfitting_test)
        fid = rec.fold_id
        if fid not in fold_by_id:
            raise MetricValidationError(
                MetricErrorCode.INVALID_FOLD_IDENTIFIER,
                f"Fold identifier {fid} missing from validated split_collection.",
                safe_context={"fold_id": fid},
            )
        if fid in seen_folds:
            raise MetricValidationError(
                MetricErrorCode.DUPLICATE_FOLD_RESULT,
                f"Duplicate fold_id={fid} in fold_records.",
                safe_context={"fold_id": fid},
            )
        seen_folds.add(fid)

        if expected_fold_identities is not None:
            exp_id = expected_fold_identities[fid]
            exp_dataset_fp = exp_id.dataset_canonical_fingerprint
            exp_split_fp = exp_id.split_fingerprint
            exp_req_fp = exp_id.requested_config_fingerprint
            exp_eff_sha = exp_id.effective_config_sha256
            exp_fold_fp: str | None = exp_id.fold_resolved_fingerprint
            exp_pred_src: str | None = exp_id.prediction_source
            exp_ho_indices = exp_id.ordered_held_out_indices
        else:
            exp_dataset_fp = dataset_context.canonical_dataset_fingerprint
            exp_split_fp = split_collection.split_fingerprint
            exp_req_fp = expected_config_fingerprint
            exp_eff_sha = expected_effective_config_sha256
            exp_fold_fp = expected_fold_resolved_fingerprint
            exp_pred_src = None
            exp_ho_indices = tuple(int(x) for x in fold_by_id[fid].held_out_indices.tolist())

        if rec.dataset_canonical_fingerprint != exp_dataset_fp:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} record dataset fingerprint mismatches expected identity.",
                safe_context={"fold_id": fid},
            )
        if rec.split_fingerprint != exp_split_fp:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} record split fingerprint mismatches expected identity.",
                safe_context={"fold_id": fid},
            )
        if rec.requested_config_fingerprint != exp_req_fp:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} requested_config_fingerprint mismatch.",
                safe_context={"fold_id": fid},
            )
        if rec.effective_config_sha256 != exp_eff_sha:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} effective_config_sha256 mismatch.",
                safe_context={"fold_id": fid},
            )
        if rec.fold_resolved_fingerprint != exp_fold_fp:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} fold_resolved_fingerprint mismatch.",
                safe_context={"fold_id": fid},
            )
        if not allow_synthetic_nonfitting_test and rec.fold_resolved_fingerprint is None:
            raise MetricValidationError(
                MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                f"Fold {fid} genuine record cannot have null fold_resolved_fingerprint.",
                safe_context={"fold_id": fid},
            )
        if exp_pred_src is not None and rec.prediction_source != exp_pred_src:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                f"Fold {fid} prediction_source mismatches expected identity.",
                safe_context={"fold_id": fid},
            )
        if ref_pred_source is None:
            ref_pred_source = rec.prediction_source
        elif rec.prediction_source != ref_pred_source:
            raise MetricValidationError(
                MetricErrorCode.INVALID_AGGREGATION_INPUT,
                "Inconsistent prediction_source across trusted fold records.",
                safe_context={"fold_id": fid},
            )

        if rec.ordered_held_out_indices != exp_ho_indices:
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                f"Fold {fid} ordered_held_out_indices diverge from validated split held_out_indices.",
                safe_context={"fold_id": fid},
            )

        # Assign predictions into canonical 0..N-1 OOF slots rejecting duplicates & out-of-range
        for pos_idx, prob_val, pred_val in zip(
            rec.ordered_held_out_indices, rec.ordered_y_prob_positive, rec.ordered_y_pred
        ):
            if pos_idx < 0 or pos_idx >= n_rows:
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    f"Out-of-range row position {pos_idx} in fold {fid}.",
                    safe_context={"fold_id": fid},
                )
            if assignment_counts[pos_idx] != 0:
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    f"Duplicate OOF row assignment at index {pos_idx}.",
                    safe_context={"fold_id": fid},
                )
            assignment_counts[pos_idx] = 1
            oof_probs[pos_idx] = prob_val
            oof_preds[pos_idx] = pred_val

        ordered_records[fid] = rec

    if seen_folds != set(range(EXPECTED_FOLD_COUNT)) or not np.all(assignment_counts == 1):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Trusted OOF assembly did not achieve exhaustive 1-to-1 coverage across all 5 folds.",
        )

    # Verify exact correspondence between canonical OOF arrays and original records
    fold_eval_results: list[BinaryEvaluationResult] = []
    for fid in range(EXPECTED_FOLD_COUNT):
        rec = ordered_records[fid]
        idx_arr = np.asarray(rec.ordered_held_out_indices, dtype=np.int64)
        if not np.allclose(oof_probs[idx_arr], np.asarray(rec.ordered_y_prob_positive, dtype=np.float64), atol=0.0, rtol=0.0):
            raise MetricValidationError(MetricErrorCode.INVALID_OOF_COVERAGE, "OOF probability mismatch against fold record.")
        if not np.array_equal(oof_preds[idx_arr], np.asarray(rec.ordered_y_pred, dtype=np.int64)):
            raise MetricValidationError(MetricErrorCode.INVALID_OOF_COVERAGE, "OOF prediction mismatch against fold record.")

        ev = evaluate_fold_predictions(
            fold_id=fid,
            y_true=expected_y[idx_arr],
            y_prob_positive=rec.ordered_y_prob_positive,
            expected_held_out_count=rec.sample_count,
            decision_threshold=APPROVED_DECISION_THRESHOLD,
            derive_predictions_from_probabilities=True,
            split_fingerprint=split_collection.split_fingerprint,
            row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        )
        fold_eval_results.append(ev)

    agg_res = aggregate_grouped_cv_metrics(
        fold_eval_results,
        expected_split_fingerprint=split_collection.split_fingerprint,
    )
    pooled_eval = evaluate_binary_predictions(
        y_true=expected_y,
        y_prob_positive=oof_probs,
        expected_sample_count=n_rows,
        decision_threshold=APPROVED_DECISION_THRESHOLD,
        derive_predictions_from_probabilities=True,
        evaluation_scope=EvaluationScope.DEVELOPMENT_CV_OOF.value,
        fold_index=None,
        split_fingerprint=split_collection.split_fingerprint,
        row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    )
    if dict(agg_res.summed_confusion_matrix) != dict(pooled_eval.confusion_matrix):
        raise MetricValidationError(
            MetricErrorCode.INVALID_AGGREGATION_INPUT,
            "Summed fold confusion matrix disagrees with pooled OOF confusion matrix.",
        )

    bundle = OOFAndCVEvaluationBundle(
        pooled_oof_evaluation=pooled_eval,
        grouped_cv_aggregation=agg_res,
        oof_row_count=n_rows,
        unique_oof_row_count=n_rows,
        canonical_reordered=False,
        split_fingerprint=split_collection.split_fingerprint,
        patient_overlap_checked_by_upstream_split=True,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )
    return bundle, fold_eval_results
