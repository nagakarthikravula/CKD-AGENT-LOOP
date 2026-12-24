"""Trusted host-side atomic single-run reservation and lifecycle ledger for Stage 4.2.D.1 ADD-01.

Addresses M1-P4-028 & M1-P4-029:
- Strict separation between explicit provisioning (`initialize_trusted_reservation_ledger`)
  and runtime verification opening (`ExecutionReservationLedger`, fail-closed on missing,
  uninitialized, mismatched `store_id`/`ledger_domain`, symlink/reparse, or SQLite corruption).
- Pre-create durable intent persistence (`mark_creation_pending` -> state `CREATION_PENDING`,
  unique `container_name`, `creation_attempted=1`, `expected_image_id`) BEFORE `docker create`.
- Safe reconciliation for missing stored `container_id`: never infers `NO_CONTAINER_CREATED`
  from missing ID alone; delegates to verified Docker identity inspection/cleanup and keeps
  unknown outcomes in `INTERRUPTED_OR_UNKNOWN` / `CLEANUP_STATE_UNKNOWN` without restoring approval.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import stat
from pathlib import Path
from typing import Any, Callable

from ml.data_errors import DataErrorCode, DataPipelineError

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{2,127}$")
_CONTAINER_ID_RE = re.compile(r"^[0-9a-f]{12,64}$")
_IMG_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

TERMINAL_STATES: frozenset[str] = frozenset({"COMPLETED", "FAILED", "INTERRUPTED_OR_UNKNOWN"})
ACTIVE_STATES: frozenset[str] = frozenset({"RESERVED", "CREATION_PENDING", "EXECUTING"})
ALL_RESERVATION_STATES: frozenset[str] = TERMINAL_STATES | ACTIVE_STATES


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Invalid {label} format.")
    return value


def _check_safe_ledger_path(db_path: Path) -> None:
    if not isinstance(db_path, Path) or not db_path.is_absolute():
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Ledger db_path must be an absolute Path.")
    for anc in (db_path, *db_path.parents):
        if len(anc.parts) <= 1:
            break
        if anc.is_symlink():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Symlinked ledger path or ancestor rejected.")
        if anc.exists():
            try:
                st = os.lstat(anc)
            except OSError:
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to inspect ledger ancestor.") from None
            if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400):
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Reparse point ledger path rejected.")


def initialize_trusted_reservation_ledger(
    db_path: Path,
    *,
    store_id: str,
    ledger_domain: str = "SYNTHETIC_D1_LEDGER",
) -> dict[str, Any]:
    """Explicitly provision a new trusted reservation ledger DB (refuses existing/corrupt targets)."""
    _validate_id(store_id, "store_id")
    _validate_id(ledger_domain, "ledger_domain")
    _check_safe_ledger_path(db_path)
    if db_path.exists() or db_path.is_symlink():
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Refusing to initialize over an existing reservation ledger path.",
        )
    db_path.parent.mkdir(parents=True, exist_ok=True)
    now = _utc_now_iso()
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    except sqlite3.Error:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed creating trusted reservation ledger.") from None
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            CREATE TABLE ledger_metadata (
                singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                store_id TEXT NOT NULL,
                ledger_domain TEXT NOT NULL,
                schema_version TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO ledger_metadata (singleton_id, store_id, ledger_domain, schema_version, created_at_utc)
            VALUES (1, ?, ?, '4.2.d1-add01', ?)
            """,
            (store_id, ledger_domain, now),
        )
        conn.execute(
            """
            CREATE TABLE execution_reservations (
                approval_id TEXT PRIMARY KEY NOT NULL,
                verification_run_id TEXT UNIQUE NOT NULL,
                execution_scope TEXT NOT NULL,
                approval_sha256 TEXT NOT NULL,
                expected_image_id TEXT,
                state TEXT NOT NULL CHECK (
                    state IN ('RESERVED', 'CREATION_PENDING', 'EXECUTING', 'COMPLETED', 'FAILED', 'INTERRUPTED_OR_UNKNOWN')
                ),
                creation_attempted INTEGER NOT NULL DEFAULT 0 CHECK (creation_attempted IN (0, 1)),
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
        return {"store_id": store_id, "ledger_domain": ledger_domain, "db_path": str(db_path), "created_at_utc": now}
    except sqlite3.Error:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed provisioning reservation ledger schema.") from None
    finally:
        conn.close()


class ExecutionReservationLedger:
    """Transactional host-side reservation and lifecycle ledger (fail-closed on missing/corrupt store)."""

    def __init__(
        self,
        db_path: Path,
        *,
        expected_store_id: str | None = None,
        expected_domain: str | None = None,
    ) -> None:
        _check_safe_ledger_path(db_path)
        if not db_path.exists():
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Trusted reservation ledger does not exist (refusing automatic creation).",
            )
        try:
            st = os.lstat(db_path)
        except OSError:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to inspect trusted reservation ledger.") from None
        if not stat.S_ISREG(st.st_mode) or int(getattr(st, "st_nlink", 1)) > 1 or int(st.st_size) == 0:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Reservation ledger must be an initialized, non-empty regular file without hardlinks.",
            )
        self.db_path = db_path
        self.expected_store_id = expected_store_id
        self.expected_domain = expected_domain
        self.store_identity = self._verify_existing_store()

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("PRAGMA journal_mode = DELETE")
            return conn
        except sqlite3.Error:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to open reservation ledger.") from None

    def _verify_existing_store(self) -> dict[str, str]:
        conn = self._connect()
        try:
            qc = conn.execute("PRAGMA quick_check").fetchone()
            if qc is None or qc[0] != "ok":
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Reservation ledger failed integrity check.")
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if not {"ledger_metadata", "execution_reservations"} <= tables:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_DENIED,
                    "Reservation ledger lacks required metadata or reservation tables.",
                )
            row = conn.execute(
                "SELECT store_id, ledger_domain, schema_version FROM ledger_metadata WHERE singleton_id = 1"
            ).fetchone()
            if row is None or row[2] != "4.2.d1-add01":
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid reservation ledger metadata.")
            store_id, ledger_domain, schema_version = str(row[0]), str(row[1]), str(row[2])
            if self.expected_store_id is not None and store_id != self.expected_store_id:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_DENIED,
                    "Reservation ledger store_id mismatches trusted authority binding.",
                )
            if self.expected_domain is not None and ledger_domain != self.expected_domain:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_DENIED,
                    "Reservation ledger domain mismatches execution domain.",
                )
            return {"store_id": store_id, "ledger_domain": ledger_domain, "schema_version": schema_version}
        except DataPipelineError:
            raise
        except sqlite3.Error:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Corrupted or unreadable reservation ledger.") from None
        finally:
            conn.close()

    def reserve_execution(
        self,
        *,
        approval_id: str,
        verification_run_id: str,
        execution_scope: str,
        approval_sha256: str,
        expected_image_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically reserve an execution approval for at most ONE run across concurrent processes."""
        _validate_id(approval_id, "approval_id")
        _validate_id(verification_run_id, "verification_run_id")
        if expected_image_id is not None and not _IMG_ID_RE.fullmatch(expected_image_id):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected_image_id for reservation.")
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
                    expected_image_id, state, creation_attempted, reserved_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, 'RESERVED', 0, ?, ?)
                """,
                (approval_id, verification_run_id, execution_scope, approval_sha256, expected_image_id, now, now),
            )
            conn.execute("COMMIT")
            return {
                "approval_id": approval_id,
                "verification_run_id": verification_run_id,
                "execution_scope": execution_scope,
                "expected_image_id": expected_image_id,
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
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Reservation persistence failure (fail closed).") from None
        finally:
            conn.close()

    def mark_creation_pending(
        self,
        *,
        approval_id: str,
        verification_run_id: str,
        container_name: str,
        expected_image_id: str,
    ) -> None:
        """Persist container creation intent & correlation name durably BEFORE invoking `docker create` (M1-P4-029)."""
        _validate_id(container_name, "container_name")
        if not _IMG_ID_RE.fullmatch(expected_image_id):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected_image_id.")
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT state, creation_attempted, expected_image_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            ).fetchone()
            if row is None or row[0] != "RESERVED" or int(row[1]) != 0:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid reservation state for CREATION_PENDING.")
            if row[2] is not None and row[2] != expected_image_id:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "expected_image_id mismatches reserved identity.")
            conn.execute(
                """
                UPDATE execution_reservations
                SET state = 'CREATION_PENDING', creation_attempted = 1, container_name = ?,
                    expected_image_id = ?, updated_at_utc = ?
                WHERE approval_id = ? AND verification_run_id = ?
                """,
                (container_name, expected_image_id, now, approval_id, verification_run_id),
            )
            conn.execute("COMMIT")
        except DataPipelineError:
            raise
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed persisting pre-create intent.") from None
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
            row = conn.execute(
                "SELECT state, container_id, container_name FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            ).fetchone()
            if row is None or row[0] not in ("RESERVED", "CREATION_PENDING") or row[1] is not None:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid reservation state for container binding.")
            if row[2] is not None and row[2] != container_name:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Bound container_name mismatches CREATION_PENDING intent.")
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
            row = conn.execute(
                "SELECT state, container_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            ).fetchone()
            if row is None or row[0] not in ("RESERVED", "CREATION_PENDING") or not row[1]:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Cannot transition to EXECUTING without bound container_id.")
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
        container_id: str | None = None,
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
            row = conn.execute(
                "SELECT state, container_id FROM execution_reservations WHERE approval_id = ? AND verification_run_id = ?",
                (approval_id, verification_run_id),
            ).fetchone()
            if row is None or row[0] not in ACTIVE_STATES:
                conn.execute("ROLLBACK")
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Cannot finalize non-active reservation.")
            eff_cid = row[1] or container_id
            conn.execute(
                """
                UPDATE execution_reservations
                SET state = ?, container_id = ?, cleanup_state = ?, result_sha256 = ?, error_code = ?, updated_at_utc = ?
                WHERE approval_id = ?
                """,
                (terminal_state, eff_cid, cleanup_state, result_sha256, error_code, now, approval_id),
            )
            conn.execute("COMMIT")
            return {
                "approval_id": approval_id,
                "verification_run_id": verification_run_id,
                "state": terminal_state,
                "cleanup_state": cleanup_state,
                "container_id": eff_cid,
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
            row = conn.execute(
                """
                SELECT approval_id, verification_run_id, execution_scope, approval_sha256, expected_image_id,
                       state, creation_attempted, container_id, container_name, cleanup_state,
                       result_sha256, error_code, reserved_at_utc, updated_at_utc
                FROM execution_reservations WHERE approval_id = ?
                """,
                (approval_id,),
            ).fetchone()
            if row is None:
                return None
            keys = (
                "approval_id", "verification_run_id", "execution_scope", "approval_sha256", "expected_image_id",
                "state", "creation_attempted", "container_id", "container_name", "cleanup_state",
                "result_sha256", "error_code", "reserved_at_utc", "updated_at_utc",
            )
            rec = dict(zip(keys, row))
            rec["creation_attempted"] = bool(rec["creation_attempted"])
            return rec
        except sqlite3.Error:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed querying reservation ledger.") from None
        finally:
            conn.close()

    def reconcile_interrupted(
        self,
        *,
        approval_id: str,
        container_cleanup_fn: Callable[[str], dict[str, Any]],
        container_reconcile_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Reconcile an active RESERVED/CREATION_PENDING/EXECUTING entry without ever inferring absence from missing ID alone."""
        rec = self.get_record(approval_id)
        if rec is None:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Unknown approval_id for reconciliation.")
        if rec["state"] in TERMINAL_STATES:
            return rec

        cid = rec.get("container_id")
        recovered_cid: str | None = None
        if cid:
            try:
                cleanup_info = container_cleanup_fn(cid)
                cstate = str(cleanup_info.get("cleanup_state", "CLEANUP_STATE_UNKNOWN"))
            except Exception:
                cstate = "CLEANUP_STATE_UNKNOWN"
        elif rec["state"] == "RESERVED" and not rec.get("creation_attempted"):
            # Creation was never attempted; positive local DB proof that creation did not start
            cstate = "NO_CONTAINER_CREATED"
        else:
            # CREATION_PENDING / missing ID when creation was attempted: MUST inspect via correlation identity!
            if container_reconcile_fn is None:
                cstate = "CLEANUP_STATE_UNKNOWN"
            else:
                try:
                    rec_info = container_reconcile_fn(rec)
                    cstate = str(rec_info.get("cleanup_state", "CLEANUP_STATE_UNKNOWN"))
                    rcid = rec_info.get("container_id")
                    if isinstance(rcid, str) and _CONTAINER_ID_RE.fullmatch(rcid):
                        recovered_cid = rcid
                except Exception:
                    cstate = "CLEANUP_STATE_UNKNOWN"

        return self.finalize_execution(
            approval_id=rec["approval_id"],
            verification_run_id=rec["verification_run_id"],
            terminal_state="INTERRUPTED_OR_UNKNOWN",
            cleanup_state=cstate,
            error_code="RECONCILED_INTERRUPTED",
            container_id=recovered_cid,
        )
