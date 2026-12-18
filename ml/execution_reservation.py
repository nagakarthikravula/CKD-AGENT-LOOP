"""Atomic host-side SQLite single-run execution reservation and interruption reconciliation ledger (Stage 4.2.D.1).

Lifecycle state machine:
    PROPOSED -> APPROVED -> RESERVED -> EXECUTING -> COMPLETED | FAILED | INTERRUPTED_OR_UNKNOWN

Security properties and documented assumptions:
- Uses Python standard-library `sqlite3` with explicit `BEGIN IMMEDIATE` transactions,
  `PRAGMA synchronous=FULL`, `PRAGMA busy_timeout=5000`, and UNIQUE constraints on
  `approval_id` and `verification_run_id` so concurrent processes cannot both reserve
  the same approval, and consumed/failed/interrupted approvals cannot be reused.
- Trusted computing base: assumes trusted host operator / OS permissions protect the
  SQLite ledger path outside any container mount (`/app` never receives the ledger).
- Does NOT claim tamper-resistance against an unrestricted host administrator or
  filesystem rollback outside the OS trust boundary.
"""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
from pathlib import Path
from typing import Any

from ml.data_errors import DataErrorCode, DataPipelineError

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
_CONTAINER_ID_RE = re.compile(r"^[0-9a-f]{12,64}$")

TERMINAL_STATES: frozenset[str] = frozenset({"COMPLETED", "FAILED", "INTERRUPTED_OR_UNKNOWN"})
ACTIVE_STATES: frozenset[str] = frozenset({"RESERVED", "EXECUTING"})


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Invalid {label} format.")
    return value


