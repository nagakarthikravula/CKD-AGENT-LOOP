"""Shared fixtures for Phase 3-4 Agent foundation tests."""

from __future__ import annotations

from pathlib import Path
import pytest

from agent.config import AgentConfig, load_agent_config
from agent.mock_contracts import MockScenario
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"


@pytest.fixture
def default_config_path() -> Path:
    return DEFAULT_CONFIG_PATH


@pytest.fixture
def valid_agent_config() -> AgentConfig:
    return load_agent_config(DEFAULT_CONFIG_PATH)


@pytest.fixture
def make_request():
    def _factory(
        model_type: str = "logistic_regression",
        attempt: int = 1,
        experiment_id: str | None = None,
        hyperparameters: dict | None = None,
    ):
        exp_id = experiment_id or f"exp-test-{model_type.replace('_', '-')}"
        return build_synthetic_experiment_request(
            campaign_id="camp-agent-test-001",
            run_id="run-agent-test-001",
            experiment_id=exp_id,
            attempt=attempt,
            model_type=model_type,
            hyperparameters=hyperparameters,
        )

    return _factory


@pytest.fixture
def mock_trainer() -> MockTrainer:
    return MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)


@pytest.fixture
def mock_judge() -> MockJudge:
    return MockJudge(scenario=MockScenario.PASS)
