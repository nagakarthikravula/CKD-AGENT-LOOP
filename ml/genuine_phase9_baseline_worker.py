"""Authorization-gated genuine Phase 9 (M1-A21) 5-fold V2 development baseline worker."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.phase9_baselines import (
    ALLOWED_PHASE9_ACTIVE_AUTH_REFS,
    FIXED_PHASE9_BASELINE_SPECS,
    PHASE9_BASELINE_MODEL_IDS,
    PHASE9_MAX_RUN_SECONDS,
    create_phase9_authorization_handle,
    execute_phase9_baseline_cv,
    load_phase9_authorized_research_dataset,
    resolve_phase9_execution_id,
    validate_phase9_baseline_authorization,
    validate_phase9_grouped_cv_splits,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    load_assignment_ledger,
)
from ml.training_validation import TrainingErrorCode, TrainingPipelineError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genuine bounded Phase 9 baseline 5-fold worker (M1-A21/R01).")
    parser.add_argument("--baseline-type", required=True, choices=list(PHASE9_BASELINE_MODEL_IDS))
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--authorization-reference", required=True)
    parser.add_argument("--ledger-path", default=str(DEFAULT_ASSIGNMENT_LEDGER_PATH))
    parser.add_argument("--max-run-seconds", type=float, default=PHASE9_MAX_RUN_SECONDS)
    parser.add_argument("--result-json-path", required=True)
    args = parser.parse_args(argv)

    spec = FIXED_PHASE9_BASELINE_SPECS[args.baseline_type]
    if args.trial_id != spec["trial_id"]:
        return 2
    if args.authorization_reference not in ALLOWED_PHASE9_ACTIVE_AUTH_REFS:
        return 3

    ledger_path = Path(args.ledger_path).resolve(strict=False)
    handle = None
    try:
        auth_diag = validate_phase9_baseline_authorization(
            authorization_reference=args.authorization_reference,
            ledger_path=ledger_path,
            required_remaining_fits=5,
            baseline_type=args.baseline_type,
        )

        handle = create_phase9_authorization_handle(authorization_reference=args.authorization_reference)
        access_telem: dict[str, Any] = {}
        ctx = load_phase9_authorized_research_dataset(
            research_mode_enabled=True,
            phase9_data_authorized=True,
            authorization_reference=args.authorization_reference,
            authorization_handle=handle,
            verification_pass_label=f"PHASE9_{args.baseline_type.upper()}_PASS",
            access_telemetry=access_telem,
        )
        splits, split_diag = validate_phase9_grouped_cv_splits(ctx)

        result = execute_phase9_baseline_cv(
            baseline_type=args.baseline_type,
            authorization_reference=args.authorization_reference,
            ledger_path=ledger_path,
            dataset_context=ctx,
            splits=splits,
            max_run_seconds=min(float(args.max_run_seconds), PHASE9_MAX_RUN_SECONDS),
        )

        ledger_after = load_assignment_ledger(
            ledger_path,
            expected_authorization_reference=args.authorization_reference,
        )
        expected_exec_id = resolve_phase9_execution_id(args.baseline_type, args.authorization_reference)
        owned_reservations = {
            rid: dict(rinfo)
            for rid, rinfo in ledger_after.reservations.items()
            if rinfo.get("execution_id") == expected_exec_id
        }

        handle.close(reason=f"PHASE9_{args.baseline_type.upper()}_COMPLETED")
        post_closure_handle_denied = False
        try:
            load_phase9_authorized_research_dataset(
                research_mode_enabled=True,
                phase9_data_authorized=True,
                authorization_reference=args.authorization_reference,
                authorization_handle=handle,
            )
        except DataPipelineError as exc:
            if exc.code == DataErrorCode.DATA_ACCESS_DENIED:
                post_closure_handle_denied = True

        payload = {
            "worker_module": "ml.genuine_phase9_baseline_worker",
            "baseline_type": args.baseline_type,
            "execution_id": expected_exec_id,
            "authorization_verified_allowance_before": int(auth_diag["effective_predictive_fit_allowance"]),
            "split_validation": split_diag,
            "worker_handle_lifecycle": {
                "final_state": handle.state,
                "closed_reason": handle.closed_reason,
                "post_closure_handle_denied": post_closure_handle_denied,
                "access_telemetry": access_telem,
            },
            "owned_persisted_reservations": owned_reservations,
            "fit_observer_telemetry": result["fit_observer_telemetry"],
            "result": result,
        }
        out_path = Path(args.result_json_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return 0
    except TrainingPipelineError as exc:
        err_path = Path(args.result_json_path)
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(
            json.dumps({"status": "FAILED", "error": exc.to_dict()}, indent=2) + "\n",
            encoding="utf-8",
        )
        return 1
    except Exception as exc:
        err_path = Path(args.result_json_path)
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(
            json.dumps(
                {
                    "status": "FAILED",
                    "error": TrainingPipelineError(
                        TrainingErrorCode.INVALID_TRAINING_REQUEST,
                        type(exc).__name__,
                        stage="training",
                    ).to_dict(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return 1
    finally:
        if handle is not None and handle.state != "CLOSED":
            handle.close(reason="PHASE9_WORKER_FINALLY_CLEANUP")


if __name__ == "__main__":
    raise SystemExit(main())
