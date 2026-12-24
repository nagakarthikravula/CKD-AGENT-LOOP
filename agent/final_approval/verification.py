"""Canonical digest and cross-record lineage verification helpers for Phase 11."""

from __future__ import annotations

from agent.errors import FinalAuthorizationError, FinalExecutionOwnershipError, FinalProjectionError
import hmac
from agent.final_approval.models import (
    FINAL_AUTHORIZATION_SCHEMA_VERSION,
    FINAL_DECISION_SCHEMA_VERSION,
    FINAL_EVALUATION_REQUEST_SCHEMA_VERSION,
    FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
    FINAL_PUBLIC_RESULT_SCHEMA_VERSION,
    FINAL_RESERVATION_SCHEMA_VERSION,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalExecutionClaimState,
    MOCK_APPROVED_REFERENCE_SCHEMA_VERSION,
    MockApprovedReference,
    MockFinalApprovalDecision,
    MockFinalAuthorization,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    MockFinalExecutionClaim,
    MockFinalOperationRecord,
    MockPrivateFinalEvaluationRecord,
    MockPublicFinalEvaluationResult,
    compute_authorization_digest,
    compute_authorization_intent_digest,
    compute_approved_reference_digest,
    compute_execution_claim_digest,
    compute_execution_claim_intent_digest,
    compute_final_decision_digest,
    compute_final_request_digest,
    compute_final_reservation_digest,
    compute_holdout_allowance_key,
    compute_private_result_digest,
    compute_public_result_digest,
)
from agent.selection.models import ExpectedEvaluationPlan, FrozenChampionRecord, SelectionDecisionRecord


def _assert_non_approval_flags(obj: object, *, label: str) -> None:
    if (
        getattr(obj, "execution_mode", None) != "mock"
        or getattr(obj, "synthetic", None) is not True
        or getattr(obj, "production_approved", None) is not False
        or getattr(obj, "clinical_approved", None) is not False
        or getattr(obj, "final_evaluation_authorized", None) is not False
        or getattr(obj, "final_evaluation_performed", None) is not False
    ):
        raise FinalProjectionError(f"{label} violates mandatory synthetic non-approval invariants")


def verify_authorization_integrity(
    auth: MockFinalAuthorization,
    *,
    freeze: FrozenChampionRecord | None = None,
) -> MockFinalAuthorization:
    """Verify MockFinalAuthorization canonical digests, flags, and optional freeze correspondence."""

    checked = MockFinalAuthorization.model_validate(auth.model_dump())
    _assert_non_approval_flags(checked, label="MockFinalAuthorization")
    if checked.authorization_schema_version != FINAL_AUTHORIZATION_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockFinalAuthorization schema version")

    expected_allowance_key = compute_holdout_allowance_key(
        checked.canonical_holdout_id,
        synthetic_dataset_lineage=checked.synthetic_dataset_lineage,
    )
    if checked.allowance_key != expected_allowance_key:
        raise FinalProjectionError("MockFinalAuthorization allowance_key mismatch")

    exp_intent = compute_authorization_intent_digest(checked)
    if not hmac.compare_digest(exp_intent, checked.authorization_intent_digest):
        raise FinalProjectionError("MockFinalAuthorization authorization_intent_digest tampered")

    exp_digest = compute_authorization_digest(checked)
    if not hmac.compare_digest(exp_digest, checked.authorization_digest):
        raise FinalProjectionError("MockFinalAuthorization authorization_digest tampered")

    if freeze is not None:
        pairs = (
            ("campaign_id", freeze.campaign_id, checked.campaign_id),
            ("freeze_id", freeze.freeze_id, checked.freeze_id),
            ("freeze_digest", freeze.freeze_digest, checked.freeze_digest),
            ("freeze_intent_digest", freeze.freeze_intent_digest, checked.freeze_intent_digest),
            ("selected_experiment_id", freeze.selected_experiment_id, checked.selected_experiment_id),
            ("selected_model_type", freeze.selected_model_type, checked.selected_model_type),
            ("selected_attempt", freeze.selected_attempt, checked.selected_attempt),
            ("selected_experiment_signature", freeze.selected_experiment_signature, checked.selected_experiment_signature),
            ("selected_artifact_id", freeze.selected_artifact_id, checked.selected_artifact_id),
            ("artifact_sha256", freeze.artifact_sha256, checked.artifact_sha256),
            ("provenance_sha256", freeze.provenance_sha256, checked.provenance_sha256),
            ("baseline_experiment_id", freeze.baseline_experiment_id, checked.baseline_experiment_id),
            ("baseline_model_type", freeze.baseline_model_type, checked.baseline_model_type),
            ("baseline_attempt", freeze.baseline_attempt, checked.baseline_attempt),
            ("baseline_experiment_signature", freeze.baseline_experiment_signature, checked.baseline_experiment_signature),
            ("baseline_artifact_id", freeze.baseline_artifact_id, checked.baseline_artifact_id),
            ("baseline_artifact_sha256", freeze.baseline_artifact_sha256, checked.baseline_artifact_sha256),
            ("baseline_provenance_sha256", freeze.baseline_provenance_sha256, checked.baseline_provenance_sha256),
            ("dataset_fingerprint", freeze.dataset_fingerprint, checked.dataset_fingerprint),
            ("split_manifest_id", freeze.split_manifest_id, checked.split_manifest_id),
            ("handover_digest", freeze.handover_digest, checked.handover_digest),
            ("plan_digest", freeze.plan_digest, checked.plan_digest),
            ("evidence_set_digest", freeze.evidence_set_digest, checked.evidence_set_digest),
            ("selection_digest", freeze.selection_digest, checked.selection_digest),
        )
        for field_name, exp_v, got_v in pairs:
            if exp_v != got_v:
                raise FinalAuthorizationError(
                    f"Authorization {field_name} disagrees with FrozenChampionRecord"
                )

    return checked


