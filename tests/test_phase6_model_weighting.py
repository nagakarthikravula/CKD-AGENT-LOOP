"""Phase 6 class-weight policy compatibility and training-fold resolution tests (M6-13..M6-17)."""

from __future__ import annotations

import numpy as np
import pytest

from ml.model_configuration import ModelConfigurationError, ModelErrorCode, validate_model_configuration
from ml.model_weighting import (
    WeightingPolicy,
    compute_training_fold_scale_pos_weight,
    get_weighting_compatibility_table,
    resolve_model_weighting,
)


def test_weighting_compatibility_table_matches_runtime() -> None:
    tbl = {r["model_type"]: r for r in get_weighting_compatibility_table()}
    assert set(tbl.keys()) == {"logistic_regression", "random_forest", "xgboost"}
    assert tbl["logistic_regression"]["supported_policies"] == ["none", "balanced"]
    assert tbl["random_forest"]["supported_policies"] == ["none", "balanced", "balanced_subsample"]
    assert tbl["xgboost"]["supported_policies"] == ["none", "fixed_scale_pos_weight", "training_fold_ratio"]


def test_supported_weighting_mappings_per_model() -> None:
    # LR: none, balanced
    lr_none = resolve_model_weighting("logistic_regression", policy=WeightingPolicy.NONE)
    assert lr_none.resolved_constructor_param_name == "class_weight"
    assert lr_none.resolved_constructor_param_value is None

    lr_bal = resolve_model_weighting("logistic_regression", policy="balanced")
    assert lr_bal.resolved_constructor_param_value == "balanced"
    assert lr_bal.resolution_timing == "construction_time"

    # RF: none, balanced, balanced_subsample
    rf_bs = resolve_model_weighting("random_forest", policy="balanced_subsample")
    assert rf_bs.resolved_constructor_param_value == "balanced_subsample"

    # XGB: none, fixed {1,2,3}, training_fold_ratio
    xgb_none = resolve_model_weighting("xgboost", policy="none")
    assert xgb_none.resolved_constructor_param_name == "scale_pos_weight"
    assert xgb_none.resolved_constructor_param_value == 1

    xgb_fix = resolve_model_weighting("xgboost", policy="fixed_scale_pos_weight", scale_pos_weight_choice=3)
    assert xgb_fix.resolved_constructor_param_value == 3
    assert xgb_fix.development_yaml_active_domain_compatible is True

    y_train = np.array([0, 0, 0, 1, 0, 0, 1, 0], dtype=np.int64)  # 6 neg / 2 pos = 3.0
    y_snap = y_train.copy()
    xgb_ratio = resolve_model_weighting("xgboost", policy="training_fold_ratio", training_labels=y_train)
    assert xgb_ratio.resolved_constructor_param_value == pytest.approx(3.0)
    assert xgb_ratio.training_negative_count == 6
    assert xgb_ratio.training_positive_count == 2
    assert xgb_ratio.derived_from_training_labels_only is True
    assert xgb_ratio.resolution_timing == "fold_resolution_time"
    assert np.array_equal(y_train, y_snap)


@pytest.mark.parametrize(
    "model_type,bad_policy",
    [
        ("logistic_regression", "balanced_subsample"),
        ("logistic_regression", "fixed_scale_pos_weight"),
        ("logistic_regression", "training_fold_ratio"),
        ("random_forest", "fixed_scale_pos_weight"),
        ("random_forest", "training_fold_ratio"),
        ("xgboost", "balanced"),
        ("xgboost", "balanced_subsample"),
        ("xgboost", "custom_weights"),
    ],
)
def test_unsupported_weighting_policy_combinations_rejected(model_type: str, bad_policy: str) -> None:
    with pytest.raises(ModelConfigurationError) as exc:
        resolve_model_weighting(model_type, policy=bad_policy)
    assert exc.value.code == ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY


def test_training_fold_ratio_validation_rejects_bad_labels_and_held_out_role() -> None:
    # Missing positive class
    with pytest.raises(ModelConfigurationError) as exc_pos:
        compute_training_fold_scale_pos_weight([0, 0, 0, 0])
    assert exc_pos.value.code == ModelErrorCode.INVALID_TRAINING_FOLD_LABELS

    # Missing negative class
    with pytest.raises(ModelConfigurationError) as exc_neg:
        compute_training_fold_scale_pos_weight([1, 1, 1])
    assert exc_neg.value.code == ModelErrorCode.INVALID_TRAINING_FOLD_LABELS

    # Empty, float, bool, unknown integer, 2D, held_out partition role
    for bad_labels in ([], [0, 1, 2], [0, 1, -1], [0.0, 1.0], [True, False], np.zeros((2, 2), dtype=int)):
        with pytest.raises(ModelConfigurationError) as exc_l:
            compute_training_fold_scale_pos_weight(bad_labels)
        assert exc_l.value.code == ModelErrorCode.INVALID_TRAINING_FOLD_LABELS

    with pytest.raises(ModelConfigurationError) as exc_role:
        compute_training_fold_scale_pos_weight([0, 0, 1], partition_role="held_out")
    assert exc_role.value.code == ModelErrorCode.INVALID_TRAINING_FOLD_LABELS

    with pytest.raises(ModelConfigurationError) as exc_missing:
        resolve_model_weighting("xgboost", policy="training_fold_ratio", training_labels=None)
    assert exc_missing.value.code == ModelErrorCode.INVALID_TRAINING_FOLD_LABELS


def test_conflicting_hyperparameter_and_weighting_policy_rejected() -> None:
    with pytest.raises(ModelConfigurationError) as exc:
        validate_model_configuration(
            "logistic_regression",
            {"C": 1.0, "penalty": "l2", "class_weight": "balanced"},
            weighting_policy="none",
        )
    assert exc.value.code == ModelErrorCode.INVALID_PARAMETER_COMBINATION

    with pytest.raises(ModelConfigurationError) as exc_xgb:
        validate_model_configuration(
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
            weighting_policy="none",
        )
    assert exc_xgb.value.code == ModelErrorCode.INVALID_PARAMETER_COMBINATION
