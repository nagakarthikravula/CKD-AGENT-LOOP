"""Phase 7 strict metric input validation & threshold boundary tests (Section 11-14, 40)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from ml.metric_validation import (
    MetricErrorCode,
    MetricValidationError,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
    validate_binary_target_labels,
    validate_metric_inputs,
    validate_positive_class_probability_vector,
)


@pytest.mark.parametrize(
    "bad_targets",
    [
        [],
        None,
        [0, 2],
        [0, -1],
        [0.0, 1.0],
        [0.2, 0.8],
        [True, False],
        ["0", "1"],
        [0, float("nan")],
        [[0], [1]],
        np.array([0, "x"], dtype=object),
    ],
)
def test_invalid_target_labels_rejected(bad_targets: Any) -> None:
    with pytest.raises(MetricValidationError) as exc:
        validate_binary_target_labels(bad_targets)
    assert exc.value.code == MetricErrorCode.INVALID_TARGET_LABELS


@pytest.mark.parametrize(
    "bad_probs_2d,classes,expected_code",
    [
        ([], [0, 1], MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS),
        ([0.2, 0.8], [0, 1], MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS),
        (np.zeros((2, 3)), [0, 1], MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS),
        ([[0.5, 0.5]], [0, 1], MetricErrorCode.SAMPLE_COUNT_MISMATCH),
        ([[0.2, float("nan")], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[0.2, float("inf")], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[-0.1, 1.1], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[0.2, 1.2], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[0.6, 0.6], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[0.2, 0.5], [0.3, 0.7]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[True, False], [False, True]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([["0.2", "0.8"], ["0.3", "0.7"]], [0, 1], MetricErrorCode.INVALID_PROBABILITY_VALUES),
        ([[0.2, 0.8], [0.3, 0.7]], None, MetricErrorCode.MISSING_POSITIVE_CLASS_IDENTITY),
    ],
)
def test_invalid_probability_matrices_rejected_without_clipping(
    bad_probs_2d: Any, classes: Any, expected_code: MetricErrorCode
) -> None:
    with pytest.raises(MetricValidationError) as exc:
        extract_positive_class_probabilities(bad_probs_2d, classes=classes, expected_sample_count=2)
    assert exc.value.code == expected_code


def test_float32_probability_row_sum_tolerance_and_decision_score_rejection() -> None:
    p32 = np.array([[0.33333334, 0.6666667], [0.7, 0.3]], dtype=np.float32)
    vec = extract_positive_class_probabilities(p32, classes=np.array([0, 1], dtype=np.int64))
    assert vec.shape == (2,)
    assert vec.dtype == np.float64

    # Unbounded decision_function score rejected cleanly
    with pytest.raises(MetricValidationError) as exc_df:
        validate_positive_class_probability_vector([-1.5, 2.3])
    assert exc_df.value.code == MetricErrorCode.INVALID_PROBABILITY_VALUES


def test_threshold_boundary_and_input_preservation() -> None:
    y_true = np.array([0, 0, 1, 1], dtype=np.int64)
    p_vec = np.array([0.4999999, 0.5, 0.5, 0.0], dtype=np.float64)
    yt_snap, pv_snap = y_true.copy(), p_vec.copy()

    # Exact >= 0.5 boundary rule
    preds = derive_binary_predictions_from_probabilities(p_vec, decision_threshold=0.5)
    assert np.array_equal(preds, [0, 1, 1, 0])
    assert np.array_equal(y_true, yt_snap)
    assert np.array_equal(p_vec, pv_snap)

    # Disallowed threshold values rejected
    for bad_t in (0.4, 0.6, True, float("nan"), 0.0, 1.0):
        with pytest.raises(MetricValidationError) as exc_t:
            derive_binary_predictions_from_probabilities(p_vec, decision_threshold=bad_t)  # type: ignore[arg-type]
        assert exc_t.value.code == MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION

    # Estimator y_pred preserved cleanly without silent replacement by p >= 0.5
    explicit_pred = np.array([0, 0, 0, 1], dtype=np.int64)
    val = validate_metric_inputs(y_true=y_true, y_pred=explicit_pred, y_prob_positive=p_vec)
    assert val.prediction_source == "estimator_predicted_labels"
    assert np.array_equal(val.y_pred, explicit_pred)

    # Ambiguous simultaneous y_pred and derive_predictions_from_probabilities=True rejected
    with pytest.raises(MetricValidationError):
        validate_metric_inputs(
            y_true=y_true,
            y_pred=explicit_pred,
            y_prob_positive=p_vec,
            derive_predictions_from_probabilities=True,
        )
