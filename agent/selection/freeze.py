"""Immutable synthetic champion freeze builder."""

from __future__ import annotations

from agent.errors import ChampionFreezeConflictError
from agent.registry import utc_now_iso
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FREEZE_DIGEST_ALGORITHM,
    FREEZE_DIGEST_SCOPE,
    FREEZE_INTENT_SCHEMA_VERSION,
    FREEZE_SCHEMA_VERSION,
    FrozenChampionRecord,
    SELECTION_POLICY_VERSION,
    SYNTHETIC_VALIDATION_POLICY_VERSION,
    SelectionDecisionRecord,
    SelectionInputSnapshot,
    SelectionOutcomeStatus,
    SyntheticEvidenceSetRecord,
    compute_freeze_digest,
    compute_freeze_intent_digest,
)
from shared.constants import DECISION_THRESHOLD


def build_frozen_champion_record(
    *,
    snapshot: SelectionInputSnapshot,
    plan: ExpectedEvaluationPlan,
    evidence_set: SyntheticEvidenceSetRecord,
    selection: SelectionDecisionRecord,
    frozen_at_utc: str | None = None,
) -> FrozenChampionRecord:
    """Construct immutable FrozenChampionRecord binding complete freeze intent & canonical freeze_digest."""

    if selection.selection_outcome not in (
        SelectionOutcomeStatus.CHAMPION_SELECTED,
        SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN,
    ):
        raise ChampionFreezeConflictError(
            f"Cannot freeze champion from selection outcome {selection.selection_outcome.value}"
        )
    if (
        selection.selected_experiment_id is None
        or selection.selected_attempt is None
        or selection.selected_artifact_id is None
        or selection.selected_artifact_sha256 is None
        or selection.selected_provenance_sha256 is None
        or selection.validation_eval_id is None
        or selection.feedback_evidence_digest is None
        or selection.rationale is None
        or not selection.ranked_candidates
    ):
        raise ChampionFreezeConflictError("SelectionDecisionRecord lacks required selected candidate evidence")

    winner = selection.ranked_candidates[0]
    if winner.experiment_id != selection.selected_experiment_id:
        raise ChampionFreezeConflictError("Selected candidate mismatch inside SelectionDecisionRecord")
    if (
        winner.experiment_id == snapshot.baseline_candidate.experiment_id
        or winner.model_type == "dummy_prior"
    ):
        raise ChampionFreezeConflictError("dummy_prior baseline can never be frozen as champion")

    winner_cand = next(
        (c for c in snapshot.optimized_candidates if c.experiment_id == winner.experiment_id),
        None,
    )
    if winner_cand is None:
        raise ChampionFreezeConflictError("Selected candidate signature missing from snapshot")

    base = snapshot.baseline_candidate
    ts = frozen_at_utc or utc_now_iso()
    intent_fields = {
        "freeze_intent_schema_version": FREEZE_INTENT_SCHEMA_VERSION,
        "freeze_schema_version": FREEZE_SCHEMA_VERSION,
        "campaign_id": snapshot.campaign_id,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_performed": False,
        "final_evaluation_authorized": False,
        "closure_id": snapshot.closure_id,
        "handover_package_id": snapshot.handover_package_id,
        "handover_digest": snapshot.handover_digest,
        "evaluation_plan_id": plan.plan_id,
        "plan_digest": plan.plan_digest,
        "evidence_set_id": evidence_set.evidence_set_id,
        "evidence_set_digest": evidence_set.evidence_set_digest,
        "selection_id": selection.selection_id,
        "selection_digest": selection.selection_digest,
        "selection_policy_version": SELECTION_POLICY_VERSION,
        "synthetic_validation_policy_version": SYNTHETIC_VALIDATION_POLICY_VERSION,
        "evaluation_protocol_version": snapshot.evaluation_protocol_version,
        "training_protocol_version": snapshot.training_protocol_version,
        "dataset_fingerprint": snapshot.dataset_fingerprint,
        "split_manifest_id": snapshot.split_manifest_id,
        "decision_threshold": DECISION_THRESHOLD,
        "selected_experiment_id": selection.selected_experiment_id,
        "selected_model_type": winner.model_type,
        "selected_attempt": selection.selected_attempt,
        "selected_experiment_signature": winner_cand.experiment_signature,
        "selected_artifact_id": selection.selected_artifact_id,
        "artifact_sha256": selection.selected_artifact_sha256,
        "provenance_sha256": selection.selected_provenance_sha256,
        "validation_eval_id": selection.validation_eval_id,
        "feedback_evidence_digest": selection.feedback_evidence_digest,
        "rationale_digest": selection.rationale.rationale_digest,
        "baseline_experiment_id": base.experiment_id,
        "baseline_model_type": base.model_type,
        "baseline_attempt": base.attempt,
        "baseline_experiment_signature": base.experiment_signature,
        "baseline_artifact_id": base.artifact_id,
        "baseline_artifact_sha256": base.artifact_sha256,
        "baseline_provenance_sha256": base.provenance_sha256,
    }
    intent_digest = compute_freeze_intent_digest(intent_fields)
    pre_hash_fields = {
        **intent_fields,
        "freeze_digest_algorithm": FREEZE_DIGEST_ALGORITHM,
        "freeze_digest_scope": FREEZE_DIGEST_SCOPE,
        "freeze_id": f"freeze-{intent_digest[:16]}",
        "freeze_intent_digest": intent_digest,
        "frozen_at_utc": ts,
    }
    freeze_digest = compute_freeze_digest(pre_hash_fields)
    return FrozenChampionRecord.model_validate(
        {**pre_hash_fields, "freeze_digest": freeze_digest}
    )
