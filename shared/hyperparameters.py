
"""Model-specific parameter validation for shared contract v1.

General estimator domains are separate from Agent request policy.
Actual estimator compatibility requires Member 1 integration tests.
"""

from __future__ import annotations

import math
import re
from types import MappingProxyType
from typing import Any, Final

from shared.constants import RANDOM_SEED, SUPPORTED_MODELS
from shared.validators import (
    validate_finite_number,
    validate_requested_hyperparameters,
    validate_strict_int,
)


_PARAMETER_NAME = re.compile(
    r"[A-Za-z][A-Za-z0-9_]{0,63}"
)

DEFAULT_MAX_N_JOBS = 8
ABSOLUTE_MAX_N_JOBS = 32

# Project-approved general numerical safety bounds (M1-M2-015 / M1-M2-016)
MAX_LOGISTIC_C: Final[float] = 1_000_000.0
MAX_RF_MIN_SAMPLES_SPLIT: Final[int] = 21_000
MAX_RF_MIN_SAMPLES_LEAF: Final[int] = 10_500
MAX_RF_INT_MAX_FEATURES: Final[int] = 1_024
MAX_XGB_REGULARIZATION_WEIGHT: Final[float] = 1_000_000.0
MAX_RANDOM_STATE: Final[int] = 2_147_483_647

_ALLOWED = {
    "dummy_prior": frozenset({
        "strategy",
    }),
    "logistic_regression": frozenset({
        "C",
        "penalty",
        "solver",
        "max_iter",
        "class_weight",
        "l1_ratio",
    }),
    "random_forest": frozenset({
        "n_estimators",
        "max_depth",
        "min_samples_split",
        "min_samples_leaf",
        "max_features",
        "class_weight",
        "n_jobs",
    }),
    "xgboost": frozenset({
        "n_estimators",
        "max_depth",
        "learning_rate",
        "subsample",
        "colsample_bytree",
        "min_child_weight",
        "gamma",
        "reg_alpha",
        "reg_lambda",
        "scale_pos_weight",
        "n_jobs",
    }),
}

_SOLVER_PENALTIES = {
    "lbfgs": frozenset({"l2", None}),
    "newton-cg": frozenset({"l2", None}),
    "liblinear": frozenset({"l1", "l2"}),
    "saga": frozenset({
        "l1", "l2", "elasticnet", None
    }),
}

# Documented runtime-pinned estimator keys allowed only in Trainer-resolved
# hyperparameters (never Agent-tunable).
_RESOLVED_RUNTIME_PINNED: dict[str, frozenset[str]] = {
    "dummy_prior": frozenset(),
    "logistic_regression": frozenset({"random_state"}),
    "random_forest": frozenset({"random_state", "bootstrap"}),
    "xgboost": frozenset({
        "random_state",
        "tree_method",
        "eval_metric",
        "objective",
        "device",
    }),
}

_XGBOOST_TREE_METHODS = ("hist", "approx", "exact")
_XGBOOST_EVAL_METRICS = ("logloss", "auc", "aucpr")
_XGBOOST_OBJECTIVES = ("binary:logistic",)
_XGBOOST_DEVICES = ("cpu",)

# Exact complete keysets required at the initial production acceptance boundary
PRODUCTION_RESOLVED_KEYS: Final[dict[str, frozenset[str]]] = {
    "dummy_prior": frozenset({"strategy"}),
    "logistic_regression": frozenset({
        "C",
        "penalty",
        "solver",
        "max_iter",
        "class_weight",
        "random_state",
    }),
    "random_forest": frozenset({
        "n_estimators",
        "max_depth",
        "min_samples_split",
        "min_samples_leaf",
        "max_features",
        "class_weight",
        "n_jobs",
        "random_state",
        "bootstrap",
    }),
    "xgboost": frozenset({
        "n_estimators",
        "max_depth",
        "learning_rate",
        "subsample",
        "colsample_bytree",
        "min_child_weight",
        "gamma",
        "reg_alpha",
        "reg_lambda",
        "scale_pos_weight",
        "n_jobs",
        "random_state",
        "tree_method",
        "eval_metric",
        "objective",
        "device",
    }),
}