def verify_evaluation_request_integrity(
    request: MockFinalEvaluationRequest,
    *,
    authorization: MockFinalAuthorization | None = None,
    freeze: FrozenChampionRecord | None = None,
) -> MockFinalEvaluationRequest:
    checked = MockFinalEvaluationRequest.model_validate(request.model_dump())
    _assert_non_approval_flags(checked, label="MockFinalEvaluationRequest")
    if checked.request_schema_version != FINAL_EVALUATION_REQUEST_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockFinalEvaluationRequest schema version")
    if not hmac.compare_digest(compute_final_request_digest(checked), checked.request_digest):
        raise FinalProjectionError("MockFinalEvaluationRequest request_digest tampered")

    if authorization is not None:
        for field_name in (
            "authorization_id",
            "campaign_id",
            "freeze_id",
            "freeze_digest",
            "selected_experiment_id",
            "selected_attempt",
            "selected_artifact_id",
            "artifact_sha256",
            "provenance_sha256",
            "baseline_experiment_id",
            "baseline_attempt",
            "baseline_artifact_id",
            "baseline_artifact_sha256",
            "baseline_provenance_sha256",
            "dataset_fingerprint",
            "split_manifest_id",
            "handover_digest",
            "plan_digest",
            "evidence_set_digest",
            "selection_digest",
            "synthetic_holdout_id",
            "canonical_holdout_id",
            "synthetic_dataset_lineage",
            "allowance_key",
            "synthetic_final_protocol_version",
            "synthetic_final_policy_version",
        ):
            if getattr(checked, field_name) != getattr(authorization, field_name):
                raise FinalProjectionError(
                    f"Evaluation request {field_name} disagrees with persisted authorization"
                )

    if freeze is not None:
        for field_name in (
            "campaign_id",
            "freeze_id",
            "freeze_digest",
            "selected_experiment_id",
            "selected_attempt",
            "selected_artifact_id",
            "artifact_sha256",
            "provenance_sha256",
            "baseline_experiment_id",
            "baseline_attempt",
            "baseline_artifact_id",
            "baseline_artifact_sha256",
            "baseline_provenance_sha256",
            "dataset_fingerprint",
            "split_manifest_id",
        ):
            if getattr(checked, field_name) != getattr(freeze, field_name):
                raise FinalProjectionError(
                    f"Evaluation request {field_name} disagrees with FrozenChampionRecord"
                )
    return checked


