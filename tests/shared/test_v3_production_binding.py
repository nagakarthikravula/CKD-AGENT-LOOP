"""Phase 2.7 (V3) ML-facing production binding, bounds, Brier, and context tests."""

from __future__ import annotations

import math
from types import MappingProxyType

from pydantic import ValidationError
import pytest

from shared import (
    ArtifactProvenance,
    CandidateResult,
    ExperimentRequest,
    MetricsReport,
    StructuredError,
    TransformedFeatureMetadata,
    validate_complete_candidate_lineage,
    validate_production_candidate_acceptance,
)
from shared.constants import AUTHORIZED_V2_PREDICTORS
from shared.hyperparameters import (
    validate_agent_hyperparameters,
    validate_model_hyperparameters,
    validate_production_resolved_hyperparameters,
    validate_resolved_hyperparameters,
)
from shared.validators import validate_attempt
from tests.shared.conftest import (
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    make_artifact_provenance_payload,
    make_experiment_request_payload,
    make_failed_candidate_result_payload,
    make_initial_active_request_hyperparameters,
    make_metrics_payload,
    make_production_resolved_hyperparameters,
    make_success_candidate_result_payload,
)


class _TrustedProductionRuntime:
    def __init__(
        self,
        *,
        trusted_n_jobs: int = 2,
        trusted_development_patient_count: int = 250,
        allow_validation_holdout_scoring: bool = False,
        max_allowed_n_jobs: int | None = None,
    ) -> None:
        self.trusted_n_jobs = trusted_n_jobs
        self.trusted_development_patient_count = trusted_development_patient_count
        self.allow_validation_holdout_scoring = allow_validation_holdout_scoring
        if max_allowed_n_jobs is not None:
            self.max_allowed_n_jobs = max_allowed_n_jobs


def _build_production_bundle(
    model_type: str,
    requested_hp: dict[str, object],
    *,
    trusted_n_jobs: int = 2,
    attempt: int = 1,
    validation_metrics: dict[str, object] | None = None,
) -> tuple[ExperimentRequest, CandidateResult, ArtifactProvenance]:
    res_hp = make_production_resolved_hyperparameters(
        model_type,
        trusted_n_jobs=trusted_n_jobs,
        requested_hp=requested_hp,
    )
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            attempt=attempt,
            model_type=model_type,
            hyperparameters=requested_hp,
        )
    )
    res = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            attempt=attempt,
            model_type=model_type,
            hyperparameters=requested_hp,
            resolved_hyperparameters=res_hp,
            validation_metrics=validation_metrics,
        )
    )
    prov = ArtifactProvenance.model_validate(
        make_artifact_provenance_payload(
            attempt=attempt,
            model_type=model_type,
            requested_hyperparameters=requested_hp,
            resolved_hyperparameters=res_hp,
        )
    )
    return req, res, prov


@pytest.mark.parametrize(
    "model_type,req_hp",
    [
        ("dummy_prior", {}),
        ("dummy_prior", {"strategy": "prior"}),
        ("logistic_regression", {"C": 0.5, "penalty": "l1", "class_weight": None}),
        (
            "random_forest",
            {
                "n_estimators": 200,
                "max_depth": 8,
                "min_samples_split": 4,
                "min_samples_leaf": 2,
                "max_features": "sqrt",
                "class_weight": None,
            },
        ),
        (
            "xgboost",
            {
                "n_estimators": 150,
                "max_depth": 4,
                "learning_rate": 0.05,
                "subsample": 0.85,
                "colsample_bytree": 0.85,
                "min_child_weight": 2,
                "reg_lambda": 1.0,
                "scale_pos_weight": 2,
            },
        ),
    ],
)
@pytest.mark.parametrize("trusted_n_jobs", [2, 8, 16, 32])
def test_v3_production_candidate_acceptance_succeeds_for_all_models(
    model_type, req_hp, trusted_n_jobs
):
    req, res, prov = _build_production_bundle(
        model_type,
        req_hp,
        trusted_n_jobs=trusted_n_jobs,
    )
    validate_production_candidate_acceptance(
        req,
        res,
        provenance=prov,
        trusted_n_jobs=trusted_n_jobs,
        trusted_development_patient_count=250,
    )


