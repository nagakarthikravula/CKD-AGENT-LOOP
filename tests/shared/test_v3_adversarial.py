"""Dedicated V3 adversarial tests covering Stage P attack vectors and bypasses."""

from __future__ import annotations

import math

from pydantic import ValidationError
import pytest

from shared import (
    ArtifactProvenance,
    CandidateResult,
    ExperimentRequest,
    StructuredError,
    revalidate_candidate_result,
    serialize_canonical_json,
    validate_production_candidate_acceptance,
)
from shared.hyperparameters import validate_production_resolved_hyperparameters
from tests.shared.conftest import (
    make_artifact_provenance_payload,
    make_experiment_request_payload,
    make_failed_candidate_result_payload,
    make_initial_active_request_hyperparameters,
    make_metrics_payload,
    make_production_resolved_hyperparameters,
    make_success_candidate_result_payload,
)


def _production_bundle(
    model_type: str = "xgboost",
    requested_hp: dict[str, object] | None = None,
    *,
    trusted_n_jobs: int = 2,
    attempt: int = 1,
) -> tuple[ExperimentRequest, CandidateResult, ArtifactProvenance]:
    req_hp = (
        make_initial_active_request_hyperparameters(model_type)
        if requested_hp is None
        else requested_hp
    )
    res_hp = make_production_resolved_hyperparameters(
        model_type,
        trusted_n_jobs=trusted_n_jobs,
        requested_hp=req_hp,
    )
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            attempt=attempt,
            model_type=model_type,
            hyperparameters=req_hp,
        )
    )
    res = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            attempt=attempt,
            model_type=model_type,
            hyperparameters=req_hp,
            resolved_hyperparameters=res_hp,
        )
    )
    prov = ArtifactProvenance.model_validate(
        make_artifact_provenance_payload(
            attempt=attempt,
            model_type=model_type,
            requested_hyperparameters=req_hp,
            resolved_hyperparameters=res_hp,
        )
    )
    return req, res, prov


@pytest.mark.parametrize(
    "model_type,omitted_key",
    [
        ("logistic_regression", "random_state"),
        ("logistic_regression", "solver"),
        ("logistic_regression", "max_iter"),
        ("logistic_regression", "class_weight"),
        ("random_forest", "bootstrap"),
        ("random_forest", "random_state"),
        ("random_forest", "n_jobs"),
        ("random_forest", "max_depth"),
        ("xgboost", "random_state"),
        ("xgboost", "n_jobs"),
        ("xgboost", "tree_method"),
        ("xgboost", "eval_metric"),
        ("xgboost", "objective"),
        ("xgboost", "device"),
        ("xgboost", "gamma"),
        ("xgboost", "reg_alpha"),
        ("xgboost", "reg_lambda"),
    ],
)
def test_adv_v3_missing_production_fixed_or_tunable_param_rejected(model_type, omitted_key):
    full = make_production_resolved_hyperparameters(model_type, trusted_n_jobs=2)
    incomplete = {k: v for k, v in full.items() if k != omitted_key}
    with pytest.raises(ValueError, match="Incomplete"):
        validate_production_resolved_hyperparameters(
            model_type,
            incomplete,
            trusted_n_jobs=2,
        )


@pytest.mark.parametrize(
    "model_type,override",
    [
        ("dummy_prior", {"strategy": "stratified"}),
        ("logistic_regression", {"solver": "lbfgs", "penalty": "l2"}),
        ("logistic_regression", {"max_iter": 1000}),
        ("logistic_regression", {"random_state": 99}),
        ("logistic_regression", {"penalty": "elasticnet", "solver": "saga", "l1_ratio": 0.5}),
        ("random_forest", {"random_state": 7}),
        ("random_forest", {"bootstrap": False}),
        ("random_forest", {"bootstrap": 1}),
        ("random_forest", {"n_jobs": 8}),
        ("xgboost", {"random_state": 0}),
        ("xgboost", {"n_jobs": 8}),
        ("xgboost", {"tree_method": "approx"}),
        ("xgboost", {"eval_metric": "auc"}),
        ("xgboost", {"objective": "binary:hinge"}),
        ("xgboost", {"device": "cuda"}),
        ("xgboost", {"gamma": 0.1}),
        ("xgboost", {"reg_alpha": 0.01}),
        ("xgboost", {"gamma": True}),
    ],
)
def test_adv_v3_contradictory_production_fixed_params_rejected(model_type, override):
    full = make_production_resolved_hyperparameters(model_type, trusted_n_jobs=2)
    bad = {**full, **override}
    with pytest.raises(ValueError):
        validate_production_resolved_hyperparameters(
            model_type,
            bad,
            trusted_n_jobs=2,
        )


