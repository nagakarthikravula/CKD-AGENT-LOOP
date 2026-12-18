"""Narrow post-optimization Phase 10 SelectionService (no optimization/training/production eval)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Sequence

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import (
    ChampionFreezeConflictError,
    IntegrityIncidentError,
    SelectionEvidenceError,
)
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.eligibility import evaluate_candidate_eligibility, validate_feedback_pre_ingestion
from agent.selection.freeze import build_frozen_champion_record
from agent.selection.models import (
    EVALUATION_MEMBERSHIP_POLICY_VERSION,
    ExpectedEvaluationPlan,
    FrozenChampionRecord,
    NormalizedValidationEvidence,
    PlanLifecycleState,
    PlannedCandidateBinding,
    SELECTION_POLICY_VERSION,
    SYNTHETIC_VALIDATION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionDecisionRecord,
    SelectionInputSnapshot,
    SelectionOutcomeStatus,
    SelectionStatusSummary,
    SyntheticEvidenceSetRecord,
    SyntheticFeedbackAdapter,
    SyntheticValidationFeedback,
    ValidationFeedbackAdapter,
    compute_evaluation_plan_digest,
    compute_evaluation_plan_intent_digest,
)
from agent.selection.repository import SelectionRepository
from agent.selection.selector import evaluate_selection_decision
from agent.selection.verification import build_verified_selection_snapshot, verify_freeze_integrity
from shared.validators import validate_identifier

if TYPE_CHECKING:
    from agent.optimization.study_manager import OptunaStudyManager
    from agent.optimization.trial_registry import OptunaTrialRegistry
    from agent.orchestration.models import DevelopmentHandoverPackage


def _to_plan_binding(cand: SelectionCandidateEvidence) -> PlannedCandidateBinding:
    assert cand.metrics is not None
    return PlannedCandidateBinding(
        experiment_id=cand.experiment_id,
        model_type=cand.model_type,
        category=cand.category,
        attempt=cand.attempt,
        artifact_id=cand.artifact_id,
        artifact_uri=cand.artifact_uri,
        artifact_sha256=cand.artifact_sha256,
        provenance_sha256=cand.provenance_sha256,
        experiment_signature=cand.experiment_signature,
        oof_auroc=cand.metrics.oof_auroc,
    )


class SelectionService:
    """Orchestrates verified handover intake, immutable plan creation, evidence closure, ranking, selection & freeze."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        campaign_registry: CampaignRegistry,
        trial_registry: OptunaTrialRegistry | None = None,
        study_manager: OptunaStudyManager | None = None,
        adapter: ValidationFeedbackAdapter | None = None,
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = AgentConfig.model_validate(config.model_dump())
        self.campaign_registry = campaign_registry
        if trial_registry is None:
            from agent.optimization.trial_registry import OptunaTrialRegistry

            self.trial_registry = OptunaTrialRegistry(campaign_registry)
        else:
            self.trial_registry = trial_registry
        self.study_manager = study_manager
        self.adapter: ValidationFeedbackAdapter = adapter or SyntheticFeedbackAdapter()
        self.repository = SelectionRepository(campaign_registry)

    def build_selection_snapshot(
        self,
        handover: DevelopmentHandoverPackage,
    ) -> SelectionInputSnapshot:
        """Verify DevelopmentHandoverPackage and derive immutable SelectionInputSnapshot."""

        return build_verified_selection_snapshot(
            handover,
            campaign_registry=self.campaign_registry,
            trial_registry=self.trial_registry,
            study_manager=self.study_manager,
        )

    def create_evaluation_plan(
        self,
        handover: DevelopmentHandoverPackage,
        *,
        max_candidates: int | None = None,
        require_baseline_feedback: bool = False,
        plan_id: str | None = None,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[ExpectedEvaluationPlan, bool]:
        """Construct & atomically persist immutable ExpectedEvaluationPlan strictly BEFORE feedback."""

        if max_candidates is not None:
            if type(max_candidates) is not int or max_candidates < 1:
                raise SelectionEvidenceError(
                    "max_candidates must be a strict positive integer >= 1 when specified"
                )
        if type(require_baseline_feedback) is not bool:
            raise SelectionEvidenceError("require_baseline_feedback must be a strict boolean")
        if plan_id is not None:
            validate_identifier(plan_id)

        snapshot = self.build_selection_snapshot(handover)
        succeeded_opts = [
            c
            for c in snapshot.optimized_candidates
            if c.logical_state == LogicalExperimentState.SUCCEEDED
            and c.category == ExperimentCategory.OPTIMIZED
            and c.model_type != "dummy_prior"
            and c.metrics is not None
        ]
        # Deterministic selection order using development evidence ONLY (never synthetic empirical verdicts)
        if max_candidates is not None:
            chosen_opts = sorted(
                succeeded_opts,
                key=lambda c: (-float(c.metrics.oof_auroc), c.experiment_id),  # type: ignore[union-attr]
            )[:max_candidates]
            chosen_opts = sorted(chosen_opts, key=lambda c: c.experiment_id)
        else:
            chosen_opts = sorted(succeeded_opts, key=lambda c: c.experiment_id)

        base_binding = _to_plan_binding(snapshot.baseline_candidate)
        cand_bindings = tuple(_to_plan_binding(c) for c in chosen_opts)
        expected_ids = tuple(b.experiment_id for b in cand_bindings)
        now = utc_now_iso()

        core_payload = {
            "plan_schema_version": "1.0.0",
            "campaign_id": snapshot.campaign_id,
            "execution_mode": "mock",
            "synthetic": True,
            "production_approved": False,
            "handover_package_id": snapshot.handover_package_id,
            "handover_digest": snapshot.handover_digest,
            "closure_id": snapshot.closure_id,
            "policy_sha256": snapshot.policy_sha256,
            "dataset_fingerprint": snapshot.dataset_fingerprint,
            "split_manifest_id": snapshot.split_manifest_id,
            "evaluation_protocol_version": snapshot.evaluation_protocol_version,
            "training_protocol_version": snapshot.training_protocol_version,
            "selection_policy_version": SELECTION_POLICY_VERSION,
            "synthetic_validation_policy_version": SYNTHETIC_VALIDATION_POLICY_VERSION,
            "evaluation_membership_policy_version": EVALUATION_MEMBERSHIP_POLICY_VERSION,
            "candidate_limit": max_candidates,
            "require_baseline_validation_feedback": require_baseline_feedback,
            "baseline_binding": base_binding.model_dump(mode="json"),
            "expected_candidates": [b.model_dump(mode="json") for b in cand_bindings],
            "expected_experiment_ids": list(expected_ids),
        }
        # Compute deterministic intent digest over core fields (without plan_id) first, or with fixed plan_id
        raw_intent_seed = compute_evaluation_plan_intent_digest(
            {**core_payload, "plan_id": "plan-seed", "plan_intent_digest": "0" * 64}
        )
        eff_plan_id = plan_id or f"plan-{raw_intent_seed[:16]}"
        intent_digest = compute_evaluation_plan_intent_digest(
            {**core_payload, "plan_id": eff_plan_id, "plan_intent_digest": "0" * 64}
        )
        pre_digest_payload = {
            **core_payload,
            "plan_id": eff_plan_id,
            "plan_intent_digest": intent_digest,
            "created_at_utc": now,
        }
        plan_digest = compute_evaluation_plan_digest(pre_digest_payload)
        plan = ExpectedEvaluationPlan.model_validate(
            {**pre_digest_payload, "plan_digest": plan_digest}
        )
        return self.repository.persist_evaluation_plan_atomically(
            plan,
            _pre_tx_hook=_pre_tx_hook,
        )

    def ingest_synthetic_feedback(
        self,
        handover: DevelopmentHandoverPackage,
        feedback: SyntheticValidationFeedback,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[SyntheticValidationFeedback, bool]:
        """Validate immutable plan + handover/candidate binding and persist synthetic validation feedback atomically."""

        snapshot = self.build_selection_snapshot(handover)
        plan = self.repository.get_evaluation_plan(snapshot.campaign_id)
        validate_feedback_pre_ingestion(
            feedback,
            snapshot,
            plan=plan,
            adapter=self.adapter,
        )
        return self.repository.ingest_feedback_idempotently(
            feedback,
            _pre_tx_hook=_pre_tx_hook,
        )

    def close_synthetic_evidence_set(
        self,
        handover: DevelopmentHandoverPackage,
        *,
        expected_experiment_ids: Sequence[str] | None = None,
        evidence_set_id: str | None = None,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> SyntheticEvidenceSetRecord:
        """Close the immutable synthetic evaluation set strictly from ExpectedEvaluationPlan & complete feedback."""

        snapshot = self.build_selection_snapshot(handover)
        plan = self.repository.get_evaluation_plan(snapshot.campaign_id)
        if plan is None:
            raise SelectionEvidenceError(
                "Immutable ExpectedEvaluationPlan must be created before closing synthetic evidence set"
            )

        caller_tuple: tuple[str, ...] | None = None
        if expected_experiment_ids is not None:
            for eid in expected_experiment_ids:
                validate_identifier(eid)
            caller_tuple = tuple(sorted(set(expected_experiment_ids)))

        es_id = evidence_set_id or f"evset-{snapshot.closure_id}"
        return self.repository.upsert_evidence_set(
            campaign_id=snapshot.campaign_id,
            evidence_set_id=es_id,
            handover_package_id=snapshot.handover_package_id,
            handover_digest=snapshot.handover_digest,
            closure_id=snapshot.closure_id,
            caller_expected_experiment_ids=caller_tuple,
            close=True,
            _pre_tx_hook=_pre_tx_hook,
        )

    def _evaluate_decision_readonly(
        self,
        handover: DevelopmentHandoverPackage,
    ) -> tuple[SelectionDecisionRecord, FrozenChampionRecord | None, ExpectedEvaluationPlan | None]:
        """Compute current selection decision purely from verified snapshot and DB state (no writes)."""

        cid = validate_identifier(handover.campaign_id)
        camp = self.campaign_registry.get_campaign(cid)
        snapshot = self.build_selection_snapshot(handover)
        if self.repository.has_legacy_phase10_records_without_plan(cid):
            raise SelectionEvidenceError(
                f"Campaign {cid!r} contains historical pre-v1.4.0 Phase 10 records without an immutable ExpectedEvaluationPlan"
            )
        plan = self.repository.get_evaluation_plan(cid)
        evidence_set = self.repository.get_evidence_set(cid)
        existing_freeze = self.repository.get_frozen_champion(cid)
        fb_rows = self.repository.list_feedback(cid)

        fb_map: dict[str, NormalizedValidationEvidence] = {}
        for fb in fb_rows:
            norm = self.adapter.normalize(fb)
            if norm.handover_digest == snapshot.handover_digest:
                fb_map[norm.experiment_id] = norm

        recovery = self.campaign_registry.assess_recovery(cid)
        decision = evaluate_selection_decision(
            snapshot=snapshot,
            plan=plan,
            evidence_set=evidence_set,
            feedback_by_experiment=fb_map,
            campaign_blocked_integrity=camp.blocked_integrity,
            has_unresolved_recovery=recovery.requires_explicit_operator_recovery,
            existing_freeze_present=existing_freeze is not None,
        )
        return decision, existing_freeze, plan

    def select_champion(
        self,
        handover: DevelopmentHandoverPackage,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> SelectionDecisionRecord:
        """Evaluate closed handover, plan, evidence set & ranking; atomically re-verify & persist inside tx."""

        snapshot = self.build_selection_snapshot(handover)
        decision, existing_freeze, _plan = self._evaluate_decision_readonly(handover)

        if decision.selection_outcome in (
            SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION,
            SelectionOutcomeStatus.CHAMPION_SELECTED,
            SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN,
        ):
            def _in_tx_recompute(conn, plan_in_tx, es_in_tx) -> SelectionDecisionRecord:
                fb_rows = conn.execute(
                    "SELECT record_json FROM synthetic_validation_feedback WHERE campaign_id = ? ORDER BY rowid ASC;",
                    (snapshot.campaign_id,),
                ).fetchall()
                fb_map: dict[str, NormalizedValidationEvidence] = {}
                for row in fb_rows:
                    norm = self.adapter.normalize(
                        SyntheticValidationFeedback.model_validate_json(row["record_json"])
                    )
                    if norm.handover_digest == snapshot.handover_digest:
                        fb_map[norm.experiment_id] = norm

                freeze_exists = conn.execute(
                    "SELECT 1 FROM frozen_champions WHERE campaign_id = ?;",
                    (snapshot.campaign_id,),
                ).fetchone() is not None
                camp_blk = bool(
                    conn.execute(
                        "SELECT blocked_integrity FROM campaigns WHERE campaign_id = ?;",
                        (snapshot.campaign_id,),
                    ).fetchone()["blocked_integrity"]
                )
                return evaluate_selection_decision(
                    snapshot=snapshot,
                    plan=plan_in_tx,
                    evidence_set=es_in_tx,
                    feedback_by_experiment=fb_map,
                    campaign_blocked_integrity=camp_blk,
                    has_unresolved_recovery=False,
                    existing_freeze_present=freeze_exists,
                    created_at_utc=decision.created_at_utc,
                )

            persisted, _ = self.repository.persist_selection_decision_idempotently(
                decision,
                in_tx_verify_fn=_in_tx_recompute,
                _pre_tx_hook=_pre_tx_hook,
            )
            if existing_freeze is not None and persisted.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED:
                return persisted.model_copy(
                    update={"selection_outcome": SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN}
                )
            return persisted

        if decision.selection_outcome == SelectionOutcomeStatus.BLOCKED_INTEGRITY:
            raise IntegrityIncidentError(
                f"Campaign {snapshot.campaign_id!r} selection blocked due to integrity conflict"
            )
        return decision

    def freeze_champion(
        self,
        handover: DevelopmentHandoverPackage,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[FrozenChampionRecord, bool]:
        """Atomically revalidate prerequisites & persist immutable FrozenChampionRecord in SQLite."""

        snapshot = self.build_selection_snapshot(handover)
        cid = snapshot.campaign_id

        selection = self.select_champion(handover)
        if selection.selection_outcome not in (
            SelectionOutcomeStatus.CHAMPION_SELECTED,
            SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN,
        ):
            raise ChampionFreezeConflictError(
                f"Cannot freeze champion while selection state is {selection.selection_outcome.value}"
            )

        def _build_in_tx(conn) -> FrozenChampionRecord:
            camp_row = conn.execute(
                "SELECT blocked_integrity, optimization_closed FROM campaigns WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if camp_row is None or not bool(camp_row["optimization_closed"]):
                raise ChampionFreezeConflictError("Campaign optimization is not permanently closed")
            if bool(camp_row["blocked_integrity"]):
                raise IntegrityIncidentError(f"Campaign {cid!r} is integrity-blocked")

            plan_row = conn.execute(
                "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if plan_row is None:
                raise ChampionFreezeConflictError("ExpectedEvaluationPlan is missing")
            plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
            if plan.handover_digest != snapshot.handover_digest:
                raise ChampionFreezeConflictError("ExpectedEvaluationPlan handover_digest mismatch")

            es_row = conn.execute(
                "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if es_row is None:
                raise ChampionFreezeConflictError("Synthetic evidence set is missing")
            es = SyntheticEvidenceSetRecord.model_validate_json(es_row["record_json"])
            if (
                not es.is_closed
                or es.handover_digest != snapshot.handover_digest
                or es.plan_digest != plan.plan_digest
                or es.expected_experiment_ids != plan.expected_experiment_ids
            ):
                raise ChampionFreezeConflictError(
                    "Synthetic evidence set must be closed and bound to exact plan and handover_digest"
                )

            sel_row = conn.execute(
                """
                SELECT record_json FROM selection_decisions
                WHERE campaign_id = ? AND evidence_set_id = ? AND handover_digest = ? AND selection_policy_version = ?;
                """,
                (cid, es.evidence_set_id, snapshot.handover_digest, SELECTION_POLICY_VERSION),
            ).fetchone()
            if sel_row is None:
                raise ChampionFreezeConflictError("Selection decision must exist before freezing")
            persisted_sel = SelectionDecisionRecord.model_validate_json(sel_row["record_json"])
            if persisted_sel.selected_experiment_id is None:
                raise ChampionFreezeConflictError("Persisted selection has no selected champion")

            fb_row = conn.execute(
                """
                SELECT record_json FROM synthetic_validation_feedback
                WHERE campaign_id = ? AND experiment_id = ? AND attempt = ? AND handover_digest = ?;
                """,
                (
                    cid,
                    persisted_sel.selected_experiment_id,
                    persisted_sel.selected_attempt,
                    snapshot.handover_digest,
                ),
            ).fetchone()
            if fb_row is None:
                raise ChampionFreezeConflictError(
                    "Selected candidate lacks persisted synthetic validation feedback"
                )
            fb_norm = self.adapter.normalize(
                SyntheticValidationFeedback.model_validate_json(fb_row["record_json"])
            )
            selected_cand = next(
                (
                    c
                    for c in snapshot.optimized_candidates
                    if c.experiment_id == persisted_sel.selected_experiment_id
                    and c.category == ExperimentCategory.OPTIMIZED
                ),
                None,
            )
            if selected_cand is None:
                raise ChampionFreezeConflictError("Selected candidate missing from verified snapshot")
            elig = evaluate_candidate_eligibility(
                selected_cand,
                snapshot=snapshot,
                plan=plan,
                evidence_set=es,
                feedback=fb_norm,
                campaign_blocked_integrity=False,
            )
            if not elig.eligible or elig.integrity_conflict:
                raise ChampionFreezeConflictError(
                    f"Selected candidate failed re-eligibility check inside freeze tx: {elig.reason_codes}"
                )

            return build_frozen_champion_record(
                snapshot=snapshot,
                plan=plan,
                evidence_set=es,
                selection=persisted_sel,
            )

        return self.repository.persist_freeze_atomically(
            campaign_id=cid,
            build_freeze_fn=_build_in_tx,
            _pre_tx_hook=_pre_tx_hook,
        )

    def verify_freeze(
        self,
        freeze_record: FrozenChampionRecord,
    ) -> FrozenChampionRecord:
        """Verify canonical freeze digest and durable SQLite registry state."""

        return verify_freeze_integrity(
            freeze_record,
            campaign_registry=self.campaign_registry,
        )

    def inspect_status(
        self,
        handover: DevelopmentHandoverPackage,
    ) -> SelectionStatusSummary:
        """Read-only Phase 10 selection/freeze status summary without mutating DB state."""

        cid = validate_identifier(handover.campaign_id)
        camp = self.campaign_registry.get_campaign(cid)
        plan = self.repository.get_evaluation_plan(cid)
        es = self.repository.get_evidence_set(cid)
        fbs = self.repository.list_feedback(cid)
        sel_row = self.repository.get_selection_decision(cid)
        freeze = self.repository.get_frozen_champion(cid)

        if freeze is not None:
            plan_state = PlanLifecycleState.CHAMPION_FROZEN
        elif sel_row is not None:
            plan_state = PlanLifecycleState.SELECTION_RECORDED
        elif es is not None and es.is_closed:
            plan_state = PlanLifecycleState.EVIDENCE_CLOSED
        elif plan is not None:
            req_ids = set(plan.expected_experiment_ids)
            if plan.require_baseline_validation_feedback:
                req_ids.add(plan.baseline_binding.experiment_id)
            got_ids = {f.experiment_id for f in fbs if f.handover_digest == plan.handover_digest}
            if req_ids.issubset(got_ids):
                plan_state = PlanLifecycleState.EVIDENCE_COMPLETE
            elif got_ids:
                plan_state = PlanLifecycleState.EVIDENCE_COLLECTING
            else:
                plan_state = PlanLifecycleState.PLAN_FIXED
        else:
            plan_state = PlanLifecycleState.PLAN_NOT_CREATED

        if camp.blocked_integrity:
            return SelectionStatusSummary(
                campaign_id=cid,
                plan_lifecycle_state=plan_state,
                selection_state=SelectionOutcomeStatus.BLOCKED_INTEGRITY,
                evaluation_plan_id=plan.plan_id if plan else None,
                plan_digest=plan.plan_digest if plan else None,
                evidence_set_id=es.evidence_set_id if es else None,
                evidence_set_closed=es.is_closed if es else False,
                feedback_received_count=len(fbs),
                selected_experiment_id=freeze.selected_experiment_id if freeze else None,
                freeze_id=freeze.freeze_id if freeze else None,
                freeze_digest=freeze.freeze_digest if freeze else None,
                blocked_integrity=True,
                message=camp.integrity_block_reason or "Campaign is integrity-blocked",
            )

        try:
            decision, _, _ = self._evaluate_decision_readonly(handover)
        except IntegrityIncidentError as exc:
            return SelectionStatusSummary(
                campaign_id=cid,
                plan_lifecycle_state=plan_state,
                selection_state=SelectionOutcomeStatus.BLOCKED_INTEGRITY,
                evaluation_plan_id=plan.plan_id if plan else None,
                plan_digest=plan.plan_digest if plan else None,
                evidence_set_id=es.evidence_set_id if es else None,
                evidence_set_closed=es.is_closed if es else False,
                feedback_received_count=len(fbs),
                blocked_integrity=True,
                message=str(exc),
            )
        except Exception as exc:
            return SelectionStatusSummary(
                campaign_id=cid,
                plan_lifecycle_state=plan_state,
                selection_state=SelectionOutcomeStatus.BLOCKED_INVALID_HANDOVER,
                evaluation_plan_id=plan.plan_id if plan else None,
                plan_digest=plan.plan_digest if plan else None,
                evidence_set_id=es.evidence_set_id if es else None,
                evidence_set_closed=es.is_closed if es else False,
                feedback_received_count=len(fbs),
                blocked_integrity=False,
                message=str(exc),
            )

        return SelectionStatusSummary(
            campaign_id=cid,
            plan_lifecycle_state=plan_state,
            selection_state=(
                SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN
                if freeze is not None
                else decision.selection_outcome
            ),
            evaluation_plan_id=plan.plan_id if plan else None,
            plan_digest=plan.plan_digest if plan else None,
            evidence_set_id=es.evidence_set_id if es else None,
            evidence_set_closed=es.is_closed if es else False,
            feedback_received_count=len(fbs),
            eligible_count=decision.eligible_count,
            excluded_count=decision.excluded_count,
            selected_experiment_id=decision.selected_experiment_id,
            freeze_id=freeze.freeze_id if freeze else None,
            freeze_digest=freeze.freeze_digest if freeze else None,
            blocked_integrity=False,
            message=f"Synthetic selection status: {decision.selection_outcome.value}",
        )
