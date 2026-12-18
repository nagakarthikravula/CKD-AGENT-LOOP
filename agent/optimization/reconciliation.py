"""Strict objective extraction and cross-DB crash reconciliation for Phase 7."""

from __future__ import annotations

import math

from optuna.trial import TrialState

from agent.errors import ReconciliationRequiredError
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_models import (
    ObjectiveExtractionResult,
    OptimizationReconciliationReport,
    TrialLifecycleState,
)
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.registry_models import (
    AttemptState,
    LogicalExperimentState,
    UNRESOLVED_ATTEMPT_STATES,
)
from shared.schemas import (
    CandidateExecutionStatus,
    CandidateResult,
    EvaluationScope,
    ExperimentRequest,
    revalidate_candidate_result,
    revalidate_experiment_request,
    validate_request_result_binding,
)


def extract_valid_oof_auroc(
    candidate_result: CandidateResult,
    *,
    expected_request: ExperimentRequest,
) -> ObjectiveExtractionResult:
    """Validate CandidateResult strictly and extract only pooled cv_metrics.auroc.

    Never reads validation_metrics, fold-mean AUROC, Mock Judge verdict, accuracy, or
    restricted metrics, and never substitutes 0.0 for an undefined primary AUROC.
    """

    req = revalidate_experiment_request(expected_request)
    try:
        res = revalidate_candidate_result(candidate_result)
    except Exception as exc:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason=f"candidate_revalidation_failed:{type(exc).__name__}",
        )

    if res.status != CandidateExecutionStatus.SUCCESS:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="candidate_status_not_success",
        )

    try:
        validate_request_result_binding(req, res)
    except Exception as exc:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason=f"request_result_binding_failed:{type(exc).__name__}",
        )

    if res.cv_metrics is None:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="missing_cv_metrics",
        )

    if res.cv_metrics.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_OOF:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason=f"invalid_evaluation_scope:{res.cv_metrics.evaluation_scope.value}",
        )

    if res.cv_metrics.fold_index is not None:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="pooled_cv_metrics_must_have_null_fold_index",
        )

    auroc = res.cv_metrics.auroc
    if auroc is None:
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="undefined_primary_auroc",
        )

    if type(auroc) not in (int, float) or type(auroc) is bool or not math.isfinite(float(auroc)):
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="nonfinite_auroc",
        )

    val = float(auroc)
    if not (0.0 <= val <= 1.0):
        return ObjectiveExtractionResult(
            valid=False,
            objective_value=None,
            terminal_optuna_state="FAIL",
            reason="out_of_range_auroc",
        )

    return ObjectiveExtractionResult(
        valid=True,
        objective_value=val,
        terminal_optuna_state="COMPLETE",
        reason="valid_pooled_oof_auroc",
    )


