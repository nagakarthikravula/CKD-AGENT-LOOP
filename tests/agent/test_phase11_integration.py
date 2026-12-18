"""Phase 11 end-to-end Scenarios A-J, budget preservation, and CLI integration tests (Sections 38-40)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from agent.config import ExecutionMode
from agent.errors import FinalAuthorizationError, ProductionModeUnsupportedError
from agent.final_approval.models import FinalApprovalOutcome, FinalEvaluatorScenario
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from tests.agent.phase11_helpers import make_frozen_campaign_env


@pytest.mark.parametrize(
    ("scenario", "exp_outcome", "exp_ref"),
    [
        (FinalEvaluatorScenario.PASS, FinalApprovalOutcome.MOCK_FINAL_APPROVED, True),
        (FinalEvaluatorScenario.FAIL, FinalApprovalOutcome.MOCK_FINAL_REJECTED, False),
        (FinalEvaluatorScenario.INCONCLUSIVE, FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE, False),
    ],
)
def test_scenarios_abc_outcomes_and_zero_training_budget_usage(
    tmp_path: Path, valid_agent_config, scenario: FinalEvaluatorScenario, exp_outcome: FinalApprovalOutcome, exp_ref: bool
) -> None:
    cid = f"camp-p11-int-{scenario.value}"
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id=cid)
    b_before = env["registry"].get_budget_snapshot(cid)
    env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"])
    evaluator = MockFinalEvaluator(scenario=scenario)
    pub, app_ref, _, _ = env["final_service"].execute_reserved_evaluation(cid, evaluator=evaluator)
    b_after = env["registry"].get_budget_snapshot(cid)

    assert pub.terminal_outcome == exp_outcome
    assert (app_ref is not None) is exp_ref
    assert evaluator.invocation_count == 1
    assert b_after.total_reservations_used == b_before.total_reservations_used
    assert env["registry"].get_campaign(cid).optimization_closed is True


def test_scenario_d_i_production_rejection_and_j_no_eligible_champion(
    tmp_path: Path, valid_agent_config, default_config_path: Path
) -> None:
    # Scenario D: Unauthorized evaluation -> 0 invocations
    env_d = make_frozen_campaign_env(tmp_path / "d", valid_agent_config, campaign_id="camp-p11-scend")
    ev_d = MockFinalEvaluator()
    with pytest.raises(FinalAuthorizationError):
        env_d["final_service"].execute_reserved_evaluation("camp-p11-scend", evaluator=ev_d)
    assert ev_d.invocation_count == 0

    # Scenario I: Production rejection (service constructor & CLI)
    raw = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    raw["project"]["execution_mode"] = "production"
    prod_cfg_path = tmp_path / "prod_agent_config.yaml"
    prod_cfg_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    from agent.config import load_agent_config

    prod_cfg = load_agent_config(prod_cfg_path)
    assert prod_cfg.project.execution_mode == ExecutionMode.PRODUCTION
    with pytest.raises(ProductionModeUnsupportedError):
        FinalApprovalService(config=prod_cfg, campaign_registry=env_d["registry"])

    repo_root = Path(__file__).resolve().parents[2]
    res_prod = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.run_mock_final_approval",
            "demo",
            "--config",
            str(prod_cfg_path),
        ],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_prod.returncode == 1
    assert "ProductionModeUnsupportedError" in res_prod.stderr

    # Scenario J: No eligible champion -> no freeze -> authorization & evaluation rejected
    env_j = make_frozen_campaign_env(
        tmp_path / "j", valid_agent_config, campaign_id="camp-p11-scenj", all_candidates_fail=True
    )
    with pytest.raises(FinalAuthorizationError):
        env_j["operator"].issue_authorization(campaign_id="camp-p11-scenj", handover=env_j["handover"])
    with pytest.raises(FinalAuthorizationError):
        env_j["final_service"].execute_reserved_evaluation("camp-p11-scenj", evaluator=MockFinalEvaluator())


def test_cli_subcommands_end_to_end_and_demo(tmp_path: Path, default_config_path: Path, valid_agent_config) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    env = make_frozen_campaign_env(tmp_path / "cli", valid_agent_config, campaign_id="camp-p11-cli")
    reg_db = str(env["reg_db"])
    cfg = str(default_config_path)

    def _run_cli(*cli_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-m", "scripts.run_mock_final_approval", *cli_args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )

    assert _run_cli("inspect-frozen", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db).returncode == 0

    r_auth = _run_cli("issue-authorization", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db)
    assert r_auth.returncode == 0, r_auth.stderr
    aid = json.loads(r_auth.stdout)["authorization"]["authorization_id"]

    # Revoke and re-issue cleanly via CLI
    assert _run_cli(
        "revoke-authorization", "--config", cfg, "--campaign", "camp-p11-cli",
        "--registry-db", reg_db, "--authorization-id", aid, "--reason", "CLI revocation check"
    ).returncode == 0
    r_auth2 = _run_cli("issue-authorization", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db)
    assert r_auth2.returncode == 0
    aid2 = json.loads(r_auth2.stdout)["authorization"]["authorization_id"]

    assert _run_cli("reserve", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db, "--authorization-id", aid2).returncode == 0
    assert _run_cli("evaluate", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db).returncode == 0
    # Interrupted / already completed reconcile check returns clean status
    assert _run_cli("reconcile", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db).returncode == 0

    r_pub = _run_cli("public-result", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db)
    assert r_pub.returncode == 0
    assert "synthetic_diagnostic_metrics" not in r_pub.stdout

    assert _run_cli("status", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db).returncode == 0
    out_file = tmp_path / "exported_terminal.json"
    r_exp = _run_cli("export-evidence", "--config", cfg, "--campaign", "camp-p11-cli", "--registry-db", reg_db, "--output", str(out_file))
    assert r_exp.returncode == 0 and out_file.is_file()

    # Standalone demo command
    r_demo = _run_cli("demo", "--config", cfg, "--max-steps", "4", "--work-dir", str(tmp_path / "demo_work"))
    assert r_demo.returncode == 0, r_demo.stderr
    demo_data = json.loads(r_demo.stdout)
    assert demo_data["terminal_outcome"] == "MOCK_FINAL_APPROVED"
    assert demo_data["evaluator_invocation_count"] == 1
    assert demo_data["additional_trainer_invocations"] == 0
    assert demo_data["replay_matches"] is True
