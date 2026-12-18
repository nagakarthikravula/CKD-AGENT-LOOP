"""Lifecycle state derivation, transition guards, and durable closure persistence."""

from __future__ import annotations

import uuid

from agent.errors import IntegrityIncidentError
from agent.optimization.trial_models import OptunaTrialBindingRecord, TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration.models import (
    ALLOWED_AUTONOMOUS_TRANSITIONS,
    AutonomousLifecycleState,
    OptimizationClosureRecord,
)
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import (
    AttemptState,
    CampaignRecord,
    ExecutionAttemptRecord,
    ExperimentCategory,
    LogicalExperimentRecord,
    LogicalExperimentState,
    UNRESOLVED_ATTEMPT_STATES,
)


def validate_lifecycle_transition(
    current: AutonomousLifecycleState,
    target: AutonomousLifecycleState,
) -> None:
    """Enforce monotonic Phase 9 autonomous lifecycle state transitions."""

    allowed = ALLOWED_AUTONOMOUS_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise IntegrityIncidentError(
            f"Forbidden autonomous lifecycle transition {current.value} -> {target.value}"
        )


def derive_lifecycle_state(
    campaign: CampaignRecord,
    *,
    attempts: tuple[ExecutionAttemptRecord, ...],
    experiments: tuple[LogicalExperimentRecord, ...],
    bindings: tuple[OptunaTrialBindingRecord, ...],
    study_initialized: bool,
) -> AutonomousLifecycleState:
    """Derive authoritative autonomous lifecycle state from durable SQLite evidence."""

    if campaign.blocked_integrity:
        return AutonomousLifecycleState.BLOCKED_INTEGRITY

    if campaign.orchestration_state == AutonomousLifecycleState.FAILED_INIT.value:
        return AutonomousLifecycleState.FAILED_INIT

    if campaign.optimization_closed:
        if campaign.orchestration_state == AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY.value:
            return AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY
        return AutonomousLifecycleState.OPTIMIZATION_CLOSED

    has_unresolved_attempt = any(a.attempt_state in UNRESOLVED_ATTEMPT_STATES for a in attempts)
    has_reconcile_binding = any(
        b.lifecycle_state in (TrialLifecycleState.RECONCILIATION_REQUIRED, TrialLifecycleState.TELL_PENDING)
        for b in bindings
    )
    if has_unresolved_attempt or has_reconcile_binding:
        return AutonomousLifecycleState.RECONCILIATION_REQUIRED

    if campaign.paused:
        return AutonomousLifecycleState.PAUSED

    if any(e.logical_state == LogicalExperimentState.RETRY_PENDING for e in experiments):
        return AutonomousLifecycleState.RETRY_PENDING

    baseline_exp = next(
        (e for e in experiments if e.category == ExperimentCategory.BASELINE),
        None,
    )
    if baseline_exp is None:
        if study_initialized:
            return AutonomousLifecycleState.INITIALIZED
        return AutonomousLifecycleState.CREATED

    if baseline_exp.logical_state == LogicalExperimentState.ACTIVE:
        return AutonomousLifecycleState.RUNNING_BASELINE

    return AutonomousLifecycleState.OPTIMIZING


def load_closure_record(
    campaign_registry: CampaignRegistry,
    campaign_id: str,
) -> OptimizationClosureRecord | None:
    """Load persisted OptimizationClosureRecord if present."""

    with campaign_registry.backend.read_connection() as conn:
        row = conn.execute(
            "SELECT record_json FROM closure_records WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
    if row is None:
        return None
    return OptimizationClosureRecord.model_validate_json(row["record_json"])


def persist_closure_record(
    campaign_registry: CampaignRegistry,
    trial_registry: OptunaTrialRegistry,
    campaign_id: str,
    *,
    study_name: str | None,
    close_reason: str,
) -> OptimizationClosureRecord:
    """Close optimization permanently in CampaignRegistry and persist ClosureRecord idempotently."""

    existing = load_closure_record(campaign_registry, campaign_id)
    if existing is not None:
        return existing

    # Permanently close optimization & terminalize pending retries
    trial_registry.close_optimization(campaign_id, reason=close_reason)

    camp = campaign_registry.get_campaign(campaign_id)
    snapshot = campaign_registry.get_budget_snapshot(campaign_id)
    experiments = campaign_registry.list_logical_experiments(campaign_id)
    attempts = campaign_registry.list_execution_attempts(campaign_id)
    now = camp.optimization_closed_at_utc or utc_now_iso()

    baseline_exp = next(
        (e for e in experiments if e.category == ExperimentCategory.BASELINE),
        None,
    )
    baseline_status = baseline_exp.logical_state.value if baseline_exp is not None else "MISSING"
    baseline_auroc: float | None = None
    if baseline_exp is not None and baseline_exp.logical_state == LogicalExperimentState.SUCCEEDED:
        base_att = next(
            (
                a
                for a in reversed(attempts)
                if a.experiment_id == baseline_exp.experiment_id
                and a.attempt_state == AttemptState.COMPLETED
                and a.objective_value is not None
            ),
            None,
        )
        baseline_auroc = base_att.objective_value if base_att is not None else None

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

    record = OptimizationClosureRecord(
        closure_id=f"cls-{uuid.uuid4().hex[:16]}",
        campaign_id=campaign_id,
        policy_sha256=camp.config_sha256,
        dataset_fingerprint=camp.dataset_fingerprint,
        split_manifest_id=camp.split_manifest_id,
        study_name=study_name,
        close_reason=camp.optimization_close_reason or close_reason[:300],
        closed_at_utc=now,
        baseline_status=baseline_status,
        baseline_auroc=baseline_auroc,
        total_logical_experiments=len(experiments),
        succeeded_experiments=sum(
            1 for e in experiments if e.logical_state == LogicalExperimentState.SUCCEEDED
        ),
        failed_experiments=sum(
            1 for e in experiments if e.logical_state == LogicalExperimentState.FAILED
        ),
        retries_used=snapshot.retries_used,
        duplicate_proposals_count=snapshot.duplicate_proposals,
        best_observed_experiment_id=best_exp_id,
        best_observed_model_type=best_model,
        best_observed_oof_auroc=best_auroc,
    )

    with campaign_registry.backend.write_transaction() as conn:
        row_again = conn.execute(
            "SELECT record_json FROM closure_records WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if row_again is not None:
            return OptimizationClosureRecord.model_validate_json(row_again["record_json"])

        conn.execute(
            """
            INSERT INTO closure_records(
                campaign_id, closure_id, policy_sha256, dataset_fingerprint,
                split_manifest_id, study_name, close_reason, closed_at_utc,
                baseline_status, record_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.campaign_id,
                record.closure_id,
                record.policy_sha256,
                record.dataset_fingerprint,
                record.split_manifest_id,
                record.study_name,
                record.close_reason,
                record.closed_at_utc,
                record.baseline_status,
                record.model_dump_json(),
            ),
        )
        if not camp.blocked_integrity:
            conn.execute(
                "UPDATE campaigns SET orchestration_state = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                (AutonomousLifecycleState.OPTIMIZATION_CLOSED.value, utc_now_iso(), campaign_id),
            )
        campaign_registry.backend.append_event(
            conn,
            campaign_id=campaign_id,
            experiment_id=None,
            attempt=None,
            event_type="CLOSURE_RECORD_PERSISTED",
            payload={
                "closure_id": record.closure_id,
                "baseline_status": record.baseline_status,
                "succeeded_experiments": record.succeeded_experiments,
                "close_reason": record.close_reason[:200],
            },
            created_at_utc=utc_now_iso(),
        )
    return record
