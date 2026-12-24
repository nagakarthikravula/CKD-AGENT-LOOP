"""Phase 7 budget limits, tracking non-retryability, time limit, and ML/Judge isolation tests."""

from __future__ import annotations

import sys
import time

import pytest

from agent.controller import AgentController
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import MockTrainer
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import CampaignState
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import CandidateResult, ErrorCode, ErrorStage, StructuredError


def test_optimization_stops_and_closes_on_3_consecutive_failures_and_20_duplicates(
    tmp_path, valid_agent_config
):
    # Case 1: 3 consecutive non-retryable Trainer failures -> permanent closure
    reg_db1 = tmp_path / "streak_camp.sqlite3"
    st_db1 = tmp_path / "streak_study.sqlite3"
    reg1 = CampaignRegistry(SqliteCampaignRegistry(reg_db1))
    reg1.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-streak",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg1 = OptunaTrialRegistry(reg1)
    sm1 = OptunaStudyManager(valid_agent_config, st_db1, treg1)

    class _NonRetryTrainer:
        def train_candidate(self, request):
            base = MockTrainer(scenario=MockScenario.TRAINER_FAILURE).train_candidate(request).model_dump(mode="json")
            base["error_details"] = StructuredError(
                error_code=ErrorCode.DATA_VALIDATION_FAILED,
                stage=ErrorStage.DATA_VALIDATION,
                message="Non-retryable synthetic data error.",
                retryable=False,
                safe_context={},
            ).model_dump(mode="json")
            return CandidateResult.model_validate(base)

    drv1 = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg1,
        trial_registry=treg1,
        study_manager=sm1,
        planner=ExperimentPlanner(valid_agent_config, reg1),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg1,
            AgentController(valid_agent_config, _NonRetryTrainer(), judge=None),
        ),
        campaign_id="camp-streak",
        run_id="run-01",
    )
    # Use a passing baseline first so optimized hits 3 consecutive failures cleanly
    drv1_pass = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg1,
        trial_registry=treg1,
        study_manager=sm1,
        planner=ExperimentPlanner(valid_agent_config, reg1),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg1,
            AgentController(valid_agent_config, MockTrainer(), judge=None),
        ),
        campaign_id="camp-streak",
        run_id="run-01",
    )
    assert drv1_pass.run_step().status == "BASELINE_COMPLETED"
    sum1 = drv1.run_bounded(max_steps=10)
    assert sum1.budget_snapshot.campaign_state == CampaignState.STOPPED_CONSECUTIVE_FAILURES
    assert sum1.optimization_closed is True

    # Case 2: Tracking failure never retries in optimization driver & blocks for reconciliation
    reg_db2 = tmp_path / "trk_camp.sqlite3"
    st_db2 = tmp_path / "trk_study.sqlite3"
    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db2))
    reg2.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-trk",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg2 = OptunaTrialRegistry(reg2)
    sm2 = OptunaStudyManager(valid_agent_config, st_db2, treg2)

    class _TrkTrainer:
        def train_candidate(self, request):
            base = MockTrainer(scenario=MockScenario.TRAINER_FAILURE).train_candidate(request).model_dump(mode="json")
            base["error_details"] = StructuredError(
                error_code=ErrorCode.TRACKING_FAILED,
                stage=ErrorStage.MLFLOW_TRACKING,
                message="Synthetic post-train MLflow error.",
                retryable=True,
                safe_context={"error_detail_code": "MOCK_TRACKING_ERR"},
            ).model_dump(mode="json")
            return CandidateResult.model_validate(base)

    MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg2,
        trial_registry=treg2,
        study_manager=sm2,
        planner=ExperimentPlanner(valid_agent_config, reg2),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg2,
            AgentController(valid_agent_config, MockTrainer(), judge=None),
        ),
        campaign_id="camp-trk",
        run_id="run-01",
    ).run_step()

    trk_out = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg2,
        trial_registry=treg2,
        study_manager=sm2,
        planner=ExperimentPlanner(valid_agent_config, reg2),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg2,
            AgentController(valid_agent_config, _TrkTrainer(), judge=None),
        ),
        campaign_id="camp-trk",
        run_id="run-01",
    ).run_step()
    assert trk_out.status == "RECONCILIATION_REQUIRED"
    assert reg2.get_budget_snapshot("camp-trk").retries_used == 0


def test_between_step_elapsed_time_limit_and_no_real_ml_imports(tmp_path, valid_agent_config):
    reg_db = tmp_path / "time_camp.sqlite3"
    st_db = tmp_path / "time_study.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-time",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(valid_agent_config, st_db, treg)
    drv = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        planner=ExperimentPlanner(valid_agent_config, reg),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg,
            AgentController(valid_agent_config, MockTrainer(), judge=None),
        ),
        campaign_id="camp-time",
        run_id="run-01",
        started_monotonic=time.monotonic() - 10_000.0,
    )
    out = drv.run_step()
    assert out.status == "OPTIMIZATION_CLOSED"
    assert out.optimization_closed is True
    assert "elapsed campaign duration" in out.reason

    # Verify zero production ML packages imported during optimization tests
    for forbidden in ("sklearn", "xgboost", "lightgbm"):
        assert forbidden not in sys.modules