# Agreed initial Phase 3 Agent optimization search space specification (documentation/consumer metadata)
INITIAL_AGENT_SEARCH_SPACE: Final[dict[str, dict[str, Any]]] = {
    "logistic_regression": {
        "C": {"type": "float", "low": 0.01, "high": 10.0, "log": True},
        "penalty": {"type": "categorical", "choices": ("l1", "l2")},
        "class_weight": {"type": "categorical", "choices": (None, "balanced")},
    },
    "random_forest": {
        "n_estimators": {"type": "int", "low": 100, "high": 250, "step": 50},
        "max_depth": {"type": "categorical", "choices": (4, 8, 12, 16)},
        "min_samples_split": {"type": "int", "low": 2, "high": 12},
        "min_samples_leaf": {"type": "int", "low": 1, "high": 5},
        "max_features": {"type": "categorical", "choices": ("sqrt", 0.5)},
        "class_weight": {"type": "categorical", "choices": (None, "balanced", "balanced_subsample")},
    },
    "xgboost": {
        "n_estimators": {"type": "int", "low": 100, "high": 250, "step": 50},
        "max_depth": {"type": "int", "low": 2, "high": 5},
        "learning_rate": {"type": "float", "low": 0.02, "high": 0.2, "log": True},
        "subsample": {"type": "float", "low": 0.7, "high": 1.0},
        "colsample_bytree": {"type": "float", "low": 0.7, "high": 1.0},
        "min_child_weight": {"type": "int_or_float", "low": 1, "high": 5},
        "reg_lambda": {"type": "float", "low": 0.1, "high": 5.0, "log": True},
        "scale_pos_weight": {"type": "categorical", "choices": (1, 2, 3)},
    },
}


def validate_runtime_n_jobs(
    value: Any,
    *,
    maximum: int = DEFAULT_MAX_N_JOBS,
) -> int:
    """Validate trusted runtime parallelism settings."""

    validate_strict_int(
        maximum,
        minimum=1,
        maximum=ABSOLUTE_MAX_N_JOBS,
    )

    return validate_strict_int(
        value,
        minimum=1,
        maximum=maximum,
    )


def _copy_scalar_parameters(
    parameters: Any,
) -> dict[str, Any]:

    if type(parameters) is MappingProxyType:
        source = dict(parameters)
    elif type(parameters) is dict:
        source = parameters
    else:
        raise ValueError("Expected parameter dictionary")

    result = {}

    for key, value in source.items():
        if (
            type(key) is not str
            or _PARAMETER_NAME.fullmatch(key) is None
        ):
            raise ValueError("Invalid parameter name")

        if value is not None and type(value) not in (
            str, int, float, bool
        ):
            raise ValueError("Expected scalar parameter")

        if type(value) is float and not math.isfinite(value):
            raise ValueError("Non-finite parameter")

        if type(value) is str and any(
            token in value.lower()
            for token in (
                "eval(",
                "exec(",
                "__",
                "import ",
                "lambda ",
            )
        ):
            raise ValueError("Prohibited expression text")

        result[key] = value

    return result


def _choice(
    value: Any,
    allowed: tuple,
    name: str,
) -> None:

    if value is not None and type(value) is not str:
        raise ValueError(f"Invalid type for {name}")

    if value not in allowed:
        raise ValueError(f"Unsupported value for {name}")


def _positive_number(
    value: Any,
    maximum: float | None = None,
) -> float:

    result = validate_finite_number(
        value,
        maximum=maximum,
    )

    if result <= 0:
        raise ValueError("Expected positive number")

    return result


