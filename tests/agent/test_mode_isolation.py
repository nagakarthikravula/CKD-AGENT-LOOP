"""Stage D5: Execution-mode isolation and mock safeguard tests."""

from __future__ import annotations

import yaml
import pytest

from agent.config import ExecutionMode, load_agent_config
from agent.controller import AgentController
from agent.errors import AgentConfigurationError, ProductionModeUnsupportedError
from agent.mock_contracts import MockScenario
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


def test_production_mode_cannot_fallback_to_mocks_and_fails_before_calls(
    tmp_path, default_config_path
):
    raw = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    raw["project"]["execution_mode"] = "production"
    prod_cfg_path = tmp_path / "prod_cfg.yaml"
    prod_cfg_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    prod_cfg = load_agent_config(prod_cfg_path)
    assert prod_cfg.project.execution_mode == ExecutionMode.PRODUCTION

    called = {"trainer": 0, "judge": 0}

    class _CountingTrainer:
        def train_candidate(self, req):
            called["trainer"] += 1
            return MockTrainer().train_candidate(req)

    class _CountingJudge:
        def evaluate_candidate(self, req):
            called["judge"] += 1
            return MockJudge().evaluate_candidate(req)

    with pytest.raises(ProductionModeUnsupportedError, match="without mock fallback"):
        AgentController(prod_cfg, _CountingTrainer(), _CountingJudge())
    assert called == {"trainer": 0, "judge": 0}

    # Even if AgentConfig were bypassed via model_copy, run_single_candidate also fails closed
    mock_cfg = load_agent_config(default_config_path)
    ctrl = AgentController(mock_cfg, _CountingTrainer(), _CountingJudge())
    ctrl.config = prod_cfg
    out = ctrl.run_single_candidate(build_synthetic_experiment_request())
    assert out.execution_status.value == "UNSUPPORTED_PRODUCTION_MODE"
    assert called == {"trainer": 0, "judge": 0}


def test_restricted_final_evaluation_cannot_be_enabled_in_config(tmp_path, default_config_path):
    raw = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    raw["judge"]["final_evaluation_enabled"] = True
    bad_path = tmp_path / "bad_eval.yaml"
    bad_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(AgentConfigurationError):
        load_agent_config(bad_path)


def test_no_production_ml_modules_imported_during_mock_execution():
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    code = (
        "import sys; "
        "from agent.config import load_agent_config; "
        "from agent.controller import AgentController; "
        "from agent.mocks.judge import MockJudge; "
        "from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request; "
        "cfg = load_agent_config('configs/agent_config.yaml'); "
        "out = AgentController(cfg, MockTrainer(), MockJudge()).run_single_candidate(build_synthetic_experiment_request()); "
        "assert out.execution_status.value == 'SYNTHETIC_EVALUATION_COMPLETED'; "
        "forbidden = [m for m in ('sklearn', 'xgboost', 'joblib', 'ml', 'mlflow', 'optuna') if m in sys.modules]; "
        "assert not forbidden, f'Unexpected modules imported: {forbidden}'"
    )
    r = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr

