"""Phase 10 selection workflow, precedence & idempotency tests (Section 50)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.mocks.selection_judge import make_synthetic_validation_feedback
from agent.selection.models import (
    SelectionOutcomeStatus,
    SyntheticEvaluationStatus,
    SyntheticValidationVerdict,
)
from tests.agent.phase10_helpers import (
    make_closed_handover_env,
    make_evidence_set_for_snapshot,
    make_plan_for_snapshot,
    make_synthetic_snapshot,
)
from agent.selection.selector import evaluate_selection_decision
from agent.selection.models import SyntheticFeedbackAdapter


def test_selection_pending_when_evidence_set_open_or_feedback_missing(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-pend", steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        # Before plan creation -> PENDING_REQUIRED_EVIDENCE
        dec0 = svc.select_champion(handover)
        assert dec0.selection_outcome == SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE

        # Fix immutable plan, ingest only first candidate -> still PENDING_REQUIRED_EVIDENCE
        # (and closure rejects missing feedback!)
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        c0 = snap.optimized_candidates[0]
        fb0 = judge.evaluate_candidate(snapshot=snap, candidate=c0, scenario="eligible_pass")
        svc.ingest_synthetic_feedback(handover, fb0)

        from agent.errors import SelectionEvidenceError

        with pytest.raises(SelectionEvidenceError, match="missing"):
            svc.close_synthetic_evidence_set(handover)

        dec1 = svc.select_champion(handover)
        assert dec1.selection_outcome == SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE
    finally:
        ctrl.close()


def test_selection_no_eligible_champion_when_all_evaluated_candidates_fail_or_inconclusive(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-noelig", steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        for idx, cand in enumerate(snap.optimized_candidates):
            scenario = "fail" if idx % 2 == 0 else "inconclusive"
            fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario=scenario, eval_suffix=f"ne{idx}")
            svc.ingest_synthetic_feedback(handover, fb)
        svc.close_synthetic_evidence_set(handover)

        dec = svc.select_champion(handover)
        assert dec.selection_outcome == SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION
        assert dec.selected_experiment_id is None
        assert dec.eligible_count == 0
    finally:
        ctrl.close()


def test_selection_champion_selected_idempotent_across_replays_and_consumes_zero_trainer_budget(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-idemp", steps=5)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        res_before = reg.get_budget_snapshot("camp-p10-idemp").total_reservations_used
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        for idx, cand in enumerate(snap.optimized_candidates):
            fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"s{idx}")
            svc.ingest_synthetic_feedback(handover, fb)
        svc.close_synthetic_evidence_set(handover)

        dec1 = svc.select_champion(handover)
        dec2 = svc.select_champion(handover)
        assert dec1.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
        assert dec1 == dec2
        assert dec1.selected_experiment_id is not None
        assert dec1.rationale is not None
        assert dec1.synthetic is True
        assert dec1.production_approved is False
        assert dec1.final_evaluation_performed is False

        res_after = reg.get_budget_snapshot("camp-p10-idemp").total_reservations_used
        assert res_after == res_before
    finally:
        ctrl.close()


def test_selection_precedence_hierarchy_orders_integrity_recovery_frozen_and_pending() -> None:
    snap = make_synthetic_snapshot()
    plan = make_plan_for_snapshot(snap)
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)
    adapter = SyntheticFeedbackAdapter()
    fbs = {
        c.experiment_id: adapter.normalize(
            make_synthetic_validation_feedback(snapshot=snap, candidate=c, validation_eval_id=f"eval-p-{i}")
        )
        for i, c in enumerate(snap.optimized_candidates)
    }

    # Precedence 1: integrity block overrides everything (even frozen / unresolved / pass)
    d_int = evaluate_selection_decision(
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback_by_experiment=fbs,
        campaign_blocked_integrity=True,
        has_unresolved_recovery=True,
        existing_freeze_present=True,
    )
    assert d_int.selection_outcome == SelectionOutcomeStatus.BLOCKED_INTEGRITY

    # Precedence 2: unresolved recovery blocks handover
    d_rec = evaluate_selection_decision(
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback_by_experiment=fbs,
        campaign_blocked_integrity=False,
        has_unresolved_recovery=True,
        existing_freeze_present=True,
    )
    assert d_rec.selection_outcome == SelectionOutcomeStatus.BLOCKED_INVALID_HANDOVER

    # Precedence 3: already frozen short-circuits to CHAMPION_ALREADY_FROZEN
    d_frz = evaluate_selection_decision(
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback_by_experiment=fbs,
        campaign_blocked_integrity=False,
        has_unresolved_recovery=False,
        existing_freeze_present=True,
    )
    assert d_frz.selection_outcome == SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN
