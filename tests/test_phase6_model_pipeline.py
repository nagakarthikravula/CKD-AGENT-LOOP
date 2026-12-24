"""Phase 6 pipeline binding, cloning, error sanitization, and non-access boundary tests."""

from __future__ import annotations

import pytest
from sklearn.base import clone
from sklearn.pipeline import Pipeline

from ml.model_configuration import ModelConfigurationError, ModelErrorCode
from ml.model_factory import (
    assert_estimator_unfitted,
    build_model_pipeline,
    get_preprocessing_profile,
)
from ml.preprocessing import PreprocessingProfile, build_preprocessor
from ml.research_dataset import load_research_development_dataset, init_access_telemetry


def _hp(model_type: str):
    if model_type == "logistic_regression":
        return {"C": 0.5, "penalty": "l2"}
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


def test_model_family_preprocessing_profile_bindings_and_mismatch_rejection() -> None:
    assert get_preprocessing_profile("logistic_regression") == PreprocessingProfile.SCALED_LINEAR
    assert get_preprocessing_profile("random_forest") == PreprocessingProfile.UNSCALED_TREE
    assert get_preprocessing_profile("xgboost") == PreprocessingProfile.UNSCALED_TREE

    with pytest.raises(ModelConfigurationError) as exc1:
        build_model_pipeline(
            "logistic_regression",
            _hp("logistic_regression"),
            requested_preprocessing_profile=PreprocessingProfile.UNSCALED_TREE,
        )
    assert exc1.value.code == ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH

    with pytest.raises(ModelConfigurationError) as exc2:
        build_model_pipeline(
            "xgboost",
            _hp("xgboost"),
            requested_preprocessing_profile=PreprocessingProfile.SCALED_LINEAR,
        )
    assert exc2.value.code == ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH

    with pytest.raises(ModelConfigurationError) as exc3:
        build_model_pipeline(
            "random_forest",
            _hp("random_forest"),
            custom_preprocessor=build_preprocessor(PreprocessingProfile.UNSCALED_TREE),
        )
    assert exc3.value.code == ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH


@pytest.mark.parametrize("model_type", ["logistic_regression", "random_forest", "xgboost"])
def test_complete_unfitted_pipeline_and_sklearn_clone_compatibility(model_type: str) -> None:
    b1 = build_model_pipeline(model_type, _hp(model_type))
    b2 = build_model_pipeline(model_type, _hp(model_type))

    assert isinstance(b1.pipeline, Pipeline)
    assert list(b1.pipeline.named_steps.keys()) == ["preprocessing", "estimator"]
    assert b1.pipeline is not b2.pipeline
    assert b1.preprocessing is not b2.preprocessing
    assert b1.estimator is not b2.estimator
    assert b1.provenance_mode == "LOCAL_SUPERVISED_RESEARCH_ONLY"
    assert b1.production_lineage_eligible is False

    b1.verify_unfitted()
    cloned = clone(b1.pipeline)
    assert cloned is not b1.pipeline
    assert_estimator_unfitted(cloned)


def test_error_sanitization_and_actual_dataset_non_access() -> None:
    # Sensitive patient/secret fields never enter sanitized dict
    err = ModelConfigurationError(
        ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
        "Bad labels",
        safe_context={"patient_id": "PAT-99999", "raw_labels": "[0,1]", "model_type": "xgboost"},
    )
    d = err.to_dict()
    assert "PAT-99999" not in str(d)
    assert "raw_labels" not in d["safe_context"]
    assert d["safe_context"] == {"model_type": "xgboost"}

    # Actual V2 dataset path remains fail-closed before disk open
    telem = init_access_telemetry()
    with pytest.raises(Exception):
        load_research_development_dataset(access_telemetry=telem)
    assert telem["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"
    assert telem["actual_train_csv_opened"] is False
