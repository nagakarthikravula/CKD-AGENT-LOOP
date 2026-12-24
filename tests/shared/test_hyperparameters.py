
from types import MappingProxyType
import pytest

from shared.hyperparameters import (
    validate_agent_hyperparameters,
    validate_model_hyperparameters,
    validate_resolved_hyperparameters,
    validate_runtime_n_jobs,
)
from shared.validators import validate_identifier, validate_requested_hyperparameters


@pytest.mark.parametrize(
    "model,hp",
    [
        ("dummy_prior", {}),
        ("dummy_prior", {"strategy": "prior"}),
        ("logistic_regression", {"C": 1.0}),
        ("logistic_regression", {"penalty": "l1"}),
        ("logistic_regression", {
            "penalty": "l2",
            "class_weight": "balanced",
        }),
        ("random_forest", {
            "n_estimators": 200,
            "max_depth": 8,
            "max_features": "sqrt",
        }),
        # V3 migration (M1-M2-015/016 Stage G): gamma/reg_alpha are fixed at 0 for
        # production and excluded from initial Agent requests; test tunable reg_lambda.
        ("xgboost", {
            "n_estimators": 200,
            "learning_rate": 0.1,
            "reg_lambda": 1.0,
        }),
    ],
)
def test_valid_agent_parameters(model, hp):
    assert validate_agent_hyperparameters(model, hp) == hp


@pytest.mark.parametrize(
    "model,hp",
    [
        ("unknown", {}),
        ("dummy_prior", {"strategy": "stratified"}),
        ("logistic_regression", {"C": 0}),
        ("logistic_regression", {"C": -1}),
        ("logistic_regression", {"C": True}),
        ("logistic_regression", {"C": "1"}),
        ("logistic_regression", {"C": float("nan")}),
        ("logistic_regression", {"solver": "saga"}),
        ("logistic_regression", {"max_iter": 500}),
        ("logistic_regression", {"penalty": "elasticnet"}),
        ("logistic_regression", {"penalty": None}),
        ("logistic_regression", {"l1_ratio": 0.5}),
        ("logistic_regression", {"l1_ratio": None}),
        ("logistic_regression", {"class_weight": "invalid"}),
        ("random_forest", {"n_estimators": 0}),
        ("random_forest", {"n_estimators": 2001}),
        ("random_forest", {"n_estimators": True}),
        ("random_forest", {"max_depth": 129}),
        ("random_forest", {"min_samples_split": 1}),
        ("random_forest", {"min_samples_leaf": 0}),
        ("random_forest", {"max_features": True}),
        ("random_forest", {"max_features": 1.1}),
        ("random_forest", {"max_features": "invalid"}),
        ("random_forest", {"n_jobs": 2}),
        ("random_forest", {"bootstrap": True}),
        ("xgboost", {"n_estimators": 5001}),
        ("xgboost", {"max_depth": 17}),
        ("xgboost", {"learning_rate": 0}),
        ("xgboost", {"learning_rate": 1.1}),
        ("xgboost", {"subsample": 0}),
        ("xgboost", {"colsample_bytree": 1.1}),
        ("xgboost", {"gamma": 0.0}),
        ("xgboost", {"reg_alpha": 0.0}),
        ("xgboost", {"gamma": -1}),
        ("xgboost", {"reg_alpha": -1}),
        ("xgboost", {"reg_lambda": -1}),
        ("xgboost", {"min_child_weight": -1}),
        ("xgboost", {"scale_pos_weight": 0}),
        ("xgboost", {"n_jobs": 2}),
        ("xgboost", {"unknown_parameter": 1}),
    ],
)
def test_invalid_agent_parameters(model, hp):
    with pytest.raises(ValueError):
        validate_agent_hyperparameters(model, hp)


def test_general_elasticnet_valid():
    hp = {
        "solver": "saga",
        "penalty": "elasticnet",
        "l1_ratio": 0.5,
    }

    assert validate_model_hyperparameters(
        "logistic_regression", hp
    ) == hp


@pytest.mark.parametrize(
    "hp",
    [
        {
            "solver": "saga",
            "penalty": "elasticnet",
        },
        {
            "solver": "saga",
            "penalty": "elasticnet",
            "l1_ratio": None,
        },
        {
            "solver": "saga",
            "penalty": "elasticnet",
            "l1_ratio": True,
        },
        {
            "solver": "saga",
            "penalty": "elasticnet",
            "l1_ratio": -0.1,
        },
        {
            "solver": "saga",
            "penalty": "elasticnet",
            "l1_ratio": 1.1,
        },
        {
            "solver": "liblinear",
            "penalty": "elasticnet",
            "l1_ratio": 0.5,
        },
        {
            "solver": "lbfgs",
            "penalty": "l1",
        },
        {
            "solver": "saga",
            "penalty": "l2",
            "l1_ratio": 0.5,
        },
    ],
)
def test_a1_solver_penalty_regression(hp):
    with pytest.raises(ValueError):
        validate_model_hyperparameters(
            "logistic_regression", hp
        )


