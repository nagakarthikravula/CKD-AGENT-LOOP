"""Executable standalone synthetic CKD Agent Loop demonstration (mock-only).

Truthful exit codes derived strictly from the final committed lifecycle state:
  0  TERMINAL_COMPLETED      (OPTIMIZATION_CLOSED or DEVELOPMENT_EVIDENCE_READY)
  2  BOUNDED_INCOMPLETE / PAUSED_INCOMPLETE
  3  RECONCILIATION_REQUIRED
  4  FAILED_INVARIANT        (BLOCKED_INTEGRITY or FAILED_INIT)

Usage:
    python -B run_standalone_demo.py --workspace <dir> [--tracking-enabled | --tracking-disabled] [--max-steps 40]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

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


def classify_outcome(state: AutonomousLifecycleState) -> tuple[str, int]:
    if state in (
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
    ):
        return "TERMINAL_COMPLETED", 0
    if state == AutonomousLifecycleState.PAUSED:
        return "PAUSED_INCOMPLETE", 2
    if state == AutonomousLifecycleState.RECONCILIATION_REQUIRED:
        return "RECONCILIATION_REQUIRED", 3
    if state in (
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
        AutonomousLifecycleState.FAILED_INIT,
    ):
        return "FAILED_INVARIANT", 4
    return "BOUNDED_INCOMPLETE", 2


def run_demo(*, workspace: Path, tracking_enabled: bool, max_steps: int = 40) -> tuple[dict, int]:
    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    cfg_path = Path(__file__).resolve().parent / "configs" / "agent_config.yaml"
    cfg = load_agent_config(cfg_path)
    reg = CampaignRegistry(SqliteCampaignRegistry(workspace / "campaign_registry.db"))

    observer = None
    audit_db = workspace / "lifecycle_audit.db"
    backend = None
    if tracking_enabled:
        ml_cfg = SyntheticMLflowConfig(
            enabled=True,
            workspace_root=workspace,
            tracking_db_path=workspace / "mlflow_synth.db",
            artifact_root=workspace / "ml_artifacts",
            experiment_namespace="ckd-agent-synthetic-standalone-v5",
        )
        backend = LocalSyntheticMLflowBackend(ml_cfg)
        adapter = LocalSyntheticMLflowAdapter(backend)
        observer = PostCommitLifecycleObserver(
            adapter,
            tracking_destination="local-sqlite-standalone-v5",
            store_path=audit_db,
        )

    campaign_id = "camp-standalone-v5-on" if tracking_enabled else "camp-standalone-v5-off"
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=MockTrainer(),
        judge=MockJudge(),
        runtime_facts=SyntheticRuntimeFacts(),
        optuna_storage_path=workspace / "optuna_study.db",
        campaign_id=campaign_id,
        run_id="run-v5-01",
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=observer,
    )
    try:
        result = ctrl.run_campaign(max_steps=max_steps)
        audit = observer.export_audit_summary() if observer is not None else []
        classification, exit_code = classify_outcome(result.final_lifecycle_state)
        camp_parent_count = 0
        if backend is not None:
            runs = backend.client.search_runs([backend.backend_experiment_id])
            camp_parent_count = sum(1 for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN")
        summary = {
            "campaign_id": result.campaign_id,
            "run_id": result.run_id,
            "tracking_enabled": tracking_enabled,
            "steps_executed": result.steps_executed,
            "max_steps": max_steps,
            "final_lifecycle_state": result.final_lifecycle_state.value,
            "completion_classification": classification,
            "exit_code": exit_code,
            "terminated_reason": result.terminated_reason,
            "closure_recorded": result.closure_record is not None,
            "audit_entry_count": len(audit),
            "campaign_parent_run_count": camp_parent_count,
            "audit_db_path": str(audit_db) if tracking_enabled else None,
        }
        return summary, exit_code
    finally:
        ctrl.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run standalone synthetic CKD Agent Loop demo.")
    parser.add_argument("--workspace", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tracking-enabled", action="store_true", default=True)
    group.add_argument("--tracking-disabled", action="store_true", default=False)
    parser.add_argument("--max-steps", type=int, default=40)
    args = parser.parse_args()
    tracking_enabled = not args.tracking_disabled
    summary, exit_code = run_demo(
        workspace=args.workspace,
        tracking_enabled=tracking_enabled,
        max_steps=args.max_steps,
    )
    print(json.dumps(summary, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
