"""Bounded Phase 9 AutonomousCampaignController orchestrating Phases 5-8 without Phase 10+ scope."""

from __future__ import annotations

from pathlib import Path
import uuid

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.controller import AgentController
from agent.errors import (
    ClockAnomalyError,
    ControllerOwnershipError,
    IntegrityIncidentError,
    PersistenceError,
)
from agent.feedback.models import (
    FeedbackDecision,
    FeedbackInput,
    FeedbackSource,
    OrchestrationAction,
)
from agent.feedback.processor import FeedbackProcessor
from agent.interfaces import MockJudgePort, TrainerPort
from agent.mock_contracts import MockProvenanceProvider, SyntheticRuntimeFacts
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import reconcile_campaign_and_study
from agent.optimization.study_manager import OptunaStudyManager, make_study_name
from agent.optimization.trial_models import (
    OptimizationReconciliationReport,
    TrialLifecycleState,
)
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration.handover import (
    build_verified_development_handover,
    evaluate_handover_readiness,
)
from agent.orchestration.lifecycle import (
    derive_lifecycle_state,
    load_closure_record,
    persist_closure_record,
)
from agent.orchestration.models import (
    AutonomousCampaignSummary,
    AutonomousLifecycleState,
    AutonomousRunResult,
    AutonomousStepOutcome,
    DevelopmentHandoverPackage,
    OptimizationClosureRecord,
)
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import (
    AttemptState,
    BudgetPolicy,
    ExperimentCategory,
    LogicalExperimentState,
    UNRESOLVED_ATTEMPT_STATES,
)
from shared.validators import validate_identifier, validate_strict_int