@pytest.mark.parametrize(
    "model_type,foreign_key,foreign_val",
    [
        ("dummy_prior", "random_state", 42),
        ("logistic_regression", "n_jobs", 2),
        ("logistic_regression", "bootstrap", True),
        ("random_forest", "tree_method", "hist"),
        ("random_forest", "objective", "binary:logistic"),
        ("xgboost", "bootstrap", True),
        ("xgboost", "solver", "liblinear"),
    ],
)
def test_adv_v3_wrong_model_resolved_keys_rejected(model_type, foreign_key, foreign_val):
    full = make_production_resolved_hyperparameters(model_type, trusted_n_jobs=2)
    with pytest.raises(ValueError):
        validate_production_resolved_hyperparameters(
            model_type,
            {**full, foreign_key: foreign_val},
            trusted_n_jobs=2,
        )


def test_adv_v3_missing_or_mismatched_trusted_n_jobs_never_defaults_to_8():
    req, res, prov = _production_bundle(
        "random_forest",
        make_initial_active_request_hyperparameters("random_forest"),
        trusted_n_jobs=8,
    )

    # Missing explicit trusted_n_jobs must fail loudly rather than defaulting to 8
    with pytest.raises(ValueError, match="trusted_n_jobs"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_development_patient_count=250,
        )

    # runtime_context without trusted_n_jobs also cannot sneak through
    class _PartialCtx:
        max_allowed_n_jobs = 8
        trusted_development_patient_count = 250

    with pytest.raises(ValueError, match="trusted_n_jobs"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            runtime_context=_PartialCtx(),
        )

    # Resolved n_jobs=8 rejected when trusted_n_jobs=2
    with pytest.raises(ValueError, match="above maximum|trusted_n_jobs"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )


def test_adv_v3_missing_provenance_rejected_for_success_and_wrong_patient_total():
    req, res, prov = _production_bundle(
        "logistic_regression",
        make_initial_active_request_hyperparameters("logistic_regression"),
    )

    with pytest.raises(ValueError, match="ArtifactProvenance"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=None,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    # Internally consistent folds totaling 250 rejected when trusted total is 260
    with pytest.raises(ValueError, match="trusted_development_patient_count"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=260,
        )

    # Tampered single fold patient count caught by boundary revalidation
    assert res.fold_metrics is not None
    tampered_folds = list(res.fold_metrics)
    tampered_folds[0] = tampered_folds[0].model_copy(update={"eval_patient_count": 51})
    tampered_res = res.model_copy(update={"fold_metrics": tuple(tampered_folds)})
    with pytest.raises(ValueError, match="consistent across all 5 CV folds"):
        validate_production_candidate_acceptance(
            req,
            tampered_res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )


def test_adv_v3_brier_null_tamper_bypass_caught():
    req, res, prov = _production_bundle(
        "logistic_regression",
        make_initial_active_request_hyperparameters("logistic_regression"),
    )

    # Tamper cv_metrics.brier_score to None via model_copy bypass
    assert res.cv_metrics is not None
    bad_cv = res.cv_metrics.model_copy(update={"brier_score": None})
    bypassed = res.model_copy(update={"cv_metrics": bad_cv})
    with pytest.raises(ValidationError):
        revalidate_candidate_result(bypassed)
    with pytest.raises(ValidationError):
        validate_production_candidate_acceptance(
            req,
            bypassed,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    # Putting brier_score in undefined_metric_reasons also rejected
    bad_metrics = make_metrics_payload(brier_score=0.15)
    bad_metrics["undefined_metric_reasons"] = {"brier_score": "Claimed undefined"}
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(
            {
                **res.model_dump(mode="json"),
                "cv_metrics": bad_metrics,
            }
        )


@pytest.mark.parametrize(
    "bad_context",
    [
        {"campaign_id": "bad campaign with spaces"},
        {"campaign_id": "CON.txt"},
        {"run_id": "../escape"},
        {"experiment_id": "a"},
        {"schema_version": "2.0.0"},
        {"dataset_version": "V9"},
        {"expected_dataset_version": "anything"},
        {"observed_dataset_version": "secret=123"},
        {"feature_schema_version": "1.0"},
        {"feature_bundle": "minimal_v1"},
        {"preprocessing_profile": "custom_scaler"},
        {"evaluation_protocol_version": "v1-sgkf5"},
        {"training_protocol_version": "v1-train"},
        {"model_type": "catboost"},
        {"stage": "judge_evaluation"},
        {"error_detail_code": "lowercase_not_allowed"},
        {"error_detail_code": "BAD DETAIL WITH SPACES"},
        {"column_name": "patient_id=SYNTH_123"},
        {"column_name": "\\\\fileserver\\share\\data.csv"},
        {"parameter_name": "not valid param!"},
        {"field_name": "../../etc/passwd"},
        {"expected_version": "v1 .. v2"},
        {"attempt": 0},
        {"attempt": 10_001},
        {"attempt": 10**100},
        {"fold_index": -1},
        {"fold_index": 5},
        {"missing_column_count": 10_001},
        {"mlflow_status_code": 10**6},
        {"duration_seconds": math.nan},
        {"duration_seconds": -0.001},
    ],
)
def test_adv_v3_structured_error_semantic_context_violations(bad_context):
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "DATA_VALIDATION_FAILED",
                "stage": "data_validation",
                "message": "Safe controlled summary.",
                "retryable": False,
                "safe_context": bad_context,
            }
        )


def test_adv_v3_active_attempt_bypass_canonical_json_and_failed_guard():
    req_ok, _, prov_ok = _production_bundle("dummy_prior", {}, attempt=1)
    fail = CandidateResult.model_validate(
        make_failed_candidate_result_payload(
            attempt=1,
            model_type="dummy_prior",
            hyperparameters={},
        )
    )

    # FAILED with attempt=3 rejected at production acceptance
    lr_hp = make_initial_active_request_hyperparameters("logistic_regression")
    req_3 = ExperimentRequest.model_validate(
        make_experiment_request_payload(attempt=3, hyperparameters=lr_hp)
    )
    fail_3 = CandidateResult.model_validate(
        make_failed_candidate_result_payload(attempt=3, hyperparameters=lr_hp)
    )
    with pytest.raises(ValueError, match="active campaign limit"):
        validate_production_candidate_acceptance(
            req_3,
            fail_3,
            provenance=None,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    # FAILED paired with non-None provenance rejected even at attempt=1
    with pytest.raises(ValueError, match="FAILED"):
        validate_production_candidate_acceptance(
            req_ok,
            fail,
            provenance=prov_ok,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    # Canonical serialization deterministic across input dict insertion order
    xgb_hp = make_initial_active_request_hyperparameters("xgboost")
    req_a, res_a, prov_a = _production_bundle("xgboost", xgb_hp)
    req_b, res_b, prov_b = _production_bundle(
        "xgboost",
        dict(reversed(list(xgb_hp.items()))),
    )
    assert serialize_canonical_json(req_a) == serialize_canonical_json(req_b)
    assert serialize_canonical_json(res_a) == serialize_canonical_json(res_b)
    assert serialize_canonical_json(prov_a) == serialize_canonical_json(prov_b)

    # object.__setattr__ bypass caught at validate_production_candidate_acceptance
    object.__setattr__(
        res_a,
        "resolved_hyperparameters",
        {**dict(res_a.resolved_hyperparameters or {}), "random_state": 999},
    )
    with pytest.raises(ValueError, match="random_state"):
        validate_production_candidate_acceptance(
            req_a,
            res_a,
            provenance=prov_a,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )
