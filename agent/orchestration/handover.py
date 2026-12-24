"""Verified development evidence handover generation, complete terminal checks, and integrity verification."""

from __future__ import annotations

import hmac
import math
from typing import TYPE_CHECKING

from optuna.trial import TrialState

from agent.errors import IntegrityIncidentError, PersistenceError, ReconciliationRequiredError
from agent.feedback.processor import FeedbackProcessor
from agent.optimization.trial_models import TERMINAL_BINDING_STATES, TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration.lifecycle import load_closure_record
from agent.orchestration.models import (
    AutonomousLifecycleState,
    DevelopmentCandidateSummary,
    DevelopmentHandoverPackage,
    HandoverTrialBindingSummary,
    compute_handover_package_digest,
)
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import (
    AttemptState,
    ExperimentCategory,
    LogicalExperimentRecord,
    LogicalExperimentState,
    TERMINAL_ATTEMPT_STATES,
)
from agent.search_space import STARTUP_TRIAL_CONFIGS
from shared.schemas import CandidateExecutionStatus

if TYPE_CHECKING:
    from agent.optimization.study_manager import OptunaStudyManager

TERMINAL_EXPERIMENT_STATES: frozenset[LogicalExperimentState] = frozenset({
    LogicalExperimentState.SUCCEEDED,
    LogicalExperimentState.FAILED,
})

_EXPECTED_STARTUP_KEYS: frozenset[str] = frozenset(
    f"startup:v1:{model_type}" for model_type, _ in STARTUP_TRIAL_CONFIGS
)


def _floats_equal(a: float | None, b: float | None, tol: float = 1e-12) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def _inspect_handover_consistency(
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry,
    campaign_id: str,
    *,
    study_manager: OptunaStudyManager | None = None,
) -> tuple[bool, str | None, tuple[int, ...]]:
    """Verify complete terminal cross-store synchronization across registry and Optuna study."""

    camp = campaign_registry.get_campaign(campaign_id)
    if camp.blocked_integrity:
        return False, f"Campaign is integrity-blocked: {camp.integrity_block_reason}", ()
    if not camp.optimization_closed:
        return False, "Optimization is not permanently closed yet", ()

    closure = load_closure_record(campaign_registry, campaign_id)
    if closure is None:
        return False, "OptimizationClosureRecord is missing", ()

    if (
        closure.campaign_id != camp.campaign_id
        or closure.policy_sha256 != camp.config_sha256
        or closure.dataset_fingerprint != camp.dataset_fingerprint
        or closure.split_manifest_id != camp.split_manifest_id
    ):
        return False, "Closure record policy or dataset/split identity disagrees with campaign record", ()

    experiments = campaign_registry.list_logical_experiments(campaign_id)
    attempts = campaign_registry.list_execution_attempts(campaign_id)
    bindings = trial_registry.list_trial_bindings(campaign_id)
    snap = campaign_registry.get_budget_snapshot(campaign_id)

    # 1. Logical experiment identity & uniqueness invariants
    seen_exp_ids: set[str] = set()
    seen_exp_cf: set[str] = set()
    seen_sigs: set[str] = set()
    exps_by_id: dict[str, LogicalExperimentRecord] = {}
    for exp in experiments:
        if exp.experiment_id in seen_exp_ids or exp.experiment_id.casefold() in seen_exp_cf:
            return False, f"Duplicate logical experiment identity {exp.experiment_id!r}", ()
        if exp.experiment_signature in seen_sigs:
            return False, f"Duplicate logical experiment signature {exp.experiment_signature!r}", ()
        seen_exp_ids.add(exp.experiment_id)
        seen_exp_cf.add(exp.experiment_id.casefold())
        seen_sigs.add(exp.experiment_signature)
        exps_by_id[exp.experiment_id] = exp

    non_terminal_exps = [e for e in experiments if e.logical_state not in TERMINAL_EXPERIMENT_STATES]
    if non_terminal_exps:
        states = sorted({e.logical_state.value for e in non_terminal_exps})
        return False, f"Campaign still has non-terminal logical experiment(s) in states {states}", ()

    if closure.total_logical_experiments != len(experiments):
        return (
            False,
            f"Closure total_logical_experiments ({closure.total_logical_experiments}) != registry ({len(experiments)})",
            (),
        )
    actual_succeeded = sum(1 for e in experiments if e.logical_state == LogicalExperimentState.SUCCEEDED)
    actual_failed = sum(1 for e in experiments if e.logical_state == LogicalExperimentState.FAILED)
    if closure.succeeded_experiments != actual_succeeded or closure.failed_experiments != actual_failed:
        return False, "Closure succeeded/failed counts disagree with registry logical experiments", ()

    if (
        closure.retries_used != snap.retries_used
        or closure.duplicate_proposals_count != snap.duplicate_proposals
    ):
        return False, "Closure retry/duplicate counts disagree with budget snapshot", ()

    # 2. Execution attempt terminal states & unresolved check
    non_terminal_atts = [a for a in attempts if a.attempt_state not in TERMINAL_ATTEMPT_STATES]
    if non_terminal_atts or snap.unresolved_attempts_count > 0 or snap.active_reservation_exists:
        return False, f"Campaign still has {len(non_terminal_atts)} non-terminal execution attempt(s)", ()

    atts_by_exp: dict[str, list] = {}
    for att in attempts:
        if att.experiment_id not in exps_by_id:
            return False, f"Execution attempt {att.reservation_id!r} references missing experiment {att.experiment_id!r}", ()
        if att.objective_value is not None and att.trainer_status != CandidateExecutionStatus.SUCCESS:
            return False, f"Non-successful attempt {att.reservation_id!r} contains unexpected objective_value", ()
        atts_by_exp.setdefault(att.experiment_id, []).append(att)

    # 3. Candidate evidence consistency for SUCCEEDED vs FAILED experiments
    baseline_exps = [e for e in experiments if e.category == ExperimentCategory.BASELINE]
    if len(baseline_exps) != 1 or baseline_exps[0].logical_state != LogicalExperimentState.SUCCEEDED:
        return False, "Dummy prior baseline must have SUCCEEDED before handover", ()
    if closure.baseline_status != LogicalExperimentState.SUCCEEDED.value:
        return False, f"Closure baseline_status {closure.baseline_status!r} != SUCCEEDED", ()

    exp_objectives: dict[str, float] = {}
    for exp in experiments:
        exp_atts = atts_by_exp.get(exp.experiment_id, [])
        if exp.logical_state == LogicalExperimentState.SUCCEEDED:
            completed = next(
                (
                    a
                    for a in reversed(exp_atts)
                    if a.attempt_state == AttemptState.COMPLETED
                    and a.trainer_status == CandidateExecutionStatus.SUCCESS
                    and a.objective_value is not None
                    and math.isfinite(a.objective_value)
                    and a.artifact_id is not None
                    and a.artifact_uri is not None
                    and a.provenance_sha256 is not None
                ),
                None,
            )
            if completed is None:
                return (
                    False,
                    f"Succeeded experiment {exp.experiment_id!r} lacks completed candidate/artifact/provenance evidence",
                    (),
                )
            exp_objectives[exp.experiment_id] = float(completed.objective_value)
        else:
            if any(
                a.trainer_status == CandidateExecutionStatus.SUCCESS or a.objective_value is not None
                for a in exp_atts
            ):
                return (
                    False,
                    f"Failed experiment {exp.experiment_id!r} contains contradictory SUCCESS/objective attempt evidence",
                    (),
                )

    base_obj = exp_objectives.get(baseline_exps[0].experiment_id)
    if not _floats_equal(closure.baseline_auroc, base_obj):
        return False, "Closure baseline_auroc disagrees with baseline attempt objective_value", ()

    # 4. Optuna trial binding terminal consistency & cross-reference with experiments
    bindings_by_num: dict[int, object] = {}
    bound_exp_to_binding: dict[str, object] = {}
    for b in bindings:
        if b.optuna_trial_number in bindings_by_num:
            return False, f"Duplicate Optuna trial binding for trial {b.optuna_trial_number}", ()
        bindings_by_num[b.optuna_trial_number] = b

        if b.bound_experiment_id is not None:
            if b.bound_experiment_id in bound_exp_to_binding:
                return False, f"Multiple Optuna trials bound to experiment {b.bound_experiment_id!r}", ()
            if b.bound_experiment_id not in exps_by_id:
                return False, f"Optuna binding trial {b.optuna_trial_number} references missing experiment {b.bound_experiment_id!r}", ()
            bound_exp_to_binding[b.bound_experiment_id] = b

        if b.lifecycle_state not in TERMINAL_BINDING_STATES:
            return (
                False,
                f"Optuna trial {b.optuna_trial_number} is in non-terminal binding state {b.lifecycle_state.value}",
                (),
            )

        if b.lifecycle_state == TrialLifecycleState.TOLD:
            if b.told_optuna_state not in ("COMPLETE", "FAIL"):
                return False, f"Optuna trial {b.optuna_trial_number} is TOLD without valid told_optuna_state", ()
            if b.told_optuna_state == "COMPLETE":
                if b.told_objective_value is None or not math.isfinite(b.told_objective_value):
                    return False, f"TOLD COMPLETE trial {b.optuna_trial_number} lacks finite told_objective_value", ()
                if b.bound_experiment_id is None:
                    return False, f"TOLD COMPLETE trial {b.optuna_trial_number} lacks bound_experiment_id", ()
                exp_rec = exps_by_id[b.bound_experiment_id]
                if exp_rec.logical_state != LogicalExperimentState.SUCCEEDED:
                    return (
                        False,
                        f"TOLD COMPLETE trial {b.optuna_trial_number} points to non-succeeded experiment {exp_rec.experiment_id!r}",
                        (),
                    )
                if not _floats_equal(b.told_objective_value, exp_objectives.get(exp_rec.experiment_id)):
                    return (
                        False,
                        f"Trial {b.optuna_trial_number} objective ({b.told_objective_value}) conflicts with attempt objective",
                        (),
                    )
            else:
                if b.told_objective_value is not None:
                    return False, f"TOLD FAIL trial {b.optuna_trial_number} unexpectedly carries told_objective_value", ()
                if b.bound_experiment_id is not None:
                    exp_rec = exps_by_id[b.bound_experiment_id]
                    if exp_rec.logical_state != LogicalExperimentState.FAILED:
                        return (
                            False,
                            f"TOLD FAIL trial {b.optuna_trial_number} points to SUCCEEDED experiment {exp_rec.experiment_id!r}",
                            (),
                        )
        else:
            # DUPLICATE_REJECTED / INVALID_PROPOSAL / FAILED
            if b.told_objective_value is not None or b.told_optuna_state == "COMPLETE":
                return (
                    False,
                    f"Non-complete terminal binding {b.lifecycle_state.value} on trial {b.optuna_trial_number} has COMPLETE/objective evidence",
                    (),
                )
            if b.bound_experiment_id is not None:
                exp_rec = exps_by_id[b.bound_experiment_id]
                if exp_rec.logical_state != LogicalExperimentState.FAILED:
                    return (
                        False,
                        f"Terminal failed binding {b.optuna_trial_number} points to non-failed experiment {exp_rec.experiment_id!r}",
                        (),
                    )

    for exp in experiments:
        if exp.category == ExperimentCategory.OPTIMIZED and exp.logical_state == LogicalExperimentState.SUCCEEDED:
            b = bound_exp_to_binding.get(exp.experiment_id)
            if b is None or b.lifecycle_state != TrialLifecycleState.TOLD or b.told_optuna_state != "COMPLETE":
                return (
                    False,
                    f"Succeeded optimized experiment {exp.experiment_id!r} lacks TOLD COMPLETE Optuna binding",
                    (),
                )

    # 5. Best observed closure consistency
    succeeded_opt_exps = [
        e for e in experiments if e.category == ExperimentCategory.OPTIMIZED and e.logical_state == LogicalExperimentState.SUCCEEDED
    ]
    if succeeded_opt_exps:
        best_e = max(succeeded_opt_exps, key=lambda e: exp_objectives[e.experiment_id])
        if (
            closure.best_observed_experiment_id != best_e.experiment_id
            or not _floats_equal(closure.best_observed_oof_auroc, exp_objectives[best_e.experiment_id])
        ):
            return False, "Closure best_observed candidate disagrees with verified succeeded optimized experiments", ()
    elif closure.best_observed_experiment_id is not None or closure.best_observed_oof_auroc is not None:
        return False, "Closure claims best_observed candidate despite zero succeeded optimized experiments", ()

    # 6. Cross-store actual Optuna study trial state verification
    unused_waiting: list[int] = []
    study_rec = trial_registry.get_study_record(campaign_id)
    if study_rec is not None and study_manager is not None:
        if closure.study_name is not None and closure.study_name != study_rec.study_name:
            return False, "Closure study_name disagrees with registered Optuna study", ()
        try:
            study, _ = study_manager.load_existing_study(campaign_id)
        except Exception as exc:
            return False, f"Failed to verify Optuna study storage consistency: {type(exc).__name__}", ()

        opt_trials = {t.number: t for t in study.get_trials(deepcopy=False)}
        for b in bindings:
            opt_trial = opt_trials.get(b.optuna_trial_number)
            if opt_trial is None:
                return (
                    False,
                    f"Optuna study missing trial {b.optuna_trial_number} required by durable binding",
                    (),
                )
            if b.lifecycle_state == TrialLifecycleState.TOLD and b.told_optuna_state == "COMPLETE":
                if opt_trial.state != TrialState.COMPLETE:
                    return (
                        False,
                        f"Optuna trial {b.optuna_trial_number} actual state {opt_trial.state.name} != COMPLETE",
                        (),
                    )
                if not _floats_equal(opt_trial.value, b.told_objective_value):
                    return (
                        False,
                        f"Optuna trial {b.optuna_trial_number} actual value {opt_trial.value} != bound {b.told_objective_value}",
                        (),
                    )
            else:
                if opt_trial.state != TrialState.FAIL or opt_trial.value is not None:
                    return (
                        False,
                        f"Optuna trial {b.optuna_trial_number} actual state {opt_trial.state.name} != FAIL",
                        (),
                    )

        for tnum, opt_trial in sorted(opt_trials.items()):
            if tnum in bindings_by_num:
                continue
            skey = opt_trial.user_attrs.get("startup_key")
            is_unused_queued_startup = (
                opt_trial.state == TrialState.WAITING
                and opt_trial.user_attrs.get("startup_coverage") is True
                and isinstance(skey, str)
                and skey in _EXPECTED_STARTUP_KEYS
            )
            if is_unused_queued_startup:
                unused_waiting.append(tnum)
                continue
            return (
                False,
                f"Unexplained or unsynchronized Optuna trial {tnum} (state={opt_trial.state.name}) lacks matching durable binding",
                (),
            )

    return True, None, tuple(unused_waiting)