def test_v3_production_acceptance_via_trusted_runtime_context():
    req, res, prov = _build_production_bundle(
        "random_forest",
        make_initial_active_request_hyperparameters("random_forest"),
        trusted_n_jobs=2,
        attempt=2,
    )
    validate_production_candidate_acceptance(
        req,
        res,
        provenance=prov,
        runtime_context=_TrustedProductionRuntime(
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
            max_allowed_n_jobs=4,
        ),
    )


def test_v3_production_acceptance_preserves_failed_candidates():
    hp = make_initial_active_request_hyperparameters("logistic_regression")
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(attempt=2, hyperparameters=hp)
    )
    fail = CandidateResult.model_validate(
        make_failed_candidate_result_payload(attempt=2, hyperparameters=hp)
    )
    validate_production_candidate_acceptance(
        req,
        fail,
        provenance=None,
        trusted_n_jobs=2,
        trusted_development_patient_count=250,
    )


def test_v3_three_hyperparameter_domains_remain_distinct():
    # Domain 1 preserves elasticnet, non-prior dummy, and XGB gamma/reg_alpha
    assert validate_model_hyperparameters(
        "dummy_prior", {"strategy": "stratified"}
    ) == {"strategy": "stratified"}
    assert validate_model_hyperparameters(
        "logistic_regression",
        {"solver": "saga", "penalty": "elasticnet", "l1_ratio": 0.3},
    )["l1_ratio"] == 0.3
    assert validate_model_hyperparameters(
        "xgboost", {"gamma": 2.5, "reg_alpha": 1.5}
    ) == {"gamma": 2.5, "reg_alpha": 1.5}

    # Domain 2 rejects fixed/runtime keys in Agent campaign requests
    for bad_model, bad_hp in (
        ("logistic_regression", {"penalty": "elasticnet"}),
        ("logistic_regression", {"l1_ratio": 0.5}),
        ("random_forest", {"bootstrap": True}),
        ("xgboost", {"gamma": 0.0}),
        ("xgboost", {"reg_alpha": 0.0}),
    ):
        with pytest.raises(ValueError):
            validate_agent_hyperparameters(bad_model, bad_hp)

    # Domain 3a accepts general resolved runtime-pinned keys per model
    res_rf = validate_resolved_hyperparameters(
        "random_forest",
        {"n_estimators": 100, "random_state": 0, "bootstrap": False, "n_jobs": 16},
    )
    assert res_rf["bootstrap"] is False
    res_xgb = validate_resolved_hyperparameters(
        "xgboost",
        {
            "n_estimators": 100,
            "tree_method": "approx",
            "eval_metric": "aucpr",
            "objective": "binary:logistic",
            "device": "cpu",
            "random_state": 42,
        },
    )
    assert res_xgb["eval_metric"] == "aucpr"

    # Domain 3b production resolved requires exact fixed values (would reject bootstrap=False / approx)
    with pytest.raises(ValueError):
        validate_production_resolved_hyperparameters(
            "random_forest",
            make_production_resolved_hyperparameters("random_forest") | {"bootstrap": False},
            trusted_n_jobs=2,
        )


def test_v3_stage_d_resolved_parameter_model_isolation_and_strict_types():
    for bad_model, bad_hp in (
        ("logistic_regression", {"C": 1.0, "bootstrap": True}),
        ("xgboost", {"n_estimators": 100, "bootstrap": True}),
        ("random_forest", {"n_estimators": 100, "bootstrap": 1}),
        ("random_forest", {"n_estimators": 100, "objective": "binary:logistic"}),
        ("random_forest", {"n_estimators": 100, "device": "cpu"}),
        ("xgboost", {"n_estimators": 100, "objective": "binary:hinge"}),
        ("xgboost", {"n_estimators": 100, "device": "cuda"}),
        ("xgboost", {"n_estimators": 100, "random_state": -1}),
        ("xgboost", {"n_estimators": 100, "random_state": 2_147_483_648}),
        ("xgboost", {"n_estimators": 100, "random_state": True}),
        ("dummy_prior", {"strategy": "prior", "random_state": 42}),
    ):
        with pytest.raises(ValueError):
            validate_resolved_hyperparameters(bad_model, bad_hp)


