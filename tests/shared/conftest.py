"""Programmatically generated internally consistent synthetic test fixtures."""

from __future__ import annotations

from copy import deepcopy
import hashlib
from typing import Any

import pytest

from shared.constants import (
    AUTHORIZED_V2_PREDICTORS,
    CALIBRATION_METHOD,
    CV_FOLDS,
    DATASET_VERSION,
    DECISION_THRESHOLD,
    EVALUATION_PROTOCOL_VERSION,
    FEATURE_BUNDLE,
    FEATURE_SCHEMA_VERSION,
    PREPROCESSING_PROFILE,
    RANDOM_SEED,
    SCHEMA_VERSION,
    TRAINING_PROTOCOL_VERSION,
)
from shared.schemas import FoldMetrics, build_cv_summary
from shared.validators import build_artifact_uri


SYNTHETIC_SHA256_A = "a" * 64
SYNTHETIC_SHA256_B = "b" * 64
SYNTHETIC_SHA256_C = "c" * 64
SYNTHETIC_SHA256_D = "d" * 64
# Deterministic synthetic SHA-256 derived from documented fixture manifest representation
# (NEVER represents an actual V2 dataset split manifest digest).
SYNTHETIC_SPLIT_MANIFEST_SHA256 = hashlib.sha256(
    b'{"cv_folds":5,"dataset_version":"V2","fixture_role":"synthetic_test_only","random_seed":42}'
).hexdigest()


def make_metrics_payload(
    *,
    tn: int = 64,
    fp: int = 11,
    fn: int = 11,
    tp: int = 14,
    scope: str = "development_cv_oof",
    fold_index: int | None = None,
    auroc: float | None = 0.80,
    average_precision: float | None = 0.60,
    brier_score: float | None = 0.16,
    decision_threshold: float = DECISION_THRESHOLD,
    evaluation_protocol_version: str = EVALUATION_PROTOCOL_VERSION,
    include_calibration: bool = False,
) -> dict[str, Any]:
    """Build a mathematically consistent synthetic MetricsReport payload."""

    sample_count = tn + fp + fn + tp
    positive_count = tp + fn
    negative_count = tn + fp

    accuracy = (tp + tn) / sample_count
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    specificity = tn / (tn + fp) if (tn + fp) > 0 else None
    f1 = (2 * tp) / (2 * tp + fp + fn) if (2 * tp + fp + fn) > 0 else None

    if positive_count == 0 or negative_count == 0:
        auroc = None
    if positive_count == 0:
        average_precision = None

    reasons: dict[str, str] = {}
    if auroc is None:
        reasons["auroc"] = "Single-class slice or undefined ranking."
    if average_precision is None:
        reasons["average_precision"] = "No positive samples or undefined PR."
    if brier_score is None:
        reasons["brier_score"] = "Brier score undefined."
    if precision is None:
        reasons["precision"] = "Zero predicted positives (TP + FP = 0)."
    if recall is None:
        reasons["recall"] = "Zero actual positives (TP + FN = 0)."
    if specificity is None:
        reasons["specificity"] = "Zero actual negatives (TN + FP = 0)."
    if f1 is None:
        reasons["f1"] = "Zero denominator (2*TP + FP + FN = 0)."

    calibration_summary = None
    if include_calibration:
        calibration_summary = {
            "method": CALIBRATION_METHOD,
            "num_bins": 10,
            "expected_calibration_error": 0.05,
            "maximum_calibration_error": 0.12,
            "calibration_slope": 0.98,
            "calibration_intercept": -0.02,
        }

    return {
        "evaluation_scope": scope,
        "evaluation_protocol_version": evaluation_protocol_version,
        "fold_index": fold_index,
        "sample_count": sample_count,
        "positive_count": positive_count,
        "negative_count": negative_count,
        "decision_threshold": decision_threshold,
        "auroc": auroc,
        "average_precision": average_precision,
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "specificity": specificity,
        "brier_score": brier_score,
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "calibration_summary": calibration_summary,
        "undefined_metric_reasons": reasons,
    }


