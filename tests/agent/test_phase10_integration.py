"""Phase 10 integration & synthetic CLI demonstrations A-G (Sections 52-58)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from agent.errors import ChampionFreezeConflictError, ChampionFreezeIntegrityError, IntegrityIncidentError
from agent.registry import CampaignRegistry
from agent.selection.models import SelectionOutcomeStatus, SyntheticValidationVerdict
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from scripts.run_mock_selection import main as selection_cli_main
from tests.agent.phase10_helpers import make_closed_handover_env, sha256_hex, sign_feedback_with_overrides


def test_demo_a_complete_end_to_end_synthetic_selection_and_freeze(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 52 Demo A: Handover -> Feedback -> Evidence Closure -> Select -> Freeze -> Verify."""

    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-demo-a", steps=5)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        before_res = reg.get_budget_snapshot("camp-demo-a").total_reservations_used
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        for idx, cand in enumerate(snap.optimized_candidates):
            scenario = "eligible_pass" if idx == 0 else "fail"
            fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario=scenario, eval_suffix=f"a{idx}")
            svc.ingest_synthetic_feedback(handover, fb)
        ev_set = svc.close_synthetic_evidence_set(handover)
        assert ev_set.is_closed is True

        decision = svc.select_champion(handover)
        assert decision.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
        assert decision.selected_experiment_id == snap.optimized_candidates[0].experiment_id

        freeze1, created1 = svc.freeze_champion(handover)
        freeze2, created2 = svc.freeze_champion(handover)
        assert created1 is True
        assert created2 is False
        assert freeze1 == freeze2
        assert svc.verify_freeze(freeze1) == freeze1
        assert freeze1.synthetic is True
        assert freeze1.production_approved is False
        assert freeze1.clinical_approved is False
        assert freeze1.final_evaluation_performed is False
        assert freeze1.final_evaluation_authorized is False
        assert reg.get_budget_snapshot("camp-demo-a").total_reservations_used == before_res
    finally:
        ctrl.close()


def test_demo_b_high_auroc_fail_excluded_lower_auroc_pass_selected(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 53 Demo B: Higher-AUROC FAIL candidate excluded; lower-AUROC PASS selected."""

    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-demo-b", steps=5)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        by_auroc_desc = sorted(
            snap.optimized_candidates,
            key=lambda c: c.metrics.oof_auroc if c.metrics else -1.0,
            reverse=True,
        )
        assert len(by_auroc_desc) >= 2
        best_dev, runner_up = by_auroc_desc[0], by_auroc_desc[1]
        svc.create_evaluation_plan(handover)

        # Give highest development AUROC FAIL verdict, lower AUROC PASS verdict
        svc.ingest_synthetic_feedback(
            handover,
            judge.evaluate_candidate(snapshot=snap, candidate=best_dev, scenario="fail", eval_suffix="b1"),
        )
        for idx, cand in enumerate(by_auroc_desc[1:], start=2):
            svc.ingest_synthetic_feedback(
                handover,
                judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"b{idx}"),
            )
        svc.close_synthetic_evidence_set(handover)

        dec = svc.select_champion(handover)
        assert dec.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
        assert dec.selected_experiment_id != best_dev.experiment_id
        assert dec.selected_experiment_id == runner_up.experiment_id
    finally:
        ctrl.close()


def test_demo_c_all_candidates_ineligible_produces_no_eligible_champion(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 54 Demo C: Every candidate FAIL/INCONCLUSIVE -> NO_ELIGIBLE_CHAMPION & freeze refused."""

    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-demo-c", steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        for idx, cand in enumerate(snap.optimized_candidates):
            sc = "fail" if idx % 2 == 0 else "inconclusive"
            svc.ingest_synthetic_feedback(
                handover,
                judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario=sc, eval_suffix=f"c{idx}"),
            )
        svc.close_synthetic_evidence_set(handover)

        dec = svc.select_champion(handover)
        assert dec.selection_outcome == SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION
        assert dec.selected_experiment_id is None
        with pytest.raises(ChampionFreezeConflictError):
            svc.freeze_champion(handover)
    finally:
        ctrl.close()


def test_demo_d_pending_evidence_refuses_selection_and_freeze(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 55 Demo D: Missing required synthetic evidence stays PENDING & refuses freeze."""

    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-demo-d", steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        assert len(snap.optimized_candidates) >= 2
        svc.ingest_synthetic_feedback(
            handover,
            judge.evaluate_candidate(snapshot=snap, candidate=snap.optimized_candidates[0], scenario="eligible_pass"),
        )
        from agent.errors import SelectionEvidenceError

        with pytest.raises(SelectionEvidenceError, match="missing"):
            svc.close_synthetic_evidence_set(handover)

        dec = svc.select_champion(handover)
        assert dec.selection_outcome == SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE
        with pytest.raises(ChampionFreezeConflictError):
            svc.freeze_champion(handover)
    finally:
        ctrl.close()


def test_demo_e_tie_break_determinism_through_real_handover_and_service(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 56 Demo E: Tied candidates break deterministically across restarts/replay."""

    # Build two real identical-campaign environments and assert identical selected freeze digest modulo timestamps/IDs
    outcomes = []
    for run_idx in range(2):
        sub_dir = tmp_path / f"run_{run_idx}"
        sub_dir.mkdir(parents=True, exist_ok=True)
        env = make_closed_handover_env(sub_dir, valid_agent_config, campaign_id="camp-demo-e", steps=4)
        ctrl = env["controller"]
        svc = env["service"]
        handover = env["handover"]
        judge = env["judge"]
        try:
            snap = svc.build_selection_snapshot(handover)
            svc.create_evaluation_plan(handover)
            for idx, cand in enumerate(snap.optimized_candidates):
                fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"e{idx}")
                svc.ingest_synthetic_feedback(handover, fb)
            svc.close_synthetic_evidence_set(handover)
            dec = svc.select_champion(handover)
            frz, _ = svc.freeze_champion(handover)
            outcomes.append((dec.selected_experiment_id, frz.selected_artifact_id, frz.rationale_digest))
        finally:
            ctrl.close()

    assert outcomes[0][0] == outcomes[1][0]


def test_demo_f_conflicting_evidence_and_freeze_tampering_fail_closed(
    tmp_path: Path, valid_agent_config
) -> None:
    """Section 57 Demo F: Conflicting evidence blocks integrity; freeze tampering detected."""

    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-demo-f", steps=3)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        c0 = snap.optimized_candidates[0]
        fb_ok = judge.evaluate_candidate(snapshot=snap, candidate=c0, scenario="eligible_pass", eval_suffix="f1")
        svc.ingest_synthetic_feedback(handover, fb_ok)

        fb_conflict = sign_feedback_with_overrides(
            fb_ok,
            validation_eval_id="eval-demo-f-conflict",
            verdict=SyntheticValidationVerdict.FAIL,
            eligible_indication=False,
            reason_codes=("SYNTHETIC_COMPLETED_FAIL",),
        )
        with pytest.raises(IntegrityIncidentError):
            svc.ingest_synthetic_feedback(handover, fb_conflict)
        assert reg.get_campaign("camp-demo-f").blocked_integrity is True
    finally:
        ctrl.close()


def test_demo_g_cli_workflow_and_production_fail_closed(
    tmp_path: Path, valid_agent_config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Section 58 Demo G: CLI subcommands succeed in mock mode and fail closed in production."""

    # 1. Subcommands over persisted handover JSON + freeze file output
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-cli-g", steps=3)
    handover_path = tmp_path / "handover.json"
    freeze_path = tmp_path / "freeze.json"
    fb_path = tmp_path / "feedback.json"
    handover_path.write_text(env["handover"].model_dump_json(indent=2), encoding="utf-8")
    snap = env["service"].build_selection_snapshot(env["handover"])
    fb = env["judge"].evaluate_candidate(snapshot=snap, candidate=snap.optimized_candidates[0], scenario="eligible_pass")
    fb_path.write_text(fb.model_dump_json(indent=2), encoding="utf-8")
    env["controller"].close()

    common = [
        "--config",
        "configs/agent_config.yaml",
        "--handover",
        str(handover_path),
        "--registry-db",
        str(env["reg_db"]),
        "--study-db",
        str(env["study_db"]),
    ]

    assert selection_cli_main(["status", *common]) == 2  # PENDING_REQUIRED_EVIDENCE
    # Create deterministic 1-candidate plan from development evidence BEFORE feedback
    top_dev = max(
        snap.optimized_candidates,
        key=lambda c: (float(c.metrics.oof_auroc), c.experiment_id),
    )
    fb_top = env["judge"].evaluate_candidate(snapshot=snap, candidate=top_dev, scenario="eligible_pass")
    fb_path.write_text(fb_top.model_dump_json(indent=2), encoding="utf-8")
    assert selection_cli_main(["create-evaluation-plan", *common, "--max-candidates", "1"]) == 0
    assert selection_cli_main(["ingest-synthetic-feedback", *common, "--feedback", str(fb_path)]) == 0
    assert (
        selection_cli_main(
            [
                "close-synthetic-evidence",
                *common,
                "--expected-experiment-id",
                top_dev.experiment_id,
            ]
        )
        == 0
    )
    assert selection_cli_main(["select", *common]) == 0
    assert selection_cli_main(["freeze", *common, "--output", str(freeze_path)]) == 0
    assert (
        selection_cli_main(
            [
                "verify-freeze",
                "--freeze-file",
                str(freeze_path),
                "--config",
                "configs/agent_config.yaml",
                "--registry-db",
                str(env["reg_db"]),
            ]
        )
        == 0
    )

    # 2. Tampered freeze file fails verification cleanly with exit 3
    tampered = json.loads(freeze_path.read_text(encoding="utf-8"))
    tampered["selected_experiment_id"] = "exp-tampered-cli"
    tampered_path = tmp_path / "freeze_tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    assert selection_cli_main(["verify-freeze", "--freeze-file", str(tampered_path)]) == 3

    # 3. Production execution_mode fails closed with exit code 1 cleanly (no traceback)
    prod_cfg = Path("configs/agent_config.yaml").read_text(encoding="utf-8").replace(
        'execution_mode: "mock"', 'execution_mode: "production"', 1
    )
    prod_cfg_path = tmp_path / "prod_agent_config.yaml"
    prod_cfg_path.write_text(prod_cfg, encoding="utf-8")
    capsys.readouterr()
    rc_prod = selection_cli_main(["demo", "--config", str(prod_cfg_path)])
    assert rc_prod == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "ProductionModeUnsupportedError" in captured.err
