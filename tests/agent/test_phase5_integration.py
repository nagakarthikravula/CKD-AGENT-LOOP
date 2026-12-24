"""Stage H2: End-to-end persistent CLI demonstration across process restarts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from agent.mocks.trainer import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_pcli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-m", "scripts.run_persistent_mock_agent", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_stage_h2_full_persistent_cli_lifecycle_restart_duplicate_retry_and_recovery(
    tmp_path, valid_agent_config
):
    db = tmp_path / "demo_h2.sqlite3"
    cfg = "configs/agent_config.yaml"
    camp = "demo-phase5-cli"

    # 1. Initialize campaign
    r_init = _run_pcli("init", "--config", cfg, "--db", str(db), "--campaign", camp, "--run-id", "run-cli-01")
    assert r_init.returncode == 0, r_init.stdout + r_init.stderr
    assert json.loads(r_init.stdout)["campaign_state"] == "ACTIVE"

    # 2. Execute dummy baseline
    r_base = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-base-01", "--model", "dummy_prior", "--run-id", "run-cli-01",
    )
    assert r_base.returncode == 0
    d_base = json.loads(r_base.stdout)
    assert d_base["execution_status"] == "SYNTHETIC_EVALUATION_COMPLETED"
    assert d_base["budget_snapshot"]["baseline_used"] == 1

    # 3. Execute optimized experiment
    r_opt = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-opt-01", "--model", "logistic_regression", "--run-id", "run-cli-01",
    )
    assert r_opt.returncode == 0
    assert json.loads(r_opt.stdout)["budget_snapshot"]["optimized_used"] == 1

    # 4-5. Fresh process status & history inspection (restart persistence)
    r_hist = _run_pcli("history", "--db", str(db), "--campaign", camp)
    assert r_hist.returncode == 0
    hist = json.loads(r_hist.stdout)
    assert len(hist["logical_experiments"]) == 2
    assert len(hist["execution_attempts"]) == 2

    # 6-7. Submit duplicate scientific config under different experiment_id & new run_id
    r_dup = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-opt-dup", "--model", "logistic_regression", "--run-id", "run-cli-02",
    )
    assert r_dup.returncode == 0
    d_dup = json.loads(r_dup.stdout)
    assert d_dup["execution_status"] == "DUPLICATE_REJECTED"
    assert d_dup["trainer_invocation_count"] == 0
    assert d_dup["budget_snapshot"]["duplicate_proposals"] == 1

    # 8. Submit retry-eligible Trainer failure
    r_fail = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-retry-01", "--model", "logistic_regression",
        "--hyperparameters-json", '{"C": 2.5, "penalty": "l2", "class_weight": null}',
        "--scenario", "transient_training_failure", "--run-id", "run-cli-02",
    )
    assert r_fail.returncode == 0
    assert json.loads(r_fail.stdout)["execution_status"] == "TRAINER_FAILED"

    # 9-10. Execute authorized retry (attempt 2) & confirm retry accounting persists
    r_ret = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-retry-01", "--model", "logistic_regression",
        "--hyperparameters-json", '{"C": 2.5, "penalty": "l2", "class_weight": null}',
        "--attempt", "2", "--scenario", "pass", "--run-id", "run-cli-03",
    )
    assert r_ret.returncode == 0
    d_ret = json.loads(r_ret.stdout)
    assert d_ret["execution_status"] == "SYNTHETIC_EVALUATION_COMPLETED"
    assert d_ret["budget_snapshot"]["retries_used"] == 1
    assert d_ret["budget_snapshot"]["total_reservations_used"] == 4

    # 11-12. Create an unresolved RUNNING reservation & confirm CLI status/reconcile workflow
    from agent.mocks.trainer import build_synthetic_experiment_request

    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    req_unres = build_synthetic_experiment_request(
        campaign_id=camp,
        run_id="run-cli-03",
        experiment_id="exp-crashed-01",
        hyperparameters={"C": 4.0, "penalty": "l2", "class_weight": None},
    )
    res_unres = reg.reserve_execution(req_unres, run_id="run-cli-03")
    reg.claim_and_mark_running(res_unres.reservation_id, run_id="run-cli-03")

    r_stat = _run_pcli("status", "--db", str(db), "--campaign", camp, "--run-id", "run-cli-04")
    assert r_stat.returncode == 0
    st = json.loads(r_stat.stdout)
    assert st["recovery_assessment"]["requires_explicit_operator_recovery"] is True
    assert st["recovery_assessment"]["safe_to_execute_new_work"] is False

    # Confirm blocked until explicit reconciliation
    r_blocked = _run_pcli(
        "execute", "--config", cfg, "--db", str(db), "--campaign", camp,
        "--experiment", "exp-after-crash", "--model", "logistic_regression",
        "--hyperparameters-json", '{"C": 5.0, "penalty": "l2", "class_weight": null}',
        "--run-id", "run-cli-04",
    )
    assert json.loads(r_blocked.stdout)["execution_status"] == "BUDGET_REJECTED"
    assert json.loads(r_blocked.stdout)["trainer_invocation_count"] == 0

    r_rec = _run_pcli(
        "reconcile", "--db", str(db), "--campaign", camp,
        "--reservation", res_unres.reservation_id,
        "--reason", "Confirmed prior PID dead.", "--confirm-inactive",
    )
    assert r_rec.returncode == 0
    assert json.loads(r_rec.stdout)["attempt"]["attempt_state"] == "INTERRUPTED"
