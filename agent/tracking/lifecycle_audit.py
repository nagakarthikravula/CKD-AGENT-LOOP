"""Stage 12.4 post-commit lifecycle tracking, stale-observation ordering (P12-A17-004),
durable SQLite observation persistence, and structured audit integration.

MLflow remains strictly supplementary telemetry. A tracking success or failure never
determines authoritative campaign state, predictive completion, eligibility, or approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Callable

from agent.tracking.errors import TrackingOutcome
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter
from agent.tracking.models import AttemptTrackingPayload, CampaignMetadataProjection, TrackingOperationResult


class ObservationDisposition(str, Enum):
    """Disposition for post-commit lifecycle tracking observations (P12-A17-004)."""

    APPLIED = "APPLIED"
    DUPLICATE_IGNORED = "DUPLICATE_IGNORED"
    STALE_IGNORED = "STALE_IGNORED"
    OUT_OF_ORDER_DEFERRED = "OUT_OF_ORDER_DEFERRED"
    CONFLICT_RECORDED = "CONFLICT_RECORDED"
    TRACKING_FAILED_ISOLATED = "TRACKING_FAILED_ISOLATED"


@dataclass(frozen=True)
class LifecycleAuditEntry:
    """Structured privacy-safe audit record distinguishing observed facts from unresolved outcomes."""

    observation_id: str
    campaign_id: str
    attempt_id: str | None
    lifecycle_state: str
    committed_seq: int
    tracking_destination: str
    disposition: ObservationDisposition
    tracking_outcome: TrackingOutcome | None
    reconciliation_required: bool
    safe_note: str


_DDL = (
    """
    CREATE TABLE IF NOT EXISTS lifecycle_observations (
        observation_id          TEXT    NOT NULL PRIMARY KEY,
        identity_digest         TEXT    NOT NULL,
        campaign_id             TEXT    NOT NULL,
        attempt_id              TEXT    NOT NULL DEFAULT '',
        lifecycle_state         TEXT    NOT NULL,
        committed_seq           INTEGER NOT NULL,
        resolved                INTEGER NOT NULL DEFAULT 0,
        reconciliation_required INTEGER NOT NULL DEFAULT 0,
        tracking_outcome        TEXT,
        updated_at_utc          TEXT    NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS lifecycle_high_water (
        campaign_id             TEXT    NOT NULL,
        attempt_id              TEXT    NOT NULL DEFAULT '',
        max_committed_seq       INTEGER NOT NULL,
        lifecycle_state         TEXT    NOT NULL,
        updated_at_utc          TEXT    NOT NULL,
        PRIMARY KEY (campaign_id, attempt_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS lifecycle_audit_log (
        audit_seq               INTEGER PRIMARY KEY AUTOINCREMENT,
        observation_id          TEXT    NOT NULL,
        campaign_id             TEXT    NOT NULL,
        attempt_id              TEXT,
        lifecycle_state         TEXT    NOT NULL,
        committed_seq           INTEGER NOT NULL,
        tracking_destination    TEXT    NOT NULL,
        disposition             TEXT    NOT NULL,
        tracking_outcome        TEXT,
        reconciliation_required INTEGER NOT NULL,
        safe_note               TEXT    NOT NULL,
        recorded_at_utc         TEXT    NOT NULL
    )
    """,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _compute_digest(campaign_id: str, attempt_id: str | None, lifecycle_state: str, committed_seq: int) -> str:
    payload = {
        "campaign_id": campaign_id,
        "attempt_id": attempt_id or "",
        "lifecycle_state": lifecycle_state,
        "committed_seq": committed_seq,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


class PostCommitLifecycleObserver:
    """Post-commit lifecycle observer enforcing P12-A17-004 ordering, durability & failure isolation.

    - Observes ONLY committed authoritative transitions (uncommitted rejected).
    - When ``store_path`` is supplied, persists observation IDs, identity digests,
      high-water committed_seq values, unresolved status, and audit entries in SQLite
      so process restarts preserve duplicate/stale/conflict detection.
    - Never marks unresolved (UNKNOWN_OUTCOME / reconciliation_required=True) observations
      as permanently completed merely because their IDs were previously seen.
    - Supports an optional ``committed_verifier(campaign_id, attempt_id, lifecycle_state, committed_seq) -> bool``
      callback to verify actual committed registry state instead of trusting only a caller boolean.
    - Isolates tracking adapter exceptions so authoritative state is never mutated.
    """

    def __init__(
        self,
        adapter: LocalSyntheticMLflowAdapter,
        *,
        tracking_destination: str,
        store_path: Path | str | None = None,
        committed_verifier: Callable[[str, str | None, str, int], bool] | None = None,
    ) -> None:
        self._adapter = adapter
        self._tracking_destination = tracking_destination
        self._store_path = Path(store_path) if store_path is not None else None
        self._committed_verifier = committed_verifier

        # In-memory mirrors (used directly when store_path is None)
        self._obs_records: dict[str, dict[str, Any]] = {}
        self._high_water: dict[tuple[str, str], tuple[int, str]] = {}
        self._audit_log: list[LifecycleAuditEntry] = []

        if self._store_path is not None:
            self._store_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                for stmt in _DDL:
                    conn.execute(stmt)
                conn.commit()

    def _connect(self) -> sqlite3.Connection:
        assert self._store_path is not None
        conn = sqlite3.connect(str(self._store_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    @property
    def store_path(self) -> Path | None:
        return self._store_path

    @property
    def audit_log(self) -> tuple[LifecycleAuditEntry, ...]:
        if self._store_path is None:
            return tuple(self._audit_log)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT observation_id, campaign_id, attempt_id, lifecycle_state,
                       committed_seq, tracking_destination, disposition,
                       tracking_outcome, reconciliation_required, safe_note
                FROM lifecycle_audit_log
                ORDER BY audit_seq ASC
                """
            ).fetchall()
        return tuple(
            LifecycleAuditEntry(
                observation_id=r["observation_id"],
                campaign_id=r["campaign_id"],
                attempt_id=r["attempt_id"],
                lifecycle_state=r["lifecycle_state"],
                committed_seq=r["committed_seq"],
                tracking_destination=r["tracking_destination"],
                disposition=ObservationDisposition(r["disposition"]),
                tracking_outcome=TrackingOutcome(r["tracking_outcome"]) if r["tracking_outcome"] else None,
                reconciliation_required=bool(r["reconciliation_required"]),
                safe_note=r["safe_note"],
            )
            for r in rows
        )

    def _get_obs(self, observation_id: str) -> dict[str, Any] | None:
        if self._store_path is None:
            return self._obs_records.get(observation_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lifecycle_observations WHERE observation_id = ?",
                (observation_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def _get_high_water(self, campaign_id: str, attempt_id: str | None) -> tuple[int, str] | None:
        aid = attempt_id or ""
        if self._store_path is None:
            return self._high_water.get((campaign_id, aid))
        with self._connect() as conn:
            row = conn.execute(
                "SELECT max_committed_seq, lifecycle_state FROM lifecycle_high_water WHERE campaign_id = ? AND attempt_id = ?",
                (campaign_id, aid),
            ).fetchone()
        return (int(row["max_committed_seq"]), str(row["lifecycle_state"])) if row is not None else None

    def _persist_obs_and_hw(
        self,
        *,
        observation_id: str,
        identity_digest: str,
        campaign_id: str,
        attempt_id: str | None,
        lifecycle_state: str,
        committed_seq: int,
        resolved: bool,
        reconciliation_required: bool,
        tracking_outcome: TrackingOutcome | None,
        advance_hw: bool,
    ) -> None:
        aid = attempt_id or ""
        now = _utc_now()
        out_val = tracking_outcome.value if tracking_outcome is not None else None
        if self._store_path is None:
            self._obs_records[observation_id] = {
                "observation_id": observation_id,
                "identity_digest": identity_digest,
                "campaign_id": campaign_id,
                "attempt_id": aid,
                "lifecycle_state": lifecycle_state,
                "committed_seq": committed_seq,
                "resolved": int(resolved),
                "reconciliation_required": int(reconciliation_required),
                "tracking_outcome": out_val,
                "updated_at_utc": now,
            }
            if advance_hw:
                prev = self._high_water.get((campaign_id, aid))
                if prev is None or committed_seq >= prev[0]:
                    self._high_water[(campaign_id, aid)] = (committed_seq, lifecycle_state)
            return

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lifecycle_observations (
                    observation_id, identity_digest, campaign_id, attempt_id,
                    lifecycle_state, committed_seq, resolved, reconciliation_required,
                    tracking_outcome, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(observation_id) DO UPDATE SET
                    resolved = excluded.resolved,
                    reconciliation_required = excluded.reconciliation_required,
                    tracking_outcome = excluded.tracking_outcome,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (
                    observation_id,
                    identity_digest,
                    campaign_id,
                    aid,
                    lifecycle_state,
                    committed_seq,
                    int(resolved),
                    int(reconciliation_required),
                    out_val,
                    now,
                ),
            )
            if advance_hw:
                prev = conn.execute(
                    "SELECT max_committed_seq FROM lifecycle_high_water WHERE campaign_id = ? AND attempt_id = ?",
                    (campaign_id, aid),
                ).fetchone()
                if prev is None or committed_seq >= int(prev["max_committed_seq"]):
                    conn.execute(
                        """
                        INSERT INTO lifecycle_high_water (
                            campaign_id, attempt_id, max_committed_seq, lifecycle_state, updated_at_utc
                        ) VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(campaign_id, attempt_id) DO UPDATE SET
                            max_committed_seq = excluded.max_committed_seq,
                            lifecycle_state = excluded.lifecycle_state,
                            updated_at_utc = excluded.updated_at_utc
                        """,
                        (campaign_id, aid, committed_seq, lifecycle_state, now),
                    )
            conn.commit()

    def _record_audit(
        self,
        *,
        observation_id: str,
        campaign_id: str,
        attempt_id: str | None,
        lifecycle_state: str,
        committed_seq: int,
        disposition: ObservationDisposition,
        tracking_outcome: TrackingOutcome | None,
        reconciliation_required: bool,
        safe_note: str,
    ) -> LifecycleAuditEntry:
        entry = LifecycleAuditEntry(
            observation_id=observation_id,
            campaign_id=campaign_id,
            attempt_id=attempt_id,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            tracking_destination=self._tracking_destination,
            disposition=disposition,
            tracking_outcome=tracking_outcome,
            reconciliation_required=reconciliation_required,
            safe_note=safe_note,
        )
        if self._store_path is None:
            self._audit_log.append(entry)
        else:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO lifecycle_audit_log (
                        observation_id, campaign_id, attempt_id, lifecycle_state,
                        committed_seq, tracking_destination, disposition,
                        tracking_outcome, reconciliation_required, safe_note, recorded_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.observation_id,
                        entry.campaign_id,
                        entry.attempt_id,
                        entry.lifecycle_state,
                        entry.committed_seq,
                        entry.tracking_destination,
                        entry.disposition.value,
                        entry.tracking_outcome.value if entry.tracking_outcome else None,
                        int(entry.reconciliation_required),
                        entry.safe_note,
                        _utc_now(),
                    ),
                )
                conn.commit()
        return entry

    def _check_ordering(
        self,
        *,
        observation_id: str,
        campaign_id: str,
        attempt_id: str | None,
        lifecycle_state: str,
        committed_seq: int,
        committed: bool,
    ) -> tuple[LifecycleAuditEntry | None, str]:
        digest = _compute_digest(campaign_id, attempt_id, lifecycle_state, committed_seq)

        # Verify authoritative commitment (caller boolean + optional verifier callback)
        if not committed:
            return (
                self._record_audit(
                    observation_id=observation_id,
                    campaign_id=campaign_id,
                    attempt_id=attempt_id,
                    lifecycle_state=lifecycle_state,
                    committed_seq=committed_seq,
                    disposition=ObservationDisposition.OUT_OF_ORDER_DEFERRED,
                    tracking_outcome=TrackingOutcome.NOT_SUBMITTED,
                    reconciliation_required=False,
                    safe_note="Uncommitted transition rejected at post-commit boundary.",
                ),
                digest,
            )

        if self._committed_verifier is not None:
            try:
                verified = bool(self._committed_verifier(campaign_id, attempt_id, lifecycle_state, committed_seq))
            except Exception:
                verified = False
            if not verified:
                return (
                    self._record_audit(
                        observation_id=observation_id,
                        campaign_id=campaign_id,
                        attempt_id=attempt_id,
                        lifecycle_state=lifecycle_state,
                        committed_seq=committed_seq,
                        disposition=ObservationDisposition.OUT_OF_ORDER_DEFERRED,
                        tracking_outcome=TrackingOutcome.NOT_SUBMITTED,
                        reconciliation_required=True,
                        safe_note="Committed-state verifier could not confirm transition.",
                    ),
                    digest,
                )

        existing = self._get_obs(observation_id)
        if existing is not None:
            if existing["identity_digest"] != digest:
                return (
                    self._record_audit(
                        observation_id=observation_id,
                        campaign_id=campaign_id,
                        attempt_id=attempt_id,
                        lifecycle_state=lifecycle_state,
                        committed_seq=committed_seq,
                        disposition=ObservationDisposition.CONFLICT_RECORDED,
                        tracking_outcome=TrackingOutcome.CONFLICT,
                        reconciliation_required=True,
                        safe_note="Conflicting observation identity for existing observation_id.",
                    ),
                    digest,
                )
            if bool(existing["resolved"]) and not bool(existing["reconciliation_required"]):
                return (
                    self._record_audit(
                        observation_id=observation_id,
                        campaign_id=campaign_id,
                        attempt_id=attempt_id,
                        lifecycle_state=lifecycle_state,
                        committed_seq=committed_seq,
                        disposition=ObservationDisposition.DUPLICATE_IGNORED,
                        tracking_outcome=None,
                        reconciliation_required=False,
                        safe_note="Duplicate resolved observation_id ignored without backend write.",
                    ),
                    digest,
                )
            # Unresolved prior observation: allow retry/reconciliation rather than ignoring.
            return None, digest

        hw = self._get_high_water(campaign_id, attempt_id)
        if hw is not None:
            prev_seq, prev_state = hw
            if committed_seq < prev_seq:
                self._persist_obs_and_hw(
                    observation_id=observation_id,
                    identity_digest=digest,
                    campaign_id=campaign_id,
                    attempt_id=attempt_id,
                    lifecycle_state=lifecycle_state,
                    committed_seq=committed_seq,
                    resolved=True,
                    reconciliation_required=False,
                    tracking_outcome=None,
                    advance_hw=False,
                )
                return (
                    self._record_audit(
                        observation_id=observation_id,
                        campaign_id=campaign_id,
                        attempt_id=attempt_id,
                        lifecycle_state=lifecycle_state,
                        committed_seq=committed_seq,
                        disposition=ObservationDisposition.STALE_IGNORED,
                        tracking_outcome=None,
                        reconciliation_required=False,
                        safe_note="Stale observation older than high-water committed_seq ignored.",
                    ),
                    digest,
                )
            if committed_seq == prev_seq and lifecycle_state != prev_state:
                self._persist_obs_and_hw(
                    observation_id=observation_id,
                    identity_digest=digest,
                    campaign_id=campaign_id,
                    attempt_id=attempt_id,
                    lifecycle_state=lifecycle_state,
                    committed_seq=committed_seq,
                    resolved=False,
                    reconciliation_required=True,
                    tracking_outcome=TrackingOutcome.CONFLICT,
                    advance_hw=False,
                )
                return (
                    self._record_audit(
                        observation_id=observation_id,
                        campaign_id=campaign_id,
                        attempt_id=attempt_id,
                        lifecycle_state=lifecycle_state,
                        committed_seq=committed_seq,
                        disposition=ObservationDisposition.CONFLICT_RECORDED,
                        tracking_outcome=TrackingOutcome.CONFLICT,
                        reconciliation_required=True,
                        safe_note="Equal-sequence contradictory observation rejected and recorded as conflict.",
                    ),
                    digest,
                )

        return None, digest

    def observe_campaign(
        self,
        *,
        observation_id: str,
        metadata: CampaignMetadataProjection,
        lifecycle_state: str,
        committed_seq: int,
        committed: bool = True,
    ) -> LifecycleAuditEntry:
        early, digest = self._check_ordering(
            observation_id=observation_id,
            campaign_id=metadata.campaign_id,
            attempt_id=None,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            committed=committed,
        )
        if early is not None:
            return early

        try:
            res: TrackingOperationResult = self._adapter.record_campaign_metadata(metadata)
            outcome = res.outcome
            resolved = outcome == TrackingOutcome.CONFIRMED_SUCCESS
            reconcile = outcome == TrackingOutcome.UNKNOWN_OUTCOME
            disp = (
                ObservationDisposition.APPLIED
                if resolved
                else (
                    ObservationDisposition.CONFLICT_RECORDED
                    if outcome == TrackingOutcome.CONFLICT
                    else ObservationDisposition.TRACKING_FAILED_ISOLATED
                )
            )
            note = (
                "Campaign metadata observed post-commit."
                if disp == ObservationDisposition.APPLIED
                else "Non-success tracking outcome isolated from authoritative state."
            )
        except Exception:
            outcome = TrackingOutcome.UNKNOWN_OUTCOME
            resolved = False
            reconcile = True
            disp = ObservationDisposition.TRACKING_FAILED_ISOLATED
            note = "Tracking exception isolated; authoritative campaign state untouched."

        self._persist_obs_and_hw(
            observation_id=observation_id,
            identity_digest=digest,
            campaign_id=metadata.campaign_id,
            attempt_id=None,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            resolved=resolved,
            reconciliation_required=reconcile,
            tracking_outcome=outcome,
            advance_hw=resolved,
        )
        return self._record_audit(
            observation_id=observation_id,
            campaign_id=metadata.campaign_id,
            attempt_id=None,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            disposition=disp,
            tracking_outcome=outcome,
            reconciliation_required=reconcile,
            safe_note=note,
        )

    def observe_attempt(
        self,
        *,
        observation_id: str,
        payload: AttemptTrackingPayload,
        lifecycle_state: str,
        committed_seq: int,
        committed: bool = True,
    ) -> LifecycleAuditEntry:
        cid = payload.attempt.campaign_id
        aid = f"{payload.attempt.experiment_id}:a{payload.attempt.attempt}"
        early, digest = self._check_ordering(
            observation_id=observation_id,
            campaign_id=cid,
            attempt_id=aid,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            committed=committed,
        )
        if early is not None:
            return early

        try:
            res: TrackingOperationResult = self._adapter.record_attempt_payload(payload)
            outcome = res.outcome
            resolved = outcome == TrackingOutcome.CONFIRMED_SUCCESS
            reconcile = outcome == TrackingOutcome.UNKNOWN_OUTCOME
            disp = (
                ObservationDisposition.APPLIED
                if resolved
                else (
                    ObservationDisposition.CONFLICT_RECORDED
                    if outcome == TrackingOutcome.CONFLICT
                    else ObservationDisposition.TRACKING_FAILED_ISOLATED
                )
            )
            note = (
                "Attempt payload observed post-commit."
                if disp == ObservationDisposition.APPLIED
                else "Non-success attempt tracking outcome isolated."
            )
        except Exception:
            outcome = TrackingOutcome.UNKNOWN_OUTCOME
            resolved = False
            reconcile = True
            disp = ObservationDisposition.TRACKING_FAILED_ISOLATED
            note = "Tracking exception isolated; authoritative attempt state untouched."

        self._persist_obs_and_hw(
            observation_id=observation_id,
            identity_digest=digest,
            campaign_id=cid,
            attempt_id=aid,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            resolved=resolved,
            reconciliation_required=reconcile,
            tracking_outcome=outcome,
            advance_hw=resolved,
        )
        return self._record_audit(
            observation_id=observation_id,
            campaign_id=cid,
            attempt_id=aid,
            lifecycle_state=lifecycle_state,
            committed_seq=committed_seq,
            disposition=disp,
            tracking_outcome=outcome,
            reconciliation_required=reconcile,
            safe_note=note,
        )

    def export_audit_summary(self) -> list[dict[str, Any]]:
        """Privacy-safe serialized audit export for standalone review."""
        return [
            {
                "observation_id": e.observation_id,
                "campaign_id": e.campaign_id,
                "attempt_id": e.attempt_id,
                "lifecycle_state": e.lifecycle_state,
                "committed_seq": e.committed_seq,
                "tracking_destination": e.tracking_destination,
                "disposition": e.disposition.value,
                "tracking_outcome": e.tracking_outcome.value if e.tracking_outcome else None,
                "reconciliation_required": e.reconciliation_required,
                "safe_note": e.safe_note,
            }
            for e in self.audit_log
        ]
