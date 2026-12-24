"""Authoritative V4 active search space metadata and conditional Optuna mapping."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from typing import Any, Final, Mapping

import optuna

from shared.constants import OPTIMIZABLE_MODELS
from shared.hyperparameters import (
    INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS,
    INITIAL_AGENT_SEARCH_SPACE,
    PRODUCTION_RESOLVED_KEYS,
    validate_initial_agent_search_parameters,
)

ACTIVE_SEARCH_SPACE_VERSION: Final[str] = "1.0.0"

OPTUNA_MODEL_SHORT_CODES: Final[dict[str, str]] = {
    "dummy_prior": "dummy",
    "logistic_regression": "lr",
    "random_forest": "rf",
    "xgboost": "xgb",
}

OPTUNA_PARAM_PREFIX: Final[dict[str, str]] = {
    "logistic_regression": "lr_",
    "random_forest": "rf_",
    "xgboost": "xgb_",
}

# Fixed runtime/resolved keys intentionally excluded from optimization proposals
FIXED_EXCLUDED_SETTINGS: Final[dict[str, dict[str, Any]]] = {
    "dummy_prior": {"strategy": "prior"},
    "logistic_regression": {
        "solver": "liblinear",
        "max_iter": 2000,
        "random_state": 42,
    },
    "random_forest": {
        "random_state": 42,
        "bootstrap": True,
        "n_jobs": "trusted_runtime_allocation",
    },
    "xgboost": {
        "random_state": 42,
        "n_jobs": "trusted_runtime_allocation",
        "tree_method": "hist",
        "eval_metric": "logloss",
        "objective": "binary:logistic",
        "device": "cpu",
        "gamma": 0,
        "reg_alpha": 0,
    },
}

# Deterministic initial startup configurations (one per optimized family)
STARTUP_TRIAL_CONFIGS: Final[tuple[tuple[str, dict[str, Any]], ...]] = (
    (
        "logistic_regression",
        {
            "C": 1.0,
            "penalty": "l2",
            "class_weight": None,
        },
    ),
    (
        "random_forest",
        {
            "n_estimators": 150,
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
            "max_depth": 3,
            "learning_rate": 0.1,
            "subsample": 0.85,
            "colsample_bytree": 0.85,
            "min_child_weight": 1.0,
            "reg_lambda": 1.0,
            "scale_pos_weight": 1,
        },
    ),
)

# Verify startup configs against authoritative V4 validator at import time.
for _m, _cfg in STARTUP_TRIAL_CONFIGS:
    assert _m in OPTIMIZABLE_MODELS
    validate_initial_agent_search_parameters(_m, _cfg, require_complete=True)


def compute_search_space_digest(
    *,
    supported_models: tuple[str, ...] = ("logistic_regression", "random_forest", "xgboost"),
) -> str:
    """Return deterministic 64-hex SHA-256 digest of the active search space specification."""

    payload = {
        "version": ACTIVE_SEARCH_SPACE_VERSION,
        "supported_models": list(supported_models),
        "domains": {
            m: INITIAL_AGENT_SEARCH_SPACE[m]
            for m in supported_models
        },
        "fixed_excluded": {
            m: FIXED_EXCLUDED_SETTINGS[m]
            for m in supported_models
        },
        "startup_configs": [
            {"model_type": m, "hyperparameters": cfg}
            for m, cfg in STARTUP_TRIAL_CONFIGS
            if m in supported_models
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def get_active_search_space_spec() -> dict[str, Any]:
    """Return a defensive deep copy of the active search space, prefixes, and excluded settings."""

    return {
        "search_space_version": ACTIVE_SEARCH_SPACE_VERSION,
        "search_space_digest": compute_search_space_digest(),
        "optimizable_models": sorted(OPTIMIZABLE_MODELS),
        "baseline_model": "dummy_prior",
        "param_prefixes": dict(OPTUNA_PARAM_PREFIX),
        "required_tunable_keys": {
            m: sorted(keys) for m, keys in INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS.items()
        },
        "domains": deepcopy(INITIAL_AGENT_SEARCH_SPACE),
        "fixed_excluded_settings": deepcopy(FIXED_EXCLUDED_SETTINGS),
        "production_resolved_keys": {
            m: sorted(keys) for m, keys in PRODUCTION_RESOLVED_KEYS.items()
        },
        "startup_coverage_configs": [
            {"model_type": m, "hyperparameters": deepcopy(cfg)}
            for m, cfg in STARTUP_TRIAL_CONFIGS
        ],
    }


def canonical_to_optuna_params(
    model_type: str,
    hyperparameters: Mapping[str, Any],
) -> dict[str, Any]:
    """Convert canonical ExperimentRequest hyperparameters into prefixed conditional Optuna params."""

    if model_type not in OPTIMIZABLE_MODELS:
        raise ValueError(f"Model {model_type!r} is not part of the Optuna search space")
    validated = validate_initial_agent_search_parameters(
        model_type,
        dict(hyperparameters),
        require_complete=True,
    )
    prefix = OPTUNA_PARAM_PREFIX[model_type]
    out: dict[str, Any] = {"model_type": model_type}
    for key in sorted(validated.keys()):
        val = validated[key]
        if key == "min_child_weight":
            val = float(val)
        elif key == "scale_pos_weight":
            val = int(val)
        out[f"{prefix}{key}"] = val
    return out


def optuna_to_canonical_params(optuna_params: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Extract and validate canonical `(model_type, hyperparameters)` from Optuna trial params."""

    model_type = optuna_params.get("model_type")
    if type(model_type) is not str or model_type not in OPTIMIZABLE_MODELS:
        raise ValueError(f"Unsupported or missing Optuna model_type: {model_type!r}")
    prefix = OPTUNA_PARAM_PREFIX[model_type]
    extracted: dict[str, Any] = {}
    for key in sorted(INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS[model_type]):
        opt_key = f"{prefix}{key}"
        if opt_key not in optuna_params:
            raise ValueError(f"Missing Optuna conditional parameter {opt_key!r} for {model_type}")
        extracted[key] = optuna_params[opt_key]
    canonical = validate_initial_agent_search_parameters(
        model_type,
        extracted,
        require_complete=True,
    )
    return model_type, canonical


