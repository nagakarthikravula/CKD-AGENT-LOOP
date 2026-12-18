"""Phase 11 request and atomic one-time reservation builders."""

from __future__ import annotations

from agent.final_approval.models import (
    FINAL_EVALUATION_REQUEST_SCHEMA_VERSION,
    FINAL_RESERVATION_SCHEMA_VERSION,
    MockFinalAuthorization,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_final_request_digest,
    compute_final_reservation_digest,
)
from agent.registry import utc_now_iso
from agent.selection.models import canonical_json_sha256
from shared.validators import validate_identifier


def build_final_evaluation_request(
    authorization: MockFinalAuthorization,
) -> MockFinalEvaluationRequest:
    """Construct canonical MockFinalEvaluationRequest strictly from verified authorization."""

    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "request_schema_version": FINAL_EVALUATION_REQUEST_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "authorization_id": authorization.authorization_id,
        "campaign_id": authorization.campaign_id,
        "freeze_id": authorization.freeze_id,
        "freeze_digest": authorization.freeze_digest,
        "selected_experiment_id": authorization.selected_experiment_id,
        "selected_attempt": authorization.selected_attempt,
        "selected_artifact_id": authorization.selected_artifact_id,
        "artifact_sha256": authorization.artifact_sha256,
        "provenance_sha256": authorization.provenance_sha256,
        "baseline_experiment_id": authorization.baseline_experiment_id,
        "baseline_attempt": authorization.baseline_attempt,
        "baseline_artifact_id": authorization.baseline_artifact_id,
        "baseline_artifact_sha256": authorization.baseline_artifact_sha256,
        "baseline_provenance_sha256": authorization.baseline_provenance_sha256,
        "dataset_fingerprint": authorization.dataset_fingerprint,
        "split_manifest_id": authorization.split_manifest_id,
        "handover_digest": authorization.handover_digest,
        "plan_digest": authorization.plan_digest,
        "evidence_set_digest": authorization.evidence_set_digest,
        "selection_digest": authorization.selection_digest,
        "synthetic_holdout_id": authorization.synthetic_holdout_id,
        "canonical_holdout_id": authorization.canonical_holdout_id,
        "synthetic_dataset_lineage": authorization.synthetic_dataset_lineage,
        "allowance_key": authorization.allowance_key,
        "synthetic_final_protocol_version": authorization.synthetic_final_protocol_version,
        "synthetic_final_policy_version": authorization.synthetic_final_policy_version,
    }
    digest = compute_final_request_digest(pre_hash)
    return MockFinalEvaluationRequest.model_validate({**pre_hash, "request_digest": digest})


def build_final_evaluation_reservation(
    request: MockFinalEvaluationRequest,
    *,
    evaluation_op_id: str | None = None,
    reserved_at_utc: str | None = None,
) -> MockFinalEvaluationReservation:
    """Build durable atomic reservation bound to request_digest and holdout allowance."""

    op_seed = canonical_json_sha256({
        "authorization_id": request.authorization_id,
        "request_digest": request.request_digest,
    })
    op_id = validate_identifier(evaluation_op_id) if evaluation_op_id is not None else f"finalop-{op_seed[:16]}"
    ts = reserved_at_utc or utc_now_iso()
    pre_hash = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "reservation_schema_version": FINAL_RESERVATION_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "evaluation_op_id": op_id,
        "allowance_key": request.allowance_key,
        "authorization_id": request.authorization_id,
        "campaign_id": request.campaign_id,
        "freeze_id": request.freeze_id,
        "freeze_digest": request.freeze_digest,
        "synthetic_holdout_id": request.synthetic_holdout_id,
        "canonical_holdout_id": request.canonical_holdout_id,
        "synthetic_dataset_lineage": request.synthetic_dataset_lineage,
        "synthetic_final_protocol_version": request.synthetic_final_protocol_version,
        "synthetic_final_policy_version": request.synthetic_final_policy_version,
        "request_digest": request.request_digest,
        "reserved_at_utc": ts,
    }
    digest = compute_final_reservation_digest(pre_hash)
    return MockFinalEvaluationReservation.model_validate({**pre_hash, "reservation_digest": digest})
