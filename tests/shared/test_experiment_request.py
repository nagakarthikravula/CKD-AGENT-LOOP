"""Tests for ExperimentRequest schema validation and immutability."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from shared.schemas import (
    ExperimentRequest,
    revalidate_experiment_request,
    serialize_canonical_json,
)
from tests.shared.conftest import make_experiment_request_payload


def test_valid_experiment_request_and_identities(request_payload):
    req = ExperimentRequest.model_validate(request_payload)
    assert req.schema_version == "1.0.0"
    assert req.model_type.value == "logistic_regression"
    assert req.logical_identity == ("campaign-ckd-001", "exp-logreg-0001")
    assert req.execution_identity == ("campaign-ckd-001", "exp-logreg-0001", 1)


def test_optional_optuna_and_parent_mlflow_fields_default_none():
    payload = make_experiment_request_payload(
        optuna_trial_number=None,
        parent_mlflow_run_id=None,
    )
    req = ExperimentRequest.model_validate(payload)
    assert req.optuna_trial_number is None
    assert req.parent_mlflow_run_id is None


def test_missing_required_fields_rejected(request_payload):
    for required in (
        "campaign_id",
        "run_id",
        "experiment_id",
        "attempt",
        "model_type",
        "dataset_fingerprint",
        "split_manifest_id",
    ):
        bad = dict(request_payload)
        del bad[required]
        with pytest.raises(ValidationError):
            ExperimentRequest.model_validate(bad)


def test_extra_fields_and_forbidden_aliases_rejected(request_payload):
    for extra_key, extra_val in (
        ("trial_id", "trial-001"),
        ("dataset_path", "data/train.csv"),
        ("artifacts_root", "/tmp/artifacts"),
        ("n_jobs", 2),
        ("max_allowed_n_jobs", 4),
        ("unexpected_field", "x"),
    ):
        bad = dict(request_payload)
        bad[extra_key] = extra_val
        with pytest.raises(ValidationError):
            ExperimentRequest.model_validate(bad)


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("schema_version", "2.0.0"),
        ("schema_version", "1.0.0\n"),
        ("dataset_version", "V1"),
        ("feature_schema_version", "1.0"),
        ("feature_bundle", "minimal_v1"),
        ("preprocessing_profile", "linear_scaled_median_onehot"),
        ("calibration_method", "sigmoid"),
        ("evaluation_protocol_version", "unknown"),
        ("random_seed", 0),
        ("random_seed", True),
        ("random_seed", "42"),
        ("cv_folds", 3),
        ("cv_folds", True),
        ("cv_folds", 5.0),
        ("decision_threshold", 0.4),
        ("decision_threshold", float("nan")),
        ("decision_threshold", float("inf")),
        ("decision_threshold", True),
        ("attempt", 0),
        ("attempt", -1),
        ("attempt", True),
        ("attempt", 1.0),
        ("attempt", "1"),
        ("optuna_trial_number", -1),
        ("optuna_trial_number", True),
        ("optuna_trial_number", 1.5),
        ("parent_mlflow_run_id", "bad.run.id"),
        ("parent_mlflow_run_id", "bad\n"),
    ],
)
def test_invalid_scalar_versions_and_fixed_settings_rejected(
    request_payload, field, bad_value
):
    request_payload[field] = bad_value
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(request_payload)


@pytest.mark.parametrize(
    "bad_id",
    ["", "a", ".hidden", "-dash", "bad space", "CON", "CON.txt", "LPT1.json", "id.", "id\n"],
)
def test_unsafe_identifiers_rejected_across_id_fields(request_payload, bad_id):
    for field in ("campaign_id", "run_id", "experiment_id"):
        bad = dict(request_payload)
        bad[field] = bad_id
        with pytest.raises(ValidationError):
            ExperimentRequest.model_validate(bad)


def test_malformed_sha256_rejected(request_payload):
    for field in ("dataset_fingerprint", "split_manifest_id"):
        for bad in (
            "short",
            "A" * 64,
            "a" * 64 + "\n",
            "g" * 64,
            "split-sgkf5-v2-seed42",
        ):
            bad_payload = dict(request_payload)
            bad_payload[field] = bad
            with pytest.raises(ValidationError):
                ExperimentRequest.model_validate(bad_payload)


@pytest.mark.parametrize(
    "model_type,bad_hp",
    [
        ("dummy_prior", {"strategy": "stratified"}),
        ("logistic_regression", {"solver": "liblinear"}),
        ("logistic_regression", {"max_iter": 2000}),
        ("logistic_regression", {"penalty": "elasticnet"}),
        ("logistic_regression", {"l1_ratio": 0.5}),
        ("logistic_regression", {"penalty": None}),
        ("logistic_regression", {"C": True}),
        ("logistic_regression", {"C": math.nan}),
        ("random_forest", {"n_jobs": 2}),
        ("random_forest", {"bootstrap": True}),
        ("random_forest", {"n_estimators": True}),
        ("xgboost", {"n_jobs": 2}),
        ("xgboost", {"device": "cuda"}),
        ("xgboost", {"random_state": 42}),
        ("xgboost", {"objective": "binary:logistic"}),
        ("xgboost", {"gamma": 0.0}),
        ("xgboost", {"reg_alpha": 0.0}),
        ("xgboost", {"learning_rate": 0.0}),
        ("xgboost", {"trial_id": 1}),
    ],
)
def test_invalid_or_protected_agent_hyperparameters_rejected(
    request_payload, model_type, bad_hp
):
    request_payload["model_type"] = model_type
    request_payload["hyperparameters"] = bad_hp
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(request_payload)


def test_valid_agent_models_accepted():
    for model_type, hp in (
        ("dummy_prior", {}),
        ("dummy_prior", {"strategy": "prior"}),
        ("logistic_regression", {"C": 0.5, "penalty": "l1"}),
        ("random_forest", {"n_estimators": 200, "max_depth": 6}),
        # V3 migration (M1-M2-015/016 Stage G): gamma and reg_alpha are fixed at 0 and
        # no longer Agent-tunable; replaced with tunable reg_lambda.
        ("xgboost", {"n_estimators": 100, "learning_rate": 0.05, "reg_lambda": 1.0}),
    ):
        req = ExperimentRequest.model_validate(
            make_experiment_request_payload(model_type=model_type, hyperparameters=hp)
        )
        assert req.hyperparameters == hp


def test_defensive_copy_and_nested_mutation_protection(request_payload):
    caller_hp = {"C": 1.0, "penalty": "l2"}
    request_payload["hyperparameters"] = caller_hp
    req = ExperimentRequest.model_validate(request_payload)

    # Caller mutation after construction does not affect request
    caller_hp["C"] = -99.0
    assert req.hyperparameters["C"] == 1.0

    # Frozen attribute reassignment blocked
    with pytest.raises(ValidationError):
        req.attempt = 2  # type: ignore[misc]

    # MappingProxyType blocks direct nested dict mutation
    with pytest.raises(TypeError):
        req.hyperparameters["C"] = -1.0  # type: ignore[index]


def test_boundary_revalidation_catches_model_construct_and_model_copy_bypasses(
    request_payload,
):
    req = ExperimentRequest.model_validate(request_payload)

    # model_copy(update=...) bypasses Pydantic validators until boundary revalidation
    bypassed_copy = req.model_copy(update={"attempt": -1})
    with pytest.raises(ValidationError):
        revalidate_experiment_request(bypassed_copy)

    bypassed_hp_copy = req.model_copy(update={"hyperparameters": {"n_jobs": 2}})
    with pytest.raises(ValidationError):
        revalidate_experiment_request(bypassed_hp_copy)

    # model_construct bypasses Pydantic validators until boundary revalidation
    bad_construct = ExperimentRequest.model_construct(
        **{**request_payload, "random_seed": 99}
    )
    with pytest.raises(ValidationError):
        revalidate_experiment_request(bad_construct)

    # Direct __dict__ mutation bypass caught by boundary revalidation
    object.__setattr__(req, "hyperparameters", {"C": -1.0})
    with pytest.raises(ValidationError):
        revalidate_experiment_request(req)


def test_deterministic_serialization_and_json_round_trip():
    p1 = make_experiment_request_payload(hyperparameters={"penalty": "l1", "C": 0.5})
    p2 = make_experiment_request_payload(hyperparameters={"C": 0.5, "penalty": "l1"})

    r1 = ExperimentRequest.model_validate(p1)
    r2 = ExperimentRequest.model_validate(p2)

    assert r1.model_dump_json() == r2.model_dump_json()
    assert serialize_canonical_json(r1) == serialize_canonical_json(r2)
    assert ExperimentRequest.model_validate_json(r1.model_dump_json()) == r1