def validate_model_hyperparameters(
    model_type: str,
    parameters: Any,
    *,
    max_allowed_n_jobs: int = DEFAULT_MAX_N_JOBS,
) -> dict[str, Any]:
    """Validate general estimator parameter domains."""

    if (
        not isinstance(model_type, str)
        or model_type not in SUPPORTED_MODELS
    ):
        raise ValueError("Unsupported model")

    validate_runtime_n_jobs(
        1,
        maximum=max_allowed_n_jobs,
    )

    hp = _copy_scalar_parameters(parameters)

    if set(hp) - _ALLOWED[model_type]:
        raise ValueError("Unsupported model parameter")

    if model_type == "dummy_prior":
        if "strategy" in hp:
            _choice(
                hp["strategy"],
                ("prior", "most_frequent", "stratified"),
                "strategy",
            )

    elif model_type == "logistic_regression":
        if "C" in hp:
            _positive_number(hp["C"], maximum=MAX_LOGISTIC_C)

        if "max_iter" in hp:
            validate_strict_int(
                hp["max_iter"],
                minimum=50,
                maximum=100_000,
            )

        penalty = hp.get("penalty", "l2")
        solver = hp.get("solver", "lbfgs")

        _choice(
            penalty,
            ("l1", "l2", "elasticnet", None),
            "penalty",
        )

        _choice(
            solver,
            tuple(_SOLVER_PENALTIES),
            "solver",
        )

        if penalty not in _SOLVER_PENALTIES[solver]:
            raise ValueError("Incompatible solver and penalty")

        ratio = hp.get("l1_ratio")

        if penalty == "elasticnet":
            if ratio is None:
                raise ValueError("Elasticnet requires l1_ratio")

            validate_finite_number(
                ratio,
                minimum=0,
                maximum=1,
            )

        elif ratio is not None:
            raise ValueError(
                "l1_ratio requires elasticnet penalty"
            )

        if "class_weight" in hp:
            _choice(
                hp["class_weight"],
                (None, "balanced"),
                "class_weight",
            )

    elif model_type == "random_forest":
        if "n_estimators" in hp:
            validate_strict_int(
                hp["n_estimators"],
                minimum=1,
                maximum=2000,
            )

        if hp.get("max_depth") is not None:
            validate_strict_int(
                hp["max_depth"],
                minimum=1,
                maximum=128,
            )

        if "min_samples_split" in hp:
            validate_strict_int(
                hp["min_samples_split"],
                minimum=2,
                maximum=MAX_RF_MIN_SAMPLES_SPLIT,
            )

        if "min_samples_leaf" in hp:
            validate_strict_int(
                hp["min_samples_leaf"],
                minimum=1,
                maximum=MAX_RF_MIN_SAMPLES_LEAF,
            )

        if "max_features" in hp:
            value = hp["max_features"]

            if type(value) is str:
                _choice(
                    value,
                    ("sqrt", "log2"),
                    "max_features",
                )
            elif type(value) is float:
                _positive_number(value, maximum=1)
            elif type(value) is int:
                validate_strict_int(
                    value,
                    minimum=1,
                    maximum=MAX_RF_INT_MAX_FEATURES,
                )
            elif value is not None:
                raise ValueError("Invalid max_features")

        if "class_weight" in hp:
            _choice(
                hp["class_weight"],
                (
                    None,
                    "balanced",
                    "balanced_subsample",
                ),
                "class_weight",
            )

    elif model_type == "xgboost":
        if "n_estimators" in hp:
            validate_strict_int(
                hp["n_estimators"],
                minimum=1,
                maximum=5000,
            )

        if "max_depth" in hp:
            validate_strict_int(
                hp["max_depth"],
                minimum=1,
                maximum=16,
            )

        for key in (
            "learning_rate",
            "subsample",
            "colsample_bytree",
        ):
            if key in hp:
                _positive_number(hp[key], maximum=1)

        for key in (
            "min_child_weight",
            "gamma",
            "reg_alpha",
            "reg_lambda",
        ):
            if key in hp:
                validate_finite_number(
                    hp[key],
                    minimum=0,
                    maximum=MAX_XGB_REGULARIZATION_WEIGHT,
                )

        if "scale_pos_weight" in hp:
            _positive_number(
                hp["scale_pos_weight"],
                maximum=MAX_XGB_REGULARIZATION_WEIGHT,
            )

    if "n_jobs" in hp:
        validate_runtime_n_jobs(
            hp["n_jobs"],
            maximum=max_allowed_n_jobs,
        )

    return hp


def validate_agent_hyperparameters(
    model_type: str,
    parameters: Any,
) -> dict[str, Any]:
    """Apply initial campaign request policy.

    Fixed parameters are used for validation only.
    The returned mapping contains requested parameters,
    not Trainer-resolved parameters.
    """

    requested = validate_requested_hyperparameters(
        parameters
    )

    effective = dict(requested)

    if model_type == "dummy_prior":
        if requested.get("strategy", "prior") != "prior":
            raise ValueError("Campaign requires prior baseline")

        effective["strategy"] = "prior"

    elif model_type == "logistic_regression":
        if "l1_ratio" in requested:
            raise ValueError(
                "l1_ratio excluded from initial campaign"
            )

        if requested.get("penalty", "l2") not in (
            "l1", "l2"
        ):
            raise ValueError(
                "Unsupported initial campaign penalty"
            )

        effective["solver"] = "liblinear"
        effective["max_iter"] = 2000

    elif model_type == "xgboost":
        if "gamma" in requested or "reg_alpha" in requested:
            raise ValueError(
                "gamma and reg_alpha are fixed at 0 and excluded from initial campaign Agent requests"
            )

    validate_model_hyperparameters(
        model_type,
        effective,
    )

    return requested


INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS: Final[dict[str, frozenset[str]]] = {
    "dummy_prior": frozenset(),
    "logistic_regression": frozenset({"C", "penalty", "class_weight"}),
    "random_forest": frozenset({
        "n_estimators",
        "max_depth",
        "min_samples_split",
        "min_samples_leaf",
        "max_features",
        "class_weight",
    }),
    "xgboost": frozenset({
        "n_estimators",
        "max_depth",
        "learning_rate",
        "subsample",
        "colsample_bytree",
        "min_child_weight",
        "reg_lambda",
        "scale_pos_weight",
    }),
}


def validate_initial_agent_search_parameters(
    model_type: str,
    parameters: Any,
    *,
    require_complete: bool = True,
) -> dict[str, Any]:
    """Validate Agent-requested parameters against the initial active search policy.

    Distinct from Domain 1 (validate_model_hyperparameters) and Domain 2
    (validate_agent_hyperparameters): enforces the exact M1-M2-015/M1-M2-016
    initial Optuna optimization policy bounds, steps, and complete tunable keys
    when require_complete=True, without mutating input mappings.
    """

    if type(require_complete) is not bool:
        raise ValueError("require_complete must be a strict bool")

    requested = validate_agent_hyperparameters(model_type, parameters)
    required_keys = INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS[model_type]

    if model_type == "dummy_prior":
        if "strategy" in requested and requested["strategy"] != "prior":
            raise ValueError("Initial campaign dummy_prior requires strategy='prior'")
    else:
        extra = sorted(set(requested.keys()) - required_keys)
        if extra:
            raise ValueError(
                f"Unauthorized initial campaign parameter(s) for {model_type}: {extra}"
            )
        if require_complete:
            missing = sorted(required_keys - set(requested.keys()))
            if missing:
                raise ValueError(
                    f"Incomplete initial campaign request for {model_type}: missing {missing}"
                )

    if model_type == "logistic_regression":
        if "C" in requested:
            validate_finite_number(requested["C"], minimum=0.01, maximum=10.0)
        if "penalty" in requested:
            _choice(requested["penalty"], ("l1", "l2"), "penalty")
        if "class_weight" in requested:
            _choice(requested["class_weight"], (None, "balanced"), "class_weight")

    elif model_type == "random_forest":
        if "n_estimators" in requested:
            n_est = validate_strict_int(requested["n_estimators"], minimum=100, maximum=250)
            if n_est not in (100, 150, 200, 250):
                raise ValueError(
                    "Initial campaign random_forest.n_estimators must be one of (100, 150, 200, 250)"
                )
        if "max_depth" in requested:
            depth = validate_strict_int(requested["max_depth"], minimum=4, maximum=16)
            if depth not in (4, 8, 12, 16):
                raise ValueError(
                    "Initial campaign random_forest.max_depth must be one of (4, 8, 12, 16)"
                )
        if "min_samples_split" in requested:
            validate_strict_int(requested["min_samples_split"], minimum=2, maximum=12)
        if "min_samples_leaf" in requested:
            validate_strict_int(requested["min_samples_leaf"], minimum=1, maximum=5)
        if "max_features" in requested:
            mf = requested["max_features"]
            if type(mf) is str:
                if mf != "sqrt":
                    raise ValueError(
                        "Initial campaign random_forest.max_features must be 'sqrt' or 0.5"
                    )
            elif type(mf) is float and math.isfinite(mf) and mf == 0.5:
                pass
            else:
                raise ValueError(
                    "Initial campaign random_forest.max_features must be 'sqrt' or 0.5"
                )
        if "class_weight" in requested:
            _choice(
                requested["class_weight"],
                (None, "balanced", "balanced_subsample"),
                "class_weight",
            )

    elif model_type == "xgboost":
        if "n_estimators" in requested:
            n_est = validate_strict_int(requested["n_estimators"], minimum=100, maximum=250)
            if n_est not in (100, 150, 200, 250):
                raise ValueError(
                    "Initial campaign xgboost.n_estimators must be one of (100, 150, 200, 250)"
                )
        if "max_depth" in requested:
            validate_strict_int(requested["max_depth"], minimum=2, maximum=5)
        if "learning_rate" in requested:
            validate_finite_number(requested["learning_rate"], minimum=0.02, maximum=0.2)
        if "subsample" in requested:
            validate_finite_number(requested["subsample"], minimum=0.7, maximum=1.0)
        if "colsample_bytree" in requested:
            validate_finite_number(requested["colsample_bytree"], minimum=0.7, maximum=1.0)
        if "min_child_weight" in requested:
            validate_finite_number(requested["min_child_weight"], minimum=1.0, maximum=5.0)
        if "reg_lambda" in requested:
            validate_finite_number(requested["reg_lambda"], minimum=0.1, maximum=5.0)
        if "scale_pos_weight" in requested:
            spw = validate_finite_number(requested["scale_pos_weight"], minimum=1.0, maximum=3.0)
            if spw not in (1.0, 2.0, 3.0):
                raise ValueError(
                    "Initial campaign xgboost.scale_pos_weight must be one of (1, 2, 3)"
                )

    return requested


