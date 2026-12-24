"""Field-specific allowlist sanitization and safe synthetic disclosure utility (M3-A17.1).

Replaces generic recursive checks with strict per-field disclosure schemas,
exact numeric domains, explicit enumeration allowlists, nested sub-object schemas,
bounded identifiers, and controlled exception sanitization. Pattern filtering
remains strictly as defense in depth.

Notice: Field names must later be reconciled against Shared V5 / SB-02 before production integration.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from judge_foundation.errors import (
    FoundationError,
    FoundationErrorCode,
    FoundationPrivacyError,
)


MAX_OBSERVATION_COUNT = 10_000_000
MAX_RULE_DISPOSITIONS = 32
MAX_IDENTIFIER_LENGTH = 64
MAX_RULE_COUNT_META = 64

IDENTIFIER_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
RULE_DISPOSITION_RE = re.compile(
    r"\A[A-Za-z0-9_-]{1,64}:(SYNTHETIC_PASS|SYNTHETIC_FAIL|SYNTHETIC_INCONCLUSIVE|SYNTHETIC_NOT_APPLICABLE)\Z"
)

ALLOWED_NOTICES: frozenset[str] = frozenset({"SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY"})
ALLOWED_OUTCOMES: frozenset[str] = frozenset(
    {"SYNTHETIC_PASS", "SYNTHETIC_FAIL", "SYNTHETIC_INCONCLUSIVE", "SYNTHETIC_NOT_APPLICABLE"}
)
ALLOWED_LEDGER_STATES: frozenset[str] = frozenset(
    {"RESERVED", "RUNNING", "COMPLETED", "FAILED", "INTERRUPTED", "RECONCILIATION_REQUIRED"}
)
ALLOWED_ERROR_CODES: frozenset[str] = frozenset(e.value for e in FoundationErrorCode)

DISALLOWED_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_drive_path", re.compile(r"(?i)[A-Za-z]:\\")),
    ("unc_path", re.compile(r"\\\\[^\\]+\\")),
    ("posix_users_or_home", re.compile(r"(^|/)(Users|home)/")),
    ("fake_secret_token", re.compile(r"(?i)(SYNTHETIC_SECRET|FAKE_TOKEN|AKIA[0-9A-Z]{16}|ghp_|Bearer\s+|password=|api_key=)")),
    ("file_uri", re.compile(r"file:///")),
)

SAFE_ERROR_DESCRIPTIONS: dict[FoundationErrorCode, str] = {
    FoundationErrorCode.JF_INVALID_INPUT: "Invalid synthetic input",
    FoundationErrorCode.JF_UNDEFINED_METRIC: "Undefined synthetic metric",
    FoundationErrorCode.JF_METRIC_MISMATCH: "Synthetic metric consistency mismatch",
    FoundationErrorCode.JF_UNSUPPORTED_CONFIGURATION: "Unsupported synthetic configuration",
    FoundationErrorCode.JF_INTEGRITY_FAILURE: "Synthetic artifact integrity check failed",
    FoundationErrorCode.JF_PATH_SAFETY_FAILURE: "Unsafe synthetic path rejected",
    FoundationErrorCode.JF_LEDGER_CONFLICT: "Synthetic ledger conflict",
    FoundationErrorCode.JF_DUPLICATE_OPERATION: "Duplicate synthetic operation",
    FoundationErrorCode.JF_RECONCILIATION_REQUIRED: "Synthetic operation requires reconciliation",
    FoundationErrorCode.JF_PRIVACY_VIOLATION: "Synthetic disclosure schema violation",
    FoundationErrorCode.JF_INTERNAL_VERIFICATION_FAILURE: "Internal synthetic verification failure",
}


@dataclass(frozen=True)
class FieldSchemaSpec:
    """Explicit schema specification for an allowlisted synthetic disclosure field."""

    field_name: str
    expected_type: str
    required: bool
    nullable: bool
    numeric_range: str
    max_string_length: int | None
    allowed_enum: str
    nested_schema: str
    max_collection_length: int | None
    rejection_behavior: str = "FAIL_CLOSED_JF_PRIVACY_VIOLATION"


SYNTHETIC_FIELD_SCHEMA_SPEC: tuple[FieldSchemaSpec, ...] = (
    FieldSchemaSpec("notice", "str", False, False, "N/A", 64, "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY", "NONE", None),
    FieldSchemaSpec("synthetic_only", "bool (literal True)", False, False, "N/A", None, "True", "NONE", None),
    FieldSchemaSpec("operation_id", "str", False, False, "N/A", 64, "IDENTIFIER_RE", "NONE", None),
    FieldSchemaSpec("policy_id", "str", False, False, "N/A", 64, "IDENTIFIER_RE", "NONE", None),
    FieldSchemaSpec("policy_version", "str", False, False, "N/A", 64, "IDENTIFIER_RE", "NONE", None),
    FieldSchemaSpec("overall_outcome", "str", False, False, "N/A", 32, "SYNTHETIC_PASS|FAIL|INCONCLUSIVE|NOT_APPLICABLE", "NONE", None),
    FieldSchemaSpec("ledger_state", "str", False, False, "N/A", 32, "RESERVED|RUNNING|COMPLETED|FAILED|INTERRUPTED|RECONCILIATION_REQUIRED", "NONE", None),
    FieldSchemaSpec("integrity_verified", "bool", False, False, "N/A", None, "True|False", "NONE", None),
    FieldSchemaSpec("consistency_passed", "bool", False, False, "N/A", None, "True|False", "NONE", None),
    FieldSchemaSpec("observation_count", "int (non-bool)", False, False, f"[0, {MAX_OBSERVATION_COUNT}]", None, "NONE", "NONE", None),
    FieldSchemaSpec("error_code", "str | None", False, True, "N/A", 64, "FoundationErrorCode values", "NONE", None),
    FieldSchemaSpec("rule_dispositions", "list[str] | tuple[str, ...]", False, False, "N/A", 96, "rule_id:SYNTHETIC_*", "NONE", MAX_RULE_DISPOSITIONS),
    FieldSchemaSpec("summary_metrics", "dict[str, float | None]", False, False, "auroc/ap/brier/ece in [0,1]; brier_skill_score <= 1.0", None, "NONE", "Nested unit-metric & BSS schema", 5),
    FieldSchemaSpec("verification_metadata", "dict[str, int|bool]", False, False, f"rule_count in [0, {MAX_RULE_COUNT_META}]", None, "NONE", "policy_evaluated:bool, rule_count:int, baseline_checked:bool", 3),
)

SYNTHETIC_PUBLIC_ALLOWLIST: frozenset[str] = frozenset(spec.field_name for spec in SYNTHETIC_FIELD_SCHEMA_SPEC)
NESTED_SUMMARY_METRICS_ALLOWED: frozenset[str] = frozenset({"auroc", "average_precision", "brier_score", "ece", "brier_skill_score"})
NESTED_VERIFICATION_META_ALLOWED: frozenset[str] = frozenset({"policy_evaluated", "rule_count", "baseline_checked"})


def _scan_defense_in_depth_string(val: str, *, field_id: str) -> str:
    for rule_name, rx in DISALLOWED_VALUE_PATTERNS:
        if rx.search(val):
            raise FoundationPrivacyError(
                f"Disallowed sensitive pattern ({rule_name}) rejected",
                field_id=field_id,
            )
    return val


def _validate_strict_bool(val: Any, *, field_id: str) -> bool:
    if type(val) is not bool:
        raise FoundationPrivacyError(f"Expected strict bool for '{field_id}'", field_id=field_id)
    return val


def _validate_strict_int(val: Any, *, field_id: str, min_v: int, max_v: int) -> int:
    if isinstance(val, bool) or type(val) is not int:
        raise FoundationPrivacyError(f"Expected strict non-bool int for '{field_id}'", field_id=field_id)
    if val < min_v or val > max_v:
        raise FoundationPrivacyError(f"Integer '{field_id}' outside allowed range [{min_v}, {max_v}]", field_id=field_id)
    return val


def _validate_finite_metric(
    val: Any,
    *,
    field_id: str,
    min_v: float | None,
    max_v: float | None,
    nullable: bool,
) -> float | None:
    if val is None:
        if nullable:
            return None
        raise FoundationPrivacyError(f"Null value not permitted for '{field_id}'", field_id=field_id)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise FoundationPrivacyError(f"Expected finite numeric value for '{field_id}'", field_id=field_id)
    fval = float(val)
    if not math.isfinite(fval):
        raise FoundationPrivacyError(f"Non-finite value (NaN/inf) prohibited for '{field_id}'", field_id=field_id)
    if min_v is not None and fval < min_v:
        raise FoundationPrivacyError(f"Metric '{field_id}' below minimum domain bound {min_v}", field_id=field_id)
    if max_v is not None and fval > max_v:
        raise FoundationPrivacyError(f"Metric '{field_id}' above maximum domain bound {max_v}", field_id=field_id)
    return fval


def _validate_bounded_str(val: Any, *, field_id: str, max_len: int = MAX_IDENTIFIER_LENGTH, pattern: re.Pattern[str] | None = None, enum_set: frozenset[str] | None = None) -> str:
    if type(val) is not str:
        raise FoundationPrivacyError(f"Expected strict str for '{field_id}'", field_id=field_id)
    if len(val) == 0 or len(val) > max_len:
        raise FoundationPrivacyError(f"String '{field_id}' length outside [1, {max_len}]", field_id=field_id)
    _scan_defense_in_depth_string(val, field_id=field_id)
    if enum_set is not None and val not in enum_set:
        raise FoundationPrivacyError(f"Value for '{field_id}' is not in permitted enumeration", field_id=field_id)
    if pattern is not None and pattern.fullmatch(val) is None:
        raise FoundationPrivacyError(f"Identifier format invalid for '{field_id}'", field_id=field_id)
    return val


def _validate_summary_metrics(val: Any) -> dict[str, float | None]:
    if type(val) is not dict:
        raise FoundationPrivacyError("summary_metrics must be a dict", field_id="summary_metrics")
    unknown = sorted(set(val.keys()) - NESTED_SUMMARY_METRICS_ALLOWED)
    if unknown:
        raise FoundationPrivacyError(f"Unknown nested key '{unknown[0]}' in summary_metrics", field_id=f"summary_metrics.{unknown[0]}")
    out: dict[str, float | None] = {}
    for k in sorted(val.keys()):
        if k == "brier_skill_score":
            # Mathematical domain of BSS is (-inf, 1.0]; do NOT restrict to [0, 1]
            out[k] = _validate_finite_metric(val[k], field_id=f"summary_metrics.{k}", min_v=None, max_v=1.0, nullable=True)
        else:
            out[k] = _validate_finite_metric(val[k], field_id=f"summary_metrics.{k}", min_v=0.0, max_v=1.0, nullable=True)
    return out


def _validate_verification_metadata(val: Any) -> dict[str, int | bool]:
    if type(val) is not dict:
        raise FoundationPrivacyError("verification_metadata must be a dict", field_id="verification_metadata")
    unknown = sorted(set(val.keys()) - NESTED_VERIFICATION_META_ALLOWED)
    if unknown:
        raise FoundationPrivacyError(f"Unknown nested key '{unknown[0]}' in verification_metadata", field_id=f"verification_metadata.{unknown[0]}")
    out: dict[str, int | bool] = {}
    for k in sorted(val.keys()):
        if k in ("policy_evaluated", "baseline_checked"):
            out[k] = _validate_strict_bool(val[k], field_id=f"verification_metadata.{k}")
        elif k == "rule_count":
            out[k] = _validate_strict_int(val[k], field_id=f"verification_metadata.{k}", min_v=0, max_v=MAX_RULE_COUNT_META)
    return out


def _validate_field(key: str, val: Any) -> Any:
    if key == "notice":
        return _validate_bounded_str(val, field_id=key, max_len=64, enum_set=ALLOWED_NOTICES)
    if key == "synthetic_only":
        b = _validate_strict_bool(val, field_id=key)
        if b is not True:
            raise FoundationPrivacyError("synthetic_only must be True", field_id=key)
        return True
    if key in ("operation_id", "policy_id", "policy_version"):
        return _validate_bounded_str(val, field_id=key, max_len=64, pattern=IDENTIFIER_RE)
    if key == "overall_outcome":
        return _validate_bounded_str(val, field_id=key, max_len=32, enum_set=ALLOWED_OUTCOMES)
    if key == "ledger_state":
        return _validate_bounded_str(val, field_id=key, max_len=32, enum_set=ALLOWED_LEDGER_STATES)
    if key in ("integrity_verified", "consistency_passed"):
        return _validate_strict_bool(val, field_id=key)
    if key == "observation_count":
        return _validate_strict_int(val, field_id=key, min_v=0, max_v=MAX_OBSERVATION_COUNT)
    if key == "error_code":
        if val is None:
            return None
        return _validate_bounded_str(val, field_id=key, max_len=64, enum_set=ALLOWED_ERROR_CODES)
    if key == "rule_dispositions":
        if type(val) not in (list, tuple):
            raise FoundationPrivacyError("rule_dispositions must be list or tuple of strings", field_id=key)
        if len(val) > MAX_RULE_DISPOSITIONS:
            raise FoundationPrivacyError(
                f"rule_dispositions exceeds max collection length ({MAX_RULE_DISPOSITIONS})",
                field_id=key,
            )
        cleaned_rules: list[str] = []
        for idx, elem in enumerate(val):
            cleaned_rules.append(
                _validate_bounded_str(elem, field_id=f"{key}[{idx}]", max_len=96, pattern=RULE_DISPOSITION_RE)
            )
        return cleaned_rules
    if key == "summary_metrics":
        return _validate_summary_metrics(val)
    if key == "verification_metadata":
        return _validate_verification_metadata(val)
    raise FoundationPrivacyError(f"Field '{key}' has no approved schema", field_id=key)


def sanitize_synthetic_summary(
    raw_summary: dict[str, Any],
    *,
    reject_unknown_keys: bool = True,
    required_fields: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validate and project strictly schema-verified public synthetic summary."""
    if type(raw_summary) is not dict:
        raise FoundationPrivacyError("Summary must be a dict", field_id="summary")

    unknown = sorted(set(raw_summary.keys()) - SYNTHETIC_PUBLIC_ALLOWLIST)
    if unknown and reject_unknown_keys:
        raise FoundationPrivacyError(
            f"Disallowed/unknown disclosure keys present (count={len(unknown)})",
            field_id=unknown[0],
        )

    for req in required_fields:
        if req not in raw_summary:
            raise FoundationPrivacyError(f"Missing required disclosure field '{req}'", field_id=req)

    sanitized: dict[str, Any] = {}
    for key in sorted(SYNTHETIC_PUBLIC_ALLOWLIST):
        if key in raw_summary:
            sanitized[key] = _validate_field(key, raw_summary[key])
    return sanitized


def serialize_sanitized_summary(summary: dict[str, Any]) -> str:
    """Serialize a field-schema-verified summary deterministically."""
    clean = sanitize_synthetic_summary(summary, reject_unknown_keys=True)
    return json.dumps(clean, sort_keys=True, separators=(",", ":"))


def sanitize_exception_message(exc: BaseException) -> dict[str, str]:
    """Project exception into static internal code & controlled non-leaking description."""
    if isinstance(exc, FoundationError):
        return {
            "error_code": exc.code.value,
            "message": SAFE_ERROR_DESCRIPTIONS.get(exc.code, "Internal foundation error"),
        }
    return {
        "error_code": FoundationErrorCode.JF_INTERNAL_VERIFICATION_FAILURE.value,
        "message": SAFE_ERROR_DESCRIPTIONS[FoundationErrorCode.JF_INTERNAL_VERIFICATION_FAILURE],
    }
