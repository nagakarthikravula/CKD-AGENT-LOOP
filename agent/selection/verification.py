"""Handover snapshot extraction and immutable freeze integrity verification for Phase 10."""

from __future__ import annotations

import hmac
from typing import TYPE_CHECKING

from agent.errors import (
    ChampionFreezeIntegrityError,
    IntegrityIncidentError,
    SelectionHandoverError,
)
from agent.registry import CampaignRegistry
from agent.registry_models import AttemptState, ExperimentCategory, LogicalExperimentState
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FREEZE_INTENT_SCHEMA_VERSION,
    FREEZE_SCHEMA_VERSION,
    FrozenChampionRecord,
    SELECTION_POLICY_VERSION,
    SYNTHETIC_VALIDATION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionDecisionRecord,
    SelectionInputSnapshot,
    SelectionMetricEvidence,
    SyntheticEvidenceSetRecord,
    canonical_json_sha256,
    compute_freeze_digest,
    compute_freeze_intent_digest,
)
from shared.schemas import CandidateExecutionStatus, revalidate_candidate_result

if TYPE_CHECKING:
    from agent.optimization.study_manager import OptunaStudyManager
    from agent.optimization.trial_registry import OptunaTrialRegistry
    from agent.orchestration.models import DevelopmentCandidateSummary, DevelopmentHandoverPackage


def _extract_candidate_evidence(
    campaign_registry: CampaignRegistry,
    campaign_id: str,
    summary: DevelopmentCandidateSummary,
) -> SelectionCandidateEvidence:
    attempts = [
        a
        for a in campaign_registry.list_execution_attempts(campaign_id)
        if a.experiment_id == summary.experiment_id
    ]
    if summary.logical_state == LogicalExperimentState.FAILED:
        last_att = attempts[-1] if attempts else None
        return SelectionCandidateEvidence(
            experiment_id=summary.experiment_id,
            model_type=summary.model_type,
            category=summary.category,
            logical_state=summary.logical_state,
            attempt=last_att.attempt if last_att is not None else max(1, summary.attempts_count),
            artifact_id=summary.artifact_id or "failed-no-artifact",
            artifact_uri=summary.artifact_uri or "none",
            artifact_sha256="0" * 64,
            provenance_sha256=summary.provenance_sha256 or ("0" * 64),
            experiment_signature=summary.experiment_signature,
            metrics=None,
        )

    completed_att = next(
        (
            a
            for a in reversed(attempts)
            if a.attempt_state == AttemptState.COMPLETED
            and a.trainer_status == CandidateExecutionStatus.SUCCESS
        ),
        None,
    )
    if completed_att is None:
        raise SelectionHandoverError(
            f"Succeeded handover candidate {summary.experiment_id!r} lacks completed registry attempt"
        )

    persisted = campaign_registry.load_persisted_outcome(completed_att.reservation_id)
    if persisted is None or persisted.candidate_result is None:
        raise SelectionHandoverError(
            f"Succeeded candidate {summary.experiment_id!r} lacks persisted CandidateResult outcome"
        )
    cand = revalidate_candidate_result(persisted.candidate_result)
    if (
        cand.status != CandidateExecutionStatus.SUCCESS
        or cand.cv_metrics is None
        or cand.cv_metrics.auroc is None
        or cand.artifact_manifest is None
    ):
        raise SelectionHandoverError(
            f"Persisted CandidateResult for {summary.experiment_id!r} is incomplete"
        )
    if (
        cand.artifact_manifest.artifact_id != summary.artifact_id
        or cand.artifact_manifest.provenance_sha256 != summary.provenance_sha256
    ):
        raise IntegrityIncidentError(
            f"Persisted artifact/provenance disagrees with handover summary for {summary.experiment_id!r}"
        )

    metrics = SelectionMetricEvidence(
        oof_auroc=float(cand.cv_metrics.auroc),
        average_precision=(
            float(cand.cv_metrics.average_precision)
            if cand.cv_metrics.average_precision is not None
            else None
        ),
        brier_score=(
            float(cand.cv_metrics.brier_score)
            if cand.cv_metrics.brier_score is not None
            else None
        ),
        recall=(
            float(cand.cv_metrics.recall)
            if cand.cv_metrics.recall is not None
            else None
        ),
        fold_auroc_std=(
            float(cand.cv_summary.auroc_std)
            if cand.cv_summary is not None and cand.cv_summary.auroc_std is not None
            else None
        ),
    )
    return SelectionCandidateEvidence(
        experiment_id=summary.experiment_id,
        model_type=summary.model_type,
        category=summary.category,
        logical_state=summary.logical_state,
        attempt=completed_att.attempt,
        artifact_id=cand.artifact_manifest.artifact_id,
        artifact_uri=cand.artifact_manifest.artifact_uri,
        artifact_sha256=cand.artifact_manifest.artifact_sha256,
        provenance_sha256=cand.artifact_manifest.provenance_sha256,
        experiment_signature=summary.experiment_signature,
        metrics=metrics,
    )


