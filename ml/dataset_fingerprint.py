"""Canonical dataset fingerprint protocol (`m1-dataset-fingerprint-v1`).

Specification summary:
- Produces a deterministic SHA-256 hex digest over semantic dataset identity,
  ordered predictor & type metadata, and canonically ordered records.
- Uses explicit type tags and 4-byte big-endian length-prefixed binary framing:
  - b'S': UTF-8 string (`uint32` length + bytes)
  - b'I': signed 64-bit integer (`>q`)
  - b'B': binary indicator `{0, 1}` (1 byte `0x00` or `0x01`)
  - b'F': finite IEEE-754 binary64 (`>d`), with `-0.0` normalized to `+0.0`
  - b'N': explicitly approved missing value (0 payload bytes)
- Records are sorted canonically by unique `landmark_id` (UTF-8 / codepoint order).
- Raw CSV file SHA-256 is intentionally excluded so canonical identity is
  preserved across equivalent row permutations while raw source identity remains
  tracked separately.
"""

from __future__ import annotations

import hashlib
import math
import struct
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from ml.config import (
    EXPECTED_FEATURE_BUNDLE,
    PRIMARY_TARGET_COLUMN,
    VERIFIED_V2_ELIGIBLE_PREDICTORS,
)
from ml.data_errors import DataErrorCode, DataPipelineError, safe_schema_column_label

if TYPE_CHECKING:
    from ml.data_context import DatasetContext

DATASET_FINGERPRINT_PROTOCOL_VERSION = "m1-dataset-fingerprint-v1"
ROW_ORDERING_POLICY = "canonical_landmark_id_asc"
TARGET_SCHEMA_IDENTITY = f"{PRIMARY_TARGET_COLUMN}:binary_classification:12m"

# Authoritative ordered feature list from data/schema/feature_schema.json (`predictor_columns`)
ORDERED_V2_PREDICTORS: tuple[str, ...] = VERIFIED_V2_ELIGIBLE_PREDICTORS

V2_PREDICTOR_SEMANTIC_TYPES: dict[str, str] = {
    col: (
        "S"
        if col == "sex"
        else (
            "B"
            if col in {"diabetes_history", "hypertension_history", "kidney_marker_abnormal"}
            else ("I" if col == "visit_count" else "F")
        )
    )
    for col in ORDERED_V2_PREDICTORS
}

NULLABLE_HISTORICAL_FLOAT_PREDICTORS: frozenset[str] = frozenset(
    {
        "egfr_change_12m",
        "egfr_change_6m",
        "egfr_slope_per_year",
        "egfr_std",
        "uacr_slope_per_year",
    }
)


_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_UINT32_MAX = 2**32 - 1


def _pack_bytes(payload: bytes) -> bytes:
    if len(payload) > _UINT32_MAX:
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Canonical string payload exceeds uint32 length limit.",
        )
    return struct.pack(">I", len(payload)) + payload


def encode_canonical_str(value: str) -> bytes:
    if not isinstance(value, str):
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Expected str for canonical string encoding.",
        )
    try:
        encoded = value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise DataPipelineError(
            DataErrorCode.DATA_ENCODING_INVALID,
            "String value cannot be encoded as strict UTF-8.",
        ) from None
    return b"S" + _pack_bytes(encoded)


def validate_strict_int64_scalar(
    value: Any,
    *,
    col_name: str,
    min_value: int = _INT64_MIN,
    max_value: int = _INT64_MAX,
    is_target: bool = False,
) -> int:
    """Validate strict integer scalar (no bool, float, or int64 overflow) before conversion."""
    err_code = DataErrorCode.DATA_TARGET_INVALID if is_target else DataErrorCode.DATA_TYPE_INVALID
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise DataPipelineError(
            err_code,
            "Expected strict integer scalar without boolean or floating coercion.",
            safe_context={"column": col_name},
        )
    try:
        ival = int(value)
    except (OverflowError, TypeError, ValueError):
        raise DataPipelineError(
            err_code,
            "Integer scalar conversion failed controlled bounds validation.",
            safe_context={"column": col_name},
        ) from None
    if ival < min_value or ival > max_value:
        raise DataPipelineError(
            err_code,
            "Integer scalar exceeds supported representable range.",
            safe_context={"column": col_name},
        )
    return ival