class ExecutionReservationLedger:
    """Transactional host-side reservation and lifecycle ledger backed by SQLite."""

    def __init__(self, db_path: Path) -> None:
        if not isinstance(db_path, Path) or not db_path.is_absolute():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Ledger db_path must be an absolute Path.")
        if db_path.is_symlink():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Symlinked reservation ledger path rejected.")
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("PRAGMA journal_mode = DELETE")
            return conn
        except sqlite3.Error:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to open reservation ledger.") from None

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_reservations (
                    approval_id TEXT PRIMARY KEY NOT NULL,
                    verification_run_id TEXT UNIQUE NOT NULL,
                    execution_scope TEXT NOT NULL,
                    approval_sha256 TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (
                        state IN ('RESERVED', 'EXECUTING', 'COMPLETED', 'FAILED', 'INTERRUPTED_OR_UNKNOWN')
                    ),
                    container_id TEXT,
                    container_name TEXT,
                    cleanup_state TEXT,
                    result_sha256 TEXT,
                    error_code TEXT,
                    reserved_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                )
                """
            )
            conn.execute("COMMIT")
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed initializing reservation ledger schema.") from None
        finally:
            conn.close()

    def reserve_execution(
        self,
        *,
        approval_id: str,
        verification_run_id: str,
        execution_scope: str,
        approval_sha256: str,
    ) -> dict[str, Any]:
        """Atomically reserve an execution approval for at most ONE run across concurrent processes."""
        _validate_id(approval_id, "approval_id")
        _validate_id(verification_run_id, "verification_run_id")
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT state, verification_run_id FROM execution_reservations WHERE approval_id = ? OR verification_run_id = ?",
                (approval_id, verification_run_id),
            )
            existing = cur.fetchone()
            if existing is not None:
                conn.execute("ROLLBACK")
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_DENIED,
                    f"Approval or execution ID already reserved/consumed (state={existing[0]}).",
                )
            conn.execute(
                """
                INSERT INTO execution_reservations (
                    approval_id, verification_run_id, execution_scope, approval_sha256,
                    state, reserved_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, 'RESERVED', ?, ?)
                """,
                (approval_id, verification_run_id, execution_scope, approval_sha256, now, now),
            )
            conn.execute("COMMIT")
            return {
                "approval_id": approval_id,
                "verification_run_id": verification_run_id,
                "execution_scope": execution_scope,
                "state": "RESERVED",
                "reserved_at_utc": now,
            }
        except DataPipelineError:
            raise
        except sqlite3.IntegrityError:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Concurrent or duplicate reservation conflict rejected atomically.",
            ) from None
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Reservation persistence failure (fail closed).",
            ) from None
        finally:
            conn.close()

    def bind_container(
        self,
        *,
        approval_id: str,
        verification_run_id: str,
        container_id: str,
        container_name: str,
    ) -> None:
        if not isinstance(container_id, str) or not _CONTAINER_ID_RE.fullmatch(container_id):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid container_id for binding.")
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT state, container_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            )
            row = cur.fetchone()
            if row is None or row[0] != "RESERVED" or row[1] is not None:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid reservation state for container binding.")
            conn.execute(
                "UPDATE execution_reservations SET container_id = ?, container_name = ?, updated_at_utc = ? WHERE approval_id = ?",
                (container_id, container_name, now, approval_id),
            )
            conn.execute("COMMIT")
        except DataPipelineError:
            raise
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed persisting container binding.") from None
        finally:
            conn.close()

    def mark_executing(self, *, approval_id: str, verification_run_id: str) -> None:
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT state, container_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            )
            row = cur.fetchone()
            if row is None or row[0] != "RESERVED" or not row[1]:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Cannot transition to EXECUTING without bound RESERVED state.")
            conn.execute(
                "UPDATE execution_reservations SET state = 'EXECUTING', updated_at_utc = ? WHERE approval_id = ?",
                (now, approval_id),
            )
            conn.execute("COMMIT")
        except DataPipelineError:
            raise
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed persisting EXECUTING transition.") from None
        finally:
            conn.close()

    def finalize_execution(
        self,
        *,
        approval_id: str,
        verification_run_id: str,
        terminal_state: str,
        cleanup_state: str | None = None,
        result_sha256: str | None = None,
        error_code: str | None = None,
    ) -> dict[str, Any]:
        if terminal_state not in TERMINAL_STATES:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid terminal reservation state.")
        if terminal_state == "COMPLETED" and cleanup_state != "REMOVED_VERIFIED":
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "COMPLETED execution state requires REMOVED_VERIFIED container cleanup.",
            )
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT state, container_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            )
            row = cur.fetchone()
            if row is None or row[0] not in ACTIVE_STATES:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Cannot finalize non-active reservation.")
            conn.execute(
                """
                UPDATE execution_reservations
                SET state = ?, cleanup_state = ?, result_sha256 = ?, error_code = ?, updated_at_utc = ?
                WHERE approval_id = ?
                """,
                (terminal_state, cleanup_state, result_sha256, error_code, now, approval_id),
            )
            conn.execute("COMMIT")
            return {
                "approval_id": approval_id,
                "verification_run_id": verification_run_id,
                "state": terminal_state,
                "cleanup_state": cleanup_state,
                "container_id": row[1],
                "updated_at_utc": now,
            }
        except DataPipelineError:
            raise
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed finalizing execution outcome in ledger.") from None
        finally:
            conn.close()

    def get_record(self, approval_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            cur = conn.execute(
                """
                SELECT approval_id, verification_run_id, execution_scope, approval_sha256,
                       state, container_id, container_name, cleanup_state, result_sha256,
                       error_code, reserved_at_utc, updated_at_utc
                FROM execution_reservations WHERE approval_id = ?
                """,
                (approval_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            keys = (
                "approval_id", "verification_run_id", "execution_scope", "approval_sha256",
                "state", "container_id", "container_name", "cleanup_state", "result_sha256",
                "error_code", "reserved_at_utc", "updated_at_utc",
            )
            return dict(zip(keys, row))
        except sqlite3.Error:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed querying reservation ledger.") from None
        finally:
            conn.close()

    def reconcile_interrupted(
        self,
        *,
        approval_id: str,
        container_cleanup_fn: Any,
    ) -> dict[str, Any]:
        """Reconcile an active RESERVED/EXECUTING entry without ever restoring its approval for reuse."""
        rec = self.get_record(approval_id)
        if rec is None:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Unknown approval_id for reconciliation.")
        if rec["state"] in TERMINAL_STATES:
            return rec

        cid = rec.get("container_id")
        if cid:
            cleanup_info = container_cleanup_fn(cid)
            cstate = str(cleanup_info.get("cleanup_state", "CLEANUP_STATE_UNKNOWN"))
        else:
            cstate = "NO_CONTAINER_CREATED"

        return self.finalize_execution(
            approval_id=rec["approval_id"],
            verification_run_id=rec["verification_run_id"],
            terminal_state="INTERRUPTED_OR_UNKNOWN",
            cleanup_state=cstate,
            error_code="RECONCILED_INTERRUPTED",
        )
