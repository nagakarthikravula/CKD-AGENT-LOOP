"""Phase 2.1 Pydantic v2 contract validation & integration hardening tests.

Preserves all 76 Phase 2 test items (updating only fixtures where Phase 2.1
hardening requires explicit `ArtifactManifest.run_id` / `provenance_*` fields or
mathematically consistent zero-denominator confusion matrices), and adds
explicit regression tests for all 8 independent review scenarios plus targeted
integration hardening checks.

All payloads are synthetic fixtures only (zero patient records).
"""

from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from ml.contracts_proposal import (
    AUTHORIZED_V2_PREDICTORS,
    ArtifactManifest,
    ArtifactProvenance,
    CandidateExecutionStatus,
    CandidateResult,
    ExperimentRequest,
    FoldSummaryMetrics,
    JudgeFeedback,
    JudgeVerdict,
    MetricsReport,
    StructuredError,
    TrainingRuntimeContext,
    train_candidate,
    validate_candidate_judge_binding,
    validate_request_result_binding,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "docs" / "ml" / "phase2" / "examples"
DECISION_MATRIX_PATH = REPO_ROOT / "reports" / "ml" / "phase2" / "decision_matrix.json"
TEAM_COORDINATION_PATH = REPO_ROOT / "docs" / "ml" / "phase2" / "team_coordination.md"

SYNTHETIC_SHA256_A = "a" * 64
SYNTHETIC_SHA256_B = "b" * 64
SYNTHETIC_SHA256_C = "c" * 64
SYNTHETIC_SHA256_D = "d" * 64


def _valid_request_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-logreg-0001",
        "model_type": "logistic_regression",
        "hyperparameters": {"C": 1.0, "penalty": "l2", "solver": "lbfgs", "max_iter": 500},
        "dataset_version": "V2",
        "feature_schema_version": "2.0",
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "random_seed": 42,
        "cv_folds": 5,
        "preprocessing_profile": "linear_scaled_median_onehot",
        "calibration_method": "none",
        "decision_threshold": 0.5,
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
    }


def _valid_metrics_payload(
    scope: str = "development_cv_oof", fold_index: int | None = None
) -> dict:
    return {
        "evaluation_scope": scope,
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "fold_index": fold_index,
        "sample_count": 100,
        "positive_count": 25,
        "negative_count": 75,
        "decision_threshold": 0.5,
        "auroc": 0.80,
        "average_precision": 0.60,
        "accuracy": 0.78,
        "precision": 0.56,
        "recall": 0.56,
        "f1": 0.56,
        "specificity": 0.853333,
        "brier_score": 0.16,
        "confusion_matrix": {"tn": 64, "fp": 11, "fn": 11, "tp": 14},
        "calibration_summary": {
            "method": "none",
            "num_bins": 10,
            "expected_calibration_error": 0.05,
            "maximum_calibration_error": 0.12,
            "calibration_slope": 0.98,
            "calibration_intercept": -0.02,
        },
        "undefined_metric_reasons": {},
    }


def _valid_manifest_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "artifact_id": "art-logreg-0001",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-logreg-0001",
        "artifact_uri": "artifacts/synthetic-run-001/exp-logreg-0001/pipeline.joblib",
        "serialization_format": "joblib",
        "sha256": SYNTHETIC_SHA256_B,
        "artifact_size_bytes": 4096,
        "provenance_uri": "artifacts/synthetic-run-001/exp-logreg-0001/provenance.json",
        "provenance_sha256": SYNTHETIC_SHA256_C,
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "feature_schema_version": "2.0",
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
        "model_type": "logistic_regression",
        "hyperparameters": {"C": 1.0, "penalty": "l2", "solver": "lbfgs", "max_iter": 500},
        "random_seed": 42,
        "training_protocol_version": "v2-train-pipeline-1.0",
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "git_commit": "47c005f",
        "dependency_versions": {"python": "3.11.9", "scikit_learn": "1.6.1"},
        "created_at_utc": "2026-12-16T04:30:00Z",
    }


def _valid_provenance_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-logreg-0001",
        "artifact_id": "art-logreg-0001",
        "dataset_fingerprint": SYNTHETIC_SHA256_A,
        "fold_fingerprint": SYNTHETIC_SHA256_D,
        "cv_folds": 5,
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "training_protocol_version": "v2-train-pipeline-1.0",
        "preprocessing_profile": "linear_scaled_median_onehot",
        "calibration_method": "none",
        "decision_threshold": 0.5,
        "random_seed": 42,
        "git_commit": "47c005f",
        "dependency_versions": {"python": "3.11.9", "scikit_learn": "1.6.1"},
        "created_at_utc": "2026-12-16T04:30:00Z",
    }