def validate_strict_float64_scalar(
    value: Any,
    *,
    col_name: str,
    allow_missing: bool,
) -> float:
    """Validate finite IEEE-754 binary64 scalar (catching bool, overflow, NaN, and bad types)."""
    if value is None:
        if not allow_missing:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Unexpected missing value in non-nullable numeric predictor.",
                safe_context={"column": col_name},
            )
        return float("nan")
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Expected numeric scalar without boolean or string coercion.",
            safe_context={"column": col_name},
        )
    try:
        fval = float(value)
    except (OverflowError, TypeError, ValueError):
        raise DataPipelineError(
            DataErrorCode.DATA_NONFINITE_VALUE,
            "Numeric scalar overflows representable IEEE-754 binary64 range.",
            safe_context={"column": col_name},
        ) from None
    if math.isnan(fval):
        if not allow_missing:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Unexpected missing value in non-nullable numeric predictor.",
                safe_context={"column": col_name},
            )
        return float("nan")
    if not math.isfinite(fval):
        raise DataPipelineError(
            DataErrorCode.DATA_NONFINITE_VALUE,
            "Non-finite floating-point value is prohibited.",
            safe_context={"column": col_name},
        )
    return fval


def encode_canonical_int(value: int, *, col_name: str = "<int>") -> bytes:
    ival = validate_strict_int64_scalar(value, col_name=col_name)
    return b"I" + struct.pack(">q", ival)


def encode_canonical_binary(value: int, *, col_name: str = "<binary>", is_target: bool = False) -> bytes:
    ival = validate_strict_int64_scalar(
        value,
        col_name=col_name,
        min_value=0,
        max_value=1,
        is_target=is_target,
    )
    return b"B" + (b"\x01" if ival == 1 else b"\x00")


def encode_canonical_float(value: float | None, *, allow_missing: bool, col_name: str = "<float>") -> bytes:
    fval = validate_strict_float64_scalar(value, col_name=col_name, allow_missing=allow_missing)
    if math.isnan(fval):
        return b"N"
    # Normalize -0.0 to +0.0 deterministically
    if fval == 0.0:
        fval = 0.0
    return b"F" + struct.pack(">d", fval)