def verify_reservation_integrity(
    reservation: MockFinalEvaluationReservation,
    *,
    request: MockFinalEvaluationRequest | None = None,
    authorization: MockFinalAuthorization | None = None,
) -> MockFinalEvaluationReservation:
    checked = MockFinalEvaluationReservation.model_validate(reservation.model_dump())
    _assert_non_approval_flags(checked, label="MockFinalEvaluationReservation")
    if checked.reservation_schema_version != FINAL_RESERVATION_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockFinalEvaluationReservation schema version")
    if not hmac.compare_digest(compute_final_reservation_digest(checked), checked.reservation_digest):
        raise FinalProjectionError("MockFinalEvaluationReservation reservation_digest tampered")

    if request is not None:
        for field_name in (
            "allowance_key",
            "authorization_id",
            "campaign_id",
            "freeze_id",
            "freeze_digest",
            "synthetic_holdout_id",
            "canonical_holdout_id",
            "synthetic_dataset_lineage",
            "synthetic_final_protocol_version",
            "synthetic_final_policy_version",
            "request_digest",
        ):
            if getattr(checked, field_name) != getattr(request, field_name):
                raise FinalProjectionError(f"Reservation {field_name} disagrees with request")

    if authorization is not None and checked.authorization_id != authorization.authorization_id:
        raise FinalProjectionError("Reservation authorization_id disagrees with authorization")
    return checked


def verify_private_result_integrity(
    private_result: MockPrivateFinalEvaluationRecord,
    *,
    request: MockFinalEvaluationRequest | None = None,
    reservation: MockFinalEvaluationReservation | None = None,
) -> MockPrivateFinalEvaluationRecord:
    checked = MockPrivateFinalEvaluationRecord.model_validate(private_result.model_dump())
    _assert_non_approval_flags(checked, label="MockPrivateFinalEvaluationRecord")
    if checked.private_result_schema_version != FINAL_PRIVATE_RESULT_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockPrivateFinalEvaluationRecord schema version")
    if not hmac.compare_digest(compute_private_result_digest(checked), checked.private_result_digest):
        raise FinalProjectionError("MockPrivateFinalEvaluationRecord private_result_digest tampered")

    if request is not None:
        for field_name in (
            "authorization_id",
            "campaign_id",
            "freeze_id",
            "freeze_digest",
            "selected_experiment_id",
            "selected_attempt",
            "artifact_sha256",
            "provenance_sha256",
            "baseline_experiment_id",
            "baseline_attempt",
            "baseline_artifact_sha256",
            "baseline_provenance_sha256",
            "synthetic_holdout_id",
            "synthetic_final_protocol_version",
            "synthetic_final_policy_version",
        ):
            if getattr(checked, field_name) != getattr(request, field_name):
                raise FinalProjectionError(f"Private result {field_name} disagrees with request")

    if reservation is not None and checked.evaluation_op_id != reservation.evaluation_op_id:
        raise FinalProjectionError("Private result evaluation_op_id disagrees with reservation")
    return checked


def verify_public_result_integrity(
    public_result: MockPublicFinalEvaluationResult,
    *,
    private_result: MockPrivateFinalEvaluationRecord | None = None,
) -> MockPublicFinalEvaluationResult:
    checked = MockPublicFinalEvaluationResult.model_validate(public_result.model_dump())
    _assert_non_approval_flags(checked, label="MockPublicFinalEvaluationResult")
    if checked.public_result_schema_version != FINAL_PUBLIC_RESULT_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockPublicFinalEvaluationResult schema version")
    if not hmac.compare_digest(compute_public_result_digest(checked), checked.public_result_digest):
        raise FinalProjectionError("MockPublicFinalEvaluationResult public_result_digest tampered")

    if private_result is not None:
        verify_private_result_integrity(private_result)
        for field_name in (
            "private_result_id",
            "private_result_digest",
            "campaign_id",
            "authorization_id",
            "evaluation_op_id",
            "freeze_id",
            "freeze_digest",
            "selected_experiment_id",
            "selected_attempt",
            "artifact_sha256",
            "provenance_sha256",
            "synthetic_holdout_id",
            "synthetic_final_protocol_version",
            "synthetic_final_policy_version",
            "execution_status",
            "verdict",
            "feedback_codes",
            "evaluated_at_utc",
            "synthetic_final_execution_completed",
        ):
            if getattr(checked, field_name) != getattr(private_result, field_name):
                raise FinalProjectionError(
                    f"Public result {field_name} disagrees with verified private evidence"
                )
        if checked.audit_ref != private_result.synthetic_audit_ref:
            raise FinalProjectionError("Public result audit_ref disagrees with private synthetic_audit_ref")
    return checked