def suggest_conditional_optuna_parameters(
    trial: optuna.trial.BaseTrial,
    *,
    supported_models: tuple[str, ...] = ("logistic_regression", "random_forest", "xgboost"),
) -> tuple[str, dict[str, Any]]:
    """Suggest conditional parameters on an Optuna Trial using distinct per-family names."""

    for m in supported_models:
        if m not in OPTIMIZABLE_MODELS:
            raise ValueError(f"Unsupported optimization model in study config: {m!r}")

    model_type = trial.suggest_categorical("model_type", list(supported_models))
    raw: dict[str, Any] = {}

    if model_type == "logistic_regression":
        raw["C"] = trial.suggest_float("lr_C", 0.01, 10.0, log=True)
        raw["penalty"] = trial.suggest_categorical("lr_penalty", ["l1", "l2"])
        raw["class_weight"] = trial.suggest_categorical("lr_class_weight", [None, "balanced"])

    elif model_type == "random_forest":
        raw["n_estimators"] = trial.suggest_int("rf_n_estimators", 100, 250, step=50)
        raw["max_depth"] = trial.suggest_categorical("rf_max_depth", [4, 8, 12, 16])
        raw["min_samples_split"] = trial.suggest_int("rf_min_samples_split", 2, 12)
        raw["min_samples_leaf"] = trial.suggest_int("rf_min_samples_leaf", 1, 5)
        raw["max_features"] = trial.suggest_categorical("rf_max_features", ["sqrt", 0.5])
        raw["class_weight"] = trial.suggest_categorical(
            "rf_class_weight", [None, "balanced", "balanced_subsample"]
        )

    elif model_type == "xgboost":
        raw["n_estimators"] = trial.suggest_int("xgb_n_estimators", 100, 250, step=50)
        raw["max_depth"] = trial.suggest_int("xgb_max_depth", 2, 5)
        raw["learning_rate"] = trial.suggest_float("xgb_learning_rate", 0.02, 0.2, log=True)
        raw["subsample"] = trial.suggest_float("xgb_subsample", 0.7, 1.0)
        raw["colsample_bytree"] = trial.suggest_float("xgb_colsample_bytree", 0.7, 1.0)
        raw["min_child_weight"] = trial.suggest_float("xgb_min_child_weight", 1.0, 5.0)
        raw["reg_lambda"] = trial.suggest_float("xgb_reg_lambda", 0.1, 5.0, log=True)
        raw["scale_pos_weight"] = trial.suggest_categorical("xgb_scale_pos_weight", [1, 2, 3])

    canonical = validate_initial_agent_search_parameters(
        model_type,
        raw,
        require_complete=True,
    )
    return model_type, canonical
