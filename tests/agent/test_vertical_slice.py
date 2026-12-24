"""Stage D6: End-to-end mock vertical slice and CLI subprocess integration tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent.controller import AgentController
from agent.mock_contracts import (
    ExecutionOutcomeStatus,
    MockJudgeVerdict,
    MockScenario,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "model_type",
    ["dummy_prior", "logistic_regression", "random_forest", "xgboost"],
)
@pytest.mark.parametrize(
    "scenario,expected_exec_status,expected_verdict",
    [
        (
            MockScenario.PASS,
            ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED,
            MockJudgeVerdict.PASS,
        ),
        (
            MockScenario.FAIL,
            ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED,
            MockJudgeVerdict.FAIL,
        ),
        (
            MockScenario.INCONCLUSIVE,
            ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED,
            MockJudgeVerdict.INCONCLUSIVE,
        ),
        (
            MockScenario.TRAINER_FAILURE,
            ExecutionOutcomeStatus.TRAINER_FAILED,
            None,
        ),
    ],
)
def test_vertical_slice_matrix(
    valid_agent_config,
    model_type,
    scenario,
    expected_exec_status,
    expected_verdict,
):
    trainer_scen = scenario if scenario == MockScenario.TRAINER_FAILURE else (
        MockScenario.FAIL if scenario == MockScenario.FAIL else MockScenario.PASS
    )
    judge_scen = MockScenario.PASS if scenario == MockScenario.TRAINER_FAILURE else scenario

    ctrl = AgentController(
        config=valid_agent_config,
        trainer=MockTrainer(trusted_n_jobs=2, scenario=trainer_scen),
        judge=MockJudge(scenario=judge_scen),
    )
    req = build_synthetic_experiment_request(model_type=model_type)
    outcome = ctrl.run_single_candidate(req)

    assert outcome.execution_status == expected_exec_status
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == (0 if expected_verdict is None else 1)
    assert outcome.production_approved is False
    assert outcome.final_evaluation_performed is False
    if expected_verdict is not None:
        assert outcome.mock_judge_feedback is not None
        assert outcome.mock_judge_feedback.verdict == expected_verdict


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-m", "scripts.run_mock_agent", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "model,scenario,expected_verdict",
    [
        ("logistic_regression", "pass", "PASS"),
        ("random_forest", "fail", "FAIL"),
        ("xgboost", "inconclusive", "INCONCLUSIVE"),
        ("dummy_prior", "pass", "PASS"),
        ("logistic_regression", "trainer_failure", None),
    ],
)
def test_cli_demonstrations_and_determinism(model, scenario, expected_verdict):
    r1 = _run_cli("--config", "configs/agent_config.yaml", "--model", model, "--scenario", scenario)
    r2 = _run_cli("--config", "configs/agent_config.yaml", "--model", model, "--scenario", scenario)
    assert r1.returncode == 0, r1.stderr
    assert r2.returncode == 0, r2.stderr
    data1 = json.loads(r1.stdout)
    data2 = json.loads(r2.stdout)
    assert data1 == data2
    assert data1["synthetic"] is True
    assert data1["execution_mode"] == "mock"
    assert data1["production_approved"] is False
    assert data1["final_evaluation_performed"] is False
    assert data1["mock_verdict"] == expected_verdict
    assert data1["trainer_invocation_count"] == 1
    assert data1["judge_invocation_count"] == (0 if expected_verdict is None else 1)


def test_cli_production_mode_exits_nonzero(tmp_path):
    raw_cfg = (REPO_ROOT / "configs" / "agent_config.yaml").read_text(encoding="utf-8")
    prod_cfg = tmp_path / "prod.yaml"
    prod_cfg.write_text(raw_cfg.replace('execution_mode: "mock"', 'execution_mode: "production"'), encoding="utf-8")

    res = _run_cli("--config", str(prod_cfg))
    assert res.returncode == 1
    payload = json.loads(res.stdout)
    assert payload["technical_failure"] is True
    assert payload["error_code"] == "UNSUPPORTED_PRODUCTION_MODE"
    assert payload["production_approved"] is False
