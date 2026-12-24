"""Explicit Phase 11 terminal approval state-transition matrix and derivation."""

from __future__ import annotations

from agent.errors import FinalApprovalError, IntegrityIncidentError
from agent.final_approval.models import (
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalAuthorizationState,
    FinalEvaluationExecutionStatus,
    MockApprovedReference,
    MockFinalApprovalDecision,
    MockFinalAuthorization,
    MockFinalOperationRecord,
    MockPublicFinalEvaluationResult,
    TERMINAL_FINAL_LIFECYCLE_STATES,
)

ALLOWED_FINAL_APPROVAL_TRANSITIONS: dict[
    FinalApprovalLifecycleState, frozenset[FinalApprovalLifecycleState]
] = {
    FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION: frozenset({
        FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION,
        FinalApprovalLifecycleState.MOCK_AUTHORIZED,
    }),
    FinalApprovalLifecycleState.MOCK_AUTHORIZED: frozenset({
        FinalApprovalLifecycleState.MOCK_AUTHORIZED,
        # Revocation strictly prior to reservation returns campaign to awaiting authorization
        FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION,
        FinalApprovalLifecycleState.MOCK_FINAL_RESERVED,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_RESERVED: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_RESERVED,
        FinalApprovalLifecycleState.MOCK_FINAL_RUNNING,
        FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_RUNNING: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_RUNNING,
        FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
        FinalApprovalLifecycleState.MOCK_FINAL_REJECTED,
        FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE,
        FinalApprovalLifecycleState.MOCK_FINAL_FAILED,
        FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
    }),
    # Terminal outcomes are strictly monotonic / idempotent replay only
    FinalApprovalLifecycleState.MOCK_FINAL_APPROVED: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_REJECTED: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_REJECTED,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_FAILED: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_FAILED,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
        FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED,
    }),
    FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED: frozenset({
        FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED,
    }),
}


def outcome_to_lifecycle_state(outcome: FinalApprovalOutcome) -> FinalApprovalLifecycleState:
    return {
        FinalApprovalOutcome.MOCK_FINAL_APPROVED: FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
        FinalApprovalOutcome.MOCK_FINAL_REJECTED: FinalApprovalLifecycleState.MOCK_FINAL_REJECTED,
        FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE: FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE,
        FinalApprovalOutcome.MOCK_FINAL_FAILED: FinalApprovalLifecycleState.MOCK_FINAL_FAILED,
        FinalApprovalOutcome.MOCK_FINAL_UNKNOWN: FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
    }[outcome]


def validate_final_lifecycle_transition(
    current: FinalApprovalLifecycleState,
    target: FinalApprovalLifecycleState,
) -> None:
    """Enforce monotonic Phase 11 state transitions; never reopen terminal states."""

    allowed = ALLOWED_FINAL_APPROVAL_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise IntegrityIncidentError(
            f"Forbidden Phase 11 lifecycle transition {current.value} -> {target.value}"
        )


def assert_not_terminal_state(state: FinalApprovalLifecycleState, *, action: str) -> None:
    if state in TERMINAL_FINAL_LIFECYCLE_STATES:
        raise FinalApprovalError(
            f"Cannot execute {action!r} from terminal Phase 11 state {state.value}"
        )


def derive_final_approval_lifecycle_state(
    *,
    authorization: MockFinalAuthorization | None,
    operation: MockFinalOperationRecord | None,
    public_result: MockPublicFinalEvaluationResult | None,
    decision: MockFinalApprovalDecision | None,
    approved_reference: MockApprovedReference | None = None,
    blocked_integrity: bool = False,
) -> FinalApprovalLifecycleState:
    """Derive authoritative Phase 11 lifecycle state from durable SQLite artifacts."""

    if blocked_integrity:
        return FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED

    if decision is not None:
        if approved_reference is not None and decision.terminal_state != FinalApprovalLifecycleState.MOCK_FINAL_APPROVED:
            raise IntegrityIncidentError(
                "MockApprovedReference exists while terminal decision is not MOCK_FINAL_APPROVED"
            )
        return decision.terminal_state

    if public_result is not None:
        return outcome_to_lifecycle_state(public_result.terminal_outcome)

    if operation is not None:
        st = operation.execution_status
        if st == FinalEvaluationExecutionStatus.RESERVED:
            return FinalApprovalLifecycleState.MOCK_FINAL_RESERVED
        if st == FinalEvaluationExecutionStatus.RUNNING:
            return FinalApprovalLifecycleState.MOCK_FINAL_RUNNING
        if st == FinalEvaluationExecutionStatus.FAILED:
            return FinalApprovalLifecycleState.MOCK_FINAL_FAILED
        if st == FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN:
            return FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
        # COMPLETED operation awaiting projection still waits cleanly in RUNNING until projected
        return FinalApprovalLifecycleState.MOCK_FINAL_RUNNING

    if authorization is not None and authorization.authorization_state != FinalAuthorizationState.REVOKED:
        if authorization.authorization_state == FinalAuthorizationState.ISSUED:
            return FinalApprovalLifecycleState.MOCK_AUTHORIZED
        if authorization.authorization_state == FinalAuthorizationState.RESERVED:
            return FinalApprovalLifecycleState.MOCK_FINAL_RESERVED
        return FinalApprovalLifecycleState.MOCK_FINAL_RUNNING

    return FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION
