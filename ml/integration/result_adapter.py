"""Member 1 result projection adapter preserving metric semantics, undefined values & provenance."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.schemas import APPROVED_PRIMARY_MODELS, EXCLUDED_BASELINE_MODELS
from ml.training_results import ResearchTrainingResult, project_trained_candidate_summary
from ml.training_validation import TrainingPipelineError

HISTORICAL_REFERENCE_CLASSIFICATION = "HISTORICAL_DEVELOPMENT_REFERENCE_NOT_NEW_EXECUTION"


def project_genuine_training_result(result: Any) -> dict[str, Any]:
    """Project a genuine `ResearchTrainingResult` onto an Agent-compatible summary (rejects simulations/baselines)."""
    if not isinstance(result, ResearchTrainingResult):
        raise IntegrationError(
            IntegrationErrorCode.INVALID_RESULT_PROVENANCE,
            stage="result_projection",
            internal_diagnostic="Expected ResearchTrainingResult instance.",
        )
    if result.model_type in EXCLUDED_BASELINE_MODELS:
        raise IntegrationError(
            IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED,
            stage="result_projection",
            safe_context={"model_type": result.model_type},
        )
    try:
        proj = project_trained_candidate_summary(result)
    except TrainingPipelineError as exc:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_RESULT_PROVENANCE,
            stage="result_projection",
            internal_diagnostic=str(exc),
        ) from None
    return {
        **proj,
        "metric_definition_protocol_version": result.metric_definition_protocol_version,
        "cv_protocol_version": result.cv_protocol_version,
        "aggregation_semantics": "pooled_oof_and_unweighted_5fold_mean_pop_std_ddof0_distinct",
        "production_lineage_eligible": False,
    }


def project_historical_phase10_reference(
    *,
    model_type: str,
    pooled_oof_metrics: Mapping[str, Any],
    fold_summary_metrics: Mapping[str, Any] | None = None,
    undefined_metric_reasons: Mapping[str, str] | None = None,
    m8_64_disposition: str = "M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE",
    source_archive: str = "M1_Phase10_Artifact_MLflow_Evidence_V1.zip",
    role: str = "PRIMARY_PHASE10_REPRODUCED",
) -> dict[str, Any]:
    """Project preserved aggregate Phase 10 metrics without claiming new execution or official eligibility."""
    if model_type in EXCLUDED_BASELINE_MODELS:
        raise IntegrationError(
            IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED,
            stage="result_projection",
            safe_context={"model_type": model_type},
            internal_diagnostic="Scientific baselines cannot be projected as primary candidate results.",
        )
    if model_type not in APPROVED_PRIMARY_MODELS:
        raise IntegrationError(
            IntegrationErrorCode.UNSUPPORTED_MODEL_FAMILY,
            stage="result_projection",
            safe_context={"model_type": str(model_type)[:64]},
        )
    if role not in {"PRIMARY_PHASE10_REPRODUCED", "HISTORICAL_REFERENCE"}:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_RESULT_PROVENANCE,
            stage="result_projection",
            safe_context={"model_type": model_type},
        )

    # Preserve None values strictly (never coerce undefined metrics to 0.0!)
    cleaned_pooled: dict[str, float | None] = {}
    for k, v in pooled_oof_metrics.items():
        if v is None:
            cleaned_pooled[str(k)] = None
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            cleaned_pooled[str(k)] = float(v)
        else:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_REQUEST,
                stage="result_projection",
                safe_context={"model_type": model_type},
            )

    return {
        "projection_kind": HISTORICAL_REFERENCE_CLASSIFICATION,
        "model_type": model_type,
        "execution_performed": False,
        "eligible_for_trained_candidate": False,
        "eligible_for_model_selection": False,
        "eligible_for_official_evaluation": False,
        "production_lineage_eligible": False,
        "metric_definition_protocol_version": "m1-metrics-v1",
        "cv_protocol_version": "v2-sgkf5-dev-1.0",
        "pooled_oof_metrics": cleaned_pooled,
        "fold_summary_metrics": dict(fold_summary_metrics) if fold_summary_metrics is not None else None,
        "undefined_metric_reasons": dict(undefined_metric_reasons or {}),
        "m8_64_disposition": m8_64_disposition,
        "source_archive": source_archive,
        "note": "Historical aggregate reference only; does not reconstruct prediction-level records.",
    }
