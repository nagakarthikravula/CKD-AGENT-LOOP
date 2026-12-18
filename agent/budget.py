"""Durable campaign budget accounting and conservative retry eligibility policy."""

from __future__ import annotations

from typing import Sequence

from agent.registry_models import (
    AttemptState,
    BudgetPolicy,
    BudgetSnapshot,
    CampaignState,
    ExecutionAttemptRecord,
    ExperimentCategory,
    LogicalExperimentRecord,
    LogicalExperimentState,
    RetryClassification,
    UNRESOLVED_ATTEMPT_STATES,
)
from shared.schemas import CandidateExecutionStatus, ErrorCode, ErrorStage


# Strictly conservative allowlist of synthetic transient Trainer execution failures.
# M2-P5-001: TRACKING_FAILED is REMOVED (tracking failure may happen after training completes;
# permitting training-only retries requires future trusted Member 1 proof that training never started).
# M2-P5-002: Only explicitly classified synthetic transient TRAINING_FAILED errors at
# ErrorStage.TRAINING with an approved synthetic detail code may retry.
RETRY_ELIGIBLE_ERROR_CODES: frozenset[ErrorCode] = frozenset({
    ErrorCode.TRAINING_FAILED,
})

# M2-P7-005: Narrowed strictly to unambiguous transient detail code.
# Ambiguous "MOCK_TRAINING_FAILURE" (deterministic Trainer failure scenario) is rejected.
APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES: frozenset[str] = frozenset({
    "MOCK_TRANSIENT_TRAINING_FAILURE",
})


def is_approved_transient_training_error(err: object) -> bool:
    """Return True iff err is an explicitly approved synthetic transient TRAINING_FAILED error."""

    if err is None:
        return False
    if getattr(err, "error_code", None) not in RETRY_ELIGIBLE_ERROR_CODES:
        return False
    if getattr(err, "stage", None) != ErrorStage.TRAINING:
        return False
    if getattr(err, "retryable", None) is not True:
        return False
    safe_ctx = getattr(err, "safe_context", None)
    if not isinstance(safe_ctx, dict) and not hasattr(safe_ctx, "get"):
        return False
    detail_code = safe_ctx.get("error_detail_code")
    return type(detail_code) is str and detail_code in APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES


def classify_prior_attempt_for_retry(
    prior_attempt: ExecutionAttemptRecord,
) -> RetryClassification:
    """Determine whether a prior attempt permits an authorized retry (attempt 2)."""

    if prior_attempt.attempt_state in UNRESOLVED_ATTEMPT_STATES or prior_attempt.attempt_state == AttemptState.INTERRUPTED:
        return RetryClassification.UNCERTAIN

    if prior_attempt.attempt_state != AttemptState.FAILED:
        return RetryClassification.NOT_RETRYABLE

    if prior_attempt.attempt != 1:
        return RetryClassification.NOT_RETRYABLE

    if prior_attempt.trainer_status != CandidateExecutionStatus.FAILED:
        return RetryClassification.NOT_RETRYABLE

    if not is_approved_transient_training_error(prior_attempt.error_details):
        return RetryClassification.NOT_RETRYABLE

    return RetryClassification.RETRY_ELIGIBLE_FAILURE


def compute_consecutive_failed_streak(
    experiments: Sequence[LogicalExperimentRecord],
) -> int:
    """Count consecutive terminal FAILED logical experiments ordered by terminal_order."""

    terminal = [
        exp
        for exp in experiments
        if exp.terminal_order is not None
        and exp.logical_state in (LogicalExperimentState.SUCCEEDED, LogicalExperimentState.FAILED)
    ]
    terminal.sort(key=lambda exp: int(exp.terminal_order or 0))
    streak = 0
    for exp in terminal:
        if exp.logical_state == LogicalExperimentState.SUCCEEDED:
            streak = 0
        elif exp.logical_state == LogicalExperimentState.FAILED:
            streak += 1
    return streak


def derive_budget_snapshot(
    policy: BudgetPolicy,
    *,
    campaign_state: CampaignState,
    stop_reason: str | None,
    experiments: Sequence[LogicalExperimentRecord],
    attempts: Sequence[ExecutionAttemptRecord],
    duplicate_count: int,
) -> BudgetSnapshot:
    """Derive campaign budget snapshot strictly from persisted SQLite records."""

    baseline_used = sum(
        1 for exp in experiments if exp.category == ExperimentCategory.BASELINE
    )
    optimized_used = sum(
        1 for exp in experiments if exp.category == ExperimentCategory.OPTIMIZED
    )
    retries_used = sum(1 for att in attempts if att.attempt >= 2)
    total_reservations_used = len(attempts)
    confirmed_invocations = sum(1 for att in attempts if att.confirmed_invoked)
    completed_attempts = sum(
        1
        for att in attempts
        if att.attempt_state
        in (AttemptState.COMPLETED, AttemptState.FAILED, AttemptState.INTERRUPTED)
    )
    active_exists = any(
        att.attempt_state in (AttemptState.RESERVED, AttemptState.RUNNING)
        for att in attempts
    )
    unresolved_count = sum(
        1 for att in attempts if att.attempt_state in UNRESOLVED_ATTEMPT_STATES
    )
    streak = compute_consecutive_failed_streak(experiments)

    return BudgetSnapshot(
        baseline_used=baseline_used,
        baseline_remaining=max(0, policy.max_dummy_baselines - baseline_used),
        optimized_used=optimized_used,
        optimized_remaining=max(0, policy.max_optimized_experiments - optimized_used),
        retries_used=retries_used,
        retries_remaining=max(0, policy.max_retry_reservations - retries_used),
        total_reservations_used=total_reservations_used,
        total_reservations_remaining=max(
            0, policy.max_total_reservations - total_reservations_used
        ),
        confirmed_invocations=confirmed_invocations,
        completed_attempts=completed_attempts,
        duplicate_proposals=duplicate_count,
        duplicate_proposals_remaining=max(
            0, policy.max_duplicate_proposals - duplicate_count
        ),
        consecutive_failed_experiments=streak,
        active_reservation_exists=active_exists,
        unresolved_attempts_count=unresolved_count,
        campaign_state=campaign_state,
        stop_reason=stop_reason,
    )
