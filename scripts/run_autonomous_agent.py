"""Executable Phase 8-9 bounded autonomous campaign orchestration CLI (mock-only).

Subcommands:
    init                        Initialize campaign, session, and persistent Optuna study.
    run                         Run bounded autonomous campaign loop up to --max-steps.
    step                        Run a single bounded autonomous step.
    status                      Inspect durable campaign summary, budget, and lifecycle state.
    history                     Inspect logical experiments, attempts, feedback decisions, and closure.
    pause                       Pause an active campaign safely between steps.
    resume                      Resume a paused campaign cleanly.
    stop                        Permanently stop optimization and persist closure record.
    reconcile                   Perform explicit operator-approved recovery and cross-DB sync.
    export-development-evidence Export verified DevelopmentHandoverPackage JSON after closure.

Exit codes:
    0: Success
    1: Configuration, validation, or operational error (including fail-closed production mode)
    2: Blocked waiting for operator action (paused, reconciliation required, or active lease contention)
    3: Integrity incident, clock anomaly, or unauthorized empirical feedback block
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from agent.config import ensure_execution_mode_supported, load_agent_config
from agent.errors import (
    AgentError,
    CampaignConfigurationMismatchError,
    CampaignPausedError,
    ClockAnomalyError,
    ControllerOwnershipError,
    IntegrityIncidentError,
    ProductionModeUnsupportedError,
    ReconciliationRequiredError,
    sanitize_exception_message,
)
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.lifecycle import load_closure_record
from agent.orchestration.models import AutonomousLifecycleState
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry

DEFAULT_REGISTRY_DB = Path("artifacts/agent_state/campaigns.sqlite3")
DEFAULT_STUDY_DB = Path("artifacts/agent_state/optuna_studies.sqlite3")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 8-9 bounded autonomous campaign orchestration CLI (mock-only)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    commands = (
        "init",
        "run",
        "step",
        "status",
        "history",
        "pause",
        "resume",
        "stop",
        "reconcile",
        "export-development-evidence",
    )
    for cmd_name in commands:
        p = sub.add_parser(cmd_name)
        p.add_argument("--config", required=True)
        p.add_argument("--campaign", required=True)
        p.add_argument("--registry-db", default=str(DEFAULT_REGISTRY_DB))
        p.add_argument("--study-db", default=str(DEFAULT_STUDY_DB))
        p.add_argument("--run-id", default="run-auto-session-001")
        if cmd_name in ("init", "step", "run"):
            p.add_argument(
                "--scenario",
                default="pass",
                choices=(
                    "pass",
                    "fail",
                    "inconclusive",
                    "trainer_failure",
                    "transient_training_failure",
                    "undefined_auroc",
                    "invalid_identity",
                    "unexpected_exception",
                ),
            )
        if cmd_name == "run":
            p.add_argument("--max-steps", type=int, default=30)
            p.add_argument("--max-no-progress-streak", type=int, default=5)
        if cmd_name in ("pause", "stop"):
            p.add_argument("--reason", default=f"Operator {cmd_name} requested via CLI")
        if cmd_name == "reconcile":
            p.add_argument(
                "--reason",
                default="Confirmed inactive prior worker during CLI reconciliation",
            )
            p.add_argument("--confirm-inactive", action="store_true")
        if cmd_name == "export-development-evidence":
            p.add_argument("--output", default=None)

    return parser


def _build_controller(
    *,
    config_path: str,
    registry_db: str,
    study_db: str,
    campaign_id: str,
    run_id: str,
    scenario: MockScenario = MockScenario.PASS,
) -> AutonomousCampaignController:
    cfg = load_agent_config(config_path)
    ensure_execution_mode_supported(cfg)
    backend = SqliteCampaignRegistry(Path(registry_db))
    camp_reg = CampaignRegistry(backend)
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    trainer = MockTrainer(
        trusted_n_jobs=cfg.resource_policy.runtime_n_jobs,
        scenario=scenario,
    )
    return AutonomousCampaignController(
        config=cfg,
        campaign_registry=camp_reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=Path(study_db),
        campaign_id=campaign_id,
        run_id=run_id,
    )


def _exit_code_for_lifecycle(state: AutonomousLifecycleState) -> int:
    if state == AutonomousLifecycleState.BLOCKED_INTEGRITY:
        return 3
    if state in (
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
    ):
        return 2
    if state == AutonomousLifecycleState.FAILED_INIT:
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    ctrl: AutonomousCampaignController | None = None
    try:
        scenario = MockScenario(getattr(args, "scenario", "pass"))
        ctrl = _build_controller(
            config_path=args.config,
            registry_db=args.registry_db,
            study_db=args.study_db,
            campaign_id=args.campaign,
            run_id=args.run_id,
            scenario=scenario,
        )

        if args.command == "init":
            summary = ctrl.initialize_campaign()
            print(summary.model_dump_json(indent=2))
            return _exit_code_for_lifecycle(summary.lifecycle_state)

        if args.command == "step":
            outcome = ctrl.run_step()
            print(outcome.model_dump_json(indent=2))
            return _exit_code_for_lifecycle(outcome.lifecycle_state)

        if args.command == "run":
            result = ctrl.run_campaign(
                max_steps=args.max_steps,
                max_no_progress_streak=args.max_no_progress_streak,
            )
            print(result.model_dump_json(indent=2))
            return _exit_code_for_lifecycle(result.final_lifecycle_state)

        if args.command == "status":
            summary = ctrl.inspect_campaign()
            print(summary.model_dump_json(indent=2))
            if summary.lifecycle_state == AutonomousLifecycleState.BLOCKED_INTEGRITY:
                return 3
            return 0

        if args.command == "history":
            summary = ctrl.inspect_campaign()
            exps = ctrl.campaign_registry.list_logical_experiments(args.campaign)
            atts = ctrl.campaign_registry.list_execution_attempts(args.campaign)
            decisions = ctrl.feedback_processor.list_decisions(args.campaign)
            closure = load_closure_record(ctrl.campaign_registry, args.campaign)
            payload = {
                "summary": summary.model_dump(mode="json"),
                "logical_experiments": [e.model_dump(mode="json") for e in exps],
                "execution_attempts": [a.model_dump(mode="json") for a in atts],
                "feedback_decisions": [d.model_dump(mode="json") for d in decisions],
                "closure_record": closure.model_dump(mode="json") if closure is not None else None,
            }
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 3 if summary.blocked_integrity else 0

        if args.command == "pause":
            summary = ctrl.request_pause(reason=args.reason)
            print(summary.model_dump_json(indent=2))
            return 0

        if args.command == "resume":
            summary = ctrl.resume_campaign(run_id=args.run_id)
            print(summary.model_dump_json(indent=2))
            return _exit_code_for_lifecycle(summary.lifecycle_state)

        if args.command == "stop":
            closure = ctrl.request_permanent_stop(reason=args.reason)
            print(closure.model_dump_json(indent=2))
            return 0

        if args.command == "reconcile":
            report = ctrl.reconcile_campaign(
                resolution_notes=args.reason,
                confirm_prior_executor_inactive=bool(args.confirm_inactive),
            )
            print(report.model_dump_json(indent=2))
            return 0 if report.safe_to_continue else 2

        if args.command == "export-development-evidence":
            from agent.orchestration.handover import verify_development_handover_integrity

            package = ctrl.build_development_handover()
            verify_development_handover_integrity(
                package,
                campaign_registry=ctrl.campaign_registry,
                trial_registry=ctrl.trial_registry,
                study_manager=ctrl.study_manager,
            )
            rendered = package.model_dump_json(indent=2)
            if args.output is not None:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(rendered + "\n", encoding="utf-8")
            print(rendered)
            return 0

        print(json.dumps({"error": f"Unknown command: {args.command}"}))
        return 1

    except (IntegrityIncidentError, ClockAnomalyError, CampaignConfigurationMismatchError) as exc:
        print(
            json.dumps({
                "status": "INTEGRITY_BLOCKED",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="AutonomousCLI"),
            }),
            file=sys.stderr,
        )
        return 3
    except (ControllerOwnershipError, CampaignPausedError, ReconciliationRequiredError) as exc:
        print(
            json.dumps({
                "status": "BLOCKED",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="AutonomousCLI"),
            }),
            file=sys.stderr,
        )
        return 2
    except (ProductionModeUnsupportedError, AgentError, ValueError, OSError) as exc:
        print(
            json.dumps({
                "status": "ERROR",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="AutonomousCLI"),
            }),
            file=sys.stderr,
        )
        return 1
    finally:
        if ctrl is not None:
            ctrl.close()


if __name__ == "__main__":
    raise SystemExit(main())
