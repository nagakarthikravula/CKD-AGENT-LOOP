"""Conservative Phase 11 interruption recovery and explicit reconciliation (no auto-refund/reeval)."""

from __future__ import annotations

from datetime import datetime, timezone

from agent.errors import (
    ClockAnomalyError,
    FinalAuthorizationError,
    FinalEvaluationError,
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
)
from agent.final_approval.holdout_registry import resolve_trusted_holdout_in_tx
from agent.final_approval.legacy_v1 import LegacyMockFinalAuthorization, LegacyMockFinalOperationRecord
from agent.final_approval.lifecycle import derive_final_approval_lifecycle_state
from agent.final_approval.models import (
    FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
    FinalApprovalLifecycleState,
    FinalAuthorizationState,
    FinalEvaluationExecutionStatus,
    FinalExecutionClaimState,
    MockFinalOperationRecord,
    MockFinalRecoveryReport,
    MockPrivateFinalEvaluationRecord,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_private_result_digest,
)
from agent.final_approval.repository import FinalApprovalRepository
from agent.final_approval.verification import (
    verify_authorization_integrity,
    verify_decision_integrity,
    verify_execution_claim_integrity,
    verify_private_result_integrity,
    verify_public_result_integrity,
)
from agent.registry import utc_now_iso
from agent.selection.models import canonical_json_sha256
from shared.validators import validate_identifier


def is_authorization_eligible_for_new_reservation(
    repo: FinalApprovalRepository,
    *,
    blocked_integrity: bool,
    lifecycle_state: FinalApprovalLifecycleState,
    auth: object | None,
    operation: object | None,
    allowance_locked: bool,
) -> tuple[bool, str | None]:
    """Advisory eligibility predicate aligned with transactional reservation preconditions (non-authoritative)."""

    if blocked_integrity or lifecycle_state != FinalApprovalLifecycleState.MOCK_AUTHORIZED:
        return False, None
    if operation is not None or allowance_locked:
        return False, None
    if auth is None:
        return False, None
    if isinstance(auth, LegacyMockFinalAuthorization):
        return (
            False,
            f"Historical Phase 11 V1 (1.5.0) authorization {auth.authorization_id!r} lacks authoritative 1.6.0 holdout lineage; not eligible for new reservation",
        )
    canon_id = getattr(auth, "canonical_holdout_id", None)
    lineage = getattr(auth, "synthetic_dataset_lineage", None)
    auth_state = getattr(auth, "authorization_state", None)
    if auth_state != FinalAuthorizationState.ISSUED:
        return False, None
    if not canon_id or not lineage:
        return (
            False,
            "Authorization lacks required canonical_holdout_id or synthetic_dataset_lineage; not eligible for new reservation",
        )
    ds_fp = getattr(auth, "dataset_fingerprint", None)
    if not ds_fp:
        return False, "Authorization lacks dataset_fingerprint; not eligible for new reservation"
    try:
        with repo.backend.read_connection() as conn:
            spec = resolve_trusted_holdout_in_tx(
                conn,
                requested_holdout_id=canon_id,
                dataset_fingerprint=ds_fp,
            )
    except (FinalAuthorizationError, FinalHoldoutRegistryError, FinalProjectionError):
        return (
            False,
            f"Registered synthetic holdout evidence missing or ineligible for {canon_id!r}; not eligible for new reservation",
        )
    if spec.canonical_holdout_id != canon_id or spec.synthetic_dataset_lineage != lineage:
        return (
            False,
            f"Registered synthetic holdout evidence mismatch for {canon_id!r}; not eligible for new reservation",
        )
    return True, None


