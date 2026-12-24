"""Executable synthetic Judge foundation demonstration (M3-A17)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from judge_foundation.synthetic_runner import run_end_to_end_synthetic_demo


def main() -> int:
    runtime_dir = ROOT / "synthetic_runtime" / "demo_run"
    policy_path = ROOT / "configs" / "synthetic_policy.json"
    report = run_end_to_end_synthetic_demo(runtime_dir, policy_path)

    if not report.passed:
        print("DEMO_FAILED", file=sys.stderr)
        return 1

    out = {
        "notice": report.notice,
        "passed": report.passed,
        "scenario_pass_summary": report.scenario_pass_summary,
        "duplicate_replay_status": report.duplicate_replay_status,
        "failure_scenario_outcome": report.failure_scenario_outcome,
        "reconciliation_scenario_decision": report.reconciliation_scenario_decision,
        "remaining_capacity": report.remaining_capacity,
    }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
