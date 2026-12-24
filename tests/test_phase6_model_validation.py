"""Phase 6 strict hyperparameter validation & domain inventory tests (M6-01, M6-02, M6-07..M6-12, M6-18)."""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from ml.model_configuration import (
    APPROVED_PHASE6_MODEL_IDS,
    ModelConfigurationError,
    ModelErrorCode,
    build_hyperparameter_domain_inventory,
    load_accepted_development_config,
    validate_model_configuration,
)


def _valid_lr() -> dict[str, Any]:
    return {"C": 0.5, "penalty": "l2"}


def _valid_rf() -> dict[str, Any]:
    return {
        "n_estimators": 100,
        "max_depth": 4,
        "min_samples_split": 2,
        "min_samples_leaf": 1,
        "max_features": "sqrt",
    }


def _valid_xgb() -> dict[str, Any]:
    return {
        "n_estimators": 100,
        "max_depth": 2,
        "learning_rate": 0.1,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "min_child_weight": 1,
        "reg_lambda": 1.0,
    }


def test_domain_inventory_derived_matches_development_config() -> None:
    cfg = load_accepted_development_config()
    inv = build_hyperparameter_domain_inventory(cfg)
    assert len(inv) > 0

    by_model: dict[str, set[str]] = {}
    for row in inv:
        by_model.setdefault(row["model_id"], set()).add(row["parameter_name"])
        assert row["source_file"].startswith("configs/ml/development.yaml")

    assert set(by_model.keys()) == {"logistic_regression", "random_forest", "xgboost", "dummy_prior"}
    for model_id in APPROVED_PHASE6_MODEL_IDS:
        fam = cfg.model_search_domains.models[model_id]
        expected_params = set(fam.active_domain.keys()) | set(fam.fixed_parameters.keys()) | set(fam.runtime_resolved_parameters)
        assert by_model[model_id] == expected_params


@pytest.mark.parametrize(
    "model_type,hp",
    [
        ("logistic_regression", {"C": 0.01, "penalty": "l1", "class_weight": None}),
        ("logistic_regression", {"C": 10.0, "penalty": "l2", "class_weight": "balanced"}),
        ("logistic_regression", {"C": 1, "penalty": "l2"}),
        (
            "random_forest",
            {
                "n_estimators": 100,
                "max_depth": 4,
                "min_samples_split": 2,
                "min_samples_leaf": 1,
                "max_features": "sqrt",
                "class_weight": None,
            },
        ),
        (
            "random_forest",
            {
                "n_estimators": 250,
                "max_depth": 16,
                "min_samples_split": 12,
                "min_samples_leaf": 5,
                "max_features": 0.5,
                "class_weight": "balanced_subsample",
            },
        ),
        (
            "xgboost",
            {
                "n_estimators": 100,
                "max_depth": 2,
                "learning_rate": 0.02,
                "subsample": 0.7,
                "colsample_bytree": 0.7,
                "min_child_weight": 1,
                "reg_lambda": 0.1,
                "scale_pos_weight": 1,
            },
        ),
        (
            "xgboost",
            {
                "n_estimators": 250,
                "max_depth": 5,
                "learning_rate": 0.2,
                "subsample": 1.0,
                "colsample_bytree": 1.0,
                "min_child_weight": 5,
                "reg_lambda": 5.0,
                "scale_pos_weight": 3,
            },
        ),
    ],
)
def test_valid_exact_boundary_configurations_and_defaults(model_type: str, hp: dict[str, Any]) -> None:
    snap = copy.deepcopy(hp)
    res = validate_model_configuration(model_type, hp)
    # Caller dict never mutated
    assert hp == snap
    assert res.model_type == model_type
    assert res.random_state == 42
    assert res.production_lineage_eligible is False


def test_default_resolution_when_optional_weighting_or_runtime_omitted() -> None:
    lr_res = validate_model_configuration("logistic_regression", _valid_lr())
    assert lr_res.validated_hyperparameters["class_weight"] is None
    assert lr_res.fixed_parameters["solver"] == "liblinear"
    assert lr_res.fixed_parameters["max_iter"] == 2000
    assert lr_res.runtime_n_jobs is None
    assert lr_res.constructor_parameters["l1_ratio"] == 0.0

    rf_res = validate_model_configuration("random_forest", _valid_rf())
    assert rf_res.validated_hyperparameters["class_weight"] is None
    assert rf_res.fixed_parameters["bootstrap"] is True
    assert rf_res.runtime_n_jobs == 2

    xgb_res = validate_model_configuration("xgboost", _valid_xgb())
    assert xgb_res.validated_hyperparameters["scale_pos_weight"] == 1
    assert xgb_res.fixed_parameters["objective"] == "binary:logistic"
    assert xgb_res.fixed_parameters["tree_method"] == "hist"
    assert xgb_res.fixed_parameters["eval_metric"] == "logloss"
    assert xgb_res.fixed_parameters["device"] == "cpu"
    assert xgb_res.runtime_n_jobs == 2


