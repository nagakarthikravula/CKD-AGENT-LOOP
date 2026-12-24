"""Explicit 10-level conservative precedence matrix mapping classified feedback to actions."""

from __future__ import annotations

from dataclasses import dataclass

from agent.feedback.models import (
    ClassificationOutcome,
    FeedbackCategory,
    OrchestrationAction,
)
from agent.registry_models import BudgetPolicy, BudgetSnapshot, CampaignRecord, CampaignState


@dataclass(frozen=True, slots=True)
class PolicyResolution:
    """Resolved conservative action & control flags from the precedence matrix."""

    category: FeedbackCategory
    action: OrchestrationAction
    reason_code: str
    operator_intervention_required: bool
    scientific_proposal_permitted: bool
    retry_permitted: bool
    message: str


def evaluate_feedback_policy(
    classification: ClassificationOutcome,
    *,
    campaign: CampaignRecord,
    snapshot: BudgetSnapshot,
    policy: BudgetPolicy,
    baseline_terminally_failed: bool = False,
    timing_expired: bool = False,
) -> PolicyResolution:
    """Evaluate 10-level conservative precedence policy over classified feedback & durable state."""

    flags = set(classification.detected_flags)
    cat = classification.category

    # Level 1: Unauthorized empirical Judge, validation_metrics, or restricted final evaluation feedback
    if cat == FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK:
        return PolicyResolution(
            category=cat,
            action=OrchestrationAction.BLOCK_INTEGRITY_FAILURE,
            reason_code=classification.reason_code,
            operator_intervention_required=True,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Unauthorized empirical Judge or restricted evaluation feedback blocked from optimization.",
        )

    # Level 2: Integrity violations, tampered contracts, backwards clock, or already integrity-blocked
    if (
        cat == FeedbackCategory.INTEGRITY_INCIDENT
        or campaign.blocked_integrity
        or "clock_anomaly" in flags
    ):
        rc = (
            classification.reason_code
            if cat == FeedbackCategory.INTEGRITY_INCIDENT or "clock_anomaly" in flags
            else "CAMPAIGN_BLOCKED_BY_PRIOR_INTEGRITY_INCIDENT"
        )
        return PolicyResolution(
            category=(
                cat
                if cat in (FeedbackCategory.INTEGRITY_INCIDENT, FeedbackCategory.TIMING_OR_CLOCK_INCIDENT)
                else FeedbackCategory.INTEGRITY_INCIDENT
            ),
            action=OrchestrationAction.BLOCK_INTEGRITY_FAILURE,
            reason_code=rc,
            operator_intervention_required=True,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Integrity or security boundary violation blocks optimization pending operator review.",
        )

    # Level 3: Tracking or unresolved execution uncertainty (halts retries & new proposals)
    if (
        cat in (FeedbackCategory.TRACKING_UNCERTAINTY, FeedbackCategory.UNRESOLVED_EXECUTION_UNCERTAINTY)
        or snapshot.unresolved_attempts_count > 0
        or "unresolved_uncertainty" in flags
        or "tracking_uncertainty" in flags
    ):
        eff_cat = (
            FeedbackCategory.TRACKING_UNCERTAINTY
            if cat == FeedbackCategory.TRACKING_UNCERTAINTY
            else FeedbackCategory.UNRESOLVED_EXECUTION_UNCERTAINTY
        )
        return PolicyResolution(
            category=eff_cat,
            action=OrchestrationAction.HALT_FOR_RECONCILIATION,
            reason_code=classification.reason_code if "uncertainty" in classification.category.value.lower() else "UNRESOLVED_EXECUTION_UNCERTAINTY_ACTIVE",
            operator_intervention_required=True,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Execution or tracking uncertainty requires explicit reconciliation before further execution.",
        )

    # Level 4: Pending Optuna tell synchronization
    if cat == FeedbackCategory.PENDING_OPTUNA_TELL_SYNC or "pending_tell_sync" in flags:
        return PolicyResolution(
            category=FeedbackCategory.PENDING_OPTUNA_TELL_SYNC,
            action=OrchestrationAction.SYNC_PENDING_OPTUNA_TELL,
            reason_code=classification.reason_code,
            operator_intervention_required=False,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Completed execution awaits idempotent Optuna study tell synchronization.",
        )

    # Level 5: Permanent closure, operator stop, timing expiration, or failure-policy termination
    if (
        campaign.optimization_closed
        or classification.reason_code == "OPERATOR_PERMANENT_STOP_REQUESTED"
        or cat == FeedbackCategory.TIMING_OR_CLOCK_INCIDENT
        or timing_expired
        or campaign.campaign_state == CampaignState.STOPPED_CONSECUTIVE_FAILURES
        or snapshot.consecutive_failed_experiments >= policy.max_consecutive_failed_experiments
        or baseline_terminally_failed
    ):
        if (
            campaign.campaign_state == CampaignState.STOPPED_CONSECUTIVE_FAILURES
            or snapshot.consecutive_failed_experiments >= policy.max_consecutive_failed_experiments
            or baseline_terminally_failed
        ):
            return PolicyResolution(
                category=(
                    FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION
                    if cat not in (FeedbackCategory.NON_RETRYABLE_TRAINING_FAILURE, FeedbackCategory.CONFIGURATION_OR_CONTRACT_FAILURE)
                    else cat
                ),
                action=OrchestrationAction.CLOSE_OPTIMIZATION_FAILURE_POLICY,
                reason_code=(
                    "BASELINE_TERMINALLY_FAILED"
                    if baseline_terminally_failed
                    else "CONSECUTIVE_FAILURES_POLICY_REACHED"
                ),
                operator_intervention_required=False,
                scientific_proposal_permitted=False,
                retry_permitted=False,
                message="Failure policy or terminal baseline failure requires permanent optimization closure.",
            )
        return PolicyResolution(
            category=(
                cat
                if cat in (FeedbackCategory.OPERATOR_PAUSE_OR_STOP, FeedbackCategory.TIMING_OR_CLOCK_INCIDENT)
                else FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION
            ),
            action=OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            reason_code=(
                "CAMPAIGN_ALREADY_CLOSED"
                if campaign.optimization_closed
                else (
                    "CAMPAIGN_DEADLINE_EXPIRED"
                    if (cat == FeedbackCategory.TIMING_OR_CLOCK_INCIDENT or timing_expired)
                    else classification.reason_code
                )
            ),
            operator_intervention_required=False,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Campaign permanently closed or reached stop/deadline condition.",
        )

    # Level 6: Operator pause or active paused state
    if classification.reason_code == "OPERATOR_PAUSE_REQUESTED" or campaign.paused:
        return PolicyResolution(
            category=FeedbackCategory.OPERATOR_PAUSE_OR_STOP,
            action=OrchestrationAction.PAUSE_CAMPAIGN,
            reason_code="OPERATOR_PAUSE_ACTIVE" if campaign.paused else "OPERATOR_PAUSE_REQUESTED",
            operator_intervention_required=True,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Campaign is paused safely; new proposals and retries halted until explicit resume.",
        )

    # Level 7: Authorized transient retry (attempt 1 only, budget > 0, campaign active & open)
    if cat == FeedbackCategory.RETRYABLE_TRANSIENT_FAILURE:
        retry_eligible = (
            campaign.campaign_state == CampaignState.ACTIVE
            and not campaign.optimization_closed
            and snapshot.retries_remaining > 0
            and snapshot.total_reservations_remaining > 0
            and (classification.effective_attempt is None or classification.effective_attempt == 1)
        )
        if retry_eligible:
            return PolicyResolution(
                category=cat,
                action=OrchestrationAction.SCHEDULE_AUTHORIZED_RETRY,
                reason_code="AUTHORIZED_RETRY_SCHEDULED",
                operator_intervention_required=False,
                scientific_proposal_permitted=False,
                retry_permitted=True,
                message="Approved synthetic transient training failure eligible for single authorized retry.",
            )
        if snapshot.total_reservations_remaining <= 0 or snapshot.optimized_remaining <= 0:
            return PolicyResolution(
                category=FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION,
                action=OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
                reason_code="RETRY_OR_TOTAL_BUDGET_EXHAUSTED",
                operator_intervention_required=False,
                scientific_proposal_permitted=False,
                retry_permitted=False,
                message="Retry ineligible because total or optimized budget is exhausted; closing optimization.",
            )
        return PolicyResolution(
            category=FeedbackCategory.NON_RETRYABLE_TRAINING_FAILURE,
            action=OrchestrationAction.CONTINUE_OPTIMIZATION,
            reason_code="RETRY_BUDGET_EXHAUSTED_CONTINUING",
            operator_intervention_required=False,
            scientific_proposal_permitted=True,
            retry_permitted=False,
            message="Retry budget exhausted; prior attempt terminal failure accepted and campaign may continue.",
        )

    # Level 8: Budget or duplicate limit exhaustion
    if (
        snapshot.campaign_state != CampaignState.ACTIVE
        or snapshot.total_reservations_remaining <= 0
        or (snapshot.baseline_remaining <= 0 and snapshot.optimized_remaining <= 0)
        or snapshot.duplicate_proposals_remaining <= 0
    ):
        return PolicyResolution(
            category=FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION,
            action=OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            reason_code="CAMPAIGN_BUDGET_EXHAUSTED",
            operator_intervention_required=False,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Campaign execution or duplicate budget exhausted; closing optimization.",
        )

    if cat == FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION:
        if (
            classification.reason_code == "DUPLICATE_PROPOSAL_REJECTED"
            and snapshot.duplicate_proposals_remaining > 0
            and snapshot.optimized_remaining > 0
            and snapshot.total_reservations_remaining > 0
        ):
            return PolicyResolution(
                category=cat,
                action=OrchestrationAction.CONTINUE_OPTIMIZATION,
                reason_code="DUPLICATE_PROPOSAL_COUNTED_CONTINUING",
                operator_intervention_required=False,
                scientific_proposal_permitted=True,
                retry_permitted=False,
                message="Duplicate scientific proposal rejected without consuming trainer slot; optimization continues.",
            )
        return PolicyResolution(
            category=cat,
            action=OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            reason_code=classification.reason_code,
            operator_intervention_required=False,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Campaign budget or stop limit reached; closing optimization.",
        )

    # Level 9: Non-retryable training or configuration failure within policy caps
    if cat in (
        FeedbackCategory.NON_RETRYABLE_TRAINING_FAILURE,
        FeedbackCategory.CONFIGURATION_OR_CONTRACT_FAILURE,
    ):
        return PolicyResolution(
            category=cat,
            action=OrchestrationAction.CONTINUE_OPTIMIZATION,
            reason_code=classification.reason_code,
            operator_intervention_required=False,
            scientific_proposal_permitted=True,
            retry_permitted=False,
            message="Non-retryable candidate failure recorded; optimization may proceed within budget.",
        )

    # Level 10: Valid terminal development result
    if cat == FeedbackCategory.TERMINAL_VALID_DEVELOPMENT_RESULT:
        if (
            snapshot.optimized_remaining > 0
            and snapshot.total_reservations_remaining > 0
            and campaign.campaign_state == CampaignState.ACTIVE
        ):
            return PolicyResolution(
                category=cat,
                action=OrchestrationAction.CONTINUE_OPTIMIZATION,
                reason_code="VALID_DEVELOPMENT_RESULT_CONTINUING",
                operator_intervention_required=False,
                scientific_proposal_permitted=True,
                retry_permitted=False,
                message="Valid development result recorded; optimization continues within remaining budget.",
            )
        return PolicyResolution(
            category=cat,
            action=OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET,
            reason_code="DEVELOPMENT_BUDGET_COMPLETED",
            operator_intervention_required=False,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            message="Valid development result recorded and campaign execution budget is complete.",
        )

    # Fail closed defensive fallback for any unrecognized category
    return PolicyResolution(
        category=FeedbackCategory.INTEGRITY_INCIDENT,
        action=OrchestrationAction.BLOCK_INTEGRITY_FAILURE,
        reason_code="FAIL_CLOSED_UNHANDLED_CATEGORY",
        operator_intervention_required=True,
        scientific_proposal_permitted=False,
        retry_permitted=False,
        message="Unhandled feedback category rejected conservatively.",
    )
