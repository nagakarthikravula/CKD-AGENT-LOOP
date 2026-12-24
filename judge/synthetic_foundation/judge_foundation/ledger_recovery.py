"""Synthetic restart and crash-recovery logic for disposable SQLite ledger (M3-A17).

Ensures uncertain interrupted operations remain blocked from automatic re-execution
and transition deterministically to RECONCILIATION_REQUIRED.
"""

from __future__ import annotations

from dataclasses import dataclass

from judge_foundation.errors import FoundationErrorCode, FoundationLedgerError
from judge_foundation.ledger import (
    LedgerOperationRecord,
    LedgerState,
    SyntheticLedger,
)


@dataclass(frozen=True)
class RecoveryDecision:
    """Explicit recovery disposition for a persisted synthetic operation."""

    operation_id: str
    decision_code: str
    current_state: LedgerState
    allow_execution: bool
    reason: str
    record: LedgerOperationRecord


def mark_uncertain_operations_for_reconciliation(
    ledger: SyntheticLedger,
    operation_ids: list[str] | tuple[str, ...],
) -> list[LedgerOperationRecord]:
    """Transition interrupted/in-flight operations to RECONCILIATION_REQUIRED safely."""
    updated: list[LedgerOperationRecord] = []
    for op_id in operation_ids:
        rec = ledger.get_operation(op_id)
        if rec is None:
            continue
        if rec.state in (LedgerState.RUNNING, LedgerState.INTERRUPTED):
            updated.append(
                ledger.transition_state(
                    op_id,
                    LedgerState.RECONCILIATION_REQUIRED,
                    error_code=FoundationErrorCode.JF_RECONCILIATION_REQUIRED.value,
                    detail="Recovery scan transitioned uncertain in-flight operation to RECONCILIATION_REQUIRED",
                )
            )
    return updated


def assess_operation_recovery(
    ledger: SyntheticLedger,
    operation_id: str,
    *,
    idempotency_key: str | None = None,
    payload_sha256: str | None = None,
) -> RecoveryDecision:
    """Determine explicit fail-closed recovery action on restart/replay."""
    rec = ledger.get_operation(operation_id)
    if rec is None:
        raise FoundationLedgerError(
            FoundationErrorCode.JF_LEDGER_CONFLICT,
            f"Operation '{operation_id}' not found in ledger",
            field_id="operation_id",
        )

    if idempotency_key is not None and rec.idempotency_key != idempotency_key:
        return RecoveryDecision(
            operation_id=operation_id,
            decision_code="BLOCKED_DUPLICATE_CONFLICT",
            current_state=rec.state,
            allow_execution=False,
            reason="idempotency_key mismatch against persisted reservation",
            record=rec,
        )

    if payload_sha256 is not None and rec.payload_sha256 != payload_sha256:
        return RecoveryDecision(
            operation_id=operation_id,
            decision_code="BLOCKED_DUPLICATE_CONFLICT",
            current_state=rec.state,
            allow_execution=False,
            reason="payload_sha256 mismatch on replay",
            record=rec,
        )

    if rec.state == LedgerState.RESERVED:
        return RecoveryDecision(
            operation_id=operation_id,
            decision_code="PROCEED_WITH_RESERVED",
            current_state=rec.state,
            allow_execution=True,
            reason="Operation reserved cleanly before crash and not yet started",
            record=rec,
        )

    if rec.state in (LedgerState.COMPLETED, LedgerState.FAILED):
        return RecoveryDecision(
            operation_id=operation_id,
            decision_code="RETURN_DURABLE_OUTCOME",
            current_state=rec.state,
            allow_execution=False,
            reason=f"Terminal outcome {rec.state.value} already durable; replay returns stored record without re-execution",
            record=rec,
        )

    if rec.state in (LedgerState.RUNNING, LedgerState.INTERRUPTED):
        updated = ledger.transition_state(
            operation_id,
            LedgerState.RECONCILIATION_REQUIRED,
            error_code=FoundationErrorCode.JF_RECONCILIATION_REQUIRED.value,
            detail="Recovery flagged uncertain state as RECONCILIATION_REQUIRED",
        )
        return RecoveryDecision(
            operation_id=operation_id,
            decision_code="TRANSITIONED_INTERRUPTED_TO_RECONCILIATION",
            current_state=updated.state,
            allow_execution=False,
            reason="Uncertain execution state transitioned to RECONCILIATION_REQUIRED; automatic re-execution blocked",
            record=updated,
        )

    return RecoveryDecision(
        operation_id=operation_id,
        decision_code="BLOCKED_RECONCILIATION_REQUIRED",
        current_state=rec.state,
        allow_execution=False,
        reason="Operation remains blocked in RECONCILIATION_REQUIRED",
        record=rec,
    )