def validate_resolved_hyperparameters(
    model_type: str,
    parameters: Any,
    *,
    max_allowed_n_jobs: int = ABSOLUTE_MAX_N_JOBS,
) -> dict[str, Any]:
    """Validate Trainer-resolved estimator parameters.

    Supports tunable estimator parameters (via validate_model_hyperparameters)
    plus documented runtime-pinned estimator keys (random_state, tree_method,
    eval_metric; pending final Member 1 approval). Never exposed to Agent search.
    """

    if (
        not isinstance(model_type, str)
        or model_type not in SUPPORTED_MODELS
    ):
        raise ValueError("Unsupported model")

    copied = _copy_scalar_parameters(parameters)
    pinned_allowed = _RESOLVED_RUNTIME_PINNED[model_type]

    tunable_subset = {
        key: value
        for key, value in copied.items()
        if key not in pinned_allowed
    }
    validate_model_hyperparameters(
        model_type,
        tunable_subset,
        max_allowed_n_jobs=max_allowed_n_jobs,
    )

    if "random_state" in copied:
        validate_strict_int(
            copied["random_state"],
            minimum=0,
            maximum=MAX_RANDOM_STATE,
        )

    if "bootstrap" in copied:
        if type(copied["bootstrap"]) is not bool:
            raise ValueError("Expected strict boolean for bootstrap")

    if "tree_method" in copied:
        _choice(
            copied["tree_method"],
            _XGBOOST_TREE_METHODS,
            "tree_method",
        )

    if "eval_metric" in copied:
        _choice(
            copied["eval_metric"],
            _XGBOOST_EVAL_METRICS,
            "eval_metric",
        )

    if "objective" in copied:
        _choice(
            copied["objective"],
            _XGBOOST_OBJECTIVES,
            "objective",
        )

    if "device" in copied:
        _choice(
            copied["device"],
            _XGBOOST_DEVICES,
            "device",
        )

    return copied


