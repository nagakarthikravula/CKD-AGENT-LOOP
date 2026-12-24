"""Strict binary classification & metric input validation for Member 1 ML Pipeline (Phase 7).

Resolves P6-OBS-02 (strict original class-label validation before any conversion)
and P6-OBS-03 (strict predicted binary label validation), and provides reusable
validation across fold-level evaluation, grouped CV aggregation, and aligned OOF scoring.

Validation guarantees:
- Validates original types and values BEFORE integer/float conversion.
- Rejects fractional values, booleans disguised as ints/floats, strings, objects,
  NaN, Inf, nested/malformed arrays, empty inputs, and out-of-domain labels.
- Never mutates caller arrays, never clips invalid probabilities, and never
  silently replaces missing/invalid values.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np

APPROVED_DECISION_THRESHOLD = 0.5
APPROVED_THRESHOLD_RULE = "greater_than_or_equal"
DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE = 1e-5  # Accommodates IEEE-754 float32 estimator outputs (e.g., XGBoost)
MAX_ALLOWED_PROBABILITY_ROW_SUM_TOLERANCE = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE


def validate_probability_row_sum_tolerance(row_sum_tolerance: Any) -> float:
    """Enforce finite, strictly positive, non-weakened row-sum tolerance <= 1e-5 (P7-OBS-05)."""
    if (
        isinstance(row_sum_tolerance, (bool, np.bool_))
        or not isinstance(row_sum_tolerance, (int, float, np.integer, np.floating))
    ):
        raise MetricValidationError(
            MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
            "row_sum_tolerance must be a finite numeric value <= 1e-5.",
        )
    fval = float(row_sum_tolerance)
    if not math.isfinite(fval) or fval <= 0.0 or fval > MAX_ALLOWED_PROBABILITY_ROW_SUM_TOLERANCE:
        raise MetricValidationError(
            MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
            f"row_sum_tolerance={row_sum_tolerance!r} invalid; must satisfy 0 < tol <= {MAX_ALLOWED_PROBABILITY_ROW_SUM_TOLERANCE}.",
        )
    return fval

_SAFE_ERROR_KEYS: frozenset[str] = frozenset(
    {
        "expected_count",
        "observed_count",
        "expected_ndim",
        "observed_ndim",
        "metric_name",
        "fold_id",
        "threshold",
        "label_role",
        "prediction_source",
        "stage",
    }
)


class MetricErrorCode(str, Enum):
    """Structured error taxonomy for Phase 7 validation, metrics, and CV aggregation."""

    INVALID_TARGET_LABELS = "INVALID_TARGET_LABELS"
    INVALID_PREDICTED_LABELS = "INVALID_PREDICTED_LABELS"
    INVALID_CLASS_LABELS = "INVALID_CLASS_LABELS"
    INVALID_PROBABILITY_DIMENSIONS = "INVALID_PROBABILITY_DIMENSIONS"
    INVALID_PROBABILITY_VALUES = "INVALID_PROBABILITY_VALUES"
    MISSING_POSITIVE_CLASS_IDENTITY = "MISSING_POSITIVE_CLASS_IDENTITY"
    SAMPLE_COUNT_MISMATCH = "SAMPLE_COUNT_MISMATCH"
    INVALID_THRESHOLD_CONFIGURATION = "INVALID_THRESHOLD_CONFIGURATION"
    UNSUPPORTED_METRIC_IDENTIFIER = "UNSUPPORTED_METRIC_IDENTIFIER"
    MISSING_REQUIRED_METRIC = "MISSING_REQUIRED_METRIC"
    INVALID_FOLD_IDENTIFIER = "INVALID_FOLD_IDENTIFIER"
    DUPLICATE_FOLD_RESULT = "DUPLICATE_FOLD_RESULT"
    INCOMPLETE_FOLD_COLLECTION = "INCOMPLETE_FOLD_COLLECTION"
    INVALID_OOF_COVERAGE = "INVALID_OOF_COVERAGE"
    INCONSISTENT_SPLIT_IDENTITY = "INCONSISTENT_SPLIT_IDENTITY"
    INVALID_AGGREGATION_INPUT = "INVALID_AGGREGATION_INPUT"


def sanitize_metric_error_context(context: Mapping[str, Any] | None) -> dict[str, Any]:
    """Allowlist safe metadata in validation errors; never leak raw patient IDs, targets, or secrets."""
    if not isinstance(context, Mapping) or not context:
        return {}
    out: dict[str, Any] = {}
    for k, v in context.items():
        ks = str(k)
        if ks not in _SAFE_ERROR_KEYS:
            continue
        if isinstance(v, (bool, int)):
            out[ks] = v
        elif isinstance(v, float) and math.isfinite(v):
            out[ks] = v
        elif isinstance(v, str):
            cleaned = "".join(ch if (32 <= ord(ch) < 127) else "?" for ch in v)[:96]
            out[ks] = cleaned
    return out


class MetricValidationError(Exception):
    """Fail-closed sanitized exception raised for invalid metric inputs or CV aggregation state."""

    stage: str = "evaluation"

    def __init__(
        self,
        code: MetricErrorCode,
        message: str,
        *,
        safe_context: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.safe_context = sanitize_metric_error_context(safe_context)
        super().__init__(f"[{code.value}] {message}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code.value,
            "stage": self.stage,
            "message": str(self),
            "safe_context": dict(self.safe_context),
        }


def _to_1d_sequence_elements(values: Any, *, err_code: MetricErrorCode, role: str) -> list[Any]:
    """Convert iterable/array to 1D raw Python object list AFTER verifying strictly 1D structure."""
    if values is None or isinstance(values, (str, bytes, Mapping)):
        raise MetricValidationError(
            err_code,
            f"{role} must be a 1-dimensional non-empty binary sequence or array.",
            safe_context={"label_role": role},
        )
    if isinstance(values, (list, tuple)):
        if len(values) == 0:
            raise MetricValidationError(
                err_code,
                f"{role} cannot be empty.",
                safe_context={"label_role": role, "observed_count": 0},
            )
        for item in values:
            if isinstance(item, (list, tuple, set, Mapping)) or hasattr(item, "__len__") and not isinstance(item, (str, bytes)):
                raise MetricValidationError(
                    err_code,
                    f"{role} must be strictly 1-dimensional without nested arrays.",
                    safe_context={"label_role": role},
                )
        return list(values)

    try:
        arr = np.asarray(values, dtype=object)
    except Exception:
        raise MetricValidationError(
            err_code,
            f"{role} could not be interpreted as a 1-dimensional array.",
            safe_context={"label_role": role},
        ) from None

    if arr.ndim != 1:
        raise MetricValidationError(
            err_code,
            f"{role} must be 1-dimensional (observed ndim={arr.ndim}).",
            safe_context={"label_role": role, "expected_ndim": 1, "observed_ndim": int(arr.ndim)},
        )
    if arr.shape[0] == 0:
        raise MetricValidationError(
            err_code,
            f"{role} cannot be empty.",
            safe_context={"label_role": role, "observed_count": 0},
        )

    # Also check original dtype if numpy/pandas container so bool/float dtypes cannot masquerade
    if hasattr(values, "dtype"):
        kind = getattr(values.dtype, "kind", "")
        disallowed = {"b", "U", "S", "c", "m", "M"} if role == "y_prob_positive" else {"b", "f", "U", "S", "c", "m", "M"}
        if kind in disallowed:
            raise MetricValidationError(
                err_code,
                f"{role} has prohibited dtype kind {kind!r}.",
                safe_context={"label_role": role},
            )

    raw_list = arr.tolist()
    for item in raw_list:
        if isinstance(item, (list, tuple, set, Mapping)) or (hasattr(item, "ndim") and getattr(item, "ndim", 0) > 0):
            raise MetricValidationError(
                err_code,
                f"{role} contains unsupported nested sequence or array elements.",
                safe_context={"label_role": role},
            )
    return raw_list


def validate_binary_labels(
    values: Any,
    *,
    label_role: str,
    expected_sample_count: int | None = None,
) -> np.ndarray:
    """Validate strictly 1D binary integer labels {0, 1} before any coercion (P6-OBS-02, P6-OBS-03)."""
    err_map = {
        "y_true": MetricErrorCode.INVALID_TARGET_LABELS,
        "y_pred": MetricErrorCode.INVALID_PREDICTED_LABELS,
        "classes": MetricErrorCode.INVALID_CLASS_LABELS,
    }
    err_code = err_map.get(label_role, MetricErrorCode.INVALID_TARGET_LABELS)

    raw_items = _to_1d_sequence_elements(values, err_code=err_code, role=label_role)
    if expected_sample_count is not None and len(raw_items) != expected_sample_count:
        raise MetricValidationError(
            MetricErrorCode.SAMPLE_COUNT_MISMATCH,
            f"{label_role} length {len(raw_items)} does not match expected sample count {expected_sample_count}.",
            safe_context={
                "label_role": label_role,
                "expected_count": int(expected_sample_count),
                "observed_count": len(raw_items),
            },
        )

    cleaned: list[int] = []
    for item in raw_items:
        if isinstance(item, (bool, np.bool_)):
            raise MetricValidationError(
                err_code,
                f"Boolean values are prohibited in strict integer binary {label_role}.",
                safe_context={"label_role": label_role},
            )
        if not isinstance(item, (int, np.integer)):
            raise MetricValidationError(
                err_code,
                f"Invalid element type {type(item).__name__!r} in {label_role}; strict binary integers {{0, 1}} required.",
                safe_context={"label_role": label_role},
            )
        ival = int(item)
        if ival not in {0, 1}:
            raise MetricValidationError(
                err_code,
                f"Invalid label value outside {{0, 1}} detected in {label_role}.",
                safe_context={"label_role": label_role},
            )
        cleaned.append(ival)

    out = np.asarray(cleaned, dtype=np.int64)
    out.setflags(write=False)
    return out


def validate_binary_target_labels(y_true: Any, *, expected_sample_count: int | None = None) -> np.ndarray:
    """Validate strict binary integer target array `y_true` in {0, 1}."""
    return validate_binary_labels(y_true, label_role="y_true", expected_sample_count=expected_sample_count)


def validate_binary_predicted_labels(y_pred: Any, *, expected_sample_count: int | None = None) -> np.ndarray:
    """Validate strict binary integer predicted labels `y_pred` in {0, 1} (P6-OBS-03)."""
    return validate_binary_labels(y_pred, label_role="y_pred", expected_sample_count=expected_sample_count)


def validate_binary_class_labels(classes: Any) -> tuple[int, int]:
    """Validate original estimator class labels prior to conversion (P6-OBS-02)."""
    if classes is None:
        raise MetricValidationError(
            MetricErrorCode.MISSING_POSITIVE_CLASS_IDENTITY,
            "Binary class labels cannot be None when resolving positive-class probability column.",
            safe_context={"label_role": "classes"},
        )
    arr = validate_binary_labels(classes, label_role="classes")
    if len(arr) != 2:
        raise MetricValidationError(
            MetricErrorCode.INVALID_CLASS_LABELS,
            f"Expected exactly 2 distinct binary classes, got {len(arr)}.",
            safe_context={"label_role": "classes", "expected_count": 2, "observed_count": int(len(arr))},
        )
    c0, c1 = int(arr[0]), int(arr[1])
    if c0 == c1 or {c0, c1} != {0, 1}:
        raise MetricValidationError(
            MetricErrorCode.INVALID_CLASS_LABELS,
            f"Expected distinct binary class ordering [0, 1] or [1, 0], got {[c0, c1]!r}.",
            safe_context={"label_role": "classes"},
        )
    return c0, c1


def _validate_numeric_scalar_float(item: Any, *, err_code: MetricErrorCode, role: str) -> float:
    if isinstance(item, (bool, np.bool_)):
        raise MetricValidationError(
            err_code,
            f"Boolean values are prohibited in {role}.",
            safe_context={"label_role": role},
        )
    if not isinstance(item, (int, float, np.integer, np.floating)):
        raise MetricValidationError(
            err_code,
            f"Non-numeric element type {type(item).__name__!r} detected in {role}.",
            safe_context={"label_role": role},
        )
    fval = float(item)
    if not math.isfinite(fval):
        raise MetricValidationError(
            err_code,
            f"Non-finite (NaN or Inf) value detected in {role}.",
            safe_context={"label_role": role},
        )
    return fval


def extract_positive_class_probabilities(
    y_proba: Any,
    *,
    classes: Any,
    expected_sample_count: int | None = None,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> np.ndarray:
    """Validate 2-column probability matrix and extract positive-class (1) probabilities using `classes`."""
    c0, c1 = validate_binary_class_labels(classes)
    pos_col = 0 if c0 == 1 else 1
    tol = validate_probability_row_sum_tolerance(row_sum_tolerance)

    if y_proba is None or isinstance(y_proba, (str, bytes, Mapping)):
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
            "y_proba must be a 2-dimensional (N, 2) probability matrix.",
        )

    if hasattr(y_proba, "dtype") and getattr(y_proba.dtype, "kind", "") in {"b", "U", "S", "c", "m", "M"}:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_VALUES,
            f"y_proba has unsupported dtype kind {y_proba.dtype.kind!r}.",
        )

    try:
        arr_obj = np.asarray(y_proba, dtype=object)
    except Exception:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
            "y_proba could not be converted into a uniform 2-dimensional matrix.",
        ) from None

    if arr_obj.ndim != 2 or arr_obj.shape[0] == 0 or arr_obj.shape[1] != 2:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
            f"y_proba must have non-empty shape (N, 2); observed shape {arr_obj.shape!r}.",
            safe_context={"expected_ndim": 2, "observed_ndim": int(arr_obj.ndim)},
        )

    n_rows = int(arr_obj.shape[0])
    if expected_sample_count is not None and n_rows != expected_sample_count:
        raise MetricValidationError(
            MetricErrorCode.SAMPLE_COUNT_MISMATCH,
            f"y_proba row count {n_rows} does not match expected {expected_sample_count}.",
            safe_context={"expected_count": int(expected_sample_count), "observed_count": n_rows},
        )

    mat = np.empty((n_rows, 2), dtype=np.float64)
    for i in range(n_rows):
        for j in range(2):
            fval = _validate_numeric_scalar_float(
                arr_obj[i, j], err_code=MetricErrorCode.INVALID_PROBABILITY_VALUES, role="y_proba"
            )
            if fval < 0.0 or fval > 1.0:
                raise MetricValidationError(
                    MetricErrorCode.INVALID_PROBABILITY_VALUES,
                    "Probability value outside [0.0, 1.0] detected in y_proba (clipping prohibited).",
                )
            mat[i, j] = fval

    row_sums = np.sum(mat, axis=1)
    if not np.allclose(row_sums, 1.0, atol=tol, rtol=0.0):
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_VALUES,
            "y_proba row sums deviate from 1.0 beyond allowed numerical tolerance.",
        )

    pos_vec = np.array(mat[:, pos_col], dtype=np.float64, copy=True)
    pos_vec.setflags(write=False)
    return pos_vec


def validate_positive_class_probability_vector(
    y_prob_positive: Any,
    *,
    expected_sample_count: int | None = None,
) -> np.ndarray:
    """Explicit interface validating a 1D positive-class probability vector P(y=1 | x) in [0, 1]."""
    raw_items = _to_1d_sequence_elements(
        y_prob_positive,
        err_code=MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
        role="y_prob_positive",
    )
    n_rows = len(raw_items)
    if expected_sample_count is not None and n_rows != expected_sample_count:
        raise MetricValidationError(
            MetricErrorCode.SAMPLE_COUNT_MISMATCH,
            f"y_prob_positive length {n_rows} mismatches expected {expected_sample_count}.",
            safe_context={"expected_count": int(expected_sample_count), "observed_count": n_rows},
        )

    cleaned = np.empty(n_rows, dtype=np.float64)
    for i, item in enumerate(raw_items):
        fval = _validate_numeric_scalar_float(
            item,
            err_code=MetricErrorCode.INVALID_PROBABILITY_VALUES,
            role="y_prob_positive",
        )
        if fval < 0.0 or fval > 1.0:
            raise MetricValidationError(
                MetricErrorCode.INVALID_PROBABILITY_VALUES,
                "Positive-class probability outside [0.0, 1.0] (unbounded decision scores or negative probabilities rejected).",
            )
        cleaned[i] = fval
    cleaned.setflags(write=False)
    return cleaned


def validate_approved_decision_threshold(decision_threshold: float) -> float:
    """Enforce exact provisional development threshold policy (fixed 0.5, no tuning)."""
    if isinstance(decision_threshold, (bool, np.bool_)) or not isinstance(decision_threshold, (int, float, np.integer, np.floating)):
        raise MetricValidationError(
            MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
            "decision_threshold must be finite float 0.5 (threshold optimization prohibited).",
        )
    fval = float(decision_threshold)
    if not math.isfinite(fval) or fval != APPROVED_DECISION_THRESHOLD:
        raise MetricValidationError(
            MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION,
            f"Provisional policy fixes decision_threshold={APPROVED_DECISION_THRESHOLD}; got {decision_threshold!r}.",
        )
    return fval


def derive_binary_predictions_from_probabilities(
    y_prob_positive: Any,
    *,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
) -> np.ndarray:
    """Derive binary {0, 1} predictions using approved rule p >= 0.5."""
    thresh = validate_approved_decision_threshold(decision_threshold)
    vec = validate_positive_class_probability_vector(y_prob_positive)
    preds = (vec >= thresh).astype(np.int64)
    preds.setflags(write=False)
    return preds


@dataclass(frozen=True)
class ValidatedMetricInputs:
    """Immutable validated arrays ready for deterministic binary metric evaluation."""

    y_true: np.ndarray
    y_pred: np.ndarray
    y_prob_positive: np.ndarray
    sample_count: int
    positive_count: int
    negative_count: int
    decision_threshold: float
    threshold_rule: str
    prediction_source: str
    classes_validated: tuple[int, int] | None


def validate_metric_inputs(
    *,
    y_true: Any,
    y_pred: Any = None,
    y_proba: Any = None,
    classes: Any = None,
    y_prob_positive: Any = None,
    expected_sample_count: int | None = None,
    decision_threshold: float = APPROVED_DECISION_THRESHOLD,
    derive_predictions_from_probabilities: bool = False,
    row_sum_tolerance: float = DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
) -> ValidatedMetricInputs:
    """Validate target, predicted labels, and positive-class probabilities cleanly."""
    thresh = validate_approved_decision_threshold(decision_threshold)
    tol = validate_probability_row_sum_tolerance(row_sum_tolerance)
    y_t = validate_binary_target_labels(y_true, expected_sample_count=expected_sample_count)
    n = int(len(y_t))

    if y_proba is not None and y_prob_positive is not None:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
            "Pass either 2D (y_proba, classes) or 1D y_prob_positive, not both simultaneously.",
        )

    validated_classes: tuple[int, int] | None = None
    if y_proba is not None:
        validated_classes = validate_binary_class_labels(classes)
        prob_pos = extract_positive_class_probabilities(
            y_proba,
            classes=validated_classes,
            expected_sample_count=n,
            row_sum_tolerance=tol,
        )
    elif y_prob_positive is not None:
        prob_pos = validate_positive_class_probability_vector(
            y_prob_positive,
            expected_sample_count=n,
        )
    else:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PROBABILITY_DIMENSIONS,
            "Probability input required: provide (y_proba, classes) or explicit y_prob_positive.",
        )

    if y_pred is not None:
        if derive_predictions_from_probabilities:
            raise MetricValidationError(
                MetricErrorCode.INVALID_PREDICTED_LABELS,
                "Ambiguous prediction mode: do not pass y_pred while requesting threshold derivation.",
            )
        y_p = validate_binary_predicted_labels(y_pred, expected_sample_count=n)
        pred_source = "estimator_predicted_labels"
    elif derive_predictions_from_probabilities:
        y_p = derive_binary_predictions_from_probabilities(prob_pos, decision_threshold=thresh)
        pred_source = "derived_from_threshold_gte_0.5"
    else:
        raise MetricValidationError(
            MetricErrorCode.INVALID_PREDICTED_LABELS,
            "y_pred is required unless derive_predictions_from_probabilities=True is explicitly specified.",
        )

    pos_cnt = int(np.sum(y_t == 1))
    neg_cnt = int(n - pos_cnt)

    return ValidatedMetricInputs(
        y_true=y_t,
        y_pred=y_p,
        y_prob_positive=prob_pos,
        sample_count=n,
        positive_count=pos_cnt,
        negative_count=neg_cnt,
        decision_threshold=thresh,
        threshold_rule=APPROVED_THRESHOLD_RULE,
        prediction_source=pred_source,
        classes_validated=validated_classes,
    )
