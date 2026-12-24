"""Bounded Phase 7 MockOptimizationDriver connecting Optuna ask-and-tell with Phase 5 registry."""

from __future__ import annotations

import time
from typing import Literal

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import ClockAnomalyError, ControllerOwnershipError, sanitize_exception_message
from agent.optimization.reconciliation import extract_valid_oof_auroc, reconcile_campaign_and_study
from agent.optimization.study_manager import OptunaStudyManager, make_study_name
from agent.optimization.trial_models import (
    OptimizationRunSummary,
    OptimizationStepResult,
    TrialLifecycleState,
)
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner, make_optuna_experiment_id
from agent.planner_models import ProposalSource
from agent.registry import CampaignRegistry
from agent.registry_models import (
    CampaignState,
    LogicalExperimentState,
)
from shared.schemas import CandidateExecutionStatus
from agent.search_space import suggest_conditional_optuna_parameters
from agent.signatures import compute_experiment_signature


class MockOptimizationDriver:
    """Bounded synthetic Optuna ask-and-tell driver (strictly pre-Phase-8, Judge-isolated)."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        campaign_registry: CampaignRegistry,
        trial_registry: OptunaTrialRegistry,
        study_manager: OptunaStudyManager,
        planner: ExperimentPlanner,
        persistent_controller: PersistentAgentController,
        campaign_id: str,
        run_id: str,
        started_monotonic: float | None = None,
    ) -> None:
        ensure_execution_mode_supported(
            config,
            trainer=persistent_controller.controller.trainer,
            judge=persistent_controller.controller.judge,
        )
        self.config = config
        self.campaign_registry = campaign_registry
        self.trial_registry = trial_registry
        self.study_manager = study_manager
        self.planner = planner
        self.persistent_controller = persistent_controller
        self.campaign_id = campaign_id
        self.run_id = run_id
        self.started_monotonic = time.monotonic() if started_monotonic is None else started_monotonic

    def close_optimization_explicitly(self, *, reason: str = "Explicit operator stop") -> None:
        self.trial_registry.close_optimization(self.campaign_id, reason=reason)

    def _should_close_after_state(self) -> str | None:
        camp = self.campaign_registry.get_campaign(self.campaign_id)
        snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
        if camp.campaign_state != CampaignState.ACTIVE:
            return f"Campaign entered terminal state {camp.campaign_state.value}: {camp.stop_reason or 'stopped'}"
        exps = self.campaign_registry.list_logical_experiments(self.campaign_id)
        has_retry_pending = any(e.logical_state == LogicalExperimentState.RETRY_PENDING for e in exps)
        if snap.total_reservations_remaining <= 0:
            return "Total execution reservation budget (15) exhausted"
        if snap.optimized_remaining <= 0 and (not has_retry_pending or snap.retries_remaining <= 0):
            return "Optimized logical experiment budget (12) exhausted with no remaining retryable work"
        if snap.consecutive_failed_experiments >= 3:
            return "Consecutive failed logical experiments limit (3) reached"
        if snap.duplicate_proposals >= 20:
            return "Duplicate proposal limit (20) reached"
        return None

    def _maybe_close_optimization(self) -> str | None:
        camp = self.campaign_registry.get_campaign(self.campaign_id)
        if camp.optimization_closed:
            return camp.optimization_close_reason or "Optimization already permanently closed"
        reason = self._should_close_after_state()
        if reason is not None:
            self.trial_registry.close_optimization(self.campaign_id, reason=reason)
        return reason

    def run_step(
        self,
        *,
        execute_pending_retries: bool = True,
        allow_tell_synchronization: bool = True,
        owner_token: str | None = None,
        fencing_token: int | None = None,
    ) -> OptimizationStepResult:
        """Execute at most one bounded optimization step under durable controller ownership."""

        ensure_execution_mode_supported(
            self.config,
            trainer=self.persistent_controller.controller.trainer,
            judge=self.persistent_controller.controller.judge,
        )
        ephemeral_lease = None
        if owner_token is None:
            ephemeral_lease = self.campaign_registry.acquire_controller_lease(
                self.campaign_id,
                run_id=self.run_id,
            )
            eff_owner = ephemeral_lease.owner_token
            eff_fence = ephemeral_lease.fencing_token
        else:
            if fencing_token is None:
                raise ControllerOwnershipError("fencing_token required when owner_token supplied")
            self.campaign_registry.verify_controller_lease(
                self.campaign_id,
                owner_token=owner_token,
                fencing_token=fencing_token,
            )
            eff_owner = owner_token
            eff_fence = fencing_token

        try:
            return self._run_step_owned(
                execute_pending_retries=execute_pending_retries,
                allow_tell_synchronization=allow_tell_synchronization,
                owner_token=eff_owner,
                fencing_token=eff_fence,
            )
        finally:
            if ephemeral_lease is not None:
                try:
                    self.campaign_registry.release_controller_lease(
                        self.campaign_id,
                        owner_token=ephemeral_lease.owner_token,
                        fencing_token=ephemeral_lease.fencing_token,
                    )
                except Exception:
                    pass

    def _run_step_owned(
        self,
        *,
        execute_pending_retries: bool,
        allow_tell_synchronization: bool,
        owner_token: str,
        fencing_token: int,
    ) -> OptimizationStepResult:
        self.campaign_registry.verify_controller_lease(
            self.campaign_id,
            owner_token=owner_token,
            fencing_token=fencing_token,
        )
        camp = self.campaign_registry.get_campaign(self.campaign_id)
        study_name = make_study_name(self.campaign_id)

        # Ensure study is initialized or safely loaded first before reconciling
        study, _ = self.study_manager.ensure_study_initialized(self.campaign_id)

        # Reconcile pending tells / safe orphans / unresolved state before asking
        if allow_tell_synchronization:
            rec_report = reconcile_campaign_and_study(
                campaign_registry=self.campaign_registry,
                trial_registry=self.trial_registry,
                study_manager=self.study_manager,
                campaign_id=self.campaign_id,
                current_run_id=self.run_id,
            )
            if rec_report.reconciliation_required or not rec_report.safe_to_continue:
                snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
                return OptimizationStepResult(
                    status="RECONCILIATION_REQUIRED",
                    campaign_id=self.campaign_id,
                    run_id=self.run_id,
                    study_name=study_name,
                    optimization_closed=self.trial_registry.is_optimization_closed(self.campaign_id),
                    reconciliation_required=True,
                    budget_snapshot=snap,
                    reason="; ".join(rec_report.blocking_reasons) or "Unresolved state blocks optimization",
                )

        # Check permanent optimization closure (rejects study.ask & new proposals)
        camp = self.campaign_registry.get_campaign(self.campaign_id)
        if camp.blocked_integrity:
            snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
            return OptimizationStepResult(
                status="RECONCILIATION_REQUIRED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optimization_closed=camp.optimization_closed,
                reconciliation_required=True,
                budget_snapshot=snap,
                reason=camp.integrity_block_reason or "Campaign blocked by integrity incident",
            )
        if camp.optimization_closed:
            snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
            return OptimizationStepResult(
                status="OPTIMIZATION_CLOSED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optimization_closed=True,
                budget_snapshot=snap,
                reason=camp.optimization_close_reason or "Optimization permanently closed",
            )

        # Persistent between-step campaign elapsed-time check (UTC deadline + clock anomaly check)
        try:
            persisted_exceeded, timing_msg = self.campaign_registry.check_campaign_timing(
                self.campaign_id
            )
        except ClockAnomalyError as exc:
            snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
            return OptimizationStepResult(
                status="RECONCILIATION_REQUIRED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optimization_closed=camp.optimization_closed,
                reconciliation_required=True,
                budget_snapshot=snap,
                reason=sanitize_exception_message(exc, context_label="Timing check"),
            )

        max_secs = self.config.resource_policy.provisional_campaign_duration_minutes * 60.0
        monotonic_exceeded = (time.monotonic() - self.started_monotonic) > max_secs
        if persisted_exceeded or monotonic_exceeded:
            close_msg = (
                timing_msg
                if persisted_exceeded
                else (
                    f"Between-step elapsed campaign duration exceeded provisional limit "
                    f"({self.config.resource_policy.provisional_campaign_duration_minutes} minutes)"
                )
            )
            self.trial_registry.close_optimization(self.campaign_id, reason=close_msg)
            snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
            return OptimizationStepResult(
                status="OPTIMIZATION_CLOSED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optimization_closed=True,
                budget_snapshot=snap,
                reason=close_msg,
            )

        snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)

        # 1. Execute dummy baseline outside Optuna study if not yet run
        if snap.baseline_used == 0:
            if snap.total_reservations_remaining <= 0 or camp.campaign_state != CampaignState.ACTIVE:
                reason = self._maybe_close_optimization() or "Cannot execute baseline; budget exhausted"
                return OptimizationStepResult(
                    status="OPTIMIZATION_CLOSED",
                    campaign_id=self.campaign_id,
                    run_id=self.run_id,
                    study_name=study_name,
                    optimization_closed=self.trial_registry.is_optimization_closed(self.campaign_id),
                    budget_snapshot=snap,
                    reason=reason,
                )
            proposal, req = self.planner.plan_dummy_baseline(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
            )
            exec_out = self.persistent_controller.execute(req, skip_mock_judge=True)
            close_reason = self._maybe_close_optimization()
            if exec_out.reconciliation_required:
                base_status = "RECONCILIATION_REQUIRED"
                base_reason = "Dummy baseline encountered unresolved persistence/tracking uncertainty."
            elif exec_out.trainer_status == CandidateExecutionStatus.SUCCESS:
                base_status = "BASELINE_COMPLETED"
                base_reason = "Initial dummy_prior baseline executed outside Optuna study."
            else:
                exps = self.campaign_registry.list_logical_experiments(self.campaign_id)
                b_exp = next((e for e in exps if e.experiment_id == proposal.experiment_id), None)
                if b_exp is not None and b_exp.logical_state == LogicalExperimentState.RETRY_PENDING:
                    base_status = "RETRY_PENDING"
                    base_reason = "Initial dummy_prior baseline failed transiently and is eligible for retry."
                else:
                    base_status = "TRIAL_FAILED"
                    base_reason = "Initial dummy_prior baseline execution failed."
            return OptimizationStepResult(
                status=base_status,
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=None,
                experiment_id=proposal.experiment_id,
                attempt=1,
                model_type=proposal.model_type,
                proposal_source=proposal.proposal_source,
                objective_value=exec_out.objective_value,
                trainer_invocation_count=exec_out.trainer_invocation_count,
                judge_invocation_count=0,
                optimization_closed=close_reason is not None,
                reconciliation_required=exec_out.reconciliation_required,
                budget_snapshot=exec_out.budget_snapshot or self.campaign_registry.get_budget_snapshot(self.campaign_id),
                reason=base_reason,
            )

        # 2. Execute pending authorized retry WITHOUT calling study.ask()
        if execute_pending_retries and snap.retries_remaining > 0 and snap.total_reservations_remaining > 0:
            exps = self.campaign_registry.list_logical_experiments(self.campaign_id)
            retry_exp = next(
                (e for e in exps if e.logical_state == LogicalExperimentState.RETRY_PENDING),
                None,
            )
            if retry_exp is not None:
                binding = self.trial_registry.get_binding_by_experiment(
                    self.campaign_id, retry_exp.experiment_id
                )
                trial_num = binding.optuna_trial_number if binding is not None else None
                proposal, req = self.planner.plan_authorized_retry(
                    campaign_id=self.campaign_id,
                    run_id=self.run_id,
                    experiment_id=retry_exp.experiment_id,
                    optuna_trial_number=trial_num,
                )
                exec_out = self.persistent_controller.execute(req, skip_mock_judge=True)
                return self._finalize_optuna_trial_outcome(
                    study=study,
                    study_name=study_name,
                    trial_number=trial_num,
                    experiment_id=retry_exp.experiment_id,
                    attempt=2,
                    model_type=retry_exp.model_type,
                    proposal_source=ProposalSource.RETRY_POLICY,
                    request=req,
                    exec_out=exec_out,
                    is_retry=True,
                )

        # 3. Check stop conditions BEFORE calling study.ask()
        stop_reason = self._maybe_close_optimization()
        if stop_reason is not None:
            return OptimizationStepResult(
                status="OPTIMIZATION_CLOSED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optimization_closed=True,
                budget_snapshot=self.campaign_registry.get_budget_snapshot(self.campaign_id),
                reason=stop_reason,
            )

        # 4. Ask Optuna for next trial
        trial = self.study_manager.ask_trial(study)
        tnum = trial.number
        is_startup = bool(trial.user_attrs.get("startup_coverage", False))
        prop_source = ProposalSource.STARTUP_COVERAGE if is_startup else ProposalSource.OPTUNA_TPE
        provisional_exp_id = f"exp-opt-asked-t{tnum:04d}"

        self.trial_registry.record_asked_trial(
            campaign_id=self.campaign_id,
            study_name=study_name,
            optuna_trial_number=tnum,
            proposed_experiment_id=provisional_exp_id,
        )

        # 5. Suggest conditional params and validate against V4 search policy
        try:
            supported = tuple(self.config.optimization.supported_optimization_models)
            model_type, canonical_hp = suggest_conditional_optuna_parameters(
                trial,
                supported_models=supported,
            )
            prop, req = self.planner.plan_optimized_proposal(
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                model_type=model_type,
                hyperparameters=canonical_hp,
                optuna_trial_number=tnum,
                proposal_source=prop_source,
            )
        except Exception as exc:
            err_msg = sanitize_exception_message(exc, context_label="Proposal validation")
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                lifecycle_state=TrialLifecycleState.INVALID_PROPOSAL,
                intended_optuna_state="FAIL",
                reason=err_msg[:300],
            )
            self.study_manager.tell_trial(study, tnum, state="FAIL")
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                lifecycle_state=TrialLifecycleState.INVALID_PROPOSAL,
                told_optuna_state="FAIL",
            )
            return OptimizationStepResult(
                status="TRIAL_FAILED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                experiment_id=provisional_exp_id,
                attempt=1,
                optuna_trial_state="FAIL",
                optimization_closed=self._maybe_close_optimization() is not None,
                budget_snapshot=self.campaign_registry.get_budget_snapshot(self.campaign_id),
                reason=err_msg,
            )

        sig = compute_experiment_signature(
            req,
            training_protocol_version=self.config.dataset_and_evaluation.training_protocol_version,
        )
        self.trial_registry.update_binding(
            campaign_id=self.campaign_id,
            study_name=study_name,
            optuna_trial_number=tnum,
            proposed_experiment_id=prop.experiment_id,
            model_type=prop.model_type,
            requested_hyperparameters=prop.hyperparameters,
            experiment_signature=sig,
            proposal_source=prop_source,
            lifecycle_state=TrialLifecycleState.PROPOSAL_VALIDATED,
        )

        # 6. Execute via PersistentAgentController (reserves in SQLite, runs Trainer without Judge)
        exec_out = self.persistent_controller.execute(req, skip_mock_judge=True)

        if exec_out.execution_status == "DUPLICATE_REJECTED":
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                lifecycle_state=TrialLifecycleState.DUPLICATE_REJECTED,
                intended_optuna_state="FAIL",
                reason="Duplicate scientific signature rejected by registry without slot consumption.",
            )
            self.study_manager.tell_trial(study, tnum, state="FAIL")
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                lifecycle_state=TrialLifecycleState.DUPLICATE_REJECTED,
                told_optuna_state="FAIL",
            )
            close_reason = self._maybe_close_optimization()
            return OptimizationStepResult(
                status="DUPLICATE_REJECTED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=tnum,
                experiment_id=prop.experiment_id,
                attempt=1,
                model_type=prop.model_type,
                proposal_source=prop_source,
                optuna_trial_state="FAIL",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                optimization_closed=close_reason is not None,
                budget_snapshot=exec_out.budget_snapshot or self.campaign_registry.get_budget_snapshot(self.campaign_id),
                reason="Duplicate scientific proposal blocked and Optuna trial marked FAIL.",
            )

        return self._finalize_optuna_trial_outcome(
            study=study,
            study_name=study_name,
            trial_number=tnum,
            experiment_id=prop.experiment_id,
            attempt=1,
            model_type=prop.model_type,
            proposal_source=prop_source,
            request=req,
            exec_out=exec_out,
            is_retry=False,
        )

    def _finalize_optuna_trial_outcome(
        self,
        *,
        study,
        study_name: str,
        trial_number: int | None,
        experiment_id: str,
        attempt: int,
        model_type: str,
        proposal_source: ProposalSource,
        request,
        exec_out,
        is_retry: bool,
    ) -> OptimizationStepResult:
        res_id = exec_out.reservation_id
        snap = exec_out.budget_snapshot or self.campaign_registry.get_budget_snapshot(self.campaign_id)

        if trial_number is None:
            # Edge fallback: baseline retry without Optuna trial
            if exec_out.reconciliation_required:
                r_stat = "RECONCILIATION_REQUIRED"
            elif exec_out.trainer_status == CandidateExecutionStatus.SUCCESS:
                r_stat = "RETRY_COMPLETED"
            else:
                r_stat = "RETRY_FAILED"
            return OptimizationStepResult(
                status=r_stat,
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                experiment_id=experiment_id,
                attempt=attempt,
                model_type=model_type,
                proposal_source=proposal_source,
                objective_value=exec_out.objective_value,
                trainer_invocation_count=exec_out.trainer_invocation_count,
                judge_invocation_count=0,
                reconciliation_required=exec_out.reconciliation_required,
                optimization_closed=self._maybe_close_optimization() is not None,
                budget_snapshot=snap,
                reason="Non-Optuna retry finished.",
            )

        if exec_out.reconciliation_required:
            exps = self.campaign_registry.list_logical_experiments(self.campaign_id)
            bound_id = experiment_id if any(e.experiment_id == experiment_id for e in exps) else None
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                bound_experiment_id=bound_id,
                last_reservation_id=res_id,
                lifecycle_state=TrialLifecycleState.RECONCILIATION_REQUIRED,
                reason=(
                    exec_out.error_details.message[:250]
                    if exec_out.error_details is not None
                    else "Execution uncertainty requires reconciliation"
                ),
            )
            return OptimizationStepResult(
                status="RECONCILIATION_REQUIRED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                experiment_id=experiment_id,
                attempt=attempt,
                model_type=model_type,
                proposal_source=proposal_source,
                optuna_trial_state="RUNNING",
                trainer_invocation_count=exec_out.trainer_invocation_count,
                judge_invocation_count=0,
                reconciliation_required=True,
                optimization_closed=self.trial_registry.is_optimization_closed(self.campaign_id),
                budget_snapshot=snap,
                reason="Unresolved execution uncertainty blocks Optuna reporting until reconciled.",
            )

        if exec_out.execution_status == "BUDGET_REJECTED":
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                lifecycle_state=TrialLifecycleState.FAILED,
                intended_optuna_state="FAIL",
                reason="Rejected before reservation due to budget/policy constraint.",
            )
            self.study_manager.tell_trial(study, trial_number, state="FAIL")
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                lifecycle_state=TrialLifecycleState.FAILED,
                told_optuna_state="FAIL",
            )
            return OptimizationStepResult(
                status="RETRY_FAILED" if is_retry else "TRIAL_FAILED",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                experiment_id=experiment_id,
                attempt=attempt,
                model_type=model_type,
                proposal_source=proposal_source,
                optuna_trial_state="FAIL",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                optimization_closed=self._maybe_close_optimization() is not None,
                budget_snapshot=snap,
                reason="Reservation rejected by campaign budget policy.",
            )

        # Bind logical experiment & latest reservation
        exps = self.campaign_registry.list_logical_experiments(self.campaign_id)
        exp_rec = next((e for e in exps if e.experiment_id == experiment_id), None)
        bound_id = exp_rec.experiment_id if exp_rec is not None else None

        # Pending retry: keep Optuna trial unresolved (RUNNING)
        if exp_rec is not None and exp_rec.logical_state == LogicalExperimentState.RETRY_PENDING:
            self.trial_registry.update_binding(
                campaign_id=self.campaign_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                bound_experiment_id=bound_id,
                last_reservation_id=res_id,
                lifecycle_state=TrialLifecycleState.RETRY_PENDING,
                reason="Attempt 1 transient failure eligible for attempt 2 retry; Optuna trial kept RUNNING.",
            )
            return OptimizationStepResult(
                status="RETRY_PENDING",
                campaign_id=self.campaign_id,
                run_id=self.run_id,
                study_name=study_name,
                optuna_trial_number=trial_number,
                experiment_id=experiment_id,
                attempt=attempt,
                model_type=model_type,
                proposal_source=proposal_source,
                optuna_trial_state="RUNNING",
                trainer_invocation_count=exec_out.trainer_invocation_count,
                judge_invocation_count=0,
                optimization_closed=False,
                budget_snapshot=snap,
                reason="Approved transient TRAINING_FAILED on attempt 1; keeping original Optuna trial open for attempt 2.",
            )

        # Terminal execution outcome -> validate candidate objective strictly from persisted evidence
        persisted = (
            self.campaign_registry.load_persisted_outcome(res_id)
            if res_id is not None
            else None
        )
        if (
            persisted is not None
            and persisted.candidate_result is not None
            and persisted.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"
        ):
            extraction = extract_valid_oof_auroc(
                persisted.candidate_result,
                expected_request=request,
            )
        else:
            from agent.optimization.trial_models import ObjectiveExtractionResult

            extraction = ObjectiveExtractionResult(
                valid=False,
                objective_value=None,
                terminal_optuna_state="FAIL",
                reason=(
                    persisted.error_details.error_code.value
                    if persisted is not None and persisted.error_details is not None
                    else f"execution_status:{exec_out.execution_status}"
                ),
            )

        intended_state: Literal["COMPLETE", "FAIL"] = extraction.terminal_optuna_state
        intended_val = extraction.objective_value

        self.trial_registry.update_binding(
            campaign_id=self.campaign_id,
            study_name=study_name,
            optuna_trial_number=trial_number,
            bound_experiment_id=bound_id,
            last_reservation_id=res_id,
            lifecycle_state=TrialLifecycleState.TELL_PENDING,
            intended_optuna_state=intended_state,
            intended_objective_value=intended_val,
            reason=extraction.reason,
        )

        self.study_manager.tell_trial(
            study,
            trial_number,
            state=intended_state,
            value=intended_val,
        )

        self.trial_registry.update_binding(
            campaign_id=self.campaign_id,
            study_name=study_name,
            optuna_trial_number=trial_number,
            lifecycle_state=TrialLifecycleState.TOLD,
            told_optuna_state=intended_state,
            told_objective_value=intended_val,
        )

        close_reason = self._maybe_close_optimization()
        if intended_state == "COMPLETE":
            step_status = "RETRY_COMPLETED" if is_retry else "TRIAL_COMPLETED"
        else:
            step_status = "RETRY_FAILED" if is_retry else "TRIAL_FAILED"

        return OptimizationStepResult(
            status=step_status,
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            study_name=study_name,
            optuna_trial_number=trial_number,
            experiment_id=experiment_id,
            attempt=attempt,
            model_type=model_type,
            proposal_source=proposal_source,
            objective_value=intended_val,
            optuna_trial_state=intended_state,
            trainer_invocation_count=exec_out.trainer_invocation_count,
            judge_invocation_count=0,
            optimization_closed=close_reason is not None,
            budget_snapshot=self.campaign_registry.get_budget_snapshot(self.campaign_id),
            reason=extraction.reason,
        )

    def run_bounded(
        self,
        *,
        max_steps: int,
        owner_token: str | None = None,
        fencing_token: int | None = None,
    ) -> OptimizationRunSummary:
        """Execute up to `max_steps` bounded optimization steps under exclusive ownership."""

        if type(max_steps) is not int or max_steps < 1 or max_steps > 100:
            raise ValueError("max_steps must be a strict integer in [1, 100]")

        held_lease = None
        if owner_token is None:
            held_lease = self.campaign_registry.acquire_controller_lease(
                self.campaign_id,
                run_id=self.run_id,
            )
            eff_owner = held_lease.owner_token
            eff_fence = held_lease.fencing_token
        else:
            if fencing_token is None:
                raise ControllerOwnershipError("fencing_token required when owner_token supplied")
            eff_owner = owner_token
            eff_fence = fencing_token

        steps: list[OptimizationStepResult] = []
        try:
            for _ in range(max_steps):
                step_res = self.run_step(
                    owner_token=eff_owner,
                    fencing_token=eff_fence,
                )
                steps.append(step_res)
                if step_res.status in ("OPTIMIZATION_CLOSED", "RECONCILIATION_REQUIRED"):
                    break
        finally:
            if held_lease is not None:
                try:
                    self.campaign_registry.release_controller_lease(
                        self.campaign_id,
                        owner_token=held_lease.owner_token,
                        fencing_token=held_lease.fencing_token,
                    )
                except Exception:
                    pass

        snap = self.campaign_registry.get_budget_snapshot(self.campaign_id)
        camp = self.campaign_registry.get_campaign(self.campaign_id)
        bindings = self.trial_registry.list_trial_bindings(self.campaign_id)
        completed_with_obj = [
            b
            for b in bindings
            if b.told_optuna_state == "COMPLETE" and b.told_objective_value is not None
        ]
        best_binding = (
            max(completed_with_obj, key=lambda b: float(b.told_objective_value or 0.0))
            if completed_with_obj
            else None
        )
        return OptimizationRunSummary(
            campaign_id=self.campaign_id,
            run_id=self.run_id,
            study_name=make_study_name(self.campaign_id),
            steps_executed=len(steps),
            baseline_executed=snap.baseline_used > 0,
            trials_completed=sum(1 for b in bindings if b.told_optuna_state == "COMPLETE"),
            trials_failed=sum(1 for b in bindings if b.told_optuna_state == "FAIL"),
            duplicates_rejected=snap.duplicate_proposals,
            retries_executed=snap.retries_used,
            best_observed_auroc=(
                best_binding.told_objective_value if best_binding is not None else None
            ),
            best_experiment_id=(
                best_binding.bound_experiment_id if best_binding is not None else None
            ),
            best_model_type=best_binding.model_type if best_binding is not None else None,
            optimization_closed=camp.optimization_closed,
            close_reason=camp.optimization_close_reason,
            budget_snapshot=snap,
            steps=tuple(steps),
        )
