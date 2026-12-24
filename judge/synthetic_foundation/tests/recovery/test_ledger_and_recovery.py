"""Transaction, concurrency, persistence, and crash-recovery tests for SQLite ledger (Phase 5)."""

from __future__ import annotations

import concurrent.futures
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from judge_foundation.errors import FoundationErrorCode, FoundationLedgerError
from judge_foundation.ledger import LedgerState, SyntheticLedger
from judge_foundation.ledger_recovery import (
    assess_operation_recovery,
    mark_uncertain_operations_for_reconciliation,
)


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest().lower()


def test_reservation_capacity_duplicate_conflict_and_audit_events(tmp_path: Path) -> None:
    db = tmp_path / "ledger.db"
    ledger = SyntheticLedger(db, max_capacity=2)

    r1 = ledger.reserve_operation(operation_id="op1", idempotency_key="k1", payload_sha256=_h("p1"))
    assert r1.status == "RESERVED_NEW"
    assert r1.remaining_capacity == 1

    ledger.transition_state("op1", LedgerState.RUNNING, detail="Started")
    completed = ledger.transition_state("op1", LedgerState.COMPLETED, outcome_summary={"ok": True})
    assert completed.state == LedgerState.COMPLETED

    # Duplicate replay after terminal state returns stored record without consuming extra capacity
    dup = ledger.reserve_operation(operation_id="op1", idempotency_key="k1", payload_sha256=_h("p1"))
    assert dup.status == "DUPLICATE_REPLAY"
    assert dup.record.outcome_summary == {"ok": True}
    assert dup.remaining_capacity == 1

    # Conflicting payload digest on same key fails
    with pytest.raises(FoundationLedgerError) as exc_c:
        ledger.reserve_operation(operation_id="op1", idempotency_key="k1", payload_sha256=_h("DIFFERENT"))
    assert exc_c.value.code == FoundationErrorCode.JF_LEDGER_CONFLICT

    # Invalid transition from terminal COMPLETED rejected (terminal immutability)
    with pytest.raises(FoundationLedgerError):
        ledger.transition_state("op1", LedgerState.FAILED)

    # Consume slot 2 and exhaust capacity
    ledger.reserve_operation(operation_id="op2", idempotency_key="k2", payload_sha256=_h("p2"))
    with pytest.raises(FoundationLedgerError):
        ledger.reserve_operation(operation_id="op3", idempotency_key="k3", payload_sha256=_h("p3"))

    events = ledger.list_audit_events("op1")
    assert [e["to_state"] for e in events] == ["RESERVED", "RUNNING", "COMPLETED", "COMPLETED"]


def test_atomic_rollback_preserves_prior_state_and_audit(tmp_path: Path) -> None:
    db = tmp_path / "rollback.db"
    ledger = SyntheticLedger(db, max_capacity=3)
    ledger.reserve_operation(operation_id="op_rb", idempotency_key="k_rb", payload_sha256=_h("rb"))

    with pytest.raises(RuntimeError):
        ledger.transition_state(
            "op_rb",
            LedgerState.RUNNING,
            simulate_failure_after_update=True,
        )

    rec = ledger.get_operation("op_rb")
    assert rec is not None
    assert rec.state == LedgerState.RESERVED
    assert len(ledger.list_audit_events("op_rb")) == 1


def test_concurrent_reservation_race_never_exceeds_capacity(tmp_path: Path) -> None:
    db = tmp_path / "concurrent.db"
    SyntheticLedger(db, max_capacity=3)

    def worker(idx: int) -> str:
        local = SyntheticLedger(db, max_capacity=3)
        try:
            res = local.reserve_operation(
                operation_id=f"op_{idx}",
                idempotency_key=f"key_{idx}",
                payload_sha256=_h(f"payload_{idx}"),
            )
            return res.status
        except FoundationLedgerError as exc:
            return exc.code.value

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(worker, range(10)))

    assert outcomes.count("RESERVED_NEW") == 3
    assert outcomes.count(FoundationErrorCode.JF_LEDGER_CONFLICT.value) == 7
    usage = SyntheticLedger(db, max_capacity=3).get_capacity_usage()
    assert usage["used"] == 3
    assert usage["remaining"] == 0


def test_concurrent_duplicate_requests_single_slot(tmp_path: Path) -> None:
    db = tmp_path / "conc_dup.db"
    ledger = SyntheticLedger(db, max_capacity=2)
    # Pre-complete op so duplicate replays do not hit RUNNING reconciliation block
    ledger.reserve_operation(operation_id="op_dup", idempotency_key="key_dup", payload_sha256=_h("same"))
    ledger.transition_state("op_dup", LedgerState.RUNNING)
    ledger.transition_state("op_dup", LedgerState.COMPLETED, outcome_summary={"done": True})

    def replay_worker(_: int) -> str:
        return SyntheticLedger(db, max_capacity=2).reserve_operation(
            operation_id="op_dup",
            idempotency_key="key_dup",
            payload_sha256=_h("same"),
        ).status

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(replay_worker, range(6)))

    assert all(s == "DUPLICATE_REPLAY" for s in statuses)
    assert SyntheticLedger(db, max_capacity=2).get_capacity_usage()["used"] == 1


def test_subprocess_crash_recovery_blocks_uncertain_operation(tmp_path: Path) -> None:
    db = tmp_path / "crash.db"
    pkg_root = str(Path(__file__).resolve().parents[2])
    code = f"""
import sys
sys.path.insert(0, {pkg_root!r})
from pathlib import Path
from judge_foundation.ledger import LedgerState, SyntheticLedger

lg = SyntheticLedger(Path({str(db)!r}), max_capacity=2)
lg.reserve_operation(operation_id="op_crash", idempotency_key="k_crash", payload_sha256={_h('c')!r})
lg.transition_state("op_crash", LedgerState.RUNNING, detail="Before simulated crash")
sys.exit(42)
"""
    proc = subprocess.run([sys.executable, "-B", "-c", code], timeout=10, capture_output=True, text=True, check=False)
    assert proc.returncode == 42

    # Reopen after simulated crash
    reopened = SyntheticLedger(db, max_capacity=2)
    rec = reopened.get_operation("op_crash")
    assert rec is not None and rec.state == LedgerState.RUNNING

    # Recovery transitions uncertain RUNNING operation -> RECONCILIATION_REQUIRED and blocks execution
    decision = assess_operation_recovery(
        reopened,
        "op_crash",
        idempotency_key="k_crash",
        payload_sha256=_h("c"),
    )
    assert decision.decision_code == "TRANSITIONED_INTERRUPTED_TO_RECONCILIATION"
    assert decision.allow_execution is False
    assert decision.current_state == LedgerState.RECONCILIATION_REQUIRED

    # Duplicate replay on RECONCILIATION_REQUIRED must fail closed and NOT grant new slot
    with pytest.raises(FoundationLedgerError) as exc_rec:
        reopened.reserve_operation(operation_id="op_crash", idempotency_key="k_crash", payload_sha256=_h("c"))
    assert exc_rec.value.code == FoundationErrorCode.JF_RECONCILIATION_REQUIRED

    # Test mark_uncertain_operations_for_reconciliation helper
    reopened.reserve_operation(operation_id="op_int", idempotency_key="k_int", payload_sha256=_h("i"))
    reopened.transition_state("op_int", LedgerState.INTERRUPTED)
    flagged = mark_uncertain_operations_for_reconciliation(reopened, ["op_int", "missing_op"])
    assert len(flagged) == 1 and flagged[0].state == LedgerState.RECONCILIATION_REQUIRED