@pytest.mark.parametrize(
    "model",
    ["random_forest", "xgboost"],
)
@pytest.mark.parametrize(
    "bad",
    ["bad", True, 1.5, 0, -1, -2, 64, None],
)
def test_a2_invalid_n_jobs(model, bad):
    with pytest.raises(ValueError):
        validate_model_hyperparameters(
            model,
            {"n_jobs": bad},
        )


@pytest.mark.parametrize(
    "model",
    ["random_forest", "xgboost"],
)
@pytest.mark.parametrize("value", [1, 2, 8])
def test_a2_valid_bounded_n_jobs(model, value):
    assert validate_model_hyperparameters(
        model,
        {"n_jobs": value},
    ) == {"n_jobs": value}


@pytest.mark.parametrize(
    "maximum",
    [True, 0, -1, 33, "8", 8.0],
)
def test_invalid_runtime_resource_ceiling(maximum):
    with pytest.raises(ValueError):
        validate_runtime_n_jobs(
            1,
            maximum=maximum,
        )


def test_runtime_resource_limit_enforced():
    with pytest.raises(ValueError):
        validate_runtime_n_jobs(3, maximum=2)


def test_runtime_resource_limit_accepted():
    assert validate_runtime_n_jobs(
        2,
        maximum=2,
    ) == 2


def test_requested_parameters_not_expanded():
    hp = {"C": 1.0, "penalty": "l1"}

    validated = validate_agent_hyperparameters(
        "logistic_regression",
        hp,
    )

    assert validated == hp
    assert "solver" not in validated
    assert "max_iter" not in validated


def test_parameter_defensive_copy():
    hp = {"C": 1.0}

    validated = validate_agent_hyperparameters(
        "logistic_regression",
        hp,
    )

    hp["C"] = -1

    assert validated["C"] == 1.0


@pytest.mark.parametrize(
    "value",
    ["campaign.v2", "run.001", "experiment.v1"],
)
def test_safe_internal_period_preserved(value):
    assert validate_identifier(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "CON.txt",
        "LPT1.model",
        "campaign..v2",
        "campaign.",
    ],
)
def test_unsafe_period_rejected(value):
    with pytest.raises(ValueError):
        validate_identifier(value)


def test_expression_text_rejected():
    with pytest.raises(ValueError):
        validate_model_hyperparameters(
            "logistic_regression",
            {"penalty": "eval('l2')"},
        )


def test_mapping_proxy_interoperability():
    frozen = MappingProxyType({"n_estimators": 100, "n_jobs": 4})
    assert validate_model_hyperparameters("random_forest", frozen) == {
        "n_estimators": 100,
        "n_jobs": 4,
    }
    assert validate_resolved_hyperparameters(
        "random_forest",
        MappingProxyType({"n_estimators": 100, "random_state": 42, "n_jobs": 16}),
    ) == {"n_estimators": 100, "random_state": 42, "n_jobs": 16}
    assert validate_requested_hyperparameters(
        MappingProxyType({"C": 1.0, "penalty": "l2"})
    ) == {"C": 1.0, "penalty": "l2"}


def test_resolved_hyperparameters_validator_runtime_pinned_keys():
    xgb_ok = validate_resolved_hyperparameters(
        "xgboost",
        {
            "n_estimators": 200,
            "learning_rate": 0.05,
            "random_state": 42,
            "tree_method": "hist",
            "eval_metric": "logloss",
            "n_jobs": 32,
        },
    )
    assert xgb_ok["random_state"] == 42
    assert xgb_ok["tree_method"] == "hist"

    lr_ok = validate_resolved_hyperparameters(
        "logistic_regression",
        {"C": 1.0, "penalty": "l2", "solver": "liblinear", "max_iter": 2000, "random_state": 42},
    )
    assert lr_ok["random_state"] == 42

    for bad_model, bad_hp in (
        ("dummy_prior", {"strategy": "prior", "random_state": 42}),
        ("logistic_regression", {"C": 1.0, "tree_method": "hist"}),
        ("random_forest", {"n_estimators": 100, "random_state": True}),
        ("xgboost", {"n_estimators": 100, "tree_method": "gpu_hist"}),
        ("xgboost", {"n_estimators": 100, "eval_metric": "eval('logloss')"}),
        ("xgboost", {"n_estimators": 100, "n_jobs": 33}),
    ):
        with pytest.raises(ValueError):
            validate_resolved_hyperparameters(bad_model, bad_hp)
