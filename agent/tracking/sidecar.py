"""Stage 12.2 independent SQLite tracking sidecar ledger (schema v1.0.0).

Zero import-time filesystem, database, MLflow, or network side effects.
Does NOT touch authoritative campaign_registry.db (schema 1.6.0).
tracking_observations table is strictly reserved & unpopulated (P12-A17-004 OPEN_PRE_12_4).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any, Callable, Final, Literal
import uuid

from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr, ValidationError

from agent.config import AgentConfig
from agent.tracking.enrollment import (
    EXPECTED_EXECUTION_SCOPE,
    EXPECTED_MOCK_NAMESPACE,
    EXPECTED_SIDECAR_SCHEMA_VERSION,
    EnrollmentManifest,
    canonical_json_bytes,
    loads_strict_json_no_duplicates,
)
from agent.tracking.errors import (
    TrackingDiagnostic,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
    sanitize_unexpected_error,
)
from agent.tracking.models import AttemptTrackingPayload, CampaignMetadataProjection
from agent.tracking.privacy import project_attempt_payload, project_campaign_metadata
from shared.schemas import CandidateResult, ExperimentRequest
from shared.validators import validate_identifier, validate_sha256

SIDECAR_SCHEMA_VERSION: Final[str] = "1.0.0"
DEFAULT_CLAIM_LEASE_TTL_SECONDS: Final[int] = 60
DEFAULT_SQLITE_BUSY_TIMEOUT_MS: Final[int] = 5000
DEFAULT_MAX_EXPLICIT_RETRIES: Final[int] = 2
OP_ID_PREFIX: Final[str] = "trop-"
OP_ID_HEX_CHARS: Final[int] = 32
OP_SCHEMA_VERSION: Final[str] = "1.0.0"
_ISO_UTC_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%SZ"
_OP_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^trop-[0-9a-f]{32}$")
_HEX64_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_HEX32_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{32}$")

EXPECTED_SIDECAR_TABLES: Final[frozenset[str]] = frozenset({
    "tracking_schema_metadata",
    "tracking_enrollment",
    "tracking_operations",
    "tracking_submission_claims",
    "campaign_run_mappings",
    "attempt_run_mappings",
    "tracking_diagnostics",
    "tracking_observations",
})

# Exact documentation-aligned SQL DDL (M2_Stage12_2_Sidecar_Schema_Specification_V1.md).
SIDECAR_DDL_STATEMENTS: Final[tuple[str, ...]] = (
    """
    CREATE TABLE tracking_schema_metadata (
        singleton_id         INTEGER NOT NULL PRIMARY KEY CHECK (singleton_id = 1),
        schema_version       TEXT    NOT NULL CHECK (schema_version = '1.0.0'),
        execution_scope      TEXT    NOT NULL CHECK (execution_scope = 'synthetic_mock'),
        created_at_utc       TEXT    NOT NULL,
        sidecar_instance_id  TEXT    NOT NULL
    )
    """,
    """
    CREATE TABLE tracking_enrollment (
        campaign_id                TEXT    NOT NULL PRIMARY KEY,
        enrollment_schema_version  TEXT    NOT NULL CHECK (enrollment_schema_version = '1.0.0'),
        registry_config_sha256     TEXT    NOT NULL CHECK (length(registry_config_sha256) = 64),
        tracking_mode              TEXT    NOT NULL CHECK (tracking_mode IN ('ENABLED_MOCK', 'DISABLED')),
        backend_identity           TEXT    NOT NULL,
        experiment_namespace       TEXT    NOT NULL,
        enrolled_at_utc            TEXT    NOT NULL,
        enrollment_digest          TEXT    NOT NULL CHECK (length(enrollment_digest) = 64),
        max_observed_registry_seq  INTEGER NOT NULL DEFAULT 0 CHECK (max_observed_registry_seq >= 0),
        updated_at_utc             TEXT    NOT NULL
    )
    """,
    """
    CREATE TABLE tracking_operations (
        op_id                  TEXT    NOT NULL PRIMARY KEY CHECK (op_id LIKE 'trop-%' AND length(op_id) = 37),
        scope                  TEXT    NOT NULL CHECK (scope IN ('CAMPAIGN', 'ATTEMPT')),
        op_type                TEXT    NOT NULL CHECK (op_type IN ('CREATE_CAMPAIGN_RUN', 'CREATE_ATTEMPT_RUN')),
        campaign_id            TEXT    NOT NULL,
        experiment_id          TEXT    NOT NULL DEFAULT '',
        attempt                INTEGER NOT NULL DEFAULT 0 CHECK (
                                   (scope = 'CAMPAIGN' AND experiment_id = '' AND attempt = 0) OR
                                   (scope = 'ATTEMPT'  AND experiment_id <> '' AND attempt >= 1)
                               ),
        backend_identity       TEXT    NOT NULL,
        experiment_namespace   TEXT    NOT NULL,
        immutable_seq          INTEGER NOT NULL DEFAULT 0 CHECK (immutable_seq >= 0),
        create_payload_sha256  TEXT    NOT NULL CHECK (length(create_payload_sha256) = 64),
        op_state               TEXT    NOT NULL CHECK (op_state IN (
                                   'INTENT_RECORDED',
                                   'CLAIM_ACQUIRED',
                                   'SUBMITTING',
                                   'CONFIRMED_SUCCESS',
                                   'DEFINITIVE_NO_SIDE_EFFECT',
                                   'UNKNOWN_OUTCOME',
                                   'RECONCILIATION_REQUIRED',
                                   'CONFLICT',
                                   'PERMANENT_FAILURE',
                                   'ABANDONED_NO_RUN_CONFIRMED'
                               )),
        retry_count            INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
        last_diag_code         TEXT,
        last_safe_template_id  TEXT,
        created_at_utc         TEXT    NOT NULL,
        updated_at_utc         TEXT    NOT NULL,
        FOREIGN KEY (campaign_id) REFERENCES tracking_enrollment(campaign_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE UNIQUE INDEX uq_tracking_ops_logical_create
        ON tracking_operations (campaign_id, experiment_id, attempt, backend_identity, experiment_namespace, op_type, immutable_seq)
    """,
    """
    CREATE INDEX idx_tracking_ops_state
        ON tracking_operations (op_state, updated_at_utc)
    """,
    """
    CREATE TABLE tracking_submission_claims (
        op_id           TEXT    NOT NULL PRIMARY KEY,
        claim_token     TEXT    NOT NULL CHECK (length(claim_token) = 32),
        fence_seq       INTEGER NOT NULL CHECK (fence_seq >= 1),
        claim_state     TEXT    NOT NULL CHECK (claim_state IN ('ACTIVE', 'RELEASED', 'EXPIRED_UNCERTAIN', 'SUPERSEDED')),
        owner_id        TEXT    NOT NULL,
        claimed_at_utc  TEXT    NOT NULL,
        expires_at_utc  TEXT    NOT NULL CHECK (expires_at_utc > claimed_at_utc),
        FOREIGN KEY (op_id) REFERENCES tracking_operations(op_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX idx_claims_state_expiry
        ON tracking_submission_claims (claim_state, expires_at_utc)
    """,
    """
    CREATE TABLE campaign_run_mappings (
        campaign_id            TEXT NOT NULL,
        backend_identity       TEXT NOT NULL,
        experiment_namespace   TEXT NOT NULL,
        backend_experiment_id  TEXT NOT NULL,
        backend_run_id         TEXT NOT NULL,
        op_id                  TEXT NOT NULL UNIQUE,
        create_payload_sha256  TEXT NOT NULL CHECK (length(create_payload_sha256) = 64),
        confirmed_at_utc       TEXT NOT NULL,
        PRIMARY KEY (campaign_id, backend_identity, experiment_namespace),
        FOREIGN KEY (campaign_id) REFERENCES tracking_enrollment(campaign_id) ON DELETE RESTRICT,
        FOREIGN KEY (op_id) REFERENCES tracking_operations(op_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE UNIQUE INDEX uq_campaign_backend_run
        ON campaign_run_mappings (backend_identity, backend_experiment_id, backend_run_id)
    """,
    """
    CREATE TABLE attempt_run_mappings (
        campaign_id            TEXT    NOT NULL,
        experiment_id          TEXT    NOT NULL,
        attempt                INTEGER NOT NULL CHECK (attempt >= 1),
        backend_identity       TEXT    NOT NULL,
        experiment_namespace   TEXT    NOT NULL,
        backend_experiment_id  TEXT    NOT NULL,
        backend_run_id         TEXT    NOT NULL,
        parent_backend_run_id  TEXT    NOT NULL,
        op_id                  TEXT    NOT NULL UNIQUE,
        create_payload_sha256  TEXT    NOT NULL CHECK (length(create_payload_sha256) = 64),
        confirmed_at_utc       TEXT    NOT NULL,
        PRIMARY KEY (campaign_id, experiment_id, attempt, backend_identity, experiment_namespace),
        FOREIGN KEY (campaign_id, backend_identity, experiment_namespace)
            REFERENCES campaign_run_mappings(campaign_id, backend_identity, experiment_namespace)
            ON DELETE RESTRICT,
        FOREIGN KEY (op_id) REFERENCES tracking_operations(op_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE UNIQUE INDEX uq_attempt_backend_run
        ON attempt_run_mappings (backend_identity, backend_experiment_id, backend_run_id)
    """,
    """
    CREATE TABLE tracking_diagnostics (
        diag_seq          INTEGER PRIMARY KEY AUTOINCREMENT,
        op_id             TEXT,
        diag_code         TEXT NOT NULL,
        safe_template_id  TEXT NOT NULL,
        severity          TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'ERROR')),
        retry_class       TEXT NOT NULL CHECK (retry_class IN (
                              'NOT_SUBMITTED',
                              'DEFINITIVE_NO_SIDE_EFFECT',
                              'CONFIRMED_SUCCESS',
                              'UNKNOWN_OUTCOME',
                              'CONFLICT',
                              'PERMANENT_FAILURE'
                          )),
        recorded_at_utc   TEXT NOT NULL,
        FOREIGN KEY (op_id) REFERENCES tracking_operations(op_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX idx_diagnostics_op_seq
        ON tracking_diagnostics (op_id, diag_seq)
    """,
    """
    CREATE TABLE tracking_observations (
        obs_id                 TEXT    NOT NULL PRIMARY KEY,
        campaign_id            TEXT    NOT NULL,
        experiment_id          TEXT    NOT NULL DEFAULT '',
        attempt                INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
        observation_seq        INTEGER NOT NULL CHECK (observation_seq >= 1),
        sync_state             TEXT    NOT NULL CHECK (sync_state IN ('RESERVED_DEFERRED_12_4')),
        recorded_at_utc        TEXT    NOT NULL,
        FOREIGN KEY (campaign_id) REFERENCES tracking_enrollment(campaign_id) ON DELETE RESTRICT
    )
    """,
)


class DurableOpState(str, Enum):
    """Exact 10 durable operation states (M2-A21).

    ABANDONED_NO_RUN_CONFIRMED is strictly reserved & unreachable in Stage 12.2 (D-12.2-04).
    """

    INTENT_RECORDED = "INTENT_RECORDED"
    CLAIM_ACQUIRED = "CLAIM_ACQUIRED"
    SUBMITTING = "SUBMITTING"
    CONFIRMED_SUCCESS = "CONFIRMED_SUCCESS"
    DEFINITIVE_NO_SIDE_EFFECT = "DEFINITIVE_NO_SIDE_EFFECT"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    CONFLICT = "CONFLICT"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"
    ABANDONED_NO_RUN_CONFIRMED = "ABANDONED_NO_RUN_CONFIRMED"


class ClaimState(str, Enum):
    """Closed four-state internal submission claim lifecycle."""

    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"
    EXPIRED_UNCERTAIN = "EXPIRED_UNCERTAIN"
    SUPERSEDED = "SUPERSEDED"


OP_STATE_TO_OUTCOME: Final[dict[DurableOpState, TrackingOutcome]] = {
    DurableOpState.INTENT_RECORDED: TrackingOutcome.NOT_SUBMITTED,
    DurableOpState.CLAIM_ACQUIRED: TrackingOutcome.NOT_SUBMITTED,
    DurableOpState.SUBMITTING: TrackingOutcome.UNKNOWN_OUTCOME,
    DurableOpState.CONFIRMED_SUCCESS: TrackingOutcome.CONFIRMED_SUCCESS,
    DurableOpState.DEFINITIVE_NO_SIDE_EFFECT: TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
    DurableOpState.UNKNOWN_OUTCOME: TrackingOutcome.UNKNOWN_OUTCOME,
    DurableOpState.RECONCILIATION_REQUIRED: TrackingOutcome.UNKNOWN_OUTCOME,
    DurableOpState.CONFLICT: TrackingOutcome.CONFLICT,
    DurableOpState.PERMANENT_FAILURE: TrackingOutcome.PERMANENT_FAILURE,
    DurableOpState.ABANDONED_NO_RUN_CONFIRMED: TrackingOutcome.PERMANENT_FAILURE,
}

# Permitted executable transitions in Stage 12.2.
# ABANDONED_NO_RUN_CONFIRMED has NO executable inbound or outbound transitions (D-12.2-04).
ALLOWED_OP_TRANSITIONS: Final[dict[DurableOpState, frozenset[DurableOpState]]] = {
    DurableOpState.INTENT_RECORDED: frozenset({
        DurableOpState.CLAIM_ACQUIRED,
        DurableOpState.DEFINITIVE_NO_SIDE_EFFECT,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.CLAIM_ACQUIRED: frozenset({
        DurableOpState.SUBMITTING,
        DurableOpState.DEFINITIVE_NO_SIDE_EFFECT,
        DurableOpState.RECONCILIATION_REQUIRED,
        DurableOpState.UNKNOWN_OUTCOME,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.SUBMITTING: frozenset({
        DurableOpState.CONFIRMED_SUCCESS,
        DurableOpState.DEFINITIVE_NO_SIDE_EFFECT,
        DurableOpState.UNKNOWN_OUTCOME,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.DEFINITIVE_NO_SIDE_EFFECT: frozenset({
        DurableOpState.CLAIM_ACQUIRED,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.UNKNOWN_OUTCOME: frozenset({
        DurableOpState.RECONCILIATION_REQUIRED,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.RECONCILIATION_REQUIRED: frozenset({
        DurableOpState.CONFIRMED_SUCCESS,
        DurableOpState.UNKNOWN_OUTCOME,
        DurableOpState.CONFLICT,
        DurableOpState.PERMANENT_FAILURE,
    }),
    DurableOpState.CONFIRMED_SUCCESS: frozenset(),
    DurableOpState.CONFLICT: frozenset(),
    DurableOpState.PERMANENT_FAILURE: frozenset(),
    DurableOpState.ABANDONED_NO_RUN_CONFIRMED: frozenset(),
}

TERMINAL_OP_STATES: Final[frozenset[DurableOpState]] = frozenset({
    DurableOpState.CONFIRMED_SUCCESS,
    DurableOpState.CONFLICT,
    DurableOpState.PERMANENT_FAILURE,
    DurableOpState.ABANDONED_NO_RUN_CONFIRMED,
})

# Deterministic conflict precedence (highest index = lower precedence).
OUTCOME_PRECEDENCE: Final[tuple[TrackingOutcome, ...]] = (
    TrackingOutcome.CONFLICT,
    TrackingOutcome.PERMANENT_FAILURE,
    TrackingOutcome.UNKNOWN_OUTCOME,
    TrackingOutcome.CONFIRMED_SUCCESS,
    TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
    TrackingOutcome.NOT_SUBMITTED,
)


def is_transition_allowed(from_state: DurableOpState, to_state: DurableOpState) -> bool:
    """Validate whether a Stage 12.2 durable state transition is permitted."""

    if type(from_state) is not DurableOpState or type(to_state) is not DurableOpState:
        return False
    if to_state == DurableOpState.ABANDONED_NO_RUN_CONFIRMED:
        return False
    return to_state in ALLOWED_OP_TRANSITIONS.get(from_state, frozenset())


def parse_utc(ts: str) -> datetime:
    return datetime.strptime(ts, _ISO_UTC_FORMAT).replace(tzinfo=timezone.utc)


def format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_ISO_UTC_FORMAT)


def add_seconds_utc(ts: str, seconds: int) -> str:
    return format_utc(parse_utc(ts) + timedelta(seconds=seconds))


class CanonicalOperationIdentity(BaseModel):
    """Deterministic operation identity retaining BOTH full SHA-256 and trop-<32hex>."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    op_schema: Literal["1.0.0"] = OP_SCHEMA_VERSION
    backend_identity: StrictStr
    experiment_namespace: StrictStr
    scope: Literal["CAMPAIGN", "ATTEMPT"]
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt
    op_type: Literal["CREATE_CAMPAIGN_RUN", "CREATE_ATTEMPT_RUN"]
    immutable_seq: StrictInt
    full_identity_sha256: StrictStr
    op_id: StrictStr


def derive_canonical_operation_identity(
    *,
    backend_identity: str,
    experiment_namespace: str,
    scope: Literal["CAMPAIGN", "ATTEMPT"],
    campaign_id: str,
    experiment_id: str = "",
    attempt: int = 0,
    op_type: Literal["CREATE_CAMPAIGN_RUN", "CREATE_ATTEMPT_RUN"],
    immutable_seq: int = 0,
) -> CanonicalOperationIdentity:
    """Compute exact canonical preimage, full SHA-256 digest, and trop-<32hex> ID (D-12.2-02)."""

    if type(attempt) is not int or type(immutable_seq) is not int or immutable_seq < 0:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    validate_identifier(campaign_id)
    if scope == "CAMPAIGN":
        if experiment_id != "" or attempt != 0 or op_type != "CREATE_CAMPAIGN_RUN":
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    elif scope == "ATTEMPT":
        validate_identifier(experiment_id)
        if attempt < 1 or op_type != "CREATE_ATTEMPT_RUN":
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    else:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    preimage = {
        "op_schema": OP_SCHEMA_VERSION,
        "backend_identity": backend_identity,
        "experiment_namespace": experiment_namespace,
        "scope": scope,
        "campaign_id": campaign_id,
        "experiment_id": experiment_id,
        "attempt": attempt,
        "op_type": op_type,
        "immutable_seq": immutable_seq,
    }
    full_sha = hashlib.sha256(canonical_json_bytes(preimage)).hexdigest()
    op_id = f"{OP_ID_PREFIX}{full_sha[:OP_ID_HEX_CHARS]}"
    return CanonicalOperationIdentity(
        op_schema=OP_SCHEMA_VERSION,
        backend_identity=backend_identity,
        experiment_namespace=experiment_namespace,
        scope=scope,
        campaign_id=campaign_id,
        experiment_id=experiment_id,
        attempt=attempt,
        op_type=op_type,
        immutable_seq=immutable_seq,
        full_identity_sha256=full_sha,
        op_id=op_id,
    )


def compute_create_payload_sha256(payload: CampaignMetadataProjection | AttemptTrackingPayload) -> str:
    """Compute canonical SHA-256 digest of a validated Stage 12.1 projection DTO."""

    if type(payload) not in (CampaignMetadataProjection, AttemptTrackingPayload):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    try:
        revalidated = type(payload).model_validate(payload.model_dump(mode="python"))
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
    canonical_dict = revalidated.model_dump(mode="json")
    raw = canonical_json_bytes(canonical_dict)
    # Re-parse with strict duplicate-key & non-finite check to guarantee round-trip canon.
    loads_strict_json_no_duplicates(raw)
    return hashlib.sha256(raw).hexdigest()


class OperationRecord(BaseModel):
    """Persisted minimal tracking_operations row (no raw HP/metric/artifact blobs)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    op_id: StrictStr
    scope: Literal["CAMPAIGN", "ATTEMPT"]
    op_type: Literal["CREATE_CAMPAIGN_RUN", "CREATE_ATTEMPT_RUN"]
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt
    backend_identity: StrictStr
    experiment_namespace: StrictStr
    immutable_seq: StrictInt
    create_payload_sha256: StrictStr
    op_state: DurableOpState
    retry_count: StrictInt
    last_diag_code: StrictStr | None = None
    last_safe_template_id: StrictStr | None = None
    created_at_utc: StrictStr
    updated_at_utc: StrictStr


class ClaimHandle(BaseModel):
    """In-memory fenced claim handle. __repr__ and __str__ strictly redact claim_token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    op_id: StrictStr
    claim_token: StrictStr
    fence_seq: StrictInt
    owner_id: StrictStr
    expires_at_utc: StrictStr

    def __repr__(self) -> str:
        return (
            f"ClaimHandle(op_id={self.op_id!r}, claim_token='<REDACTED>', "
            f"fence_seq={self.fence_seq}, expires_at_utc={self.expires_at_utc!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


class RedactedOperationView(BaseModel):
    """Safe inspection view strictly excluding claim_token, fence_seq, owner_id, claim_state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    op_id: StrictStr
    scope: Literal["CAMPAIGN", "ATTEMPT"]
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt
    op_state: DurableOpState
    retry_count: StrictInt
    last_diag_code: StrictStr | None = None
    last_safe_template_id: StrictStr | None = None
    has_active_claim_redacted: bool
    has_expired_claim_redacted: bool


class CampaignRunMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: StrictStr
    backend_identity: StrictStr
    experiment_namespace: StrictStr
    backend_experiment_id: StrictStr
    backend_run_id: StrictStr
    op_id: StrictStr
    create_payload_sha256: StrictStr
    confirmed_at_utc: StrictStr


class AttemptRunMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt
    backend_identity: StrictStr
    experiment_namespace: StrictStr
    backend_experiment_id: StrictStr
    backend_run_id: StrictStr
    parent_backend_run_id: StrictStr
    op_id: StrictStr
    create_payload_sha256: StrictStr
    confirmed_at_utc: StrictStr


class EffectivePragmaReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    journal_mode: StrictStr
    synchronous: StrictInt
    foreign_keys: StrictInt
    trusted_schema: StrictInt
    busy_timeout: StrictInt


class TrustedReconstructionSource(BaseModel):
    """Explicitly trusted synthetic reconstruction bundle for P12-A21-005 recovery.

    Never populated from untrusted caller dictionaries or direct authoritative registry reads.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    agent_config: AgentConfig
    campaign_id: StrictStr
    experiment_request: ExperimentRequest | None = None
    candidate_result: CandidateResult | None = None
    source_trust_tag: Literal["TRUSTED_SYNTHETIC_FIXTURE"] = "TRUSTED_SYNTHETIC_FIXTURE"


def reconstruct_and_verify_payload(
    *,
    operation: OperationRecord,
    source: TrustedReconstructionSource | None,
) -> CampaignMetadataProjection | AttemptTrackingPayload:
    """Safely reconstruct & verify a Stage 12.1 payload without storing raw blobs in SQLite.

    Enforces P12-A21-005: missing/invalid/untrusted source or digest/identity mismatch fails closed.
    Note: successful reconstruction does NOT prove a previous submission never occurred.
    """

    if source is None or type(source) is not TrustedReconstructionSource:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_MISSING)
    if source.campaign_id != operation.campaign_id:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    if operation.scope == "CAMPAIGN":
        proj: CampaignMetadataProjection | AttemptTrackingPayload = project_campaign_metadata(
            source.agent_config,
            campaign_id=source.campaign_id,
        )
    else:
        if source.experiment_request is None:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_MISSING)
        proj = project_attempt_payload(
            source.agent_config,
            source.experiment_request,
            source.candidate_result,
        )
        if (
            proj.attempt.campaign_id != operation.campaign_id
            or proj.attempt.experiment_id != operation.experiment_id
            or proj.attempt.attempt != operation.attempt
        ):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    recomputed_id = derive_canonical_operation_identity(
        backend_identity=operation.backend_identity,
        experiment_namespace=operation.experiment_namespace,
        scope=operation.scope,
        campaign_id=operation.campaign_id,
        experiment_id=operation.experiment_id,
        attempt=operation.attempt,
        op_type=operation.op_type,
        immutable_seq=operation.immutable_seq,
    )
    if recomputed_id.op_id != operation.op_id:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    recomputed_payload_sha = compute_create_payload_sha256(proj)
    if recomputed_payload_sha != operation.create_payload_sha256:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PARAM_CONFLICT)

    return proj


def _apply_and_verify_pragmas(
    conn: sqlite3.Connection,
    *,
    busy_timeout_ms: int = DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
) -> EffectivePragmaReport:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA trusted_schema = OFF")
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    jm = conn.execute("PRAGMA journal_mode = WAL").fetchone()
    conn.execute("PRAGMA synchronous = FULL")

    actual_jm = str(jm[0]).lower() if jm else ""
    actual_sync = int(conn.execute("PRAGMA synchronous").fetchone()[0])
    actual_fk = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    actual_ts = int(conn.execute("PRAGMA trusted_schema").fetchone()[0])
    actual_bt = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])

    report = EffectivePragmaReport(
        journal_mode=actual_jm,
        synchronous=actual_sync,
        foreign_keys=actual_fk,
        trusted_schema=actual_ts,
        busy_timeout=actual_bt,
    )
    if (
        report.journal_mode != "wal"
        or report.synchronous != 2
        or report.foreign_keys != 1
        or report.trusted_schema != 0
        or report.busy_timeout != int(busy_timeout_ms)
    ):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT)
    return report


def _row_to_op(row: sqlite3.Row) -> OperationRecord:
    return OperationRecord(
        op_id=row["op_id"],
        scope=row["scope"],
        op_type=row["op_type"],
        campaign_id=row["campaign_id"],
        experiment_id=row["experiment_id"],
        attempt=row["attempt"],
        backend_identity=row["backend_identity"],
        experiment_namespace=row["experiment_namespace"],
        immutable_seq=row["immutable_seq"],
        create_payload_sha256=row["create_payload_sha256"],
        op_state=DurableOpState(row["op_state"]),
        retry_count=row["retry_count"],
        last_diag_code=row["last_diag_code"],
        last_safe_template_id=row["last_safe_template_id"],
        created_at_utc=row["created_at_utc"],
        updated_at_utc=row["updated_at_utc"],
    )


def initialize_sidecar_database(
    sidecar_path: Path,
    manifest: EnrollmentManifest,
    initial_registry_seq: int = 0,
    *,
    busy_timeout_ms: int = DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
) -> EffectivePragmaReport:
    """Explicitly create & initialize a new tracking_ledger.db (schema 1.0.0) for synthetic mock use.

    Refuses to overwrite an existing database file.
    """

    if sidecar_path.exists():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    if manifest.tracking_mode != "ENABLED_MOCK" or manifest.experiment_namespace != EXPECTED_MOCK_NAMESPACE:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(sidecar_path), isolation_level=None, timeout=busy_timeout_ms / 1000.0)
        report = _apply_and_verify_pragmas(conn, busy_timeout_ms=busy_timeout_ms)
        conn.execute("BEGIN IMMEDIATE")
        for stmt in SIDECAR_DDL_STATEMENTS:
            conn.execute(stmt)
        conn.execute(
            """
            INSERT INTO tracking_schema_metadata
                (singleton_id, schema_version, execution_scope, created_at_utc, sidecar_instance_id)
            VALUES (1, ?, ?, ?, ?)
            """,
            (
                EXPECTED_SIDECAR_SCHEMA_VERSION,
                EXPECTED_EXECUTION_SCOPE,
                manifest.enrolled_at_utc,
                f"sc-{uuid.uuid4().hex}",
            ),
        )
        conn.execute(
            """
            INSERT INTO tracking_enrollment
                (campaign_id, enrollment_schema_version, registry_config_sha256, tracking_mode,
                 backend_identity, experiment_namespace, enrolled_at_utc, enrollment_digest,
                 max_observed_registry_seq, updated_at_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                manifest.campaign_id,
                manifest.enrollment_schema_version,
                manifest.registry_config_sha256,
                manifest.tracking_mode,
                manifest.backend_identity,
                manifest.experiment_namespace,
                manifest.enrolled_at_utc,
                manifest.enrollment_digest,
                int(initial_registry_seq),
                manifest.enrolled_at_utc,
            ),
        )
        conn.execute("COMMIT")
        return report
    except TrackingPrivacyError:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    except sqlite3.Error as exc:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
    finally:
        if conn is not None:
            conn.close()


class SidecarLedger:
    """Short-transaction SQLite sidecar gateway (never holds write tx across backend I/O)."""

    def __init__(
        self,
        sidecar_path: Path,
        *,
        busy_timeout_ms: int = DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
    ) -> None:
        if not sidecar_path.exists() or not sidecar_path.is_file():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_UNAVAILABLE)
        self._path = sidecar_path
        self._busy_timeout_ms = int(busy_timeout_ms)
        self._verify_existing_schema()

    def _connect(self) -> tuple[sqlite3.Connection, EffectivePragmaReport]:
        try:
            conn = sqlite3.connect(
                str(self._path),
                isolation_level=None,
                timeout=self._busy_timeout_ms / 1000.0,
            )
            conn.row_factory = sqlite3.Row
            report = _apply_and_verify_pragmas(conn, busy_timeout_ms=self._busy_timeout_ms)
            return conn, report
        except TrackingPrivacyError:
            raise
        except sqlite3.Error as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc

    def _verify_existing_schema(self) -> None:
        conn, _ = self._connect()
        try:
            chk = conn.execute("PRAGMA quick_check(1)").fetchone()
            if chk is None or chk[0] != "ok":
                raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT)
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if not EXPECTED_SIDECAR_TABLES.issubset(tables):
                raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT)
            meta = conn.execute("SELECT schema_version, execution_scope FROM tracking_schema_metadata").fetchall()
            if len(meta) != 1 or meta[0]["schema_version"] != SIDECAR_SCHEMA_VERSION or meta[0]["execution_scope"] != EXPECTED_EXECUTION_SCOPE:
                raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT)
        except sqlite3.Error as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def get_effective_pragmas(self) -> EffectivePragmaReport:
        conn, report = self._connect()
        conn.close()
        return report

    def get_operation(self, op_id: str) -> OperationRecord | None:
        conn, _ = self._connect()
        try:
            row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (op_id,)).fetchone()
            return None if row is None else _row_to_op(row)
        finally:
            conn.close()

    def record_intent(
        self,
        *,
        identity: CanonicalOperationIdentity,
        create_payload_sha256: str,
        now_utc: str,
    ) -> tuple[OperationRecord, TrackingDiagnostic | None]:
        """Persist operation intention (idempotent replay if exact match, CONFLICT if mismatch).

        Also enforces full SHA-256 identity digest verification on short op_id collision.
        """

        if type(identity) is not CanonicalOperationIdentity:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        validate_sha256(create_payload_sha256)
        # Recompute full SHA-256 independently from fields to detect forged short op_id collision.
        recomputed = derive_canonical_operation_identity(
            backend_identity=identity.backend_identity,
            experiment_namespace=identity.experiment_namespace,
            scope=identity.scope,
            campaign_id=identity.campaign_id,
            experiment_id=identity.experiment_id,
            attempt=identity.attempt,
            op_type=identity.op_type,
            immutable_seq=identity.immutable_seq,
        )
        if recomputed.full_identity_sha256 != identity.full_identity_sha256 or recomputed.op_id != identity.op_id:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            enr = conn.execute(
                "SELECT campaign_id, backend_identity, experiment_namespace FROM tracking_enrollment"
            ).fetchall()
            if (
                len(enr) != 1
                or enr[0]["campaign_id"] != identity.campaign_id
                or enr[0]["backend_identity"] != identity.backend_identity
                or enr[0]["experiment_namespace"] != identity.experiment_namespace
            ):
                conn.execute("ROLLBACK")
                raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

            existing = conn.execute(
                "SELECT * FROM tracking_operations WHERE op_id = ?",
                (identity.op_id,),
            ).fetchone()
            if existing is not None:
                op = _row_to_op(existing)
                same_identity = (
                    op.scope == identity.scope
                    and op.op_type == identity.op_type
                    and op.campaign_id == identity.campaign_id
                    and op.experiment_id == identity.experiment_id
                    and op.attempt == identity.attempt
                    and op.backend_identity == identity.backend_identity
                    and op.experiment_namespace == identity.experiment_namespace
                    and op.immutable_seq == identity.immutable_seq
                )
                if not same_identity:
                    diag = build_safe_diagnostic(
                        TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                        severity=TrackingSeverity.ERROR,
                        retry_class=TrackingOutcome.CONFLICT,
                    )
                    self._insert_diag(conn, op.op_id, diag, now_utc)
                    conn.execute("COMMIT")
                    return op, diag
                if op.create_payload_sha256 != create_payload_sha256:
                    diag = build_safe_diagnostic(
                        TrackingErrorCode.TRK_PARAM_CONFLICT,
                        severity=TrackingSeverity.ERROR,
                        retry_class=TrackingOutcome.CONFLICT,
                    )
                    self._insert_diag(conn, op.op_id, diag, now_utc)
                    conn.execute("COMMIT")
                    return op, diag
                conn.execute("COMMIT")
                return op, None

            # Logical uniqueness check prevents a different op_id taking same logical slot.
            logical_dup = conn.execute(
                """
                SELECT * FROM tracking_operations
                WHERE campaign_id = ? AND experiment_id = ? AND attempt = ?
                  AND backend_identity = ? AND experiment_namespace = ?
                  AND op_type = ? AND immutable_seq = ?
                """,
                (
                    identity.campaign_id,
                    identity.experiment_id,
                    identity.attempt,
                    identity.backend_identity,
                    identity.experiment_namespace,
                    identity.op_type,
                    identity.immutable_seq,
                ),
            ).fetchone()
            if logical_dup is not None:
                op = _row_to_op(logical_dup)
                diag = build_safe_diagnostic(
                    TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.CONFLICT,
                )
                self._insert_diag(conn, op.op_id, diag, now_utc)
                conn.execute("COMMIT")
                return op, diag

            conn.execute(
                """
                INSERT INTO tracking_operations
                    (op_id, scope, op_type, campaign_id, experiment_id, attempt,
                     backend_identity, experiment_namespace, immutable_seq, create_payload_sha256,
                     op_state, retry_count, last_diag_code, last_safe_template_id,
                     created_at_utc, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, ?, ?)
                """,
                (
                    identity.op_id,
                    identity.scope,
                    identity.op_type,
                    identity.campaign_id,
                    identity.experiment_id,
                    identity.attempt,
                    identity.backend_identity,
                    identity.experiment_namespace,
                    identity.immutable_seq,
                    create_payload_sha256,
                    DurableOpState.INTENT_RECORDED.value,
                    now_utc,
                    now_utc,
                ),
            )
            row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (identity.op_id,)).fetchone()
            conn.execute("COMMIT")
            return _row_to_op(row), None
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def _insert_diag(
        self,
        conn: sqlite3.Connection,
        op_id: str | None,
        diagnostic: TrackingDiagnostic,
        now_utc: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO tracking_diagnostics
                (op_id, diag_code, safe_template_id, severity, retry_class, recorded_at_utc)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                op_id,
                diagnostic.diag_code.value,
                diagnostic.safe_template_id,
                diagnostic.severity.value,
                diagnostic.retry_class.value,
                now_utc,
            ),
        )

    def append_diagnostic(
        self,
        *,
        op_id: str | None,
        diagnostic: TrackingDiagnostic,
        now_utc: str,
    ) -> None:
        if type(diagnostic) is not TrackingDiagnostic:
            diagnostic = sanitize_unexpected_error()
        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._insert_diag(conn, op_id, diagnostic, now_utc)
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def _expire_if_needed(self, conn: sqlite3.Connection, op_id: str, now_utc: str) -> bool:
        """If an ACTIVE claim is expired, mark EXPIRED_UNCERTAIN and escalate SUBMITTING."""

        claim = conn.execute(
            "SELECT * FROM tracking_submission_claims WHERE op_id = ?",
            (op_id,),
        ).fetchone()
        if claim is None or claim["claim_state"] != ClaimState.ACTIVE.value:
            return False
        if parse_utc(claim["expires_at_utc"]) > parse_utc(now_utc):
            return False
        conn.execute(
            "UPDATE tracking_submission_claims SET claim_state = ? WHERE op_id = ? AND fence_seq = ? AND claim_state = 'ACTIVE'",
            (ClaimState.EXPIRED_UNCERTAIN.value, op_id, claim["fence_seq"]),
        )
        op = conn.execute("SELECT op_state FROM tracking_operations WHERE op_id = ?", (op_id,)).fetchone()
        if op is not None and op["op_state"] in (DurableOpState.SUBMITTING.value, DurableOpState.CLAIM_ACQUIRED.value):
            target = (
                DurableOpState.UNKNOWN_OUTCOME
                if op["op_state"] == DurableOpState.SUBMITTING.value
                else DurableOpState.RECONCILIATION_REQUIRED
            )
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            conn.execute(
                """
                UPDATE tracking_operations
                SET op_state = ?, last_diag_code = ?, last_safe_template_id = ?, updated_at_utc = ?
                WHERE op_id = ?
                """,
                (target.value, diag.diag_code.value, diag.safe_template_id, now_utc, op_id),
            )
            self._insert_diag(conn, op_id, diag, now_utc)
        return True

    def expire_stale_claims(self, *, now_utc: str) -> int:
        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT op_id FROM tracking_submission_claims WHERE claim_state = 'ACTIVE'"
            ).fetchall()
            expired = 0
            for r in rows:
                if self._expire_if_needed(conn, r["op_id"], now_utc):
                    expired += 1
            conn.execute("COMMIT")
            return expired
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def acquire_submit_claim(
        self,
        *,
        op_id: str,
        owner_id: str,
        now_utc: str,
        ttl_seconds: int = DEFAULT_CLAIM_LEASE_TTL_SECONDS,
        max_explicit_retries: int = DEFAULT_MAX_EXPLICIT_RETRIES,
    ) -> ClaimHandle | None:
        """Atomically acquire a fenced claim strictly for initial submit or DEFINITIVE_NO_SIDE_EFFECT retry.

        NEVER grants a submit claim for UNKNOWN_OUTCOME, RECONCILIATION_REQUIRED, or EXPIRED_UNCERTAIN.
        """

        if type(ttl_seconds) is not int or ttl_seconds < 1:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        expires_utc = add_seconds_utc(now_utc, ttl_seconds)
        token = secrets.token_hex(16)

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._expire_if_needed(conn, op_id, now_utc)
            op_row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (op_id,)).fetchone()
            if op_row is None:
                conn.execute("ROLLBACK")
                return None
            op_state = DurableOpState(op_row["op_state"])
            if op_state not in (DurableOpState.INTENT_RECORDED, DurableOpState.DEFINITIVE_NO_SIDE_EFFECT):
                conn.execute("COMMIT")
                return None
            if op_state == DurableOpState.DEFINITIVE_NO_SIDE_EFFECT and int(op_row["retry_count"]) >= max_explicit_retries:
                conn.execute("COMMIT")
                return None

            claim = conn.execute("SELECT * FROM tracking_submission_claims WHERE op_id = ?", (op_id,)).fetchone()
            if claim is None:
                new_fence = 1
                conn.execute(
                    """
                    INSERT INTO tracking_submission_claims
                        (op_id, claim_token, fence_seq, claim_state, owner_id, claimed_at_utc, expires_at_utc)
                    VALUES (?, ?, ?, 'ACTIVE', ?, ?, ?)
                    """,
                    (op_id, token, new_fence, owner_id, now_utc, expires_utc),
                )
            else:
                if claim["claim_state"] != ClaimState.RELEASED.value:
                    conn.execute("COMMIT")
                    return None
                new_fence = int(claim["fence_seq"]) + 1
                cur = conn.execute(
                    """
                    UPDATE tracking_submission_claims
                    SET claim_token = ?, fence_seq = ?, claim_state = 'ACTIVE',
                        owner_id = ?, claimed_at_utc = ?, expires_at_utc = ?
                    WHERE op_id = ? AND fence_seq = ? AND claim_state = 'RELEASED'
                    """,
                    (token, new_fence, owner_id, now_utc, expires_utc, op_id, claim["fence_seq"]),
                )
                if cur.rowcount != 1:
                    conn.execute("COMMIT")
                    return None

            inc_retry = 1 if op_state == DurableOpState.DEFINITIVE_NO_SIDE_EFFECT else 0
            conn.execute(
                """
                UPDATE tracking_operations
                SET op_state = ?, retry_count = retry_count + ?, updated_at_utc = ?
                WHERE op_id = ?
                """,
                (DurableOpState.CLAIM_ACQUIRED.value, inc_retry, now_utc, op_id),
            )
            conn.execute("COMMIT")
            return ClaimHandle(
                op_id=op_id,
                claim_token=token,
                fence_seq=new_fence,
                owner_id=owner_id,
                expires_at_utc=expires_utc,
            )
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def acquire_reconcile_claim(
        self,
        *,
        op_id: str,
        owner_id: str,
        now_utc: str,
        ttl_seconds: int = DEFAULT_CLAIM_LEASE_TTL_SECONDS,
    ) -> ClaimHandle | None:
        """Atomically acquire a read-only reconciliation claim (never authorizes create)."""

        if type(ttl_seconds) is not int or ttl_seconds < 1:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        expires_utc = add_seconds_utc(now_utc, ttl_seconds)
        token = secrets.token_hex(16)

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._expire_if_needed(conn, op_id, now_utc)
            op_row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (op_id,)).fetchone()
            if op_row is None:
                conn.execute("ROLLBACK")
                return None
            op_state = DurableOpState(op_row["op_state"])
            if op_state not in (DurableOpState.UNKNOWN_OUTCOME, DurableOpState.RECONCILIATION_REQUIRED):
                conn.execute("COMMIT")
                return None

            claim = conn.execute("SELECT * FROM tracking_submission_claims WHERE op_id = ?", (op_id,)).fetchone()
            if claim is None:
                new_fence = 1
                conn.execute(
                    """
                    INSERT INTO tracking_submission_claims
                        (op_id, claim_token, fence_seq, claim_state, owner_id, claimed_at_utc, expires_at_utc)
                    VALUES (?, ?, ?, 'ACTIVE', ?, ?, ?)
                    """,
                    (op_id, token, new_fence, owner_id, now_utc, expires_utc),
                )
            else:
                if claim["claim_state"] not in (ClaimState.RELEASED.value, ClaimState.EXPIRED_UNCERTAIN.value):
                    conn.execute("COMMIT")
                    return None
                new_fence = int(claim["fence_seq"]) + 1
                cur = conn.execute(
                    """
                    UPDATE tracking_submission_claims
                    SET claim_token = ?, fence_seq = ?, claim_state = 'ACTIVE',
                        owner_id = ?, claimed_at_utc = ?, expires_at_utc = ?
                    WHERE op_id = ? AND fence_seq = ? AND claim_state IN ('RELEASED', 'EXPIRED_UNCERTAIN')
                    """,
                    (token, new_fence, owner_id, now_utc, expires_utc, op_id, claim["fence_seq"]),
                )
                if cur.rowcount != 1:
                    conn.execute("COMMIT")
                    return None

            if op_state == DurableOpState.UNKNOWN_OUTCOME:
                conn.execute(
                    "UPDATE tracking_operations SET op_state = ?, updated_at_utc = ? WHERE op_id = ?",
                    (DurableOpState.RECONCILIATION_REQUIRED.value, now_utc, op_id),
                )
            conn.execute("COMMIT")
            return ClaimHandle(
                op_id=op_id,
                claim_token=token,
                fence_seq=new_fence,
                owner_id=owner_id,
                expires_at_utc=expires_utc,
            )
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def _verify_active_claim(self, conn: sqlite3.Connection, claim: ClaimHandle, *, now_utc: str) -> bool:
        """Verify token, fence_seq, ACTIVE state, AND non-expiration inside the same write tx.

        If an ACTIVE row matches token & fence but expires_at_utc <= now_utc, transition it to
        EXPIRED_UNCERTAIN and escalate SUBMITTING/CLAIM_ACQUIRED atomically (P12-A22-007).
        """

        row = conn.execute(
            """
            SELECT claim_state, expires_at_utc FROM tracking_submission_claims
            WHERE op_id = ? AND claim_token = ? AND fence_seq = ? AND claim_state = 'ACTIVE'
            """,
            (claim.op_id, claim.claim_token, claim.fence_seq),
        ).fetchone()
        if row is None:
            return False
        if parse_utc(row["expires_at_utc"]) <= parse_utc(now_utc):
            self._expire_if_needed(conn, claim.op_id, now_utc)
            return False
        return True

    def mark_submitting(self, *, claim: ClaimHandle, now_utc: str) -> bool:
        """Durability barrier committed strictly BEFORE invoking any backend adapter."""

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not self._verify_active_claim(conn, claim, now_utc=now_utc):
                conn.execute("COMMIT")
                return False
            op = conn.execute("SELECT op_state FROM tracking_operations WHERE op_id = ?", (claim.op_id,)).fetchone()
            if op is None or not is_transition_allowed(DurableOpState(op["op_state"]), DurableOpState.SUBMITTING):
                conn.execute("COMMIT")
                return False
            conn.execute(
                "UPDATE tracking_operations SET op_state = ?, updated_at_utc = ? WHERE op_id = ?",
                (DurableOpState.SUBMITTING.value, now_utc, claim.op_id),
            )
            conn.execute("COMMIT")
            return True
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def commit_outcome(
        self,
        *,
        claim: ClaimHandle,
        to_state: DurableOpState,
        diagnostic: TrackingDiagnostic | None,
        now_utc: str,
    ) -> bool:
        """Fenced state transition releasing the active claim atomically (rejects stale/expired workers)."""

        if to_state == DurableOpState.CONFIRMED_SUCCESS:
            # Confirmed success MUST go through commit_confirmed_* to write the mapping atomically.
            raise TrackingPrivacyError(TrackingErrorCode.TRK_UNSUPPORTED_OPERATION)
        if to_state == DurableOpState.ABANDONED_NO_RUN_CONFIRMED:
            # Disabled fail-closed per D-12.2-04.
            raise TrackingPrivacyError(TrackingErrorCode.TRK_UNSUPPORTED_OPERATION)

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not self._verify_active_claim(conn, claim, now_utc=now_utc):
                conn.execute("COMMIT")
                return False
            op = conn.execute("SELECT op_state FROM tracking_operations WHERE op_id = ?", (claim.op_id,)).fetchone()
            if op is None:
                conn.execute("COMMIT")
                return False
            cur_state = DurableOpState(op["op_state"])
            if to_state != cur_state and not is_transition_allowed(cur_state, to_state):
                conn.execute("COMMIT")
                return False

            d_code = diagnostic.diag_code.value if diagnostic is not None else None
            d_tpl = diagnostic.safe_template_id if diagnostic is not None else None
            conn.execute(
                """
                UPDATE tracking_operations
                SET op_state = ?, last_diag_code = ?, last_safe_template_id = ?, updated_at_utc = ?
                WHERE op_id = ?
                """,
                (to_state.value, d_code, d_tpl, now_utc, claim.op_id),
            )
            if diagnostic is not None:
                self._insert_diag(conn, claim.op_id, diagnostic, now_utc)
            cur = conn.execute(
                """
                UPDATE tracking_submission_claims
                SET claim_state = 'RELEASED'
                WHERE op_id = ? AND claim_token = ? AND fence_seq = ? AND claim_state = 'ACTIVE'
                """,
                (claim.op_id, claim.claim_token, claim.fence_seq),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return False
            conn.execute("COMMIT")
            return True
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def commit_confirmed_campaign(
        self,
        *,
        claim: ClaimHandle,
        backend_experiment_id: str,
        backend_run_id: str,
        now_utc: str,
    ) -> bool:
        """Atomically persist campaign mapping + CONFIRMED_SUCCESS + RELEASED claim (fenced + unexpired)."""

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not self._verify_active_claim(conn, claim, now_utc=now_utc):
                conn.execute("COMMIT")
                return False
            op_row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (claim.op_id,)).fetchone()
            if op_row is None:
                conn.execute("COMMIT")
                return False
            op = _row_to_op(op_row)
            if op.scope != "CAMPAIGN" or not is_transition_allowed(op.op_state, DurableOpState.CONFIRMED_SUCCESS):
                conn.execute("COMMIT")
                return False

            conn.execute(
                """
                INSERT INTO campaign_run_mappings
                    (campaign_id, backend_identity, experiment_namespace,
                     backend_experiment_id, backend_run_id, op_id, create_payload_sha256, confirmed_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    op.campaign_id,
                    op.backend_identity,
                    op.experiment_namespace,
                    backend_experiment_id,
                    backend_run_id,
                    op.op_id,
                    op.create_payload_sha256,
                    now_utc,
                ),
            )
            conn.execute(
                "UPDATE tracking_operations SET op_state = ?, updated_at_utc = ? WHERE op_id = ?",
                (DurableOpState.CONFIRMED_SUCCESS.value, now_utc, op.op_id),
            )
            cur = conn.execute(
                """
                UPDATE tracking_submission_claims
                SET claim_state = 'RELEASED'
                WHERE op_id = ? AND claim_token = ? AND fence_seq = ? AND claim_state = 'ACTIVE'
                """,
                (claim.op_id, claim.claim_token, claim.fence_seq),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return False
            conn.execute("COMMIT")
            return True
        except sqlite3.IntegrityError:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            return False
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def commit_confirmed_attempt(
        self,
        *,
        claim: ClaimHandle,
        backend_experiment_id: str,
        backend_run_id: str,
        parent_backend_run_id: str,
        now_utc: str,
    ) -> bool:
        """Atomically persist attempt mapping + CONFIRMED_SUCCESS + RELEASED claim (fenced + unexpired)."""

        conn, _ = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not self._verify_active_claim(conn, claim, now_utc=now_utc):
                conn.execute("COMMIT")
                return False
            op_row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (claim.op_id,)).fetchone()
            if op_row is None:
                conn.execute("COMMIT")
                return False
            op = _row_to_op(op_row)
            if op.scope != "ATTEMPT" or not is_transition_allowed(op.op_state, DurableOpState.CONFIRMED_SUCCESS):
                conn.execute("COMMIT")
                return False

            parent = conn.execute(
                """
                SELECT backend_run_id FROM campaign_run_mappings
                WHERE campaign_id = ? AND backend_identity = ? AND experiment_namespace = ?
                """,
                (op.campaign_id, op.backend_identity, op.experiment_namespace),
            ).fetchone()
            if parent is None or parent["backend_run_id"] != parent_backend_run_id:
                conn.execute("COMMIT")
                return False

            conn.execute(
                """
                INSERT INTO attempt_run_mappings
                    (campaign_id, experiment_id, attempt, backend_identity, experiment_namespace,
                     backend_experiment_id, backend_run_id, parent_backend_run_id,
                     op_id, create_payload_sha256, confirmed_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    op.campaign_id,
                    op.experiment_id,
                    op.attempt,
                    op.backend_identity,
                    op.experiment_namespace,
                    backend_experiment_id,
                    backend_run_id,
                    parent_backend_run_id,
                    op.op_id,
                    op.create_payload_sha256,
                    now_utc,
                ),
            )
            conn.execute(
                "UPDATE tracking_operations SET op_state = ?, updated_at_utc = ? WHERE op_id = ?",
                (DurableOpState.CONFIRMED_SUCCESS.value, now_utc, op.op_id),
            )
            cur = conn.execute(
                """
                UPDATE tracking_submission_claims
                SET claim_state = 'RELEASED'
                WHERE op_id = ? AND claim_token = ? AND fence_seq = ? AND claim_state = 'ACTIVE'
                """,
                (claim.op_id, claim.claim_token, claim.fence_seq),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                return False
            conn.execute("COMMIT")
            return True
        except sqlite3.IntegrityError:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            return False
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise TrackingPrivacyError(TrackingErrorCode.TRK_SIDECAR_CORRUPT) from exc
        finally:
            conn.close()

    def get_campaign_mapping(
        self,
        *,
        campaign_id: str,
        backend_identity: str,
        experiment_namespace: str,
    ) -> CampaignRunMapping | None:
        conn, _ = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM campaign_run_mappings
                WHERE campaign_id = ? AND backend_identity = ? AND experiment_namespace = ?
                """,
                (campaign_id, backend_identity, experiment_namespace),
            ).fetchone()
            return None if row is None else CampaignRunMapping.model_validate(dict(row))
        finally:
            conn.close()

    def get_attempt_mapping(
        self,
        *,
        campaign_id: str,
        experiment_id: str,
        attempt: int,
        backend_identity: str,
        experiment_namespace: str,
    ) -> AttemptRunMapping | None:
        conn, _ = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM attempt_run_mappings
                WHERE campaign_id = ? AND experiment_id = ? AND attempt = ?
                  AND backend_identity = ? AND experiment_namespace = ?
                """,
                (campaign_id, experiment_id, attempt, backend_identity, experiment_namespace),
            ).fetchone()
            return None if row is None else AttemptRunMapping.model_validate(dict(row))
        finally:
            conn.close()

    def list_redacted_operations(self) -> tuple[RedactedOperationView, ...]:
        """Return safe inspection summaries strictly omitting internal claim tokens/IDs."""

        conn, _ = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT o.op_id, o.scope, o.campaign_id, o.experiment_id, o.attempt,
                       o.op_state, o.retry_count, o.last_diag_code, o.last_safe_template_id,
                       c.claim_state
                FROM tracking_operations o
                LEFT JOIN tracking_submission_claims c ON c.op_id = o.op_id
                ORDER BY o.created_at_utc, o.op_id
                """
            ).fetchall()
            out: list[RedactedOperationView] = []
            for r in rows:
                cs = r["claim_state"]
                out.append(
                    RedactedOperationView(
                        op_id=r["op_id"],
                        scope=r["scope"],
                        campaign_id=r["campaign_id"],
                        experiment_id=r["experiment_id"],
                        attempt=r["attempt"],
                        op_state=DurableOpState(r["op_state"]),
                        retry_count=r["retry_count"],
                        last_diag_code=r["last_diag_code"],
                        last_safe_template_id=r["last_safe_template_id"],
                        has_active_claim_redacted=(cs == ClaimState.ACTIVE.value),
                        has_expired_claim_redacted=(cs == ClaimState.EXPIRED_UNCERTAIN.value),
                    )
                )
            return tuple(out)
        finally:
            conn.close()

    def request_operator_abandonment(self, *args: Any, **kwargs: Any) -> TrackingDiagnostic:
        """Disabled fail-closed per D-12.2-04: no caller/flag/fake operator may abandon."""

        diag = build_safe_diagnostic(
            TrackingErrorCode.TRK_UNSUPPORTED_OPERATION,
            severity=TrackingSeverity.ERROR,
            retry_class=TrackingOutcome.PERMANENT_FAILURE,
        )
        return diag

    def verify_confirmed_mapping_correspondence(self, op: OperationRecord) -> bool:
        """Verify a CONFIRMED_SUCCESS operation has an intact matching mapping (P12-A22-004)."""

        if op.op_state != DurableOpState.CONFIRMED_SUCCESS:
            return False
        if op.scope == "CAMPAIGN":
            cm = self.get_campaign_mapping(
                campaign_id=op.campaign_id,
                backend_identity=op.backend_identity,
                experiment_namespace=op.experiment_namespace,
            )
            return (
                cm is not None
                and cm.op_id == op.op_id
                and cm.create_payload_sha256 == op.create_payload_sha256
            )
        am = self.get_attempt_mapping(
            campaign_id=op.campaign_id,
            experiment_id=op.experiment_id,
            attempt=op.attempt,
            backend_identity=op.backend_identity,
            experiment_namespace=op.experiment_namespace,
        )
        if am is None or am.op_id != op.op_id or am.create_payload_sha256 != op.create_payload_sha256:
            return False
        cm = self.get_campaign_mapping(
            campaign_id=op.campaign_id,
            backend_identity=op.backend_identity,
            experiment_namespace=op.experiment_namespace,
        )
        return cm is not None and cm.backend_run_id == am.parent_backend_run_id

    def get_pending_reconcile_op_ids(self, *, limit: int) -> tuple[str, ...]:
        conn, _ = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT op_id FROM tracking_operations
                WHERE op_state IN ('UNKNOWN_OUTCOME', 'RECONCILIATION_REQUIRED')
                ORDER BY updated_at_utc, op_id
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            return tuple(r["op_id"] for r in rows)
        finally:
            conn.close()


def read_operation_readonly(sidecar_path: Path, op_id: str) -> OperationRecord | None:
    """Strictly read-only SQLite inspection (?mode=ro) with zero PRAGMA journal/write mutations (P12-A22-002)."""

    if not sidecar_path.exists() or not sidecar_path.is_file():
        return None
    uri = f"file:{sidecar_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM tracking_operations WHERE op_id = ?", (op_id,)).fetchone()
        return None if row is None else _row_to_op(row)
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            conn.close()


