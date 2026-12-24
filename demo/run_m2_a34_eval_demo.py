"""M2-A34 Evaluation-Ready Synthetic End-to-End Demonstration (REAL Agent Lifecycle).

Strictly mock/synthetic only — ZERO genuine training, ZERO patient data, ZERO real Judge evaluation.
Demonstrates:
  1. Trusted synthetic workspace root validation + fresh unique campaign/session/namespace creation.
  2. Atomic single-process exclusive lock (fail-closed, zero automatic takeover).
  3. Real AutonomousCampaignController optimization loop + SQLite-backed synthetic MLflow tracking
     with fixed execution_attempts SQL (1 campaign parent + linked attempt child runs, 0 errors).
  4. Real DevelopmentHandoverPackage -> SelectionService (plan -> synthetic feedback -> evidence
     closure -> champion selection -> immutable durable freeze -> verify_freeze).
  5. Real MockIndependentOperator authorization -> FinalApprovalService -> MockFinalEvaluator (PASS)
     -> MockPublicFinalEvaluationResult + idempotent replay (evaluator.invocation_count == 1).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

WS = Path.home() / "Projects" / "M2_A34_Parallel_Integration_Preparation"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "composed_working_copy"))

from agent.config import load_agent_config
from agent.final_approval.models import FinalEvaluatorScenario
from agent.final_approval.service import FinalApprovalService
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetPolicy
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tracking.lifecycle_audit import PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from synthetic_fixtures.synthetic_isolation import (
    SyntheticExecutionLock,
    create_fresh_synthetic_campaign_workspace,
    validate_synthetic_tracking_uri,
)


def run_eval_demo(approved_root: Path, *, max_steps: int = 40) -> dict:
    ctx = create_fresh_synthetic_campaign_workspace(approved_root, prefix="m2-a34-eval")
    with SyntheticExecutionLock(ctx.workspace, owner_id=ctx.owner_id, approved_root=ctx.approved_root):
        cfg = load_agent_config(WS / "composed_working_copy" / "configs" / "agent_config.yaml")
        ml_cfg = SyntheticMLflowConfig(
            enabled=True,
            workspace_root=ctx.workspace,
            tracking_db_path=ctx.workspace / "mlflow_synth.db",
            artifact_root=ctx.workspace / "ml_artifacts",
            experiment_namespace=ctx.experiment_namespace,
        )
        validate_synthetic_tracking_uri(ml_cfg.tracking_uri, workspace=ctx.workspace)

        backend = LocalSyntheticMLflowBackend(ml_cfg)
        adapter = LocalSyntheticMLflowAdapter(backend)
        audit_db = ctx.workspace / "lifecycle_audit.db"
        observer = PostCommitLifecycleObserver(
            adapter,
            tracking_destination=ml_cfg.tracking_uri,
            store_path=audit_db,
        )
        reg = CampaignRegistry(SqliteCampaignRegistry(ctx.workspace / "campaign_registry.db"))
        facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
        trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)

        ctrl = AutonomousCampaignController(
            config=cfg,
            campaign_registry=reg,
            trainer=trainer,
            judge=None,
            provenance_provider=trainer,
            runtime_facts=facts,
            optuna_storage_path=ctx.workspace / "optuna_study.db",
            campaign_id=ctx.campaign_id,
            run_id=ctx.run_id,
            policy=BudgetPolicy.from_agent_config(cfg),
            lifecycle_observer=observer,
        )
        try:
            # 1. Real autonomous optimization loop -> permanent closure
            run_res = ctrl.run_campaign(max_steps=max_steps)
            if run_res.closure_record is None:
                ctrl.request_permanent_stop(reason="Bounded synthetic demo closure")
            handover = ctrl.build_development_handover()

            # 2. Verify MLflow parent-child run correspondence (WP01/WP03)
            runs = backend.client.search_runs([backend.backend_experiment_id])
            camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
            att_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "ATTEMPT"]
            parent_id = camp_runs[0].info.run_id if len(camp_runs) == 1 else None
            all_linked = bool(parent_id) and all(
                r.data.tags.get("mlflow.parentRunId") == parent_id for r in att_runs
            )

            # 3. Real Phase 10 selection & immutable durable freeze (WP05)
            sel_svc = SelectionService(
                config=cfg,
                campaign_registry=reg,
                trial_registry=ctrl.trial_registry,
                study_manager=ctrl.study_manager,
            )
            snap = sel_svc.build_selection_snapshot(handover)
            plan, _ = sel_svc.create_evaluation_plan(handover)
            sel_judge = MockSelectionJudge()
            for idx, cand in enumerate(snap.optimized_candidates):
                scenario = "eligible_pass" if idx == 0 else "fail"
                fb = sel_judge.evaluate_candidate(
                    snapshot=snap,
                    candidate=cand,
                    scenario=scenario,
                    eval_suffix=f"eval-{idx:03d}",
                )
                sel_svc.ingest_synthetic_feedback(handover, fb)
            ev_set = sel_svc.close_synthetic_evidence_set(handover)
            sel_dec = sel_svc.select_champion(handover)
            freeze1, created1 = sel_svc.freeze_champion(handover)
            freeze2, created2 = sel_svc.freeze_champion(handover)
            verified_freeze = sel_svc.verify_freeze(freeze1)

            # 4. Real Phase 11 mock operator auth + synthetic final evaluation + idempotent replay (WP05)
            final_svc = FinalApprovalService(config=cfg, campaign_registry=reg)
            operator = MockIndependentOperator(
                config=cfg,
                campaign_registry=reg,
                operator_id="mock-operator-eval-demo",
            )
            auth, _ = operator.issue_authorization(campaign_id=ctx.campaign_id, handover=handover)
            evaluator = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
            pub1, app_ref1, dec1, created_eval1 = final_svc.execute_reserved_evaluation(
                ctx.campaign_id,
                evaluator=evaluator,
            )
            pub2, app_ref2, dec2, created_eval2 = final_svc.execute_reserved_evaluation(
                ctx.campaign_id,
                evaluator=evaluator,
            )

            return {
                "classification": "SYNTHETIC_MOCK_DEMONSTRATION_NOT_CLINICAL_OR_PRODUCTION",
                "synthetic_only": True,
                "executed_at_utc": datetime.now(timezone.utc).isoformat(),
                "workspace": str(ctx.workspace),
                "campaign_id": ctx.campaign_id,
                "run_id": ctx.run_id,
                "experiment_namespace": ctx.experiment_namespace,
                "tracking_uri_validated": True,
                "steps_executed": run_res.steps_executed,
                "final_lifecycle_state": run_res.final_lifecycle_state.value,
                "closure_recorded": run_res.closure_record is not None,
                "observation_error_count": len(ctrl.observation_errors),
                "campaign_parent_run_count": len(camp_runs),
                "attempt_child_run_count": len(att_runs),
                "all_children_linked_to_parent": all_linked,
                "audit_entry_count": len(observer.export_audit_summary()),
                "handover_package_id": handover.package_id,
                "plan_id": plan.plan_id,
                "evidence_set_closed": ev_set.is_closed,
                "selection_outcome": sel_dec.selection_outcome.value,
                "selected_experiment_id": sel_dec.selected_experiment_id,
                "freeze_id": verified_freeze.freeze_id,
                "freeze_created_first_call": created1,
                "freeze_reused_second_call": (not created2) and (freeze1 == freeze2),
                "freeze_synthetic_flag": verified_freeze.synthetic,
                "freeze_production_approved": verified_freeze.production_approved,
                "mock_authorization_id": auth.authorization_id,
                "mock_final_outcome": pub1.terminal_outcome.value,
                "mock_approved_ref_present": app_ref1 is not None,
                "mock_evaluator_invocation_count": evaluator.invocation_count,
                "first_call_created_eval": created_eval1,
                "second_call_replayed": (not created_eval2),
                "repeated_public_result_identical": (pub1 == pub2),
            }
        finally:
            ctrl.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Run M2-A34 evaluation-ready synthetic Agent lifecycle demo.")
    ap.add_argument("--approved-root", type=Path, required=True, help="Empty trusted synthetic root directory.")
    ap.add_argument("--max-steps", type=int, default=40)
    args = ap.parse_args()
    out = run_eval_demo(args.approved_root, max_steps=args.max_steps)
    print(json.dumps(out, indent=2))
    ok = (
        out["final_lifecycle_state"] == "OPTIMIZATION_CLOSED"
        and out["observation_error_count"] == 0
        and out["campaign_parent_run_count"] == 1
        and out["all_children_linked_to_parent"] is True
        and out["freeze_reused_second_call"] is True
        and out["mock_final_outcome"] == "MOCK_FINAL_APPROVED"
        and out["mock_evaluator_invocation_count"] == 1
        and out["second_call_replayed"] is True
        and out["repeated_public_result_identical"] is True
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