def reconcile_campaign_and_study(
    *,
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry,
    study_manager: OptunaStudyManager,
    campaign_id: str,
    current_run_id: str,
) -> OptimizationReconciliationReport:
    """Reconcile Optuna study storage and authoritative CampaignRegistry conservatively.

    Handles:
      - TELL_PENDING / EXECUTION_COMPLETED idempotent sync without re-running Trainer.
      - Conflicting Optuna terminal evidence -> fail-closed ReconciliationRequiredError.
      - Orphaned Optuna RUNNING trials proven to have no reservation/Trainer call -> FAIL.
      - ASKED/PROPOSAL_VALIDATED/BOUND trials with no reservation -> FAIL cleanly.
      - Already reconciled INTERRUPTED attempts -> FAIL Optuna trial cleanly.
      - Unresolved RESERVED/RUNNING/RECONCILIATION_REQUIRED attempts -> block new optimization.
    """

    study_rec = trial_registry.get_study_record(campaign_id)
    if study_rec is None:
        rec = campaign_registry.assess_recovery(campaign_id, current_run_id=current_run_id)
        return OptimizationReconciliationReport(
            campaign_id=campaign_id,
            study_name=None,
            pending_tells_synced=0,
            orphaned_trials_failed=0,
            pre_reservation_trials_failed=0,
            interrupted_bindings_failed=0,
            reconciliation_required=rec.requires_explicit_operator_recovery,
            safe_to_continue=rec.safe_to_execute_new_work,
            blocking_reasons=(rec.message,) if rec.requires_explicit_operator_recovery else (),
        )

    study, _ = study_manager.load_existing_study(campaign_id)
    study_trials = {t.number: t for t in study.get_trials(deepcopy=False)}
    bindings = trial_registry.list_trial_bindings(campaign_id)
    bindings_by_num = {b.optuna_trial_number: b for b in bindings}
    attempts = campaign_registry.list_execution_attempts(campaign_id)
    attempts_by_res = {a.reservation_id: a for a in attempts}
    exps_by_id = {
        e.experiment_id: e for e in campaign_registry.list_logical_experiments(campaign_id)
    }
    unresolved_attempts = [a for a in attempts if a.attempt_state in UNRESOLVED_ATTEMPT_STATES]

    pending_synced = 0
    orphaned_failed = 0
    pre_res_failed = 0
    interrupted_failed = 0
    blocking: list[str] = []

    # 1. Sync pending tells / verify already-told trials against authoritative local evidence
    for b in bindings:
        opt_trial = study_trials.get(b.optuna_trial_number)
        if opt_trial is None:
            blocking.append(
                f"Optuna trial {b.optuna_trial_number} missing from study storage for binding {b.proposed_experiment_id}"
            )
            continue

        if b.lifecycle_state in (
            TrialLifecycleState.EXECUTION_COMPLETED,
            TrialLifecycleState.TELL_PENDING,
        ):
            if b.intended_optuna_state is None:
                blocking.append(
                    f"Binding for trial {b.optuna_trial_number} lacks intended_optuna_state"
                )
                continue
            if opt_trial.state == TrialState.RUNNING:
                study_manager.tell_trial(
                    study,
                    b.optuna_trial_number,
                    state=b.intended_optuna_state,
                    value=b.intended_objective_value,
                )
                trial_registry.update_binding(
                    campaign_id=campaign_id,
                    study_name=study_rec.study_name,
                    optuna_trial_number=b.optuna_trial_number,
                    lifecycle_state=TrialLifecycleState.TOLD,
                    told_optuna_state=b.intended_optuna_state,
                    told_objective_value=b.intended_objective_value,
                    reason="pending_tell_recovered_from_durable_registry",
                )
                pending_synced += 1
            elif opt_trial.state in (TrialState.COMPLETE, TrialState.FAIL):
                actual_state = "COMPLETE" if opt_trial.state == TrialState.COMPLETE else "FAIL"
                actual_val = opt_trial.value if actual_state == "COMPLETE" else None
                same_state = actual_state == b.intended_optuna_state
                same_val = (
                    (actual_val is None and b.intended_objective_value is None)
                    or (
                        actual_val is not None
                        and b.intended_objective_value is not None
                        and math.isclose(actual_val, b.intended_objective_value, rel_tol=0.0, abs_tol=1e-12)
                    )
                )
                if same_state and same_val:
                    trial_registry.update_binding(
                        campaign_id=campaign_id,
                        study_name=study_rec.study_name,
                        optuna_trial_number=b.optuna_trial_number,
                        lifecycle_state=TrialLifecycleState.TOLD,
                        told_optuna_state=actual_state,
                        told_objective_value=actual_val,
                        reason="idempotent_tell_acknowledged_matching_optuna_state",
                    )
                    pending_synced += 1
                else:
                    trial_registry.update_binding(
                        campaign_id=campaign_id,
                        study_name=study_rec.study_name,
                        optuna_trial_number=b.optuna_trial_number,
                        lifecycle_state=TrialLifecycleState.RECONCILIATION_REQUIRED,
                        reason=(
                            f"Conflicting Optuna state ({actual_state}, {actual_val}) vs "
                            f"registry ({b.intended_optuna_state}, {b.intended_objective_value})"
                        ),
                    )
                    blocking.append(
                        f"Conflicting Optuna terminal state on trial {b.optuna_trial_number}"
                    )
            else:
                blocking.append(
                    f"Unexpected Optuna state {opt_trial.state.name} on pending trial {b.optuna_trial_number}"
                )

        elif b.lifecycle_state in (
            TrialLifecycleState.ASKED,
            TrialLifecycleState.PROPOSAL_VALIDATED,
            TrialLifecycleState.BOUND,
        ):
            # Interrupted BEFORE reserving a slot in CampaignRegistry (no reservation_id, no logical experiment)
            if b.last_reservation_id is None and b.bound_experiment_id is None and not unresolved_attempts:
                if opt_trial.state == TrialState.RUNNING:
                    study_manager.tell_trial(study, b.optuna_trial_number, state="FAIL")
                trial_registry.update_binding(
                    campaign_id=campaign_id,
                    study_name=study_rec.study_name,
                    optuna_trial_number=b.optuna_trial_number,
                    lifecycle_state=TrialLifecycleState.FAILED,
                    intended_optuna_state="FAIL",
                    told_optuna_state="FAIL",
                    reason="pre_reservation_interruption_verified_no_trainer_call",
                    clear_intended_objective=True,
                )
                pre_res_failed += 1
            else:
                blocking.append(
                    f"Binding for trial {b.optuna_trial_number} in state {b.lifecycle_state.value} requires operator inspection"
                )

        elif b.lifecycle_state in (
            TrialLifecycleState.EXECUTION_RESERVED,
            TrialLifecycleState.RETRY_PENDING,
        ):
            att = attempts_by_res.get(b.last_reservation_id or "") if b.last_reservation_id else None
            if att is not None and att.attempt_state == AttemptState.INTERRUPTED:
                if opt_trial.state == TrialState.RUNNING:
                    study_manager.tell_trial(study, b.optuna_trial_number, state="FAIL")
                trial_registry.update_binding(
                    campaign_id=campaign_id,
                    study_name=study_rec.study_name,
                    optuna_trial_number=b.optuna_trial_number,
                    lifecycle_state=TrialLifecycleState.FAILED,
                    intended_optuna_state="FAIL",
                    told_optuna_state="FAIL",
                    reason="reconciled_interrupted_execution_attempt",
                    clear_intended_objective=True,
                )
                interrupted_failed += 1
            elif att is not None and att.attempt_state in UNRESOLVED_ATTEMPT_STATES:
                blocking.append(
                    f"Bound attempt {att.reservation_id} ({att.attempt_state.value}) is unresolved"
                )
            elif b.lifecycle_state == TrialLifecycleState.RETRY_PENDING and b.bound_experiment_id:
                exp_rec = exps_by_id.get(b.bound_experiment_id)
                if exp_rec is not None and exp_rec.logical_state == LogicalExperimentState.FAILED:
                    if opt_trial.state == TrialState.RUNNING:
                        study_manager.tell_trial(study, b.optuna_trial_number, state="FAIL")
                    trial_registry.update_binding(
                        campaign_id=campaign_id,
                        study_name=study_rec.study_name,
                        optuna_trial_number=b.optuna_trial_number,
                        lifecycle_state=TrialLifecycleState.FAILED,
                        intended_optuna_state="FAIL",
                        told_optuna_state="FAIL",
                        reason="retry_pending_experiment_terminalized_failed",
                        clear_intended_objective=True,
                    )
                    interrupted_failed += 1

        elif b.lifecycle_state == TrialLifecycleState.RECONCILIATION_REQUIRED:
            blocking.append(
                f"Trial {b.optuna_trial_number} binding marked RECONCILIATION_REQUIRED: {b.reason or 'operator review required'}"
            )

    # 2. Detect orphaned Optuna RUNNING trials with NO local binding row
    for tnum, opt_trial in sorted(study_trials.items()):
        if opt_trial.state != TrialState.RUNNING:
            continue
        if tnum in bindings_by_num:
            continue
        # Only safe to fail if trusted local evidence proves NO reservation & NO unresolved attempt exists
        exp_with_trial = [
            a for a in attempts if f"-t{tnum:04d}" in a.experiment_id
        ]
        if not unresolved_attempts and not exp_with_trial:
            study_manager.tell_trial(study, tnum, state="FAIL")
            trial_registry.record_orphaned_trial_failed(
                campaign_id=campaign_id,
                study_name=study_rec.study_name,
                optuna_trial_number=tnum,
                reason="orphaned_running_trial_no_reservation_or_trainer_call_verified",
            )
            orphaned_failed += 1
        else:
            blocking.append(
                f"Orphaned Optuna RUNNING trial {tnum} cannot be proven unreserved while unresolved/matching attempts exist"
            )

    # 3. Any unresolved attempt in CampaignRegistry blocks new optimization
    rec_assess = campaign_registry.assess_recovery(campaign_id, current_run_id=current_run_id)
    if rec_assess.requires_explicit_operator_recovery:
        blocking.append(rec_assess.message)

    if blocking:
        return OptimizationReconciliationReport(
            campaign_id=campaign_id,
            study_name=study_rec.study_name,
            pending_tells_synced=pending_synced,
            orphaned_trials_failed=orphaned_failed,
            pre_reservation_trials_failed=pre_res_failed,
            interrupted_bindings_failed=interrupted_failed,
            reconciliation_required=True,
            safe_to_continue=False,
            blocking_reasons=tuple(blocking),
        )

    return OptimizationReconciliationReport(
        campaign_id=campaign_id,
        study_name=study_rec.study_name,
        pending_tells_synced=pending_synced,
        orphaned_trials_failed=orphaned_failed,
        pre_reservation_trials_failed=pre_res_failed,
        interrupted_bindings_failed=interrupted_failed,
        reconciliation_required=False,
        safe_to_continue=True,
        blocking_reasons=(),
    )