def read_pending_reconcile_op_ids_readonly(sidecar_path: Path, *, limit: int) -> tuple[str, ...]:
    """Strictly read-only pending-op listing (?mode=ro) with zero sidecar mutations (P12-A22-002)."""

    if not sidecar_path.exists() or not sidecar_path.is_file():
        return ()
    uri = f"file:{sidecar_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        rows = conn.execute(
            """
            SELECT op_id FROM tracking_operations
            WHERE op_state IN ('UNKNOWN_OUTCOME', 'RECONCILIATION_REQUIRED')
            ORDER BY updated_at_utc, op_id
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        return tuple(r[0] for r in rows)
    except sqlite3.Error:
        return ()
    finally:
        if conn is not None:
            conn.close()


def read_campaign_mapping_readonly(
    sidecar_path: Path,
    *,
    campaign_id: str,
    backend_identity: str,
    experiment_namespace: str,
) -> CampaignRunMapping | None:
    if not sidecar_path.exists() or not sidecar_path.is_file():
        return None
    uri = f"file:{sidecar_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM campaign_run_mappings
            WHERE campaign_id = ? AND backend_identity = ? AND experiment_namespace = ?
            """,
            (campaign_id, backend_identity, experiment_namespace),
        ).fetchone()
        return None if row is None else CampaignRunMapping.model_validate(dict(row))
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            conn.close()


def read_attempt_mapping_readonly(
    sidecar_path: Path,
    *,
    campaign_id: str,
    experiment_id: str,
    attempt: int,
    backend_identity: str,
    experiment_namespace: str,
) -> AttemptRunMapping | None:
    if not sidecar_path.exists() or not sidecar_path.is_file():
        return None
    uri = f"file:{sidecar_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM attempt_run_mappings
            WHERE campaign_id = ? AND experiment_id = ? AND attempt = ?
              AND backend_identity = ? AND experiment_namespace = ?
            """,
            (campaign_id, experiment_id, attempt, backend_identity, experiment_namespace),
        ).fetchone()
        return None if row is None else AttemptRunMapping.model_validate(dict(row))
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            conn.close()