def _valid_success_candidate_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-logreg-0001",
        "status": "SUCCESS",
        "model_type": "logistic_regression",
        "hyperparameters": {"C": 1.0, "penalty": "l2", "solver": "lbfgs", "max_iter": 500},
        "development_cv_metrics": _valid_metrics_payload("development_cv_oof"),
        "validation_metrics": None,
        "artifact_manifest": _valid_manifest_payload(),
        "mlflow_run_id": "mlflow-run-0001",
        "duration_seconds": 3.5,
        "warnings": [],
        "error_details": None,
    }


def _valid_failed_candidate_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-xgb-0002",
        "status": "FAILED",
        "model_type": "xgboost",
        "hyperparameters": {"n_estimators": 100, "max_depth": 3, "learning_rate": 0.1},
        "development_cv_metrics": None,
        "validation_metrics": None,
        "artifact_manifest": None,
        "mlflow_run_id": "mlflow-run-0002",
        "duration_seconds": 0.2,
        "warnings": [],
        "error_details": {
            "error_code": "DATASET_MISMATCH",
            "stage": "data_validation",
            "message": "Dataset fingerprint mismatch.",
            "retryable": False,
            "safe_context": {"expected_version": "V2"},
        },
    }


def _valid_judge_feedback_payload() -> dict:
    return {
        "schema_version": "2.0.0",
        "run_id": "synthetic-run-001",
        "experiment_id": "exp-logreg-0001",
        "artifact_id": "art-logreg-0001",
        "verdict": "PASS",
        "eligible_for_champion_selection": True,
        "failed_gates": [],
        "warnings": [],
        "independently_verified_metrics": _valid_metrics_payload("official_validation_holdout"),
        "feedback_codes": ["ALL_GATES_PASSED"],
        "feedback_message": "Candidate verified.",
    }


# ---------------------------------------------------------------------------
# Scenarios 1–11: ExperimentRequest & Identifier / Path Traversal Safety
# ---------------------------------------------------------------------------


def test_01_valid_experiment_request() -> None:
    req = ExperimentRequest.model_validate(_valid_request_payload())
    assert req.model_type.value == "logistic_regression"
    assert req.cv_folds == 5
    assert req.random_seed == 42


def test_02_missing_required_request_field() -> None:
    payload = _valid_request_payload()
    del payload["dataset_fingerprint"]
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


def test_03_unsupported_schema_version() -> None:
    payload = _valid_request_payload()
    payload["schema_version"] = "9.9.9"
    with pytest.raises(ValidationError, match="schema_version"):
        ExperimentRequest.model_validate(payload)


def test_04_unsupported_model_type() -> None:
    payload = _valid_request_payload()
    payload["model_type"] = "deep_transformer_mlp"
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize(
    "bad_hp",
    [
        {"C": "1.0"},  # string instead of float
        {"C": -0.5},  # non-positive
        {"C": True},  # bool disguised as int/float
        {"penalty": "l1", "solver": "lbfgs"},  # invalid combination
        {"unknown_param": 123},  # unknown param
        {"solver": "eval('os.system')"},  # expression injection
    ],
)
def test_05_invalid_hyperparameter_type_and_domain(bad_hp: dict) -> None:
    payload = _valid_request_payload()
    payload["hyperparameters"] = bad_hp
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize("bad_seed", [-1, 2_147_483_648, True, "42", 3.14])
def test_06_invalid_random_seed(bad_seed: object) -> None:
    payload = _valid_request_payload()
    payload["random_seed"] = bad_seed
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize("bad_folds", [0, 1, 21, True, 5.0])
def test_07_invalid_cv_fold_count(bad_folds: object) -> None:
    payload = _valid_request_payload()
    payload["cv_folds"] = bad_folds
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize("bad_thresh", [0.0, 1.0, -0.2, 1.5, float("nan"), float("inf")])
def test_08_invalid_decision_threshold(bad_thresh: float) -> None:
    payload = _valid_request_payload()
    payload["decision_threshold"] = bad_thresh
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


