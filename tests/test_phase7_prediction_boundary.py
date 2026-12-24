"""Focused tests for P6-OBS-02 and P6-OBS-03 using estimator-interface test doubles (zero fitting)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from ml.metric_validation import (
    MetricErrorCode,
    MetricValidationError,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
    validate_binary_predicted_labels,
)
from ml.model_configuration import ModelConfigurationError, ModelErrorCode
from ml.model_factory import verify_estimator_interface_compatibility


class _FakeEstimatorDouble:
    """Pure test double exposing classes_, predict(), predict_proba() without fitting any model."""

    def __init__(self, *, classes: Any, preds: Any, proba: Any) -> None:
        self.classes_ = classes
        self._preds = preds
        self._proba = proba

    def predict(self, X: Any) -> Any:
        return self._preds

    def predict_proba(self, X: Any) -> Any:
        return self._proba


@pytest.mark.parametrize(
    "bad_classes",
    [
        [0.2, 1.8],
        np.array([0.2, 1.8], dtype=float),
        [0.0, 1.0],
        np.array([0.0, 1.0], dtype=float),
        [0, 2],
        [1, 1],
        [0, 0],
        [0, float("nan")],
        [0, float("inf")],
        ["0", "1"],
        [0],
        [0, 1, 2],
        [True, False],
        np.array([True, False], dtype=bool),
        None,
        np.array([[0, 1]], dtype=int),
    ],
)
def test_p6_obs_02_invalid_original_class_labels_rejected_before_conversion(bad_classes: Any) -> None:
    with pytest.raises(MetricValidationError) as exc_mv:
        validate_binary_class_labels(bad_classes)
    assert exc_mv.value.code in {
        MetricErrorCode.INVALID_CLASS_LABELS,
        MetricErrorCode.MISSING_POSITIVE_CLASS_IDENTITY,
    }

    fake = _FakeEstimatorDouble(
        classes=bad_classes,
        preds=np.array([0, 1], dtype=np.int64),
        proba=np.array([[0.8, 0.2], [0.3, 0.7]], dtype=np.float64),
    )
    with pytest.raises(ModelConfigurationError) as exc_mf:
        verify_estimator_interface_compatibility(fake, np.zeros((2, 2)), expected_row_count=2)
    assert exc_mf.value.code == ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED


def test_p6_obs_02_reversed_valid_class_ordering_supported() -> None:
    probs_2d = np.array([[0.85, 0.15], [0.25, 0.75]], dtype=np.float64)
    pos_vec = extract_positive_class_probabilities(probs_2d, classes=np.array([1, 0], dtype=np.int64))
    assert np.allclose(pos_vec, [0.85, 0.25], atol=1e-12)

    fake = _FakeEstimatorDouble(
        classes=np.array([1, 0], dtype=np.int64),
        preds=np.array([1, 0], dtype=np.int64),
        proba=probs_2d,
    )
    res = verify_estimator_interface_compatibility(fake, np.zeros((2, 2)), expected_row_count=2)
    assert res["classes"] == [1, 0]
    assert res["positive_class_column_index"] == 0
    assert res["positive_prob_min"] == pytest.approx(0.25)
    assert res["positive_prob_max"] == pytest.approx(0.85)


@pytest.mark.parametrize(
    "bad_preds",
    [
        [0.2, 0.8],
        [0.0, 1.0],
        np.array([0.0, 1.0], dtype=float),
        ["0", "1"],
        [0, float("nan")],
        [0, float("inf")],
        [-1, 1],
        [0, 2],
        [[0], [1]],
        np.array([[0], [1]], dtype=np.int64),
        [True, False],
        np.array([0, "bad"], dtype=object),
        [],
        [0],
    ],
)
def test_p6_obs_03_invalid_predicted_labels_rejected(bad_preds: Any) -> None:
    with pytest.raises(MetricValidationError) as exc_mv:
        validate_binary_predicted_labels(bad_preds, expected_sample_count=2)
    assert exc_mv.value.code in {
        MetricErrorCode.INVALID_PREDICTED_LABELS,
        MetricErrorCode.SAMPLE_COUNT_MISMATCH,
    }

    fake = _FakeEstimatorDouble(
        classes=np.array([0, 1], dtype=np.int64),
        preds=bad_preds,
        proba=np.array([[0.8, 0.2], [0.3, 0.7]], dtype=np.float64),
    )
    with pytest.raises(ModelConfigurationError) as exc_mf:
        verify_estimator_interface_compatibility(fake, np.zeros((2, 2)), expected_row_count=2)
    assert exc_mf.value.code == ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED


def test_p6_obs_03_valid_binary_predicted_labels_preserved() -> None:
    arr = np.array([0, 1, 1, 0], dtype=np.int64)
    snap = arr.copy()
    validated = validate_binary_predicted_labels(arr, expected_sample_count=4)
    assert np.array_equal(validated, [0, 1, 1, 0])
    assert np.array_equal(arr, snap)
