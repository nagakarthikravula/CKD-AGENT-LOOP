"""Executable Phase 10 synthetic champion selection and immutable freeze CLI (mock-only).

Subcommands:
    status                      Inspect Phase 10 evaluation plan & selection/freeze status (read-only).
    create-evaluation-plan      Derive & durably fix immutable ExpectedEvaluationPlan before feedback.
    ingest-synthetic-feedback   Validate & durably ingest SyntheticValidationFeedback JSON.
    close-synthetic-evidence    Close the immutable evaluation set from fixed ExpectedEvaluationPlan.
    select                      Atomically re-verify & persist terminal SelectionDecisionRecord.
    freeze                      Atomically revalidate & persist immutable synthetic FrozenChampionRecord.
    verify-freeze               Verify FrozenChampionRecord canonical digest & durable DB consistency.
    demo                        Run an isolated end-to-end synthetic optimization -> plan -> selection -> freeze demo.

Exit codes:
    0: Success
    1: Configuration, validation, I/O, or fail-closed production mode error
    2: Blocked waiting for prerequisites or conflicting selection/freeze state
    3: Integrity incident, checksum tampering, or evidence conflict block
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
    CampaignConfigurationMismatchError,
    ChampionFreezeConflictError,
    ChampionFreezeIntegrityError,
    IntegrityIncidentError,
    ProductionModeUnsupportedError,
    SelectionError,
    SelectionEvidenceError,
    SelectionHandoverError,
    sanitize_exception_message,
)
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.models import DevelopmentHandoverPackage
from agent.registry import CampaignRegistry
from agent.selection.models import (
    FrozenChampionRecord,
    SelectionOutcomeStatus,
    SyntheticValidationFeedback,
)
from agent.selection.service import SelectionService
from agent.selection.verification import verify_freeze_integrity
from agent.storage.sqlite_registry import SqliteCampaignRegistry

DEFAULT_REGISTRY_DB = Path("artifacts/agent_state/campaigns.sqlite3")
DEFAULT_STUDY_DB = Path("artifacts/agent_state/optuna_studies.sqlite3")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 10 synthetic champion selection and immutable freeze CLI (mock-only)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in (
        "status",
        "create-evaluation-plan",
        "ingest-synthetic-feedback",
        "close-synthetic-evidence",
        "select",
        "freeze",
    ):
        p = sub.add_parser(cmd_name)
        p.add_argument("--config", required=True)
        p.add_argument("--handover", required=True)
        p.add_argument("--registry-db", default=str(DEFAULT_REGISTRY_DB))
        p.add_argument("--study-db", default=str(DEFAULT_STUDY_DB))
        if cmd_name == "create-evaluation-plan":
            p.add_argument("--max-candidates", type=int, default=None)
            p.add_argument("--require-baseline-feedback", action="store_true")
            p.add_argument("--output", default=None)
        if cmd_name == "ingest-synthetic-feedback":
            p.add_argument("--feedback", required=True)
        if cmd_name == "close-synthetic-evidence":
            p.add_argument("--evidence-set-id", default=None)
            p.add_argument("--expected-experiment-id", action="append", default=None)
        if cmd_name == "freeze":
            p.add_argument("--output", default=None)

    p_verify = sub.add_parser("verify-freeze")
    p_verify.add_argument("--freeze-file", required=True)
    p_verify.add_argument("--config", default=None)
    p_verify.add_argument("--registry-db", default=None)

    p_demo = sub.add_parser("demo")
    p_demo.add_argument("--config", default="configs/agent_config.yaml")
    p_demo.add_argument("--campaign", default="cmp-phase10-demo-001")
    p_demo.add_argument("--max-steps", type=int, default=6)
    p_demo.add_argument("--work-dir", default=None)

    return parser


def _load_handover(path: str) -> DevelopmentHandoverPackage:
    raw = Path(path).read_text(encoding="utf-8")
    return DevelopmentHandoverPackage.model_validate_json(raw)


def _open_service(
    *,
    config_path: str,
    registry_db: str,
    study_db: str,
) -> tuple[AgentConfig, CampaignRegistry, OptunaStudyManager, SelectionService]:
    cfg = load_agent_config(config_path)
    ensure_execution_mode_supported(cfg)
    backend = SqliteCampaignRegistry(Path(registry_db))
    camp_reg = CampaignRegistry(backend)
    camp_reg.initialize_storage()
    trial_reg = OptunaTrialRegistry(camp_reg)
    study_mgr = OptunaStudyManager(cfg, Path(study_db), trial_reg)
    svc = SelectionService(
        config=cfg,
        campaign_registry=camp_reg,
        trial_registry=trial_reg,
        study_manager=study_mgr,
    )
    return cfg, camp_reg, study_mgr, svc


def _run_demo(args: argparse.Namespace) -> int:
    cfg = load_agent_config(args.config)
    ensure_execution_mode_supported(cfg)

    tmp_ctx = tempfile.TemporaryDirectory() if args.work_dir is None else None
    try:
        work_root = Path(tmp_ctx.name) if tmp_ctx is not None else Path(args.work_dir)
        work_root.mkdir(parents=True, exist_ok=True)
        reg_db = work_root / "campaigns.sqlite3"
        study_db = work_root / "optuna_studies.sqlite3"

        backend = SqliteCampaignRegistry(reg_db)
        camp_reg = CampaignRegistry(backend)
        facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
        trainer = MockTrainer(
            trusted_n_jobs=cfg.resource_policy.runtime_n_jobs,
            scenario=MockScenario.PASS,
        )
        ctrl = AutonomousCampaignController(
            config=cfg,
            campaign_registry=camp_reg,
            trainer=trainer,
            judge=None,
            provenance_provider=trainer,
            runtime_facts=facts,
            optuna_storage_path=study_db,
            campaign_id=args.campaign,
            run_id="run-p10-demo-opt",
        )
        try:
            ctrl.initialize_campaign()
            ctrl.run_campaign(max_steps=args.max_steps, max_no_progress_streak=4)
            closure = ctrl.request_permanent_stop(
                reason="Operator stopped synthetic demo campaign before Phase 10 selection"
            )
            handover = ctrl.build_development_handover()
            reservations_before = camp_reg.get_budget_snapshot(args.campaign).total_reservations_used

            svc = SelectionService(
                config=cfg,
                campaign_registry=camp_reg,
                trial_registry=ctrl.trial_registry,
                study_manager=ctrl.study_manager,
            )
            snapshot = svc.build_selection_snapshot(handover)
            plan, plan_created = svc.create_evaluation_plan(handover)
            judge = MockSelectionJudge()

            ingested_ids: list[str] = []
            for idx, cand in enumerate(snapshot.optimized_candidates):
                scenario = "eligible_pass" if idx % 2 == 0 or len(snapshot.optimized_candidates) == 1 else "fail"
                fb = judge.evaluate_candidate(
                    snapshot=snapshot,
                    candidate=cand,
                    scenario=scenario,
                    eval_suffix=f"{idx + 1:03d}",
                )
                persisted_fb, created = svc.ingest_synthetic_feedback(handover, fb)
                if created:
                    ingested_ids.append(persisted_fb.validation_eval_id)

            ev_set = svc.close_synthetic_evidence_set(handover)
            decision = svc.select_champion(handover)
            freeze_record, freeze_created = svc.freeze_champion(handover)
            verified_freeze = svc.verify_freeze(freeze_record)
            freeze_repeat, freeze_repeat_created = svc.freeze_champion(handover)
            reservations_after = camp_reg.get_budget_snapshot(args.campaign).total_reservations_used

            summary = {
                "synthetic": True,
                "execution_mode": "mock",
                "production_approved": verified_freeze.production_approved,
                "clinical_approved": verified_freeze.clinical_approved,
                "final_evaluation_performed": verified_freeze.final_evaluation_performed,
                "final_evaluation_authorized": verified_freeze.final_evaluation_authorized,
                "campaign_id": args.campaign,
                "closure_id": closure.closure_id,
                "handover_package_id": snapshot.handover_package_id,
                "handover_digest": snapshot.handover_digest,
                "evaluation_plan_id": plan.plan_id,
                "plan_digest": plan.plan_digest,
                "plan_created": plan_created,
                "evidence_set_id": ev_set.evidence_set_id,
                "ingested_validation_eval_ids": ingested_ids,
                "selection_outcome": decision.selection_outcome.value,
                "eligible_count": decision.eligible_count,
                "excluded_count": decision.excluded_count,
                "selected_experiment_id": decision.selected_experiment_id,
                "selected_model_type": verified_freeze.selected_model_type,
                "freeze_id": verified_freeze.freeze_id,
                "freeze_intent_digest": verified_freeze.freeze_intent_digest,
                "freeze_digest": verified_freeze.freeze_digest,
                "freeze_created": freeze_created,
                "freeze_repeat_created": freeze_repeat_created,
                "freeze_idempotent_match": verified_freeze == freeze_repeat,
                "trainer_reservations_before_phase10": reservations_before,
                "trainer_reservations_after_phase10": reservations_after,
                "additional_trainer_reservations": reservations_after - reservations_before,
            }
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 0
        finally:
            ctrl.close()
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    study_mgr: OptunaStudyManager | None = None
    camp_reg: CampaignRegistry | None = None
    try:
        if args.command == "demo":
            return _run_demo(args)

        if args.command == "verify-freeze":
            freeze_record = FrozenChampionRecord.model_validate_json(
                Path(args.freeze_file).read_text(encoding="utf-8")
            )
            if args.registry_db is not None:
                if args.config is not None:
                    cfg = load_agent_config(args.config)
                    ensure_execution_mode_supported(cfg)
                backend = SqliteCampaignRegistry(Path(args.registry_db))
                camp_reg = CampaignRegistry(backend)
                camp_reg.initialize_storage()
            verified = verify_freeze_integrity(
                freeze_record,
                campaign_registry=camp_reg,
            )
            print(verified.model_dump_json(indent=2))
            return 0

        handover = _load_handover(args.handover)
        _, camp_reg, study_mgr, svc = _open_service(
            config_path=args.config,
            registry_db=args.registry_db,
            study_db=args.study_db,
        )

        if args.command == "status":
            status = svc.inspect_status(handover)
            print(status.model_dump_json(indent=2))
            if status.blocked_integrity or status.selection_state == SelectionOutcomeStatus.BLOCKED_INTEGRITY:
                return 3
            if status.selection_state in (
                SelectionOutcomeStatus.BLOCKED_INVALID_HANDOVER,
                SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE,
            ):
                return 2
            return 0

        if args.command == "create-evaluation-plan":
            plan, created = svc.create_evaluation_plan(
                handover,
                max_candidates=args.max_candidates,
                require_baseline_feedback=bool(args.require_baseline_feedback),
            )
            if args.output is not None:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(plan.model_dump_json(indent=2) + "\n", encoding="utf-8")
            print(
                json.dumps(
                    {
                        "created": created,
                        "expected_evaluation_plan": plan.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "ingest-synthetic-feedback":
            fb = SyntheticValidationFeedback.model_validate_json(
                Path(args.feedback).read_text(encoding="utf-8")
            )
            persisted, created = svc.ingest_synthetic_feedback(handover, fb)
            print(
                json.dumps(
                    {
                        "created": created,
                        "feedback": persisted.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "close-synthetic-evidence":
            ev_set = svc.close_synthetic_evidence_set(
                handover,
                expected_experiment_ids=args.expected_experiment_id,
                evidence_set_id=args.evidence_set_id,
            )
            print(ev_set.model_dump_json(indent=2))
            return 0

        if args.command == "select":
            decision = svc.select_champion(handover)
            print(decision.model_dump_json(indent=2))
            if decision.selection_outcome == SelectionOutcomeStatus.BLOCKED_INTEGRITY:
                return 3
            if decision.selection_outcome in (
                SelectionOutcomeStatus.BLOCKED_INVALID_HANDOVER,
                SelectionOutcomeStatus.PENDING_REQUIRED_EVIDENCE,
                SelectionOutcomeStatus.NO_ELIGIBLE_CHAMPION,
            ):
                return 2
            return 0

        if args.command == "freeze":
            record, created = svc.freeze_champion(handover)
            if args.output is not None:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
            print(
                json.dumps(
                    {
                        "created": created,
                        "frozen_champion": record.model_dump(mode="json"),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        print(json.dumps({"error": f"Unknown command: {args.command}"}), file=sys.stderr)
        return 1

    except (
        IntegrityIncidentError,
        ChampionFreezeIntegrityError,
        CampaignConfigurationMismatchError,
    ) as exc:
        print(
            json.dumps({
                "status": "INTEGRITY_BLOCKED",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="MockSelectionCLI"),
            }),
            file=sys.stderr,
        )
        return 3
    except (
        ChampionFreezeConflictError,
        SelectionEvidenceError,
        SelectionHandoverError,
        SelectionError,
    ) as exc:
        print(
            json.dumps({
                "status": "SELECTION_BLOCKED",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="MockSelectionCLI"),
            }),
            file=sys.stderr,
        )
        return 2
    except (ProductionModeUnsupportedError, AgentError, ValueError, OSError) as exc:
        print(
            json.dumps({
                "status": "ERROR",
                "error_type": type(exc).__name__,
                "message": sanitize_exception_message(exc, context_label="MockSelectionCLI"),
            }),
            file=sys.stderr,
        )
        return 1
    finally:
        if study_mgr is not None:
            study_mgr.close()


if __name__ == "__main__":
    raise SystemExit(main())