def verify_approved_reference_integrity(
    approved_ref: MockApprovedReference,
    *,
    public_result: MockPublicFinalEvaluationResult | None = None,
    authorization: MockFinalAuthorization | None = None,
    freeze: FrozenChampionRecord | None = None,
) -> MockApprovedReference:
    checked = MockApprovedReference.model_validate(approved_ref.model_dump())
    _assert_non_approval_flags(checked, label="MockApprovedReference")
    if checked.approval_schema_version != MOCK_APPROVED_REFERENCE_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockApprovedReference schema version")
    if checked.terminal_outcome != FinalApprovalOutcome.MOCK_FINAL_APPROVED:
        raise FinalProjectionError("MockApprovedReference must carry MOCK_FINAL_APPROVED")
    if not hmac.compare_digest(compute_approved_reference_digest(checked), checked.approval_digest):
        raise FinalProjectionError("MockApprovedReference approval_digest tampered")

    if public_result is not None:
        if (
            public_result.execution_status != FinalEvaluationExecutionStatus.COMPLETED
            or public_result.terminal_outcome != FinalApprovalOutcome.MOCK_FINAL_APPROVED
            or public_result.public_result_id != checked.public_result_id
            or public_result.public_result_digest != checked.public_result_digest
            or public_result.evaluation_op_id != checked.evaluation_op_id
        ):
            raise FinalProjectionError("MockApprovedReference disagrees with public result")

    if authorization is not None and (
        authorization.authorization_id != checked.authorization_id
        or authorization.synthetic_holdout_id != checked.synthetic_holdout_id
        or authorization.canonical_holdout_id != checked.canonical_holdout_id
        or authorization.synthetic_dataset_lineage != checked.synthetic_dataset_lineage
    ):
        raise FinalProjectionError("MockApprovedReference disagrees with authorization")

    if freeze is not None:
        for field_name in (
            "campaign_id",
            "freeze_id",
            "freeze_digest",
            "selected_experiment_id",
            "selected_model_type",
            "selected_attempt",
            "selected_artifact_id",
            "artifact_sha256",
            "provenance_sha256",
            "baseline_experiment_id",
            "baseline_model_type",
            "baseline_attempt",
            "baseline_artifact_id",
            "baseline_artifact_sha256",
            "baseline_provenance_sha256",
        ):
            if getattr(checked, field_name) != getattr(freeze, field_name):
                raise FinalProjectionError(
                    f"MockApprovedReference {field_name} disagrees with FrozenChampionRecord"
                )
    return checked


def verify_decision_integrity(decision: MockFinalApprovalDecision) -> MockFinalApprovalDecision:
    checked = MockFinalApprovalDecision.model_validate(decision.model_dump())
    _assert_non_approval_flags(checked, label="MockFinalApprovalDecision")
    if checked.decision_schema_version != FINAL_DECISION_SCHEMA_VERSION:
        raise FinalProjectionError("Unsupported MockFinalApprovalDecision schema version")
    if not hmac.compare_digest(compute_final_decision_digest(checked), checked.decision_digest):
        raise FinalProjectionError("MockFinalApprovalDecision decision_digest tampered")
    return checked


def verify_execution_claim_integrity(
    claim: MockFinalExecutionClaim,
    *,
    expected_op_id: str | None = None,
    expected_campaign_id: str | None = None,
) -> MockFinalExecutionClaim:
    """Verify canonical digests & binding on MockFinalExecutionClaim without trusting raw DB columns."""

    checked = MockFinalExecutionClaim.model_validate(claim.model_dump())
    exp_intent = compute_execution_claim_intent_digest(checked)
    if not hmac.compare_digest(exp_intent, checked.claim_intent_digest):
        raise FinalExecutionOwnershipError("MockFinalExecutionClaim claim_intent_digest tampered")
    exp_digest = compute_execution_claim_digest(checked)
    if not hmac.compare_digest(exp_digest, checked.claim_digest):
        raise FinalExecutionOwnershipError("MockFinalExecutionClaim claim_digest tampered")
    if expected_op_id is not None and checked.evaluation_op_id != expected_op_id:
        raise FinalExecutionOwnershipError("Execution claim evaluation_op_id mismatch")
    if expected_campaign_id is not None and checked.campaign_id != expected_campaign_id:
        raise FinalExecutionOwnershipError("Execution claim campaign_id mismatch")
    return checked


