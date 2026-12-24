"""Pure Phase 10 selection precedence & decision builder."""

from __future__ import annotations

import uuid

from agent.registry import utc_now_iso
from agent.selection.eligibility import evaluate_candidate_eligibility
from agent.selection.models import (
    CandidateEligibilityDecision,
    CandidateEvidenceState,
    ExpectedEvaluationPlan,
    NormalizedValidationEvidence,
    SELECTION_POLICY_VERSION,
    SYNTHETIC_VALIDATION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionDecisionRecord,
    SelectionInputSnapshot,
    SelectionOutcomeStatus,
    SyntheticEvidenceSetRecord,
    canonical_json_sha256,
)
from agent.selection.ranking import build_selection_rationale, rank_eligible_candidates


def evaluate_selection_decision(
    *,
    snapshot: SelectionInputSnapshot,
    plan: ExpectedEvaluationPlan | None,
    evidence_set: SyntheticEvidenceSetRecord | None,
    feedback_by_experiment: dict[str, NormalizedValidationEvidence],
    campaign_blocked_integrity: bool,
    has_unresolved_recovery: bool,
    existing_freeze_present: bool,
    created_at_utc: str | None = None,
) -> SelectionDecisionRecord:
    """Evaluate 6-level deterministic Phase 10 selection precedence into a SelectionDecisionRecord."""

    # Always derive baseline exclusion explicitly too so baseline never slips into selection
    baseline_decision = evaluate_candidate_eligibility(
        snapshot.baseline_candidate,
        snapshot=snapshot,
        plan=plan,
        evidence_set=evidence_set,
        feedback=feedback_by_experiment.get(snapshot.baseline_candidate.experiment_id),
        campaign_blocked_integrity=campaign_blocked_integrity,
    )
    opt_decisions = [
        evaluate_candidate_eligibility(
            c,
            snapshot=snapshot,
            plan=plan,
            evidence_set=evidence_set,
            feedback=feedback_by_experiment.get(c.experiment_id),
            campaign_blocked_integrity=campaign_blocked_integrity,
        )
        for c in snapshot.optimized_candidates
    ]
    all_decisions: tuple[CandidateEligibilityDecision, ...] = tuple(
        sorted((baseline_decision, *opt_decisions), key=lambda d: d.experiment_id)
    )

    plan_es_conflict = False
    if plan is not None:
        if (
            plan.campaign_id != snapshot.campaign_id
            or plan.handover_digest != snapshot.handover_digest
            or plan.closure_id != snapshot.closure_id
            or plan.dataset_fingerprint != snapshot.dataset_fingerprint
            or plan.split_manifest_id != snapshot.split_manifest_id
            or plan.selection_policy_version != SELECTION_POLICY_VERSION
            or plan.synthetic_validation_policy_version != SYNTHETIC_VALIDATION_POLICY_VERSION
            or not plan.synthetic
            or plan.production_approved
        ):
            plan_es_conflict = True
        if evidence_set is not None and (
            evidence_set.evaluation_plan_id != plan.plan_id
            or evidence_set.plan_digest != plan.plan_digest
            or evidence_set.handover_digest != plan.handover_digest
            or evidence_set.expected_experiment_ids != plan.expected_experiment_ids
        ):
            plan_es_conflict = True
    elif evidence_set is not None:
        # Historical/orphan evidence set without immutable evaluation plan violates invariant!
        plan_es_conflict = True

    any_integrity_conflict = (
        campaign_blocked_integrity
        or plan_es_conflict
        or any(d.integrity_conflict for d in all_decisions)
    )

    eligible_candidates: list[SelectionCandidateEvidence] = []
    eligible_ids = {d.experiment_id for d in opt_decisions if d.eligible}
    for c in snapshot.optimized_candidates:
        if c.experiment_id in eligible_ids:
            eligible_candidates.append(c)

    now = created_at_utc or utc_now_iso()
    plan_id = plan.plan_id if plan is not None else f"pending-plan-{snapshot.closure_id[:16]}"
    plan_digest = plan.plan_digest if plan is not None else ("0" * 64)
    es_id = evidence_set.evidence_set_id if evidence_set is not None else f"pending-{snapshot.closure_id}"
    es_digest = evidence_set.evidence_set_digest if evidence_set is not None else ("0" * 64)

    # Precedence 1: Integrity or identity conflict
    if any_integrity_conflict:
        outcome = SelectionOutcomeStatus.BLOCKED_INTEGRITY
        sel_id = f"sel-{snapshot.closure_id[:16]}-blocked"
        payload = {
            "campaign_id": snapshot.campaign_id,
            "evaluation_plan_id": plan_id,
            "plan_digest": plan_digest,
            "evidence_set_id": es_id,
            "evidence_set_digest": es_digest,
            "handover_digest": snapshot.handover_digest,
            "selection_policy_version": SELECTION_POLICY_VERSION,
            "selection_outcome": outcome.value,
            "decisions": [d.model_dump(mode="json") for d in all_decisions],
        }
        return SelectionDecisionRecord(
            selection_id=sel_id,
            campaign_id=snapshot.campaign_id,
            handover_package_id=snapshot.handover_package_id,
            handover_digest=snapshot.handover_digest,
            evaluation_plan_id=plan_id,
            plan_digest=plan_digest,
            evidence_set_id=es_id,
            evidence_set_digest=es_digest,
            selection_outcome=outcome,
            eligible_count=0,
            excluded_count=len(all_decisions),
            eligibility_decisions=all_decisions,
            ranked_candidates=(),
            rationale=None,
            selection_digest=canonical_json_sha256(payload),
            created_at_utc=now,
        )

    # Precedence 2: Unresolved execution or persistence uncertainty
    if has_unresolved_recovery:
        outcome = SelectionOutcomeStatus.BLOCKED_INVALID_HANDOVER
        sel_id = f"sel-{snapshot.closure_id[:16]}-unresolved"
        payload = {
            "campaign_id": snapshot.campaign_id,
            "evaluation_plan_id": plan_id,
            "plan_digest": plan_digest,
            "evidence_set_id": es_id,
            "evidence_set_digest": es_digest,
            "handover_digest": snapshot.handover_digest,
            "selection_policy_version": SELECTION_POLICY_VERSION,
            "selection_outcome": outcome.value,
        }
        return SelectionDecisionRecord(
            selection_id=sel_id,
            campaign_id=snapshot.campaign_id,
            handover_package_id=snapshot.handover_package_id,
            handover_digest=snapshot.handover_digest,
            evaluation_plan_id=plan_id,
            plan_digest=plan_digest,
            evidence_set_id=es_id,
            evidence_set_digest=es_digest,
            selection_outcome=outcome,
            eligible_count=0,
            excluded_count=len(all_decisions),
            eligibility_decisions=all_decisions,
            ranked_candidates=(),
            rationale=None,
            selection_digest=canonical_json_sha256(payload),
            created_at_utc=now,
        )

    # Precedence 4: Missing plan, incomplete/open synthetic evidence set, or missing required baseline feedback
    missing_baseline_fb = (
        plan is not None
        and plan.require_baseline_validation_feedback
        and snapshot.baseline_candidate.experiment_id not in feedback_by_experiment
    )
    missing_expected = (
        plan is None
        or evidence_set is None
        or not evidence_set.is_closed
        or missing_baseline_fb
        or any(
            d.evidence_state == CandidateEvidenceState.AWAITING_FEEDBACK
            and d.experiment_id in evidence_set.expected_experiment_ids
            for d in opt_decisions
        )
    )
    if missing_expected:
        outcome = SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE
        sel_id = f"sel-{snapshot.closure_id[:16]}-pending"
        payload = {
            "campaign_id": snapshot.campaign_id,
            "evaluation_plan_id": plan_id,
            "plan_digest": plan_digest,
            "evidence_set_id": es_id,
            "evidence_set_digest": es_digest,
            "handover_digest": snapshot.handover_digest,
            "selection_policy_version": SELECTION_POLICY_VERSION,
            "selection_outcome": outcome.value,
            "decisions": [d.model_dump(mode="json") for d in all_decisions],
        }
        return SelectionDecisionRecord(
            selection_id=sel_id,
            campaign_id=snapshot.campaign_id,
            handover_package_id=snapshot.handover_package_id,
            handover_digest=snapshot.handover_digest,
            evaluation_plan_id=plan_id,
            plan_digest=plan_digest,
            evidence_set_id=es_id,
            evidence_set_digest=es_digest,
            selection_outcome=outcome,
            eligible_count=0,
            excluded_count=len(all_decisions),
            eligibility_decisions=all_decisions,
            ranked_candidates=(),
            rationale=None,
            selection_digest=canonical_json_sha256(payload),
            created_at_utc=now,
        )

    # Precedence 5: Evidence set complete, 0 eligible candidates -> NO_ELIGIBLE_CHAMPION
    ranked = rank_eligible_candidates(eligible_candidates)
    if not ranked:
        rationale = build_selection_rationale(
            ranked_candidates=(),
            excluded_decisions=all_decisions,
            evidence_set_id=es_id,
            handover_digest=snapshot.handover_digest,
        )
        digest = canonical_json_sha256({
            "campaign_id": snapshot.campaign_id,
            "evaluation_plan_id": plan_id,
            "plan_digest": plan_digest,
            "evidence_set_id": es_id,
            "evidence_set_digest": es_digest,
            "handover_digest": snapshot.handover_digest,
            "selection_policy_version": SELECTION_POLICY_VERSION,
            "synthetic_validation_policy_version": SYNTHETIC_VALIDATION_POLICY_VERSION,
            "selection_outcome": SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION.value,
            "rationale_digest": rationale.rationale_digest,
        })
        return SelectionDecisionRecord(
            selection_id=f"sel-{digest[:16]}",
            campaign_id=snapshot.campaign_id,
            handover_package_id=snapshot.handover_package_id,
            handover_digest=snapshot.handover_digest,
            evaluation_plan_id=plan_id,
            plan_digest=plan_digest,
            evidence_set_id=es_id,
            evidence_set_digest=es_digest,
            selection_outcome=SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION,
            eligible_count=0,
            excluded_count=len(all_decisions),
            eligibility_decisions=all_decisions,
            ranked_candidates=(),
            rationale=rationale,
            selection_digest=digest,
            created_at_utc=now,
        )

    # Precedence 6: Ranked champion selected
    winner = ranked[0]
    winner_fb = feedback_by_experiment[winner.experiment_id]
    excluded = tuple(d for d in all_decisions if not d.eligible)
    rationale = build_selection_rationale(
        ranked_candidates=ranked,
        excluded_decisions=excluded,
        evidence_set_id=es_id,
        handover_digest=snapshot.handover_digest,
    )
    outcome = (
        SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN
        if existing_freeze_present
        else SelectionOutcomeStatus.CHAMPION_SELECTED
    )
    digest = canonical_json_sha256({
        "campaign_id": snapshot.campaign_id,
        "evaluation_plan_id": plan_id,
        "plan_digest": plan_digest,
        "evidence_set_id": es_id,
        "evidence_set_digest": es_digest,
        "handover_digest": snapshot.handover_digest,
        "selection_policy_version": SELECTION_POLICY_VERSION,
        "synthetic_validation_policy_version": SYNTHETIC_VALIDATION_POLICY_VERSION,
        "selected_experiment_id": winner.experiment_id,
        "selected_attempt": winner.attempt,
        "selected_artifact_sha256": winner.artifact_sha256,
        "selected_provenance_sha256": winner.provenance_sha256,
        "validation_eval_id": winner_fb.validation_eval_id,
        "feedback_evidence_digest": winner_fb.evidence_digest,
        "rationale_digest": rationale.rationale_digest,
    })
    return SelectionDecisionRecord(
        selection_id=f"sel-{digest[:16]}",
        campaign_id=snapshot.campaign_id,
        handover_package_id=snapshot.handover_package_id,
        handover_digest=snapshot.handover_digest,
        evaluation_plan_id=plan_id,
        plan_digest=plan_digest,
        evidence_set_id=es_id,
        evidence_set_digest=es_digest,
        selection_outcome=outcome,
        eligible_count=len(ranked),
        excluded_count=len(excluded),
        eligibility_decisions=all_decisions,
        ranked_candidates=ranked,
        selected_experiment_id=winner.experiment_id,
        selected_attempt=winner.attempt,
        selected_artifact_id=winner.artifact_id,
        selected_artifact_sha256=winner.artifact_sha256,
        selected_provenance_sha256=winner.provenance_sha256,
        validation_eval_id=winner_fb.validation_eval_id,
        feedback_evidence_digest=winner_fb.evidence_digest,
        rationale=rationale,
        selection_digest=digest,
        created_at_utc=now,
    )
