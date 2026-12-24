"""Phase 6 model factory construction, dependency checks, determinism & unfitted state tests."""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pytest

from ml.model_configuration import (
    MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION,
    ModelConfigurationError,
    ModelErrorCode,
    check_model_dependencies,
    validate_model_configuration,
)
from ml.model_factory import (
    SUPPORTED_MODEL_IDENTIFIERS,
    assert_estimator_unfitted,
    build_estimator,
    build_model_pipeline,
)


def _hp(model_type: str) -> dict[str, Any]:
    if model_type == "logistic_regression":
        return {"C": 0.5, "penalty": "l1"}
    if model_type == "random_forest":
        return {
            "n_estimators": 100,
            "max_depth": 4,
            "min_samples_split": 2,
            "min_samples_leaf": 1,
            "max_features": "sqrt",
        }
    return {
        "n_estimators": 100,
        "max_depth": 2,
        "learning_rate": 0.1,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "min_child_weight": 1,
        "reg_lambda": 1.0,
    }


@pytest.mark.parametrize(
    "bad_model",
    ["dummy_prior", "LogisticRegression", "RandomForest", "XGBoost", "lightgbm", "catboost", "mlp", ""],
)
def test_unsupported_model_identifiers_rejected(bad_model: str) -> None:
    with pytest.raises(ModelConfigurationError) as exc:
        build_estimator(bad_model, {})
    assert exc.value.code == ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER


def test_m1_p3_001_logistic_regression_penalty_mapping_without_warnings() -> None:
    assert SUPPORTED_MODEL_IDENTIFIERS == ("logistic_regression", "random_forest", "xgboost")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        est_l1 = build_estimator("logistic_regression", {"C": 1.0, "penalty": "l1"})
        est_l2 = build_estimator("logistic_regression", {"C": 1.0, "penalty": "l2"})
        X = np.array([[0.0, 1.0], [1.0, 0.0], [0.2, 0.8], [0.8, 0.2]])
        y = np.array([0, 1, 0, 1])
        est_l1.fit(X, y)
        est_l2.fit(X, y)
    dep_warns = [w for w in caught if issubclass(w.category, (FutureWarning, DeprecationWarning))]
    assert dep_warns == []
    assert est_l1.l1_ratio == 1.0
    assert est_l2.l1_ratio == 0.0
    assert est_l1.solver == "liblinear"
    assert est_l1.max_iter == 2000
    assert est_l1.random_state == 42


def test_dependency_check_error_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    vers = check_model_dependencies(require_all=True)
    assert set(vers.keys()) == {"sklearn", "xgboost"}

    import importlib

    real_imp = importlib.import_module

    def _missing_xgb(name: str):
        if name == "xgboost":
            raise ImportError("simulated missing xgboost")
        return real_imp(name)

    monkeypatch.setattr(importlib, "import_module", _missing_xgb)
    with pytest.raises(ModelConfigurationError) as exc_miss:
        check_model_dependencies(model_type="xgboost")
    assert exc_miss.value.code == ModelErrorCode.MISSING_DEPENDENCY

    class _OldSklearn:
        __version__ = "1.5.0"

    monkeypatch.setattr(importlib, "import_module", lambda name: _OldSklearn if name == "sklearn" else real_imp(name))
    with pytest.raises(ModelConfigurationError) as exc_ver:
        check_model_dependencies(model_type="logistic_regression")
    assert exc_ver.value.code == ModelErrorCode.INCOMPATIBLE_LIBRARY_VERSION


def test_canonical_configuration_fingerprint_determinism_and_sensitivity() -> None:
    hp_order_1 = {
        "reg_lambda": 1.0,
        "min_child_weight": 1,
        "colsample_bytree": 0.8,
        "subsample": 0.8,
        "learning_rate": 0.1,
        "max_depth": 2,
        "n_estimators": 100,
    }
    hp_order_2 = {
        "n_estimators": 100,
        "max_depth": 2,
        "learning_rate": 0.1,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "min_child_weight": 1,
        "reg_lambda": 1.0,
    }
    c1 = validate_model_configuration("xgboost", hp_order_1)
    c2 = validate_model_configuration("xgboost", hp_order_2)
    assert c1.config_fingerprint_format_version == MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION
    assert c1.config_fingerprint == c2.config_fingerprint

    hp_diff = dict(hp_order_1, reg_lambda=2.0)
    c3 = validate_model_configuration("xgboost", hp_diff)
    assert c3.config_fingerprint != c1.config_fingerprint

    # Fold-resolved fingerprint differs from request-level when fold ratio changes
    b1 = build_model_pipeline(
        "xgboost", hp_order_1, weighting_policy="training_fold_ratio", training_labels=[0, 0, 1]
    )
    b2 = build_model_pipeline(
        "xgboost", hp_order_1, weighting_policy="training_fold_ratio", training_labels=[0, 0, 0, 1]
    )
    assert b1.config_fingerprint == b2.config_fingerprint
    assert b1.fold_resolved_fingerprint is not None
    assert b2.fold_resolved_fingerprint is not None
    assert b1.fold_resolved_fingerprint != b2.fold_resolved_fingerprint


@pytest.mark.parametrize("model_type", list(APPROVED_MODEL_IDS := ("logistic_regression", "random_forest", "xgboost")))
def test_fresh_estimator_and_fitted_state_isolation(model_type: str) -> None:
    hp = _hp(model_type)
    e1 = build_estimator(model_type, hp)
    e2 = build_estimator(model_type, hp)
    assert e1 is not e2
    assert e1.get_params() == e2.get_params()
    assert_estimator_unfitted(e1)
    assert_estimator_unfitted(e2)

    X = np.array([[0.0, 1.0], [1.0, 0.0], [0.2, 0.8], [0.8, 0.2]])
    y = np.array([0, 1, 0, 1])
    e1.fit(X, y)

    # e1 must now fail unfitted check, while e2 stays completely unfitted
    with pytest.raises(ModelConfigurationError):
        assert_estimator_unfitted(e1)
    assert_estimator_unfitted(e2)

    # Mutating e1 param attribute does not affect e2
    e1.set_params(random_state=99)
    assert e2.get_params()["random_state"] == 42
