"""V3 complete standalone synthetic campaign verification."""

from __future__ import annotations

from pathlib import Path

from agent.mock_contracts import SyntheticRuntimeFacts
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.models import AutonomousLifecycleState
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetPolicy
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tracking.lifecycle_audit import ObservationDisposition, PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig


def test_v3_complete_campaign_tracking_disabled(tmp_path: Path, valid_agent_config) -> None:
    cfg = valid_agent_config
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "reg_off.db"))
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=tmp_path / "optuna_off.db",
        campaign_id="camp-v3-off",
        run_id="run-v3-off-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=None,
    )
    try:
        res = ctrl.run_campaign(max_steps=40)
        assert res.campaign_id == "camp-v3-off"
        assert res.steps_executed >= 2
        assert res.final_lifecycle_state in {
            AutonomousLifecycleState.OPTIMIZATION_CLOSED,
            AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
        }
        assert res.closure_record is not None
        assert res.terminated_reason
    finally:
        ctrl.close()


def test_v3_complete_campaign_tracking_enabled_with_audit_persistence(tmp_path: Path, valid_agent_config) -> None:
    ml_cfg = SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_v3.db",
        artifact_root=tmp_path / "ml_artifacts_v3",
        experiment_namespace="ckd-agent-synthetic-v3-e2e",
    )
    backend = LocalSyntheticMLflowBackend(ml_cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    audit_db = tmp_path / "lifecycle_audit_v3.db"
    observer = PostCommitLifecycleObserver(
        adapter,
        tracking_destination="local-sqlite-v3-e2e",
        store_path=audit_db,
    )

    cfg = valid_agent_config
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "reg_on.db"))
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=tmp_path / "optuna_on.db",
        campaign_id="camp-v3-on",
        run_id="run-v3-on-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=observer,
    )
    try:
        res = ctrl.run_campaign(max_steps=40)
        assert res.campaign_id == "camp-v3-on"
        assert res.steps_executed >= 2
        assert res.final_lifecycle_state in {
            AutonomousLifecycleState.OPTIMIZATION_CLOSED,
            AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
        }
        assert res.closure_record is not None
        assert res.terminated_reason

        # Verify durable audit correspondence across observer restart
        restarted = PostCommitLifecycleObserver(
            adapter,
            tracking_destination="local-sqlite-v3-e2e",
            store_path=audit_db,
        )
        audit = restarted.export_audit_summary()
        assert len(audit) >= 2
        assert all(e["campaign_id"] == "camp-v3-on" for e in audit)
        assert any(e["disposition"] == ObservationDisposition.APPLIED.value for e in audit)

        # Verify MLflow backend persisted campaign run
        runs = backend.client.search_runs([backend.backend_experiment_id])
        camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
        assert len(camp_runs) == 1
        assert camp_runs[0].data.tags.get("ckd.campaign_id") == "camp-v3-on"
    finally:
        ctrl.close()