def verify_authoritative_execution_claim_binding(
    *,
    claim: MockFinalExecutionClaim | None,
    operation: MockFinalOperationRecord,
    allowed_claim_states: tuple[FinalExecutionClaimState, ...],
    require_claim: bool = True,
    require_inactivity_confirmed: bool | None = None,
    authorization: MockFinalAuthorization | None = None,
    private_result: MockPrivateFinalEvaluationRecord | None = None,
    public_result: MockPublicFinalEvaluationResult | None = None,
    decision: MockFinalApprovalDecision | None = None,
    approved_reference: MockApprovedReference | None = None,
) -> MockFinalExecutionClaim | None:
    """Verify authoritative operation + execution claim binding across lifecycle & publication boundaries."""

    checked_req = verify_evaluation_request_integrity(operation.request, authorization=authorization)
    checked_res = verify_reservation_integrity(
        operation.reservation, request=checked_req, authorization=authorization
    )
    if (
        operation.evaluation_op_id != checked_res.evaluation_op_id
        or operation.campaign_id != checked_req.campaign_id
        or operation.authorization_id != checked_req.authorization_id
        or operation.allowance_key != checked_res.allowance_key
        or operation.freeze_id != checked_req.freeze_id
    ):
        raise FinalExecutionOwnershipError("Operation record fields disagree with request/reservation")

    if authorization is not None and (
        operation.authorization_id != authorization.authorization_id
        or operation.campaign_id != authorization.campaign_id
        or operation.allowance_key != authorization.allowance_key
    ):
        raise FinalExecutionOwnershipError("Operation binding disagrees with authorization")

    checked_claim: MockFinalExecutionClaim | None = None
    if claim is None:
        if require_claim:
            raise FinalExecutionOwnershipError(
                f"Operation {operation.evaluation_op_id!r} requires authoritative persisted execution claim"
            )
        if operation.invocation_count != 0:
            raise FinalExecutionOwnershipError(
                f"Operation {operation.evaluation_op_id!r} has invocation_count={operation.invocation_count} without execution claim"
            )
        if operation.active_owner_token is not None or operation.fencing_token != 0 or operation.claim_state is not None:
            raise FinalExecutionOwnershipError(
                f"Operation {operation.evaluation_op_id!r} carries orphan claim metadata without persisted claim"
            )
    else:
        checked_claim = verify_execution_claim_integrity(
            claim,
            expected_op_id=operation.evaluation_op_id,
            expected_campaign_id=operation.campaign_id,
        )
        if checked_claim.claim_state not in allowed_claim_states:
            raise FinalExecutionOwnershipError(
                f"Execution claim state {checked_claim.claim_state.value!r} not permitted at boundary "
                f"(allowed={[s.value for s in allowed_claim_states]})"
            )
        if require_inactivity_confirmed is True and not checked_claim.operator_inactivity_confirmed:
            raise FinalExecutionOwnershipError("Execution claim lacks required operator inactivity confirmation")
        if require_inactivity_confirmed is False and checked_claim.operator_inactivity_confirmed:
            raise FinalExecutionOwnershipError("Fenced/inactivity-confirmed execution claim cannot authorize completion")
        if operation.invocation_count != 1:
            raise FinalExecutionOwnershipError(
                f"Claimed operation {operation.evaluation_op_id!r} has invalid invocation_count={operation.invocation_count}"
            )
        if operation.claim_state != checked_claim.claim_state:
            raise FinalExecutionOwnershipError("Operation claim_state disagrees with authoritative execution claim")
        if operation.fencing_token != checked_claim.fencing_token or checked_claim.fencing_token < 1:
            raise FinalExecutionOwnershipError("Operation fencing_token disagrees with authoritative execution claim")
        if checked_claim.claim_state == FinalExecutionClaimState.ACTIVE:
            if (
                operation.active_owner_token is None
                or not hmac.compare_digest(operation.active_owner_token, checked_claim.owner_token)
                or operation.execution_status != FinalEvaluationExecutionStatus.RUNNING
            ):
                raise FinalExecutionOwnershipError("Active execution claim disagrees with operation owner/status")
        elif operation.active_owner_token is not None:
            raise FinalExecutionOwnershipError("Non-ACTIVE execution claim must clear active_owner_token")

    if private_result is not None:
        verify_private_result_integrity(private_result, request=checked_req, reservation=checked_res)
        if private_result.execution_status != operation.execution_status:
            raise FinalProjectionError("Operation execution_status disagrees with persisted private evidence")
        if private_result.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
            if checked_claim is None or checked_claim.claim_state != FinalExecutionClaimState.COMPLETED:
                raise FinalExecutionOwnershipError(
                    "COMPLETED private result requires COMPLETED authoritative execution claim"
                )
            if checked_claim.operator_inactivity_confirmed:
                raise FinalExecutionOwnershipError("Inactivity-fenced claim cannot support COMPLETED private result")

    if public_result is not None and (
        public_result.evaluation_op_id != operation.evaluation_op_id
        or public_result.campaign_id != operation.campaign_id
        or public_result.authorization_id != operation.authorization_id
    ):
        raise FinalProjectionError("Public result disagrees with operation/claim identity")

    if decision is not None and (
        decision.evaluation_op_id != operation.evaluation_op_id
        or decision.campaign_id != operation.campaign_id
    ):
        raise FinalProjectionError("Terminal decision disagrees with operation/claim identity")

    if approved_reference is not None:
        if (
            checked_claim is None
            or checked_claim.claim_state != FinalExecutionClaimState.COMPLETED
            or checked_claim.operator_inactivity_confirmed
            or operation.execution_status != FinalEvaluationExecutionStatus.COMPLETED
            or operation.invocation_count != 1
        ):
            raise FinalExecutionOwnershipError(
                "Operational MockApprovedReference requires COMPLETED execution claim without inactivity fencing"
            )
        if (
            approved_reference.evaluation_op_id != checked_claim.evaluation_op_id
            or approved_reference.campaign_id != checked_claim.campaign_id
            or approved_reference.authorization_id != operation.authorization_id
        ):
            raise FinalExecutionOwnershipError("MockApprovedReference disagrees with execution claim binding")

    return checked_claim


