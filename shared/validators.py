
"""Reusable validation primitives for shared contracts.

These functions validate contract values and lexical paths.
They do not establish filesystem containment or artifact integrity.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math
import re
from types import MappingProxyType
from typing import Any, Mapping

from shared.constants import (
    ARTIFACT_FILENAMES,
    MAX_GENERAL_ATTEMPT,
    MAX_IDENTIFIER_LENGTH,
    MIN_IDENTIFIER_LENGTH,
    PROTECTED_HYPERPARAMETERS,
    WINDOWS_RESERVED_NAMES,
)


_IDENTIFIER_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*"
)

_MLFLOW_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_GIT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")


def validate_identifier(value: Any) -> str:
    """Validate a portable campaign, run or experiment ID."""

    if type(value) is not str:
        raise ValueError("Identifier must be a string")

    if not (
        MIN_IDENTIFIER_LENGTH
        <= len(value)
        <= MAX_IDENTIFIER_LENGTH
    ):
        raise ValueError("Invalid identifier length")

    if _IDENTIFIER_PATTERN.fullmatch(value) is None:
        raise ValueError("Identifier contains unsafe characters")

    if ".." in value or value.endswith("."):
        raise ValueError("Unsafe identifier period")

    if value.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        raise ValueError("Reserved Windows identifier")

    return value


def validate_sha256(value: Any) -> str:
    """Require an exact lowercase hexadecimal SHA-256 string."""

    if type(value) is not str:
        raise ValueError("SHA-256 must be a string")

    if _SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid SHA-256 checksum")

    return value


def validate_strict_int(
    value: Any,
    *,
    minimum: int,
    maximum: int | None = None,
) -> int:
    """Validate an integer without coercion or boolean acceptance."""

    if type(value) is not int:
        raise ValueError("Expected a strict integer")

    if value < minimum:
        raise ValueError("Integer below minimum")

    if maximum is not None and value > maximum:
        raise ValueError("Integer above maximum")

    return value


def validate_finite_number(
    value: Any,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    """Validate a finite numeric value without string coercion."""

    if type(value) not in (int, float):
        raise ValueError("Expected a numeric value")

    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Invalid numeric value") from exc

    if not math.isfinite(result):
        raise ValueError("Numeric value must be finite")

    if minimum is not None and result < minimum:
        raise ValueError("Numeric value below minimum")

    if maximum is not None and result > maximum:
        raise ValueError("Numeric value above maximum")

    return result


def validate_attempt(
    value: Any,
    *,
    maximum: int = MAX_GENERAL_ATTEMPT,
) -> int:
    """Validate a bounded positive execution attempt number."""

    validate_strict_int(maximum, minimum=1, maximum=MAX_GENERAL_ATTEMPT)
    return validate_strict_int(value, minimum=1, maximum=maximum)


def build_artifact_uri(
    *,
    campaign_id: str,
    experiment_id: str,
    attempt: int,
    filename: str,
) -> str:
    """Build a canonical artifact-root-relative URI."""

    campaign_id = validate_identifier(campaign_id)
    experiment_id = validate_identifier(experiment_id)
    attempt = validate_attempt(attempt)

    if type(filename) is not str:
        raise ValueError("Artifact filename must be a string")

    if filename not in ARTIFACT_FILENAMES:
        raise ValueError("Unsupported artifact filename")

    return (
        f"{campaign_id}/{experiment_id}/"
        f"attempt_{attempt:03d}/{filename}"
    )


def validate_artifact_uri(
    value: Any,
    *,
    campaign_id: str,
    experiment_id: str,
    attempt: int,
    filename: str,
) -> str:
    """Require exact agreement with the canonical artifact URI."""

    if type(value) is not str:
        raise ValueError("Artifact URI must be a string")

    expected = build_artifact_uri(
        campaign_id=campaign_id,
        experiment_id=experiment_id,
        attempt=attempt,
        filename=filename,
    )

    if value != expected:
        raise ValueError("Artifact URI identity mismatch")

    return value


def validate_requested_hyperparameters(
    value: Any,
) -> dict[str, Any]:
    """Reject protected settings and copy a scalar parameter map.

    Model-specific domains are validated separately.
    """

    if type(value) is MappingProxyType:
        source: Mapping[str, Any] = dict(value)
    elif type(value) is dict:
        source = value
    else:
        raise ValueError("Hyperparameters must be a dictionary")

    result: dict[str, Any] = {}

    for key, parameter in source.items():
        if type(key) is not str or not key:
            raise ValueError("Invalid hyperparameter name")

        if key in PROTECTED_HYPERPARAMETERS:
            raise ValueError("Runtime-controlled parameter rejected")

        if parameter is not None and type(parameter) not in (
            str,
            bool,
            int,
            float,
        ):
            raise ValueError("Hyperparameter must be a scalar")

        if type(parameter) is float and not math.isfinite(parameter):
            raise ValueError("Non-finite hyperparameter")

        result[key] = parameter

    return result


def validate_mlflow_run_id(value: Any) -> str:
    """Validate an MLflow run identifier without normalization."""

    if type(value) is not str:
        raise ValueError("MLflow run ID must be a string")

    if _MLFLOW_RUN_ID_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid MLflow run ID")

    return value


def validate_git_commit(value: Any) -> str:
    """Validate a lowercase 7-40 character hexadecimal Git commit hash."""

    if type(value) is not str:
        raise ValueError("Git commit must be a string")

    if _GIT_COMMIT_PATTERN.fullmatch(value) is None:
        raise ValueError("Invalid Git commit SHA")

    return value


def validate_protocol_version(
    value: Any,
    *,
    field_name: str,
    supported_versions: tuple[str, ...],
) -> str:
    """Validate that a protocol or schema version is an exact supported string."""

    if type(value) is not str:
        raise ValueError(f"{field_name} must be a string")

    if value not in supported_versions:
        raise ValueError(
            f"Unsupported {field_name} {value!r}; "
            f"supported: {supported_versions}"
        )

    return value


def validate_utc_datetime(value: Any) -> datetime:
    """Require a timezone-aware UTC datetime."""

    if not isinstance(value, datetime):
        raise ValueError("Timestamp must be a datetime")

    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("Timestamp must be timezone-aware UTC (+00:00)")

    return value


def strict_scalar_equal(left: Any, right: Any) -> bool:
    """Compare two scalar hyperparameter values with strict type equality."""

    return type(left) is type(right) and left == right


def strict_mapping_equal(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
) -> bool:
    """Compare two parameter mappings using type-aware scalar equality."""

    if set(left.keys()) != set(right.keys()):
        return False

    return all(strict_scalar_equal(left[k], right[k]) for k in left)
