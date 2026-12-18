"""Strict Phase 10 candidate eligibility derivation and evidence identity verification."""

from __future__ import annotations

import math

from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.models import (
    CandidateEligibilityDecision,
    CandidateEvidenceState,
    ExpectedEvaluationPlan,
    NormalizedValidationEvidence,
    SELECTION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionInputSnapshot,
    SyntheticEvaluationStatus,
    SyntheticEvidenceSetRecord,
    SyntheticValidationFeedback,
    SyntheticValidationVerdict,
    ValidationFeedbackAdapter,
    compute_synthetic_feedback_digest,
)
from shared.validators import validate_sha256


def verify_feedback_matches_candidate_and_snapshot(
    evidence: NormalizedValidationEvidence,
    candidate: SelectionCandidateEvidence,
    snapshot: SelectionInputSnapshot,
) -> tuple[bool, tuple[str, ...]]:
    """Verify exact 11-field evidence binding against candidate & closed handover snapshot."""

    reasons: list[str] = []
    if not evidence.synthetic:
        reasons.append("NON_SYNTHETIC_OR_INVALID_FEEDBACK_DIGEST")
    if evidence.campaign_id != snapshot.campaign_id:
        reasons.append("CAMPAIGN_IDENTITY_MISMATCH")
    if evidence.experiment_id != candidate.experiment_id:
        reasons.append("EXPERIMENT_IDENTITY_MISMATCH")
    if evidence.attempt != candidate.attempt:
        reasons.append("ATTEMPT_NUMBER_MISMATCH")
    if evidence.artifact_id != candidate.artifact_id:
        reasons.append("ARTIFACT_IDENTITY_MISMATCH")
    if evidence.artifact_sha256 != candidate.artifact_sha256:
        reasons.append("ARTIFACT_CHECKSUM_MISMATCH")
    if evidence.provenance_sha256 != candidate.provenance_sha256:
        reasons.append("PROVENANCE_CHECKSUM_MISMATCH")
    if evidence.dataset_fingerprint != snapshot.dataset_fingerprint:
        reasons.append("DATASET_FINGERPRINT_MISMATCH")
    if evidence.split_manifest_id != snapshot.split_manifest_id:
        reasons.append("SPLIT_MANIFEST_MISMATCH")
    if evidence.handover_digest != snapshot.handover_digest:
        reasons.append("HANDOVER_DIGEST_MISMATCH")
    if evidence.policy_version != snapshot.synthetic_validation_policy_version:
        reasons.append("VALIDATION_POLICY_VERSION_MISMATCH")
    return (len(reasons) == 0), tuple(reasons)


def validate_feedback_pre_ingestion(
    feedback: SyntheticValidationFeedback,
    snapshot: SelectionInputSnapshot,
    *,
    plan: ExpectedEvaluationPlan | None = None,
    adapter: ValidationFeedbackAdapter,
) -> tuple[NormalizedValidationEvidence, SelectionCandidateEvidence]:
    """Validate strict synthetic feedback contract, digest, immutable plan membership, and binding before persistence."""

    from agent.errors import SelectionEvidenceError

    if plan is None:
        raise SelectionEvidenceError(
            "Immutable ExpectedEvaluationPlan must exist before synthetic validation feedback can be ingested"
        )
    if (
        plan.campaign_id != snapshot.campaign_id
        or plan.handover_digest != snapshot.handover_digest
        or plan.dataset_fingerprint != snapshot.dataset_fingerprint
        or plan.split_manifest_id != snapshot.split_manifest_id
        or plan.synthetic_validation_policy_version != snapshot.synthetic_validation_policy_version
    ):
        raise SelectionEvidenceError(
            "Persisted ExpectedEvaluationPlan disagrees with verified SelectionInputSnapshot"
        )

    checked = SyntheticValidationFeedback.model_validate(feedback.model_dump())
    expected_digest = compute_synthetic_feedback_digest(checked)
    if expected_digest != checked.feedback_evidence_digest:
        raise SelectionEvidenceError(
            "SyntheticValidationFeedback self-digest mismatch (feedback_evidence_digest)"
        )

    normalized = adapter.normalize(checked)

    allowed_ids = set(plan.expected_experiment_ids)
    if plan.require_baseline_validation_feedback:
        allowed_ids.add(plan.baseline_binding.experiment_id)
    if normalized.experiment_id not in allowed_ids:
        raise SelectionEvidenceError(
            f"Candidate {normalized.experiment_id!r} is outside fixed ExpectedEvaluationPlan membership"
        )

    planned_bindings = {b.experiment_id: b for b in plan.expected_candidates}
    if plan.require_baseline_validation_feedback:
        planned_bindings[plan.baseline_binding.experiment_id] = plan.baseline_binding
    plan_binding = planned_bindings.get(normalized.experiment_id)
    if plan_binding is None or (
        normalized.attempt != plan_binding.attempt
        or normalized.artifact_id != plan_binding.artifact_id
        or normalized.artifact_sha256 != plan_binding.artifact_sha256
        or normalized.provenance_sha256 != plan_binding.provenance_sha256
    ):
        raise SelectionEvidenceError(
            f"Feedback disagrees with ExpectedEvaluationPlan execution/artifact binding for {normalized.experiment_id!r}"
        )

    all_cands = (snapshot.baseline_candidate, *snapshot.optimized_candidates)
    cand = next((c for c in all_cands if c.experiment_id == normalized.experiment_id), None)
    if cand is None:
        raise SelectionEvidenceError(
            f"Feedback references unknown candidate {normalized.experiment_id!r} not in verified handover"
        )

    ok, mismatch_reasons = verify_feedback_matches_candidate_and_snapshot(
        normalized, cand, snapshot
    )
    if not ok:
        raise SelectionEvidenceError(
            f"Synthetic feedback identity/checksum binding failed: {', '.join(mismatch_reasons)}"
        )
    return normalized, cand


