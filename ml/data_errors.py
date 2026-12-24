"""Local Phase 4 error taxonomy and strictly sanitized error handling.

Security policy (M1-P4-006):
- Public errors and serialized diagnostics contain ONLY controlled error codes,
  static templates, allowlisted V2 schema identifiers, logical stages, and
  aggregate counts.
- Untrusted cell values, raw patient/landmark identifiers, raw untrusted column
  names, arbitrary paths, credentials, environment variables, control characters,
  and raw chained exception tracebacks are never emitted in public messages or
  `safe_context`.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from ml.config import (
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_ELIGIBLE_PREDICTORS,
)

_ALLOWLISTED_V2_COLUMNS: frozenset[str] = frozenset(
    set(METADATA_EXCLUSIONS)
    | set(TARGET_EXCLUSIONS)
    | set(VERIFIED_V2_ELIGIBLE_PREDICTORS)
    | {PRIMARY_TARGET_COLUMN}
)

_ALLOWLISTED_SCHEMA_FILES: frozenset[str] = frozenset(
    {"feature_schema.json", "feature_dictionary.csv", "target_schema.json"}
)

_ALLOWED_SAFE_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "column",
        "schema_file",
        "stage",
        "violation_count",
        "expected_count",
        "observed_count",
        "observed_rows",
        "observed_patients",
        "observed_pos",
        "observed_neg",
        "duplicate_row_count",
        "duplicate_landmark_count",
        "duplicate_patient_month_count",
        "duplicate_column_count",
        "unexpected_column_count",
        "missing_column_count",
        "incomplete_patient_count",
        "missing_count",
        "prediction_month",
        "isolation_state",
        "isolation_mechanism",
        "prohibited_siblings_count",
        "max_source_bytes",
        "actual_byte_size",
        "max_token_length",
        "access_mode",
        "source_category",
        "error_type",
        "expected_sha256",
        "actual_sha256",
    }
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class DataErrorCode(str, Enum):
    """Structured error categories for Phase 4 data access, parsing, validation, and fingerprinting."""

    DATA_ACCESS_DENIED = "DATA_ACCESS_DENIED"
    DATA_ACCESS_CONTEXT_INVALID = "DATA_ACCESS_CONTEXT_INVALID"
    DATA_SOURCE_NOT_ALLOWED = "DATA_SOURCE_NOT_ALLOWED"
    DATA_SOURCE_NOT_FOUND = "DATA_SOURCE_NOT_FOUND"
    DATA_SOURCE_IDENTITY_MISMATCH = "DATA_SOURCE_IDENTITY_MISMATCH"
    DATA_SOURCE_CHANGED = "DATA_SOURCE_CHANGED"
    DATA_SOURCE_TOO_LARGE = "DATA_SOURCE_TOO_LARGE"
    DATA_ENCODING_INVALID = "DATA_ENCODING_INVALID"
    DATA_CSV_INVALID = "DATA_CSV_INVALID"
    DATA_DUPLICATE_COLUMNS = "DATA_DUPLICATE_COLUMNS"
    DATA_SCHEMA_MISMATCH = "DATA_SCHEMA_MISMATCH"
    DATA_FEATURE_INVALID = "DATA_FEATURE_INVALID"
    DATA_TARGET_INVALID = "DATA_TARGET_INVALID"
    DATA_TYPE_INVALID = "DATA_TYPE_INVALID"
    DATA_NONFINITE_VALUE = "DATA_NONFINITE_VALUE"
    DATA_MISSINGNESS_INVALID = "DATA_MISSINGNESS_INVALID"
    DATA_DUPLICATE_LANDMARK = "DATA_DUPLICATE_LANDMARK"
    DATA_PATIENT_GROUP_INVALID = "DATA_PATIENT_GROUP_INVALID"
    DATA_PARTITION_INVALID = "DATA_PARTITION_INVALID"
    DATA_LEAKAGE_DETECTED = "DATA_LEAKAGE_DETECTED"
    DATA_CONTEXT_INVALID = "DATA_CONTEXT_INVALID"
    DATA_FINGERPRINT_ERROR = "DATA_FINGERPRINT_ERROR"


def safe_schema_column_label(col_name: str) -> str:
    """Return `col_name` only if it is an allowlisted V2 schema column; otherwise static placeholder."""
    if isinstance(col_name, str) and col_name in _ALLOWLISTED_V2_COLUMNS:
        return col_name
    return "<UNTRUSTED_COLUMN>"


def _sanitize_static_text(value: str, *, max_len: int = 96) -> str:
    cleaned = _CONTROL_CHAR_RE.sub("?", value)
    if len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned


def sanitize_data_error_context(context: dict[str, Any] | None) -> dict[str, Any]:
    """Allowlist and sanitize structured error metadata; drop raw values, IDs, paths, and secrets."""
    if not isinstance(context, dict) or not context:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in context.items():
        if not isinstance(key, str) or key not in _ALLOWED_SAFE_CONTEXT_KEYS:
            continue
        if key == "column":
            sanitized[key] = safe_schema_column_label(str(value))
        elif key == "schema_file":
            sanitized[key] = value if (isinstance(value, str) and value in _ALLOWLISTED_SCHEMA_FILES) else "<UNKNOWN_SCHEMA_FILE>"
        elif key in {"expected_sha256", "actual_sha256"}:
            sanitized[key] = value if (isinstance(value, str) and _SHA256_RE.fullmatch(value)) else "<REDACTED_DIGEST>"
        elif isinstance(value, bool) or isinstance(value, int):
            sanitized[key] = value
        elif isinstance(value, str):
            sanitized[key] = _sanitize_static_text(value)
    return sanitized


class DataPipelineError(Exception):
    """Fail-closed, sanitized error raised by Phase 4 ingestion and validation."""

    def __init__(
        self,
        code: DataErrorCode,
        message: str,
        *,
        safe_context: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.safe_context = sanitize_data_error_context(safe_context)
        clean_msg = _sanitize_static_text(str(message), max_len=300)
        super().__init__(f"[{code.value}] {clean_msg}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize error safely without chained tracebacks or untrusted payloads."""
        return {
            "error_code": self.code.value,
            "message": str(self),
            "safe_context": dict(self.safe_context),
        }
