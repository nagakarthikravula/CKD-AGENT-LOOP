"""Conservative recovery assessment and explicit unresolved-attempt reconciliation."""

from __future__ import annotations

from typing import Sequence

from agent.registry_models import (
    CampaignRecord,
    ExecutionAttemptRecord,
    RecoveryAssessment,
    UNRESOLVED_ATTEMPT_STATES,
)


def assess_recovery_state(
    campaign: CampaignRecord,
    attempts: Sequence[ExecutionAttemptRecord],
    *,
    current_run_id: str | None = None,
) -> RecoveryAssessment:
    """Assess whether an existing campaign has unresolved attempts blocking execution.

    Conservative policy: never assumes a differing `run_id` implies a dead process;
    requires explicit operator reconciliation after confirming prior executor inactivity.
    """

    unresolved = tuple(
        att for att in attempts if att.attempt_state in UNRESOLVED_ATTEMPT_STATES
    )
    if not unresolved:
        safe_new = campaign.campaign_state.value == "ACTIVE"
        msg = (
            "No unresolved execution attempts; campaign ready."
            if safe_new
            else f"Campaign stopped ({campaign.campaign_state.value}): {campaign.stop_reason or 'policy limit reached'}."
        )
        return RecoveryAssessment(
            campaign_id=campaign.campaign_id,
            campaign_state=campaign.campaign_state,
            unresolved_attempts=(),
            safe_to_execute_new_work=safe_new,
            requires_explicit_operator_recovery=False,
            same_session_unresolved=False,
            other_session_unresolved=False,
            message=msg,
        )

    same_session = any(
        current_run_id is not None and att.run_id == current_run_id
        for att in unresolved
    )
    other_session = any(
        current_run_id is None or att.run_id != current_run_id
        for att in unresolved
    )
    res_ids = ", ".join(att.reservation_id for att in unresolved)
    return RecoveryAssessment(
        campaign_id=campaign.campaign_id,
        campaign_state=campaign.campaign_state,
        unresolved_attempts=unresolved,
        safe_to_execute_new_work=False,
        requires_explicit_operator_recovery=True,
        same_session_unresolved=same_session,
        other_session_unresolved=other_session,
        message=(
            f"Campaign has {len(unresolved)} unresolved execution reservation(s) [{res_ids}]. "
            "New execution and automatic retries are blocked pending explicit operator reconciliation."
        ),
    )
