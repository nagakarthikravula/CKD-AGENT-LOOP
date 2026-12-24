"""Adversarial regression suite for M2-P10-001 (Immutable Expected Evaluation Plan, Section 12)."""

from __future__ import annotations

from pathlib import Path
import threading

import pytest

from agent.errors import ChampionFreezeConflictError, IntegrityIncidentError, SelectionEvidenceError
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration.handover import compute_handover_package_digest
from agent.registry import CampaignRegistry
from agent.registry_models import LogicalExperimentState
from agent.selection.models import PlanLifecycleState, SelectionOutcomeStatus
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env, sha256_hex


def test_p10_001_1_feedback_before_plan_creation_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-001-1", steps=3)
    ctrl, svc, ho, judge = env["controller"], env["service"], env["handover"], env["judge"]
    try:
        snap = svc.build_selection_snapshot(ho)
        assert svc.inspect_status(ho).plan_lifecycle_state == PlanLifecycleState.PLAN_NOT_CREATED
        fb = judge.evaluate_candidate(snapshot=snap, candidate=snap.optimized_candidates[0], scenario="eligible_pass")
        with pytest.raises(SelectionEvidenceError, match="ExpectedEvaluationPlan"):
            svc.ingest_synthetic_feedback(ho, fb)
        assert svc.repository.list_feedback("camp-p10-001-1") == ()
    finally:
        ctrl.close()


