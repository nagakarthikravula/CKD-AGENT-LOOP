"""Unit tests for strict numeric input validation (Phase 2)."""

from __future__ import annotations

import math

import pytest

from judge_foundation.errors import FoundationErrorCode, FoundationInputError
from judge_foundation.numeric_validation import (
    validate_binary_inputs,
    validate_binary_labels,
    validate_finite_float,
    validate_probabilities,
    validate_threshold,
)


def test_valid_binary_inputs() -> None:
    labels, probs, thresh = validate_binary_inputs([0, 1, 0, 1], [0.0, 1.0, 0.25, 0.5], threshold=0.5)
    assert labels == (0, 1, 0, 1)
    assert probs == (0.0, 1.0, 0.25, 0.5)
    assert thresh == 0.5


@pytest.mark.parametrize(
    "bad_labels",
    [
        [],
        [True, False],
        [0.0, 1.0],
        ["0", "1"],
        [0, 2],
        [-1, 1],
        [[0, 1]],
        "01",
        None,
    ],
)
def test_reject_invalid_labels_no_raw_array_leak(bad_labels: object) -> None:
    with pytest.raises(FoundationInputError) as exc_info:
        validate_binary_labels(bad_labels)
    assert exc_info.value.code == FoundationErrorCode.JF_INVALID_INPUT


@pytest.mark.parametrize(
    "bad_probs",
    [
        [],
        [True, False],
        ["0.5", "0.2"],
        [math.nan, 0.5],
        [math.inf, 0.5],
        [-math.inf, 0.5],
        [-0.01, 0.5],
        [1.01, 0.5],
        [[0.2, 0.8]],
        "0.5",
        None,
    ],
)
def test_reject_invalid_probabilities_no_clipping(bad_probs: object) -> None:
    with pytest.raises(FoundationInputError) as exc_info:
        validate_probabilities(bad_probs)
    assert exc_info.value.code == FoundationErrorCode.JF_INVALID_INPUT


def test_mismatched_lengths_and_bad_thresholds_rejected() -> None:
    with pytest.raises(FoundationInputError):
        validate_binary_inputs([0, 1], [0.2])

    for bad_th in (True, False, "0.5", math.nan, math.inf, -0.1, 1.1):
        with pytest.raises(FoundationInputError):
            validate_threshold(bad_th)

    with pytest.raises(FoundationInputError):
        validate_finite_float(math.nan, field_id="x")

    # Verify error messages do not echo back raw input sequences
    secret_marker_arr = [0, 1, 999999]
    with pytest.raises(FoundationInputError) as exc_info:
        validate_binary_labels(secret_marker_arr)
    assert "999999" not in str(exc_info.value)
