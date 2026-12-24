"""WP08 focused integration tests for the M2-A34 overlay on composed V6 baseline.

Verifies:
1. WP01 fix: real execution_attempts + logical_experiments SQL actually emits attempt child MLflow runs
   linked via mlflow.parentRunId to the exact single campaign parent run (ZERO silent SQL failures!).
2. WP02 fix: SyntheticExecutionLock rejects competing lock acquisition and path escape.
3. WP07 doubles: SyntheticTrainerDouble & SyntheticJudgeDouble invocation accounting & idempotent public retrieval.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

WS = Path.home() / "Projects" / "M2_A34_Parallel_Integration_Preparation"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "composed_working_copy"))

from agent.config import load_agent_config
from agent.mock_contracts import SyntheticRuntimeFacts
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.models import AutonomousLifecycleState
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetPolicy
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tracking.lifecycle_audit import PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from synthetic_adapters.synthetic_doubles import SyntheticJudgeDouble, SyntheticTrainerDouble
from synthetic_fixtures.synthetic_isolation import SyntheticExecutionLock, SyntheticIsolationError


def test_wp01_attempt_child_runs_emitted_with_parent_link_and_zero_errors(tmp_path: Path) -> None:
    cfg = load_agent_config(WS / "composed_working_copy" / "configs" / "agent_config.yaml")
    ml_cfg = SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_a34.db",
        artifact_root=tmp_path / "ml_artifacts_a34",
        experiment_namespace="ckd-agent-synthetic-m2-a34",
    )
    backend = LocalSyntheticMLflowBackend(ml_cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    audit_db = tmp_path / "lifecycle_audit_a34.db"
    observer = PostCommitLifecycleObserver(
        adapter,
        tracking_destination="local-sqlite-m2-a34",
        store_path=audit_db,
    )
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "reg_a34.db"))
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=tmp_path / "optuna_a34.db",
        campaign_id="camp-a34-wp01",
        run_id="run-a34-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=observer,
    )
    try:
        res = ctrl.run_campaign(max_steps=40)
        assert res.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        assert res.closure_record is not None
        # ZERO silent SQL / observation errors!
        assert ctrl.observation_errors == [], f"Unexpected observation errors: {ctrl.observation_errors}"

        runs = backend.client.search_runs([backend.backend_experiment_id])
        camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
        att_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "ATTEMPT"]
        assert len(camp_runs) == 1
        assert len(att_runs) >= 1, "Expected REAL attempt child MLflow runs from fixed execution_attempts SQL!"
        parent_id = camp_runs[0].info.run_id
        for ar in att_runs:
            assert ar.data.tags.get("mlflow.parentRunId") == parent_id
            assert ar.data.tags.get("ckd.campaign_id") == "camp-a34-wp01"
    finally:
        ctrl.close()


def test_wp02_exclusive_synthetic_lock_and_escape_rejection(tmp_path: Path) -> None:
    approved = tmp_path / "approved_synthetic"
    approved.mkdir()
    ws_dir = approved / "run1"

    with pytest.raises(SyntheticIsolationError):
        SyntheticExecutionLock(tmp_path / "outside", owner_id="o1", approved_root=approved)

    lock1 = SyntheticExecutionLock(ws_dir, owner_id="owner-1", approved_root=approved)
    lock2 = SyntheticExecutionLock(ws_dir, owner_id="owner-2", approved_root=approved)
    with lock1:
        with pytest.raises(SyntheticIsolationError):
            lock2.acquire()
    # Released cleanly, second owner can now acquire
    with lock2:
        assert lock2.lock_path.exists()
    assert not lock2.lock_path.exists()


def test_wp07_synthetic_trainer_and_judge_doubles() -> None:
    trainer = SyntheticTrainerDouble(base_auroc=0.81, fail_on_calls={2})
    r1 = trainer.execute_synthetic(campaign_id="c1", experiment_id="e1", attempt=1, model_type="logistic_regression")
    r2 = trainer.execute_synthetic(campaign_id="c1", experiment_id="e2", attempt=1, model_type="logistic_regression")
    assert r1["execution_status"] == "SUCCESS"
    assert r2["execution_status"] == "FAILED"
    assert trainer.call_count == 2

    judge = SyntheticJudgeDouble(mode="APPROVE")
    ack = judge.evaluate_validation_ack(campaign_id="c1", candidate_id="e1")
    assert ack["verdict"] == "APPROVE"
    p1 = judge.get_public_final_result(campaign_id="c1", frozen_id="frz-1")
    p2 = judge.get_public_final_result(campaign_id="c1", frozen_id="frz-1")
    assert p1 == p2 and p1["evaluation_count"] == 1
