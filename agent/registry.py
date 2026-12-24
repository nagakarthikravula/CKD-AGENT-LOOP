"""Domain campaign registry coordinating transactions, uniqueness, budgets, and recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import sqlite3
from typing import Any
import uuid

from agent.budget import (
    classify_prior_attempt_for_retry,
    derive_budget_snapshot,
)
from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import (
    BudgetExhaustedError,
    CampaignConfigurationMismatchError,
    CampaignPausedError,
    ClockAnomalyError,
    ControllerOwnershipError,
    DuplicateProposalError,
    IdentityCollisionError,
    IntegrityIncidentError,
    PersistenceError,
    ReconciliationRequiredError,
    RetryNotEligibleError,
    SequentialExecutionError,
)
from agent.mock_contracts import ExecutionOutcomeStatus, MockExecutionResult
from agent.recovery import assess_recovery_state
from agent.registry_models import (
    ALLOWED_ATTEMPT_TRANSITIONS,
    AttemptState,
    BudgetPolicy,
    BudgetSnapshot,
    CampaignRecord,
    CampaignState,
    ControllerLeaseRecord,
    DuplicateProposalRecord,
    ExecutionAttemptRecord,
    ExecutionReservation,
    ExperimentCategory,
    LogicalExperimentRecord,
    LogicalExperimentState,
    PersistentExecutionResult,
    RecoveryAssessment,
    RegistryEventRecord,
    ReservationDecision,
    RetryClassification,
    SessionRecord,
    SessionStatus,
    TERMINAL_ATTEMPT_STATES,
    UNRESOLVED_ATTEMPT_STATES,
    compute_immutable_campaign_policy_sha256,
)
from agent.signatures import canonicalize_active_hyperparameters, compute_experiment_signature
from agent.storage.sqlite_registry import SqliteCampaignRegistry, utc_now_iso
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import (
    CandidateExecutionStatus,
    CandidateResult,
    ErrorCode,
    ExperimentRequest,
    revalidate_candidate_result,
    revalidate_experiment_request,
    serialize_canonical_json,
)
from shared.validators import validate_identifier, validate_sha256


class CampaignRegistry:
    """High-level persistent campaign registry isolating policy from raw SQL."""

    def __init__(self, backend: SqliteCampaignRegistry) -> None:
        self.backend = backend

    def initialize_storage(self) -> None:
        self.backend.initialize()

    # ------------------------------------------------------------------
    # Campaign & Session Lifecycle
    # ------------------------------------------------------------------

    def initialize_campaign(
        self,
        config: AgentConfig,
        *,
        campaign_id: str,
        run_id: str,
        dataset_fingerprint: str,
        split_manifest_id: str,
    ) -> tuple[CampaignRecord, SessionRecord]:
        """Create a new campaign (fail-closed on existing/case-variant IDs) and open initial session."""

        ensure_execution_mode_supported(config)
        self.backend.initialize()
        cid = validate_identifier(campaign_id)
        rid = validate_identifier(run_id)
        ds_sha = validate_sha256(dataset_fingerprint)
        split_sha = validate_sha256(split_manifest_id)
        cid_cf = cid.casefold()
        BudgetPolicy.from_agent_config(config)

        policy_sha = compute_immutable_campaign_policy_sha256(
            config,
            dataset_fingerprint=ds_sha,
            split_manifest_id=split_sha,
        )
        cfg_json = json.dumps(config.model_dump(mode="json"), sort_keys=True, allow_nan=False)
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        deadline = (
            now_dt + timedelta(minutes=config.resource_policy.provisional_campaign_duration_minutes)
        ).isoformat()

        with self.backend.write_transaction() as conn:
            existing = conn.execute(
                "SELECT campaign_id FROM campaigns WHERE campaign_id_casefold = ?;",
                (cid_cf,),
            ).fetchone()
            if existing is not None:
                raise IdentityCollisionError(
                    f"Campaign {cid!r} conflicts case-insensitively with existing campaign {existing['campaign_id']!r}"
                )
            if cid != cid.lower():
                raise ValueError("New campaign_id must use lowercase ASCII")

            de = config.dataset_and_evaluation
            conn.execute(
                """
                INSERT INTO campaigns(
                    campaign_id, campaign_id_casefold, execution_mode,
                    config_snapshot_json, config_sha256,
                    dataset_version, dataset_fingerprint, split_manifest_id,
                    evaluation_protocol_version, training_protocol_version,
                    campaign_state, stop_reason,
                    optimization_closed, optimization_closed_at_utc, optimization_close_reason,
                    optimization_deadline_utc, last_observed_utc,
                    paused, pause_reason, paused_at_utc,
                    blocked_integrity, integrity_block_reason,
                    orchestration_state, created_at_utc, updated_at_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, NULL, NULL, ?, ?, 0, NULL, NULL, 0, NULL, 'CREATED', ?, ?);
                """,
                (
                    cid,
                    cid_cf,
                    config.project.execution_mode.value,
                    cfg_json,
                    policy_sha,
                    de.dataset_version,
                    ds_sha,
                    split_sha,
                    de.evaluation_protocol_version,
                    de.training_protocol_version,
                    CampaignState.ACTIVE.value,
                    deadline,
                    now,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO sessions(run_id, campaign_id, session_status, started_at_utc, ended_at_utc)
                VALUES (?, ?, ?, ?, NULL);
                """,
                (rid, cid, SessionStatus.ACTIVE.value, now),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=None,
                attempt=None,
                event_type="CAMPAIGN_CREATED",
                payload={"run_id": rid, "config_sha256": policy_sha},
                created_at_utc=now,
            )
            camp_row = conn.execute(
                "SELECT * FROM campaigns WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            sess_row = conn.execute(
                "SELECT * FROM sessions WHERE run_id = ?;",
                (rid,),
            ).fetchone()
            assert camp_row is not None and sess_row is not None
            return self.backend.row_to_campaign(camp_row), self.backend.row_to_session(sess_row)

    def open_campaign_session(
        self,
        config: AgentConfig,
        *,
        campaign_id: str,
        run_id: str,
        dataset_fingerprint: str,
        split_manifest_id: str,
    ) -> tuple[CampaignRecord, SessionRecord, RecoveryAssessment]:
        """Reopen an existing campaign under strict config/protocol verification and register session."""

        ensure_execution_mode_supported(config)
        cid = validate_identifier(campaign_id)
        rid = validate_identifier(run_id)
        ds_sha = validate_sha256(dataset_fingerprint)
        split_sha = validate_sha256(split_manifest_id)
        expected_sha = compute_immutable_campaign_policy_sha256(
            config,
            dataset_fingerprint=ds_sha,
            split_manifest_id=split_sha,
        )
        now = utc_now_iso()

        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM campaigns WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                cf_row = conn.execute(
                    "SELECT campaign_id FROM campaigns WHERE campaign_id_casefold = ?;",
                    (cid.casefold(),),
                ).fetchone()
                if cf_row is not None:
                    raise IdentityCollisionError(
                        f"Campaign ID {cid!r} collides case-insensitively with existing {cf_row['campaign_id']!r}"
                    )
                raise PersistenceError(f"Campaign {cid!r} does not exist")

            camp = self.backend.row_to_campaign(row)
            if camp.execution_mode != config.project.execution_mode:
                raise CampaignConfigurationMismatchError(
                    "Cannot change execution_mode on existing campaign"
                )
            if camp.config_sha256 != expected_sha:
                raise CampaignConfigurationMismatchError(
                    "Incompatible campaign configuration, dataset, split, or protocol on resume"
                )

            existing_sess = conn.execute(
                "SELECT * FROM sessions WHERE run_id = ?;",
                (rid,),
            ).fetchone()
            if existing_sess is not None:
                if existing_sess["campaign_id"] != cid:
                    raise IdentityCollisionError(
                        f"Session run_id {rid!r} already belongs to another campaign"
                    )
                sess_row = existing_sess
            else:
                conn.execute(
                    """
                    INSERT INTO sessions(run_id, campaign_id, session_status, started_at_utc, ended_at_utc)
                    VALUES (?, ?, ?, ?, NULL);
                    """,
                    (rid, cid, SessionStatus.ACTIVE.value, now),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="SESSION_OPENED",
                    payload={"run_id": rid},
                    created_at_utc=now,
                )
                sess_row = conn.execute(
                    "SELECT * FROM sessions WHERE run_id = ?;",
                    (rid,),
                ).fetchone()
                assert sess_row is not None

            attempt_rows = conn.execute(
                "SELECT * FROM execution_attempts WHERE campaign_id = ? ORDER BY id ASC;",
                (cid,),
            ).fetchall()
            attempts = [self.backend.row_to_attempt(r) for r in attempt_rows]
            assessment = assess_recovery_state(camp, attempts, current_run_id=rid)
            return camp, self.backend.row_to_session(sess_row), assessment

    # ------------------------------------------------------------------
    # Transactional Execution Reservation & Lifecycle Transitions
    # ------------------------------------------------------------------

    def _load_campaign_state_in_tx(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
    ) -> tuple[CampaignRecord, BudgetPolicy, list[LogicalExperimentRecord], list[ExecutionAttemptRecord], int]:
        camp_row = conn.execute(
            "SELECT * FROM campaigns WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if camp_row is None:
            cf_row = conn.execute(
                "SELECT campaign_id FROM campaigns WHERE campaign_id_casefold = ?;",
                (campaign_id.casefold(),),
            ).fetchone()
            if cf_row is not None:
                raise IdentityCollisionError(
                    f"Campaign ID {campaign_id!r} conflicts case-insensitively with {cf_row['campaign_id']!r}"
                )
            raise PersistenceError(f"Campaign {campaign_id!r} not found")

        camp = self.backend.row_to_campaign(camp_row)
        cfg_raw = self.backend._parse_json_dict(
            camp_row["config_snapshot_json"],
            field_label="campaigns.config_snapshot_json",
        )
        try:
            cfg = AgentConfig.model_validate(cfg_raw)
        except Exception as exc:
            raise PersistenceError(f"Corrupted campaign configuration snapshot: {type(exc).__name__}") from exc
        expected_sha = compute_immutable_campaign_policy_sha256(
            cfg,
            dataset_fingerprint=camp.dataset_fingerprint,
            split_manifest_id=camp.split_manifest_id,
        )
        if expected_sha != camp.config_sha256:
            # Backward-compatible verification ONLY for authentic pre-Stage-12.1 snapshots
            # whose serialized 'tracking' object omitted tracking_mode and synthetic_experiment_namespace
            # while tracking.enabled is strictly False. Any other mismatch remains rejected.
            raw_tracking = cfg_raw.get("tracking")
            legacy_match = False
            if (
                isinstance(raw_tracking, dict)
                and "tracking_mode" not in raw_tracking
                and "synthetic_experiment_namespace" not in raw_tracking
                and cfg.tracking.enabled is False
            ):
                from agent.registry_models import compute_immutable_campaign_policy_payload
                import hashlib as _hl
                import json as _js

                legacy_payload = compute_immutable_campaign_policy_payload(
                    cfg,
                    dataset_fingerprint=camp.dataset_fingerprint,
                    split_manifest_id=camp.split_manifest_id,
                )
                legacy_payload["tracking"] = {
                    "mlflow_experiment_name": cfg.tracking.mlflow_experiment_name,
                    "enabled": False,
                }
                legacy_encoded = _js.dumps(
                    legacy_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
                ).encode("utf-8")
                legacy_match = _hl.sha256(legacy_encoded).hexdigest() == camp.config_sha256
            if not legacy_match:
                raise PersistenceError("Persisted campaign configuration snapshot checksum mismatch")
        policy = BudgetPolicy.from_agent_config(cfg)

        exp_rows = conn.execute(
            "SELECT * FROM logical_experiments WHERE campaign_id = ? ORDER BY creation_order ASC;",
            (camp.campaign_id,),
        ).fetchall()
        att_rows = conn.execute(
            "SELECT * FROM execution_attempts WHERE campaign_id = ? ORDER BY id ASC;",
            (camp.campaign_id,),
        ).fetchall()
        dup_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM duplicate_proposals WHERE campaign_id = ?;",
            (camp.campaign_id,),
        ).fetchone()
        return (
            camp,
            policy,
            [self.backend.row_to_experiment(r) for r in exp_rows],
            [self.backend.row_to_attempt(r) for r in att_rows],
            int(dup_row["cnt"]) if dup_row is not None else 0,
        )

    def _reserve_internal(
        self,
        request: ExperimentRequest,
        *,
        run_id: str,
        raise_on_reject: bool,
    ) -> ReservationDecision:
        req = revalidate_experiment_request(request)
        validate_initial_agent_search_parameters(
            req.model_type.value,
            dict(req.hyperparameters),
            require_complete=True,
        )
        rid = validate_identifier(run_id)
        if req.run_id != rid:
            raise ValueError("ExperimentRequest.run_id must match active session run_id")
        canonical_hp = canonicalize_active_hyperparameters(
            req.model_type.value,
            req.hyperparameters,
        )
        now = utc_now_iso()

        duplicate_error_to_raise: DuplicateProposalError | None = None
        decision_out: ReservationDecision | None = None

        with self.backend.write_transaction() as conn:
            camp, policy, experiments, attempts, dup_count = self._load_campaign_state_in_tx(
                conn,
                req.campaign_id,
            )

            if req.dataset_fingerprint != camp.dataset_fingerprint:
                raise CampaignConfigurationMismatchError(
                    "ExperimentRequest.dataset_fingerprint does not match campaign"
                )
            if req.split_manifest_id != camp.split_manifest_id:
                raise CampaignConfigurationMismatchError(
                    "ExperimentRequest.split_manifest_id does not match campaign"
                )
            if req.evaluation_protocol_version != camp.evaluation_protocol_version:
                raise CampaignConfigurationMismatchError(
                    "ExperimentRequest.evaluation_protocol_version does not match campaign"
                )

            sess_row = conn.execute(
                "SELECT * FROM sessions WHERE run_id = ? AND campaign_id = ?;",
                (rid, camp.campaign_id),
            ).fetchone()
            if sess_row is None:
                raise PersistenceError(
                    f"Session {rid!r} is not registered for campaign {camp.campaign_id!r}"
                )

            snapshot = derive_budget_snapshot(
                policy,
                campaign_state=camp.campaign_state,
                stop_reason=camp.stop_reason,
                experiments=experiments,
                attempts=attempts,
                duplicate_count=dup_count,
            )

            unresolved = [a for a in attempts if a.attempt_state in UNRESOLVED_ATTEMPT_STATES]
            if camp.campaign_state == CampaignState.BLOCKED_RECONCILIATION or any(
                a.attempt_state == AttemptState.RECONCILIATION_REQUIRED for a in unresolved
            ):
                if raise_on_reject:
                    raise ReconciliationRequiredError(
                        "Campaign has unresolved attempt requiring explicit reconciliation"
                    )
                return ReservationDecision(
                    granted=False,
                    reason="reconciliation_required",
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            if unresolved:
                if raise_on_reject:
                    raise SequentialExecutionError(
                        f"Sequential execution policy blocks concurrent reservation while {unresolved[0].reservation_id} is {unresolved[0].attempt_state.value}"
                    )
                return ReservationDecision(
                    granted=False,
                    reason="sequential_active_reservation",
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            if camp.blocked_integrity:
                if raise_on_reject:
                    raise IntegrityIncidentError(
                        f"Campaign blocked by integrity incident: {camp.integrity_block_reason}"
                    )
                return ReservationDecision(
                    granted=False,
                    reason="blocked_integrity",
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            if camp.paused:
                if raise_on_reject:
                    raise CampaignPausedError(
                        f"Campaign paused: {camp.pause_reason or 'operator pause'}"
                    )
                return ReservationDecision(
                    granted=False,
                    reason="campaign_paused",
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            if camp.optimization_closed:
                if raise_on_reject:
                    raise BudgetExhaustedError(
                        f"Campaign optimization is permanently closed ({camp.optimization_close_reason or 'closed'}); no new reservations or retries permitted"
                    )
                return ReservationDecision(
                    granted=False,
                    reason="optimization_closed",
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            if camp.campaign_state != CampaignState.ACTIVE:
                if raise_on_reject:
                    raise BudgetExhaustedError(
                        f"Campaign is stopped ({camp.campaign_state.value}): {camp.stop_reason}"
                    )
                return ReservationDecision(
                    granted=False,
                    reason=camp.campaign_state.value,
                    reservation=None,
                    budget_snapshot=snapshot,
                )

            signature = compute_experiment_signature(
                req,
                training_protocol_version=camp.training_protocol_version,
            )

            # Lookup existing experiment by casefold identity
            exp_cf = req.experiment_id.casefold()
            existing_exp = next(
                (e for e in experiments if e.experiment_id_casefold == exp_cf),
                None,
            )

            if existing_exp is not None:
                if existing_exp.experiment_id != req.experiment_id:
                    raise IdentityCollisionError(
                        f"Experiment ID {req.experiment_id!r} collides case-insensitively with existing {existing_exp.experiment_id!r}"
                    )

                exp_attempts = [a for a in attempts if a.experiment_id == existing_exp.experiment_id]
                expected_next_attempt = len(exp_attempts) + 1
                if req.attempt != expected_next_attempt:
                    raise RetryNotEligibleError(
                        f"Retry for {existing_exp.experiment_id!r} must use attempt={expected_next_attempt}, got {req.attempt}"
                    )
                if req.attempt > policy.max_attempts_per_experiment:
                    raise BudgetExhaustedError(
                        f"Attempt {req.attempt} exceeds max_attempts_per_experiment ({policy.max_attempts_per_experiment})"
                    )
                if existing_exp.experiment_signature != signature:
                    raise RetryNotEligibleError(
                        "Retry must preserve exact original scientific experiment signature"
                    )
                last_attempt = exp_attempts[-1]
                retry_class = classify_prior_attempt_for_retry(last_attempt)
                if retry_class != RetryClassification.RETRY_ELIGIBLE_FAILURE:
                    raise RetryNotEligibleError(
                        f"Prior attempt is not eligible for retry ({retry_class.value})"
                    )
                if snapshot.retries_remaining <= 0 or snapshot.total_reservations_remaining <= 0:
                    raise BudgetExhaustedError("Retry or total execution reservation budget exhausted")

                category = existing_exp.category
                res_id = f"res-{uuid.uuid4().hex[:16]}"
                conn.execute(
                    """
                    UPDATE logical_experiments
                    SET logical_state = ?, updated_at_utc = ?
                    WHERE campaign_id = ? AND experiment_id = ?;
                    """,
                    (LogicalExperimentState.ACTIVE.value, now, camp.campaign_id, existing_exp.experiment_id),
                )
                conn.execute(
                    """
                    INSERT INTO execution_attempts(
                        reservation_id, campaign_id, experiment_id, attempt, run_id,
                        attempt_state, reserved_at_utc, confirmed_invoked, request_json,
                        retry_classification
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
                    """,
                    (
                        res_id,
                        camp.campaign_id,
                        existing_exp.experiment_id,
                        req.attempt,
                        rid,
                        AttemptState.RESERVED.value,
                        now,
                        serialize_canonical_json(req),
                        RetryClassification.AUTHORIZED_RETRY.value,
                    ),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=camp.campaign_id,
                    experiment_id=existing_exp.experiment_id,
                    attempt=req.attempt,
                    event_type="RETRY_RESERVED",
                    payload={"reservation_id": res_id, "run_id": rid},
                    created_at_utc=now,
                )
                reservation = ExecutionReservation(
                    reservation_id=res_id,
                    campaign_id=camp.campaign_id,
                    experiment_id=existing_exp.experiment_id,
                    attempt=req.attempt,
                    run_id=rid,
                    category=category,
                    experiment_signature=signature,
                    retry_classification=RetryClassification.AUTHORIZED_RETRY,
                    reserved_at_utc=now,
                )
                # Refresh snapshot after insert
                _, policy2, exps2, atts2, dup2 = self._load_campaign_state_in_tx(conn, camp.campaign_id)
                snap2 = derive_budget_snapshot(
                    policy2,
                    campaign_state=camp.campaign_state,
                    stop_reason=camp.stop_reason,
                    experiments=exps2,
                    attempts=atts2,
                    duplicate_count=dup2,
                )
                decision_out = ReservationDecision(
                    granted=True,
                    reason="retry_reserved",
                    reservation=reservation,
                    budget_snapshot=snap2,
                )
            else:
                # New logical experiment
                if req.experiment_id != req.experiment_id.lower():
                    raise ValueError("New experiment_id must use lowercase ASCII")
                if req.attempt != 1:
                    raise RetryNotEligibleError(
                        f"New logical experiment must start at attempt=1, got {req.attempt}"
                    )

                dup_match = next(
                    (e for e in experiments if e.experiment_signature == signature),
                    None,
                )
                if dup_match is not None:
                    # Record duplicate atomically and COMMIT even when rejecting
                    conn.execute(
                        """
                        INSERT INTO duplicate_proposals(
                            campaign_id, experiment_id, attempt, run_id, proposal_signature, detected_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?);
                        """,
                        (camp.campaign_id, req.experiment_id, req.attempt, rid, signature, now),
                    )
                    new_dup_count = dup_count + 1
                    self.backend.append_event(
                        conn,
                        campaign_id=camp.campaign_id,
                        experiment_id=req.experiment_id,
                        attempt=req.attempt,
                        event_type="DUPLICATE_PROPOSAL_RECORDED",
                        payload={
                            "existing_experiment_id": dup_match.experiment_id,
                            "proposal_signature": signature,
                            "duplicate_count": new_dup_count,
                        },
                        created_at_utc=now,
                    )
                    stopped = new_dup_count >= policy.max_duplicate_proposals
                    if stopped:
                        stop_msg = f"Duplicate proposal limit reached ({new_dup_count}/{policy.max_duplicate_proposals})"
                        conn.execute(
                            """
                            UPDATE campaigns
                            SET campaign_state = ?, stop_reason = ?, updated_at_utc = ?
                            WHERE campaign_id = ?;
                            """,
                            (CampaignState.STOPPED_DUPLICATES.value, stop_msg, now, camp.campaign_id),
                        )
                        self.backend.append_event(
                            conn,
                            campaign_id=camp.campaign_id,
                            experiment_id=None,
                            attempt=None,
                            event_type="CAMPAIGN_STOPPED_DUPLICATES",
                            payload={"duplicate_count": new_dup_count},
                            created_at_utc=now,
                        )
                    new_snap = derive_budget_snapshot(
                        policy,
                        campaign_state=(
                            CampaignState.STOPPED_DUPLICATES if stopped else camp.campaign_state
                        ),
                        stop_reason=(
                            f"Duplicate proposal limit reached ({new_dup_count}/{policy.max_duplicate_proposals})"
                            if stopped
                            else camp.stop_reason
                        ),
                        experiments=experiments,
                        attempts=attempts,
                        duplicate_count=new_dup_count,
                    )
                    decision_out = ReservationDecision(
                        granted=False,
                        reason="duplicate_proposal",
                        reservation=None,
                        budget_snapshot=new_snap,
                        duplicate_detected=True,
                    )
                    duplicate_error_to_raise = DuplicateProposalError(
                        f"Duplicate scientific configuration matches existing experiment {dup_match.experiment_id!r} (duplicate #{new_dup_count})",
                        signature=signature,
                        duplicate_count=new_dup_count,
                        campaign_stopped=stopped,
                    )
                else:
                    if snapshot.consecutive_failed_experiments >= policy.max_consecutive_failed_experiments:
                        raise BudgetExhaustedError("Consecutive logical failure limit reached")

                    category = (
                        ExperimentCategory.BASELINE
                        if req.model_type.value == "dummy_prior"
                        else ExperimentCategory.OPTIMIZED
                    )
                    if category == ExperimentCategory.BASELINE and snapshot.baseline_remaining <= 0:
                        raise BudgetExhaustedError("Dummy baseline logical experiment limit (1) reached")
                    if category == ExperimentCategory.OPTIMIZED and snapshot.optimized_remaining <= 0:
                        raise BudgetExhaustedError("Optimized logical experiment limit (12) reached")
                    if snapshot.total_reservations_remaining <= 0:
                        raise BudgetExhaustedError("Total execution reservation limit (15) reached")

                    creation_order = len(experiments) + 1
                    res_id = f"res-{uuid.uuid4().hex[:16]}"
                    conn.execute(
                        """
                        INSERT INTO logical_experiments(
                            campaign_id, experiment_id, experiment_id_casefold,
                            model_type, requested_hyperparameters_json, experiment_signature,
                            category, logical_state, creation_order, terminal_order,
                            created_at_utc, updated_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?);
                        """,
                        (
                            camp.campaign_id,
                            req.experiment_id,
                            exp_cf,
                            req.model_type.value,
                            json.dumps(canonical_hp, sort_keys=True, allow_nan=False),
                            signature,
                            category.value,
                            LogicalExperimentState.ACTIVE.value,
                            creation_order,
                            now,
                            now,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO execution_attempts(
                            reservation_id, campaign_id, experiment_id, attempt, run_id,
                            attempt_state, reserved_at_utc, confirmed_invoked, request_json,
                            retry_classification
                        )
                        VALUES (?, ?, ?, 1, ?, ?, ?, 0, ?, ?);
                        """,
                        (
                            res_id,
                            camp.campaign_id,
                            req.experiment_id,
                            rid,
                            AttemptState.RESERVED.value,
                            now,
                            serialize_canonical_json(req),
                            RetryClassification.INITIAL_ATTEMPT.value,
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=camp.campaign_id,
                        experiment_id=req.experiment_id,
                        attempt=1,
                        event_type="EXPERIMENT_AND_ATTEMPT_RESERVED",
                        payload={"reservation_id": res_id, "category": category.value, "signature": signature},
                        created_at_utc=now,
                    )
                    reservation = ExecutionReservation(
                        reservation_id=res_id,
                        campaign_id=camp.campaign_id,
                        experiment_id=req.experiment_id,
                        attempt=1,
                        run_id=rid,
                        category=category,
                        experiment_signature=signature,
                        retry_classification=RetryClassification.INITIAL_ATTEMPT,
                        reserved_at_utc=now,
                    )
                    _, policy2, exps2, atts2, dup2 = self._load_campaign_state_in_tx(conn, camp.campaign_id)
                    snap2 = derive_budget_snapshot(
                        policy2,
                        campaign_state=camp.campaign_state,
                        stop_reason=camp.stop_reason,
                        experiments=exps2,
                        attempts=atts2,
                        duplicate_count=dup2,
                    )
                    decision_out = ReservationDecision(
                        granted=True,
                        reason="reserved",
                        reservation=reservation,
                        budget_snapshot=snap2,
                    )

        # Transaction already committed! Raise DuplicateProposalError if requested
        if duplicate_error_to_raise is not None and raise_on_reject:
            raise duplicate_error_to_raise
        assert decision_out is not None
        return decision_out

    def reserve_execution(
        self,
        request: ExperimentRequest,
        *,
        run_id: str | None = None,
    ) -> ExecutionReservation:
        """Atomically allocate an execution reservation or raise typed rejection error."""

        effective_run_id = request.run_id if run_id is None else run_id
        decision = self._reserve_internal(request, run_id=effective_run_id, raise_on_reject=True)
        assert decision.reservation is not None
        return decision.reservation

    def try_reserve_execution(
        self,
        request: ExperimentRequest,
        *,
        run_id: str | None = None,
    ) -> ReservationDecision:
        """Non-throwing reservation helper returning ReservationDecision."""

        effective_run_id = request.run_id if run_id is None else run_id
        try:
            return self._reserve_internal(request, run_id=effective_run_id, raise_on_reject=True)
        except DuplicateProposalError as exc:
            snap = self.get_budget_snapshot(request.campaign_id)
            return ReservationDecision(
                granted=False,
                reason=str(exc),
                reservation=None,
                budget_snapshot=snap,
                duplicate_detected=True,
            )

    def claim_and_mark_running(
        self,
        reservation_id: str,
        *,
        run_id: str,
    ) -> ExecutionAttemptRecord:
        """Atomically claim a RESERVED slot exactly once and transition it to RUNNING."""

        now = utc_now_iso()
        rid = validate_identifier(run_id)
        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Reservation {reservation_id!r} not found")
            current = self.backend.row_to_attempt(row)
            if current.run_id != rid:
                raise SequentialExecutionError(
                    f"Reservation {reservation_id!r} belongs to run_id {current.run_id!r}, cannot claim from {rid!r}"
                )
            if AttemptState.RUNNING not in ALLOWED_ATTEMPT_TRANSITIONS[current.attempt_state]:
                raise SequentialExecutionError(
                    f"Cannot transition reservation {reservation_id!r} from {current.attempt_state.value} to RUNNING"
                )
            cur = conn.execute(
                """
                UPDATE execution_attempts
                SET attempt_state = ?, started_at_utc = ?, confirmed_invoked = 1
                WHERE reservation_id = ? AND attempt_state = ?;
                """,
                (AttemptState.RUNNING.value, now, reservation_id, AttemptState.RESERVED.value),
            )
            if cur.rowcount != 1:
                raise SequentialExecutionError(
                    f"Concurrent claim detected for reservation {reservation_id!r}"
                )
            self.backend.append_event(
                conn,
                campaign_id=current.campaign_id,
                experiment_id=current.experiment_id,
                attempt=current.attempt,
                event_type="ATTEMPT_CLAIMED_RUNNING",
                payload={"reservation_id": reservation_id, "run_id": rid},
                created_at_utc=now,
            )
            updated = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            assert updated is not None
            return self.backend.row_to_attempt(updated)

    def _terminalize_unretryable_experiments_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        now: str,
        reason: str,
    ) -> int:
        camp, _, experiments, _, _ = self._load_campaign_state_in_tx(conn, campaign_id)
        retry_pending = [
            e for e in experiments if e.logical_state == LogicalExperimentState.RETRY_PENDING
        ]
        if not retry_pending:
            return 0
        next_terminal_order = max((e.terminal_order or 0 for e in experiments), default=0) + 1
        for exp_rec in sorted(retry_pending, key=lambda e: e.creation_order):
            conn.execute(
                """
                UPDATE logical_experiments
                SET logical_state = ?, terminal_order = ?, updated_at_utc = ?
                WHERE campaign_id = ? AND experiment_id = ? AND logical_state = ?;
                """,
                (
                    LogicalExperimentState.FAILED.value,
                    next_terminal_order,
                    now,
                    camp.campaign_id,
                    exp_rec.experiment_id,
                    LogicalExperimentState.RETRY_PENDING.value,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=camp.campaign_id,
                experiment_id=exp_rec.experiment_id,
                attempt=None,
                event_type="EXPERIMENT_RETRY_TERMINALIZED",
                payload={"reason": reason, "terminal_order": next_terminal_order},
                created_at_utc=now,
            )
            next_terminal_order += 1
        return len(retry_pending)

    def _update_campaign_stop_state_after_terminal(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        now: str,
    ) -> BudgetSnapshot:
        for _ in range(2):
            camp, policy, experiments, attempts, dup_count = self._load_campaign_state_in_tx(
                conn, campaign_id
            )
            snap = derive_budget_snapshot(
                policy,
                campaign_state=camp.campaign_state,
                stop_reason=camp.stop_reason,
                experiments=experiments,
                attempts=attempts,
                duplicate_count=dup_count,
            )
            has_unresolved = any(a.attempt_state in UNRESOLVED_ATTEMPT_STATES for a in attempts)
            no_retry_possible = (
                snap.retries_remaining == 0
                or snap.total_reservations_remaining == 0
                or snap.consecutive_failed_experiments >= policy.max_consecutive_failed_experiments
                or snap.duplicate_proposals >= policy.max_duplicate_proposals
            )
            if not has_unresolved and no_retry_possible:
                term_reason = (
                    "retry_or_total_budget_exhausted"
                    if snap.retries_remaining == 0 or snap.total_reservations_remaining == 0
                    else "campaign_stop_limit_reached"
                )
                changed = self._terminalize_unretryable_experiments_in_tx(
                    conn,
                    campaign_id=campaign_id,
                    now=now,
                    reason=term_reason,
                )
                if changed > 0:
                    continue
            break

        new_state = camp.campaign_state
        new_reason = camp.stop_reason

        if any(a.attempt_state in UNRESOLVED_ATTEMPT_STATES for a in attempts):
            if any(a.attempt_state == AttemptState.RECONCILIATION_REQUIRED for a in attempts):
                new_state = CampaignState.BLOCKED_RECONCILIATION
                new_reason = "Unresolved attempt requires explicit operator reconciliation"
        elif snap.consecutive_failed_experiments >= policy.max_consecutive_failed_experiments:
            new_state = CampaignState.STOPPED_CONSECUTIVE_FAILURES
            new_reason = (
                f"Reached {snap.consecutive_failed_experiments} consecutive terminal failed logical experiments"
            )
        elif snap.duplicate_proposals >= policy.max_duplicate_proposals:
            new_state = CampaignState.STOPPED_DUPLICATES
            new_reason = f"Duplicate proposal limit ({policy.max_duplicate_proposals}) reached"
        elif (
            snap.total_reservations_remaining == 0
            or (snap.baseline_remaining == 0 and snap.optimized_remaining == 0 and snap.retries_remaining == 0)
        ):
            new_state = CampaignState.STOPPED_BUDGET
            new_reason = "Campaign execution reservation budget exhausted"
        elif camp.campaign_state == CampaignState.BLOCKED_RECONCILIATION:
            # Resolved reconciliation and still has remaining budget & < streak limit
            new_state = CampaignState.ACTIVE
            new_reason = None

        if new_state != camp.campaign_state or new_reason != camp.stop_reason:
            conn.execute(
                """
                UPDATE campaigns
                SET campaign_state = ?, stop_reason = ?, updated_at_utc = ?
                WHERE campaign_id = ?;
                """,
                (new_state.value, new_reason, now, campaign_id),
            )
        return derive_budget_snapshot(
            policy,
            campaign_state=new_state,
            stop_reason=new_reason,
            experiments=experiments,
            attempts=attempts,
            duplicate_count=dup_count,
        )

    def record_execution_outcome(
        self,
        reservation_id: str,
        *,
        run_id: str,
        execution_result: MockExecutionResult,
    ) -> PersistentExecutionResult:
        """Persist validated Trainer + MockJudge outcome transactionally."""

        now = utc_now_iso()
        rid = validate_identifier(run_id)
        exec_res = MockExecutionResult.model_validate(execution_result.model_dump())

        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Reservation {reservation_id!r} not found")
            current = self.backend.row_to_attempt(row)
            if current.attempt_state in TERMINAL_ATTEMPT_STATES:
                raise PersistenceError(
                    f"Cannot overwrite terminal attempt record {reservation_id!r} ({current.attempt_state.value})"
                )
            if current.attempt_state != AttemptState.RUNNING or current.run_id != rid:
                raise PersistenceError(
                    f"Attempt {reservation_id!r} must be RUNNING under session {rid!r}"
                )

            camp, policy, experiments, attempts, dup_count = self._load_campaign_state_in_tx(
                conn, current.campaign_id
            )
            pre_snap = derive_budget_snapshot(
                policy,
                campaign_state=camp.campaign_state,
                stop_reason=camp.stop_reason,
                experiments=experiments,
                attempts=attempts,
                duplicate_count=dup_count,
            )
            exp_rec = next(e for e in experiments if e.experiment_id == current.experiment_id)
            next_terminal_order = max((e.terminal_order or 0 for e in experiments), default=0) + 1

            art_id = None
            art_uri = None
            prov_sha = None
            if exec_res.candidate_result is not None:
                cand = revalidate_candidate_result(exec_res.candidate_result)
                if cand.artifact_manifest is not None:
                    art_id = cand.artifact_manifest.artifact_id
                    art_uri = cand.artifact_manifest.artifact_uri
                    prov_sha = cand.artifact_manifest.provenance_sha256

            judge_verdict = (
                exec_res.mock_judge_feedback.verdict.value
                if exec_res.mock_judge_feedback is not None
                else None
            )
            err_json = (
                exec_res.error_details.model_dump_json()
                if exec_res.error_details is not None
                else None
            )
            trainer_status_val = (
                exec_res.trainer_status.value if exec_res.trainer_status is not None else None
            )

            reconciliation_reason_val: str | None = None
            is_tracking_failure = (
                exec_res.error_details is not None
                and exec_res.error_details.error_code == ErrorCode.TRACKING_FAILED
            )

            # Determine attempt + logical experiment states conservatively
            if is_tracking_failure:
                # M2-P5-001: Tracking failures never authorize ordinary training retries and require
                # reconciliation while preserving consumed reservation and any candidate evidence.
                new_attempt_state = AttemptState.RECONCILIATION_REQUIRED
                retry_class = RetryClassification.UNCERTAIN
                new_logical_state = LogicalExperimentState.RECONCILIATION_REQUIRED
                terminal_order: int | None = None
                reconciliation_reason_val = (
                    "TRACKING_FAILED leaves external tracking/execution provenance uncertain; "
                    "operator reconciliation required without automatic retraining"
                )
            elif (
                exec_res.execution_status == ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED
                and exec_res.trainer_status == CandidateExecutionStatus.SUCCESS
            ):
                new_attempt_state = AttemptState.COMPLETED
                retry_class = RetryClassification.NOT_RETRYABLE
                new_logical_state = LogicalExperimentState.SUCCEEDED
                terminal_order = next_terminal_order
            elif exec_res.execution_status in (
                ExecutionOutcomeStatus.JUDGE_FAILED,
                ExecutionOutcomeStatus.INVALID_JUDGE_RESPONSE,
            ):
                # Trainer succeeded & produced candidate; Judge failed -> block/terminalize cleanly without Trainer retry
                new_attempt_state = AttemptState.COMPLETED
                retry_class = RetryClassification.NOT_RETRYABLE
                new_logical_state = LogicalExperimentState.SUCCEEDED
                terminal_order = next_terminal_order
            else:
                new_attempt_state = AttemptState.FAILED
                prospective_attempt = ExecutionAttemptRecord(
                    reservation_id=current.reservation_id,
                    campaign_id=current.campaign_id,
                    experiment_id=current.experiment_id,
                    attempt=current.attempt,
                    run_id=current.run_id,
                    attempt_state=AttemptState.FAILED,
                    reserved_at_utc=current.reserved_at_utc,
                    started_at_utc=current.started_at_utc,
                    completed_at_utc=now,
                    confirmed_invoked=True,
                    objective_value=None,
                    trainer_status=exec_res.trainer_status,
                    mock_judge_verdict=None,
                    error_details=exec_res.error_details,
                    retry_classification=current.retry_classification,
                )
                retry_class = classify_prior_attempt_for_retry(prospective_attempt)
                can_enter_retry_pending = (
                    retry_class == RetryClassification.RETRY_ELIGIBLE_FAILURE
                    and current.attempt < policy.max_attempts_per_experiment
                    and pre_snap.retries_remaining > 0
                    and pre_snap.total_reservations_remaining > 0
                )
                if can_enter_retry_pending:
                    new_logical_state = LogicalExperimentState.RETRY_PENDING
                    terminal_order = None
                else:
                    new_logical_state = LogicalExperimentState.FAILED
                    terminal_order = next_terminal_order

            if new_attempt_state not in ALLOWED_ATTEMPT_TRANSITIONS[current.attempt_state]:
                raise PersistenceError(
                    f"Illegal attempt transition {current.attempt_state.value} -> {new_attempt_state.value}"
                )

            completed_ts = None if is_tracking_failure else now
            conn.execute(
                """
                UPDATE execution_attempts
                SET attempt_state = ?, completed_at_utc = ?, outcome_json = ?,
                    objective_value = ?, trainer_status = ?, mock_judge_verdict = ?,
                    error_details_json = ?, retry_classification = ?,
                    artifact_id = ?, artifact_uri = ?, provenance_sha256 = ?,
                    reconciliation_reason = ?
                WHERE reservation_id = ?;
                """,
                (
                    new_attempt_state.value,
                    completed_ts,
                    exec_res.model_dump_json(),
                    exec_res.objective_value,
                    trainer_status_val,
                    judge_verdict,
                    err_json,
                    retry_class.value,
                    art_id,
                    art_uri,
                    prov_sha,
                    reconciliation_reason_val,
                    reservation_id,
                ),
            )
            conn.execute(
                """
                UPDATE logical_experiments
                SET logical_state = ?, terminal_order = ?, updated_at_utc = ?
                WHERE campaign_id = ? AND experiment_id = ?;
                """,
                (
                    new_logical_state.value,
                    terminal_order,
                    now,
                    current.campaign_id,
                    current.experiment_id,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=current.campaign_id,
                experiment_id=current.experiment_id,
                attempt=current.attempt,
                event_type=(
                    "TRACKING_UNCERTAINTY_RECORDED"
                    if is_tracking_failure
                    else f"ATTEMPT_{new_attempt_state.value}"
                ),
                payload={
                    "reservation_id": reservation_id,
                    "logical_state": new_logical_state.value,
                    "retry_classification": retry_class.value,
                    "mock_judge_verdict": judge_verdict,
                },
                created_at_utc=now,
            )
            snap = self._update_campaign_stop_state_after_terminal(
                conn,
                campaign_id=current.campaign_id,
                now=now,
            )
            return PersistentExecutionResult(
                campaign_id=current.campaign_id,
                experiment_id=current.experiment_id,
                attempt=current.attempt,
                run_id=rid,
                reservation_id=reservation_id,
                execution_status=exec_res.execution_status,
                trainer_status=exec_res.trainer_status,
                mock_judge_verdict=(
                    exec_res.mock_judge_feedback.verdict
                    if exec_res.mock_judge_feedback is not None
                    else None
                ),
                objective_value=exec_res.objective_value,
                trainer_invocation_count=exec_res.trainer_invocation_count,
                judge_invocation_count=exec_res.judge_invocation_count,
                reconciliation_required=is_tracking_failure,
                budget_snapshot=snap,
                error_details=exec_res.error_details,
                events=exec_res.events,
            )

    def mark_uncertain_persistence_failure(
        self,
        reservation_id: str,
        *,
        reason: str,
    ) -> ExecutionAttemptRecord:
        """Mark an active RESERVED/RUNNING attempt as RECONCILIATION_REQUIRED after post-call failure."""

        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Reservation {reservation_id!r} not found")
            current = self.backend.row_to_attempt(row)
            if AttemptState.RECONCILIATION_REQUIRED not in ALLOWED_ATTEMPT_TRANSITIONS[current.attempt_state]:
                raise PersistenceError(
                    f"Cannot mark {current.attempt_state.value} attempt as RECONCILIATION_REQUIRED"
                )
            conn.execute(
                """
                UPDATE execution_attempts
                SET attempt_state = ?, retry_classification = ?, reconciliation_reason = ?
                WHERE reservation_id = ?;
                """,
                (
                    AttemptState.RECONCILIATION_REQUIRED.value,
                    RetryClassification.UNCERTAIN.value,
                    reason[:300],
                    reservation_id,
                ),
            )
            conn.execute(
                """
                UPDATE logical_experiments
                SET logical_state = ?, updated_at_utc = ?
                WHERE campaign_id = ? AND experiment_id = ?;
                """,
                (
                    LogicalExperimentState.RECONCILIATION_REQUIRED.value,
                    now,
                    current.campaign_id,
                    current.experiment_id,
                ),
            )
            conn.execute(
                """
                UPDATE campaigns
                SET campaign_state = ?, stop_reason = ?, updated_at_utc = ?
                WHERE campaign_id = ?;
                """,
                (
                    CampaignState.BLOCKED_RECONCILIATION.value,
                    f"Unresolved attempt {reservation_id} requires reconciliation: {reason[:200]}",
                    now,
                    current.campaign_id,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=current.campaign_id,
                experiment_id=current.experiment_id,
                attempt=current.attempt,
                event_type="RECONCILIATION_REQUIRED_RECORDED",
                payload={"reservation_id": reservation_id, "reason": reason[:200]},
                created_at_utc=now,
            )
            updated = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            assert updated is not None
            return self.backend.row_to_attempt(updated)

    def reconcile_unresolved_attempt(
        self,
        campaign_id: str,
        reservation_id: str,
        *,
        reason: str,
        confirm_prior_executor_inactive: bool = False,
    ) -> ExecutionAttemptRecord:
        """Explicitly abandon/reconcile an unresolved attempt conservatively (never fabricates success or grants retry)."""

        if type(confirm_prior_executor_inactive) is not bool or not confirm_prior_executor_inactive:
            raise ReconciliationRequiredError(
                "Explicit confirm_prior_executor_inactive=True required before reconciling unresolved execution"
            )
        clean_reason = reason.strip()
        if not clean_reason or len(clean_reason) > 300:
            raise ValueError("Reconciliation reason must be 1..300 non-blank characters")
        now = utc_now_iso()

        with self.backend.write_transaction() as conn:
            camp, _, experiments, _, _ = self._load_campaign_state_in_tx(conn, campaign_id)
            row = conn.execute(
                "SELECT * FROM execution_attempts WHERE campaign_id = ? AND reservation_id = ?;",
                (camp.campaign_id, reservation_id),
            ).fetchone()
            if row is None:
                raise PersistenceError(
                    f"Reservation {reservation_id!r} not found in campaign {camp.campaign_id!r}"
                )
            current = self.backend.row_to_attempt(row)
            if current.attempt_state not in UNRESOLVED_ATTEMPT_STATES:
                raise ReconciliationRequiredError(
                    f"Reservation {reservation_id!r} is already resolved ({current.attempt_state.value}); repeated reconciliation rejected"
                )
            next_terminal_order = max((e.terminal_order or 0 for e in experiments), default=0) + 1
            conn.execute(
                """
                UPDATE execution_attempts
                SET attempt_state = ?, completed_at_utc = ?, retry_classification = ?, reconciliation_reason = ?
                WHERE reservation_id = ?;
                """,
                (
                    AttemptState.INTERRUPTED.value,
                    now,
                    RetryClassification.UNCERTAIN.value,
                    clean_reason,
                    reservation_id,
                ),
            )
            conn.execute(
                """
                UPDATE logical_experiments
                SET logical_state = ?, terminal_order = ?, updated_at_utc = ?
                WHERE campaign_id = ? AND experiment_id = ?;
                """,
                (
                    LogicalExperimentState.FAILED.value,
                    next_terminal_order,
                    now,
                    camp.campaign_id,
                    current.experiment_id,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=camp.campaign_id,
                experiment_id=current.experiment_id,
                attempt=current.attempt,
                event_type="ATTEMPT_RECONCILED_INTERRUPTED",
                payload={"reservation_id": reservation_id, "reason": clean_reason},
                created_at_utc=now,
            )
            self._update_campaign_stop_state_after_terminal(
                conn, campaign_id=camp.campaign_id, now=now
            )
            updated = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            assert updated is not None
            return self.backend.row_to_attempt(updated)

    # ------------------------------------------------------------------
    # Read-Only Typed Queries
    # ------------------------------------------------------------------

    def get_campaign(self, campaign_id: str) -> CampaignRecord:
        with self.backend.read_connection() as conn:
            camp, *_ = self._load_campaign_state_in_tx(conn, campaign_id)
            return camp

    def get_budget_snapshot(self, campaign_id: str) -> BudgetSnapshot:
        with self.backend.read_connection() as conn:
            camp, policy, experiments, attempts, dup_count = self._load_campaign_state_in_tx(
                conn, campaign_id
            )
            return derive_budget_snapshot(
                policy,
                campaign_state=camp.campaign_state,
                stop_reason=camp.stop_reason,
                experiments=experiments,
                attempts=attempts,
                duplicate_count=dup_count,
            )

    def list_logical_experiments(self, campaign_id: str) -> list[LogicalExperimentRecord]:
        with self.backend.read_connection() as conn:
            _, _, experiments, _, _ = self._load_campaign_state_in_tx(conn, campaign_id)
            return experiments

    def list_execution_attempts(self, campaign_id: str) -> list[ExecutionAttemptRecord]:
        with self.backend.read_connection() as conn:
            _, _, _, attempts, _ = self._load_campaign_state_in_tx(conn, campaign_id)
            return attempts

    def list_duplicate_proposals(self, campaign_id: str) -> list[DuplicateProposalRecord]:
        with self.backend.read_connection() as conn:
            camp, *_ = self._load_campaign_state_in_tx(conn, campaign_id)
            rows = conn.execute(
                "SELECT * FROM duplicate_proposals WHERE campaign_id = ? ORDER BY id ASC;",
                (camp.campaign_id,),
            ).fetchall()
            return [self.backend.row_to_duplicate(r) for r in rows]

    def list_events(self, campaign_id: str) -> list[RegistryEventRecord]:
        with self.backend.read_connection() as conn:
            camp, *_ = self._load_campaign_state_in_tx(conn, campaign_id)
            rows = conn.execute(
                "SELECT * FROM events WHERE campaign_id = ? ORDER BY event_seq ASC;",
                (camp.campaign_id,),
            ).fetchall()
            return [self.backend.row_to_event(r) for r in rows]

    def list_unresolved_attempts(self, campaign_id: str) -> list[ExecutionAttemptRecord]:
        return [
            a
            for a in self.list_execution_attempts(campaign_id)
            if a.attempt_state in UNRESOLVED_ATTEMPT_STATES
        ]

    def assess_recovery(
        self,
        campaign_id: str,
        *,
        current_run_id: str | None = None,
    ) -> RecoveryAssessment:
        with self.backend.read_connection() as conn:
            camp, _, _, attempts, _ = self._load_campaign_state_in_tx(conn, campaign_id)
            return assess_recovery_state(camp, attempts, current_run_id=current_run_id)

    def load_persisted_outcome(self, reservation_id: str) -> MockExecutionResult | None:
        """Load and revalidate a persisted MockExecutionResult and its CandidateResult."""

        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM execution_attempts WHERE reservation_id = ?;",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Reservation {reservation_id!r} not found")
            if row["outcome_json"] is None:
                return None
            raw = self.backend._parse_json_dict(
                row["outcome_json"],
                field_label="execution_attempts.outcome_json",
            )
            try:
                outcome = MockExecutionResult.model_validate(raw)
                if outcome.candidate_result is not None:
                    revalidate_candidate_result(outcome.candidate_result)
                return outcome
            except Exception as exc:
                raise PersistenceError(
                    f"Corrupted persisted execution outcome for {reservation_id!r}: {type(exc).__name__}"
                ) from exc

    # ------------------------------------------------------------------
    # M2-P7-002: Controller Ownership / Leases
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_utc(ts: str, *, label: str) -> datetime:
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError as exc:
            raise PersistenceError(f"Invalid UTC timestamp for {label}: {ts!r}") from exc
        if dt.tzinfo is None:
            raise PersistenceError(f"Naive timestamp rejected for {label}: {ts!r}")
        return dt.astimezone(timezone.utc)

    def get_controller_lease(self, campaign_id: str) -> ControllerLeaseRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            return self.backend.row_to_lease(row) if row is not None else None

    def acquire_controller_lease(
        self,
        campaign_id: str,
        *,
        run_id: str,
        owner_token: str | None = None,
        ttl_seconds: int = 120,
        now_utc: datetime | None = None,
    ) -> ControllerLeaseRecord:
        """Atomically acquire or renew an exclusive campaign-scoped controller lease."""

        cid = validate_identifier(campaign_id)
        rid = validate_identifier(run_id)
        if type(ttl_seconds) is not int or ttl_seconds < 5 or ttl_seconds > 3600:
            raise ValueError("ttl_seconds must be a strict int in [5, 3600]")
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        now_iso = now_dt.isoformat()
        expires_iso = (now_dt + timedelta(seconds=ttl_seconds)).isoformat()
        pid = max(1, int(os.getpid()))
        token = owner_token or f"owner-{uuid.uuid4().hex}"

        with self.backend.write_transaction() as conn:
            self._load_campaign_state_in_tx(conn, cid)
            row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                fencing = 1
                conn.execute(
                    """
                    INSERT INTO controller_leases(
                        campaign_id, owner_token, run_id, host_pid, fencing_token,
                        lease_state, acquired_at_utc, heartbeat_at_utc, expires_at_utc, released_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, NULL);
                    """,
                    (cid, token, rid, pid, fencing, now_iso, now_iso, expires_iso),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="CONTROLLER_OWNERSHIP_ACQUIRED",
                    payload={"run_id": rid, "fencing_token": fencing, "host_pid": pid},
                    created_at_utc=now_iso,
                )
            else:
                cur = self.backend.row_to_lease(row)
                exp_dt = self._parse_utc(cur.expires_at_utc, label="controller_leases.expires_at_utc")
                unexpired = cur.lease_state == "ACTIVE" and now_dt < exp_dt
                if unexpired and cur.owner_token != token:
                    raise ControllerOwnershipError(
                        f"Campaign {cid!r} already owned by active controller session {cur.run_id!r} (fencing_token={cur.fencing_token})"
                    )
                fencing = cur.fencing_token if (unexpired and cur.owner_token == token) else cur.fencing_token + 1
                acquired_iso = cur.acquired_at_utc if (unexpired and cur.owner_token == token) else now_iso
                conn.execute(
                    """
                    UPDATE controller_leases
                    SET owner_token = ?, run_id = ?, host_pid = ?, fencing_token = ?,
                        lease_state = 'ACTIVE', acquired_at_utc = ?, heartbeat_at_utc = ?,
                        expires_at_utc = ?, released_at_utc = NULL
                    WHERE campaign_id = ?;
                    """,
                    (token, rid, pid, fencing, acquired_iso, now_iso, expires_iso, cid),
                )
                if not (unexpired and cur.owner_token == token):
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=None,
                        attempt=None,
                        event_type="CONTROLLER_OWNERSHIP_ACQUIRED",
                        payload={
                            "run_id": rid,
                            "fencing_token": fencing,
                            "host_pid": pid,
                            "replaced_expired": cur.lease_state == "ACTIVE",
                        },
                        created_at_utc=now_iso,
                    )
            out_row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            assert out_row is not None
            return self.backend.row_to_lease(out_row)

    def verify_controller_lease(
        self,
        campaign_id: str,
        *,
        owner_token: str,
        fencing_token: int,
        now_utc: datetime | None = None,
    ) -> ControllerLeaseRecord:
        cid = validate_identifier(campaign_id)
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                raise ControllerOwnershipError(f"No controller lease registered for {cid!r}")
            lease = self.backend.row_to_lease(row)
            if lease.lease_state != "ACTIVE":
                raise ControllerOwnershipError(f"Controller lease for {cid!r} is {lease.lease_state}")
            if lease.owner_token != owner_token or lease.fencing_token != fencing_token:
                raise ControllerOwnershipError(
                    f"Stale or conflicting controller ownership for {cid!r}"
                )
            exp_dt = self._parse_utc(lease.expires_at_utc, label="controller_leases.expires_at_utc")
            if now_dt >= exp_dt:
                raise ControllerOwnershipError(f"Controller lease expired for {cid!r}")
            return lease

    def release_controller_lease(
        self,
        campaign_id: str,
        *,
        owner_token: str,
        fencing_token: int,
    ) -> ControllerLeaseRecord:
        cid = validate_identifier(campaign_id)
        now_iso = utc_now_iso()
        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                raise ControllerOwnershipError(f"No controller lease exists for {cid!r}")
            lease = self.backend.row_to_lease(row)
            if lease.owner_token != owner_token or lease.fencing_token != fencing_token:
                raise ControllerOwnershipError(
                    f"Refusing lease release by stale/non-owner on {cid!r}"
                )
            if lease.lease_state == "ACTIVE":
                conn.execute(
                    """
                    UPDATE controller_leases
                    SET lease_state = 'RELEASED', released_at_utc = ?
                    WHERE campaign_id = ? AND owner_token = ? AND fencing_token = ?;
                    """,
                    (now_iso, cid, owner_token, fencing_token),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="CONTROLLER_OWNERSHIP_RELEASED",
                    payload={"run_id": lease.run_id, "fencing_token": lease.fencing_token},
                    created_at_utc=now_iso,
                )
            out_row = conn.execute(
                "SELECT * FROM controller_leases WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            assert out_row is not None
            return self.backend.row_to_lease(out_row)

    # ------------------------------------------------------------------
    # M2-P7-006 & Phase 9: Persistent Timing, Pause/Resume & Integrity
    # ------------------------------------------------------------------

    def check_campaign_timing(
        self,
        campaign_id: str,
        *,
        now_utc: datetime | None = None,
    ) -> tuple[bool, str]:
        """Check persisted UTC optimization deadline monotonically; never resets across restarts."""

        cid = validate_identifier(campaign_id)
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        now_iso = now_dt.isoformat()

        anomaly_reason: str | None = None
        with self.backend.write_transaction() as conn:
            camp, _, _, _, _ = self._load_campaign_state_in_tx(conn, cid)
            if camp.last_observed_utc is not None:
                last_dt = self._parse_utc(camp.last_observed_utc, label="campaigns.last_observed_utc")
                if now_dt < (last_dt - timedelta(seconds=5)):
                    anomaly_reason = (
                        f"Suspicious backwards clock anomaly detected: {now_iso} < {camp.last_observed_utc}"
                    )
                    conn.execute(
                        """
                        UPDATE campaigns
                        SET blocked_integrity = 1, integrity_block_reason = ?,
                            orchestration_state = 'BLOCKED_INTEGRITY', updated_at_utc = ?
                        WHERE campaign_id = ?;
                        """,
                        (anomaly_reason, now_iso, cid),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=None,
                        attempt=None,
                        event_type="INTEGRITY_INCIDENT_DETECTED",
                        payload={"reason_code": "CLOCK_ANOMALY"},
                        created_at_utc=now_iso,
                    )
                else:
                    conn.execute(
                        "UPDATE campaigns SET last_observed_utc = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                        (now_iso, now_iso, cid),
                    )
            else:
                conn.execute(
                    "UPDATE campaigns SET last_observed_utc = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                    (now_iso, now_iso, cid),
                )
            deadline_val = camp.optimization_deadline_utc

        if anomaly_reason is not None:
            raise ClockAnomalyError(anomaly_reason)

        if deadline_val is not None:
            dl_dt = self._parse_utc(
                deadline_val,
                label="campaigns.optimization_deadline_utc",
            )
            if now_dt >= dl_dt:
                return (
                    True,
                    f"Persisted campaign duration deadline exceeded ({deadline_val})",
                )
        return False, "Within persisted campaign duration limit"

    def pause_campaign(self, campaign_id: str, *, reason: str = "Operator pause requested") -> CampaignRecord:
        cid = validate_identifier(campaign_id)
        clean = reason.strip()
        if not clean or len(clean) > 300:
            raise ValueError("Pause reason must be 1..300 non-blank characters")
        now_iso = utc_now_iso()
        with self.backend.write_transaction() as conn:
            camp, *_ = self._load_campaign_state_in_tx(conn, cid)
            if camp.optimization_closed:
                raise BudgetExhaustedError("Cannot pause permanently closed optimization campaign")
            if not camp.paused:
                conn.execute(
                    """
                    UPDATE campaigns
                    SET paused = 1, pause_reason = ?, paused_at_utc = ?,
                        orchestration_state = 'PAUSED', updated_at_utc = ?
                    WHERE campaign_id = ?;
                    """,
                    (clean, now_iso, now_iso, cid),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="PAUSE_APPLIED",
                    payload={"reason": clean[:200]},
                    created_at_utc=now_iso,
                )
            return self.backend.row_to_campaign(
                conn.execute("SELECT * FROM campaigns WHERE campaign_id = ?;", (cid,)).fetchone()
            )

    def resume_paused_campaign(self, campaign_id: str) -> CampaignRecord:
        cid = validate_identifier(campaign_id)
        now_iso = utc_now_iso()
        with self.backend.write_transaction() as conn:
            camp, *_ = self._load_campaign_state_in_tx(conn, cid)
            if camp.optimization_closed:
                raise BudgetExhaustedError("Cannot resume permanently closed optimization campaign")
            if camp.blocked_integrity:
                raise IntegrityIncidentError(
                    f"Cannot resume blocked integrity campaign: {camp.integrity_block_reason}"
                )
            if camp.paused:
                conn.execute(
                    """
                    UPDATE campaigns
                    SET paused = 0, orchestration_state = 'OPTIMIZING', updated_at_utc = ?
                    WHERE campaign_id = ?;
                    """,
                    (now_iso, cid),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="CAMPAIGN_RESUMED",
                    payload={"previous_pause_reason": camp.pause_reason},
                    created_at_utc=now_iso,
                )
            return self.backend.row_to_campaign(
                conn.execute("SELECT * FROM campaigns WHERE campaign_id = ?;", (cid,)).fetchone()
            )

    def record_integrity_incident(
        self,
        campaign_id: str,
        *,
        reason: str,
        detail_code: str = "INTEGRITY_VIOLATION",
        experiment_id: str | None = None,
        attempt: int | None = None,
    ) -> CampaignRecord:
        cid = validate_identifier(campaign_id)
        clean = reason.strip()[:300] or "Integrity incident recorded"
        now_iso = utc_now_iso()
        with self.backend.write_transaction() as conn:
            self._load_campaign_state_in_tx(conn, cid)
            conn.execute(
                """
                UPDATE campaigns
                SET blocked_integrity = 1, integrity_block_reason = ?,
                    orchestration_state = 'BLOCKED_INTEGRITY', updated_at_utc = ?
                WHERE campaign_id = ?;
                """,
                (clean, now_iso, cid),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=experiment_id,
                attempt=attempt,
                event_type="INTEGRITY_INCIDENT_DETECTED",
                payload={"reason_code": detail_code, "reason": clean[:200]},
                created_at_utc=now_iso,
            )
            return self.backend.row_to_campaign(
                conn.execute("SELECT * FROM campaigns WHERE campaign_id = ?;", (cid,)).fetchone()
            )

    def set_orchestration_state(self, campaign_id: str, orchestration_state: str) -> None:
        cid = validate_identifier(campaign_id)
        now_iso = utc_now_iso()
        with self.backend.write_transaction() as conn:
            conn.execute(
                "UPDATE campaigns SET orchestration_state = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                (orchestration_state, now_iso, cid),
            )