def verify_operational_approval_lineage(
    *,
    freeze: FrozenChampionRecord,
    plan: ExpectedEvaluationPlan,
    selection: SelectionDecisionRecord,
    authorization: MockFinalAuthorization,
    private_result: MockPrivateFinalEvaluationRecord,
    public_result: MockPublicFinalEvaluationResult,
    decision: MockFinalApprovalDecision,
    approved_reference: MockApprovedReference,
    operation: MockFinalOperationRecord | None = None,
    execution_claim: MockFinalExecutionClaim | None = None,
) -> MockApprovedReference:
    """Verify complete end-to-end authoritative approval lineage including execution claim binding."""

    if operation is None or execution_claim is None:
        raise FinalExecutionOwnershipError(
            "Operational approval lineage verification requires authoritative operation and execution claim evidence"
        )
    if plan.campaign_id != freeze.campaign_id or plan.plan_digest != freeze.plan_digest:
        raise FinalProjectionError("ExpectedEvaluationPlan disagrees with FrozenChampionRecord")
    if (
        selection.campaign_id != freeze.campaign_id
        or selection.selection_id != freeze.selection_id
        or selection.selection_digest != freeze.selection_digest
        or selection.selected_experiment_id != freeze.selected_experiment_id
    ):
        raise FinalProjectionError("SelectionDecisionRecord disagrees with FrozenChampionRecord")

    verify_authorization_integrity(authorization, freeze=freeze)
    verify_private_result_integrity(private_result)
    verify_public_result_integrity(public_result, private_result=private_result)
    verify_decision_integrity(decision)
    verify_authoritative_execution_claim_binding(
        claim=execution_claim,
        operation=operation,
        allowed_claim_states=(FinalExecutionClaimState.COMPLETED,),
        require_claim=True,
        require_inactivity_confirmed=False,
        authorization=authorization,
        private_result=private_result,
        public_result=public_result,
        decision=decision,
        approved_reference=approved_reference,
    )
    if (
        decision.campaign_id != freeze.campaign_id
        or decision.freeze_id != freeze.freeze_id
        or decision.freeze_digest != freeze.freeze_digest
        or decision.public_result_id != public_result.public_result_id
        or decision.public_result_digest != public_result.public_result_digest
        or decision.approval_id != approved_reference.approval_id
        or decision.approval_digest != approved_reference.approval_digest
    ):
        raise FinalProjectionError("Terminal decision disagrees with operational approval lineage")

    return verify_approved_reference_integrity(
        approved_reference,
        public_result=public_result,
        authorization=authorization,
        freeze=freeze,
    )