def assess_final_approval_recovery(
    repo: FinalApprovalRepository,
    campaign_id: str,
) -> MockFinalRecoveryReport:
    """Assess durable Phase 11 interruption state without re-executing or granting authority."""

    cid = validate_identifier(campaign_id)
    camp = repo.campaign_registry.get_campaign(cid)
    auth = repo.get_active_authorization(cid)
    op = repo.get_operation(cid)
    priv = repo.get_private_result(cid)
    pub = repo.get_public_result(cid)
    dec = repo.get_terminal_decision(cid)
    usability = repo.assess_approved_reference_usability(cid, record_tampering_incident=False)
    app = usability.approved_reference

    state = derive_final_approval_lifecycle_state(
        authorization=auth,
        operation=op,
        public_result=pub,
        decision=dec,
        approved_reference=app,
        blocked_integrity=camp.blocked_integrity or (usability.historical_approval_present and not usability.currently_usable),
    )

    allowance_locked = op is not None or (
        auth is not None
        and repo.get_allowance(auth.canonical_holdout_id or auth.synthetic_holdout_id) is not None
    )

    # Boundaries 4-7: Reserved or Running without persisted private evidence -> uncertain, requires reconciliation
    if op is not None and op.execution_status in (
        FinalEvaluationExecutionStatus.RESERVED,
        FinalEvaluationExecutionStatus.RUNNING,
    ) and priv is None:
        if op.execution_status == FinalEvaluationExecutionStatus.RUNNING:
            claim = op.execution_claim
            if claim is None:
                detail_msg = (
                    f"Operation {op.evaluation_op_id!r} halted in RUNNING without durable claim evidence; "
                    "fails closed pending operator investigation"
                )
            elif claim.operator_inactivity_confirmed and claim.claim_state == FinalExecutionClaimState.FENCED_OUT:
                detail_msg = (
                    f"Operation {op.evaluation_op_id!r} halted in RUNNING with operator inactivity confirmed; "
                    "ready for conservative UNKNOWN reconciliation without retry or refund"
                )
            else:
                detail_msg = (
                    f"Operation {op.evaluation_op_id!r} is RUNNING under execution claim {claim.claim_state.value}; "
                    "reconciliation blocked until worker inactivity is operator-confirmed"
                )
        else:
            detail_msg = (
                f"Operation {op.evaluation_op_id!r} halted in {op.execution_status.value} without private evidence; "
                "explicit reconciliation required without automatic retry or refund"
            )
        return MockFinalRecoveryReport(
            campaign_id=cid,
            lifecycle_state=state,
            requires_explicit_reconciliation=True,
            recovered_projection_from_private=False,
            recovered_terminal_decision_from_public=False,
            allowance_consumed_or_locked=True,
            safe_to_reserve_new_evaluation=False,
            authorization_id=auth.authorization_id if auth else None,
            evaluation_op_id=op.evaluation_op_id,
            public_result_id=None,
            approval_id=None,
            message=detail_msg,
        )

    # Boundary 8: Private persisted without public projection -> recoverable without reevaluation
    if priv is not None and pub is None:
        return MockFinalRecoveryReport(
            campaign_id=cid,
            lifecycle_state=state,
            requires_explicit_reconciliation=True,
            recovered_projection_from_private=False,
            recovered_terminal_decision_from_public=False,
            allowance_consumed_or_locked=True,
            safe_to_reserve_new_evaluation=False,
            authorization_id=priv.authorization_id,
            evaluation_op_id=priv.evaluation_op_id,
            public_result_id=None,
            approval_id=None,
            message=(
                f"Private result {priv.private_result_id!r} exists without public projection; "
                "reconcile to complete projection without reevaluation"
            ),
        )

    # Boundary 9: Public projected without terminal decision -> recoverable without reevaluation
    if pub is not None and dec is None:
        return MockFinalRecoveryReport(
            campaign_id=cid,
            lifecycle_state=state,
            requires_explicit_reconciliation=True,
            recovered_projection_from_private=False,
            recovered_terminal_decision_from_public=False,
            allowance_consumed_or_locked=True,
            safe_to_reserve_new_evaluation=False,
            authorization_id=pub.authorization_id,
            evaluation_op_id=pub.evaluation_op_id,
            public_result_id=pub.public_result_id,
            approval_id=None,
            message=(
                f"Public result {pub.public_result_id!r} exists without terminal decision; "
                "reconcile to finalize terminal state without reevaluation"
            ),
        )

    safe_new, advisory_reason = is_authorization_eligible_for_new_reservation(
        repo,
        blocked_integrity=camp.blocked_integrity,
        lifecycle_state=state,
        auth=auth,
        operation=op,
        allowance_locked=allowance_locked,
    )
    msg = advisory_reason if advisory_reason is not None else f"Phase 11 state {state.value} is consistent"
    return MockFinalRecoveryReport(
        campaign_id=cid,
        lifecycle_state=state,
        requires_explicit_reconciliation=False,
        recovered_projection_from_private=False,
        recovered_terminal_decision_from_public=False,
        allowance_consumed_or_locked=allowance_locked,
        safe_to_reserve_new_evaluation=safe_new,
        authorization_id=auth.authorization_id if auth else None,
        evaluation_op_id=op.evaluation_op_id if op else None,
        public_result_id=pub.public_result_id if pub else None,
        approval_id=app.approval_id if app else None,
        message=msg,
    )


