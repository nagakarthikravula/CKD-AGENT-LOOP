"""Executable Phase 5 persistent SQLite Agent demonstration CLI (mock-only).

Supported subcommands:
    init      Initialize a persistent campaign and open an execution session.
    execute   Reserve, run, and persist a single synthetic candidate execution.
    status    Inspect campaign budget snapshot and conservative recovery assessment.
    history   Inspect persisted logical experiments, attempts, duplicates, and events.
    reconcile Explicitly abandon/reconcile an unresolved execution reservation.

Exit codes:
    0: Command succeeded (including clean policy/duplicate/trainer-failure domain outcomes).
    1: Technical failure (missing DB/config, unsupported production mode, corrupted DB,
       failed reconciliation preconditions, or persistence write error).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from agent.config import load_agent_config
from agent.controller import AgentController
from agent.errors import AgentError, sanitize_exception_message
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.persistent_controller import PersistentAgentController
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry

_SCENARIOS = {
    "pass": (MockScenario.PASS, MockScenario.PASS),
    "fail": (MockScenario.FAIL, MockScenario.FAIL),
    "inconclusive": (MockScenario.INCONCLUSIVE, MockScenario.INCONCLUSIVE),
    "trainer_failure": (MockScenario.TRAINER_FAILURE, MockScenario.PASS),
    "transient_training_failure": (MockScenario.TRANSIENT_TRAINING_FAILURE, MockScenario.PASS),
    "undefined_auroc": (MockScenario.UNDEFINED_AUROC, MockScenario.PASS),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 5 persistent SQLite mock Agent demonstration CLI."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize persistent campaign.")
    p_init.add_argument("--config", required=True)
    p_init.add_argument("--db", required=True)
    p_init.add_argument("--campaign", required=True)
    p_init.add_argument("--run-id", default="run-session-001")

    p_exec = sub.add_parser("execute", help="Execute a single synthetic candidate persistently.")
    p_exec.add_argument("--config", required=True)
    p_exec.add_argument("--db", required=True)
    p_exec.add_argument("--campaign", required=True)
    p_exec.add_argument("--experiment", required=True)
    p_exec.add_argument(
        "--model",
        default="logistic_regression",
        choices=("dummy_prior", "logistic_regression", "random_forest", "xgboost"),
    )
    p_exec.add_argument("--attempt", type=int, default=1)
    p_exec.add_argument("--run-id", default="run-session-001")
    p_exec.add_argument("--scenario", default="pass", choices=tuple(_SCENARIOS))
    p_exec.add_argument("--hyperparameters-json", default=None)

    p_status = sub.add_parser("status", help="Inspect campaign budget and recovery state.")
    p_status.add_argument("--db", required=True)
    p_status.add_argument("--campaign", required=True)
    p_status.add_argument("--run-id", default=None)

    p_hist = sub.add_parser("history", help="Inspect persisted experiments, attempts, duplicates, events.")
    p_hist.add_argument("--db", required=True)
    p_hist.add_argument("--campaign", required=True)

    p_rec = sub.add_parser("reconcile", help="Explicitly reconcile an unresolved reservation.")
    p_rec.add_argument("--db", required=True)
    p_rec.add_argument("--campaign", required=True)
    p_rec.add_argument("--reservation", required=True)
    p_rec.add_argument("--reason", required=True)
    p_rec.add_argument("--confirm-inactive", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        registry = CampaignRegistry(SqliteCampaignRegistry(Path(args.db)))

        if args.command == "init":
            cfg = load_agent_config(Path(args.config))
            camp, sess = registry.initialize_campaign(
                cfg,
                campaign_id=args.campaign,
                run_id=args.run_id,
                dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
                split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
            )
            print(
                json.dumps(
                    {
                        "command": "init",
                        "execution_mode": "mock",
                        "synthetic": True,
                        "campaign_id": camp.campaign_id,
                        "run_id": sess.run_id,
                        "campaign_state": camp.campaign_state.value,
                        "config_sha256": camp.config_sha256,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "execute":
            cfg = load_agent_config(Path(args.config))
            camp, sess, recovery = registry.open_campaign_session(
                cfg,
                campaign_id=args.campaign,
                run_id=args.run_id,
                dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
                split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
            )
            hp: dict[str, Any] | None = None
            if args.hyperparameters_json is not None:
                parsed = json.loads(args.hyperparameters_json)
                if type(parsed) is not dict:
                    raise ValueError("--hyperparameters-json must decode to a JSON object")
                hp = parsed

            t_scen, j_scen = _SCENARIOS[args.scenario]
            ctrl = AgentController(
                cfg,
                MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=t_scen),
                MockJudge(scenario=j_scen),
                runtime_facts=SyntheticRuntimeFacts(
                    trusted_n_jobs=cfg.resource_policy.runtime_n_jobs
                ),
            )
            pctrl = PersistentAgentController(cfg, registry, ctrl)
            req = build_synthetic_experiment_request(
                campaign_id=camp.campaign_id,
                run_id=sess.run_id,
                experiment_id=args.experiment,
                attempt=args.attempt,
                model_type=args.model,
                hyperparameters=hp,
            )
            out = pctrl.execute(req)
            print(
                json.dumps(
                    {
                        "command": "execute",
                        "execution_mode": out.execution_mode,
                        "synthetic": out.synthetic,
                        "campaign_id": out.campaign_id,
                        "experiment_id": out.experiment_id,
                        "attempt": out.attempt,
                        "run_id": out.run_id,
                        "reservation_id": out.reservation_id,
                        "execution_status": (
                            out.execution_status.value
                            if hasattr(out.execution_status, "value")
                            else out.execution_status
                        ),
                        "trainer_status": out.trainer_status.value if out.trainer_status else None,
                        "mock_judge_verdict": (
                            out.mock_judge_verdict.value if out.mock_judge_verdict else None
                        ),
                        "objective_value": out.objective_value,
                        "trainer_invocation_count": out.trainer_invocation_count,
                        "judge_invocation_count": out.judge_invocation_count,
                        "reconciliation_required": out.reconciliation_required,
                        "production_approved": out.production_approved,
                        "final_evaluation_performed": out.final_evaluation_performed,
                        "budget_snapshot": (
                            out.budget_snapshot.model_dump(mode="json")
                            if out.budget_snapshot is not None
                            else None
                        ),
                        "recovery_precheck_safe": recovery.safe_to_execute_new_work,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 1 if out.execution_status == "PERSISTENCE_FAILED" else 0

        if args.command == "status":
            camp = registry.get_campaign(args.campaign)
            snap = registry.get_budget_snapshot(args.campaign)
            rec = registry.assess_recovery(args.campaign, current_run_id=args.run_id)
            print(
                json.dumps(
                    {
                        "command": "status",
                        "campaign": camp.model_dump(mode="json"),
                        "budget_snapshot": snap.model_dump(mode="json"),
                        "recovery_assessment": rec.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "history":
            exps = registry.list_logical_experiments(args.campaign)
            atts = registry.list_execution_attempts(args.campaign)
            dups = registry.list_duplicate_proposals(args.campaign)
            evts = registry.list_events(args.campaign)
            print(
                json.dumps(
                    {
                        "command": "history",
                        "logical_experiments": [e.model_dump(mode="json") for e in exps],
                        "execution_attempts": [a.model_dump(mode="json") for a in atts],
                        "duplicate_proposals": [d.model_dump(mode="json") for d in dups],
                        "event_count": len(evts),
                        "events": [ev.model_dump(mode="json") for ev in evts],
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "reconcile":
            updated = registry.reconcile_unresolved_attempt(
                args.campaign,
                args.reservation,
                reason=args.reason,
                confirm_prior_executor_inactive=args.confirm_inactive,
            )
            snap = registry.get_budget_snapshot(args.campaign)
            print(
                json.dumps(
                    {
                        "command": "reconcile",
                        "attempt": updated.model_dump(mode="json"),
                        "budget_snapshot": snap.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

    except AgentError as exc:
        print(
            json.dumps(
                {
                    "technical_failure": True,
                    "error_code": exc.error_code,
                    "message": sanitize_exception_message(exc, context_label="Persistent CLI"),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 1
    except Exception as exc:
        print(
            json.dumps(
                {
                    "technical_failure": True,
                    "error_code": "UNEXPECTED_CLI_FAILURE",
                    "message": sanitize_exception_message(exc, context_label="Persistent CLI"),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