def test_09_unexpected_request_fields() -> None:
    payload = _valid_request_payload()
    payload["arbitrary_exec_hook"] = "python -c pass"
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize(
    "bad_id",
    ["", "a", ".hidden", "-dash", "bad space", "CON", "LPT1", "trailing-dot."],
)
def test_10_invalid_experiment_identifier(bad_id: str) -> None:
    payload = _valid_request_payload()
    payload["experiment_id"] = bad_id
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize(
    "bad_id",
    ["../escape", "..\\escape", "a/b", "a\\b", "exp\x00id"],
)
def test_11a_path_traversal_in_artifact_and_experiment_identifiers(bad_id: str) -> None:
    manifest = _valid_manifest_payload()
    manifest["artifact_id"] = bad_id
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(manifest)

    req = _valid_request_payload()
    req["experiment_id"] = bad_id
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(req)


@pytest.mark.parametrize(
    "bad_uri",
    [
        "artifacts/../secret/pipeline.joblib",
        "C:\\CKD\\artifacts\\exp-logreg-0001\\pipeline.joblib",
        "/etc/passwd",
        "file:///C:/artifacts/exp-logreg-0001/pipeline.joblib",
        "artifacts/synthetic-run-001/other-exp/pipeline.joblib",
        "artifacts/wrong-run/exp-logreg-0001/pipeline.joblib",
        "mlflow-artifacts://etc/exp-logreg-0001/pipeline.joblib",
        "mlflow-artifacts:/synthetic-run-001/exp-logreg-0001/pipeline.joblib",
        "artifacts/synthetic-run-001/exp-logreg-0001/%2e%2e/pipeline.joblib",
        "artifacts/synthetic-run-001/exp-logreg-0001/wrong.pkl",
    ],
)
def test_11b_path_traversal_and_host_paths_in_artifact_uri(bad_uri: str) -> None:
    manifest = _valid_manifest_payload()
    manifest["artifact_uri"] = bad_uri
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(manifest)


# ---------------------------------------------------------------------------
# Scenarios 12–18: MetricsReport
# ---------------------------------------------------------------------------


def test_12_valid_metrics_report() -> None:
    report = MetricsReport.model_validate(_valid_metrics_payload())
    assert report.auroc == pytest.approx(0.80)
    assert report.confusion_matrix.tp == 14


@pytest.mark.parametrize(
    "field,val",
    [("auroc", 1.05), ("auroc", -0.01), ("average_precision", 1.2), ("brier_score", -0.1)],
)
def test_13_out_of_range_probability_based_metric(field: str, val: float) -> None:
    payload = _valid_metrics_payload()
    payload[field] = val
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)


def test_14_nan_metric_rejection() -> None:
    payload = _valid_metrics_payload()
    payload["auroc"] = math.nan
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)


@pytest.mark.parametrize("inf_val", [math.inf, -math.inf])
def test_15_infinity_metric_rejection(inf_val: float) -> None:
    payload = _valid_metrics_payload()
    payload["brier_score"] = inf_val
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)


def test_16_undefined_metric_with_and_without_reason() -> None:
    # Zero predicted positives (TP + FP = 0): precision is genuinely undefined.
    # (Fixture updated in Phase 2.1 to match mathematical zero-denominator consistency.)
    zero_pred_pos = {
        "evaluation_scope": "development_cv_oof",
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "fold_index": None,
        "sample_count": 100,
        "positive_count": 25,
        "negative_count": 75,
        "decision_threshold": 0.5,
        "auroc": 0.5,
        "average_precision": 0.25,
        "accuracy": 0.75,
        "precision": None,
        "recall": 0.0,
        "f1": 0.0,
        "specificity": 1.0,
        "brier_score": 0.1875,
        "confusion_matrix": {"tn": 75, "fp": 0, "fn": 25, "tp": 0},
        "calibration_summary": None,
        "undefined_metric_reasons": {
            "precision": "Zero predicted positives (TP + FP = 0)."
        },
    }
    report = MetricsReport.model_validate(zero_pred_pos)
    assert report.precision is None

    # Invalid: precision=None without reason
    bad_missing_reason = deepcopy(zero_pred_pos)
    bad_missing_reason["undefined_metric_reasons"] = {}
    with pytest.raises(ValidationError, match="undefined_metric_reasons"):
        MetricsReport.model_validate(bad_missing_reason)

    # Invalid: defined metric listed in undefined_metric_reasons
    bad_extra_reason = _valid_metrics_payload()
    bad_extra_reason["undefined_metric_reasons"] = {"precision": "Should not exist"}
    with pytest.raises(ValidationError, match="undefined_metric_reasons"):
        MetricsReport.model_validate(bad_extra_reason)


def test_17_invalid_confusion_matrix() -> None:
    payload = _valid_metrics_payload()
    payload["confusion_matrix"]["fp"] = -1
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)


