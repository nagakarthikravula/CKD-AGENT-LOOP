"""SQLite storage backend for Phase 5 persistent campaign registry."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from agent.config import ExecutionMode
from agent.errors import PersistenceError
from agent.registry_models import (
    AttemptState,
    CampaignRecord,
    CampaignState,
    ControllerLeaseRecord,
    DuplicateProposalRecord,
    ExecutionAttemptRecord,
    ExperimentCategory,
    LogicalExperimentRecord,
    LogicalExperimentState,
    REGISTRY_SCHEMA_VERSION,
    RegistryEventRecord,
    RetryClassification,
    SUPPORTED_MIGRATABLE_SCHEMA_VERSIONS,
    SessionRecord,
    SessionStatus,
)
from shared.schemas import CandidateExecutionStatus, StructuredError
from agent.mock_contracts import MockJudgeVerdict


_REQUIRED_BASE_TABLES: frozenset[str] = frozenset({
    "schema_metadata",
    "campaigns",
    "sessions",
    "logical_experiments",
    "execution_attempts",
    "events",
    "duplicate_proposals",
})

_REQUIRED_OPTUNA_TABLES: frozenset[str] = frozenset({
    "optuna_studies",
    "optuna_trial_bindings",
})

_REQUIRED_V1_2_TABLES: frozenset[str] = _REQUIRED_OPTUNA_TABLES | frozenset({
    "controller_leases",
    "feedback_decisions",
    "closure_records",
})

_REQUIRED_V1_3_TABLES: frozenset[str] = _REQUIRED_V1_2_TABLES | frozenset({
    "selection_evidence_sets",
    "synthetic_validation_feedback",
    "selection_decisions",
    "frozen_champions",
})

_REQUIRED_V1_4_TABLES: frozenset[str] = _REQUIRED_V1_3_TABLES | frozenset({
    "expected_evaluation_plans",
})

_REQUIRED_V1_5_TABLES: frozenset[str] = _REQUIRED_V1_4_TABLES | frozenset({
    "synthetic_final_authorizations",
    "synthetic_holdout_allowances",
    "synthetic_final_operations",
    "synthetic_final_private_results",
    "synthetic_final_public_results",
    "mock_approved_references",
    "synthetic_final_decisions",
})

_REQUIRED_V1_6_TABLES: frozenset[str] = _REQUIRED_V1_5_TABLES | frozenset({
    "synthetic_holdout_registry",
    "synthetic_holdout_aliases",
    "synthetic_final_execution_claims",
    "synthetic_final_quarantined_evidence",
})

_REQUIRED_TABLES: frozenset[str] = _REQUIRED_BASE_TABLES | _REQUIRED_V1_6_TABLES


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""

    return datetime.now(timezone.utc).isoformat()


class SqliteCampaignRegistry:
    """Local SQLite store with explicit WAL initialization, foreign keys, and BEGIN IMMEDIATE transactions.

    Note: WAL mode assumes local filesystem semantics and is not safe across arbitrary network shares.
    """

    def __init__(
        self,
        db_path: Path | str,
        *,
        busy_timeout_ms: int = 5000,
    ) -> None:
        self.db_path = Path(db_path)
        self.busy_timeout_ms = busy_timeout_ms

    def _open_connection(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=max(0.1, self.busy_timeout_ms / 1000.0),
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)};")
            return conn
        except sqlite3.Error as exc:
            raise PersistenceError(
                f"Failed to open SQLite registry connection ({type(exc).__name__})"
            ) from exc

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        if not self.db_path.is_file():
            raise PersistenceError("SQLite campaign database does not exist")
        conn = self._open_connection()
        try:
            self._verify_schema_loaded(conn)
            yield conn
        except PersistenceError:
            raise
        except sqlite3.Error as exc:
            raise PersistenceError(
                f"SQLite read operation failed ({type(exc).__name__})"
            ) from exc
        finally:
            conn.close()

    @contextmanager
    def write_transaction(self) -> Iterator[sqlite3.Connection]:
        if not self.db_path.is_file():
            raise PersistenceError("SQLite campaign database does not exist")
        conn = self._open_connection()
        began = False
        try:
            self._verify_schema_loaded(conn)
            conn.execute("BEGIN IMMEDIATE;")
            began = True
            yield conn
            conn.execute("COMMIT;")
        except PersistenceError:
            if began:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.Error:
                    pass
            raise
        except sqlite3.Error as exc:
            if began:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.Error:
                    pass
            raise PersistenceError(
                f"SQLite write transaction failed ({type(exc).__name__})"
            ) from exc
        except Exception:
            if began:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.Error:
                    pass
            raise
        finally:
            conn.close()

    def _verify_schema_loaded(self, conn: sqlite3.Connection, *, require_latest: bool = True) -> str:
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        except sqlite3.DatabaseError as exc:
            raise PersistenceError(
                f"Database file is corrupted or invalid ({type(exc).__name__})"
            ) from exc
        existing_tables = {row["name"] for row in rows}
        if not _REQUIRED_BASE_TABLES.issubset(existing_tables):
            missing = sorted(_REQUIRED_BASE_TABLES - existing_tables)
            raise PersistenceError(
                f"Database schema incomplete or uninitialized; missing tables: {missing}"
            )
        meta_row = conn.execute(
            "SELECT value FROM schema_metadata WHERE key='schema_version';"
        ).fetchone()
        if meta_row is None:
            raise PersistenceError("Database schema_metadata missing 'schema_version'")
        ver = meta_row["value"]
        if ver not in SUPPORTED_MIGRATABLE_SCHEMA_VERSIONS:
            raise PersistenceError(
                f"Unsupported registry schema_version {ver!r}; expected {REGISTRY_SCHEMA_VERSION!r}"
            )
        if ver == "1.1.0" and not _REQUIRED_OPTUNA_TABLES.issubset(existing_tables):
            missing_opt = sorted(_REQUIRED_OPTUNA_TABLES - existing_tables)
            raise PersistenceError(
                f"Database v1.1.0 incomplete; missing tables: {missing_opt}"
            )
        if ver == "1.2.0" and not _REQUIRED_V1_2_TABLES.issubset(existing_tables):
            missing_v12 = sorted(_REQUIRED_V1_2_TABLES - existing_tables)
            raise PersistenceError(
                f"Database v1.2.0 incomplete; missing tables: {missing_v12}"
            )
        if ver == "1.3.0" and not _REQUIRED_V1_3_TABLES.issubset(existing_tables):
            missing_v13 = sorted(_REQUIRED_V1_3_TABLES - existing_tables)
            raise PersistenceError(
                f"Database v1.3.0 incomplete; missing tables: {missing_v13}"
            )
        if ver == "1.4.0" and not _REQUIRED_V1_4_TABLES.issubset(existing_tables):
            missing_v14 = sorted(_REQUIRED_V1_4_TABLES - existing_tables)
            raise PersistenceError(
                f"Database v1.4.0 incomplete; missing tables: {missing_v14}"
            )
        if ver == "1.5.0" and not _REQUIRED_V1_5_TABLES.issubset(existing_tables):
            missing_v15 = sorted(_REQUIRED_V1_5_TABLES - existing_tables)
            raise PersistenceError(
                f"Database v1.5.0 incomplete; missing tables: {missing_v15}"
            )
        if ver == REGISTRY_SCHEMA_VERSION:
            if not _REQUIRED_V1_6_TABLES.issubset(existing_tables):
                missing_v16 = sorted(_REQUIRED_V1_6_TABLES - existing_tables)
                raise PersistenceError(
                    f"Database v{REGISTRY_SCHEMA_VERSION} incomplete; missing tables: {missing_v16}"
                )
            allow_cols = {r["name"] for r in conn.execute("PRAGMA table_info(synthetic_holdout_allowances);").fetchall()}
            op_cols = {r["name"] for r in conn.execute("PRAGMA table_info(synthetic_final_operations);").fetchall()}
            if not {"canonical_holdout_id", "synthetic_dataset_lineage", "historical_unverified"}.issubset(allow_cols):
                raise PersistenceError(
                    f"Database v{REGISTRY_SCHEMA_VERSION} incomplete; synthetic_holdout_allowances missing v1.6 columns"
                )
            if not {"active_owner_token", "fencing_token", "claim_state", "heartbeat_at_utc", "lease_expires_at_utc"}.issubset(op_cols):
                raise PersistenceError(
                    f"Database v{REGISTRY_SCHEMA_VERSION} incomplete; synthetic_final_operations missing v1.6 columns"
                )
        if require_latest and ver != REGISTRY_SCHEMA_VERSION:
            raise PersistenceError(
                f"Database schema_version {ver!r} requires initialize() migration to {REGISTRY_SCHEMA_VERSION!r}"
            )
        return ver

    @staticmethod
    def _v1_2_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS controller_leases (
                campaign_id TEXT PRIMARY KEY REFERENCES campaigns(campaign_id),
                owner_token TEXT NOT NULL,
                run_id TEXT NOT NULL,
                host_pid INTEGER NOT NULL CHECK(host_pid >= 1),
                fencing_token INTEGER NOT NULL CHECK(fencing_token >= 1),
                lease_state TEXT NOT NULL CHECK(lease_state IN ('ACTIVE', 'RELEASED')),
                acquired_at_utc TEXT NOT NULL,
                heartbeat_at_utc TEXT NOT NULL,
                expires_at_utc TEXT NOT NULL,
                released_at_utc TEXT
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS feedback_decisions (
                decision_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                evidence_key TEXT NOT NULL,
                evidence_digest TEXT NOT NULL,
                feedback_category TEXT NOT NULL,
                action TEXT NOT NULL,
                reason_code TEXT NOT NULL,
                policy_version TEXT NOT NULL,
                experiment_id TEXT,
                attempt INTEGER,
                optuna_trial_number INTEGER,
                operator_intervention_required INTEGER NOT NULL CHECK(operator_intervention_required IN (0, 1)),
                scientific_proposal_permitted INTEGER NOT NULL CHECK(scientific_proposal_permitted IN (0, 1)),
                retry_permitted INTEGER NOT NULL CHECK(retry_permitted IN (0, 1)),
                decision_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                UNIQUE(campaign_id, evidence_key)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS closure_records (
                campaign_id TEXT PRIMARY KEY REFERENCES campaigns(campaign_id),
                closure_id TEXT NOT NULL UNIQUE,
                policy_sha256 TEXT NOT NULL,
                dataset_fingerprint TEXT NOT NULL,
                split_manifest_id TEXT NOT NULL,
                study_name TEXT,
                close_reason TEXT NOT NULL,
                closed_at_utc TEXT NOT NULL,
                baseline_status TEXT NOT NULL,
                record_json TEXT NOT NULL
            );
            """,
        )

    @staticmethod
    def _v1_3_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS selection_evidence_sets (
                campaign_id TEXT PRIMARY KEY REFERENCES campaigns(campaign_id),
                evidence_set_id TEXT NOT NULL UNIQUE,
                handover_package_id TEXT NOT NULL,
                handover_digest TEXT NOT NULL,
                closure_id TEXT NOT NULL,
                expected_experiment_ids_json TEXT NOT NULL,
                is_closed INTEGER NOT NULL DEFAULT 0 CHECK(is_closed IN (0, 1)),
                closed_at_utc TEXT,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_validation_feedback (
                validation_eval_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                experiment_id TEXT NOT NULL,
                attempt INTEGER NOT NULL CHECK(attempt >= 1),
                artifact_id TEXT NOT NULL,
                artifact_sha256 TEXT NOT NULL,
                provenance_sha256 TEXT NOT NULL,
                handover_digest TEXT NOT NULL,
                feedback_evidence_digest TEXT NOT NULL,
                evaluation_status TEXT NOT NULL,
                verdict TEXT NOT NULL,
                eligible_indication INTEGER NOT NULL CHECK(eligible_indication IN (0, 1)),
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                UNIQUE(campaign_id, experiment_id, attempt, handover_digest),
                FOREIGN KEY(campaign_id, experiment_id)
                    REFERENCES logical_experiments(campaign_id, experiment_id)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS selection_decisions (
                selection_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                evidence_set_id TEXT NOT NULL REFERENCES selection_evidence_sets(evidence_set_id),
                handover_digest TEXT NOT NULL,
                selection_policy_version TEXT NOT NULL,
                selection_outcome TEXT NOT NULL,
                selected_experiment_id TEXT,
                selection_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                UNIQUE(campaign_id, evidence_set_id, handover_digest, selection_policy_version)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS frozen_champions (
                freeze_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                selection_id TEXT NOT NULL REFERENCES selection_decisions(selection_id),
                selected_experiment_id TEXT NOT NULL,
                selected_attempt INTEGER NOT NULL CHECK(selected_attempt >= 1),
                artifact_id TEXT NOT NULL,
                artifact_sha256 TEXT NOT NULL,
                provenance_sha256 TEXT NOT NULL,
                handover_digest TEXT NOT NULL,
                freeze_digest TEXT NOT NULL,
                frozen_at_utc TEXT NOT NULL,
                record_json TEXT NOT NULL,
                FOREIGN KEY(campaign_id, selected_experiment_id)
                    REFERENCES logical_experiments(campaign_id, experiment_id)
            );
            """,
        )

    @staticmethod
    def _v1_4_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS expected_evaluation_plans (
                plan_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                handover_package_id TEXT NOT NULL,
                handover_digest TEXT NOT NULL,
                closure_id TEXT NOT NULL,
                dataset_fingerprint TEXT NOT NULL,
                split_manifest_id TEXT NOT NULL,
                selection_policy_version TEXT NOT NULL,
                synthetic_validation_policy_version TEXT NOT NULL,
                evaluation_membership_policy_version TEXT NOT NULL,
                baseline_experiment_id TEXT NOT NULL,
                expected_experiment_ids_json TEXT NOT NULL,
                plan_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            """,
        )

    @staticmethod
    def _v1_5_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_authorizations (
                authorization_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                freeze_digest TEXT NOT NULL,
                allowance_key TEXT NOT NULL,
                synthetic_holdout_id TEXT NOT NULL,
                synthetic_final_protocol_version TEXT NOT NULL,
                synthetic_final_policy_version TEXT NOT NULL,
                operator_id TEXT NOT NULL,
                authorization_state TEXT NOT NULL CHECK(authorization_state IN ('ISSUED', 'RESERVED', 'CONSUMED', 'REVOKED')),
                authorization_intent_digest TEXT NOT NULL,
                authorization_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_final_auth_campaign
            ON synthetic_final_authorizations(campaign_id)
            WHERE authorization_state != 'REVOKED';
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_holdout_allowances (
                allowance_key TEXT PRIMARY KEY,
                synthetic_holdout_id TEXT NOT NULL UNIQUE,
                allowance_namespace_digest TEXT NOT NULL,
                allowance_status TEXT NOT NULL CHECK(allowance_status IN ('RESERVED', 'CONSUMED', 'UNCERTAIN_LOCKED')),
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                authorization_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_authorizations(authorization_id),
                evaluation_op_id TEXT NOT NULL UNIQUE,
                request_digest TEXT NOT NULL,
                frozen_champion_digest TEXT NOT NULL,
                synthetic_final_protocol_version TEXT NOT NULL,
                synthetic_final_policy_version TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_operations (
                evaluation_op_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                authorization_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_authorizations(authorization_id),
                allowance_key TEXT NOT NULL UNIQUE REFERENCES synthetic_holdout_allowances(allowance_key),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                request_digest TEXT NOT NULL,
                reservation_digest TEXT NOT NULL,
                execution_status TEXT NOT NULL CHECK(execution_status IN ('RESERVED', 'RUNNING', 'COMPLETED', 'FAILED', 'INTERRUPTED_OR_UNKNOWN')),
                invocation_count INTEGER NOT NULL DEFAULT 0 CHECK(invocation_count >= 0 AND invocation_count <= 1),
                request_json TEXT NOT NULL,
                reservation_json TEXT NOT NULL,
                error_code TEXT,
                error_summary TEXT,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_private_results (
                private_result_id TEXT PRIMARY KEY,
                evaluation_op_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_operations(evaluation_op_id),
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                authorization_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_authorizations(authorization_id),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                execution_status TEXT NOT NULL CHECK(execution_status IN ('COMPLETED', 'FAILED', 'INTERRUPTED_OR_UNKNOWN')),
                verdict TEXT CHECK(verdict IN ('PASS', 'FAIL', 'INCONCLUSIVE') OR verdict IS NULL),
                private_result_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_public_results (
                public_result_id TEXT PRIMARY KEY,
                evaluation_op_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_operations(evaluation_op_id),
                private_result_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_private_results(private_result_id),
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                execution_status TEXT NOT NULL CHECK(execution_status IN ('COMPLETED', 'FAILED', 'INTERRUPTED_OR_UNKNOWN')),
                verdict TEXT CHECK(verdict IN ('PASS', 'FAIL', 'INCONCLUSIVE') OR verdict IS NULL),
                terminal_outcome TEXT NOT NULL CHECK(terminal_outcome IN ('MOCK_FINAL_APPROVED', 'MOCK_FINAL_REJECTED', 'MOCK_FINAL_INCONCLUSIVE', 'MOCK_FINAL_FAILED', 'MOCK_FINAL_UNKNOWN')),
                private_result_digest TEXT NOT NULL,
                public_result_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS mock_approved_references (
                approval_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                authorization_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_authorizations(authorization_id),
                evaluation_op_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_operations(evaluation_op_id),
                freeze_id TEXT NOT NULL UNIQUE REFERENCES frozen_champions(freeze_id),
                public_result_id TEXT NOT NULL UNIQUE REFERENCES synthetic_final_public_results(public_result_id),
                approval_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                approved_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_decisions (
                decision_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                terminal_state TEXT NOT NULL,
                terminal_outcome TEXT,
                evaluation_op_id TEXT,
                public_result_id TEXT,
                approval_id TEXT,
                decision_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
        )

    @staticmethod
    def _v1_6_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS synthetic_holdout_registry (
                canonical_holdout_id TEXT PRIMARY KEY,
                holdout_id_casefold TEXT NOT NULL UNIQUE,
                synthetic_dataset_lineage TEXT NOT NULL UNIQUE,
                expected_dataset_fingerprint TEXT NOT NULL,
                registered_by_operator_id TEXT NOT NULL,
                registration_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_holdout_aliases (
                alias_label_casefold TEXT PRIMARY KEY,
                alias_label TEXT NOT NULL UNIQUE,
                canonical_holdout_id TEXT NOT NULL REFERENCES synthetic_holdout_registry(canonical_holdout_id),
                registered_by_operator_id TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_execution_claims (
                evaluation_op_id TEXT PRIMARY KEY REFERENCES synthetic_final_operations(evaluation_op_id),
                campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id),
                owner_token TEXT NOT NULL UNIQUE,
                fencing_token INTEGER NOT NULL CHECK(fencing_token >= 1),
                claim_state TEXT NOT NULL CHECK(claim_state IN ('ACTIVE', 'RELEASED', 'FENCED_OUT', 'COMPLETED', 'INTERRUPTED')),
                claimed_at_utc TEXT NOT NULL,
                heartbeat_at_utc TEXT NOT NULL,
                lease_expires_at_utc TEXT NOT NULL,
                operator_inactivity_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(operator_inactivity_confirmed IN (0, 1)),
                inactivity_confirmed_by TEXT,
                inactivity_confirmed_at_utc TEXT,
                inactivity_reason TEXT,
                claim_intent_digest TEXT NOT NULL,
                claim_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS synthetic_final_quarantined_evidence (
                quarantine_id TEXT PRIMARY KEY,
                evaluation_op_id TEXT NOT NULL REFERENCES synthetic_final_operations(evaluation_op_id),
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                authorization_id TEXT NOT NULL REFERENCES synthetic_final_authorizations(authorization_id),
                freeze_id TEXT NOT NULL REFERENCES frozen_champions(freeze_id),
                reason TEXT NOT NULL,
                private_result_digest TEXT NOT NULL,
                record_json TEXT NOT NULL,
                quarantined_at_utc TEXT NOT NULL
            );
            """,
        )

    @staticmethod
    def _ensure_v1_6_columns_in_tx(conn: sqlite3.Connection, *, mark_existing_unverified: bool) -> None:
        allow_cols = {row["name"] for row in conn.execute("PRAGMA table_info(synthetic_holdout_allowances);").fetchall()}
        for col_name, col_def in (
            ("canonical_holdout_id", "TEXT"),
            ("synthetic_dataset_lineage", "TEXT"),
            ("historical_unverified", "INTEGER NOT NULL DEFAULT 0 CHECK(historical_unverified IN (0, 1))"),
        ):
            if col_name not in allow_cols:
                conn.execute(f"ALTER TABLE synthetic_holdout_allowances ADD COLUMN {col_name} {col_def};")

        if mark_existing_unverified:
            conn.execute(
                """
                UPDATE synthetic_holdout_allowances
                SET historical_unverified = 1
                WHERE canonical_holdout_id IS NULL;
                """
            )

        op_cols = {row["name"] for row in conn.execute("PRAGMA table_info(synthetic_final_operations);").fetchall()}
        for col_name, col_def in (
            ("active_owner_token", "TEXT"),
            ("fencing_token", "INTEGER NOT NULL DEFAULT 0 CHECK(fencing_token >= 0)"),
            ("claim_state", "TEXT"),
            ("heartbeat_at_utc", "TEXT"),
            ("lease_expires_at_utc", "TEXT"),
        ):
            if col_name not in op_cols:
                conn.execute(f"ALTER TABLE synthetic_final_operations ADD COLUMN {col_name} {col_def};")

    @staticmethod
    def _build_legacy_1_5_0_inventory_in_tx(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
        """Snapshot exact raw V1 (pre-1.6.0) JSON SHA-256s lacking canonical_holdout_id."""

        import hashlib
        import json as _json

        def _sha(raw: str) -> str:
            return hashlib.sha256(raw.encode("utf-8")).hexdigest()

        inventory: dict[str, dict[str, Any]] = {
            "authorizations": {},
            "operations": {},
            "approved_references": {},
        }
        for row in conn.execute(
            "SELECT authorization_id, campaign_id, record_json FROM synthetic_final_authorizations;"
        ).fetchall():
            try:
                parsed = _json.loads(row["record_json"])
            except Exception:
                continue
            if isinstance(parsed, dict) and "canonical_holdout_id" not in parsed:
                inventory["authorizations"][str(row["authorization_id"])] = {
                    "campaign_id": str(row["campaign_id"]),
                    "record_sha256": _sha(str(row["record_json"])),
                }

        for row in conn.execute(
            "SELECT evaluation_op_id, campaign_id, request_json, reservation_json FROM synthetic_final_operations;"
        ).fetchall():
            try:
                req_d = _json.loads(row["request_json"])
                res_d = _json.loads(row["reservation_json"])
            except Exception:
                continue
            if (
                isinstance(req_d, dict)
                and isinstance(res_d, dict)
                and "canonical_holdout_id" not in req_d
                and "canonical_holdout_id" not in res_d
            ):
                inventory["operations"][str(row["evaluation_op_id"])] = {
                    "campaign_id": str(row["campaign_id"]),
                    "request_sha256": _sha(str(row["request_json"])),
                    "reservation_sha256": _sha(str(row["reservation_json"])),
                }

        for row in conn.execute(
            "SELECT approval_id, campaign_id, record_json FROM mock_approved_references;"
        ).fetchall():
            try:
                parsed = _json.loads(row["record_json"])
            except Exception:
                continue
            if isinstance(parsed, dict) and "canonical_holdout_id" not in parsed:
                inventory["approved_references"][str(row["approval_id"])] = {
                    "campaign_id": str(row["campaign_id"]),
                    "record_sha256": _sha(str(row["record_json"])),
                }
        return inventory

    def _migrate_to_v1_6_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        from_version: str,
        migration_hook: Any | None = None,
    ) -> None:
        now = utc_now_iso()
        if from_version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"):
            self._migrate_to_v1_5_in_tx(
                conn,
                from_version=from_version,
                migration_hook=None,
            )
        for ddl in self._v1_6_ddl_statements():
            conn.execute(ddl)
        self._ensure_v1_6_columns_in_tx(
            conn,
            mark_existing_unverified=(from_version == "1.5.0"),
        )
        legacy_inventory = (
            self._build_legacy_1_5_0_inventory_in_tx(conn)
            if from_version == "1.5.0"
            else {"authorizations": {}, "operations": {}, "approved_references": {}}
        )
        if migration_hook is not None:
            migration_hook(conn)
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("legacy_1_5_0_inventory", json.dumps(legacy_inventory, sort_keys=True)),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("schema_version", REGISTRY_SCHEMA_VERSION),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_from_version", from_version),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_at_utc", now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migration_mode", f"explicit_{from_version}_to_{REGISTRY_SCHEMA_VERSION}_preserve_rows"),
        )

    def _migrate_to_v1_5_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        from_version: str,
        migration_hook: Any | None = None,
    ) -> None:
        now = utc_now_iso()
        if from_version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
            self._migrate_to_v1_4_in_tx(
                conn,
                from_version=from_version,
                migration_hook=None,
            )
        for ddl in self._v1_5_ddl_statements():
            conn.execute(ddl)
        if migration_hook is not None:
            migration_hook(conn)
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("schema_version", REGISTRY_SCHEMA_VERSION),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_from_version", from_version),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_at_utc", now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migration_mode", f"explicit_{from_version}_to_{REGISTRY_SCHEMA_VERSION}_preserve_rows"),
        )

    def _migrate_to_v1_4_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        from_version: str,
        migration_hook: Any | None = None,
    ) -> None:
        now = utc_now_iso()
        if from_version in ("1.0.0", "1.1.0", "1.2.0"):
            self._migrate_to_v1_3_in_tx(
                conn,
                from_version=from_version,
                migration_hook=None,
            )
        for ddl in self._v1_4_ddl_statements():
            conn.execute(ddl)
        if migration_hook is not None:
            migration_hook(conn)
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("schema_version", REGISTRY_SCHEMA_VERSION),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_from_version", from_version),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_at_utc", now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migration_mode", f"explicit_{from_version}_to_{REGISTRY_SCHEMA_VERSION}_preserve_rows"),
        )

    def _migrate_to_v1_3_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        from_version: str,
        migration_hook: Any | None = None,
    ) -> None:
        now = utc_now_iso()
        if from_version in ("1.0.0", "1.1.0"):
            self._migrate_to_v1_2_in_tx(
                conn,
                from_version=from_version,
                migration_hook=None,
            )
        for ddl in self._v1_3_ddl_statements():
            conn.execute(ddl)
        if migration_hook is not None:
            migration_hook(conn)

    def _migrate_to_v1_2_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        from_version: str,
        migration_hook: Any | None = None,
    ) -> None:
        now = utc_now_iso()
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(campaigns);").fetchall()
        }
        new_cols = (
            ("optimization_closed", "INTEGER NOT NULL DEFAULT 0 CHECK(optimization_closed IN (0, 1))"),
            ("optimization_closed_at_utc", "TEXT"),
            ("optimization_close_reason", "TEXT"),
            ("optimization_deadline_utc", "TEXT"),
            ("last_observed_utc", "TEXT"),
            ("paused", "INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0, 1))"),
            ("pause_reason", "TEXT"),
            ("paused_at_utc", "TEXT"),
            ("blocked_integrity", "INTEGER NOT NULL DEFAULT 0 CHECK(blocked_integrity IN (0, 1))"),
            ("integrity_block_reason", "TEXT"),
            ("orchestration_state", "TEXT NOT NULL DEFAULT 'CREATED'"),
        )
        for col_name, col_def in new_cols:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE campaigns ADD COLUMN {col_name} {col_def};")

        # Populate preserved timing deadline cleanly for existing campaigns if absent
        camp_rows = conn.execute(
            "SELECT campaign_id, config_snapshot_json, created_at_utc, optimization_deadline_utc, last_observed_utc FROM campaigns;"
        ).fetchall()
        for crow in camp_rows:
            if crow["optimization_deadline_utc"] is None:
                snap = self._parse_json_dict(
                    crow["config_snapshot_json"],
                    field_label="campaigns.config_snapshot_json",
                )
                mins = int(
                    snap.get("resource_policy", {}).get("provisional_campaign_duration_minutes", 90)
                )
                created_dt = datetime.fromisoformat(crow["created_at_utc"])
                if created_dt.tzinfo is None:
                    created_dt = created_dt.replace(tzinfo=timezone.utc)
                deadline_iso = (created_dt + timedelta(minutes=mins)).isoformat()
                conn.execute(
                    "UPDATE campaigns SET optimization_deadline_utc = ?, last_observed_utc = COALESCE(last_observed_utc, ?) WHERE campaign_id = ?;",
                    (deadline_iso, now, crow["campaign_id"]),
                )

        if from_version == "1.0.0":
            for ddl in self._optuna_ddl_statements():
                conn.execute(ddl)
        for ddl in self._v1_2_ddl_statements():
            conn.execute(ddl)

        if migration_hook is not None:
            migration_hook(conn)

        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("schema_version", REGISTRY_SCHEMA_VERSION),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_from_version", from_version),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migrated_at_utc", now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES (?, ?);",
            ("migration_mode", f"explicit_{from_version}_to_{REGISTRY_SCHEMA_VERSION}_preserve_rows"),
        )

    @staticmethod
    def _optuna_ddl_statements() -> tuple[str, ...]:
        return (
            """
            CREATE TABLE IF NOT EXISTS optuna_studies (
                campaign_id TEXT PRIMARY KEY REFERENCES campaigns(campaign_id),
                study_name TEXT NOT NULL UNIQUE,
                direction TEXT NOT NULL CHECK(direction = 'maximize'),
                objective_name TEXT NOT NULL CHECK(objective_name = 'cv_metrics.auroc'),
                sampler_name TEXT NOT NULL CHECK(sampler_name = 'tpe'),
                sampler_seed INTEGER NOT NULL,
                startup_trials INTEGER NOT NULL CHECK(startup_trials >= 1),
                search_space_digest TEXT NOT NULL,
                startup_enqueued INTEGER NOT NULL DEFAULT 0 CHECK(startup_enqueued IN (0, 1)),
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS optuna_trial_bindings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                study_name TEXT NOT NULL REFERENCES optuna_studies(study_name),
                optuna_trial_number INTEGER NOT NULL CHECK(optuna_trial_number >= 0),
                bound_experiment_id TEXT,
                proposed_experiment_id TEXT NOT NULL,
                model_type TEXT,
                requested_hyperparameters_json TEXT,
                experiment_signature TEXT,
                proposal_source TEXT,
                lifecycle_state TEXT NOT NULL,
                intended_optuna_state TEXT,
                intended_objective_value REAL,
                told_optuna_state TEXT,
                told_objective_value REAL,
                last_reservation_id TEXT,
                reason TEXT,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                UNIQUE(campaign_id, study_name, optuna_trial_number),
                UNIQUE(campaign_id, bound_experiment_id),
                FOREIGN KEY(campaign_id, bound_experiment_id)
                    REFERENCES logical_experiments(campaign_id, experiment_id)
            );
            """,
        )

    def initialize(self, *, _migration_hook: Any | None = None) -> None:
        """Create schema cleanly if database is new, or migrate/validate existing database."""

        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PersistenceError(
                f"Failed to prepare database directory ({type(exc).__name__})"
            ) from exc

        existed = self.db_path.exists()
        if existed and self.db_path.stat().st_size > 0:
            conn = self._open_connection()
            try:
                ver = self._verify_schema_loaded(conn, require_latest=False)
                if ver in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"):
                    conn.execute("BEGIN IMMEDIATE;")
                    try:
                        self._migrate_to_v1_6_in_tx(
                            conn,
                            from_version=ver,
                            migration_hook=_migration_hook,
                        )
                        conn.execute("COMMIT;")
                    except PersistenceError:
                        try:
                            conn.execute("ROLLBACK;")
                        except sqlite3.Error:
                            pass
                        raise
                    except Exception as exc:
                        try:
                            conn.execute("ROLLBACK;")
                        except sqlite3.Error:
                            pass
                        raise PersistenceError(
                            f"Database migration from {ver!r} to {REGISTRY_SCHEMA_VERSION!r} rolled back ({type(exc).__name__})"
                        ) from exc
                    self._verify_schema_loaded(conn, require_latest=True)
            finally:
                conn.close()
            return

        conn = self._open_connection()
        try:
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
            except sqlite3.Error:
                pass
            conn.execute("BEGIN IMMEDIATE;")
            for ddl in (
                """
                CREATE TABLE IF NOT EXISTS schema_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    campaign_id_casefold TEXT NOT NULL UNIQUE,
                    execution_mode TEXT NOT NULL,
                    config_snapshot_json TEXT NOT NULL,
                    config_sha256 TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    dataset_fingerprint TEXT NOT NULL,
                    split_manifest_id TEXT NOT NULL,
                    evaluation_protocol_version TEXT NOT NULL,
                    training_protocol_version TEXT NOT NULL,
                    campaign_state TEXT NOT NULL,
                    stop_reason TEXT,
                    optimization_closed INTEGER NOT NULL DEFAULT 0 CHECK(optimization_closed IN (0, 1)),
                    optimization_closed_at_utc TEXT,
                    optimization_close_reason TEXT,
                    optimization_deadline_utc TEXT,
                    last_observed_utc TEXT,
                    paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0, 1)),
                    pause_reason TEXT,
                    paused_at_utc TEXT,
                    blocked_integrity INTEGER NOT NULL DEFAULT 0 CHECK(blocked_integrity IN (0, 1)),
                    integrity_block_reason TEXT,
                    orchestration_state TEXT NOT NULL DEFAULT 'CREATED',
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    run_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                    session_status TEXT NOT NULL,
                    started_at_utc TEXT NOT NULL,
                    ended_at_utc TEXT
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS logical_experiments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                    experiment_id TEXT NOT NULL,
                    experiment_id_casefold TEXT NOT NULL,
                    model_type TEXT NOT NULL,
                    requested_hyperparameters_json TEXT NOT NULL,
                    experiment_signature TEXT NOT NULL,
                    category TEXT NOT NULL CHECK(category IN ('BASELINE', 'OPTIMIZED')),
                    logical_state TEXT NOT NULL,
                    creation_order INTEGER NOT NULL,
                    terminal_order INTEGER,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL,
                    UNIQUE(campaign_id, experiment_id),
                    UNIQUE(campaign_id, experiment_id_casefold),
                    UNIQUE(campaign_id, experiment_signature)
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS execution_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reservation_id TEXT NOT NULL UNIQUE,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                    experiment_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL CHECK(attempt >= 1),
                    run_id TEXT NOT NULL REFERENCES sessions(run_id),
                    attempt_state TEXT NOT NULL,
                    reserved_at_utc TEXT NOT NULL,
                    started_at_utc TEXT,
                    completed_at_utc TEXT,
                    confirmed_invoked INTEGER NOT NULL DEFAULT 0 CHECK(confirmed_invoked IN (0, 1)),
                    request_json TEXT NOT NULL,
                    outcome_json TEXT,
                    objective_value REAL,
                    trainer_status TEXT,
                    mock_judge_verdict TEXT,
                    error_details_json TEXT,
                    retry_classification TEXT NOT NULL,
                    artifact_id TEXT,
                    artifact_uri TEXT,
                    provenance_sha256 TEXT,
                    reconciliation_reason TEXT,
                    UNIQUE(campaign_id, experiment_id, attempt),
                    FOREIGN KEY(campaign_id, experiment_id)
                        REFERENCES logical_experiments(campaign_id, experiment_id)
                );
                """,
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_attempt_per_campaign
                    ON execution_attempts(campaign_id)
                    WHERE attempt_state IN ('RESERVED', 'RUNNING', 'RECONCILIATION_REQUIRED');
                """,
                """
                CREATE TABLE IF NOT EXISTS events (
                    event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                    experiment_id TEXT,
                    attempt INTEGER,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS duplicate_proposals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
                    experiment_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL CHECK(attempt >= 1),
                    run_id TEXT NOT NULL REFERENCES sessions(run_id),
                    proposal_signature TEXT NOT NULL,
                    detected_at_utc TEXT NOT NULL
                );
                """,
                *self._optuna_ddl_statements(),
                *self._v1_2_ddl_statements(),
                *self._v1_3_ddl_statements(),
                *self._v1_4_ddl_statements(),
                *self._v1_5_ddl_statements(),
                *self._v1_6_ddl_statements(),
            ):
                conn.execute(ddl)
            self._ensure_v1_6_columns_in_tx(conn, mark_existing_unverified=False)
            now = utc_now_iso()
            conn.execute(
                "INSERT INTO schema_metadata(key, value) VALUES (?, ?);",
                ("schema_version", REGISTRY_SCHEMA_VERSION),
            )
            conn.execute(
                "INSERT INTO schema_metadata(key, value) VALUES (?, ?);",
                ("created_at_utc", now),
            )
            conn.execute(
                "INSERT INTO schema_metadata(key, value) VALUES (?, ?);",
                ("migration_mode", "initial_v1_1_with_optuna_bindings"),
            )
            conn.execute("COMMIT;")
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.Error:
                pass
            raise PersistenceError(
                f"Failed to initialize SQLite registry ({type(exc).__name__})"
            ) from exc
        finally:
            conn.close()

    @staticmethod
    def _parse_json_dict(raw: str, *, field_label: str) -> dict[str, Any]:
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PersistenceError(f"Corrupted JSON in {field_label}") from exc
        if type(loaded) is not dict:
            raise PersistenceError(f"Expected JSON object in {field_label}")
        return loaded

    @classmethod
    def row_to_campaign(cls, row: sqlite3.Row) -> CampaignRecord:
        try:
            keys = set(row.keys())
            opt_closed = bool(row["optimization_closed"]) if "optimization_closed" in keys else False
            opt_closed_at = (
                row["optimization_closed_at_utc"]
                if "optimization_closed_at_utc" in keys
                else None
            )
            opt_close_reason = (
                row["optimization_close_reason"]
                if "optimization_close_reason" in keys
                else None
            )
            return CampaignRecord(
                campaign_id=row["campaign_id"],
                campaign_id_casefold=row["campaign_id_casefold"],
                execution_mode=ExecutionMode(row["execution_mode"]),
                config_sha256=row["config_sha256"],
                dataset_version=row["dataset_version"],
                dataset_fingerprint=row["dataset_fingerprint"],
                split_manifest_id=row["split_manifest_id"],
                evaluation_protocol_version=row["evaluation_protocol_version"],
                training_protocol_version=row["training_protocol_version"],
                campaign_state=CampaignState(row["campaign_state"]),
                stop_reason=row["stop_reason"],
                optimization_closed=opt_closed,
                optimization_closed_at_utc=opt_closed_at,
                optimization_close_reason=opt_close_reason,
                optimization_deadline_utc=row["optimization_deadline_utc"] if "optimization_deadline_utc" in keys else None,
                last_observed_utc=row["last_observed_utc"] if "last_observed_utc" in keys else None,
                paused=bool(row["paused"]) if "paused" in keys else False,
                pause_reason=row["pause_reason"] if "pause_reason" in keys else None,
                paused_at_utc=row["paused_at_utc"] if "paused_at_utc" in keys else None,
                blocked_integrity=bool(row["blocked_integrity"]) if "blocked_integrity" in keys else False,
                integrity_block_reason=row["integrity_block_reason"] if "integrity_block_reason" in keys else None,
                orchestration_state=row["orchestration_state"] if "orchestration_state" in keys else "CREATED",
                created_at_utc=row["created_at_utc"],
                updated_at_utc=row["updated_at_utc"],
            )
        except Exception as exc:
            raise PersistenceError(f"Invalid persisted campaign record: {type(exc).__name__}") from exc

    @classmethod
    def row_to_lease(cls, row: sqlite3.Row) -> ControllerLeaseRecord:
        try:
            return ControllerLeaseRecord(
                campaign_id=row["campaign_id"],
                owner_token=row["owner_token"],
                run_id=row["run_id"],
                host_pid=row["host_pid"],
                fencing_token=row["fencing_token"],
                lease_state=row["lease_state"],
                acquired_at_utc=row["acquired_at_utc"],
                heartbeat_at_utc=row["heartbeat_at_utc"],
                expires_at_utc=row["expires_at_utc"],
                released_at_utc=row["released_at_utc"],
            )
        except Exception as exc:
            raise PersistenceError(f"Invalid persisted controller lease record: {type(exc).__name__}") from exc

    @classmethod
    def row_to_session(cls, row: sqlite3.Row) -> SessionRecord:
        try:
            return SessionRecord(
                run_id=row["run_id"],
                campaign_id=row["campaign_id"],
                session_status=SessionStatus(row["session_status"]),
                started_at_utc=row["started_at_utc"],
                ended_at_utc=row["ended_at_utc"],
            )
        except Exception as exc:
            raise PersistenceError(f"Invalid persisted session record: {type(exc).__name__}") from exc

    @classmethod
    def row_to_experiment(cls, row: sqlite3.Row) -> LogicalExperimentRecord:
        try:
            hp = cls._parse_json_dict(
                row["requested_hyperparameters_json"],
                field_label="logical_experiments.requested_hyperparameters_json",
            )
            return LogicalExperimentRecord(
                campaign_id=row["campaign_id"],
                experiment_id=row["experiment_id"],
                experiment_id_casefold=row["experiment_id_casefold"],
                model_type=row["model_type"],
                requested_hyperparameters=hp,
                experiment_signature=row["experiment_signature"],
                category=ExperimentCategory(row["category"]),
                logical_state=LogicalExperimentState(row["logical_state"]),
                creation_order=row["creation_order"],
                terminal_order=row["terminal_order"],
                created_at_utc=row["created_at_utc"],
                updated_at_utc=row["updated_at_utc"],
            )
        except PersistenceError:
            raise
        except Exception as exc:
            raise PersistenceError(
                f"Invalid persisted logical experiment record: {type(exc).__name__}"
            ) from exc

    @classmethod
    def row_to_attempt(cls, row: sqlite3.Row) -> ExecutionAttemptRecord:
        try:
            err = None
            if row["error_details_json"] is not None:
                err_dict = cls._parse_json_dict(
                    row["error_details_json"],
                    field_label="execution_attempts.error_details_json",
                )
                err = StructuredError.model_validate(err_dict)
            return ExecutionAttemptRecord(
                reservation_id=row["reservation_id"],
                campaign_id=row["campaign_id"],
                experiment_id=row["experiment_id"],
                attempt=row["attempt"],
                run_id=row["run_id"],
                attempt_state=AttemptState(row["attempt_state"]),
                reserved_at_utc=row["reserved_at_utc"],
                started_at_utc=row["started_at_utc"],
                completed_at_utc=row["completed_at_utc"],
                confirmed_invoked=bool(row["confirmed_invoked"]),
                objective_value=row["objective_value"],
                trainer_status=(
                    CandidateExecutionStatus(row["trainer_status"])
                    if row["trainer_status"] is not None
                    else None
                ),
                mock_judge_verdict=(
                    MockJudgeVerdict(row["mock_judge_verdict"])
                    if row["mock_judge_verdict"] is not None
                    else None
                ),
                error_details=err,
                retry_classification=RetryClassification(row["retry_classification"]),
                artifact_id=row["artifact_id"],
                artifact_uri=row["artifact_uri"],
                provenance_sha256=row["provenance_sha256"],
                reconciliation_reason=row["reconciliation_reason"],
            )
        except PersistenceError:
            raise
        except Exception as exc:
            raise PersistenceError(
                f"Invalid persisted execution attempt record: {type(exc).__name__}"
            ) from exc

    @classmethod
    def row_to_event(cls, row: sqlite3.Row) -> RegistryEventRecord:
        try:
            payload = cls._parse_json_dict(row["payload_json"], field_label="events.payload_json")
            return RegistryEventRecord(
                event_seq=row["event_seq"],
                campaign_id=row["campaign_id"],
                experiment_id=row["experiment_id"],
                attempt=row["attempt"],
                event_type=row["event_type"],
                payload=payload,
                created_at_utc=row["created_at_utc"],
            )
        except PersistenceError:
            raise
        except Exception as exc:
            raise PersistenceError(f"Invalid persisted event record: {type(exc).__name__}") from exc

    @classmethod
    def row_to_duplicate(cls, row: sqlite3.Row) -> DuplicateProposalRecord:
        try:
            return DuplicateProposalRecord(
                id=row["id"],
                campaign_id=row["campaign_id"],
                experiment_id=row["experiment_id"],
                attempt=row["attempt"],
                run_id=row["run_id"],
                proposal_signature=row["proposal_signature"],
                detected_at_utc=row["detected_at_utc"],
            )
        except Exception as exc:
            raise PersistenceError(
                f"Invalid persisted duplicate record: {type(exc).__name__}"
            ) from exc

    @staticmethod
    def append_event(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        experiment_id: str | None,
        attempt: int | None,
        event_type: str,
        payload: dict[str, Any],
        created_at_utc: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO events(campaign_id, experiment_id, attempt, event_type, payload_json, created_at_utc)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                campaign_id,
                experiment_id,
                attempt,
                event_type,
                json.dumps(payload, sort_keys=True, allow_nan=False),
                created_at_utc,
            ),
        )
