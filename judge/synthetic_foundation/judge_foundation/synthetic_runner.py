"""End-to-end synthetic foundation demonstration orchestrator (M3-A17).

Explicitly marks all outputs SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY.
Never imports Member 1/2 modules or accesses actual project runtime resources.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from judge_foundation.artifact_integrity import (
    TrustedArtifactMetadata,
    verify_synthetic_manifest,
)
from judge_foundation.errors import (
    FoundationError,
    FoundationErrorCode,
    FoundationLedgerError,
)
from judge_foundation.ledger import LedgerState, SyntheticLedger
from judge_foundation.ledger_recovery import assess_operation_recovery
from judge_foundation.metric_consistency import verify_metric_consistency
from judge_foundation.metrics import compute_binary_metrics
from judge_foundation.policy import SyntheticPolicyConfig, evaluate_synthetic_policy
from judge_foundation.privacy import sanitize_synthetic_summary, serialize_sanitized_summary
from judge_foundation.synthetic_fixtures import (
    create_harmless_artifact_bundle,
    fixture_imbalanced_labels,
    fixture_poor_binary,
    fixture_threshold_boundary,
)


DEMONSTRATION_NOTICE = "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY"


@dataclass(frozen=True)
class SyntheticDemoReport:
    notice: str
    passed: bool
    scenario_pass_summary: dict[str, Any]
    duplicate_replay_status: str
    failure_scenario_outcome: str
    reconciliation_scenario_decision: str
    remaining_capacity: int


def run_end_to_end_synthetic_demo(
    runtime_dir: Path,
    policy_config_path: Path,
) -> SyntheticDemoReport:
    """Exercise all implemented foundation components using disposable synthetic resources."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    artifacts_root = runtime_dir / "synthetic_artifacts"
    ledger_db = runtime_dir / "synthetic_ledger.db"
    if ledger_db.exists():
        ledger_db.unlink()

    # 1. Generate synthetic arrays & policy config
    cand_ds = fixture_threshold_boundary()
    base_ds = fixture_poor_binary()
    policy_cfg = SyntheticPolicyConfig.from_dict(
        json.loads(policy_config_path.read_text(encoding="utf-8"))
    )

    # 2 & 3. Strict numeric validation + independent metric calculation
    cand_metrics = compute_binary_metrics(cand_ds.y_true, cand_ds.y_prob, threshold=cand_ds.threshold)
    base_metrics = compute_binary_metrics(base_ds.y_true, base_ds.y_prob, threshold=base_ds.threshold)

    # 4. Metric consistency verification
    consistency_rep = verify_metric_consistency(
        cand_metrics.to_dict(),
        y_true=cand_ds.y_true,
        y_prob=cand_ds.y_prob,
        threshold=cand_ds.threshold,
    )
    if not consistency_rep.passed:
        raise AssertionError("Candidate consistency unexpectedly failed in PASS demo scenario")

    # 5 & 6. Synthetic artifact bundle creation + integrity verification
    trusted_manifest: list[TrustedArtifactMetadata] = create_harmless_artifact_bundle(artifacts_root)
    manifest_res = verify_synthetic_manifest(artifacts_root, trusted_manifest)
    integrity_ok = all(r.integrity_verified for r in manifest_res)
    if not integrity_ok:
        raise AssertionError("Synthetic manifest integrity failed in PASS demo scenario")

    # 7. Disposable SQLite ledger reservation
    ledger = SyntheticLedger(ledger_db, max_capacity=3)
    op_id_1 = "syn_demo_op_001"
    idem_1 = "syn_idem_001"
    payload_sha_1 = hashlib.sha256(b"syn_demo_op_001_payload").hexdigest().lower()

    res1 = ledger.reserve_operation(
        operation_id=op_id_1,
        idempotency_key=idem_1,
        payload_sha256=payload_sha_1,
    )
    ledger.transition_state(op_id_1, LedgerState.RUNNING, detail="Executing synthetic validation check")

    # 8. Synthetic policy evaluation
    pol_res = evaluate_synthetic_policy(
        policy_cfg,
        cand_metrics.to_dict(),
        integrity_passed=integrity_ok,
        consistency_passed=consistency_rep.passed,
        baseline_metrics=base_metrics.to_dict(),
    )

    # 9. Durable outcome recording
    completed = ledger.transition_state(
        op_id_1,
        LedgerState.COMPLETED,
        outcome_summary={"overall_outcome": pol_res.overall_outcome.value},
        detail="Synthetic evaluation finished",
    )

    # 10. Allowlist privacy sanitization
    sanitized = sanitize_synthetic_summary(
        {
            "notice": DEMONSTRATION_NOTICE,
            "synthetic_only": True,
            "operation_id": op_id_1,
            "policy_id": pol_res.policy_id,
            "policy_version": pol_res.policy_version,
            "overall_outcome": pol_res.overall_outcome.value,
            "ledger_state": completed.state.value,
            "integrity_verified": integrity_ok,
            "consistency_passed": consistency_rep.passed,
            "observation_count": cand_metrics.observation_count,
            "rule_dispositions": [f"{r.rule_id}:{r.outcome.value}" for r in pol_res.rule_results],
        }
    )
    _ = serialize_sanitized_summary(sanitized)

    # 11. Duplicate replay handling
    dup_res = ledger.reserve_operation(
        operation_id=op_id_1,
        idempotency_key=idem_1,
        payload_sha256=payload_sha_1,
    )
    if dup_res.status != "DUPLICATE_REPLAY":
        raise AssertionError(f"Expected DUPLICATE_REPLAY, got {dup_res.status}")

    # 12A. Failure scenario: metric inconsistency / poor predictions fails synthetic policy cleanly
    fail_ds = fixture_imbalanced_labels()
    bad_summary = compute_binary_metrics(fail_ds.y_true, fail_ds.y_prob).to_dict()
    bad_summary["auroc"] = 0.01  # Corrupted supplied metric
    bad_cons = verify_metric_consistency(bad_summary, y_true=fail_ds.y_true, y_prob=fail_ds.y_prob)
    fail_pol = evaluate_synthetic_policy(
        policy_cfg,
        bad_summary,
        integrity_passed=integrity_ok,
        consistency_passed=bad_cons.passed,
        baseline_metrics=base_metrics.to_dict(),
    )
    if fail_pol.overall_outcome.value != "SYNTHETIC_FAIL":
        raise AssertionError(f"Expected SYNTHETIC_FAIL, got {fail_pol.overall_outcome.value}")

    # 12B. Reconciliation scenario: interrupted in-flight op transitions to RECONCILIATION_REQUIRED
    op_id_2 = "syn_demo_op_002_crash"
    idem_2 = "syn_idem_002"
    payload_sha_2 = hashlib.sha256(b"syn_demo_op_002_payload").hexdigest().lower()
    ledger.reserve_operation(operation_id=op_id_2, idempotency_key=idem_2, payload_sha256=payload_sha_2)
    ledger.transition_state(op_id_2, LedgerState.RUNNING, detail="Simulated in-flight prior to crash")
    rec_decision = assess_operation_recovery(
        ledger,
        op_id_2,
        idempotency_key=idem_2,
        payload_sha256=payload_sha_2,
    )
    if rec_decision.allow_execution or rec_decision.current_state != LedgerState.RECONCILIATION_REQUIRED:
        raise AssertionError("Interrupted operation was not blocked in RECONCILIATION_REQUIRED")

    try:
        ledger.reserve_operation(operation_id=op_id_2, idempotency_key=idem_2, payload_sha256=payload_sha_2)
        raise AssertionError("Blocked reconciliation replay unexpectedly succeeded")
    except FoundationLedgerError as exc:
        if exc.code != FoundationErrorCode.JF_RECONCILIATION_REQUIRED:
            raise AssertionError(f"Wrong error code on reconciliation replay: {exc.code}") from exc

    return SyntheticDemoReport(
        notice=DEMONSTRATION_NOTICE,
        passed=True,
        scenario_pass_summary=sanitized,
        duplicate_replay_status=dup_res.status,
        failure_scenario_outcome=fail_pol.overall_outcome.value,
        reconciliation_scenario_decision=rec_decision.decision_code,
        remaining_capacity=ledger.get_capacity_usage()["remaining"],
    )