def test_18_confusion_matrix_sample_count_inconsistency() -> None:
    payload = _valid_metrics_payload()
    payload["confusion_matrix"]["tp"] = 15  # sum becomes 101 != 100
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)

    payload2 = _valid_metrics_payload()
    # sum = 100, but tp+fn=26 != positive_count=25
    payload2["confusion_matrix"] = {"tn": 64, "fp": 10, "fn": 11, "tp": 15}
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload2)


# ---------------------------------------------------------------------------
# Scenarios 19–21: ArtifactManifest
# ---------------------------------------------------------------------------


def test_19_valid_artifact_manifest() -> None:
    manifest = ArtifactManifest.model_validate(_valid_manifest_payload())
    assert len(manifest.authorized_feature_names) == 37
    assert manifest.serialization_format == "joblib"
    assert manifest.run_id == "synthetic-run-001"


@pytest.mark.parametrize("bad_sha", ["short", "z" * 64, "A" * 64, "1234", ("a" * 64) + "\n"])
def test_20_invalid_sha256_checksum(bad_sha: str) -> None:
    payload = _valid_manifest_payload()
    payload["sha256"] = bad_sha
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(payload)


def test_21_missing_artifact_provenance() -> None:
    p1 = _valid_manifest_payload()
    p1["dependency_versions"] = {"python": "3.11.9"}
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(p1)

    p2 = _valid_manifest_payload()
    p2["created_at_utc"] = "2026-12-16T04:30:00"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(p2)

    p3 = _valid_manifest_payload()
    p3["authorized_feature_names"][0] = "patient_id"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(p3)


# ---------------------------------------------------------------------------
# Scenarios 22–26: CandidateResult & StructuredError
# ---------------------------------------------------------------------------


def test_22_valid_successful_candidate_result() -> None:
    res = CandidateResult.model_validate(_valid_success_candidate_payload())
    assert res.status == CandidateExecutionStatus.SUCCESS
    assert res.error_details is None


def test_23_successful_result_missing_mandatory_artifact_evidence() -> None:
    payload = _valid_success_candidate_payload()
    payload["artifact_manifest"] = None
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(payload)

    payload2 = _valid_success_candidate_payload()
    payload2["development_cv_metrics"] = None
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(payload2)


def test_24_valid_failed_candidate_result() -> None:
    res = CandidateResult.model_validate(_valid_failed_candidate_payload())
    assert res.status == CandidateExecutionStatus.FAILED
    assert res.error_details is not None


def test_25_failed_result_missing_structured_error_or_having_fabricated_metrics() -> None:
    p1 = _valid_failed_candidate_payload()
    p1["error_details"] = None
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p1)

    p2 = _valid_failed_candidate_payload()
    p2["development_cv_metrics"] = _valid_metrics_payload()
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p2)

    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "INTERNAL_ERROR",
                "stage": "training",
                "message": "Traceback (most recent call last): boom",
                "retryable": False,
                "safe_context": {},
            }
        )
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "DATA_VALIDATION_FAILED",
                "stage": "data_validation",
                "message": "Invalid value",
                "retryable": False,
                "safe_context": {"patient_id": "P123"},
            }
        )


def test_26_invalid_candidate_execution_status() -> None:
    payload = _valid_success_candidate_payload()
    payload["status"] = "PARTIAL"
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(payload)


# ---------------------------------------------------------------------------
# Scenarios 27–30: JudgeFeedback
# ---------------------------------------------------------------------------


def test_27_valid_judge_feedback() -> None:
    fb = JudgeFeedback.model_validate(_valid_judge_feedback_payload())
    assert fb.verdict == JudgeVerdict.PASS
    assert fb.eligible_for_champion_selection is True


def test_28_invalid_judge_verdict() -> None:
    payload = _valid_judge_feedback_payload()
    payload["verdict"] = "MAYBE"
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(payload)


def test_29_fail_candidate_marked_eligible_rejected() -> None:
    payload = _valid_judge_feedback_payload()
    payload["verdict"] = "FAIL"
    payload["failed_gates"] = ["LEAKAGE_CHECK_FAILED"]
    payload["eligible_for_champion_selection"] = True
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(payload)


def test_30_inconclusive_candidate_marked_eligible_rejected() -> None:
    payload = _valid_judge_feedback_payload()
    payload["verdict"] = "INCONCLUSIVE"
    payload["eligible_for_champion_selection"] = True
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(payload)


# ---------------------------------------------------------------------------
# Scenarios 31–36: Round-trip, Extra Fields, Nested IDs, Examples, Scopes, Stub
# ---------------------------------------------------------------------------


