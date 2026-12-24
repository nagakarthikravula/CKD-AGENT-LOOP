"""Phase 6 ExperimentPlanner tests."""

from __future__ import annotations

import pytest

from agent.controller import AgentController
from agent.errors import BudgetExhaustedError, RetryNotEligibleError
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner, make_baseline_experiment_id, make_optuna_experiment_id
from agent.planner_models import ExperimentProposal, ProposalReasonCode, ProposalSource
from agent.registry import CampaignRegistry
from agent.registry_models import ExperimentCategory
from agent.signatures import compute_experiment_signature
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.constants import CV_FOLDS, RANDOM_SEED, SCHEMA_VERSION


def _setup_planner(tmp_path, cfg, cid="camp-plan-01"):
    db = tmp_path / "planner.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    planner = ExperimentPlanner(cfg, reg)
    return db, reg, planner


def test_planner_baseline_and_optimized_proposals_immutable_policy(tmp_path, valid_agent_config):
    _, reg, planner = _setup_planner(tmp_path, valid_agent_config)

    b_prop, b_req = planner.plan_dummy_baseline(campaign_id="camp-plan-01", run_id="run-01")
    assert b_prop.experiment_id == make_baseline_experiment_id()
    assert b_prop.model_type == "dummy_prior"
    assert b_prop.category == ExperimentCategory.BASELINE
    assert b_prop.optuna_trial_number is None
    assert b_prop.reason_code == ProposalReasonCode.INITIAL_DUMMY_BASELINE
    assert b_req.schema_version == SCHEMA_VERSION
    assert b_req.random_seed == RANDOM_SEED
    assert b_req.cv_folds == CV_FOLDS
    assert b_req.dataset_fingerprint == SYNTHETIC_DATASET_SHA256
    assert b_req.split_manifest_id == SYNTHETIC_SPLIT_MANIFEST_SHA256

    opt_prop, opt_req = planner.plan_optimized_proposal(
        campaign_id="camp-plan-01",
        run_id="run-01",
        model_type="logistic_regression",
        hyperparameters={"C": 0.5, "penalty": "l1", "class_weight": "balanced"},
        optuna_trial_number=0,
        proposal_source=ProposalSource.STARTUP_COVERAGE,
    )
    assert opt_prop.experiment_id == make_optuna_experiment_id("logistic_regression", 0)
    assert opt_prop.experiment_id == opt_prop.experiment_id.lower()
    assert opt_prop.optuna_trial_number == 0
    assert opt_req.optuna_trial_number == 0
    assert opt_prop.experiment_signature == compute_experiment_signature(
        opt_req,
        training_protocol_version=valid_agent_config.dataset_and_evaluation.training_protocol_version,
    )


def test_planner_rejects_dummy_in_optuna_and_tampered_proposal_signature(tmp_path, valid_agent_config):
    _, _, planner = _setup_planner(tmp_path, valid_agent_config)

    with pytest.raises(ValueError):
        planner.plan_optimized_proposal(
            campaign_id="camp-plan-01",
            run_id="run-01",
            model_type="dummy_prior",
            hyperparameters={"strategy": "prior"},
            optuna_trial_number=0,
        )

    prop, _ = planner.plan_optimized_proposal(
        campaign_id="camp-plan-01",
        run_id="run-01",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
        optuna_trial_number=1,
    )
    tampered = ExperimentProposal.model_construct(
        **{**prop.model_dump(), "experiment_signature": "0" * 64}
    )
    with pytest.raises(ValueError, match="mismatch"):
        planner.build_request_from_proposal(tampered)


def test_planner_retry_preserves_identity_trial_and_signature(tmp_path, valid_agent_config):
    _, reg, planner = _setup_planner(tmp_path, valid_agent_config)
    _, req = planner.plan_optimized_proposal(
        campaign_id="camp-plan-01",
        run_id="run-01",
        model_type="random_forest",
        hyperparameters={
            "n_estimators": 150,
            "max_depth": 8,
            "min_samples_split": 4,
            "min_samples_leaf": 2,
            "max_features": "sqrt",
            "class_weight": None,
        },
        optuna_trial_number=1,
        proposal_source=ProposalSource.STARTUP_COVERAGE,
    )
    pctrl = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.TRANSIENT_TRAINING_FAILURE), MockJudge()),
    )
    pctrl.execute(req, skip_mock_judge=True)

    retry_prop, retry_req = planner.plan_authorized_retry(
        campaign_id="camp-plan-01",
        run_id="run-01",
        experiment_id=req.experiment_id,
        optuna_trial_number=1,
    )
    assert retry_prop.attempt == 2
    assert retry_prop.experiment_id == req.experiment_id
    assert retry_prop.optuna_trial_number == 1
    assert retry_prop.experiment_signature == compute_experiment_signature(req)
    assert retry_req.hyperparameters == req.hyperparameters
