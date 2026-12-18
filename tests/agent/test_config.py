"""Stage D1: Typed Agent configuration and YAML safety tests."""

from __future__ import annotations

from pathlib import Path
import textwrap

from pydantic import ValidationError
import pytest
import yaml

import agent
import agent.config as cfg_mod
from agent.config import (
    AgentConfig,
    ExecutionMode,
    ensure_execution_mode_supported,
    load_agent_config,
)
from agent.errors import AgentConfigurationError, ProductionModeUnsupportedError
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer


def _write_yaml(tmp_path: Path, data: dict, name: str = "cfg.yaml") -> Path:
    p = tmp_path / name
    p.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return p


def _base_dict(default_config_path: Path) -> dict:
    return yaml.safe_load(default_config_path.read_text(encoding="utf-8"))


def test_valid_agent_config_loads_and_no_import_time_load(default_config_path):
    assert hasattr(agent, "load_agent_config")
    assert not hasattr(cfg_mod, "DEFAULT_LOADED_CONFIG")
    cfg = load_agent_config(default_config_path)
    assert isinstance(cfg, AgentConfig)
    assert cfg.project.execution_mode == ExecutionMode.MOCK
    assert cfg.dataset_and_evaluation.random_seed == 42
    assert cfg.dataset_and_evaluation.cv_folds == 5
    assert cfg.execution_budget.max_total_trainer_invocations == 15
    assert cfg.judge.final_evaluation_enabled is False

    # Config is frozen/immutable
    with pytest.raises(ValidationError):
        cfg.project.execution_mode = ExecutionMode.PRODUCTION  # type: ignore[misc]


def test_missing_and_invalid_yaml_rejected(tmp_path):
    with pytest.raises(AgentConfigurationError, match="does not exist"):
        load_agent_config(tmp_path / "missing.yaml")

    bad_syntax = tmp_path / "bad_syntax.yaml"
    bad_syntax.write_text("project:\n  project_id: [unclosed\n", encoding="utf-8")
    with pytest.raises(AgentConfigurationError, match="parse YAML"):
        load_agent_config(bad_syntax)

    scalar_root = tmp_path / "scalar.yaml"
    scalar_root.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(AgentConfigurationError, match="mapping"):
        load_agent_config(scalar_root)


def test_duplicate_yaml_keys_rejected(tmp_path, default_config_path):
    raw = default_config_path.read_text(encoding="utf-8")
    dup = raw.replace(
        '  project_id: "ckd-agent-loop"',
        '  project_id: "ckd-agent-loop"\n  project_id: "duplicate-id"',
    )
    dup_path = tmp_path / "dup.yaml"
    dup_path.write_text(dup, encoding="utf-8")
    with pytest.raises(AgentConfigurationError, match="Failed to parse YAML"):
        load_agent_config(dup_path)


def test_unknown_fields_and_invalid_section_values_rejected(tmp_path, default_config_path):
    # Unknown top-level key
    d = _base_dict(default_config_path)
    d["unexpected_section"] = {"x": 1}
    with pytest.raises(AgentConfigurationError):
        load_agent_config(_write_yaml(tmp_path, d, "extra_top.yaml"))

    # Unknown nested key
    d = _base_dict(default_config_path)
    d["optimization"]["extra_param"] = True
    with pytest.raises(AgentConfigurationError):
        load_agent_config(_write_yaml(tmp_path, d, "extra_nested.yaml"))

    # Invalid numeric type (bool masquerading as int / nan / unsupported protocol)
    mutations = [
        ("dataset_and_evaluation", "evaluation_protocol_version", "v1-sgkf5"),
        ("dataset_and_evaluation", "training_protocol_version", "v1-train"),
        ("dataset_and_evaluation", "random_seed", True),
        ("dataset_and_evaluation", "cv_folds", 3),
        ("dataset_and_evaluation", "decision_threshold", 0.6),
        ("optimization", "supported_optimization_models", ["logistic_regression", "dummy_prior"]),
        ("optimization", "sampler_seed", True),
        ("execution_budget", "max_attempts_per_logical_experiment", 3),
        ("execution_budget", "max_total_trainer_invocations", 99),
        ("execution_budget", "max_consecutive_failed_logical_experiments", 20),
        ("resource_policy", "provisional_per_training_duration_minutes", 120),
        ("project", "execution_mode", "hybrid"),
        ("judge", "final_evaluation_enabled", True),
        ("judge", "mode", "production"),
        ("tracking", "enabled", True),
    ]
    for idx, (sec, key, bad_val) in enumerate(mutations):
        bad = _base_dict(default_config_path)
        bad[sec][key] = bad_val
        with pytest.raises(AgentConfigurationError):
            load_agent_config(_write_yaml(tmp_path, bad, f"mut_{idx}.yaml"))


def test_production_mode_fails_closed(tmp_path, default_config_path):
    d = _base_dict(default_config_path)
    d["project"]["execution_mode"] = "production"
    cfg = load_agent_config(_write_yaml(tmp_path, d, "prod.yaml"))
    assert cfg.project.execution_mode == ExecutionMode.PRODUCTION

    with pytest.raises(ProductionModeUnsupportedError):
        ensure_execution_mode_supported(cfg)

    with pytest.raises(ProductionModeUnsupportedError):
        ensure_execution_mode_supported(
            cfg,
            trainer=MockTrainer(),
            judge=MockJudge(),
        )