def test_31_json_serialization_and_deserialization_round_trip() -> None:
    models = [
        ExperimentRequest.model_validate(_valid_request_payload()),
        MetricsReport.model_validate(_valid_metrics_payload()),
        ArtifactManifest.model_validate(_valid_manifest_payload()),
        ArtifactProvenance.model_validate(_valid_provenance_payload()),
        CandidateResult.model_validate(_valid_success_candidate_payload()),
        CandidateResult.model_validate(_valid_failed_candidate_payload()),
        JudgeFeedback.model_validate(_valid_judge_feedback_payload()),
    ]
    for model in models:
        raw_json = model.model_dump_json()
        reloaded = type(model).model_validate_json(raw_json)
        assert reloaded == model


def test_32_rejection_of_unknown_contract_fields() -> None:
    for cls, builder in (
        (MetricsReport, _valid_metrics_payload),
        (ArtifactManifest, _valid_manifest_payload),
        (ArtifactProvenance, _valid_provenance_payload),
        (CandidateResult, _valid_success_candidate_payload),
        (JudgeFeedback, _valid_judge_feedback_payload),
    ):
        payload = deepcopy(builder())
        payload["unexpected_extra_field"] = "forbidden"
        with pytest.raises(ValidationError):
            cls.model_validate(payload)


def test_33_inconsistent_experiment_identifiers_across_nested_contracts() -> None:
    payload = _valid_success_candidate_payload()
    payload["artifact_manifest"]["experiment_id"] = "exp-different-9999"
    # Update URI to match manifest's own experiment_id so CandidateResult validator catches mismatch
    payload["artifact_manifest"]["artifact_uri"] = (
        "artifacts/synthetic-run-001/exp-different-9999/pipeline.joblib"
    )
    payload["artifact_manifest"]["provenance_uri"] = (
        "artifacts/synthetic-run-001/exp-different-9999/provenance.json"
    )
    with pytest.raises(ValidationError, match="experiment_id"):
        CandidateResult.model_validate(payload)

    payload2 = _valid_success_candidate_payload()
    payload2["artifact_manifest"]["model_type"] = "random_forest"
    payload2["artifact_manifest"]["hyperparameters"] = {"n_estimators": 50}
    with pytest.raises(ValidationError, match="model_type"):
        CandidateResult.model_validate(payload2)


def test_34_synthetic_example_payload_validation() -> None:
    req = ExperimentRequest.model_validate_json(
        (EXAMPLES_DIR / "experiment_request.json").read_text(encoding="utf-8")
    )
    succ = CandidateResult.model_validate_json(
        (EXAMPLES_DIR / "candidate_success.json").read_text(encoding="utf-8")
    )
    fail = CandidateResult.model_validate_json(
        (EXAMPLES_DIR / "candidate_failure.json").read_text(encoding="utf-8")
    )
    judge = JudgeFeedback.model_validate_json(
        (EXAMPLES_DIR / "judge_feedback.json").read_text(encoding="utf-8")
    )

    assert req.experiment_id == succ.experiment_id == judge.experiment_id
    assert succ.status == CandidateExecutionStatus.SUCCESS
    assert fail.status == CandidateExecutionStatus.FAILED
    assert judge.verdict == JudgeVerdict.PASS
    assert any("SYNTHETIC" in w for w in succ.warnings)
    validate_request_result_binding(req, succ)
    validate_candidate_judge_binding(succ, judge)


def test_35_separation_of_development_and_restricted_evaluation_scopes() -> None:
    p1 = _valid_success_candidate_payload()
    p1["development_cv_metrics"] = _valid_metrics_payload("restricted_final_evaluation")
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p1)

    p2 = _valid_success_candidate_payload()
    p2["validation_metrics"] = _valid_metrics_payload("restricted_final_evaluation")
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p2)

    p3 = _valid_judge_feedback_payload()
    p3["independently_verified_metrics"] = _valid_metrics_payload("restricted_final_evaluation")
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(p3)

    fold_ok = MetricsReport.model_validate(_valid_metrics_payload("development_cv_fold", fold_index=0))
    assert fold_ok.fold_index == 0
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(_valid_metrics_payload("development_cv_fold", fold_index=None))
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(_valid_metrics_payload("development_cv_oof", fold_index=0))


def test_36_train_candidate_stub_raises_not_implemented() -> None:
    req = ExperimentRequest.model_validate(_valid_request_payload())
    ctx = TrainingRuntimeContext()
    with pytest.raises(NotImplementedError):
        train_candidate(req, ctx)