class AutonomousCampaignController:
    """Bounded, fail-closed Phase 9 autonomous campaign orchestration loop.

    Responsibilities:
    - Enforces execution_mode == MOCK fail-closed guard.
    - Owns exclusive per-campaign SQLite controller leases and fencing tokens.
    - Initializes Registry + Optuna Study safely and checks persisted timing/clock skew.
    - Delegates proposal + execution steps to MockOptimizationDriver (without empirical Judge).
    - Routes every step and signal through idempotent FeedbackProcessor precedence rules.
    - Supports safe pause, resume, permanent stop, reconciliation, and closure persistence.
    - Builds verified Agent-local DevelopmentHandoverPackage upon clean closure.
    """

    def __init__(
        self,
        *,
        config: AgentConfig,
        campaign_registry: CampaignRegistry,
        trainer: TrainerPort | None,
        judge: MockJudgePort | None = None,
        runtime_facts: SyntheticRuntimeFacts,
        optuna_storage_path: Path | str,
        campaign_id: str,
        run_id: str,
        provenance_provider: MockProvenanceProvider | None = None,
        policy: BudgetPolicy | None = None,
        lease_ttl_seconds: int = 120,
        lifecycle_observer: object | None = None,
    ) -> None:
        ensure_execution_mode_supported(config, trainer=trainer, judge=judge)

        self.config = AgentConfig.model_validate(config.model_dump())
        self.campaign_registry = campaign_registry
        self.runtime_facts = SyntheticRuntimeFacts.model_validate(runtime_facts.model_dump())
        self.campaign_id = validate_identifier(campaign_id)
        self.run_id = validate_identifier(run_id)
        self.lease_ttl_seconds = validate_strict_int(lease_ttl_seconds, minimum=5, maximum=86400)
        self.policy = policy or BudgetPolicy.from_agent_config(self.config)

        single_ctrl = AgentController(
            config=self.config,
            trainer=trainer,
            judge=judge,
            runtime_facts=self.runtime_facts,
        )
        self.persistent_controller = PersistentAgentController(
            config=self.config,
            registry=campaign_registry,
            controller=single_ctrl,
        )
        self.trial_registry = OptunaTrialRegistry(campaign_registry)
        self.planner = ExperimentPlanner(
            self.config,
            campaign_registry,
            runtime_facts=self.runtime_facts,
        )
        self.study_manager = OptunaStudyManager(
            config=self.config,
            study_db_path=optuna_storage_path,
            trial_registry=self.trial_registry,
        )
        self.driver = MockOptimizationDriver(
            config=self.config,
            campaign_registry=campaign_registry,
            trial_registry=self.trial_registry,
            study_manager=self.study_manager,
            planner=self.planner,
            persistent_controller=self.persistent_controller,
            campaign_id=self.campaign_id,
            run_id=self.run_id,
        )
        self.feedback_processor = FeedbackProcessor(
            campaign_registry,
            trial_registry=self.trial_registry,
            policy=self.policy,
        )
        self.lifecycle_observer = lifecycle_observer
        initial_seq = 0
        if lifecycle_observer is not None and hasattr(lifecycle_observer, "_get_high_water"):
            try:
                hw = lifecycle_observer._get_high_water(self.campaign_id, None)
                if hw is not None:
                    initial_seq = int(hw[0]) + 1
            except Exception:
                initial_seq = 0
        self._obs_seq = initial_seq
        self.observation_errors: list[dict[str, str]] = []

    def _emit_campaign_observation(self, lifecycle_state: str, committed_seq: int | None = None) -> None:
        if self.lifecycle_observer is None:
            return
        try:
            from agent.tracking.models import CampaignMetadataProjection

            seq = self._obs_seq if committed_seq is None else committed_seq
            self._obs_seq = max(self._obs_seq + 1, seq + 1)
            meta = CampaignMetadataProjection(
                campaign_id=self.campaign_id,
                execution_mode="mock",
                tracking_scope="synthetic_mock",
                dataset_version="V2",
                feature_schema_version="2.0",
                feature_bundle="full_v2",
                evaluation_protocol_version="v2-sgkf5-dev-1.0",
                training_protocol_version="v2-train-pipeline-1.0",
                preprocessing_profile="default_v2",
                calibration_method="none",
                decision_threshold=0.5,
                cv_folds=5,
                random_seed=42,
            )
            self.lifecycle_observer.observe_campaign(
                observation_id=f"{self.campaign_id}:camp:{seq}:{lifecycle_state}",
                metadata=meta,
                lifecycle_state=lifecycle_state,
                committed_seq=seq,
                committed=True,
            )
        except Exception as exc:
            self.observation_errors.append({
                "scope": "CAMPAIGN",
                "lifecycle_state": str(lifecycle_state),
                "error_type": type(exc).__name__,
                "reconciliation_required": "true",
            })

    def _emit_attempt_observations(self) -> None:
        if self.lifecycle_observer is None:
            return
        try:
            import json as _json
            from agent.tracking.models import (
                AttemptIdentityProjection,
                AttemptTrackingPayload,
                CampaignMetadataProjection,
                RequestedDummyHyperparams,
                RequestedLogRegHyperparams,
                RequestedRFHyperparams,
                RequestedXGBHyperparams,
                TrackingLifecycleStatusProjection,
            )

            _hp_map = {
                "dummy_prior": RequestedDummyHyperparams,
                "logistic_regression": RequestedLogRegHyperparams,
                "random_forest": RequestedRFHyperparams,
                "xgboost": RequestedXGBHyperparams,
            }
            meta = CampaignMetadataProjection(
                campaign_id=self.campaign_id,
                execution_mode="mock",
                tracking_scope="synthetic_mock",
                dataset_version="V2",
                feature_schema_version="2.0",
                feature_bundle="full_v2",
                evaluation_protocol_version="v2-sgkf5-dev-1.0",
                training_protocol_version="v2-train-pipeline-1.0",
                preprocessing_profile="default_v2",
                calibration_method="none",
                decision_threshold=0.5,
                cv_folds=5,
                random_seed=42,
            )
            with self.campaign_registry.backend.read_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT ea.experiment_id, ea.attempt, ea.run_id, ea.attempt_state,
                           le.model_type, le.requested_hyperparameters_json
                    FROM execution_attempts ea
                    JOIN logical_experiments le
                      ON le.campaign_id = ea.campaign_id AND le.experiment_id = ea.experiment_id
                    WHERE ea.campaign_id = ?
                    ORDER BY ea.id ASC
                    """,
                    (self.campaign_id,),
                ).fetchall()
            for r in rows:
                exp_id = str(r["experiment_id"])
                att_num = int(r["attempt"])
                att_run_id = str(r["run_id"] or self.run_id)
                state = str(r["attempt_state"])
                model_type = str(r["model_type"])
                raw_hp = _json.loads(r["requested_hyperparameters_json"])
                hp_cls = _hp_map[model_type]
                req_hp = hp_cls.model_validate(raw_hp)
                _auth_map = {
                    "COMPLETED": ("SUCCEEDED", "FINISHED"),
                    "SUCCEEDED": ("SUCCEEDED", "FINISHED"),
                    "FAILED": ("FAILED", "FAILED"),
                    "INTERRUPTED": ("INTERRUPTED", "KILLED"),
                    "BLOCKED_INTEGRITY": ("BLOCKED_INTEGRITY", "KILLED"),
                    "CANCELLED": ("CANCELLED", "KILLED"),
                }
                auth_state, terminal = _auth_map.get(state, ("FAILED", "FAILED"))
                payload = AttemptTrackingPayload(
                    campaign=meta,
                    attempt=AttemptIdentityProjection(
                        campaign_id=self.campaign_id,
                        session_run_id=att_run_id,
                        experiment_id=exp_id,
                        attempt=att_num,
                        model_type=model_type,
                    ),
                    requested_hyperparameters=req_hp,
                    lifecycle_status=TrackingLifecycleStatusProjection(
                        authoritative_state=auth_state,
                        mlflow_terminal_status=terminal,
                    ),
                )
                seq = self._obs_seq
                self._obs_seq += 1
                self.lifecycle_observer.observe_attempt(
                    observation_id=f"{self.campaign_id}:{exp_id}:a{att_num}:{state}",
                    payload=payload,
                    lifecycle_state=state,
                    committed_seq=seq,
                    committed=True,
                )
        except Exception as exc:
            self.observation_errors.append({
                "scope": "ATTEMPT",
                "lifecycle_state": "ATTEMPT_SYNC",
                "error_type": type(exc).__name__,
                "reconciliation_required": "true",
            })

    def close(self) -> None:
        """Dispose Optuna RDBStorage SQLAlchemy engine resources cleanly."""

        self.study_manager.close()

    def _acquire_lease(self):
        return self.campaign_registry.acquire_controller_lease(
            self.campaign_id,
            run_id=self.run_id,
            ttl_seconds=self.lease_ttl_seconds,
        )

    def _release_lease(self, owner_token: str, fencing_token: int) -> None:
        try:
            self.campaign_registry.release_controller_lease(
                self.campaign_id,
                owner_token=owner_token,
                fencing_token=fencing_token,
            )
        except Exception:
            pass

    def _ensure_campaign_session(self):
        self.campaign_registry.backend.initialize()
        with self.campaign_registry.backend.read_connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM campaigns WHERE campaign_id_casefold = ?;",
                (self.campaign_id.casefold(),),
            ).fetchone()
        if exists is None:
            camp, sess = self.campaign_registry.initialize_campaign(
                self.config,
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                dataset_fingerprint=self.runtime_facts.dataset_fingerprint,
                split_manifest_id=self.runtime_facts.split_manifest_id,
            )
            rec = self.campaign_registry.assess_recovery(
                self.campaign_id, current_run_id=self.run_id
            )
            return camp, sess, rec
        return self.campaign_registry.open_campaign_session(
            self.config,
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            dataset_fingerprint=self.runtime_facts.dataset_fingerprint,
            split_manifest_id=self.runtime_facts.split_manifest_id,
        )

    def initialize_campaign(self) -> AutonomousCampaignSummary:
        """Create or reopen campaign session, verify policy/clock, acquire lease, and init Optuna."""

        camp, _session, rec = self._ensure_campaign_session()
        if camp.blocked_integrity:
            summary = self.inspect_campaign()
            self._emit_campaign_observation(summary.lifecycle_state.value)
            return summary

        try:
            exceeded, timing_msg = self.campaign_registry.check_campaign_timing(self.campaign_id)
        except ClockAnomalyError:
            summary = self.inspect_campaign()
            self._emit_campaign_observation(summary.lifecycle_state.value)
            return summary

        if exceeded and not camp.optimization_closed:
            fb = self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.REGISTRY_STATE,
                    evidence_key=f"init-clock-expired-{self.run_id}",
                    clock_expired=True,
                )
            )
            persist_closure_record(
                self.campaign_registry,
                self.trial_registry,
                self.campaign_id,
                study_name=make_study_name(self.campaign_id),
                close_reason=timing_msg or fb.reason_code,
            )
            summary = self.inspect_campaign()
            self._emit_campaign_observation(summary.lifecycle_state.value)
            return summary

        lease = self._acquire_lease()
        try:
            if not camp.optimization_closed and not rec.requires_explicit_operator_recovery:
                self.study_manager.ensure_study_initialized(self.campaign_id)
                experiments = self.campaign_registry.list_logical_experiments(self.campaign_id)
                if not experiments and not camp.paused:
                    self.campaign_registry.set_orchestration_state(
                        self.campaign_id,
                        AutonomousLifecycleState.INITIALIZED.value,
                    )
        except ControllerOwnershipError:
            raise
        except Exception:
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.FAILED_INIT.value,
            )
            raise
        finally:
            self._release_lease(lease.owner_token, lease.fencing_token)

        summary = self.inspect_campaign()
        self._emit_campaign_observation(summary.lifecycle_state.value)
        return summary

    def inspect_campaign(self) -> AutonomousCampaignSummary:
        """Return read-only structured campaign state without mutating budget or trials."""

        camp = self.campaign_registry.get_campaign(self.campaign_id)
        snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
        experiments = self.campaign_registry.list_logical_experiments(self.campaign_id)
        attempts = self.campaign_registry.list_execution_attempts(self.campaign_id)
        study_rec = self.trial_registry.get_study_record(self.campaign_id)
        bindings = self.trial_registry.list_trial_bindings(self.campaign_id)
        decisions = self.feedback_processor.list_decisions(self.campaign_id)

        lifecycle_state = derive_lifecycle_state(
            camp,
            attempts=attempts,
            experiments=experiments,
            bindings=bindings,
            study_initialized=study_rec is not None and study_rec.startup_enqueued,
        )

        baseline_exp = next(
            (e for e in experiments if e.category == ExperimentCategory.BASELINE),
            None,
        )
        baseline_status = (
            baseline_exp.logical_state.value if baseline_exp is not None else "NOT_STARTED"
        )

        succeeded_opt = [
            e
            for e in experiments
            if e.category == ExperimentCategory.OPTIMIZED
            and e.logical_state == LogicalExperimentState.SUCCEEDED
        ]
        best_exp_id: str | None = None
        best_model: str | None = None
        best_auroc: float | None = None
        for exp in succeeded_opt:
            att = next(
                (
                    a
                    for a in reversed(attempts)
                    if a.experiment_id == exp.experiment_id
                    and a.attempt_state == AttemptState.COMPLETED
                    and a.objective_value is not None
                ),
                None,
            )
            if att is not None and att.objective_value is not None:
                if best_auroc is None or att.objective_value > best_auroc:
                    best_auroc = att.objective_value
                    best_exp_id = exp.experiment_id
                    best_model = exp.model_type

        has_unresolved = any(a.attempt_state in UNRESOLVED_ATTEMPT_STATES for a in attempts)
        has_pending_sync = any(
            b.lifecycle_state
            in (TrialLifecycleState.RECONCILIATION_REQUIRED, TrialLifecycleState.TELL_PENDING)
            for b in bindings
        )
        ready, _ = evaluate_handover_readiness(
            self.campaign_registry,
            self.trial_registry,
            self.campaign_id,
            study_manager=self.study_manager,
        )

        return AutonomousCampaignSummary(
            campaign_id=self.campaign_id,
            lifecycle_state=lifecycle_state,
            campaign_state=camp.campaign_state,
            execution_mode=camp.execution_mode.value,
            study_name=study_rec.study_name if study_rec is not None else None,
            optimization_closed=camp.optimization_closed,
            paused=camp.paused,
            blocked_integrity=camp.blocked_integrity,
            reconciliation_required=has_unresolved or has_pending_sync,
            budget_snapshot=snap,
            baseline_status=baseline_status,
            best_observed_oof_auroc=best_auroc,
            best_observed_experiment_id=best_exp_id,
            best_observed_model_type=best_model,
            last_feedback_action=decisions[-1].action if decisions else None,
            handover_ready=ready,
        )

    def request_pause(self, *, reason: str = "Operator pause requested") -> AutonomousCampaignSummary:
        """Pause campaign safely between steps without closing permanently."""

        camp = self.campaign_registry.get_campaign(self.campaign_id)
        if camp.blocked_integrity:
            raise IntegrityIncidentError(
                f"Cannot pause integrity-blocked campaign: {camp.integrity_block_reason}"
            )
        if camp.optimization_closed:
            raise PersistenceError("Cannot pause permanently closed optimization campaign")

        self.feedback_processor.process(
            FeedbackInput(
                campaign_id=self.campaign_id,
                source=FeedbackSource.OPERATOR_SIGNAL,
                evidence_key=f"op-pause-{uuid.uuid4().hex[:12]}",
                operator_signal="PAUSE",
            )
        )
        self.campaign_registry.pause_campaign(self.campaign_id, reason=reason)
        summary = self.inspect_campaign()
        self._emit_campaign_observation(summary.lifecycle_state.value)
        return summary

    def resume_campaign(self, *, run_id: str | None = None) -> AutonomousCampaignSummary:
        """Resume a paused campaign cleanly; prohibits resuming closed or integrity-blocked campaigns."""

        if run_id is not None:
            self.run_id = validate_identifier(run_id)
            self.driver.run_id = self.run_id

        self.campaign_registry.open_campaign_session(
            self.config,
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            dataset_fingerprint=self.runtime_facts.dataset_fingerprint,
            split_manifest_id=self.runtime_facts.split_manifest_id,
        )
        self.campaign_registry.resume_paused_campaign(self.campaign_id)
        summary = self.inspect_campaign()
        self._emit_campaign_observation(summary.lifecycle_state.value)
        return summary

    def request_permanent_stop(
        self,
        *,
        reason: str = "Operator requested permanent optimization closure",
    ) -> OptimizationClosureRecord:
        """Permanently close optimization, terminalize pending retries, and persist ClosureRecord."""

        camp = self.campaign_registry.get_campaign(self.campaign_id)
        if camp.blocked_integrity:
            raise IntegrityIncidentError(
                f"Cannot emit clean optimization closure while campaign has active integrity block: {camp.integrity_block_reason}"
            )
        if not camp.optimization_closed:
            self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.OPERATOR_SIGNAL,
                    evidence_key=f"op-stop-{uuid.uuid4().hex[:12]}",
                    operator_signal="PERMANENT_STOP",
                )
            )
        study_rec = self.trial_registry.get_study_record(self.campaign_id)
        return persist_closure_record(
            self.campaign_registry,
            self.trial_registry,
            self.campaign_id,
            study_name=study_rec.study_name if study_rec is not None else make_study_name(self.campaign_id),
            close_reason=reason,
        )

    def reconcile_campaign(
        self,
        *,
        resolution_notes: str = "Operator confirmed prior executor inactivity and reconciled unresolved work",
        confirm_prior_executor_inactive: bool = False,
    ) -> OptimizationReconciliationReport:
        """Perform explicit operator-approved recovery and cross-DB Optuna reconciliation."""

        camp = self.campaign_registry.get_campaign(self.campaign_id)
        if camp.blocked_integrity:
            raise IntegrityIncidentError(
                f"Cannot automatically reconcile integrity-blocked campaign: {camp.integrity_block_reason}"
            )

        lease = self._acquire_lease()
        try:
            unresolved = self.campaign_registry.list_unresolved_attempts(self.campaign_id)
            for att in unresolved:
                self.campaign_registry.reconcile_unresolved_attempt(
                    self.campaign_id,
                    att.reservation_id,
                    reason=resolution_notes,
                    confirm_prior_executor_inactive=confirm_prior_executor_inactive,
                )

            self.study_manager.ensure_study_initialized(self.campaign_id)
            report = reconcile_campaign_and_study(
                campaign_registry=self.campaign_registry,
                trial_registry=self.trial_registry,
                study_manager=self.study_manager,
                campaign_id=self.campaign_id,
                current_run_id=self.run_id,
            )

            self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.RECOVERY_ASSESSMENT,
                    evidence_key=f"reconcile-{lease.fencing_token}-{uuid.uuid4().hex[:8]}",
                    recovery_assessment=self.campaign_registry.assess_recovery(
                        self.campaign_id, current_run_id=self.run_id
                    ),
                )
            )

            camp_after = self.campaign_registry.get_campaign(self.campaign_id)
            if report.safe_to_continue and not camp_after.paused and not camp_after.optimization_closed:
                experiments = self.campaign_registry.list_logical_experiments(self.campaign_id)
                target_state = (
                    AutonomousLifecycleState.RETRY_PENDING.value
                    if any(e.logical_state == LogicalExperimentState.RETRY_PENDING for e in experiments)
                    else (
                        AutonomousLifecycleState.OPTIMIZING.value
                        if experiments
                        else AutonomousLifecycleState.INITIALIZED.value
                    )
                )
                self.campaign_registry.set_orchestration_state(self.campaign_id, target_state)

            return report
        finally:
            self._release_lease(lease.owner_token, lease.fencing_token)

    def build_development_handover(self) -> DevelopmentHandoverPackage:
        """Verify all integrity & closure requirements and return DevelopmentHandoverPackage."""

        return build_verified_development_handover(
            self.campaign_registry,
            self.trial_registry,
            self.feedback_processor,
            self.campaign_id,
            study_manager=self.study_manager,
        )

    def process_external_feedback(self, feedback_input: FeedbackInput) -> FeedbackDecision:
        """Route external/ad-hoc operational feedback through FeedbackProcessor and enforce blocks."""

        if feedback_input.campaign_id != self.campaign_id:
            raise IntegrityIncidentError(
                f"Feedback campaign_id {feedback_input.campaign_id!r} does not match controller {self.campaign_id!r}"
            )
        decision = self.feedback_processor.process(feedback_input)
        if decision.action in (
            OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            OrchestrationAction.CLOSE_OPTIMIZATION_FAILURE_POLICY,
        ):
            study_rec = self.trial_registry.get_study_record(self.campaign_id)
            persist_closure_record(
                self.campaign_registry,
                self.trial_registry,
                self.campaign_id,
                study_name=study_rec.study_name if study_rec is not None else None,
                close_reason=decision.reason_code,
            )
        elif decision.action == OrchestrationAction.PAUSE_CAMPAIGN:
            camp = self.campaign_registry.get_campaign(self.campaign_id)
            if not camp.paused and not camp.optimization_closed and not camp.blocked_integrity:
                self.campaign_registry.pause_campaign(self.campaign_id, reason=decision.message)
        return decision

    def _run_step_with_lease(
        self,
        *,
        owner_token: str,
        fencing_token: int,
        no_progress_streak: int = 0,
    ) -> AutonomousStepOutcome:
        self.campaign_registry.verify_controller_lease(
            self.campaign_id,
            owner_token=owner_token,
            fencing_token=fencing_token,
        )
        camp = self.campaign_registry.get_campaign(self.campaign_id)

        if camp.blocked_integrity:
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=AutonomousLifecycleState.BLOCKED_INTEGRITY,
                step_executed=False,
                blocked_reason=camp.integrity_block_reason or "Campaign blocked by integrity incident",
                no_progress_streak=no_progress_streak,
                summary=self.inspect_campaign(),
            )

        try:
            expired, timing_msg = self.campaign_registry.check_campaign_timing(self.campaign_id)
        except ClockAnomalyError as exc:
            fb = self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.REGISTRY_STATE,
                    evidence_key=f"clock-anomaly-{fencing_token}-{uuid.uuid4().hex[:8]}",
                    clock_anomaly=True,
                )
            )
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=AutonomousLifecycleState.BLOCKED_INTEGRITY,
                step_executed=False,
                feedback_decision=fb,
                blocked_reason=str(exc),
                no_progress_streak=no_progress_streak,
                summary=self.inspect_campaign(),
            )

        if expired and not camp.optimization_closed:
            fb = self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.REGISTRY_STATE,
                    evidence_key=f"clock-expired-{fencing_token}",
                    clock_expired=True,
                )
            )
            study_rec = self.trial_registry.get_study_record(self.campaign_id)
            cls_rec = persist_closure_record(
                self.campaign_registry,
                self.trial_registry,
                self.campaign_id,
                study_name=study_rec.study_name if study_rec is not None else None,
                close_reason=timing_msg or fb.reason_code,
            )
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=AutonomousLifecycleState.OPTIMIZATION_CLOSED,
                step_executed=False,
                feedback_decision=fb,
                closure_record=cls_rec,
                blocked_reason=timing_msg,
                no_progress_streak=no_progress_streak,
                summary=self.inspect_campaign(),
            )

        if camp.optimization_closed:
            study_rec = self.trial_registry.get_study_record(self.campaign_id)
            cls_rec = load_closure_record(self.campaign_registry, self.campaign_id)
            if cls_rec is None:
                cls_rec = persist_closure_record(
                    self.campaign_registry,
                    self.trial_registry,
                    self.campaign_id,
                    study_name=study_rec.study_name if study_rec is not None else None,
                    close_reason=camp.optimization_close_reason or "Optimization permanently closed",
                )
            summary = self.inspect_campaign()
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=summary.lifecycle_state,
                step_executed=False,
                closure_record=cls_rec,
                blocked_reason=camp.optimization_close_reason or "Optimization is permanently closed",
                no_progress_streak=no_progress_streak,
                summary=summary,
            )

        if camp.paused:
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=AutonomousLifecycleState.PAUSED,
                step_executed=False,
                blocked_reason=camp.pause_reason or "Campaign is paused",
                no_progress_streak=no_progress_streak,
                summary=self.inspect_campaign(),
            )

        rec = self.campaign_registry.assess_recovery(self.campaign_id, current_run_id=self.run_id)
        if rec.requires_explicit_operator_recovery:
            fb = self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.RECOVERY_ASSESSMENT,
                    evidence_key=f"unresolved-{fencing_token}-{len(rec.unresolved_attempts)}",
                    recovery_assessment=rec,
                )
            )
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.RECONCILIATION_REQUIRED.value,
            )
            return AutonomousStepOutcome(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                lifecycle_state=AutonomousLifecycleState.RECONCILIATION_REQUIRED,
                step_executed=False,
                feedback_decision=fb,
                blocked_reason=rec.message,
                no_progress_streak=no_progress_streak,
                summary=self.inspect_campaign(),
            )

        # Ensure study is initialized and check pending Optuna tells before proposing
        self.study_manager.ensure_study_initialized(self.campaign_id)
        bindings_before = self.trial_registry.list_trial_bindings(self.campaign_id)
        if any(b.lifecycle_state == TrialLifecycleState.TELL_PENDING for b in bindings_before):
            self.feedback_processor.process(
                FeedbackInput(
                    campaign_id=self.campaign_id,
                    source=FeedbackSource.REGISTRY_STATE,
                    evidence_key=f"pending-tell-{fencing_token}-{uuid.uuid4().hex[:8]}",
                )
            )

        snap_before = self.campaign_registry.get_budget_snapshot(self.campaign_id)
        if snap_before.baseline_used == 0:
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.RUNNING_BASELINE.value,
            )

        # Delegate ONE step to MockOptimizationDriver under verified controller lease
        step_res = self.driver.run_step(
            execute_pending_retries=True,
            allow_tell_synchronization=True,
            owner_token=owner_token,
            fencing_token=fencing_token,
        )

        # Locate latest attempt record if any reservation was created
        attempts_after = self.campaign_registry.list_execution_attempts(self.campaign_id)
        matched_attempt = None
        if step_res.experiment_id is not None and step_res.attempt is not None:
            matched_attempt = next(
                (
                    a
                    for a in reversed(attempts_after)
                    if a.experiment_id == step_res.experiment_id and a.attempt == step_res.attempt
                ),
                None,
            )

        snap_after = self.campaign_registry.get_budget_snapshot(self.campaign_id)
        if matched_attempt is not None:
            ev_key = f"exec:{matched_attempt.reservation_id}:{step_res.status}"
        elif step_res.status == "DUPLICATE_REJECTED":
            ev_key = f"dup:t{step_res.optuna_trial_number if step_res.optuna_trial_number is not None else 'na'}:{snap_after.duplicate_proposals}"
        else:
            ev_key = f"step:{step_res.status}:{step_res.experiment_id or 'camp'}:t{step_res.optuna_trial_number if step_res.optuna_trial_number is not None else 'na'}:r{snap_after.total_reservations_used}:f{fencing_token}"

        fb = self.feedback_processor.process(
            FeedbackInput(
                campaign_id=self.campaign_id,
                source=FeedbackSource.OPTUNA_STEP,
                evidence_key=ev_key,
                experiment_id=step_res.experiment_id,
                attempt=step_res.attempt,
                optuna_trial_number=step_res.optuna_trial_number,
                reservation_id=matched_attempt.reservation_id if matched_attempt is not None else None,
                step_result=step_res,
            )
        )

        cls_rec: OptimizationClosureRecord | None = None
        if fb.action in (
            OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            OrchestrationAction.CLOSE_OPTIMIZATION_FAILURE_POLICY,
        ) or step_res.optimization_closed:
            study_rec = self.trial_registry.get_study_record(self.campaign_id)
            cls_rec = persist_closure_record(
                self.campaign_registry,
                self.trial_registry,
                self.campaign_id,
                study_name=study_rec.study_name if study_rec is not None else step_res.study_name,
                close_reason=fb.reason_code if not step_res.optimization_closed else step_res.reason,
            )
        elif fb.action == OrchestrationAction.SCHEDULE_AUTHORIZED_RETRY:
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.RETRY_PENDING.value,
            )
        elif fb.action == OrchestrationAction.HALT_FOR_RECONCILIATION:
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.RECONCILIATION_REQUIRED.value,
            )
        elif fb.action == OrchestrationAction.CONTINUE_OPTIMIZATION:
            self.campaign_registry.set_orchestration_state(
                self.campaign_id,
                AutonomousLifecycleState.OPTIMIZING.value,
            )

        advancing = step_res.status in (
            "BASELINE_COMPLETED",
            "TRIAL_COMPLETED",
            "TRIAL_FAILED",
            "RETRY_PENDING",
            "RETRY_COMPLETED",
            "RETRY_FAILED",
        )
        new_streak = 0 if advancing else no_progress_streak + 1
        summary = self.inspect_campaign()

        return AutonomousStepOutcome(
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            lifecycle_state=summary.lifecycle_state,
            step_executed=True,
            optimization_step=step_res,
            feedback_decision=fb,
            closure_record=cls_rec,
            no_progress_streak=new_streak,
            summary=summary,
        )

    def run_step(self) -> AutonomousStepOutcome:
        """Execute a single bounded autonomous step under exclusive lease protection."""

        self._ensure_campaign_session()
        lease = self._acquire_lease()
        try:
            return self._run_step_with_lease(
                owner_token=lease.owner_token,
                fencing_token=lease.fencing_token,
            )
        finally:
            self._release_lease(lease.owner_token, lease.fencing_token)

    def run_campaign(
        self,
        *,
        max_steps: int = 30,
        max_no_progress_streak: int = 5,
    ) -> AutonomousRunResult:
        """Execute bounded autonomous loop until closure, block, pause, reconciliation, or guard."""

        validate_strict_int(max_steps, minimum=1, maximum=100)
        validate_strict_int(max_no_progress_streak, minimum=1, maximum=25)

        self.initialize_campaign()
        lease = self._acquire_lease()
        steps: list[AutonomousStepOutcome] = []
        streak = 0
        terminated_reason = "MAX_STEPS_BOUND_REACHED"
        final_closure: OptimizationClosureRecord | None = load_closure_record(
            self.campaign_registry,
            self.campaign_id,
        )

        try:
            for _ in range(max_steps):
                outcome = self._run_step_with_lease(
                    owner_token=lease.owner_token,
                    fencing_token=lease.fencing_token,
                    no_progress_streak=streak,
                )
                steps.append(outcome)
                streak = outcome.no_progress_streak
                if outcome.closure_record is not None:
                    final_closure = outcome.closure_record

                if outcome.lifecycle_state in (
                    AutonomousLifecycleState.OPTIMIZATION_CLOSED,
                    AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
                ):
                    terminated_reason = (
                        final_closure.close_reason
                        if final_closure is not None
                        else "OPTIMIZATION_CLOSED"
                    )
                    break
                if outcome.lifecycle_state == AutonomousLifecycleState.BLOCKED_INTEGRITY:
                    terminated_reason = outcome.blocked_reason or "BLOCKED_INTEGRITY"
                    break
                if outcome.lifecycle_state == AutonomousLifecycleState.RECONCILIATION_REQUIRED:
                    terminated_reason = outcome.blocked_reason or "RECONCILIATION_REQUIRED"
                    break
                if outcome.lifecycle_state == AutonomousLifecycleState.PAUSED:
                    terminated_reason = outcome.blocked_reason or "PAUSED"
                    break
                if not outcome.step_executed:
                    terminated_reason = outcome.blocked_reason or outcome.lifecycle_state.value
                    break
                if streak >= max_no_progress_streak:
                    terminated_reason = (
                        f"No-progress loop guard triggered after {streak} consecutive non-advancing step(s)"
                    )
                    self.campaign_registry.pause_campaign(
                        self.campaign_id,
                        reason=terminated_reason,
                    )
                    break
        finally:
            self._release_lease(lease.owner_token, lease.fencing_token)

        summary = self.inspect_campaign()
        self._emit_attempt_observations()
        self._emit_campaign_observation(summary.lifecycle_state.value)
        return AutonomousRunResult(
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            steps_executed=sum(1 for s in steps if s.step_executed),
            final_lifecycle_state=summary.lifecycle_state,
            terminated_reason=terminated_reason,
            steps=tuple(steps),
            closure_record=final_closure,
            summary=summary,
        )