def make_five_fold_and_pooled_payloads(
    *,
    fold_cms: list[tuple[int, int, int, int]] | None = None,
    fold_aurocs: list[float | None] | None = None,
    fold_aps: list[float | None] | None = None,
    fold_briers: list[float | None] | None = None,
    pooled_auroc: float | None = 0.785,
    pooled_ap: float | None = 0.565,
    pooled_brier: float | None = 0.175,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Build 5 consistent FoldMetrics payloads, pooled cv_metrics, and cv_summary."""

    cms = fold_cms or [
        (60, 15, 10, 15),
        (62, 13, 12, 13),
        (58, 17, 9, 16),
        (65, 10, 13, 12),
        (61, 14, 11, 14),
    ]
    aurocs = fold_aurocs or [0.79, 0.77, 0.81, 0.76, 0.80]
    aps = fold_aps or [0.58, 0.55, 0.60, 0.54, 0.57]
    briers = fold_briers or [0.17, 0.18, 0.16, 0.19, 0.17]

    total_samples = sum(sum(c) for c in cms)
    eval_patient_counts = [min(50, sum(c)) for c in cms]
    total_patients = sum(eval_patient_counts)

    fold_payloads: list[dict[str, Any]] = []
    for idx in range(CV_FOLDS):
        tn, fp, fn, tp = cms[idx]
        eval_n = tn + fp + fn + tp
        eval_p = eval_patient_counts[idx]
        metrics = make_metrics_payload(
            tn=tn,
            fp=fp,
            fn=fn,
            tp=tp,
            scope="development_cv_fold",
            fold_index=idx,
            auroc=aurocs[idx],
            average_precision=aps[idx],
            brier_score=briers[idx],
        )
        fold_payloads.append(
            {
                "fold_index": idx,
                "train_sample_count": total_samples - eval_n,
                "eval_sample_count": eval_n,
                "train_patient_count": total_patients - eval_p,
                "eval_patient_count": eval_p,
                "patient_overlap_count": 0,
                "metrics": metrics,
            }
        )

    total_tn = sum(c[0] for c in cms)
    total_fp = sum(c[1] for c in cms)
    total_fn = sum(c[2] for c in cms)
    total_tp = sum(c[3] for c in cms)

    pooled_payload = make_metrics_payload(
        tn=total_tn,
        fp=total_fp,
        fn=total_fn,
        tp=total_tp,
        scope="development_cv_oof",
        fold_index=None,
        auroc=pooled_auroc,
        average_precision=pooled_ap,
        brier_score=pooled_brier,
        include_calibration=True,
    )

    fold_models = [FoldMetrics.model_validate(item) for item in fold_payloads]
    summary_payload = build_cv_summary(fold_models).model_dump(mode="json")
    return pooled_payload, fold_payloads, summary_payload


def make_experiment_request_payload(
    *,
    campaign_id: str = "campaign-ckd-001",
    run_id: str = "run-session-001",
    experiment_id: str = "exp-logreg-0001",
    attempt: int = 1,
    model_type: str = "logistic_regression",
    hyperparameters: dict[str, Any] | None = None,
    optuna_trial_number: int | None = 0,
    parent_mlflow_run_id: str | None = "parent_mlflow_run_001",
) -> dict[str, Any]:
    """Build a valid ExperimentRequest payload."""

    return {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "model_type": model_type,
        "hyperparameters": deepcopy(
            {"C": 1.0, "penalty": "l2"} if hyperparameters is None else hyperparameters
        ),
        "dataset_version": DATASET_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "feature_bundle": FEATURE_BUNDLE,
        "random_seed": RANDOM_SEED,
        "cv_folds": CV_FOLDS,
        "preprocessing_profile": PREPROCESSING_PROFILE,
        "calibration_method": CALIBRATION_METHOD,
        "decision_threshold": DECISION_THRESHOLD,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "optuna_trial_number": optuna_trial_number,
        "parent_mlflow_run_id": parent_mlflow_run_id,
    }


def make_artifact_provenance_payload(
    *,
    campaign_id: str = "campaign-ckd-001",
    run_id: str = "run-session-001",
    experiment_id: str = "exp-logreg-0001",
    attempt: int = 1,
    artifact_id: str = "art-logreg-0001-a001",
    model_type: str = "logistic_regression",
    requested_hyperparameters: dict[str, Any] | None = None,
    resolved_hyperparameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a valid ArtifactProvenance payload."""

    req_hp = deepcopy(
        {"C": 1.0, "penalty": "l2"}
        if requested_hyperparameters is None
        else requested_hyperparameters
    )
    res_hp = deepcopy(
        {"C": 1.0, "penalty": "l2", "solver": "liblinear", "max_iter": 2000}
        if resolved_hyperparameters is None
        else resolved_hyperparameters
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "artifact_id": artifact_id,
        "dataset_version": DATASET_VERSION,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "fold_fingerprint": SYNTHETIC_SHA256_D,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_bundle": FEATURE_BUNDLE,
        "authorized_feature_names": list(AUTHORIZED_V2_PREDICTORS),
        "transformed_feature_metadata": {
            "input_feature_count": 37,
            "output_feature_count": 42,
            "dropped_constant_features": ["months_since_last_visit"],
            "missing_indicator_features": ["egfr_change_12m"],
            "categorical_encoding": "OneHotEncoder(handle_unknown='ignore')",
            "scaler_policy": "StandardScaler()",
            "pipeline_steps": ["selector", "preprocessor", "estimator"],
        },
        "model_type": model_type,
        "requested_hyperparameters": req_hp,
        "resolved_hyperparameters": res_hp,
        "preprocessing_profile": PREPROCESSING_PROFILE,
        "calibration_method": CALIBRATION_METHOD,
        "decision_threshold": DECISION_THRESHOLD,
        "random_seed": RANDOM_SEED,
        "cv_folds": CV_FOLDS,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "training_protocol_version": TRAINING_PROTOCOL_VERSION,
        "dependency_versions": {
            "python": "3.11.9",
            "scikit_learn": "1.6.1",
            "pydantic": "2.14.4",
        },
        "git_commit": "910b0b9",
        "created_at_utc": "2026-12-16T06:00:00Z",
    }


def make_artifact_manifest_payload(
    *,
    campaign_id: str = "campaign-ckd-001",
    run_id: str = "run-session-001",
    experiment_id: str = "exp-logreg-0001",
    attempt: int = 1,
    artifact_id: str = "art-logreg-0001-a001",
    model_type: str = "logistic_regression",
    artifact_sha256: str = SYNTHETIC_SHA256_B,
    provenance_sha256: str = SYNTHETIC_SHA256_C,
    artifact_size_bytes: int = 4096,
) -> dict[str, Any]:
    """Build a valid ArtifactManifest payload."""

    return {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "artifact_id": artifact_id,
        "artifact_uri": build_artifact_uri(
            campaign_id=campaign_id,
            experiment_id=experiment_id,
            attempt=attempt,
            filename="pipeline.joblib",
        ),
        "manifest_uri": build_artifact_uri(
            campaign_id=campaign_id,
            experiment_id=experiment_id,
            attempt=attempt,
            filename="manifest.json",
        ),
        "provenance_uri": build_artifact_uri(
            campaign_id=campaign_id,
            experiment_id=experiment_id,
            attempt=attempt,
            filename="provenance.json",
        ),
        "serialization_format": "joblib",
        "artifact_sha256": artifact_sha256,
        "artifact_size_bytes": artifact_size_bytes,
        "provenance_sha256": provenance_sha256,
        "model_type": model_type,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "training_protocol_version": TRAINING_PROTOCOL_VERSION,
        "created_at_utc": "2026-12-16T06:00:00Z",
    }


def make_success_candidate_result_payload(
    *,
    campaign_id: str = "campaign-ckd-001",
    run_id: str = "run-session-001",
    experiment_id: str = "exp-logreg-0001",
    attempt: int = 1,
    model_type: str = "logistic_regression",
    hyperparameters: dict[str, Any] | None = None,
    resolved_hyperparameters: dict[str, Any] | None = None,
    optuna_trial_number: int | None = 0,
    parent_mlflow_run_id: str | None = "parent_mlflow_run_001",
    validation_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a valid SUCCESS CandidateResult payload."""

    req_hp = deepcopy(
        {"C": 1.0, "penalty": "l2"} if hyperparameters is None else hyperparameters
    )
    res_hp = deepcopy(
        {"C": 1.0, "penalty": "l2", "solver": "liblinear", "max_iter": 2000}
        if resolved_hyperparameters is None
        else resolved_hyperparameters
    )
    cv_metrics, fold_metrics, cv_summary = make_five_fold_and_pooled_payloads()

    return {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "status": "SUCCESS",
        "model_type": model_type,
        "hyperparameters": req_hp,
        "resolved_hyperparameters": res_hp,
        "dataset_version": DATASET_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "feature_bundle": FEATURE_BUNDLE,
        "preprocessing_profile": PREPROCESSING_PROFILE,
        "calibration_method": CALIBRATION_METHOD,
        "decision_threshold": DECISION_THRESHOLD,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "cv_metrics": cv_metrics,
        "fold_metrics": fold_metrics,
        "cv_summary": cv_summary,
        "validation_metrics": validation_metrics,
        "artifact_manifest": make_artifact_manifest_payload(
            campaign_id=campaign_id,
            run_id=run_id,
            experiment_id=experiment_id,
            attempt=attempt,
            model_type=model_type,
        ),
        "mlflow_run_id": "mlflow_child_run_0001",
        "optuna_trial_number": optuna_trial_number,
        "parent_mlflow_run_id": parent_mlflow_run_id,
        "duration_seconds": 3.45,
        "warnings": [
            "SYNTHETIC_FIXTURE: Generated synthetic metrics for contract testing."
        ],
        "error_details": None,
    }


def make_failed_candidate_result_payload(
    *,
    campaign_id: str = "campaign-ckd-001",
    run_id: str = "run-session-001",
    experiment_id: str = "exp-logreg-0001",
    attempt: int = 1,
    model_type: str = "logistic_regression",
    hyperparameters: dict[str, Any] | None = None,
    optuna_trial_number: int | None = 0,
    parent_mlflow_run_id: str | None = "parent_mlflow_run_001",
) -> dict[str, Any]:
    """Build a valid FAILED CandidateResult payload."""

    req_hp = deepcopy(
        {"C": 1.0, "penalty": "l2"} if hyperparameters is None else hyperparameters
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "status": "FAILED",
        "model_type": model_type,
        "hyperparameters": req_hp,
        "resolved_hyperparameters": None,
        "dataset_version": DATASET_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "feature_bundle": FEATURE_BUNDLE,
        "preprocessing_profile": PREPROCESSING_PROFILE,
        "calibration_method": CALIBRATION_METHOD,
        "decision_threshold": DECISION_THRESHOLD,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "cv_metrics": None,
        "fold_metrics": None,
        "cv_summary": None,
        "validation_metrics": None,
        "artifact_manifest": None,
        "mlflow_run_id": "mlflow_child_run_0002",
        "optuna_trial_number": optuna_trial_number,
        "parent_mlflow_run_id": parent_mlflow_run_id,
        "duration_seconds": 0.25,
        "warnings": [],
        "error_details": {
            "error_code": "DATASET_MISMATCH",
            "stage": "data_validation",
            "message": "Dataset fingerprint mismatch against expected V2 manifest.",
            "retryable": False,
            "safe_context": {
                "expected_dataset_version": "V2",
                "observed_dataset_version": "V2",
                "fingerprint_matched": False,
            },
        },
    }


def make_initial_active_request_hyperparameters(
    model_type: str = "logistic_regression",
) -> dict[str, Any]:
    """Build complete authorized initial-campaign active request parameters."""

    if model_type == "dummy_prior":
        return {"strategy": "prior"}
    if model_type == "logistic_regression":
        return {"C": 1.0, "penalty": "l2", "class_weight": None}
    if model_type == "random_forest":
        return {
            "n_estimators": 150,
            "max_depth": 8,
            "min_samples_split": 4,
            "min_samples_leaf": 2,
            "max_features": "sqrt",
            "class_weight": None,
        }
    if model_type == "xgboost":
        return {
            "n_estimators": 150,
            "max_depth": 3,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 1,
        }
    raise ValueError(f"Unsupported test fixture model_type: {model_type}")


def make_production_resolved_hyperparameters(
    model_type: str = "logistic_regression",
    *,
    trusted_n_jobs: int = 2,
    requested_hp: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build complete Stage C production-resolved hyperparameters for any supported model."""

    req = deepcopy(requested_hp or {})
    if model_type == "dummy_prior":
        return {"strategy": "prior", **req}
    if model_type == "logistic_regression":
        defaults = {
            "C": 1.0,
            "penalty": "l2",
            "solver": "liblinear",
            "max_iter": 2000,
            "class_weight": None,
            "random_state": RANDOM_SEED,
        }
        defaults.update(req)
        return defaults
    if model_type == "random_forest":
        defaults = {
            "n_estimators": 100,
            "max_depth": 8,
            "min_samples_split": 2,
            "min_samples_leaf": 1,
            "max_features": "sqrt",
            "class_weight": None,
            "n_jobs": trusted_n_jobs,
            "random_state": RANDOM_SEED,
            "bootstrap": True,
        }
        defaults.update(req)
        return defaults
    if model_type == "xgboost":
        defaults = {
            "n_estimators": 100,
            "max_depth": 3,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "gamma": 0,
            "reg_alpha": 0,
            "reg_lambda": 1.0,
            "scale_pos_weight": 1,
            "n_jobs": trusted_n_jobs,
            "random_state": RANDOM_SEED,
            "tree_method": "hist",
            "eval_metric": "logloss",
            "objective": "binary:logistic",
            "device": "cpu",
        }
        defaults.update(req)
        return defaults
    raise ValueError(f"Unsupported test fixture model_type: {model_type}")


@pytest.fixture
def request_payload() -> dict[str, Any]:
    return make_experiment_request_payload()


@pytest.fixture
def success_result_payload() -> dict[str, Any]:
    return make_success_candidate_result_payload()


@pytest.fixture
def failed_result_payload() -> dict[str, Any]:
    return make_failed_candidate_result_payload()


@pytest.fixture
def provenance_payload() -> dict[str, Any]:
    return make_artifact_provenance_payload()
