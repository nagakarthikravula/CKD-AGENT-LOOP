"""Disposable transactional SQLite ledger prototype for synthetic operations (M3-A17).

NOT connected to genuine predictive or Judge ledgers, and NOT an implementation of SB-01/SB-02.
Local SQLite threat model: enforces transactional invariants, capacity, idempotency,
and append-only events through the application API, while acknowledging that a privileged
OS administrator modifying the .db file directly outside the API is outside SQLite prevention.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from judge_foundation.errors import FoundationErrorCode, FoundationLedgerError


LEDGER_SCHEMA_VERSION = "1.0.0-synthetic"


class LedgerState(str, Enum):
    """Prototype synthetic ledger states."""

    RESERVED = "RESERVED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


VALID_STATE_TRANSITIONS: dict[LedgerState, frozenset[LedgerState]] = {
    LedgerState.RESERVED: frozenset(
        {
            LedgerState.RUNNING,
            LedgerState.FAILED,
            LedgerState.INTERRUPTED,
            LedgerState.RECONCILIATION_REQUIRED,
        }
    ),
    LedgerState.RUNNING: frozenset(
        {
            LedgerState.COMPLETED,
            LedgerState.FAILED,
            LedgerState.INTERRUPTED,
            LedgerState.RECONCILIATION_REQUIRED,
        }
    ),
    LedgerState.INTERRUPTED: frozenset(
        {
            LedgerState.RECONCILIATION_REQUIRED,
        }
    ),
    LedgerState.COMPLETED: frozenset(),
    LedgerState.FAILED: frozenset(),
    LedgerState.RECONCILIATION_REQUIRED: frozenset(),
}

CAPACITY_CONSUMING_STATES: tuple[str, ...] = (
    LedgerState.RESERVED.value,
    LedgerState.RUNNING.value,
    LedgerState.COMPLETED.value,
    LedgerState.FAILED.value,
    LedgerState.INTERRUPTED.value,
    LedgerState.RECONCILIATION_REQUIRED.value,
)


@dataclass(frozen=True)
class LedgerOperationRecord:
    """Immutable view of a persisted synthetic ledger operation."""

    operation_id: str
    idempotency_key: str
    payload_sha256: str
    state: LedgerState
    reserved_slots: int
    outcome_summary: dict[str, Any] | None
    error_code: str | None
    created_at_utc: str
    updated_at_utc: str


@dataclass(frozen=True)
class ReservationOutcome:
    """Result of transactional reservation request."""

    status: str  # "RESERVED_NEW" | "DUPLICATE_REPLAY"
    record: LedgerOperationRecord
    remaining_capacity: int


def _utc_now() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class SyntheticLedger:
    """Transactional SQLite ledger for isolated synthetic verification & concurrency tests."""

    def __init__(
        self,
        db_path: Path,
        *,
        max_capacity: int,
        busy_timeout_ms: int = 5000,
    ) -> None:
        if isinstance(max_capacity, bool) or not isinstance(max_capacity, int) or max_capacity < 0:
            raise FoundationLedgerError(
                FoundationErrorCode.JF_UNSUPPORTED_CONFIGURATION,
                "max_capacity must be non-negative int",
                field_id="max_capacity",
            )
        self.db_path = Path(db_path)
        self.max_capacity = max_capacity
        self.busy_timeout_ms = busy_timeout_ms
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=self.busy_timeout_ms / 1000.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ledger_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS synthetic_operations (
                        operation_id TEXT PRIMARY KEY,
                        idempotency_key TEXT NOT NULL UNIQUE,
                        payload_sha256 TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (
                            state IN ('RESERVED', 'RUNNING', 'COMPLETED', 'FAILED', 'INTERRUPTED', 'RECONCILIATION_REQUIRED')
                        ),
                        reserved_slots INTEGER NOT NULL CHECK (reserved_slots >= 0),
                        outcome_summary_json TEXT,
                        error_code TEXT,
                        created_at_utc TEXT NOT NULL,
                        updated_at_utc TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS synthetic_audit_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        operation_id TEXT NOT NULL REFERENCES synthetic_operations(operation_id),
                        from_state TEXT,
                        to_state TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        detail TEXT NOT NULL,
                        created_at_utc TEXT NOT NULL
                    )
                    """
                )
                cur = conn.execute(
                    "SELECT value FROM ledger_meta WHERE key = 'schema_version'"
                ).fetchone()
                if cur is None:
                    conn.execute(
                        "INSERT INTO ledger_meta (key, value) VALUES ('schema_version', ?)",
                        (LEDGER_SCHEMA_VERSION,),
                    )
                elif cur["value"] != LEDGER_SCHEMA_VERSION:
                    raise FoundationLedgerError(
                        FoundationErrorCode.JF_UNSUPPORTED_CONFIGURATION,
                        "Incompatible synthetic ledger schema version",
                        field_id="schema_version",
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> LedgerOperationRecord:
        summary = json.loads(row["outcome_summary_json"]) if row["outcome_summary_json"] else None
        return LedgerOperationRecord(
            operation_id=row["operation_id"],
            idempotency_key=row["idempotency_key"],
            payload_sha256=row["payload_sha256"],
            state=LedgerState(row["state"]),
            reserved_slots=row["reserved_slots"],
            outcome_summary=summary,
            error_code=row["error_code"],
            created_at_utc=row["created_at_utc"],
            updated_at_utc=row["updated_at_utc"],
        )

    def _consumed_capacity(self, conn: sqlite3.Connection) -> int:
        placeholders = ",".join("?" for _ in CAPACITY_CONSUMING_STATES)
        row = conn.execute(
            f"SELECT COALESCE(SUM(reserved_slots), 0) AS used FROM synthetic_operations WHERE state IN ({placeholders})",
            CAPACITY_CONSUMING_STATES,
        ).fetchone()
        return int(row["used"])

    def reserve_operation(
        self,
        *,
        operation_id: str,
        idempotency_key: str,
        payload_sha256: str,
        slots: int = 1,
    ) -> ReservationOutcome:
        """Atomically reserve capacity or detect deterministic duplicate/conflicting replay."""
        if not operation_id or not idempotency_key or not payload_sha256:
            raise FoundationLedgerError(
                FoundationErrorCode.JF_INVALID_INPUT,
                "operation_id, idempotency_key, and payload_sha256 must be non-empty",
            )
        if isinstance(slots, bool) or not isinstance(slots, int) or slots < 1:
            raise FoundationLedgerError(
                FoundationErrorCode.JF_INVALID_INPUT,
                "slots must be integer >= 1",
                field_id="slots",
            )

        now = _utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                by_key = conn.execute(
                    "SELECT * FROM synthetic_operations WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                by_op = conn.execute(
                    "SELECT * FROM synthetic_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()

                if by_key is not None:
                    if by_key["operation_id"] != operation_id or by_key["payload_sha256"] != payload_sha256:
                        raise FoundationLedgerError(
                            FoundationErrorCode.JF_LEDGER_CONFLICT,
                            "Conflicting replay for existing idempotency_key",
                            field_id="idempotency_key",
                        )
                    rec = self._row_to_record(by_key)
                    if rec.state in (LedgerState.RUNNING, LedgerState.INTERRUPTED, LedgerState.RECONCILIATION_REQUIRED):
                        raise FoundationLedgerError(
                            FoundationErrorCode.JF_RECONCILIATION_REQUIRED,
                            f"Duplicate replay blocked: operation '{operation_id}' in state {rec.state.value}",
                            field_id="state",
                        )
                    conn.execute(
                        """
                        INSERT INTO synthetic_audit_events (operation_id, from_state, to_state, event_type, detail, created_at_utc)
                        VALUES (?, ?, ?, 'DUPLICATE_REPLAY', 'Idempotent duplicate replay matched existing payload digest', ?)
                        """,
                        (operation_id, rec.state.value, rec.state.value, now),
                    )
                    used = self._consumed_capacity(conn)
                    conn.execute("COMMIT")
                    return ReservationOutcome(
                        status="DUPLICATE_REPLAY",
                        record=rec,
                        remaining_capacity=max(0, self.max_capacity - used),
                    )

                if by_op is not None:
                    raise FoundationLedgerError(
                        FoundationErrorCode.JF_LEDGER_CONFLICT,
                        f"operation_id '{operation_id}' already exists with different idempotency_key",
                        field_id="operation_id",
                    )

                used = self._consumed_capacity(conn)
                if used + slots > self.max_capacity:
                    raise FoundationLedgerError(
                        FoundationErrorCode.JF_LEDGER_CONFLICT,
                        f"Synthetic ledger capacity exhausted (used={used}, requested={slots}, max={self.max_capacity})",
                        field_id="max_capacity",
                    )

                conn.execute(
                    """
                    INSERT INTO synthetic_operations (
                        operation_id, idempotency_key, payload_sha256, state, reserved_slots,
                        outcome_summary_json, error_code, created_at_utc, updated_at_utc
                    ) VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?)
                    """,
                    (operation_id, idempotency_key, payload_sha256, LedgerState.RESERVED.value, slots, now, now),
                )
                conn.execute(
                    """
                    INSERT INTO synthetic_audit_events (operation_id, from_state, to_state, event_type, detail, created_at_utc)
                    VALUES (?, NULL, ?, 'RESERVATION_CREATED', 'Synthetic slot reserved atomically', ?)
                    """,
                    (operation_id, LedgerState.RESERVED.value, now),
                )
                row = conn.execute(
                    "SELECT * FROM synthetic_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                used_after = self._consumed_capacity(conn)
                conn.execute("COMMIT")
                return ReservationOutcome(
                    status="RESERVED_NEW",
                    record=self._row_to_record(row),
                    remaining_capacity=max(0, self.max_capacity - used_after),
                )
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def transition_state(
        self,
        operation_id: str,
        target_state: LedgerState,
        *,
        outcome_summary: dict[str, Any] | None = None,
        error_code: str | None = None,
        detail: str = "State transition recorded",
        simulate_failure_after_update: bool = False,
    ) -> LedgerOperationRecord:
        """Atomically validate and apply state transition with rollback on any error."""
        now = _utc_now()
        summary_json = json.dumps(outcome_summary, sort_keys=True) if outcome_summary is not None else None
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM synthetic_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                if row is None:
                    raise FoundationLedgerError(
                        FoundationErrorCode.JF_LEDGER_CONFLICT,
                        f"Unknown operation_id '{operation_id}'",
                        field_id="operation_id",
                    )
                cur_state = LedgerState(row["state"])
                allowed = VALID_STATE_TRANSITIONS[cur_state]
                if target_state not in allowed:
                    raise FoundationLedgerError(
                        FoundationErrorCode.JF_LEDGER_CONFLICT,
                        f"Invalid transition {cur_state.value} -> {target_state.value}",
                        field_id="state",
                    )

                conn.execute(
                    """
                    UPDATE synthetic_operations
                    SET state = ?,
                        outcome_summary_json = COALESCE(?, outcome_summary_json),
                        error_code = COALESCE(?, error_code),
                        updated_at_utc = ?
                    WHERE operation_id = ?
                    """,
                    (target_state.value, summary_json, error_code, now, operation_id),
                )
                conn.execute(
                    """
                    INSERT INTO synthetic_audit_events (operation_id, from_state, to_state, event_type, detail, created_at_utc)
                    VALUES (?, ?, ?, 'STATE_TRANSITION', ?, ?)
                    """,
                    (operation_id, cur_state.value, target_state.value, detail, now),
                )
                if simulate_failure_after_update:
                    raise RuntimeError("Simulated mid-transaction failure triggering rollback")
                updated = conn.execute(
                    "SELECT * FROM synthetic_operations WHERE operation_id = ?",
                    (operation_id,),
                ).fetchone()
                conn.execute("COMMIT")
                return self._row_to_record(updated)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def get_operation(self, operation_id: str) -> LedgerOperationRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM synthetic_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_audit_events(self, operation_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT event_id, operation_id, from_state, to_state, event_type, detail, created_at_utc FROM synthetic_audit_events WHERE operation_id = ? ORDER BY event_id ASC",
                (operation_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_capacity_usage(self) -> dict[str, int]:
        with self._connect() as conn:
            used = self._consumed_capacity(conn)
        return {"max_capacity": self.max_capacity, "used": used, "remaining": max(0, self.max_capacity - used)}