def _is_zero_number(value: Any) -> bool:
    return type(value) in (int, float) and value == 0


def validate_production_resolved_hyperparameters(
    model_type: str,
    parameters: Any,
    *,
    trusted_n_jobs: int,
) -> dict[str, Any]:
    """Validate complete Trainer-resolved configuration for initial production acceptance.

    Requires every allowed tunable and fixed field explicitly without silent inference,
    and requires n_jobs to match the caller-supplied trusted_n_jobs allocation.
    """

    checked_n_jobs = validate_runtime_n_jobs(
        trusted_n_jobs,
        maximum=ABSOLUTE_MAX_N_JOBS,
    )
    resolved = validate_resolved_hyperparameters(
        model_type,
        parameters,
        max_allowed_n_jobs=checked_n_jobs,
    )

    required_keys = PRODUCTION_RESOLVED_KEYS[model_type]
    actual_keys = frozenset(resolved.keys())
    missing = sorted(required_keys - actual_keys)
    if missing:
        raise ValueError(
            f"Incomplete production resolved_hyperparameters for {model_type}: missing {missing}"
        )
    extra = sorted(actual_keys - required_keys)
    if extra:
        raise ValueError(
            f"Unsupported production resolved_hyperparameters for {model_type}: unexpected {extra}"
        )

    if model_type == "dummy_prior":
        if resolved["strategy"] != "prior":
            raise ValueError("Production dummy_prior requires fixed strategy='prior'")

    elif model_type == "logistic_regression":
        if resolved["penalty"] not in ("l1", "l2"):
            raise ValueError(
                "Initial production logistic_regression requires penalty in ('l1', 'l2')"
            )
        if resolved["solver"] != "liblinear":
            raise ValueError(
                "Initial production logistic_regression requires fixed solver='liblinear'"
            )
        if type(resolved["max_iter"]) is not int or resolved["max_iter"] != 2000:
            raise ValueError(
                "Initial production logistic_regression requires fixed max_iter=2000"
            )
        if type(resolved["random_state"]) is not int or resolved["random_state"] != RANDOM_SEED:
            raise ValueError(
                f"Initial production logistic_regression requires fixed random_state={RANDOM_SEED}"
            )

    elif model_type == "random_forest":
        if type(resolved["random_state"]) is not int or resolved["random_state"] != RANDOM_SEED:
            raise ValueError(
                f"Initial production random_forest requires fixed random_state={RANDOM_SEED}"
            )
        if resolved["bootstrap"] is not True:
            raise ValueError(
                "Initial production random_forest requires fixed bootstrap=True"
            )
        if type(resolved["n_jobs"]) is not int or resolved["n_jobs"] != checked_n_jobs:
            raise ValueError(
                f"Initial production random_forest requires n_jobs == trusted_n_jobs ({checked_n_jobs})"
            )

    elif model_type == "xgboost":
        if type(resolved["random_state"]) is not int or resolved["random_state"] != RANDOM_SEED:
            raise ValueError(
                f"Initial production xgboost requires fixed random_state={RANDOM_SEED}"
            )
        if type(resolved["n_jobs"]) is not int or resolved["n_jobs"] != checked_n_jobs:
            raise ValueError(
                f"Initial production xgboost requires n_jobs == trusted_n_jobs ({checked_n_jobs})"
            )
        if resolved["tree_method"] != "hist":
            raise ValueError("Initial production xgboost requires fixed tree_method='hist'")
        if resolved["eval_metric"] != "logloss":
            raise ValueError("Initial production xgboost requires fixed eval_metric='logloss'")
        if resolved["objective"] != "binary:logistic":
            raise ValueError("Initial production xgboost requires fixed objective='binary:logistic'")
        if resolved["device"] != "cpu":
            raise ValueError("Initial production xgboost requires fixed device='cpu'")
        if not _is_zero_number(resolved["gamma"]):
            raise ValueError("Initial production xgboost requires fixed gamma=0")
        if not _is_zero_number(resolved["reg_alpha"]):
            raise ValueError("Initial production xgboost requires fixed reg_alpha=0")

    return resolved