@pytest.mark.parametrize(
    "model_type,missing_key",
    [
        ("logistic_regression", "C"),
        ("logistic_regression", "penalty"),
        ("random_forest", "n_estimators"),
        ("random_forest", "max_depth"),
        ("random_forest", "min_samples_split"),
        ("random_forest", "min_samples_leaf"),
        ("random_forest", "max_features"),
        ("xgboost", "n_estimators"),
        ("xgboost", "max_depth"),
        ("xgboost", "learning_rate"),
        ("xgboost", "subsample"),
        ("xgboost", "colsample_bytree"),
        ("xgboost", "min_child_weight"),
        ("xgboost", "reg_lambda"),
    ],
)
def test_missing_required_parameters_rejected(model_type: str, missing_key: str) -> None:
    base = {"logistic_regression": _valid_lr(), "random_forest": _valid_rf(), "xgboost": _valid_xgb()}[model_type]
    del base[missing_key]
    with pytest.raises(ModelConfigurationError) as exc:
        validate_model_configuration(model_type, base)
    assert exc.value.code == ModelErrorCode.MISSING_REQUIRED_PARAMETER


@pytest.mark.parametrize(
    "model_type,overrides,expected_code",
    [
        # Out-of-range & non-step & unapproved enums
        ("logistic_regression", {"C": 0.00999}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"C": 10.0001}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"C": 0.0}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"C": -1.0}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"C": math.nan}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"C": math.inf}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"penalty": "elasticnet"}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("logistic_regression", {"penalty": None}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("logistic_regression", {"class_weight": "balanced_subsample"}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"n_estimators": 99}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"n_estimators": 125}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"n_estimators": 300}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"max_depth": 6}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"max_depth": None}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("random_forest", {"min_samples_split": 1}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"min_samples_split": 13}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"min_samples_leaf": 0}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"min_samples_leaf": 6}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"max_features": "log2"}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"max_features": 0.75}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("random_forest", {"max_features": 5}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("xgboost", {"n_estimators": 125}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"max_depth": 1}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"max_depth": 6}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"learning_rate": 0.019}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"learning_rate": 0.21}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"subsample": 0.69}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"colsample_bytree": 1.01}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"min_child_weight": 0}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"reg_lambda": 5.1}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"scale_pos_weight": 4}, ModelErrorCode.OUT_OF_RANGE_PARAMETER),
        ("xgboost", {"scale_pos_weight": 1.5}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        # Type confusion: bools as int/float, float as int, numeric strings
        ("logistic_regression", {"C": True}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("logistic_regression", {"C": "1.0"}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("random_forest", {"n_estimators": True}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("random_forest", {"n_estimators": 100.0}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("random_forest", {"max_depth": True}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("xgboost", {"scale_pos_weight": True}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("xgboost", {"learning_rate": False}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        ("xgboost", {"learning_rate": "0.1"}, ModelErrorCode.INVALID_PARAMETER_TYPE),
        # Unknown parameters
        ("logistic_regression", {"unknown_kwarg": 1}, ModelErrorCode.INVALID_PARAMETER_NAME),
        ("logistic_regression", {"tol": 1e-4}, ModelErrorCode.INVALID_PARAMETER_NAME),
        ("random_forest", {"criterion": "entropy"}, ModelErrorCode.INVALID_PARAMETER_NAME),
        ("xgboost", {"unknown_xgb": 1}, ModelErrorCode.INVALID_PARAMETER_NAME),
        # Protected internal parameter overrides
        ("logistic_regression", {"solver": "saga"}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("logistic_regression", {"max_iter": 100}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("logistic_regression", {"random_state": 7}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("logistic_regression", {"l1_ratio": 0.5}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("random_forest", {"bootstrap": False}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("random_forest", {"random_state": 7}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("random_forest", {"n_jobs": -1}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("random_forest", {"n_jobs": 2}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("random_forest", {"warm_start": True}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"gamma": 0.1}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"reg_alpha": 0.1}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"tree_method": "exact"}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"objective": "reg:squarederror"}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"device": "cuda"}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"early_stopping_rounds": 10}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
        ("xgboost", {"n_jobs": -1}, ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE),
    ],
)
def test_strict_parameter_boundary_type_unknown_and_protected_rejections(
    model_type: str, overrides: dict[str, Any], expected_code: ModelErrorCode
) -> None:
    base = {"logistic_regression": _valid_lr(), "random_forest": _valid_rf(), "xgboost": _valid_xgb()}[model_type]
    base.update(overrides)
    with pytest.raises(ModelConfigurationError) as exc:
        validate_model_configuration(model_type, base)
    assert exc.value.code == expected_code


@pytest.mark.parametrize("bad_n_jobs", [-1, 0, 9, 32, True, 2.0, "2"])
def test_runtime_n_jobs_caps_and_type_checks(bad_n_jobs: Any) -> None:
    with pytest.raises(ModelConfigurationError) as exc:
        validate_model_configuration("random_forest", _valid_rf(), runtime_n_jobs=bad_n_jobs)
    assert exc.value.code in {ModelErrorCode.INVALID_PARAMETER_TYPE, ModelErrorCode.OUT_OF_RANGE_PARAMETER}

    with pytest.raises(ModelConfigurationError) as exc_lr:
        validate_model_configuration("logistic_regression", _valid_lr(), runtime_n_jobs=2)
    assert exc_lr.value.code == ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE
