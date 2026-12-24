"""Strict numeric input validation for isolated synthetic Judge metrics (M3-A17).

Rejects NaN, +/-inf, bool coercion, string numbers, wrong dimensions, empty arrays,
and out-of-range values without implicit clipping, label remapping, or raw array leakage.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from judge_foundation.errors import FoundationInputError


def _is_sequence_not_str_bytes(obj: Any) -> bool:
    return isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray))


def validate_finite_float(
    value: Any,
    *,
    field_id: str,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    """Validate a single real numeric value strictly (rejecting bool, str, NaN, inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FoundationInputError(
            f"Expected finite int or float, got {type(value).__name__}",
            field_id=field_id,
        )
    fval = float(value)
    if not math.isfinite(fval):
        raise FoundationInputError("Non-finite value (NaN or infinity) is not permitted", field_id=field_id)
    if min_value is not None and fval < min_value:
        raise FoundationInputError(f"Value must be >= {min_value}", field_id=field_id)
    if max_value is not None and fval > max_value:
        raise FoundationInputError(f"Value must be <= {max_value}", field_id=field_id)
    return fval


def validate_threshold(threshold: Any, *, field_id: str = "threshold") -> float:
    """Validate synthetic classification threshold in [0.0, 1.0]."""
    return validate_finite_float(threshold, field_id=field_id, min_value=0.0, max_value=1.0)


def validate_binary_labels(y_true: Any, *, field_id: str = "y_true") -> tuple[int, ...]:
    """Validate 1D sequence of strict binary integer labels {0, 1} without coercion."""
    if not _is_sequence_not_str_bytes(y_true):
        raise FoundationInputError(
            f"Expected 1D sequence of binary integer labels, got {type(y_true).__name__}",
            field_id=field_id,
        )
    if len(y_true) == 0:
        raise FoundationInputError("Label sequence must not be empty", field_id=field_id)

    cleaned: list[int] = []
    for idx, item in enumerate(y_true):
        if _is_sequence_not_str_bytes(item):
            raise FoundationInputError(
                f"Malformed nested dimension detected at index {idx}",
                field_id=field_id,
            )
        if isinstance(item, bool):
            raise FoundationInputError(
                f"Boolean label at index {idx} is prohibited (strict int {{0, 1}} required)",
                field_id=field_id,
            )
        if not isinstance(item, int):
            raise FoundationInputError(
                f"Invalid label type {type(item).__name__} at index {idx} (strict int {{0, 1}} required)",
                field_id=field_id,
            )
        if item not in (0, 1):
            raise FoundationInputError(
                f"Label out of binary domain {{0, 1}} at index {idx}",
                field_id=field_id,
            )
        cleaned.append(item)
    return tuple(cleaned)


def validate_probabilities(y_prob: Any, *, field_id: str = "y_prob") -> tuple[float, ...]:
    """Validate 1D sequence of finite numeric probabilities strictly within [0.0, 1.0]."""
    if not _is_sequence_not_str_bytes(y_prob):
        raise FoundationInputError(
            f"Expected 1D sequence of numeric probabilities, got {type(y_prob).__name__}",
            field_id=field_id,
        )
    if len(y_prob) == 0:
        raise FoundationInputError("Probability sequence must not be empty", field_id=field_id)

    cleaned: list[float] = []
    for idx, item in enumerate(y_prob):
        if _is_sequence_not_str_bytes(item):
            raise FoundationInputError(
                f"Malformed nested dimension detected at index {idx}",
                field_id=field_id,
            )
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise FoundationInputError(
                f"Invalid probability type {type(item).__name__} at index {idx}",
                field_id=field_id,
            )
        fval = float(item)
        if not math.isfinite(fval):
            raise FoundationInputError(
                f"Non-finite probability (NaN/inf) at index {idx}",
                field_id=field_id,
            )
        if fval < 0.0 or fval > 1.0:
            raise FoundationInputError(
                f"Probability outside [0.0, 1.0] at index {idx} (implicit clipping prohibited)",
                field_id=field_id,
            )
        cleaned.append(fval)
    return tuple(cleaned)


def validate_binary_inputs(
    y_true: Any,
    y_prob: Any,
    *,
    threshold: Any = 0.5,
) -> tuple[tuple[int, ...], tuple[float, ...], float]:
    """Validate paired binary labels, probabilities, and finite threshold."""
    labels = validate_binary_labels(y_true, field_id="y_true")
    probs = validate_probabilities(y_prob, field_id="y_prob")
    if len(labels) != len(probs):
        raise FoundationInputError(
            f"Input lengths mismatch: y_true has {len(labels)}, y_prob has {len(probs)}",
            field_id="y_true/y_prob",
        )
    thresh = validate_threshold(threshold, field_id="threshold")
    return labels, probs, thresh
