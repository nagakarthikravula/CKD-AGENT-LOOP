"""Allowlisted static non-fitting worker entrypoint for supervised verification (P8-A17-03, P8-A17-04).

Contains NO predictive estimator imports or training code. For operations that touch
the isolated simulation accounting ledger, explicitly enables ``predictive_fit_tripwire()``
inside the child process prior to reservation calls and records measured telemetry.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")
_ALLOWED_OPS = frozenset(
    {
        "immediate_exit",
        "bounded_sleep",
        "controlled_failure",
        "controlled_output",
        "simulated_reserve_and_wait",
    }
)
_ALLOWED_MODELS = frozenset({"logistic_regression", "random_forest", "xgboost"})


def _write_output_bytes(stream_name: str, total_bytes: int) -> None:
    line = (b"M1A17_CONTROLLED_OUTPUT_CHUNK_" * 4)[:127] + b"\n"
    chunk = line * 32  # 4096 bytes

    def _emit_to(buf) -> None:
        rem = total_bytes
        while rem > 0:
            if rem >= len(chunk):
                buf.write(chunk)
                rem -= len(chunk)
            else:
                buf.write(chunk[:rem])
                rem = 0
            buf.flush()

    if stream_name in {"stdout", "both"}:
        _emit_to(sys.stdout.buffer)
    if stream_name in {"stderr", "both"}:
        _emit_to(sys.stderr.buffer)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Allowlisted non-fitting Phase 8 verification worker.")
    parser.add_argument("--op", required=True, choices=sorted(_ALLOWED_OPS))
    parser.add_argument("--exit-code", type=int, default=0)
    parser.add_argument("--sleep-seconds", type=float, default=0.0)
    parser.add_argument("--output-bytes", type=int, default=0)
    parser.add_argument("--stream", choices=("stdout", "stderr", "both"), default="stdout")
    parser.add_argument("--ledger-path", default="")
    parser.add_argument("--reservation-id", default="")
    parser.add_argument("--execution-id", default="")
    parser.add_argument("--model-type", default="logistic_regression")
    parser.add_argument("--fold-id", type=int, default=0)
    parser.add_argument("--ceiling", type=int, default=60)
    parser.add_argument("--telemetry-path", default="")
    args = parser.parse_args(argv)

    if not (0 <= args.exit_code <= 125):
        return 2
    if not (0.0 <= args.sleep_seconds <= 60.0):
        return 2

    if args.op == "immediate_exit":
        return int(args.exit_code)

    if args.op == "bounded_sleep":
        if args.sleep_seconds > 0.0:
            time.sleep(float(args.sleep_seconds))
        return int(args.exit_code)

    if args.op == "controlled_failure":
        if args.exit_code == 0:
            return 2
        if args.sleep_seconds > 10.0:
            return 2
        if args.sleep_seconds > 0.0:
            time.sleep(float(args.sleep_seconds))
        return int(args.exit_code)

    if args.op == "controlled_output":
        if not (1 <= args.output_bytes <= 2_000_000) or args.sleep_seconds > 30.0:
            return 2
        _write_output_bytes(args.stream, int(args.output_bytes))
        if args.sleep_seconds > 0.0:
            time.sleep(float(args.sleep_seconds))
        return int(args.exit_code)

    if args.op == "simulated_reserve_and_wait":
        if (
            not args.ledger_path
            or not _ID_RE.fullmatch(args.reservation_id)
            or not _ID_RE.fullmatch(args.execution_id)
            or args.model_type not in _ALLOWED_MODELS
            or not (0 <= args.fold_id < 5)
        ):
            return 2

        from ml.training_accounting import (
            DEFAULT_ASSIGNMENT_LEDGER_PATH,
            predictive_fit_tripwire,
            reserve_simulated_fit_in_ledger,
        )

        target = Path(args.ledger_path).resolve(strict=False)
        if target == DEFAULT_ASSIGNMENT_LEDGER_PATH.resolve(strict=False) or target.suffix.lower() != ".json":
            return 3

        telemetry_payload: dict[str, object] = {
            "worker_module": "ml.nonfitting_worker",
            "operation": args.op,
            "execution_id": args.execution_id,
            "reservation_id": args.reservation_id,
            "child_tripwire_active": True,
            "blocked_invocations": 0,
            "actual_underlying_predictive_fits": None,
            "reservation_recorded": False,
        }
        with predictive_fit_tripwire() as trip:
            try:
                reserve_simulated_fit_in_ledger(
                    target,
                    reservation_id=args.reservation_id,
                    execution_id=args.execution_id,
                    model_type=args.model_type,
                    fold_id=int(args.fold_id),
                    simulated_cumulative_ceiling=int(args.ceiling),
                )
                telemetry_payload["reservation_recorded"] = True
                sys.stdout.write("M1A17_SIMULATED_RESERVATION_RECORDED\n")
                sys.stdout.flush()
                if args.sleep_seconds > 0.0:
                    time.sleep(float(args.sleep_seconds))
            finally:
                telemetry_payload["blocked_invocations"] = int(trip.blocked_invocations)
                telemetry_payload["actual_underlying_predictive_fits"] = int(trip.actual_underlying_predictive_fits)
                if args.telemetry_path:
                    Path(args.telemetry_path).write_text(json.dumps(telemetry_payload, sort_keys=True), encoding="utf-8")
        return int(args.exit_code)

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
