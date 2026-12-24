"""WP10 M2-A34 Reproducible Synthetic Demonstration (strictly mock-only)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

WS = Path.home() / "Projects" / "M2_A34_Parallel_Integration_Preparation"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "composed_working_copy"))

from agent.config import load_agent_config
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
from synthetic_adapters.synthetic_doubles import SyntheticJudgeDouble
from synthetic_fixtures.synthetic_isolation import SyntheticExecutionLock


def run_demo(workspace: Path) -> dict:
    workspace = workspace.resolve()
    approved_root = workspace.parent
    with SyntheticExecutionLock(workspace, owner_id="m2-a34-demo", approved_root=approved_root):
        cfg = load_agent_config(WS / "composed_working_copy" / "configs" / "agent_config.yaml")
        ml_cfg = SyntheticMLflowConfig(
            enabled=True,
            workspace_root=workspace,
            tracking_db_path=workspace / "mlflow_synth.db",
            artifact_root=workspace / "ml_artifacts",
            experiment_namespace="ckd-agent-synthetic-m2-a34-demo",
        )
        backend = LocalSyntheticMLflowBackend(ml_cfg)
        adapter = LocalSyntheticMLflowAdapter(backend)
        audit_db = workspace / "lifecycle_audit.db"
        observer = PostCommitLifecycleObserver(adapter, tracking_destination="local-sqlite-m2-a34-demo", store_path=audit_db)
        reg = CampaignRegistry(SqliteCampaignRegistry(workspace / "campaign_registry.db"))
        ctrl = AutonomousCampaignController(
            config=cfg,
            campaign_registry=reg,
            trainer=MockTrainer(),
            judge=MockJudge(),
            runtime_facts=SyntheticRuntimeFacts(),
            optuna_storage_path=workspace / "optuna_study.db",
            campaign_id="camp-m2-a34-demo",
            run_id="run-m2-a34-01",
            policy=BudgetPolicy.from_agent_config(cfg),
            lifecycle_observer=observer,
        )
        try:
            res = ctrl.run_campaign(max_steps=40)
            runs = backend.client.search_runs([backend.backend_experiment_id])
            camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
            att_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "ATTEMPT"]
            judge_stub = SyntheticJudgeDouble(mode="APPROVE")
            pub = judge_stub.get_public_final_result(campaign_id=res.campaign_id, frozen_id="synth-frozen-01")
            return {
                "synthetic_only": True,
                "campaign_id": res.campaign_id,
                "steps_executed": res.steps_executed,
                "final_lifecycle_state": res.final_lifecycle_state.value,
                "terminated_reason": res.terminated_reason,
                "closure_recorded": res.closure_record is not None,
                "observation_error_count": len(ctrl.observation_errors),
                "campaign_parent_run_count": len(camp_runs),
                "attempt_child_run_count": len(att_runs),
                "audit_entry_count": len(observer.export_audit_summary()),
                "mock_public_result": pub,
            }
        finally:
            ctrl.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, required=True)
    args = ap.parse_args()
    out = run_demo(args.workspace)
    print(json.dumps(out, indent=2))
    raise SystemExit(0 if out["final_lifecycle_state"] == "OPTIMIZATION_CLOSED" and out["observation_error_count"] == 0 else 1)
