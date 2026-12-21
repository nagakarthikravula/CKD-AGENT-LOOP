"""Closed tracking-specific outcome taxonomy, error codes, and sanitized diagnostics."""

from __future__ import annotations

from enum import Enum
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator


class TrackingOutcome(str, Enum):
    """Backend-independent six-state tracking outcome taxonomy (kept separate from retry policy)."""

    NOT_SUBMITTED = "NOT_SUBMITTED"
    DEFINITIVE_NO_SIDE_EFFECT = "DEFINITIVE_NO_SIDE_EFFECT"
    CONFIRMED_SUCCESS = "CONFIRMED_SUCCESS"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    CONFLICT = "CONFLICT"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"


class TrackingErrorCode(str, Enum):
    """Closed Stage 12.1 observational error codes (never emitted as Trainer TRACKING_FAILED)."""

    TRK_CONFIG_INVALID = "TRK_CONFIG_INVALID"
    TRK_ENROLLMENT_MISSING = "TRK_ENROLLMENT_MISSING"
    TRK_ENROLLMENT_CORRUPT = "TRK_ENROLLMENT_CORRUPT"
    TRK_RESTORATION_SUSPECTED = "TRK_RESTORATION_SUSPECTED"
    TRK_SIDECAR_UNAVAILABLE = "TRK_SIDECAR_UNAVAILABLE"
    TRK_SIDECAR_CORRUPT = "TRK_SIDECAR_CORRUPT"
    TRK_BACKEND_UNAVAILABLE = "TRK_BACKEND_UNAVAILABLE"
    TRK_SUBMIT_AMBIGUOUS = "TRK_SUBMIT_AMBIGUOUS"
    TRK_LOOKUP_INCOMPLETE = "TRK_LOOKUP_INCOMPLETE"
    TRK_IDENTITY_CONFLICT = "TRK_IDENTITY_CONFLICT"
    TRK_PARAM_CONFLICT = "TRK_PARAM_CONFLICT"
    TRK_LIMIT_EXCEEDED = "TRK_LIMIT_EXCEEDED"
    TRK_PRIVACY_REJECTED = "TRK_PRIVACY_REJECTED"
    TRK_UNSUPPORTED_OPERATION = "TRK_UNSUPPORTED_OPERATION"
    TRK_INTERNAL_ERROR = "TRK_INTERNAL_ERROR"


class TrackingSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


# Closed static template registry: zero dynamic interpolation of untrusted values.
SAFE_DIAGNOSTIC_TEMPLATES: Final[dict[TrackingErrorCode, tuple[str, str]]] = {
    TrackingErrorCode.TRK_CONFIG_INVALID: (
        "TPL_TRK_CONFIG_INVALID",
        "Tracking configuration failed strict synthetic validation.",
    ),
    TrackingErrorCode.TRK_ENROLLMENT_MISSING: (
        "TPL_TRK_ENROLLMENT_MISSING",
        "Tracking enrollment record is unavailable.",
    ),
    TrackingErrorCode.TRK_ENROLLMENT_CORRUPT: (
        "TPL_TRK_ENROLLMENT_CORRUPT",
        "Tracking enrollment manifest failed integrity validation.",
    ),
    TrackingErrorCode.TRK_RESTORATION_SUSPECTED: (
        "TPL_TRK_RESTORATION_SUSPECTED",
        "Tracking sidecar appears older than authoritative campaign state.",
    ),
    TrackingErrorCode.TRK_SIDECAR_UNAVAILABLE: (
        "TPL_TRK_SIDECAR_UNAVAILABLE",
        "Tracking sidecar storage is unavailable.",
    ),
    TrackingErrorCode.TRK_SIDECAR_CORRUPT: (
        "TPL_TRK_SIDECAR_CORRUPT",
        "Tracking sidecar integrity check failed.",
    ),
    TrackingErrorCode.TRK_BACKEND_UNAVAILABLE: (
        "TPL_TRK_BACKEND_UNAVAILABLE",
        "Tracking backend is unavailable for the requested observational operation.",
    ),
    TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS: (
        "TPL_TRK_SUBMIT_AMBIGUOUS",
        "Tracking submission outcome is ambiguous and requires verification.",
    ),
    TrackingErrorCode.TRK_LOOKUP_INCOMPLETE: (
        "TPL_TRK_LOOKUP_INCOMPLETE",
        "Tracking lookup did not complete; uncertainty preserved.",
    ),
    TrackingErrorCode.TRK_IDENTITY_CONFLICT: (
        "TPL_TRK_IDENTITY_CONFLICT",
        "Tracking identity or correspondence conflict detected.",
    ),
    TrackingErrorCode.TRK_PARAM_CONFLICT: (
        "TPL_TRK_PARAM_CONFLICT",
        "Tracking parameter value conflict detected.",
    ),
    TrackingErrorCode.TRK_LIMIT_EXCEEDED: (
        "TPL_TRK_LIMIT_EXCEEDED",
        "Tracking field exceeded permitted portable length limit.",
    ),
    TrackingErrorCode.TRK_PRIVACY_REJECTED: (
        "TPL_TRK_PRIVACY_REJECTED",
        "Tracking projection rejected a prohibited or invalid value.",
    ),
    TrackingErrorCode.TRK_UNSUPPORTED_OPERATION: (
        "TPL_TRK_UNSUPPORTED_OPERATION",
        "Requested tracking operation is not authorized in Stage 12.1.",
    ),
    TrackingErrorCode.TRK_INTERNAL_ERROR: (
        "TPL_TRK_INTERNAL_ERROR",
        "An unexpected observational tracking error occurred.",
    ),
}