# ---------------------------------------------------------------------------
# Phase 2.1 Explicit Regression Tests for All 8 Independent Review Scenarios
# ---------------------------------------------------------------------------


def test_adv_a1_logistic_elasticnet_requires_non_null_l1_ratio_and_valid_solver_combo() -> None:
    # Confirmed failure A1: elasticnet + saga without l1_ratio must fail
    req_missing = _valid_request_payload()
    req_missing["hyperparameters"] = {"penalty": "elasticnet", "solver": "saga"}
    with pytest.raises(ValidationError, match="l1_ratio"):
        ExperimentRequest.model_validate(req_missing)

    # Explicit null l1_ratio with elasticnet must also fail
    req_null = _valid_request_payload()
    req_null["hyperparameters"] = {"penalty": "elasticnet", "solver": "saga", "l1_ratio": None}
    with pytest.raises(ValidationError, match="l1_ratio"):
        ExperimentRequest.model_validate(req_null)

    # Incompatible penalty=None with solver='liblinear' must fail
    req_none_liblinear = _valid_request_payload()
    req_none_liblinear["hyperparameters"] = {"penalty": None, "solver": "liblinear"}
    with pytest.raises(ValidationError, match="Incompatible"):
        ExperimentRequest.model_validate(req_none_liblinear)

    # Valid elasticnet with l1_ratio and valid penalty=None with lbfgs must succeed
    req_ok_elastic = _valid_request_payload()
    req_ok_elastic["hyperparameters"] = {"penalty": "elasticnet", "solver": "saga", "l1_ratio": 0.5}
    assert ExperimentRequest.model_validate(req_ok_elastic).hyperparameters["l1_ratio"] == 0.5

    req_ok_none = _valid_request_payload()
    req_ok_none["hyperparameters"] = {"penalty": None, "solver": "lbfgs"}
    assert ExperimentRequest.model_validate(req_ok_none).hyperparameters["penalty"] is None


@pytest.mark.parametrize("model_type", ["random_forest", "xgboost"])
@pytest.mark.parametrize("bad_n_jobs", ["bad", True, 1.5, 0, -1, -2, 64, None])
def test_adv_a2_invalid_n_jobs_rejected_for_tree_models(
    model_type: str, bad_n_jobs: object
) -> None:
    payload = _valid_request_payload()
    payload["model_type"] = model_type
    payload["hyperparameters"] = {"n_estimators": 100, "n_jobs": bad_n_jobs}
    with pytest.raises(ValidationError, match="n_jobs"):
        ExperimentRequest.model_validate(payload)


def test_adv_a2_valid_bounded_n_jobs_accepted() -> None:
    for model_type in ("random_forest", "xgboost"):
        payload = _valid_request_payload()
        payload["model_type"] = model_type
        payload["hyperparameters"] = {"n_estimators": 100, "n_jobs": 4}
        req = ExperimentRequest.model_validate(payload)
        assert req.hyperparameters["n_jobs"] == 4


@pytest.mark.parametrize(
    "bad_id",
    [
        "valid-id\n",
        "valid-id\r",
        "valid-id\t",
        "valid-id ",
        " valid-id",
        "valid\nid",
        "valid-id.",
    ],
)
def test_adv_b1_identifier_whitespace_newline_trailing_dot_rejected(bad_id: str) -> None:
    payload = _valid_request_payload()
    payload["experiment_id"] = bad_id
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize(
    "bad_digest",
    [
        ("a" * 64) + "\n",
        ("a" * 64) + "\r\n",
        ("a" * 64) + " ",
        "\t" + ("a" * 64),
        ("a" * 63) + "g",
    ],
)
def test_adv_b2_sha256_whitespace_and_newline_rejected(bad_digest: str) -> None:
    payload = _valid_request_payload()
    payload["dataset_fingerprint"] = bad_digest
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


