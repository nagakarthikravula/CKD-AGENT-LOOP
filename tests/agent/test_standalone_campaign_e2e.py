"""F04 end-to-end standalone synthetic campaign verification through AutonomousCampaignController
with automatic PostCommitLifecycleObserver + LocalSyntheticMLflowAdapter tracking and audit export.
"""

from __future__ import annotations

from pathlib import Path

from agent.mock_contracts import SyntheticRuntimeFacts
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetPolicy
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tracking.lifecycle_audit import PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig


def test_f04_standalone_campaign_tracking_disabled(tmp_path: Path, valid_agent_config) -> None:
    cfg = valid_agent_config
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "registry_disabled.db"))
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=tmp_path / "optuna_disabled.db",
        campaign_id="camp-f04-disabled",
        run_id="run-disabled-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=None,
    )
    try:
        result = ctrl.run_campaign(max_steps=40)
        assert result.campaign_id == "camp-f04-disabled"
        assert result.steps_executed >= 2
        assert result.final_lifecycle_state.value == "OPTIMIZATION_CLOSED"
        assert result.closure_record is not None
    finally:
        ctrl.close()


def test_f04_standalone_campaign_tracking_enabled_with_durable_audit(tmp_path: Path, valid_agent_config) -> None:
    ml_cfg = SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_f04.db",
        artifact_root=tmp_path / "ml_artifacts",
        experiment_namespace="ckd-agent-synthetic-f04-e2e",
    )
    backend = LocalSyntheticMLflowBackend(ml_cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    audit_db = tmp_path / "lifecycle_audit_f04.db"
    observer = PostCommitLifecycleObserver(
        adapter,
        tracking_destination="local-sqlite-f04-e2e",
        store_path=audit_db,
    )

    cfg = valid_agent_config
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "registry_enabled.db"))
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=tmp_path / "optuna_enabled.db",
        campaign_id="camp-f04-enabled",
        run_id="run-enabled-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=observer,
    )
    try:
        result = ctrl.run_campaign(max_steps=40)
        assert result.campaign_id == "camp-f04-enabled"
        assert result.steps_executed >= 2
        assert result.final_lifecycle_state.value == "OPTIMIZATION_CLOSED"
        assert result.closure_record is not None
        audit = observer.export_audit_summary()
        assert len(audit) >= 2
        assert all(e["campaign_id"] == "camp-f04-enabled" for e in audit)
        # Verify exact single campaign parent run
        runs = backend.client.search_runs([backend.backend_experiment_id])
        camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
        assert len(camp_runs) == 1
        # Verify durable persistence across observer restart
        restarted = PostCommitLifecycleObserver(
            adapter,
            tracking_destination="local-sqlite-f04-e2e",
            store_path=audit_db,
        )
        assert len(restarted.export_audit_summary()) == len(audit)
    finally:
        ctrl.close()