@pytest.mark.parametrize(
    "model_type,key,valid_vals,invalid_vals",
    [
        ("logistic_regression", "C", [1e-9, 1.0, 1_000_000.0, 1_000_000], [0, -1, 1_000_000.01, math.nan, math.inf, True]),
        ("logistic_regression", "max_iter", [50, 2000, 100_000], [49, 100_001, True, 2000.0]),
        ("random_forest", "n_estimators", [1, 2000], [0, 2001, True, 10**100]),
        ("random_forest", "max_depth", [None, 1, 128], [0, 129, True, 8.0]),
        ("random_forest", "min_samples_split", [2, 21_000], [1, 21_001, 10**100, True]),
        ("random_forest", "min_samples_leaf", [1, 10_500], [0, 10_501, 10**100, True]),
        ("random_forest", "max_features", [None, "sqrt", "log2", 0.5, 1.0, 1, 1_024], [0, 1_025, 0.0, 1.01, True, "auto"]),
        ("xgboost", "n_estimators", [1, 5000], [0, 5001, True, 10**100]),
        ("xgboost", "max_depth", [1, 16], [0, 17, True]),
        ("xgboost", "learning_rate", [0.001, 1.0], [0.0, 1.01, math.nan, True]),
        ("xgboost", "subsample", [0.01, 1.0], [0.0, 1.01, math.inf, True]),
        ("xgboost", "colsample_bytree", [0.01, 1.0], [0.0, 1.01, math.inf, True]),
        ("xgboost", "min_child_weight", [0, 0.0, 1_000_000.0], [-0.01, 1_000_000.01, math.nan, True]),
        ("xgboost", "gamma", [0, 0.0, 1_000_000.0], [-0.01, 1_000_000.01, math.nan, True]),
        ("xgboost", "reg_alpha", [0, 0.0, 1_000_000.0], [-0.01, 1_000_000.01, math.nan, True]),
        ("xgboost", "reg_lambda", [0, 0.0, 1_000_000.0], [-0.01, 1_000_000.01, math.nan, True]),
        ("xgboost", "scale_pos_weight", [1, 0.5, 1_000_000.0], [0, -1, 1_000_000.01, math.inf, True]),
    ],
)
def test_v3_exact_project_numerical_bounds(model_type, key, valid_vals, invalid_vals):
    for good in valid_vals:
        out = validate_model_hyperparameters(
            model_type,
            MappingProxyType({key: good}),
            max_allowed_n_jobs=32,
        )
        assert out[key] == good
    for bad in invalid_vals:
        with pytest.raises(ValueError):
            validate_model_hyperparameters(
                model_type,
                {key: bad},
                max_allowed_n_jobs=32,
            )


def test_v3_general_vs_active_attempt_bounds():
    assert validate_attempt(1) == 1
    assert validate_attempt(10_000) == 10_000
    with pytest.raises(ValueError):
        validate_attempt(10_001)
    with pytest.raises(ValueError):
        validate_attempt(10**100)

    req_general = ExperimentRequest.model_validate(make_experiment_request_payload(attempt=10_000))
    assert req_general.attempt == 10_000
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(make_experiment_request_payload(attempt=10_001))

    # Active campaign rejects attempt > 2 even when valid at schema layer
    req_3, res_3, prov_3 = _build_production_bundle(
        "logistic_regression",
        make_initial_active_request_hyperparameters("logistic_regression"),
        attempt=3,
    )
    validate_complete_candidate_lineage(req_3, res_3, provenance=prov_3)
    with pytest.raises(ValueError, match="active campaign limit"):
        validate_production_candidate_acceptance(
            req_3,
            res_3,
            provenance=prov_3,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )


def test_v3_brier_score_required_non_empty_including_single_class():
    # Single-class fold leaves auroc/average_precision None, but brier_score must still be defined
    single_class_ok = MetricsReport.model_validate(
        make_metrics_payload(
            tn=50,
            fp=0,
            fn=0,
            tp=0,
            scope="development_cv_fold",
            fold_index=0,
            auroc=None,
            average_precision=None,
            brier_score=0.02,
        )
    )
    assert single_class_ok.brier_score == 0.02

    single_class_null_brier = make_metrics_payload(
        tn=50,
        fp=0,
        fn=0,
        tp=0,
        scope="development_cv_fold",
        fold_index=0,
        auroc=None,
        average_precision=None,
        brier_score=None,
    )
    with pytest.raises(ValidationError, match="brier_score"):
        MetricsReport.model_validate(single_class_null_brier)


def test_v3_transformed_feature_metadata_legitimate_overlap_preserved():
    meta = TransformedFeatureMetadata(
        input_feature_count=37,
        output_feature_count=41,
        dropped_constant_features=("months_since_last_visit",),
        missing_indicator_features=("months_since_last_visit", "egfr_change_12m"),
        categorical_encoding="OneHotEncoder(handle_unknown='ignore')",
        scaler_policy="StandardScaler()",
        pipeline_steps=("selector", "preprocessor", "estimator"),
    )
    assert "months_since_last_visit" in meta.dropped_constant_features
    assert "months_since_last_visit" in meta.missing_indicator_features

    # Unauthorized column still rejected
    with pytest.raises(ValidationError):
        TransformedFeatureMetadata(
            input_feature_count=37,
            output_feature_count=40,
            dropped_constant_features=("patient_id",),
            missing_indicator_features=(),
            categorical_encoding="OneHotEncoder(handle_unknown='ignore')",
            scaler_policy="StandardScaler()",
            pipeline_steps=("selector", "estimator"),
        )
    assert len(AUTHORIZED_V2_PREDICTORS) == 37


@pytest.mark.parametrize(
    "valid_ctx",
    [
        {
            "campaign_id": "campaign-ckd-001",
            "run_id": "run-session-001",
            "experiment_id": "exp-xgb-0002",
            "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
            "attempt": 2,
            "fold_index": 4,
            "schema_version": "1.0.0",
            "dataset_version": "V2",
            "expected_dataset_version": "V2",
            "observed_dataset_version": "V1",
            "feature_schema_version": "2.0",
            "feature_bundle": "full_v2",
            "preprocessing_profile": "default_v2",
            "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
            "training_protocol_version": "v2-train-pipeline-1.0",
            "model_type": "xgboost",
            "stage": "data_validation",
            "error_detail_code": "DATASET_FINGERPRINT_MISMATCH",
            "column_name": "months_since_last_visit",
            "parameter_name": "learning_rate",
            "field_name": "fold_metrics[0].train_patient_count",
            "expected_count": 37,
            "observed_count": 36,
            "missing_column_count": 1,
            "fingerprint_matched": False,
            "duration_seconds": 0.125,
            "mlflow_status_code": 503,
            "exit_code": 1,
            "max_retries": 2,
            "retry_attempt": 1,
        }
    ],
)
def test_v3_structured_error_semantic_context_accepts_all_valid_keys(valid_ctx):
    err = StructuredError.model_validate(
        {
            "error_code": "DATA_VALIDATION_FAILED",
            "stage": "data_validation",
            "message": "Controlled validation failure summary.",
            "retryable": True,
            "safe_context": valid_ctx,
        }
    )
    assert err.safe_context["attempt"] == 2
    assert err.safe_context["error_detail_code"] == "DATASET_FINGERPRINT_MISMATCH"
