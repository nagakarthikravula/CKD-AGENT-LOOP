"""End-to-end CLI verification demos for scripts.run_autonomous_agent (mock-only)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import yaml

from agent.mocks.trainer import build_synthetic_experiment_request
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "scripts.run_autonomous_agent", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_cli_demo_1_full_autonomous_campaign_and_handover_export(
    tmp_path: Path, default_config_path: Path
) -> None:
    cid = "camp-cli-full-01"
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    out_pkg = tmp_path / "handover_package.json"
    common = ["--config", str(default_config_path), "--campaign", cid, "--registry-db", str(reg_db), "--study-db", str(study_db)]

    p_init = _run_cli(["init", *common, "--run-id", "run-cli-1"])
    assert p_init.returncode == 0, p_init.stderr
    assert json.loads(p_init.stdout)["lifecycle_state"] == "INITIALIZED"

    p_run = _run_cli(["run", *common, "--run-id", "run-cli-1", "--max-steps", "20"])
    assert p_run.returncode == 0, p_run.stderr
    run_data = json.loads(p_run.stdout)
    assert run_data["final_lifecycle_state"] == "OPTIMIZATION_CLOSED"
    assert run_data["summary"]["budget_snapshot"]["baseline_used"] == 1
    assert run_data["summary"]["budget_snapshot"]["optimized_used"] == 12
    assert run_data["summary"]["handover_ready"] is True

    p_hist = _run_cli(["history", *common])
    assert p_hist.returncode == 0, p_hist.stderr
    hist = json.loads(p_hist.stdout)
    assert len(hist["logical_experiments"]) == 13
    assert len(hist["feedback_decisions"]) >= 13
    assert hist["closure_record"] is not None

    p_exp = _run_cli(["export-development-evidence", *common, "--output", str(out_pkg)])
    assert p_exp.returncode == 0, p_exp.stderr
    assert out_pkg.is_file()
    pkg = json.loads(out_pkg.read_text(encoding="utf-8"))
    assert pkg["campaign_id"] == cid
    assert pkg["production_approved"] is False
    assert pkg["champion_frozen"] is False
    assert pkg["official_validation_performed"] is False
    assert pkg["final_evaluation_performed"] is False


def test_cli_demo_2_transient_failure_and_authorized_retry(
    tmp_path: Path, default_config_path: Path
) -> None:
    cid = "camp-cli-retry-02"
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    common = ["--config", str(default_config_path), "--campaign", cid, "--registry-db", str(reg_db), "--study-db", str(study_db)]

    assert _run_cli(["init", *common]).returncode == 0
    s0 = _run_cli(["step", *common, "--scenario", "pass"])
    assert s0.returncode == 0
    assert json.loads(s0.stdout)["optimization_step"]["status"] == "BASELINE_COMPLETED"

    s1 = _run_cli(["step", *common, "--scenario", "transient_training_failure"])
    assert s1.returncode == 0
    assert json.loads(s1.stdout)["optimization_step"]["status"] == "RETRY_PENDING"

    s2 = _run_cli(["step", *common, "--scenario", "pass"])
    assert s2.returncode == 0
    d2 = json.loads(s2.stdout)
    assert d2["optimization_step"]["status"] == "RETRY_COMPLETED"
    assert d2["summary"]["budget_snapshot"]["retries_used"] == 1


def test_cli_demo_3_pause_resume_and_permanent_stop(
    tmp_path: Path, default_config_path: Path
) -> None:
    cid = "camp-cli-pause-03"
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    common = ["--config", str(default_config_path), "--campaign", cid, "--registry-db", str(reg_db), "--study-db", str(study_db)]

    assert _run_cli(["init", *common]).returncode == 0
    assert _run_cli(["step", *common]).returncode == 0

    p_pause = _run_cli(["pause", *common, "--reason", "Maintenance window"])
    assert p_pause.returncode == 0
    assert json.loads(p_pause.stdout)["lifecycle_state"] == "PAUSED"

    # Attempting to step while paused returns exit code 2 (BLOCKED)
    p_blocked = _run_cli(["step", *common])
    assert p_blocked.returncode == 2

    p_res = _run_cli(["resume", *common, "--run-id", "run-cli-resumed"])
    assert p_res.returncode == 0
    assert json.loads(p_res.stdout)["lifecycle_state"] == "OPTIMIZING"

    p_stop = _run_cli(["stop", *common, "--reason", "Operator halted campaign"])
    assert p_stop.returncode == 0
    assert json.loads(p_stop.stdout)["baseline_status"] == "SUCCEEDED"

    # Resuming after permanent stop fails with exit code 1
    assert _run_cli(["resume", *common]).returncode == 1


def test_cli_demo_4_crash_reconciliation_and_exit_code_2_and_3(
    tmp_path: Path, default_config_path: Path
) -> None:
    cid = "camp-cli-rec-04"
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    common = ["--config", str(default_config_path), "--campaign", cid, "--registry-db", str(reg_db), "--study-db", str(study_db)]

    assert _run_cli(["init", *common]).returncode == 0
    assert _run_cli(["step", *common]).returncode == 0

    # Inject unresolved RESERVED execution attempt simulating crash
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    req = build_synthetic_experiment_request(
        campaign_id=cid,
        run_id="run-auto-session-001",
        experiment_id="exp-cli-crashed",
        attempt=1,
        model_type="logistic_regression",
    )
    reg.reserve_execution(req)

    # Stepping must return exit code 2 (blocked pending reconciliation)
    p_step = _run_cli(["step", *common])
    assert p_step.returncode == 2

    # Reconcile without --confirm-inactive is blocked with exit code 2 (ReconciliationRequiredError)
    assert _run_cli(["reconcile", *common]).returncode == 2

    # Reconcile with --confirm-inactive succeeds cleanly
    p_rec = _run_cli(["reconcile", *common, "--confirm-inactive"])
    assert p_rec.returncode == 0
    assert json.loads(p_rec.stdout)["safe_to_continue"] is True

    # Integrity incident returns exit code 3
    reg.record_integrity_incident(cid, reason="Simulated tampering incident")
    p_int = _run_cli(["status", *common])
    assert p_int.returncode == 3

    # Production config mode fails closed with exit code 1
    prod_cfg_path = tmp_path / "prod_config.yaml"
    cfg_data = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    cfg_data["project"]["execution_mode"] = "production"
    prod_cfg_path.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")
    p_prod = _run_cli(["init", "--config", str(prod_cfg_path), "--campaign", "camp-prod-fail", "--registry-db", str(tmp_path / "r2.sqlite3"), "--study-db", str(tmp_path / "s2.sqlite3")])
    assert p_prod.returncode == 1