def build_verified_selection_snapshot(
    handover: DevelopmentHandoverPackage,
    *,
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry | None = None,
    study_manager: OptunaStudyManager | None = None,
) -> SelectionInputSnapshot:
    """Verify DevelopmentHandoverPackage end-to-end against registry/Optuna and build snapshot."""

    from agent.optimization.trial_registry import OptunaTrialRegistry
    from agent.orchestration.handover import verify_development_handover_integrity

    treg = trial_registry or OptunaTrialRegistry(campaign_registry)
    try:
        pkg = verify_development_handover_integrity(
            handover,
            campaign_registry=campaign_registry,
            trial_registry=treg,
            study_manager=study_manager,
        )
    except IntegrityIncidentError:
        raise
    except Exception as exc:
        raise SelectionHandoverError(
            f"Handover prerequisite verification failed: {exc}"
        ) from exc

    if pkg.execution_mode != "mock" or not pkg.synthetic:
        raise SelectionHandoverError("Phase 10 requires strictly synthetic mock handover")
    if (
        pkg.production_approved
        or pkg.champion_frozen
        or pkg.official_validation_performed
        or pkg.final_evaluation_authorized
        or pkg.final_evaluation_performed
    ):
        raise IntegrityIncidentError(
            "Handover illegally asserts production/champion/validation/final approval flags"
        )

    camp = campaign_registry.get_campaign(pkg.campaign_id)
    if camp.blocked_integrity:
        raise IntegrityIncidentError(
            f"Campaign is blocked by integrity incident: {camp.integrity_block_reason}"
        )
    if not camp.optimization_closed:
        raise SelectionHandoverError("Campaign optimization is not permanently closed")

    recovery = campaign_registry.assess_recovery(pkg.campaign_id)
    if recovery.requires_explicit_operator_recovery:
        raise SelectionHandoverError("Unresolved execution recovery prevents selection")

    base_ev = _extract_candidate_evidence(campaign_registry, pkg.campaign_id, pkg.baseline_summary)
    if base_ev.category != ExperimentCategory.BASELINE or base_ev.logical_state != LogicalExperimentState.SUCCEEDED:
        raise SelectionHandoverError("Baseline candidate evidence must exist and have SUCCEEDED")

    opt_summaries = sorted(
        (*pkg.succeeded_optimized_candidates, *(c for c in pkg.failed_candidates_summaries if c.category == ExperimentCategory.OPTIMIZED)),
        key=lambda c: c.experiment_id,
    )
    opt_ev = tuple(
        _extract_candidate_evidence(campaign_registry, pkg.campaign_id, s)
        for s in opt_summaries
    )

    ev_digest = canonical_json_sha256({
        "handover_digest": pkg.handover_digest,
        "closure_id": pkg.closure_record.closure_id,
        "baseline": base_ev.model_dump(mode="json"),
        "optimized": [c.model_dump(mode="json") for c in opt_ev],
        "selection_policy_version": SELECTION_POLICY_VERSION,
        "synthetic_validation_policy_version": SYNTHETIC_VALIDATION_POLICY_VERSION,
    })

    return SelectionInputSnapshot(
        snapshot_id=f"selsnap-{pkg.closure_record.closure_id}",
        campaign_id=pkg.campaign_id,
        handover_package_id=pkg.package_id,
        handover_digest=pkg.handover_digest,
        closure_id=pkg.closure_record.closure_id,
        policy_sha256=pkg.policy_sha256,
        dataset_fingerprint=pkg.dataset_fingerprint,
        split_manifest_id=pkg.split_manifest_id,
        evaluation_protocol_version=pkg.evaluation_protocol_version,
        training_protocol_version=pkg.training_protocol_version,
        selection_policy_version=SELECTION_POLICY_VERSION,
        synthetic_validation_policy_version=SYNTHETIC_VALIDATION_POLICY_VERSION,
        baseline_candidate=base_ev,
        optimized_candidates=opt_ev,
        selection_evidence_digest=ev_digest,
    )


def verify_freeze_integrity(
    freeze_record: FrozenChampionRecord,
    *,
    campaign_registry: CampaignRegistry | None = None,
) -> FrozenChampionRecord:
    """Verify FrozenChampionRecord canonical SHA-256, non-approval invariants, and optional durable DB match.

    NOTE: Checksum verification establishes internal integrity against accidental/post-hoc corruption,
    NOT cryptographic producer authentication (which remains Member 3's runtime responsibility).
    """

    try:
        checked = FrozenChampionRecord.model_validate(
            freeze_record.model_dump(mode="json")
            if isinstance(freeze_record, FrozenChampionRecord)
            else freeze_record
        )
    except Exception as exc:
        raise ChampionFreezeIntegrityError(
            f"Malformed or incompatible FrozenChampionRecord: {exc}"
        ) from exc

    if (
        checked.freeze_schema_version != FREEZE_SCHEMA_VERSION
        or checked.freeze_intent_schema_version != FREEZE_INTENT_SCHEMA_VERSION
    ):
        raise ChampionFreezeIntegrityError(
            f"Unsupported freeze schema version {checked.freeze_schema_version!r}/{checked.freeze_intent_schema_version!r}"
        )
    if (
        not checked.synthetic
        or checked.execution_mode != "mock"
        or checked.production_approved
        or checked.clinical_approved
        or checked.final_evaluation_performed
        or checked.final_evaluation_authorized
    ):
        raise ChampionFreezeIntegrityError(
            "FrozenChampionRecord violates mandatory synthetic non-approval invariants"
        )
    if checked.selected_experiment_id == checked.baseline_experiment_id:
        raise ChampionFreezeIntegrityError(
            "Baseline candidate cannot match selected_experiment_id in FrozenChampionRecord"
        )
    if checked.selected_model_type == "dummy_prior":
        raise ChampionFreezeIntegrityError("dummy_prior can never be certified in FrozenChampionRecord")

    expected_intent_digest = compute_freeze_intent_digest(checked)
    if not hmac.compare_digest(expected_intent_digest, checked.freeze_intent_digest):
        raise ChampionFreezeIntegrityError(
            "FrozenChampionRecord freeze_intent_digest mismatch (tampered or corrupted record)"
        )

    expected_digest = compute_freeze_digest(checked)
    if not hmac.compare_digest(expected_digest, checked.freeze_digest):
        raise ChampionFreezeIntegrityError(
            "FrozenChampionRecord canonical freeze_digest mismatch (tampered or corrupted record)"
        )

    if campaign_registry is not None:
        from agent.orchestration.handover import load_closure_record

        camp = campaign_registry.get_campaign(checked.campaign_id)
        if camp.blocked_integrity:
            raise ChampionFreezeIntegrityError(
                f"Campaign {checked.campaign_id!r} has an active integrity block preventing freeze use"
            )
        if not camp.optimization_closed:
            raise ChampionFreezeIntegrityError(
                f"Campaign {checked.campaign_id!r} optimization_closed is False"
            )
        cls = load_closure_record(campaign_registry, checked.campaign_id)
        if (
            cls is None
            or cls.closure_id != checked.closure_id
            or cls.dataset_fingerprint != checked.dataset_fingerprint
            or cls.split_manifest_id != checked.split_manifest_id
        ):
            raise ChampionFreezeIntegrityError(
                "FrozenChampionRecord closure/dataset/split metadata disagrees with persisted ClosureRecord"
            )
        with campaign_registry.backend.read_connection() as conn:
            plan_row = conn.execute(
                "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                (checked.campaign_id,),
            ).fetchone()
            es_row = conn.execute(
                "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
                (checked.campaign_id,),
            ).fetchone()
            sel_row = conn.execute(
                "SELECT record_json FROM selection_decisions WHERE selection_id = ?;",
                (checked.selection_id,),
            ).fetchone()
            row = conn.execute(
                "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
                (checked.campaign_id,),
            ).fetchone()
        if plan_row is None:
            raise ChampionFreezeIntegrityError(
                f"Campaign {checked.campaign_id!r} lacks immutable expected_evaluation_plans record (historical pre-plan freeze cannot be certified)"
            )
        persisted_plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
        if persisted_plan.plan_id != checked.evaluation_plan_id or persisted_plan.plan_digest != checked.plan_digest:
            raise ChampionFreezeIntegrityError("FrozenChampionRecord disagrees with persisted ExpectedEvaluationPlan")
        if es_row is None:
            raise ChampionFreezeIntegrityError("Persisted SyntheticEvidenceSetRecord missing")
        persisted_es = SyntheticEvidenceSetRecord.model_validate_json(es_row["record_json"])
        if persisted_es.evidence_set_id != checked.evidence_set_id or persisted_es.evidence_set_digest != checked.evidence_set_digest:
            raise ChampionFreezeIntegrityError("FrozenChampionRecord disagrees with persisted SyntheticEvidenceSetRecord")
        if sel_row is None:
            raise ChampionFreezeIntegrityError("Persisted SelectionDecisionRecord missing")
        persisted_sel = SelectionDecisionRecord.model_validate_json(sel_row["record_json"])
        if persisted_sel.selection_digest != checked.selection_digest:
            raise ChampionFreezeIntegrityError("FrozenChampionRecord disagrees with persisted SelectionDecisionRecord")
        if row is None:
            raise ChampionFreezeIntegrityError(
                f"FrozenChampionRecord {checked.freeze_id!r} not found in durable frozen_champions table"
            )
        persisted = FrozenChampionRecord.model_validate_json(row["record_json"])
        if persisted != checked:
            raise ChampionFreezeIntegrityError(
                "FrozenChampionRecord disagrees with immutable durable frozen_champions record"
            )

    return checked