def evaluate_candidate_eligibility(
    candidate: SelectionCandidateEvidence,
    *,
    snapshot: SelectionInputSnapshot,
    evidence_set: SyntheticEvidenceSetRecord | None,
    feedback: NormalizedValidationEvidence | None,
    campaign_blocked_integrity: bool,
    plan: ExpectedEvaluationPlan | None = None,
) -> CandidateEligibilityDecision:
    """Derive per-candidate eligibility deterministically without trusting caller flags."""

    # Dummy baseline is ALWAYS excluded regardless of any synthetic feedback or AUROC
    if candidate.model_type == "dummy_prior" or candidate.category == ExperimentCategory.BASELINE:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.NOT_IN_EVALUATION_SET,
            eligible=False,
            reason_codes=("BASELINE_EXCLUDED_DUMMY_PRIOR",),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id if feedback is not None else None,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if campaign_blocked_integrity:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.REJECTED_INTEGRITY,
            eligible=False,
            reason_codes=("CAMPAIGN_INTEGRITY_BLOCKED",),
            integrity_conflict=True,
            validation_eval_id=feedback.validation_eval_id if feedback is not None else None,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    # Verify structural candidate evidence
    structural_reasons: list[str] = []
    if candidate.logical_state != LogicalExperimentState.SUCCEEDED:
        structural_reasons.append("TRAINING_NOT_SUCCEEDED")
    if (
        candidate.metrics is None
        or not math.isfinite(candidate.metrics.oof_auroc)
    ):
        structural_reasons.append("MISSING_PRIMARY_OOF_AUROC")
    try:
        validate_sha256(candidate.artifact_sha256)
        validate_sha256(candidate.provenance_sha256)
    except Exception:
        structural_reasons.append("INVALID_ARTIFACT_OR_PROVENANCE_CHECKSUM")

    if structural_reasons:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.NOT_IN_EVALUATION_SET,
            eligible=False,
            reason_codes=tuple(structural_reasons),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id if feedback is not None else None,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if plan is None:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.AWAITING_FEEDBACK,
            eligible=False,
            reason_codes=("EVALUATION_PLAN_NOT_CREATED",),
            integrity_conflict=False,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if candidate.experiment_id not in plan.expected_experiment_ids:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.NOT_IN_EVALUATION_SET,
            eligible=False,
            reason_codes=("CANDIDATE_NOT_IN_EVALUATION_PLAN",),
            integrity_conflict=False,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if evidence_set is None:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.AWAITING_FEEDBACK,
            eligible=False,
            reason_codes=("EVIDENCE_SET_NOT_DEFINED",),
            integrity_conflict=False,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if candidate.experiment_id not in evidence_set.expected_experiment_ids:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.NOT_IN_EVALUATION_SET,
            eligible=False,
            reason_codes=("CANDIDATE_NOT_IN_EVALUATION_SET",),
            integrity_conflict=False,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if feedback is None:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.AWAITING_FEEDBACK,
            eligible=False,
            reason_codes=("AWAITING_SYNTHETIC_FEEDBACK",),
            integrity_conflict=False,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    ok_bind, mismatch_reasons = verify_feedback_matches_candidate_and_snapshot(
        feedback, candidate, snapshot
    )
    if not ok_bind:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.REJECTED_INTEGRITY,
            eligible=False,
            reason_codes=mismatch_reasons,
            integrity_conflict=True,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if not evidence_set.is_closed:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.EVALUATED_TERMINAL,
            eligible=False,
            reason_codes=("EVIDENCE_SET_NOT_CLOSED",),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    # Strict status + verdict + indication checks (never allow PASS from non-COMPLETED status)
    if feedback.evaluation_status != SyntheticEvaluationStatus.COMPLETED:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.EVALUATED_TERMINAL,
            eligible=False,
            reason_codes=(f"EVALUATION_STATUS_{feedback.evaluation_status.value}",),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if feedback.verdict == SyntheticValidationVerdict.FAIL:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.EVALUATED_TERMINAL,
            eligible=False,
            reason_codes=("VALIDATION_VERDICT_FAIL",),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    if feedback.verdict == SyntheticValidationVerdict.INCONCLUSIVE:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.EVALUATED_TERMINAL,
            eligible=False,
            reason_codes=("VALIDATION_VERDICT_INCONCLUSIVE",),
            integrity_conflict=False,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    # Verdict == PASS and status == COMPLETED: must also agree with eligible_indication == True
    if not feedback.eligible_indication:
        return CandidateEligibilityDecision(
            experiment_id=candidate.experiment_id,
            attempt=candidate.attempt,
            model_type=candidate.model_type,
            category=candidate.category,
            evidence_state=CandidateEvidenceState.REJECTED_INTEGRITY,
            eligible=False,
            reason_codes=("INCONSISTENT_PASS_AND_ELIGIBLE_INDICATION_FALSE",),
            integrity_conflict=True,
            validation_eval_id=feedback.validation_eval_id,
            selection_policy_version=SELECTION_POLICY_VERSION,
        )

    return CandidateEligibilityDecision(
        experiment_id=candidate.experiment_id,
        attempt=candidate.attempt,
        model_type=candidate.model_type,
        category=candidate.category,
        evidence_state=CandidateEvidenceState.EVALUATED_TERMINAL,
        eligible=True,
        reason_codes=("ELIGIBLE_SYNTHETIC_PASS",),
        integrity_conflict=False,
        validation_eval_id=feedback.validation_eval_id,
        selection_policy_version=SELECTION_POLICY_VERSION,
    )
