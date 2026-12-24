"""Executable Phase 11 synthetic independent final approval CLI (mock-only).

Subcommands:
    inspect-frozen       Verify and inspect immutable Phase 10 FrozenChampionRecord (read-only).
    issue-authorization  Explicit separate operator action issuing MockFinalAuthorization.
    revoke-authorization Explicit operator revocation strictly prior to allowance reservation.
    reserve              Agent action atomically reserving one-time holdout allowance via authorization.
    evaluate             Execute reserved operation via isolated MockFinalEvaluator boundary.
    public-result        Retrieve verified public terminal result (zero private metrics).
    status               Inspect Phase 11 Agent-safe lifecycle status summary.
    reconcile            Conservatively reconcile interrupted operation without reevaluation/refund.
    export-evidence      Export Agent-permitted terminal evidence JSON.
    demo                 Run complete synthetic closure -> freeze -> auth -> reserve -> eval -> approval demo.

Exit codes:
    0: Success
    1: Configuration, validation, or fail-closed production mode error
    2: Authorization, reservation, or operational precondition conflict
    3: Integrity incident, digest tampering, or projection mismatch
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
from typing import Sequence

from agent.config import AgentConfig, ensure_execution_mode_supported, load_agent_config
from agent.errors import (
    AgentError,
    FinalApprovalError,
    FinalAuthorizationError,
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalReservationError,
    IntegrityIncidentError,
    ProductionModeUnsupportedError,
    ReconciliationRequiredError,
    sanitize_exception_message,
)
from agent.final_approval.models import (
    FinalEvaluatorScenario,
    SYNTHETIC_FINAL_POLICY_VERSION,
    SYNTHETIC_FINAL_PROTOCOL_VERSION,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
)
from agent.final_approval.service import FinalApprovalService
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.registry import CampaignRegistry
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry

DEFAULT_REGISTRY_DB = Path("artifacts/agent_state/campaigns.sqlite3")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 11 synthetic independent final approval CLI (mock-only)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in (
        "inspect-frozen",
        "register-holdout",
        "issue-authorization",
        "revoke-authorization",
        "confirm-inactivity",
        "reserve",
        "evaluate",
        "public-result",
        "status",
        "reconcile",
        "export-evidence",
    ):
        p = sub.add_parser(cmd_name)
        p.add_argument("--config", required=True)
        if cmd_name == "register-holdout":
            p.add_argument("--campaign", default="operator-global")
        else:
            p.add_argument("--campaign", required=True)
        p.add_argument("--registry-db", default=str(DEFAULT_REGISTRY_DB))
        if cmd_name == "register-holdout":
            p.add_argument("--operator-id", default="mock-operator-m3-001")
            p.add_argument("--canonical-holdout-id", required=True)
            p.add_argument("--lineage", default=None)
            p.add_argument("--alias", action="append", default=[])
        if cmd_name == "issue-authorization":
            p.add_argument("--operator-id", default="mock-operator-m3-001")
            p.add_argument("--holdout-id", default=SYNTHETIC_HOLDOUT_ID_DEFAULT)
            p.add_argument("--protocol-version", default=SYNTHETIC_FINAL_PROTOCOL_VERSION)
            p.add_argument("--policy-version", default=SYNTHETIC_FINAL_POLICY_VERSION)
        if cmd_name == "revoke-authorization":
            p.add_argument("--operator-id", default="mock-operator-m3-001")
            p.add_argument("--authorization-id", required=True)
            p.add_argument("--reason", required=True)
        if cmd_name == "confirm-inactivity":
            p.add_argument("--operator-id", default="mock-operator-m3-001")
            p.add_argument("--operation-id", default=None)
            p.add_argument("--reason", required=True)
            p.add_argument("--verified-worker-inactive", action="store_true", default=False)
        if cmd_name == "reserve":
            p.add_argument("--authorization-id", default=None)
            p.add_argument("--operation-id", default=None)
        if cmd_name == "evaluate":
            p.add_argument("--authorization-id", default=None)
            p.add_argument(
                "--scenario",
                choices=[s.value for s in FinalEvaluatorScenario],
                default=FinalEvaluatorScenario.PASS.value,
            )
        if cmd_name == "export-evidence":
            p.add_argument("--output", default=None)

    p_demo = sub.add_parser("demo")
    p_demo.add_argument("--config", default="configs/agent_config.yaml")
    p_demo.add_argument("--campaign", default="cmp-phase11-demo-001")
    p_demo.add_argument("--max-steps", type=int, default=5)
    p_demo.add_argument("--holdout-id", default=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    p_demo.add_argument(
        "--scenario",
        choices=[s.value for s in FinalEvaluatorScenario],
        default=FinalEvaluatorScenario.PASS.value,
    )
    p_demo.add_argument("--work-dir", default=None)

    return parser


def _open_campaign_env(
    *,
    config_path: str,
    registry_db: str,
) -> tuple[AgentConfig, CampaignRegistry, FinalApprovalService]:
    cfg = load_agent_config(config_path)
    ensure_execution_mode_supported(cfg)
    backend = SqliteCampaignRegistry(Path(registry_db))
    reg = CampaignRegistry(backend)
    reg.initialize_storage()
    svc = FinalApprovalService(config=cfg, campaign_registry=reg)
    return cfg, reg, svc


def _run_demo(args: argparse.Namespace) -> int:
    cfg = load_agent_config(args.config)
    ensure_execution_mode_supported(cfg)

    tmp_ctx = tempfile.TemporaryDirectory() if args.work_dir is None else None
    try:
        work_root = Path(tmp_ctx.name) if tmp_ctx is not None else Path(args.work_dir)
        work_root.mkdir(parents=True, exist_ok=True)
        reg_db = work_root / "campaigns.sqlite3"
        study_db = work_root / "optuna_studies.sqlite3"

        reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
        trainer = MockTrainer(
            trusted_n_jobs=cfg.resource_policy.runtime_n_jobs,
            scenario=MockScenario.PASS,
        )
        ctrl = AutonomousCampaignController(
            config=cfg,
            campaign_registry=reg,
            trainer=trainer,
            judge=None,
            provenance_provider=trainer,
            runtime_facts=facts,
            optuna_storage_path=study_db,
            campaign_id=args.campaign,
            run_id="run-p11-demo-001",
        )
        try:
            ctrl.initialize_campaign()
            ctrl.run_campaign(max_steps=args.max_steps)
            ctrl.request_permanent_stop(reason="Phase 11 synthetic demo closure")
            handover = ctrl.build_development_handover()
            sel_svc = SelectionService(
                config=cfg,
                campaign_registry=reg,
                trial_registry=ctrl.trial_registry,
                study_manager=ctrl.study_manager,
            )
            sel_snap = sel_svc.build_selection_snapshot(handover)
            sel_svc.create_evaluation_plan(handover)
            sel_judge = MockSelectionJudge()
            for idx, cand in enumerate(sel_snap.optimized_candidates):
                fb = sel_judge.evaluate_candidate(
                    snapshot=sel_snap,
                    candidate=cand,
                    scenario="eligible_pass" if cand.model_type == "logistic_regression" else "fail",
                    eval_suffix=f"p11demo-{idx:03d}",
                )
                sel_svc.ingest_synthetic_feedback(handover, fb)
            sel_svc.close_synthetic_evidence_set(handover)
            sel_svc.select_champion(handover)
            freeze_rec, _ = sel_svc.freeze_champion(handover)
        finally:
            ctrl.close()

        snap_before = reg.get_budget_snapshot(args.campaign)
        svc = FinalApprovalService(config=cfg, campaign_registry=reg)
        operator = MockIndependentOperator(
            config=cfg,
            campaign_registry=reg,
            operator_id="mock-operator-m3-001",
        )
        auth, auth_created = operator.issue_authorization(
            campaign_id=args.campaign,
            handover=handover,
            synthetic_holdout_id=args.holdout_id,
        )
        op, res_created = svc.reserve_final_evaluation(
            args.campaign,
            authorization_id=auth.authorization_id,
        )
        evaluator = MockFinalEvaluator(scenario=FinalEvaluatorScenario(args.scenario))
        pub, app_ref, dec, executed = svc.execute_reserved_evaluation(
            args.campaign,
            evaluator=evaluator,
            authorization_id=auth.authorization_id,
        )
        # Replay must return persisted outcome without invoking evaluator again
        pub_replay, app_replay, dec_replay, executed_replay = svc.execute_reserved_evaluation(
            args.campaign,
            evaluator=evaluator,
            authorization_id=auth.authorization_id,
        )
        snap_after = reg.get_budget_snapshot(args.campaign)
        camp_after = reg.get_campaign(args.campaign)

        out = {
            "campaign_id": args.campaign,
            "execution_mode": "mock",
            "synthetic": True,
            "production_approved": pub.production_approved,
            "clinical_approved": pub.clinical_approved,
            "final_evaluation_authorized": pub.final_evaluation_authorized,
            "final_evaluation_performed": pub.final_evaluation_performed,
            "synthetic_final_authorized": pub.synthetic_final_authorized,
            "synthetic_final_execution_completed": pub.synthetic_final_execution_completed,
            "optimization_closed": camp_after.optimization_closed,
            "freeze_id": freeze_rec.freeze_id,
            "authorization_id": auth.authorization_id,
            "authorization_created": auth_created,
            "evaluation_op_id": op.evaluation_op_id,
            "reservation_created": res_created,
            "execution_status": pub.execution_status.value,
            "verdict": pub.verdict.value if pub.verdict else None,
            "terminal_outcome": pub.terminal_outcome.value,
            "terminal_state": dec.terminal_state.value,
            "public_result_id": pub.public_result_id,
            "approval_id": app_ref.approval_id if app_ref else None,
            "executed_first_call": executed,
            "executed_replay_call": executed_replay,
            "replay_matches": (pub_replay == pub and dec_replay == dec and app_replay == app_ref),
            "evaluator_invocation_count": evaluator.invocation_count,
            "training_reservations_before_phase11": snap_before.total_reservations_used,
            "training_reservations_after_phase11": snap_after.total_reservations_used,
            "additional_trainer_invocations": (
                snap_after.total_reservations_used - snap_before.total_reservations_used
            ),
        }
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "demo":
            return _run_demo(args)

        cfg, reg, svc = _open_campaign_env(
            config_path=args.config,
            registry_db=args.registry_db,
        )

        if args.command == "inspect-frozen":
            freeze = svc.verify_frozen_campaign(args.campaign)
            print(freeze.model_dump_json(indent=2))
            return 0

        if args.command == "register-holdout":
            operator = MockIndependentOperator(
                config=cfg,
                campaign_registry=reg,
                operator_id=args.operator_id,
            )
            spec, created = operator.register_synthetic_holdout(
                canonical_holdout_id=args.canonical_holdout_id,
                synthetic_dataset_lineage=args.lineage,
                aliases=tuple(args.alias),
            )
            print(
                json.dumps(
                    {
                        "created": created,
                        "holdout_spec": spec.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "confirm-inactivity":
            operator = MockIndependentOperator(
                config=cfg,
                campaign_registry=reg,
                operator_id=args.operator_id,
            )
            claim = operator.confirm_execution_inactivity(
                campaign_id=args.campaign,
                evaluation_op_id=args.operation_id,
                reason=args.reason,
                verified_worker_inactive=args.verified_worker_inactive,
            )
            print(claim.model_dump_json(indent=2))
            return 0

        if args.command == "issue-authorization":
            operator = MockIndependentOperator(
                config=cfg,
                campaign_registry=reg,
                operator_id=args.operator_id,
            )
            auth, created = operator.issue_authorization(
                campaign_id=args.campaign,
                synthetic_holdout_id=args.holdout_id,
                synthetic_final_protocol_version=args.protocol_version,
                synthetic_final_policy_version=args.policy_version,
            )
            print(
                json.dumps(
                    {
                        "created": created,
                        "authorization": auth.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "revoke-authorization":
            operator = MockIndependentOperator(
                config=cfg,
                campaign_registry=reg,
                operator_id=args.operator_id,
            )
            revoked = operator.revoke_authorization(
                campaign_id=args.campaign,
                authorization_id=args.authorization_id,
                reason=args.reason,
            )
            print(revoked.model_dump_json(indent=2))
            return 0

        if args.command == "reserve":
            op, created = svc.reserve_final_evaluation(
                args.campaign,
                authorization_id=args.authorization_id,
                evaluation_op_id=args.operation_id,
            )
            print(
                json.dumps(
                    {"created": created, "operation": op.model_dump(mode="json")},
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "evaluate":
            evaluator = MockFinalEvaluator(scenario=FinalEvaluatorScenario(args.scenario))
            pub, app, dec, executed = svc.execute_reserved_evaluation(
                args.campaign,
                evaluator=evaluator,
                authorization_id=args.authorization_id,
            )
            print(
                json.dumps(
                    {
                        "executed": executed,
                        "evaluator_invocation_count": evaluator.invocation_count,
                        "public_result": pub.model_dump(mode="json"),
                        "approved_reference": app.model_dump(mode="json") if app else None,
                        "terminal_decision": dec.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "public-result":
            pub = svc.get_public_result(args.campaign)
            print(json.dumps({"public_result": pub.model_dump(mode="json") if pub else None}, indent=2, sort_keys=True))
            return 0

        if args.command == "status":
            status = svc.inspect_status(args.campaign)
            print(status.model_dump_json(indent=2))
            return 0

        if args.command == "reconcile":
            rep = svc.reconcile(args.campaign)
            print(rep.model_dump_json(indent=2))
            return 0

        if args.command == "export-evidence":
            ev = svc.export_permitted_terminal_evidence(args.campaign)
            payload = json.dumps(ev, indent=2, sort_keys=True)
            if args.output is not None:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(payload + "\n", encoding="utf-8")
            print(payload)
            return 0

        raise AgentError(f"Unsupported command {args.command!r}")
    except ProductionModeUnsupportedError as exc:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "error_type": type(exc).__name__,
                    "message": sanitize_exception_message(exc, context_label="MockFinalApprovalCLI"),
                }
            ),
            file=sys.stderr,
        )
        return 1
    except IntegrityIncidentError as exc:
        print(
            json.dumps(
                {
                    "status": "INTEGRITY_BLOCKED",
                    "error_type": type(exc).__name__,
                    "message": sanitize_exception_message(exc, context_label="MockFinalApprovalCLI"),
                }
            ),
            file=sys.stderr,
        )
        return 3
    except (FinalApprovalError, FinalAuthorizationError, FinalReservationError, ReconciliationRequiredError) as exc:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "error_type": type(exc).__name__,
                    "message": sanitize_exception_message(exc, context_label="MockFinalApprovalCLI"),
                }
            ),
            file=sys.stderr,
        )
        return 2
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "error_type": type(exc).__name__,
                    "message": sanitize_exception_message(exc, context_label="MockFinalApprovalCLI"),
                }
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
