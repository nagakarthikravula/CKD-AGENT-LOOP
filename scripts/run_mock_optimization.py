"""Executable Phase 6–7 bounded synthetic Optuna optimization CLI (mock-only).

Supported subcommands:
    init       Initialize a persistent campaign, session, and bound Optuna study.
    step       Execute one bounded step (baseline, retry, or Optuna ask-and-tell).
    run        Execute up to --max-steps bounded optimization steps.
    status     Inspect campaign budget, study metadata, trial bindings, and recovery state.
    reconcile  Synchronize pending Optuna tells/safe orphans and optionally abandon an
               explicitly confirmed inactive reservation.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from agent.config import ensure_execution_mode_supported, load_agent_config
from agent.controller import AgentController
from agent.errors import AgentError, sanitize_exception_message
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.trainer import MockTrainer
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import reconcile_campaign_and_study
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry

DEFAULT_REGISTRY_DB = Path("artifacts/agent_state/campaigns.sqlite3")
DEFAULT_STUDY_DB = Path("artifacts/agent_state/optuna_studies.sqlite3")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 6-7 bounded synthetic Optuna optimization CLI (mock-only)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("init", "step", "run", "status", "reconcile"):
        p = sub.add_parser(cmd_name)
        p.add_argument("--config", required=True)
        p.add_argument("--campaign", required=True)
        p.add_argument("--registry-db", default=str(DEFAULT_REGISTRY_DB))
        p.add_argument("--study-db", default=str(DEFAULT_STUDY_DB))
        p.add_argument("--run-id", default="run-opt-session-001")
        if cmd_name == "run":
            p.add_argument("--max-steps", type=int, default=20)
        if cmd_name == "step":
            p.add_argument(
                "--scenario",
                default="pass",
                choices=("pass", "trainer_failure", "transient_training_failure", "undefined_auroc"),
            )
        if cmd_name == "reconcile":
            p.add_argument("--reservation", default=None)
            p.add_argument("--reason", default="Confirmed inactive prior worker during CLI reconciliation")
            p.add_argument("--confirm-inactive", action="store_true")

    return parser


def _build_components(
    *,
    config_path: str,
    registry_db: str,
    study_db: str,
    scenario: MockScenario = MockScenario.PASS,
):
    cfg = load_agent_config(config_path)
    ensure_execution_mode_supported(cfg)
    backend = SqliteCampaignRegistry(Path(registry_db))
    camp_reg = CampaignRegistry(backend)
    trial_reg = OptunaTrialRegistry(camp_reg)
    study_mgr = OptunaStudyManager(cfg, Path(study_db), trial_reg)
    facts = SyntheticRuntimeFacts()
    planner = ExperimentPlanner(cfg, camp_reg, runtime_facts=facts)
    trainer = MockTrainer(
        trusted_n_jobs=cfg.resource_policy.runtime_n_jobs,
        scenario=scenario,
    )
    ctrl = AgentController(cfg, trainer, judge=None, runtime_facts=facts)
    pctrl = PersistentAgentController(cfg, camp_reg, ctrl)
    return cfg, camp_reg, trial_reg, study_mgr, planner, pctrl


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    study_mgr = None
    try:
        scen_map = {
            "pass": MockScenario.PASS,
            "trainer_failure": MockScenario.TRAINER_FAILURE,
            "transient_training_failure": MockScenario.TRANSIENT_TRAINING_FAILURE,
            "undefined_auroc": MockScenario.UNDEFINED_AUROC,
        }
        scen = scen_map.get(getattr(args, "scenario", "pass"), MockScenario.PASS)
        cfg, camp_reg, trial_reg, study_mgr, planner, pctrl = _build_components(
            config_path=args.config,
            registry_db=args.registry_db,
            study_db=args.study_db,
            scenario=scen,
        )

        if args.command == "init":
            camp, sess = camp_reg.initialize_campaign(
                cfg,
                campaign_id=args.campaign,
                run_id=args.run_id,
                dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
                split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
            )
            study, study_rec = study_mgr.ensure_study_initialized(camp.campaign_id)
            out = {
                "command": "init",
                "execution_mode": "mock",
                "synthetic": True,
                "campaign_id": camp.campaign_id,
                "run_id": sess.run_id,
                "campaign_state": camp.campaign_state.value,
                "study_name": study_rec.study_name,
                "direction": study.direction.name,
                "sampler": "TPESampler",
                "sampler_seed": study_rec.sampler_seed,
                "startup_trials": study_rec.startup_trials,
                "startup_enqueued": study_rec.startup_enqueued,
                "search_space_digest": study_rec.search_space_digest,
            }
            print(json.dumps(out, indent=2, sort_keys=True))
            return 0

        # Ensure campaign session open cleanly on step/run/status/reconcile
        if args.command in ("step", "run"):
            camp_reg.open_campaign_session(
                cfg,
                campaign_id=args.campaign,
                run_id=args.run_id,
                dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
                split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
            )
            driver = MockOptimizationDriver(
                config=cfg,
                campaign_registry=camp_reg,
                trial_registry=trial_reg,
                study_manager=study_mgr,
                planner=planner,
                persistent_controller=pctrl,
                campaign_id=args.campaign,
                run_id=args.run_id,
            )
            if args.command == "step":
                res = driver.run_step()
                print(json.dumps({"command": "step", **res.model_dump(mode="json")}, indent=2, sort_keys=True))
                return 0
            summary = driver.run_bounded(max_steps=args.max_steps)
            print(json.dumps({"command": "run", **summary.model_dump(mode="json")}, indent=2, sort_keys=True))
            return 0

        if args.command == "status":
            camp_reg.backend.initialize()
            camp = camp_reg.get_campaign(args.campaign)
            snap = camp_reg.get_budget_snapshot(args.campaign)
            study_rec = trial_reg.get_study_record(args.campaign)
            bindings = trial_reg.list_trial_bindings(args.campaign)
            rec = camp_reg.assess_recovery(args.campaign, current_run_id=args.run_id)
            opt_trials = []
            if study_rec is not None:
                study, _ = study_mgr.load_existing_study(args.campaign)
                opt_trials = [
                    {
                        "number": t.number,
                        "state": t.state.name,
                        "value": t.value,
                        "params": t.params,
                        "user_attrs": t.user_attrs,
                    }
                    for t in study.get_trials(deepcopy=False)
                ]
            print(
                json.dumps(
                    {
                        "command": "status",
                        "campaign": camp.model_dump(mode="json"),
                        "budget_snapshot": snap.model_dump(mode="json"),
                        "study_record": study_rec.model_dump(mode="json") if study_rec else None,
                        "recovery_assessment": rec.model_dump(mode="json"),
                        "trial_bindings": [b.model_dump(mode="json") for b in bindings],
                        "optuna_trials": opt_trials,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "reconcile":
            camp_reg.backend.initialize()
            abandoned = None
            if args.reservation is not None:
                att = camp_reg.reconcile_unresolved_attempt(
                    args.campaign,
                    args.reservation,
                    reason=args.reason,
                    confirm_prior_executor_inactive=bool(args.confirm_inactive),
                )
                abandoned = att.model_dump(mode="json")
            report = reconcile_campaign_and_study(
                campaign_registry=camp_reg,
                trial_registry=trial_reg,
                study_manager=study_mgr,
                campaign_id=args.campaign,
                current_run_id=args.run_id,
            )
            print(
                json.dumps(
                    {
                        "command": "reconcile",
                        "abandoned_attempt": abandoned,
                        "reconciliation_report": report.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0 if report.safe_to_continue else 1

    except AgentError as exc:
        print(
            json.dumps(
                {
                    "error": exc.error_code,
                    "message": sanitize_exception_message(exc, context_label="CLI"),
                },
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(
            json.dumps(
                {
                    "error": type(exc).__name__,
                    "message": sanitize_exception_message(exc, context_label="CLI"),
                },
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    finally:
        if study_mgr is not None:
            study_mgr.close()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