def evaluate_handover_readiness(
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry,
    campaign_id: str,
    *,
    study_manager: OptunaStudyManager | None = None,
) -> tuple[bool, str | None]:
    """Check whether a campaign satisfies every terminal registry & Optuna cross-store precondition."""

    ready, reason, _ = _inspect_handover_consistency(
        campaign_registry,
        trial_registry,
        campaign_id,
        study_manager=study_manager,
    )
    return ready, reason


def build_verified_development_handover(
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry,
    feedback_processor: FeedbackProcessor,
    campaign_id: str,
    *,
    study_manager: OptunaStudyManager | None = None,
) -> DevelopmentHandoverPackage:
    """Verify every development invariant and build an Agent-local DevelopmentHandoverPackage."""

    ready, reason, unused_waiting_startup = _inspect_handover_consistency(
        campaign_registry,
        trial_registry,
        campaign_id,
        study_manager=study_manager,
    )
    if not ready:
        camp = campaign_registry.get_campaign(campaign_id)
        if camp.blocked_integrity:
            raise IntegrityIncidentError(reason or "Campaign is blocked by integrity incident")
        low = (reason or "").lower()
        if any(tok in low for tok in ("unresolved", "sync", "non-terminal", "optuna", "binding", "conflict", "contradict")):
            raise ReconciliationRequiredError(reason or "Reconciliation or cross-store verification failed before handover")
        raise PersistenceError(reason or "Campaign is not eligible for development handover")

    camp = campaign_registry.get_campaign(campaign_id)
    closure = load_closure_record(campaign_registry, campaign_id)
    assert closure is not None

    snapshot = campaign_registry.get_budget_snapshot(campaign_id)
    experiments = campaign_registry.list_logical_experiments(campaign_id)
    attempts = campaign_registry.list_execution_attempts(campaign_id)
    bindings = trial_registry.list_trial_bindings(campaign_id)
    decisions = feedback_processor.list_decisions(campaign_id)

    def _to_candidate_summary(exp: LogicalExperimentRecord) -> DevelopmentCandidateSummary:
        exp_atts = [a for a in attempts if a.experiment_id == exp.experiment_id]
        completed = next(
            (
                a
                for a in reversed(exp_atts)
                if a.attempt_state == AttemptState.COMPLETED
                and a.trainer_status == CandidateExecutionStatus.SUCCESS
            ),
            None,
        )
        if exp.logical_state == LogicalExperimentState.SUCCEEDED:
            if (
                completed is None
                or completed.objective_value is None
                or completed.artifact_id is None
                or completed.artifact_uri is None
                or completed.provenance_sha256 is None
            ):
                raise IntegrityIncidentError(
                    f"Succeeded experiment {exp.experiment_id!r} lacks complete persisted objective/provenance evidence"
                )
        return DevelopmentCandidateSummary(
            experiment_id=exp.experiment_id,
            model_type=exp.model_type,
            category=exp.category,
            logical_state=exp.logical_state,
            attempts_count=len(exp_atts),
            experiment_signature=exp.experiment_signature,
            oof_auroc=completed.objective_value if completed is not None else None,
            artifact_id=completed.artifact_id if completed is not None else None,
            artifact_uri=completed.artifact_uri if completed is not None else None,
            provenance_sha256=completed.provenance_sha256 if completed is not None else None,
        )

    baseline_exp = next(e for e in experiments if e.category == ExperimentCategory.BASELINE)
    baseline_summary = _to_candidate_summary(baseline_exp)

    succeeded_opt = tuple(
        _to_candidate_summary(e)
        for e in sorted(
            (
                e
                for e in experiments
                if e.category == ExperimentCategory.OPTIMIZED
                and e.logical_state == LogicalExperimentState.SUCCEEDED
            ),
            key=lambda x: x.experiment_id,
        )
    )
    failed_summaries = tuple(
        _to_candidate_summary(e)
        for e in sorted(
            (e for e in experiments if e.logical_state == LogicalExperimentState.FAILED),
            key=lambda x: x.experiment_id,
        )
    )
    bindings_summary = tuple(
        HandoverTrialBindingSummary(
            optuna_trial_number=b.optuna_trial_number,
            proposed_experiment_id=b.proposed_experiment_id,
            bound_experiment_id=b.bound_experiment_id,
            model_type=b.model_type,
            lifecycle_state=b.lifecycle_state,
            told_optuna_state=b.told_optuna_state,
            told_objective_value=b.told_objective_value,
            experiment_signature=b.experiment_signature,
            last_reservation_id=b.last_reservation_id,
        )
        for b in sorted(bindings, key=lambda item: item.optuna_trial_number)
    )
    feedback_digests = tuple(
        sorted(f"{d.evidence_key}:{d.evidence_digest}" for d in decisions)
    )

    best_cand = (
        max(succeeded_opt, key=lambda c: (float(c.oof_auroc or -1.0), c.experiment_id))
        if succeeded_opt
        else None
    )

    # Deterministic package identity & timestamp tied to ClosureRecord so repeat export
    # from unchanged closed state produces an identical canonical package & digest.
    package_id = f"handover-{closure.closure_id}"
    created_at_utc = closure.closed_at_utc

    draft_fields = {
        "handover_schema_version": "1.1.0",
        "handover_digest_algorithm": "sha256",
        "handover_digest_scope": "complete_canonical_package_excluding_handover_digest",
        "package_id": package_id,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "champion_frozen": False,
        "official_validation_performed": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "campaign_id": camp.campaign_id,
        "policy_sha256": camp.config_sha256,
        "dataset_version": camp.dataset_version,
        "dataset_fingerprint": camp.dataset_fingerprint,
        "split_manifest_id": camp.split_manifest_id,
        "evaluation_protocol_version": camp.evaluation_protocol_version,
        "training_protocol_version": camp.training_protocol_version,
        "study_name": closure.study_name,
        "closure_record": closure.model_dump(mode="json"),
        "budget_snapshot": snapshot.model_dump(mode="json"),
        "baseline_summary": baseline_summary.model_dump(mode="json"),
        "succeeded_optimized_candidates": [c.model_dump(mode="json") for c in succeeded_opt],
        "failed_candidates_summaries": [c.model_dump(mode="json") for c in failed_summaries],
        "failed_candidates_count": len(failed_summaries),
        "trial_bindings_summary": [b.model_dump(mode="json") for b in bindings_summary],
        "unused_waiting_startup_trials": list(unused_waiting_startup),
        "best_observed_experiment_id": best_cand.experiment_id if best_cand is not None else None,
        "best_observed_oof_auroc": best_cand.oof_auroc if best_cand is not None else None,
        "feedback_decisions_count": len(decisions),
        "feedback_decision_digests": list(feedback_digests),
        "handover_ready_verified": True,
        "verified_unresolved_attempts": 0,
        "verified_pending_tells": 0,
        "verified_blocked_integrity": False,
        "created_at_utc": created_at_utc,
        "disclaimer": (
            "Agent-local mock development evidence handover for external Judge inspection only; "
            "NOT an authoritative Member 3 Judge contract or clinical approval."
        ),
    }
    handover_digest = compute_handover_package_digest(draft_fields)

    package = DevelopmentHandoverPackage.model_validate(
        {**draft_fields, "handover_digest": handover_digest}
    )

    now = utc_now_iso()
    with campaign_registry.backend.write_transaction() as conn:
        if camp.orchestration_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED.value:
            conn.execute(
                "UPDATE campaigns SET orchestration_state = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                (AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY.value, now, camp.campaign_id),
            )
        campaign_registry.backend.append_event(
            conn,
            campaign_id=camp.campaign_id,
            experiment_id=None,
            attempt=None,
            event_type="DEVELOPMENT_HANDOVER_EXPORTED",
            payload={
                "package_id": package.package_id,
                "handover_digest": package.handover_digest,
                "succeeded_optimized_count": len(succeeded_opt),
                "unused_waiting_startup_count": len(unused_waiting_startup),
            },
            created_at_utc=now,
        )

    return package


