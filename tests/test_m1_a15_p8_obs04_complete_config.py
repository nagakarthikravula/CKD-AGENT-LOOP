"""M1-A15 Workstream A15.4: P8-OBS-04 complete canonical effective-config verification across all 3 models (0 fits)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import VarianceThreshold
from sklearn.impute import MissingIndicator, SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from ml.model_configuration import ModelConfigurationError
from ml.model_factory import build_model_pipeline, verify_effective_pipeline_configuration
from ml.preprocessing import PreprocessingProfile, build_preprocessor


def _sample_bundle(model_type: str):
    if model_type == "logistic_regression":
        return build_model_pipeline("logistic_regression", {"C": 1.0, "penalty": "l2"}, weighting_policy="balanced")
    if model_type == "random_forest":
        return build_model_pipeline(
            "random_forest",
            {"n_estimators": 100, "max_depth": 4, "min_samples_split": 2, "min_samples_leaf": 1, "max_features": "sqrt"},
            weighting_policy="balanced_subsample",
            runtime_n_jobs=1,
        )
    return build_model_pipeline(
        "xgboost",
        {
            "n_estimators": 100,
            "max_depth": 2,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 2,
        },
        weighting_policy="fixed_scale_pos_weight",
        runtime_n_jobs=1,
    )


@pytest.mark.parametrize("model_type", ["logistic_regression", "random_forest", "xgboost"])
def test_p8_obs_04_unmutated_pipelines_match_independent_reference(model_type: str) -> None:
    bundle = _sample_bundle(model_type)
    diag = verify_effective_pipeline_configuration(bundle, expected_config_fingerprint=bundle.config_fingerprint)
    assert diag["verification_status"] == "VERIFIED_UNFITTED_AND_MATCHING"
    assert diag["verification_version"] == "m1-effective-pipeline-config-v2"
    assert diag["independent_reference_matched"] is True
    assert diag["verified_unfitted"] is True


@pytest.mark.parametrize(
    "mutation",
    [
        "scaler_with_mean",
        "scaler_with_std",
        "cont_imputer_strategy",
        "bin_imputer_strategy",
        "cat_imputer_fill",
        "missing_indicator_features",
        "ct_feature_assignment",
        "ct_feature_order",
        "ct_remainder",
        "ohe_handle_unknown",
        "ohe_drop",
        "ohe_sparse_output",
        "vt_threshold",
        "extra_prep_step",
        "reversed_steps",
        "wrong_estimator_class",
        "mutated_hp",
        "mutated_class_weight",
        "mutated_random_state",
        "mutated_n_jobs_or_solver",
        "warm_start",
        "wrong_req_fp",
    ],
)
def test_p8_obs_04_all_preprocessing_and_estimator_mutations_rejected(mutation: str) -> None:
    mt = "logistic_regression" if mutation in {"scaler_with_mean", "scaler_with_std"} else (
        "random_forest" if mutation in {"mutated_class_weight", "mutated_n_jobs_or_solver"} else "logistic_regression"
    )
    bundle = _sample_bundle(mt)
    prep = bundle.preprocessing
    ct = prep.named_steps["column_transformer"]
    ct_map = {name: obj for name, obj, _ in ct.transformers}
    vt = prep.named_steps["constant_filter"]
    est = bundle.estimator

    if mutation == "scaler_with_mean":
        ct_map["cont"].named_steps["scaler"].set_params(with_mean=False)
    elif mutation == "scaler_with_std":
        ct_map["cont"].named_steps["scaler"].set_params(with_std=False)
    elif mutation == "cont_imputer_strategy":
        t = ct_map["cont"].named_steps["imputer"] if mt == "logistic_regression" else ct_map["cont"]
        t.set_params(strategy="mean")
    elif mutation == "bin_imputer_strategy":
        ct_map["bin"].set_params(strategy="most_frequent")
    elif mutation == "cat_imputer_fill":
        ct_map["cat"].named_steps["imputer"].set_params(fill_value="OTHER")
    elif mutation == "missing_indicator_features":
        ct_map["miss"].set_params(features="missing-only")
    elif mutation == "ct_feature_assignment":
        t_name, t_obj, t_cols = ct.transformers[1]
        ct.transformers[1] = (t_name, t_obj, list(t_cols[:-1]))
    elif mutation == "ct_feature_order":
        t_name, t_obj, t_cols = ct.transformers[0]
        ct.transformers[0] = (t_name, t_obj, list(reversed(t_cols)))
    elif mutation == "ct_remainder":
        ct.set_params(remainder="passthrough")
    elif mutation == "ohe_handle_unknown":
        ct_map["cat"].named_steps["onehot"].set_params(handle_unknown="error")
    elif mutation == "ohe_drop":
        ct_map["cat"].named_steps["onehot"].set_params(drop="first")
    elif mutation == "ohe_sparse_output":
        ct_map["cat"].named_steps["onehot"].set_params(sparse_output=True)
    elif mutation == "vt_threshold":
        vt.set_params(threshold=0.01)
    elif mutation == "extra_prep_step":
        prep.steps.append(("extra_scaler", StandardScaler()))
    elif mutation == "reversed_steps":
        bundle.pipeline.steps[:] = [bundle.pipeline.steps[1], bundle.pipeline.steps[0]]
    elif mutation == "wrong_estimator_class":
        class SubLR(LogisticRegression):
            pass
        bundle.pipeline.steps[1] = ("estimator", SubLR(**est.get_params(deep=False)))
    elif mutation == "mutated_hp":
        est.set_params(C=5.0)
    elif mutation == "mutated_class_weight":
        est.set_params(class_weight="balanced")
    elif mutation == "mutated_random_state":
        est.set_params(random_state=99)
    elif mutation == "mutated_n_jobs_or_solver":
        est.set_params(n_jobs=2)
    elif mutation == "warm_start":
        est.set_params(warm_start=True)
    elif mutation == "wrong_req_fp":
        bundle = replace(bundle, config_fingerprint="1" * 64)

    with pytest.raises(ModelConfigurationError):
        verify_effective_pipeline_configuration(bundle)


def test_p8_obs_04_xgboost_hidden_kwargs_callback_and_early_stopping_rejected() -> None:
    for bad_mod in ("scale_pos_weight", "extra_kwarg", "callback", "early_stopping"):
        b = _sample_bundle("xgboost")
        if bad_mod == "scale_pos_weight":
            b.estimator.set_params(scale_pos_weight=3)
        elif bad_mod == "extra_kwarg":
            b.pipeline.steps[1] = ("estimator", XGBClassifier(**{**b.estimator.get_params(deep=False), "rogue_kw": 77}))
        elif bad_mod == "callback":
            b.estimator.set_params(callbacks=[object()])
        elif bad_mod == "early_stopping":
            b.estimator.set_params(early_stopping_rounds=5)

        with pytest.raises(ModelConfigurationError):
            verify_effective_pipeline_configuration(b)