def test_adv_c_evaluation_protocol_compatibility_enforced() -> None:
    # Confirmed scenario C: unknown protocol version rejected everywhere
    req = _valid_request_payload()
    req["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        ExperimentRequest.model_validate(req)

    met = _valid_metrics_payload()
    met["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        MetricsReport.model_validate(met)

    man = _valid_manifest_payload()
    man["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        ArtifactManifest.model_validate(man)

    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        TrainingRuntimeContext(evaluation_protocol_version="unknown")

    # Supported runtime registry can register future version explicitly
    ctx = TrainingRuntimeContext(
        supported_evaluation_protocol_versions=("v2-sgkf5-dev-1.0", "v2-sgkf5-dev-2.0"),
        evaluation_protocol_version="v2-sgkf5-dev-2.0",
    )
    assert "v2-sgkf5-dev-2.0" in ctx.supported_evaluation_protocol_versions


def test_adv_d1_d2_artifact_uri_authority_and_cross_run_binding_rejected() -> None:
    # Confirmed failure D1: mlflow-artifacts:// authority rejected
    man_d1 = _valid_manifest_payload()
    man_d1["artifact_uri"] = "mlflow-artifacts://etc/exp-logreg-0001/pipeline.joblib"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(man_d1)

    # Confirmed failure D2: artifact referencing another run_id rejected at both Manifest & CandidateResult
    man_d2 = _valid_manifest_payload()
    man_d2["artifact_uri"] = "artifacts/wrong-run/exp-logreg-0001/pipeline.joblib"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(man_d2)

    cand_d2 = _valid_success_candidate_payload()
    cand_d2["artifact_manifest"]["run_id"] = "wrong-run"
    cand_d2["artifact_manifest"]["artifact_uri"] = (
        "artifacts/wrong-run/exp-logreg-0001/pipeline.joblib"
    )
    cand_d2["artifact_manifest"]["provenance_uri"] = (
        "artifacts/wrong-run/exp-logreg-0001/provenance.json"
    )
    with pytest.raises(ValidationError, match="run_id"):
        CandidateResult.model_validate(cand_d2)


def test_adv_e_metric_mathematical_consistency_and_undefined_checks() -> None:
    # Confirmed failure E: accuracy=1.0 against TN=11672,FP=4023,FN=1857,TP=3448 (N=21000) rejected
    succ = json.loads((EXAMPLES_DIR / "candidate_success.json").read_text(encoding="utf-8"))
    bad_metrics = deepcopy(succ["development_cv_metrics"])
    bad_metrics["accuracy"] = 1.0
    with pytest.raises(ValidationError, match="accuracy="):
        MetricsReport.model_validate(bad_metrics)

    # Fabricated precision/recall/f1 rejected
    for field, wrong in [("precision", 0.90), ("recall", 0.10), ("specificity", 0.99), ("f1", 0.95)]:
        m = deepcopy(succ["development_cv_metrics"])
        m[field] = wrong
        with pytest.raises(ValidationError, match=f"{field}="):
            MetricsReport.model_validate(m)

    # Fabricated defined precision when TP+FP==0 must be rejected
    zero_pred = {
        "evaluation_scope": "development_cv_oof",
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "fold_index": None,
        "sample_count": 100,
        "positive_count": 25,
        "negative_count": 75,
        "decision_threshold": 0.5,
        "auroc": 0.5,
        "average_precision": 0.25,
        "accuracy": 0.75,
        "precision": 0.0,  # invalid: must be None when TP+FP=0
        "recall": 0.0,
        "f1": 0.0,
        "specificity": 1.0,
        "brier_score": 0.25,
        "confusion_matrix": {"tn": 75, "fp": 0, "fn": 25, "tp": 0},
        "calibration_summary": None,
        "undefined_metric_reasons": {},
    }
    with pytest.raises(ValidationError, match="mathematically undefined"):
        MetricsReport.model_validate(zero_pred)

    # Single-class slice cannot fabricate defined AUROC or average_precision
    all_neg = {
        "evaluation_scope": "development_cv_fold",
        "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
        "fold_index": 0,
        "sample_count": 50,
        "positive_count": 0,
        "negative_count": 50,
        "decision_threshold": 0.5,
        "auroc": 0.5,  # invalid on single-class slice
        "average_precision": None,
        "accuracy": 1.0,
        "precision": None,
        "recall": None,
        "f1": None,
        "specificity": 1.0,
        "brier_score": 0.01,
        "confusion_matrix": {"tn": 50, "fp": 0, "fn": 0, "tp": 0},
        "calibration_summary": None,
        "undefined_metric_reasons": {
            "average_precision": "No positive targets.",
            "precision": "TP+FP=0.",
            "recall": "TP+FN=0.",
            "f1": "2TP+FP+FN=0.",
        },
    }
    with pytest.raises(ValidationError, match="auroc"):
        MetricsReport.model_validate(all_neg)

    # FoldSummaryMetrics allows fold-averaged ratios without pooled confusion matrix
    summary = FoldSummaryMetrics(
        fold_count=5,
        auroc_mean=0.75,
        auroc_std=0.02,
        average_precision_mean=0.52,
        average_precision_std=0.03,
        brier_score_mean=0.19,
        brier_score_std=0.01,
    )
    assert summary.fold_count == 5


# ---------------------------------------------------------------------------
# Phase 2.1 Additional Hardening Tests (Section 9 & 10)
# ---------------------------------------------------------------------------


def test_hardening_request_to_result_binding() -> None:
    req = ExperimentRequest.model_validate(_valid_request_payload())
    succ = CandidateResult.model_validate(_valid_success_candidate_payload())
    prov = ArtifactProvenance.model_validate(_valid_provenance_payload())
    ctx = TrainingRuntimeContext()

    # Exact match passes
    validate_request_result_binding(req, succ, provenance=prov, runtime_context=ctx)

    # Resolved estimator defaults added in result+manifest remain accepted if requested params match
    succ_with_defaults = _valid_success_candidate_payload()
    succ_with_defaults["hyperparameters"]["class_weight"] = None
    succ_with_defaults["artifact_manifest"]["hyperparameters"]["class_weight"] = None
    validate_request_result_binding(
        req,
        CandidateResult.model_validate(succ_with_defaults),
        provenance=prov,
        runtime_context=ctx,
    )

    # Mismatched random_seed or dataset_fingerprint or validation holdout violation fails
    bad_seed = _valid_success_candidate_payload()
    bad_seed["artifact_manifest"]["random_seed"] = 99
    with pytest.raises(ValueError, match="random_seed"):
        validate_request_result_binding(req, CandidateResult.model_validate(bad_seed))

    bad_val = _valid_success_candidate_payload()
    bad_val["validation_metrics"] = _valid_metrics_payload("official_validation_holdout")
    with pytest.raises(ValueError, match="holdout scoring"):
        validate_request_result_binding(
            req, CandidateResult.model_validate(bad_val), runtime_context=ctx
        )


def test_hardening_candidate_to_judge_binding_and_dummy_exclusion() -> None:
    succ = CandidateResult.model_validate(_valid_success_candidate_payload())
    fb = JudgeFeedback.model_validate(_valid_judge_feedback_payload())
    validate_candidate_judge_binding(succ, fb)

    # FAILED candidate cannot receive PASS verdict
    failed_cand = CandidateResult.model_validate(_valid_failed_candidate_payload())
    bad_fb = _valid_judge_feedback_payload()
    bad_fb["experiment_id"] = failed_cand.experiment_id
    with pytest.raises(ValueError, match="FAILED CandidateResult"):
        validate_candidate_judge_binding(failed_cand, JudgeFeedback.model_validate(bad_fb))

    # DummyClassifier can never be marked eligible_for_champion_selection=True
    dummy_cand_payload = _valid_success_candidate_payload()
    dummy_cand_payload["model_type"] = "dummy_prior"
    dummy_cand_payload["hyperparameters"] = {"strategy": "prior"}
    dummy_cand_payload["artifact_manifest"]["model_type"] = "dummy_prior"
    dummy_cand_payload["artifact_manifest"]["hyperparameters"] = {"strategy": "prior"}
    dummy_cand = CandidateResult.model_validate(dummy_cand_payload)
    with pytest.raises(ValueError, match="dummy_prior"):
        validate_candidate_judge_binding(dummy_cand, fb)


def test_hardening_frozen_contract_immutability() -> None:
    req = ExperimentRequest.model_validate(_valid_request_payload())
    with pytest.raises(ValidationError):
        req.experiment_id = "mutated-id"  # type: ignore[misc]

    fb = JudgeFeedback.model_validate(_valid_judge_feedback_payload())
    with pytest.raises(ValidationError):
        fb.eligible_for_champion_selection = False  # type: ignore[misc]


def test_coordination_decision_matrix_counts_consistent() -> None:
    dm = json.loads(DECISION_MATRIX_PATH.read_text(encoding="utf-8"))
    decisions = dm["decisions"]
    blocking = sum(1 for d in decisions if d["blocking"])
    non_blocking = sum(1 for d in decisions if not d["blocking"])
    approved = sum(1 for d in decisions if d["approval_status"] == "APPROVED")
    proposed = sum(1 for d in decisions if d["approval_status"] == "PROPOSED")

    assert dm["summary"]["total_decisions"] == len(decisions) == 20
    assert dm["summary"]["blocking_count"] == blocking == 16
    assert dm["summary"]["non_blocking_count"] == non_blocking == 4
    assert dm["summary"]["approved_count"] == approved == 1
    assert dm["summary"]["proposed_count"] == proposed == 19

    coord_md = TEAM_COORDINATION_PATH.read_text(encoding="utf-8")
    assert f"**{blocking} blocking items**" in coord_md
