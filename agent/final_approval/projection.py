"""Private-to-public projection, MockApprovedReference, and terminal decision builders (Sections 22-24)."""

from __future__ import annotations

from agent.errors import FinalProjectionError
from agent.final_approval.lifecycle import outcome_to_lifecycle_state
from agent.final_approval.models import (
    FINAL_DECISION_SCHEMA_VERSION,
    FINAL_PUBLIC_RESULT_SCHEMA_VERSION,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluationVerdict,
    MOCK_APPROVED_REFERENCE_SCHEMA_VERSION,
    MockApprovedReference,
    MockFinalApprovalDecision,
    MockFinalAuthorization,
    MockPrivateFinalEvaluationRecord,
    MockPublicFinalEvaluationResult,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_approved_reference_digest,
    compute_final_decision_digest,
    compute_public_result_digest,
)
from agent.final_approval.verification import verify_private_result_integrity
from agent.registry import utc_now_iso
from agent.selection.models import FrozenChampionRecord, canonical_json_sha256


def map_execution_to_terminal_outcome(
    execution_status: FinalEvaluationExecutionStatus,
    verdict: FinalEvaluationVerdict | None,
) -> FinalApprovalOutcome:
    mapping = {
        (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.PASS): FinalApprovalOutcome.MOCK_FINAL_APPROVED,
        (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.FAIL): FinalApprovalOutcome.MOCK_FINAL_REJECTED,
        (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.INCONCLUSIVE): FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE,
        (FinalEvaluationExecutionStatus.FAILED, None): FinalApprovalOutcome.MOCK_FINAL_FAILED,
        (FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN, None): FinalApprovalOutcome.MOCK_FINAL_UNKNOWN,
    }
    outcome = mapping.get((execution_status, verdict))
    if outcome is None:
        raise FinalProjectionError(
            f"Unsupported (execution_status={execution_status!r}, verdict={verdict!r}) mapping"
        )
    return outcome


def project_public_result(
    private_result: MockPrivateFinalEvaluationRecord,
    *,
    projected_at_utc: str | None = None,
) -> MockPublicFinalEvaluationResult:
    """Derive minimal public MockPublicFinalEvaluationResult from verified private evidence.

    Explicitly excludes synthetic_diagnostic_metrics, error_summary/raw exceptions, and private paths.
    """

    checked_priv = verify_private_result_integrity(private_result)
    outcome = map_execution_to_terminal_outcome(checked_priv.execution_status, checked_priv.verdict)
    pub_seed = canonical_json_sha256({
        "evaluation_op_id": checked_priv.evaluation_op_id,
        "private_result_digest": checked_priv.private_result_digest,
        "terminal_outcome": outcome.value,
    })
    ts = projected_at_utc or utc_now_iso()
    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "public_result_schema_version": FINAL_PUBLIC_RESULT_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "synthetic_final_execution_completed": (
            checked_priv.execution_status == FinalEvaluationExecutionStatus.COMPLETED
        ),
        "public_result_id": f"fpub-{pub_seed[:16]}",
        "private_result_id": checked_priv.private_result_id,
        "private_result_digest": checked_priv.private_result_digest,
        "campaign_id": checked_priv.campaign_id,
        "authorization_id": checked_priv.authorization_id,
        "evaluation_op_id": checked_priv.evaluation_op_id,
        "freeze_id": checked_priv.freeze_id,
        "freeze_digest": checked_priv.freeze_digest,
        "selected_experiment_id": checked_priv.selected_experiment_id,
        "selected_attempt": checked_priv.selected_attempt,
        "artifact_sha256": checked_priv.artifact_sha256,
        "provenance_sha256": checked_priv.provenance_sha256,
        "synthetic_holdout_id": checked_priv.synthetic_holdout_id,
        "synthetic_final_protocol_version": checked_priv.synthetic_final_protocol_version,
        "synthetic_final_policy_version": checked_priv.synthetic_final_policy_version,
        "execution_status": checked_priv.execution_status,
        "verdict": checked_priv.verdict,
        "terminal_outcome": outcome,
        "feedback_codes": checked_priv.feedback_codes,
        "audit_ref": checked_priv.synthetic_audit_ref,
        "evaluated_at_utc": checked_priv.evaluated_at_utc,
        "projected_at_utc": ts,
    }
    digest = compute_public_result_digest(pre_hash)
    return MockPublicFinalEvaluationResult.model_validate({**pre_hash, "public_result_digest": digest})


