"""Executable Phase 4 synthetic single-candidate demonstration CLI.

Usage from repository root:
    python -m scripts.run_mock_agent --config configs/agent_config.yaml

Exit codes:
    0: Synthetic demonstration completed cleanly (including mock PASS/FAIL/INCONCLUSIVE
       and controlled synthetic Trainer failure / undefined objective demonstrations).
    1: Technical failure (missing/invalid config, unsupported production mode, or CLI error).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from agent.config import load_agent_config
from agent.controller import AgentController
from agent.errors import AgentError, sanitize_exception_message
from agent.mock_contracts import ExecutionOutcomeStatus, MockScenario
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


_CLI_SCENARIOS = {
    "pass": (MockScenario.PASS, MockScenario.PASS),
    "fail": (MockScenario.FAIL, MockScenario.FAIL),
    "inconclusive": (MockScenario.INCONCLUSIVE, MockScenario.INCONCLUSIVE),
    "trainer_failure": (MockScenario.TRAINER_FAILURE, MockScenario.PASS),
    "undefined_auroc": (MockScenario.UNDEFINED_AUROC, MockScenario.PASS),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Phase 4 synthetic single-candidate Agent vertical slice (mock-only)."
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Relative or safe path to Agent YAML configuration (e.g. configs/agent_config.yaml).",
    )
    parser.add_argument(
        "--model",
        default="logistic_regression",
        choices=("dummy_prior", "logistic_regression", "random_forest", "xgboost"),
        help="Supported model family for synthetic demonstration.",
    )
    parser.add_argument(
        "--scenario",
        default="pass",
        choices=tuple(_CLI_SCENARIOS.keys()),
        help="Deterministic synthetic execution scenario.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        config = load_agent_config(Path(args.config))
        trainer_scenario, judge_scenario = _CLI_SCENARIOS[args.scenario]
        trainer = MockTrainer(
            trusted_n_jobs=config.resource_policy.runtime_n_jobs,
            scenario=trainer_scenario,
        )
        judge = MockJudge(scenario=judge_scenario)
        controller = AgentController(config=config, trainer=trainer, judge=judge)
        request = build_synthetic_experiment_request(
            campaign_id=f"camp-demo-{config.project.project_id}",
            experiment_id=f"exp-demo-{args.model.replace('_', '-')}-{args.scenario.replace('_', '-')}",
            model_type=args.model,
        )
        outcome = controller.run_single_candidate(request)
    except AgentError as exc:
        error_payload = {
            "execution_mode": "unknown",
            "synthetic": True,
            "technical_failure": True,
            "error_code": exc.error_code,
            "message": sanitize_exception_message(exc, context_label="Agent CLI"),
            "production_approved": False,
            "final_evaluation_performed": False,
        }
        print(json.dumps(error_payload, indent=2, sort_keys=True))
        return 1
    except Exception as exc:
        error_payload = {
            "execution_mode": "unknown",
            "synthetic": True,
            "technical_failure": True,
            "error_code": "UNEXPECTED_CLI_FAILURE",
            "message": f"CLI failed with {type(exc).__name__}",
            "production_approved": False,
            "final_evaluation_performed": False,
        }
        print(json.dumps(error_payload, indent=2, sort_keys=True))
        return 1

    technical_failure = outcome.execution_status in (
        ExecutionOutcomeStatus.INVALID_REQUEST,
        ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE,
        ExecutionOutcomeStatus.JUDGE_FAILED,
        ExecutionOutcomeStatus.INVALID_JUDGE_RESPONSE,
        ExecutionOutcomeStatus.UNSUPPORTED_PRODUCTION_MODE,
    )

    summary = {
        "execution_mode": outcome.execution_mode,
        "synthetic": outcome.synthetic,
        "scenario": args.scenario,
        "campaign_id": outcome.campaign_id,
        "experiment_id": outcome.experiment_id,
        "attempt": outcome.attempt,
        "model_type": args.model,
        "execution_status": outcome.execution_status.value,
        "trainer_status": outcome.trainer_status.value if outcome.trainer_status else None,
        "trainer_invocation_count": outcome.trainer_invocation_count,
        "judge_invocation_count": outcome.judge_invocation_count,
        "objective_value": outcome.objective_value,
        "mock_verdict": (
            outcome.mock_judge_feedback.verdict.value
            if outcome.mock_judge_feedback is not None
            else None
        ),
        "mock_feedback_codes": (
            list(outcome.mock_judge_feedback.mock_feedback_codes)
            if outcome.mock_judge_feedback is not None
            else []
        ),
        "production_approved": outcome.production_approved,
        "final_evaluation_performed": outcome.final_evaluation_performed,
        "events": [e.event_type.value for e in outcome.events],
        "error_code": outcome.error_details.error_code.value if outcome.error_details else None,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 1 if technical_failure else 0


if __name__ == "__main__":
    sys.exit(main())