def verify_development_handover_integrity(
    package: DevelopmentHandoverPackage,
    *,
    campaign_registry: CampaignRegistry | None = None,
    trial_registry: OptunaTrialRegistry | None = None,
    study_manager: OptunaStudyManager | None = None,
) -> DevelopmentHandoverPackage:
    """Revalidate a DevelopmentHandoverPackage, verify complete canonical SHA-256, and bind against durable state.

    NOTE: Checksum verification establishes package internal integrity against tampering/corruption,
    NOT independent cryptographic source authentication (which remains Member 3's responsibility).
    """

    try:
        checked = DevelopmentHandoverPackage.model_validate(package.model_dump(mode="json") if isinstance(package, DevelopmentHandoverPackage) else package)
    except Exception as exc:
        raise IntegrityIncidentError(
            f"Malformed or incompatible DevelopmentHandoverPackage: {exc}"
        ) from exc

    expected_digest = compute_handover_package_digest(checked)
    if not hmac.compare_digest(expected_digest, checked.handover_digest):
        raise IntegrityIncidentError(
            "DevelopmentHandoverPackage canonical digest mismatch (tampered or corrupted package)"
        )

    # Verify internal package consistency invariants
    cls = checked.closure_record
    if (
        cls.campaign_id != checked.campaign_id
        or cls.policy_sha256 != checked.policy_sha256
        or cls.dataset_fingerprint != checked.dataset_fingerprint
        or cls.split_manifest_id != checked.split_manifest_id
        or cls.study_name != checked.study_name
    ):
        raise IntegrityIncidentError(
            "DevelopmentHandoverPackage top-level identity disagrees with embedded ClosureRecord"
        )

    if (
        checked.baseline_summary.category != ExperimentCategory.BASELINE
        or checked.baseline_summary.logical_state != LogicalExperimentState.SUCCEEDED
        or checked.baseline_summary.oof_auroc is None
        or checked.baseline_summary.provenance_sha256 is None
    ):
        raise IntegrityIncidentError("DevelopmentHandoverPackage baseline_summary is incomplete")

    if not _floats_equal(cls.baseline_auroc, checked.baseline_summary.oof_auroc):
        raise IntegrityIncidentError("ClosureRecord baseline_auroc disagrees with baseline_summary")

    if len(checked.failed_candidates_summaries) != checked.failed_candidates_count:
        raise IntegrityIncidentError("failed_candidates_count disagrees with failed_candidates_summaries length")

    if cls.failed_experiments != checked.failed_candidates_count:
        raise IntegrityIncidentError("ClosureRecord failed_experiments disagrees with failed_candidates_count")

    total_expected = 1 + len(checked.succeeded_optimized_candidates) + checked.failed_candidates_count
    if cls.total_logical_experiments != total_expected:
        raise IntegrityIncidentError("ClosureRecord total_logical_experiments disagrees with candidate summaries")

    if cls.succeeded_experiments != 1 + len(checked.succeeded_optimized_candidates):
        raise IntegrityIncidentError("ClosureRecord succeeded_experiments disagrees with candidate summaries")

    if len(checked.feedback_decision_digests) != checked.feedback_decisions_count:
        raise IntegrityIncidentError("feedback_decisions_count disagrees with feedback_decision_digests length")

    if checked.succeeded_optimized_candidates:
        best_c = max(
            checked.succeeded_optimized_candidates,
            key=lambda c: (float(c.oof_auroc or -1.0), c.experiment_id),
        )
        if (
            checked.best_observed_experiment_id != best_c.experiment_id
            or not _floats_equal(checked.best_observed_oof_auroc, best_c.oof_auroc)
        ):
            raise IntegrityIncidentError("best_observed fields disagree with succeeded_optimized_candidates")
    elif checked.best_observed_experiment_id is not None or checked.best_observed_oof_auroc is not None:
        raise IntegrityIncidentError("best_observed populated despite zero succeeded_optimized_candidates")

    if campaign_registry is not None:
        treg = trial_registry or OptunaTrialRegistry(campaign_registry)
        ready, reason, unused_waiting = _inspect_handover_consistency(
            campaign_registry,
            treg,
            checked.campaign_id,
            study_manager=study_manager,
        )
        if not ready:
            raise IntegrityIncidentError(
                f"Durable registry/Optuna cross-verification failed: {reason}"
            )
        persisted_cls = load_closure_record(campaign_registry, checked.campaign_id)
        if persisted_cls != cls:
            raise IntegrityIncidentError(
                "Handover ClosureRecord disagrees with persisted SQLite closure_records row"
            )
        if study_manager is not None and checked.unused_waiting_startup_trials != unused_waiting:
            raise IntegrityIncidentError(
                "Handover unused_waiting_startup_trials disagrees with Optuna study state"
            )

    return checked