def build_fingerprint_preimage_bytes(
    *,
    X: pd.DataFrame,
    y: pd.Series,
    groups: pd.Series,
    metadata: pd.DataFrame,
    dataset_version: str,
    feature_schema_version: str,
    target_schema_identity: str = TARGET_SCHEMA_IDENTITY,
    feature_bundle: str = EXPECTED_FEATURE_BUNDLE,
    ordered_predictors: tuple[str, ...] = ORDERED_V2_PREDICTORS,
    partition_identity: str = "train",
) -> bytes:
    """Construct the deterministic canonical binary preimage for validated data."""
    n = len(X)
    if n == 0:
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Cannot fingerprint an empty dataset.",
        )
    if not (len(y) == n and len(groups) == n and len(metadata) == n):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Row count mismatch among X, y, groups, and metadata.",
        )
    if not (
        X.index.equals(y.index)
        and X.index.equals(groups.index)
        and X.index.equals(metadata.index)
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Index misalignment among X, y, groups, and metadata.",
        )
    if tuple(X.columns) != tuple(ordered_predictors):
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "X column ordering does not match required ordered predictor inventory.",
        )

    for req_meta in ("landmark_id", "patient_id", "prediction_month", "split"):
        if req_meta not in metadata.columns:
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Metadata missing required column.",
                safe_context={"column": req_meta},
            )

    landmark_vals = metadata["landmark_id"].tolist()
    if len(set(landmark_vals)) != n:
        raise DataPipelineError(
            DataErrorCode.DATA_DUPLICATE_LANDMARK,
            "Duplicate landmark_id detected during canonical fingerprinting.",
        )

    # Canonical row ordering by unique landmark_id
    order = sorted(range(n), key=lambda i: str(landmark_vals[i]))

    parts: list[bytes] = [
        b"CKD_CANONICAL_DATASET_V1",
        encode_canonical_str(DATASET_FINGERPRINT_PROTOCOL_VERSION),
        encode_canonical_str(dataset_version),
        encode_canonical_str(feature_schema_version),
        encode_canonical_str(target_schema_identity),
        encode_canonical_str(feature_bundle),
        encode_canonical_str(partition_identity),
        encode_canonical_str(ROW_ORDERING_POLICY),
        encode_canonical_int(n),
        encode_canonical_int(len(ordered_predictors)),
    ]

    for col in ordered_predictors:
        sem_type = V2_PREDICTOR_SEMANTIC_TYPES.get(col)
        if sem_type is None:
            raise DataPipelineError(
                DataErrorCode.DATA_FEATURE_INVALID,
                "Unknown predictor in fingerprint semantic inventory.",
                safe_context={"column": safe_schema_column_label(col)},
            )
        parts.append(encode_canonical_str(col))
        parts.append(encode_canonical_str(sem_type))

    # Pre-extract column arrays for deterministic tight loop
    meta_landmarks = metadata["landmark_id"].tolist()
    meta_patients = metadata["patient_id"].tolist()
    meta_months = metadata["prediction_month"].tolist()
    meta_splits = metadata["split"].tolist()
    group_vals = groups.tolist()
    y_vals = y.tolist()
    col_arrays: list[tuple[str, str, bool, list[Any]]] = [
        (
            col,
            V2_PREDICTOR_SEMANTIC_TYPES[col],
            col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
            X[col].tolist(),
        )
        for col in ordered_predictors
    ]

    for idx in order:
        if str(group_vals[idx]) != str(meta_patients[idx]):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Group vector misaligned with metadata.patient_id.",
            )
        parts.append(encode_canonical_str(str(meta_landmarks[idx])))
        parts.append(encode_canonical_str(str(meta_patients[idx])))
        parts.append(encode_canonical_int(meta_months[idx], col_name="prediction_month"))
        parts.append(encode_canonical_str(str(meta_splits[idx])))
        parts.append(encode_canonical_binary(y_vals[idx], col_name=PRIMARY_TARGET_COLUMN, is_target=True))

        for col_name, sem_type, allow_null, arr in col_arrays:
            val = arr[idx]
            if sem_type == "S":
                parts.append(encode_canonical_str(val))
            elif sem_type == "B":
                parts.append(encode_canonical_binary(val, col_name=col_name))
            elif sem_type == "I":
                parts.append(encode_canonical_int(val, col_name=col_name))
            else:
                parts.append(encode_canonical_float(val, allow_missing=allow_null, col_name=col_name))

    return b"".join(parts)


def compute_canonical_digest_from_frames(
    *,
    X: pd.DataFrame,
    y: pd.Series,
    groups: pd.Series,
    metadata: pd.DataFrame,
    dataset_version: str,
    feature_schema_version: str,
    target_schema_identity: str = TARGET_SCHEMA_IDENTITY,
    feature_bundle: str = EXPECTED_FEATURE_BUNDLE,
    ordered_predictors: tuple[str, ...] = ORDERED_V2_PREDICTORS,
    partition_identity: str = "train",
) -> str:
    """Compute SHA-256 canonical fingerprint directly from validated frames."""
    preimage = build_fingerprint_preimage_bytes(
        X=X,
        y=y,
        groups=groups,
        metadata=metadata,
        dataset_version=dataset_version,
        feature_schema_version=feature_schema_version,
        target_schema_identity=target_schema_identity,
        feature_bundle=feature_bundle,
        ordered_predictors=ordered_predictors,
        partition_identity=partition_identity,
    )
    return hashlib.sha256(preimage).hexdigest()


def compute_dataset_fingerprint(dataset_context: DatasetContext) -> str:
    """Compute and verify the deterministic SHA-256 canonical fingerprint for a DatasetContext."""
    dataset_context.verify_integrity()
    return compute_canonical_digest_from_frames(
        X=dataset_context.X,
        y=dataset_context.y,
        groups=dataset_context.groups,
        metadata=dataset_context.metadata,
        dataset_version=dataset_context.dataset_version,
        feature_schema_version=dataset_context.feature_schema_version,
        target_schema_identity=dataset_context.target_schema_identity,
        feature_bundle=dataset_context.feature_bundle,
        ordered_predictors=dataset_context.ordered_feature_names,
        partition_identity=dataset_context.partition_identity,
    )
