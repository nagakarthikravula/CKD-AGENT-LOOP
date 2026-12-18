"""Typed error hierarchy and safe exception sanitization for the Agent package."""

from __future__ import annotations

import re

_HOST_PATH_REGEX = re.compile(r"(?:[A-Za-z]:[/\\]|\\\\|/etc/|/home/|/users/|/var/|/tmp/)")


class AgentError(RuntimeError):
    """Base error for Agent configuration, boundary validation, and orchestration."""

    error_code: str = "AGENT_ERROR"

    def __init__(self, message: str, *, error_code: str | None = None) -> None:
        super().__init__(message)
        if error_code is not None:
            self.error_code = error_code


class AgentConfigurationError(AgentError):
    """Raised when Agent YAML configuration is missing, malformed, or unsafe."""

    error_code: str = "AGENT_CONFIGURATION_ERROR"


class ProductionModeUnsupportedError(AgentError):
    """Raised when production execution mode is requested before production readiness."""

    error_code: str = "UNSUPPORTED_PRODUCTION_MODE"


class MockExecutionError(AgentError):
    """Raised on deterministic or injected failure inside mock-only execution."""

    error_code: str = "MOCK_EXECUTION_ERROR"


class PersistenceError(AgentError):
    """Raised when SQLite schema, JSON integrity, locks, or writes fail."""

    error_code: str = "PERSISTENCE_ERROR"


class IdentityCollisionError(AgentError):
    """Raised when a campaign or experiment ID collides case-insensitively."""

    error_code: str = "IDENTITY_COLLISION_ERROR"


class CampaignConfigurationMismatchError(AgentError):
    """Raised when reopening a campaign with incompatible config/protocol/dataset."""

    error_code: str = "CAMPAIGN_CONFIGURATION_MISMATCH"


class BudgetExhaustedError(AgentError):
    """Raised when a durable campaign execution or failure budget prevents execution."""

    error_code: str = "BUDGET_EXHAUSTED"


class DuplicateProposalError(AgentError):
    """Raised after durably recording a duplicate scientific proposal signature."""

    error_code: str = "DUPLICATE_PROPOSAL"

    def __init__(
        self,
        message: str,
        *,
        signature: str = "",
        duplicate_count: int = 0,
        campaign_stopped: bool = False,
    ) -> None:
        super().__init__(message, error_code="DUPLICATE_PROPOSAL")
        self.signature = signature
        self.duplicate_count = duplicate_count
        self.campaign_stopped = campaign_stopped


class SequentialExecutionError(AgentError):
    """Raised when an unresolved active reservation blocks concurrent execution."""

    error_code: str = "SEQUENTIAL_EXECUTION_VIOLATION"


class ReconciliationRequiredError(AgentError):
    """Raised when unresolved uncertain attempts require explicit operator reconciliation."""

    error_code: str = "RECONCILIATION_REQUIRED"


class RetryNotEligibleError(AgentError):
    """Raised when an execution retry violates policy or lacks an eligible prior failure."""

    error_code: str = "RETRY_NOT_ELIGIBLE"


class ControllerOwnershipError(AgentError):
    """Raised when concurrent controller acquisition or stale fencing ownership fails."""

    error_code: str = "CONTROLLER_OWNERSHIP_CONFLICT"


class CampaignPausedError(AgentError):
    """Raised when execution is attempted while campaign is paused by operator."""

    error_code: str = "CAMPAIGN_PAUSED"


class IntegrityIncidentError(AgentError):
    """Raised when a contract, provenance, or evidence integrity violation blocks campaign work."""

    error_code: str = "INTEGRITY_INCIDENT"


class ClockAnomalyError(AgentError):
    """Raised when persisted campaign UTC timing detects backwards clock skew or invalidity."""

    error_code: str = "CLOCK_ANOMALY"


class SelectionError(AgentError):
    """Base error for Phase 10 synthetic selection and immutable freeze failures."""

    error_code: str = "SELECTION_ERROR"


class SelectionHandoverError(SelectionError):
    """Raised when DevelopmentHandoverPackage fails Phase 10 prerequisite verification."""

    error_code: str = "SELECTION_HANDOVER_INVALID"


class SelectionEvidenceError(SelectionError):
    """Raised when synthetic validation feedback or evidence-set closure fails validation."""

    error_code: str = "SELECTION_EVIDENCE_INVALID"


class ChampionFreezeConflictError(SelectionError):
    """Raised when an incompatible or premature champion freeze is requested."""

    error_code: str = "CHAMPION_FREEZE_CONFLICT"


class ChampionFreezeIntegrityError(IntegrityIncidentError):
    """Raised when FrozenChampionRecord fails canonical digest or immutability verification."""

    error_code: str = "CHAMPION_FREEZE_INTEGRITY_ERROR"


class FinalApprovalError(AgentError):
    """Base error for Phase 11 synthetic final authorization, reservation, and approval lifecycle."""

    error_code: str = "FINAL_APPROVAL_ERROR"


class FinalAuthorizationError(FinalApprovalError):
    """Raised when independent final evaluation authorization is missing, invalid, revoked, or self-issued."""

    error_code: str = "FINAL_AUTHORIZATION_ERROR"


class FinalReservationError(FinalApprovalError):
    """Raised when one-time synthetic holdout allowance or atomic reservation fails."""

    error_code: str = "FINAL_RESERVATION_ERROR"


class FinalEvaluationError(FinalApprovalError):
    """Raised when isolated synthetic final evaluator invocation or boundary fails."""

    error_code: str = "FINAL_EVALUATION_ERROR"


class FinalProjectionError(IntegrityIncidentError):
    """Raised when private/public result correspondence, approval reference, or digest verification fails."""

    error_code: str = "FINAL_PROJECTION_ERROR"


class FinalHoldoutRegistryError(FinalAuthorizationError):
    """Raised when synthetic holdout registration, alias correspondence, or lineage resolution fails closed."""

    error_code: str = "FINAL_HOLDOUT_REGISTRY_ERROR"


class FinalExecutionOwnershipError(FinalApprovalError):
    """Raised when Phase 11 execution claim ownership, lease activity, or fencing validation fails."""

    error_code: str = "FINAL_EXECUTION_OWNERSHIP_ERROR"


def sanitize_exception_message(exc: BaseException, *, context_label: str) -> str:
    """Return a bounded, non-sensitive summary without tracebacks or host paths."""

    exc_name = type(exc).__name__
    raw = str(exc).replace("\n", " ").replace("\r", " ").replace("\t", " ").strip()
    lowered = raw.lower()
    if (
        not raw
        or len(raw) > 160
        or _HOST_PATH_REGEX.search(raw) is not None
        or any(
            marker in lowered
            for marker in ("password", "secret", "token", "api_key", "credential", "patient_id", "landmark_id", "traceback")
        )
    ):
        return f"{context_label} failed with sanitized exception {exc_name}."
    return f"{context_label} failed ({exc_name}): {raw}"
