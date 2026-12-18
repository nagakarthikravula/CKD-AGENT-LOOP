"""Phase 6 AgentInternalTools tests."""

from __future__ import annotations

import pytest

from agent.controller import AgentController
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256, SYNTHETIC_SPLIT_MANIFEST_SHA256
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.planner_models import ProposalSource
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tools import AgentInternalTools


def test_internal_tools_operations_and_safety_boundaries(tmp_path, valid_agent_config):
    db = tmp_path / "tools.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-tools-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    planner = ExperimentPlanner(valid_agent_config, reg)
    pctrl = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), judge=MockJudge()),
    )
    tools = AgentInternalTools(
        config=valid_agent_config,
        registry=reg,
        planner=planner,
        persistent_controller=pctrl,
    )

    assert not hasattr(tools, "execute_sql")
    assert not hasattr(tools, "read_file")

    space = tools.get_active_search_space()
    assert space["baseline_model"] == "dummy_prior"

    status = tools.get_campaign_status("camp-tools-01", run_id="run-01")
    assert status["campaign"]["campaign_id"] == "camp-tools-01"
    assert tools.inspect_recovery_state("camp-tools-01", current_run_id="run-01").safe_to_execute_new_work is True

    prop, _ = planner.plan_optimized_proposal(
        campaign_id="camp-tools-01",
        run_id="run-01",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
        optuna_trial_number=0,
        proposal_source=ProposalSource.STARTUP_COVERAGE,
    )
    req = tools.build_experiment_request(prop)
    val_prop = tools.validate_experiment_proposal(prop)
    val_req = tools.validate_experiment_proposal(req)
    assert val_prop["experiment_signature"] == val_req["experiment_signature"]
    assert tools.compute_experiment_signature(req) == prop.experiment_signature

    res = tools.execute_reserved_candidate(req)
    assert res.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"
    snap = tools.get_budget_snapshot("camp-tools-01")
    assert snap.optimized_used == 1
    hist = tools.get_experiment_history("camp-tools-01")
    assert len(hist["logical_experiments"]) == 1
    assert len(hist["execution_attempts"]) == 1