def _synthesize_interrupted_private_record(op: MockFinalOperationRecord) -> MockPrivateFinalEvaluationRecord:
    now = utc_now_iso()
    req = op.request
    seed = canonical_json_sha256({
        "evaluation_op_id": op.evaluation_op_id,
        "status": FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN.value,
    })
    pid = f"fpriv-{seed[:16]}"
    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "private_result_schema_version": FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "synthetic_final_execution_completed": False,
        "private_result_id": pid,
        "evaluation_op_id": op.evaluation_op_id,
        "authorization_id": req.authorization_id,
        "campaign_id": req.campaign_id,
        "freeze_id": req.freeze_id,
        "freeze_digest": req.freeze_digest,
        "selected_experiment_id": req.selected_experiment_id,
        "selected_attempt": req.selected_attempt,
        "artifact_sha256": req.artifact_sha256,
        "provenance_sha256": req.provenance_sha256,
        "baseline_experiment_id": req.baseline_experiment_id,
        "baseline_attempt": req.baseline_attempt,
        "baseline_artifact_sha256": req.baseline_artifact_sha256,
        "baseline_provenance_sha256": req.baseline_provenance_sha256,
        "synthetic_holdout_id": req.synthetic_holdout_id,
        "synthetic_final_protocol_version": req.synthetic_final_protocol_version,
        "synthetic_final_policy_version": req.synthetic_final_policy_version,
        "execution_status": FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN,
        "verdict": None,
        "feedback_codes": ("SYNTHETIC_EXECUTION_INTERRUPTED_RECONCILED",),
        "synthetic_diagnostic_metrics": {},
        "synthetic_audit_ref": f"mock-final-reconcile:{op.evaluation_op_id}",
        "error_code": "FINAL_EVAL_INTERRUPTED_OR_UNKNOWN",
        "error_summary": "Recovered uncertain execution without reevaluation; allowance locked",
        "evaluated_at_utc": now,
    }
    digest = compute_private_result_digest(pre_hash)
    return MockPrivateFinalEvaluationRecord.model_validate({**pre_hash, "private_result_digest": digest})


def reconcile_final_approval_operation(
    repo: FinalApprovalRepository,
    campaign_id: str,
    *,
    now_utc: datetime | None = None,
) -> MockFinalRecoveryReport:
    """Conservatively reconcile interrupted Phase 11 execution or incomplete projection without reevaluation."""

    cid = validate_identifier(campaign_id)
    now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
    op = repo.get_operation(cid)
    priv = repo.get_private_result(cid)
    pub = repo.get_public_result(cid)
    dec = repo.get_terminal_decision(cid)

    recovered_pub = False
    recovered_dec = False

    if isinstance(op, LegacyMockFinalOperationRecord) and priv is None:
        if op.execution_status == FinalEvaluationExecutionStatus.RUNNING:
            raise FinalExecutionOwnershipError(
                f"Operation {op.evaluation_op_id!r} is RUNNING without durable execution claim evidence; failing closed"
            )
        raise FinalExecutionOwnershipError(
            f"Legacy 1.5.0 operation {op.evaluation_op_id!r} in state {op.execution_status.value} "
            "lacks authoritative 1.6.0 holdout lineage/claim; failing closed without reevaluation or refund"
        )

    if op is not None and priv is None:
        if op.execution_status == FinalEvaluationExecutionStatus.RUNNING:
            claim = repo.get_execution_claim(cid)
            if claim is None:
                raise FinalExecutionOwnershipError(
                    f"Operation {op.evaluation_op_id!r} is RUNNING without durable execution claim evidence; failing closed"
                )
            claim = verify_execution_claim_integrity(
                claim,
                expected_op_id=op.evaluation_op_id,
                expected_campaign_id=cid,
            )
            clock_anomaly_reason: str | None = None
            with repo.backend.write_transaction() as conn:
                _, clock_anomaly_reason = repo._check_and_advance_clock_in_tx(
                    conn,
                    campaign_id=cid,
                    now_dt=now_dt,
                    min_monotonic_ts=(
                        ("execution_claim.claimed_at_utc", claim.claimed_at_utc),
                        ("execution_claim.heartbeat_at_utc", claim.heartbeat_at_utc),
                    ),
                )
            if clock_anomaly_reason is not None:
                raise ClockAnomalyError(clock_anomaly_reason)
            if (
                not claim.operator_inactivity_confirmed
                or claim.claim_state != FinalExecutionClaimState.FENCED_OUT
            ):
                raise FinalExecutionOwnershipError(
                    f"Refusing premature reconciliation of active RUNNING operation {op.evaluation_op_id!r}: "
                    "worker inactivity is not operator-confirmed (lease expiry alone does not establish inactivity)"
                )
        elif op.execution_status != FinalEvaluationExecutionStatus.RESERVED:
            raise FinalEvaluationError(
                f"Operation {op.evaluation_op_id!r} is in state {op.execution_status.value} without private evidence"
            )
        interrupted_priv = _synthesize_interrupted_private_record(op)
        priv = repo.persist_private_result_atomically(
            private_result=interrupted_priv,
            allow_from_reserved=True,
        )

    if priv is not None and pub is None:
        pub, created_pub = repo.persist_public_projection_atomically(campaign_id=cid)
        recovered_pub = created_pub

    if pub is not None and dec is None:
        dec, app, created_dec = repo.persist_terminal_decision_atomically(campaign_id=cid)
        recovered_dec = created_dec
    else:
        usability = repo.assess_approved_reference_usability(cid)
        app = usability.approved_reference

    camp = repo.campaign_registry.get_campaign(cid)
    auth = repo.get_active_authorization(cid)
    if auth is not None and not isinstance(auth, LegacyMockFinalAuthorization):
        verify_authorization_integrity(auth)
    if priv is not None:
        verify_private_result_integrity(priv)
    if pub is not None:
        verify_public_result_integrity(pub, private_result=priv)
    if dec is not None:
        verify_decision_integrity(dec)

    usability_after = repo.assess_approved_reference_usability(cid)
    invalidated_after = camp.blocked_integrity or (
        usability_after.historical_approval_present and not usability_after.currently_usable
    )
    state = derive_final_approval_lifecycle_state(
        authorization=auth,
        operation=repo.get_operation(cid),
        public_result=pub,
        decision=dec,
        approved_reference=app,
        blocked_integrity=invalidated_after,
    )
    return MockFinalRecoveryReport(
        campaign_id=cid,
        lifecycle_state=state,
        requires_explicit_reconciliation=False,
        recovered_projection_from_private=recovered_pub,
        recovered_terminal_decision_from_public=recovered_dec,
        allowance_consumed_or_locked=(op is not None),
        safe_to_reserve_new_evaluation=False,
        authorization_id=auth.authorization_id if auth else None,
        evaluation_op_id=op.evaluation_op_id if op else None,
        public_result_id=pub.public_result_id if pub else None,
        approval_id=app.approval_id if app else None,
        message=f"Reconciled Phase 11 state to {state.value} without reevaluation or allowance refund",
    )
