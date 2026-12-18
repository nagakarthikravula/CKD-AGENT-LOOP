"""Phase 6 active search space, conditional Optuna naming, and V4 domain parity tests."""

from __future__ import annotations

import optuna
import pytest

from agent.search_space import (
    FIXED_EXCLUDED_SETTINGS,
    STARTUP_TRIAL_CONFIGS,
    canonical_to_optuna_params,
    compute_search_space_digest,
    get_active_search_space_spec,
    optuna_to_canonical_params,
    suggest_conditional_optuna_parameters,
)
from shared.hyperparameters import (
    INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS,
    validate_initial_agent_search_parameters,
)


def test_search_space_excludes_dummy_and_fixed_runtime_keys():
    spec = get_active_search_space_spec()
    assert spec["baseline_model"] == "dummy_prior"
    assert spec["optimizable_models"] == ["logistic_regression", "random_forest", "xgboost"]
    assert spec["search_space_digest"] == compute_search_space_digest()
    assert len(spec["startup_coverage_configs"]) == 3

    for model_type, excluded in FIXED_EXCLUDED_SETTINGS.items():
        if model_type == "dummy_prior":
            continue
        req_keys = INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS[model_type]
        assert not (set(excluded.keys()) & set(req_keys))


def test_startup_configs_roundtrip_and_satisfy_v4_validator():
    for model_type, hp in STARTUP_TRIAL_CONFIGS:
        validated = validate_initial_agent_search_parameters(
            model_type, hp, require_complete=True
        )
        opt_params = canonical_to_optuna_params(model_type, validated)
        assert opt_params["model_type"] == model_type
        recovered_model, recovered_hp = optuna_to_canonical_params(opt_params)
        assert recovered_model == model_type
        validate_initial_agent_search_parameters(
            recovered_model, recovered_hp, require_complete=True
        )


def test_conditional_optuna_suggestion_distinct_prefixes_and_v4_validity():
    study = optuna.create_study(
        direction="maximize",
        sampler=optuna.samplers.TPESampler(seed=42, n_startup_trials=5),
    )
    seen_prefixes: set[str] = set()
    for _ in range(9):
        t = study.ask()
        model_type, canonical = suggest_conditional_optuna_parameters(t)
        assert model_type in ("logistic_regression", "random_forest", "xgboost")
        validate_initial_agent_search_parameters(
            model_type, canonical, require_complete=True
        )
        # Ensure Optuna trial param names are strictly prefixed (never raw Trainer keys except model_type)
        for p_name in t.params.keys():
            if p_name != "model_type":
                assert p_name.startswith(("lr_", "rf_", "xgb_"))
                seen_prefixes.add(p_name.split("_", 1)[0])
        study.tell(t.number, 0.8)
    assert len(seen_prefixes) >= 2


def test_fixed_and_unknown_keys_rejected_if_passed_as_canonical():
    with pytest.raises(ValueError):
        canonical_to_optuna_params("dummy_prior", {"strategy": "prior"})
    with pytest.raises(ValueError):
        canonical_to_optuna_params(
            "logistic_regression",
            {"C": 1.0, "penalty": "l2", "class_weight": None, "solver": "liblinear"},
        )
    with pytest.raises(ValueError):
        canonical_to_optuna_params(
            "xgboost",
            {
                "n_estimators": 150,
                "max_depth": 3,
                "learning_rate": 0.1,
                "subsample": 0.85,
                "colsample_bytree": 0.85,
                "min_child_weight": 1,
                "reg_lambda": 1.0,
                "scale_pos_weight": 1,
                "gamma": 0,
            },
        )