def test_p10_001_2_to_4_deterministic_plan_identical_and_conflicting_replay(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-234"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=5)
    ctrl, svc, reg, ho = env["controller"], env["service"], env["registry"], env["handover"]
    try:
        res_before = reg.get_budget_snapshot(cid).total_reservations_used
        plan1, created1 = svc.create_evaluation_plan(ho)
        plan2, created2 = svc.create_evaluation_plan(ho)
        assert created1 is True
        assert created2 is False
        assert plan1 == plan2
        assert reg.get_budget_snapshot(cid).total_reservations_used == res_before

        # Conflicting plan replay (different limit / membership / plan_id) -> preserves original, blocks campaign
        with pytest.raises(IntegrityIncidentError):
            svc.create_evaluation_plan(ho, max_candidates=1)
        assert reg.get_campaign(cid).blocked_integrity is True
        assert svc.repository.get_evaluation_plan(cid) == plan1
        assert any(e.event_type == "PLAN_CONFLICT_INTEGRITY_BLOCK" for e in reg.list_events(cid))
        assert reg.get_budget_snapshot(cid).total_reservations_used == res_before
    finally:
        ctrl.close()


def test_p10_001_4b_alternate_plan_id_cannot_bypass_one_plan_per_campaign(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-4b"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl, svc, reg, ho = env["controller"], env["service"], env["registry"], env["handover"]
    try:
        plan1, created1 = svc.create_evaluation_plan(ho)
        assert created1 is True
        with pytest.raises(IntegrityIncidentError):
            svc.create_evaluation_plan(ho, plan_id="plan-bypass-alternate")
        assert svc.repository.get_evaluation_plan(cid) == plan1
        assert reg.get_campaign(cid).blocked_integrity is True
    finally:
        ctrl.close()


def test_p10_001_5_and_6_membership_modification_after_feedback_and_unplanned_candidate(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-56"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=5)
    ctrl, svc, reg, ho, judge = env["controller"], env["service"], env["registry"], env["handover"], env["judge"]
    try:
        snap = svc.build_selection_snapshot(ho)
        plan, _ = svc.create_evaluation_plan(ho, max_candidates=1)
        planned_id = plan.expected_experiment_ids[0]
        unplanned_cand = next(c for c in snap.optimized_candidates if c.experiment_id != planned_id)
        planned_cand = next(c for c in snap.optimized_candidates if c.experiment_id == planned_id)

        # Unplanned candidate feedback rejected cleanly without polluting feedback table
        fb_unplanned = judge.evaluate_candidate(snapshot=snap, candidate=unplanned_cand, scenario="eligible_pass", eval_suffix="unp")
        with pytest.raises(SelectionEvidenceError, match="outside fixed ExpectedEvaluationPlan"):
            svc.ingest_synthetic_feedback(ho, fb_unplanned)

        # Ingest FAIL feedback on the planned candidate, then attempt adaptive membership change
        fb_fail = judge.evaluate_candidate(snapshot=snap, candidate=planned_cand, scenario="fail", eval_suffix="plf")
        svc.ingest_synthetic_feedback(ho, fb_fail)

        with pytest.raises(IntegrityIncidentError):
            svc.create_evaluation_plan(ho, max_candidates=None)
        assert reg.get_campaign(cid).blocked_integrity is True
        assert svc.repository.get_evaluation_plan(cid) == plan
    finally:
        ctrl.close()


def test_p10_001_7_and_8_mismatched_artifact_and_handover_digest_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-78"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl, svc, ho, judge = env["controller"], env["service"], env["handover"], env["judge"]
    try:
        snap = svc.build_selection_snapshot(ho)
        svc.create_evaluation_plan(ho)
        c0 = snap.optimized_candidates[0]

        fb_bad_art = judge.evaluate_candidate(snapshot=snap, candidate=c0, scenario="artifact_checksum_mismatch", eval_suffix="ba")
        with pytest.raises(SelectionEvidenceError, match="binding failed|disagrees"):
            svc.ingest_synthetic_feedback(ho, fb_bad_art)

        from tests.agent.phase10_helpers import sign_feedback_with_overrides

        fb_ok = judge.evaluate_candidate(snapshot=snap, candidate=c0, scenario="eligible_pass", eval_suffix="bho")
        fb_bad_ho = sign_feedback_with_overrides(fb_ok, handover_digest=sha256_hex("wrong-ho"))
        with pytest.raises(SelectionEvidenceError, match="HANDOVER_DIGEST_MISMATCH|disagrees"):
            svc.ingest_synthetic_feedback(ho, fb_bad_ho)
    finally:
        ctrl.close()


def test_p10_001_9_missing_baseline_evidence_where_required_blocks_plan_and_closure(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-9"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl, svc, ho, judge = env["controller"], env["service"], env["handover"], env["judge"]
    try:
        # Failed development baseline inside handover must reject plan creation
        bad_base = ho.baseline_summary.model_copy(update={"logical_state": LogicalExperimentState.FAILED})
        bad_ho = ho.model_copy(update={"baseline_summary": bad_base})
        bad_ho = bad_ho.model_copy(update={"handover_digest": compute_handover_package_digest(bad_ho)})
        with pytest.raises((IntegrityIncidentError, SelectionEvidenceError, Exception)):
            svc.create_evaluation_plan(bad_ho)

        # When require_baseline_feedback=True in immutable plan, missing baseline feedback blocks closure & selection!
        snap = svc.build_selection_snapshot(ho)
        svc.create_evaluation_plan(ho, require_baseline_feedback=True)
        for idx, cand in enumerate(snap.optimized_candidates):
            fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"rb{idx}")
            svc.ingest_synthetic_feedback(ho, fb)
        with pytest.raises(SelectionEvidenceError, match="missing"):
            svc.close_synthetic_evidence_set(ho)

        # Once required baseline feedback arrives, closure succeeds AND dummy_prior remains strictly excluded!
        fb_base = judge.evaluate_candidate(snapshot=snap, candidate=snap.baseline_candidate, scenario="eligible_pass", eval_suffix="base")
        svc.ingest_synthetic_feedback(ho, fb_base)
        svc.close_synthetic_evidence_set(ho)
        dec = svc.select_champion(ho)
        assert dec.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
        assert dec.selected_experiment_id != snap.baseline_candidate.experiment_id
    finally:
        ctrl.close()


def test_p10_001_10_to_12_missing_candidate_reduced_subset_and_expanded_subset_closure_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-sub"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=5)
    ctrl, svc, reg, ho, judge = env["controller"], env["service"], env["registry"], env["handover"], env["judge"]
    try:
        snap = svc.build_selection_snapshot(ho)
        plan, _ = svc.create_evaluation_plan(ho)
        assert len(plan.expected_experiment_ids) >= 2

        # Expanded caller subset before closure rejected
        with pytest.raises(SelectionEvidenceError, match="disagrees with immutable ExpectedEvaluationPlan"):
            svc.close_synthetic_evidence_set(ho, expected_experiment_ids=[*plan.expected_experiment_ids, "exp-extra-001"])

        # Missing optimized candidate feedback blocks closure
        svc.ingest_synthetic_feedback(
            ho,
            judge.evaluate_candidate(snapshot=snap, candidate=snap.optimized_candidates[0], scenario="eligible_pass", eval_suffix="sub0"),
        )
        with pytest.raises(SelectionEvidenceError, match="missing"):
            svc.close_synthetic_evidence_set(ho)

        # Attempt closure using reduced subset AFTER feedback -> fails closed and commits integrity block!
        with pytest.raises((SelectionEvidenceError, IntegrityIncidentError)):
            svc.close_synthetic_evidence_set(ho, expected_experiment_ids=[plan.expected_experiment_ids[0]])
        assert reg.get_campaign(cid).blocked_integrity is True
        assert any(e.event_type == "ADAPTIVE_MEMBERSHIP_CLOSURE_BLOCKED" for e in reg.list_events(cid))
    finally:
        ctrl.close()


def test_p10_001_13_14_15_17_verdict_independence_no_eligible_and_restart_zero_reservations(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-001-rst"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl, svc, reg, reg_db, study_db, ho, judge = (
        env["controller"],
        env["service"],
        env["registry"],
        env["reg_db"],
        env["study_db"],
        env["handover"],
        env["judge"],
    )
    res_before = reg.get_budget_snapshot(cid).total_reservations_used
    snap = svc.build_selection_snapshot(ho)
    plan1, _ = svc.create_evaluation_plan(ho)
    for idx, cand in enumerate(snap.optimized_candidates):
        svc.ingest_synthetic_feedback(
            ho,
            judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="fail", eval_suffix=f"nf{idx}"),
        )
    ctrl.close()

    # Restart across completely fresh SQLite + Optuna connections
    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    tr2 = OptunaTrialRegistry(reg2)
    sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
    try:
        svc2 = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg2,
            trial_registry=tr2,
            study_manager=sm2,
        )
        assert svc2.repository.get_evaluation_plan(cid) == plan1
        assert svc2.inspect_status(ho).plan_lifecycle_state == PlanLifecycleState.EVIDENCE_COMPLETE

        # Evidence complete even though all FAIL -> closure succeeds & NO_ELIGIBLE_CHAMPION -> freeze refused!
        ev_set = svc2.close_synthetic_evidence_set(ho)
        assert ev_set.is_closed is True
        dec = svc2.select_champion(ho)
        assert dec.selection_outcome == SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION
        with pytest.raises(ChampionFreezeConflictError):
            svc2.freeze_champion(ho)
        assert reg2.get_budget_snapshot(cid).total_reservations_used == res_before
    finally:
        sm2.close()


def test_p10_001_16_concurrent_conflicting_plan_creation(tmp_path: Path, valid_agent_config) -> None:
    cid = "camp-p10-001-conc"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    reg_db, study_db, ho = env["reg_db"], env["study_db"], env["handover"]
    env["controller"].close()

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, object]] = []

    def _worker(tag: str, limit: int | None) -> None:
        reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        tr2 = OptunaTrialRegistry(reg2)
        sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
        svc2 = SelectionService(config=valid_agent_config, campaign_registry=reg2, trial_registry=tr2, study_manager=sm2)
        try:
            plan, created = svc2.create_evaluation_plan(
                ho,
                max_candidates=limit,
                _pre_tx_hook=lambda: barrier.wait(timeout=10),
            )
            outcomes.append((tag, ("created", plan.plan_id, created)))
        except IntegrityIncidentError:
            outcomes.append((tag, "integrity_blocked"))
        finally:
            sm2.close()

    t1 = threading.Thread(target=_worker, args=("full", None))
    t2 = threading.Thread(target=_worker, args=("limit1", 1))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(outcomes) == 2
    assert any(o[1] == "integrity_blocked" for o in outcomes)
    reg_chk = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    assert reg_chk.get_campaign(cid).blocked_integrity is True
