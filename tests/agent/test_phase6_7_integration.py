"""End-to-end Phase 6-7 CLI lifecycle integration test (temp DBs strictly isolated)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from agent.optimization.study_manager import make_study_name
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def _run_cli(args: list[str]) -> dict:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.run_mock_optimization", *args],
        cwd=str(Path(__file__).resolve().parents[2]),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_full_phase6_7_cli_optimization_lifecycle_restart_retry_and_closure(tmp_path):
    cfg = str(Path(__file__).resolve().parents[2] / "configs" / "agent_config.yaml")
    reg_db = str(tmp_path / "opt_campaigns.sqlite3")
    study_db = str(tmp_path / "opt_studies.sqlite3")
    camp = "demo-opt-cli-01"

    init_out = _run_cli([
        "init", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s1",
    ])
    assert init_out["campaign_state"] == "ACTIVE"
    assert init_out["study_name"] == make_study_name(camp)
    assert init_out["direction"] == "MAXIMIZE"
    assert init_out["sampler"] == "TPESampler"
    assert init_out["startup_enqueued"] is True

    # Step 1: separate dummy baseline (does NOT enter Optuna study)
    s1 = _run_cli([
        "step", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s1",
    ])
    assert s1["status"] == "BASELINE_COMPLETED"
    assert s1["model_type"] == "dummy_prior"
    assert s1["optuna_trial_number"] is None
    assert s1["judge_invocation_count"] == 0

    # Step 2: startup trial 0 simulated transient trainer failure -> RETRY_PENDING
    s2 = _run_cli([
        "step", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s1",
        "--scenario", "transient_training_failure",
    ])
    assert s2["status"] == "RETRY_PENDING"
    assert s2["optuna_trial_number"] == 0
    assert s2["optuna_trial_state"] == "RUNNING"

    # Restart process (run-s2) -> status shows trial 0 RUNNING + 2 queued WAITING startup trials
    st = _run_cli([
        "status", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s2",
    ])
    assert len(st["optuna_trials"]) == 3
    assert st["optuna_trials"][0]["state"] == "RUNNING"
    assert [t["state"] for t in st["optuna_trials"][1:]] == ["WAITING", "WAITING"]

    run_out = _run_cli([
        "run", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s2",
        "--max-steps", "20",
    ])
    assert run_out["baseline_executed"] is True
    assert run_out["retries_executed"] == 1
    assert run_out["trials_completed"] == 12
    assert run_out["optimization_closed"] is True
    assert run_out["budget_snapshot"]["baseline_used"] == 1
    assert run_out["budget_snapshot"]["optimized_used"] == 12
    assert run_out["budget_snapshot"]["retries_used"] == 1
    assert run_out["budget_snapshot"]["total_reservations_used"] == 14
    assert run_out["best_observed_auroc"] is not None

    # First step in run_out should have retried trial 0 as attempt=2 cleanly!
    assert run_out["steps"][0]["status"] == "RETRY_COMPLETED"
    assert run_out["steps"][0]["optuna_trial_number"] == 0
    assert run_out["steps"][0]["attempt"] == 2

    # Post-closure step refuses new proposals without increasing trial count
    after = _run_cli([
        "step", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s3",
    ])
    assert after["status"] == "OPTIMIZATION_CLOSED"
    assert after["optimization_closed"] is True
    assert after["trainer_invocation_count"] == 0

    st_final = _run_cli([
        "status", "--config", cfg, "--campaign", camp,
        "--registry-db", reg_db, "--study-db", study_db, "--run-id", "run-s3",
    ])
    assert len(st_final["optuna_trials"]) == 12
    assert st_final["campaign"]["optimization_closed"] is True
