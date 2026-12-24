"""Foundation-only internal error taxonomy and inactive adapter mapping inventory (M3-A17).

Explicitly isolated from shared/Judge/Agent feedback taxonomies and contracts.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class FoundationErrorCode(str, Enum):
    """Internal synthetic foundation error codes (NOT authoritative Shared/Judge codes)."""

    JF_INVALID_INPUT = "JF_INVALID_INPUT"
    JF_UNDEFINED_METRIC = "JF_UNDEFINED_METRIC"
    JF_METRIC_MISMATCH = "JF_METRIC_MISMATCH"
    JF_UNSUPPORTED_CONFIGURATION = "JF_UNSUPPORTED_CONFIGURATION"
    JF_INTEGRITY_FAILURE = "JF_INTEGRITY_FAILURE"
    JF_PATH_SAFETY_FAILURE = "JF_PATH_SAFETY_FAILURE"
    JF_LEDGER_CONFLICT = "JF_LEDGER_CONFLICT"
    JF_DUPLICATE_OPERATION = "JF_DUPLICATE_OPERATION"
    JF_RECONCILIATION_REQUIRED = "JF_RECONCILIATION_REQUIRED"
    JF_PRIVACY_VIOLATION = "JF_PRIVACY_VIOLATION"
    JF_INTERNAL_VERIFICATION_FAILURE = "JF_INTERNAL_VERIFICATION_FAILURE"


class FoundationError(Exception):
    """Base exception for isolated Judge foundation errors with sanitized context."""

    def __init__(
        self,
        code: FoundationErrorCode,
        message: str,
        *,
        field_id: str | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.field_id = field_id
        prefix = f"[{code.value}]"
        if field_id:
            prefix = f"{prefix} ({field_id})"
        super().__init__(f"{prefix} {message}")

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code.value,
            "field_id": self.field_id,
            "message": self.message,
        }


class FoundationInputError(FoundationError):
    def __init__(self, message: str, *, field_id: str | None = None) -> None:
        super().__init__(FoundationErrorCode.JF_INVALID_INPUT, message, field_id=field_id)


class FoundationMetricError(FoundationError):
    def __init__(
        self,
        code: FoundationErrorCode,
        message: str,
        *,
        field_id: str | None = None,
    ) -> None:
        super().__init__(code, message, field_id=field_id)


class FoundationConfigError(FoundationError):
    def __init__(self, message: str, *, field_id: str | None = None) -> None:
        super().__init__(FoundationErrorCode.JF_UNSUPPORTED_CONFIGURATION, message, field_id=field_id)


class FoundationIntegrityError(FoundationError):
    def __init__(self, message: str, *, field_id: str | None = None) -> None:
        super().__init__(FoundationErrorCode.JF_INTEGRITY_FAILURE, message, field_id=field_id)


class FoundationPathError(FoundationError):
    def __init__(self, message: str, *, field_id: str | None = None) -> None:
        super().__init__(FoundationErrorCode.JF_PATH_SAFETY_FAILURE, message, field_id=field_id)


class FoundationLedgerError(FoundationError):
    pass


class FoundationPrivacyError(FoundationError):
    def __init__(self, message: str, *, field_id: str | None = None) -> None:
        super().__init__(FoundationErrorCode.JF_PRIVACY_VIOLATION, message, field_id=field_id)


@dataclass(frozen=True)
class InactiveAdapterMappingEntry:
    """Documentation-only pointer for future non-active Shared V5 adapter mapping."""

    foundation_code: str
    future_contract_family: str
    semantic_note: str
    adapter_status: str = "INACTIVE_NOT_IMPLEMENTED"


INACTIVE_ADAPTER_MAPPING_INVENTORY: tuple[InactiveAdapterMappingEntry, ...] = (
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_INVALID_INPUT.value,
        future_contract_family="Shared V5 StructuredError / JudgeFeedbackCode.INVALID_PROBABILITIES",
        semantic_note="Requires future Gate B adapter translating numeric validation failures without array leakage.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_UNDEFINED_METRIC.value,
        future_contract_family="JudgeFeedbackCode.UNDEFINED_REQUIRED_METRIC",
        semantic_note="Requires future Shared V5 definition of required vs optional undefined metric gating.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_METRIC_MISMATCH.value,
        future_contract_family="JudgeFeedbackCode.METRIC_MISMATCH",
        semantic_note="Requires future Gate B metric consistency tolerance and orientation agreement.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_UNSUPPORTED_CONFIGURATION.value,
        future_contract_family="JudgeFeedbackCode.CONFIGURATION_POLICY_VIOLATION / GATE_CONFIGURATION_INCOMPLETE",
        semantic_note="Requires future Step 2.6 production policy configuration schema.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_INTEGRITY_FAILURE.value,
        future_contract_family="JudgeFeedbackCode.ARTIFACT_INTEGRITY_FAILED / ARTIFACT_NOT_FOUND",
        semantic_note="Requires DEC-14 Option B closure and trusted controller origin verification.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_PATH_SAFETY_FAILURE.value,
        future_contract_family="Shared V5 ArtifactUri / Gate G03_ARTIFACT",
        semantic_note="Requires Gate A version-aware root-relative URI enforcement in Shared V5.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_LEDGER_CONFLICT.value,
        future_contract_family="JudgeFeedbackCode.EVALUATION_IDENTITY_CONFLICT / SB-01",
        semantic_note="Requires durable Judge Step 2.6 ledger and SB-01 integration.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_DUPLICATE_OPERATION.value,
        future_contract_family="JudgeFeedbackCode.DUPLICATE_EVALUATION",
        semantic_note="Requires future idempotent Judge gateway replay semantics.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_RECONCILIATION_REQUIRED.value,
        future_contract_family="Shared V5 FINAL_RESULT_RECONCILIATION_REQUIRED / SB-02",
        semantic_note="Requires future SB-01/SB-02 transactional recovery and secondary-proof rules.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_PRIVACY_VIOLATION.value,
        future_contract_family="Shared V5 PublicFinalEvaluationResult / ReleasedValidationFeedback non-leakage",
        semantic_note="Requires future Gateway response allowlisting against approved V5 wire schema.",
    ),
    InactiveAdapterMappingEntry(
        foundation_code=FoundationErrorCode.JF_INTERNAL_VERIFICATION_FAILURE.value,
        future_contract_family="JudgeFeedbackCode.EVALUATION_FAILED",
        semantic_note="Requires future fail-closed internal Judge runtime exception wrapper.",
    ),
)