_ALLOWED_TEMPLATE_IDS: Final[frozenset[str]] = frozenset(
    tpl_id for tpl_id, _ in SAFE_DIAGNOSTIC_TEMPLATES.values()
)


class TrackingDiagnostic(BaseModel):
    """Sanitized tracking diagnostic carrying exactly the four approved inventory fields."""

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )

    diag_code: TrackingErrorCode
    safe_template_id: StrictStr
    severity: TrackingSeverity
    retry_class: TrackingOutcome

    @field_validator("safe_template_id")
    @classmethod
    def _check_template_id(cls, value: str) -> str:
        if value not in _ALLOWED_TEMPLATE_IDS:
            raise ValueError("Unknown diagnostic template ID")
        return value


def build_safe_diagnostic(
    diag_code: TrackingErrorCode,
    *,
    severity: TrackingSeverity = TrackingSeverity.ERROR,
    retry_class: TrackingOutcome,
) -> TrackingDiagnostic:
    """Construct a sanitized TrackingDiagnostic strictly from the static template registry."""

    if type(diag_code) is not TrackingErrorCode:
        diag_code = TrackingErrorCode.TRK_INTERNAL_ERROR
    template_id, _ = SAFE_DIAGNOSTIC_TEMPLATES[diag_code]
    return TrackingDiagnostic(
        diag_code=diag_code,
        safe_template_id=template_id,
        severity=severity,
        retry_class=retry_class,
    )


def sanitize_unexpected_error(
    *,
    retry_class: TrackingOutcome = TrackingOutcome.UNKNOWN_OUTCOME,
) -> TrackingDiagnostic:
    """Map an unexpected error to a fixed generic diagnostic with zero raw exception content."""

    return build_safe_diagnostic(
        TrackingErrorCode.TRK_INTERNAL_ERROR,
        severity=TrackingSeverity.ERROR,
        retry_class=retry_class,
    )


def get_template_message(template_id: str) -> str:
    """Return the fixed static template message for a validated template ID."""

    for tpl_id, message in SAFE_DIAGNOSTIC_TEMPLATES.values():
        if tpl_id == template_id:
            return message
    raise ValueError("Unknown diagnostic template ID")


class TrackingFoundationError(Exception):
    """Base exception for Stage 12.1 foundation validation failures carrying a safe diagnostic."""

    def __init__(self, diagnostic: TrackingDiagnostic) -> None:
        self.diagnostic = diagnostic
        super().__init__(get_template_message(diagnostic.safe_template_id))


class TrackingPrivacyError(TrackingFoundationError):
    """Raised when a projection encounters prohibited, invalid, or mismatched data."""

    def __init__(
        self,
        diag_code: TrackingErrorCode = TrackingErrorCode.TRK_PRIVACY_REJECTED,
        *,
        retry_class: TrackingOutcome = TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
    ) -> None:
        super().__init__(
            build_safe_diagnostic(
                diag_code,
                severity=TrackingSeverity.ERROR,
                retry_class=retry_class,
            )
        )


class TrackingDeferredOperationError(TrackingFoundationError):
    """Raised when a deferred Stage 12.2–12.4 operation is invoked during Stage 12.1."""

    def __init__(self) -> None:
        super().__init__(
            build_safe_diagnostic(
                TrackingErrorCode.TRK_UNSUPPORTED_OPERATION,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.PERMANENT_FAILURE,
            )
        )


# Explicit Stage 12.1 note: retry eligibility is strictly separate from outcome classification.
RETRY_ELIGIBLE_OUTCOMES: Final[frozenset[TrackingOutcome]] = frozenset()
_STAGE12_1_SYNTHETIC_LABEL: Final[Literal["synthetic_stage12_1_only"]] = "synthetic_stage12_1_only"