def build_mock_approved_reference(
    *,
    freeze: FrozenChampionRecord,
    authorization: MockFinalAuthorization,
    public_result: MockPublicFinalEvaluationResult,
    approved_at_utc: str | None = None,
) -> MockApprovedReference:
    """Create immutable MockApprovedReference strictly when COMPLETED + PASS -> MOCK_FINAL_APPROVED."""

    if (
        public_result.execution_status != FinalEvaluationExecutionStatus.COMPLETED
        or public_result.verdict != FinalEvaluationVerdict.PASS
        or public_result.terminal_outcome != FinalApprovalOutcome.MOCK_FINAL_APPROVED
    ):
        raise FinalProjectionError(
            "MockApprovedReference may ONLY be created for COMPLETED + PASS -> MOCK_FINAL_APPROVED"
        )
    ts = approved_at_utc or utc_now_iso()
    seed = canonical_json_sha256({
        "freeze_digest": freeze.freeze_digest,
        "authorization_digest": authorization.authorization_digest,
        "public_result_digest": public_result.public_result_digest,
    })
    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "approval_schema_version": MOCK_APPROVED_REFERENCE_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "synthetic_final_execution_completed": True,
        "approval_id": f"mappr-{seed[:16]}",
        "campaign_id": freeze.campaign_id,
        "authorization_id": authorization.authorization_id,
        "evaluation_op_id": public_result.evaluation_op_id,
        "freeze_id": freeze.freeze_id,
        "freeze_digest": freeze.freeze_digest,
        "selected_experiment_id": freeze.selected_experiment_id,
        "selected_model_type": freeze.selected_model_type,
        "selected_attempt": freeze.selected_attempt,
        "selected_artifact_id": freeze.selected_artifact_id,
        "artifact_sha256": freeze.artifact_sha256,
        "provenance_sha256": freeze.provenance_sha256,
        "baseline_experiment_id": freeze.baseline_experiment_id,
        "baseline_model_type": freeze.baseline_model_type,
        "baseline_attempt": freeze.baseline_attempt,
        "baseline_artifact_id": freeze.baseline_artifact_id,
        "baseline_artifact_sha256": freeze.baseline_artifact_sha256,
        "baseline_provenance_sha256": freeze.baseline_provenance_sha256,
        "public_result_id": public_result.public_result_id,
        "public_result_digest": public_result.public_result_digest,
        "synthetic_holdout_id": authorization.synthetic_holdout_id,
        "canonical_holdout_id": authorization.canonical_holdout_id,
        "synthetic_dataset_lineage": authorization.synthetic_dataset_lineage,
        "synthetic_final_protocol_version": authorization.synthetic_final_protocol_version,
        "synthetic_final_policy_version": authorization.synthetic_final_policy_version,
        "terminal_outcome": FinalApprovalOutcome.MOCK_FINAL_APPROVED,
        "approved_at_utc": ts,
    }
    digest = compute_approved_reference_digest(pre_hash)
    return MockApprovedReference.model_validate({**pre_hash, "approval_digest": digest})


def build_final_approval_decision(
    *,
    freeze: FrozenChampionRecord,
    public_result: MockPublicFinalEvaluationResult,
    approved_reference: MockApprovedReference | None = None,
    decided_at_utc: str | None = None,
) -> MockFinalApprovalDecision:
    """Construct Agent terminal decision record bound to verified public result (and optional approval ref)."""

    tstate = outcome_to_lifecycle_state(public_result.terminal_outcome)
    if public_result.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED:
        if approved_reference is None:
            raise FinalProjectionError("MOCK_FINAL_APPROVED requires verified MockApprovedReference")
    elif approved_reference is not None:
        raise FinalProjectionError(
            f"Non-approved outcome {public_result.terminal_outcome.value} must not carry MockApprovedReference"
        )
    ts = decided_at_utc or utc_now_iso()
    seed = canonical_json_sha256({
        "campaign_id": freeze.campaign_id,
        "public_result_digest": public_result.public_result_digest,
        "approval_digest": approved_reference.approval_digest if approved_reference else None,
    })
    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "decision_schema_version": FINAL_DECISION_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "synthetic_final_execution_completed": public_result.synthetic_final_execution_completed,
        "decision_id": f"fdec-{seed[:16]}",
        "campaign_id": freeze.campaign_id,
        "freeze_id": freeze.freeze_id,
        "freeze_digest": freeze.freeze_digest,
        "terminal_state": tstate,
        "terminal_outcome": public_result.terminal_outcome,
        "authorization_id": public_result.authorization_id,
        "evaluation_op_id": public_result.evaluation_op_id,
        "public_result_id": public_result.public_result_id,
        "public_result_digest": public_result.public_result_digest,
        "approval_id": approved_reference.approval_id if approved_reference else None,
        "approval_digest": approved_reference.approval_digest if approved_reference else None,
        "requires_reconciliation": (
            public_result.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_UNKNOWN
        ),
        "reconciliation_reason": (
            "Interrupted or uncertain synthetic evaluation requires operator inspection; allowance remains locked"
            if public_result.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_UNKNOWN
            else None
        ),
        "decided_at_utc": ts,
    }
    digest = compute_final_decision_digest(pre_hash)
    return MockFinalApprovalDecision.model_validate({**pre_hash, "decision_digest": digest})
