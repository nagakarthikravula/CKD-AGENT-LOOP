"""Persistent registry operations for Optuna studies, trial bindings, and closure."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal, Mapping

from agent.errors import (
    CampaignConfigurationMismatchError,
    PersistenceError,
)
from agent.optimization.trial_models import (
    OptunaStudyRecord,
    OptunaTrialBindingRecord,
    TrialLifecycleState,
)
from agent.planner_models import ProposalSource
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry, utc_now_iso
from shared.validators import validate_identifier, validate_sha256, validate_strict_int


def _row_to_study(row: sqlite3.Row) -> OptunaStudyRecord:
    return OptunaStudyRecord(
        campaign_id=row["campaign_id"],
        study_name=row["study_name"],
        direction=row["direction"],
        objective_name=row["objective_name"],
        sampler_name=row["sampler_name"],
        sampler_seed=row["sampler_seed"],
        startup_trials=row["startup_trials"],
        search_space_digest=row["search_space_digest"],
        startup_enqueued=bool(row["startup_enqueued"]),
        created_at_utc=row["created_at_utc"],
        updated_at_utc=row["updated_at_utc"],
    )


def _row_to_binding(row: sqlite3.Row) -> OptunaTrialBindingRecord:
    hp = None
    if row["requested_hyperparameters_json"] is not None:
        loaded = json.loads(row["requested_hyperparameters_json"])
        if type(loaded) is not dict:
            raise PersistenceError("Corrupted requested_hyperparameters_json in optuna_trial_bindings")
        hp = loaded
    prop_source = (
        ProposalSource(row["proposal_source"])
        if row["proposal_source"] is not None
        else None
    )
    return OptunaTrialBindingRecord(
        campaign_id=row["campaign_id"],
        study_name=row["study_name"],
        optuna_trial_number=row["optuna_trial_number"],
        bound_experiment_id=row["bound_experiment_id"],
        proposed_experiment_id=row["proposed_experiment_id"],
        model_type=row["model_type"],
        requested_hyperparameters=hp,
        experiment_signature=row["experiment_signature"],
        proposal_source=prop_source,
        lifecycle_state=TrialLifecycleState(row["lifecycle_state"]),
        intended_optuna_state=row["intended_optuna_state"],
        intended_objective_value=row["intended_objective_value"],
        told_optuna_state=row["told_optuna_state"],
        told_objective_value=row["told_objective_value"],
        last_reservation_id=row["last_reservation_id"],
        reason=row["reason"],
        created_at_utc=row["created_at_utc"],
        updated_at_utc=row["updated_at_utc"],
    )


class OptunaTrialRegistry:
    """Authoritative SQLite persistence for campaign-study metadata & 1-to-1 trial bindings."""

    def __init__(self, campaign_registry: CampaignRegistry) -> None:
        self.campaign_registry = campaign_registry
        self.backend: SqliteCampaignRegistry = campaign_registry.backend

    def get_study_record(self, campaign_id: str) -> OptunaStudyRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM optuna_studies WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            return _row_to_study(row) if row is not None else None

    def register_or_verify_study(
        self,
        *,
        campaign_id: str,
        study_name: str,
        sampler_seed: int,
        startup_trials: int,
        search_space_digest: str,
    ) -> OptunaStudyRecord:
        """Create optuna_studies record or fail-closed verify existing study matches campaign."""

        cid = validate_identifier(campaign_id)
        digest = validate_sha256(search_space_digest)
        now = utc_now_iso()
        self.backend.initialize()

        with self.backend.write_transaction() as conn:
            camp_row = conn.execute(
                "SELECT campaign_id FROM campaigns WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if camp_row is None:
                raise PersistenceError(f"Campaign {cid!r} does not exist")

            row = conn.execute(
                "SELECT * FROM optuna_studies WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is not None:
                rec = _row_to_study(row)
                if (
                    rec.study_name != study_name
                    or rec.sampler_seed != sampler_seed
                    or rec.startup_trials != startup_trials
                    or rec.search_space_digest != digest
                ):
                    raise CampaignConfigurationMismatchError(
                        "Existing Optuna study binding metadata conflicts with campaign configuration"
                    )
                return rec

            conn.execute(
                """
                INSERT INTO optuna_studies(
                    campaign_id, study_name, direction, objective_name,
                    sampler_name, sampler_seed, startup_trials,
                    search_space_digest, startup_enqueued, created_at_utc, updated_at_utc
                )
                VALUES (?, ?, 'maximize', 'cv_metrics.auroc', 'tpe', ?, ?, ?, 0, ?, ?);
                """,
                (cid, study_name, sampler_seed, startup_trials, digest, now, now),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=None,
                attempt=None,
                event_type="OPTUNA_STUDY_REGISTERED",
                payload={
                    "study_name": study_name,
                    "sampler_seed": sampler_seed,
                    "startup_trials": startup_trials,
                    "search_space_digest": digest,
                },
                created_at_utc=now,
            )
            created = conn.execute(
                "SELECT * FROM optuna_studies WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            assert created is not None
            return _row_to_study(created)

    def mark_startup_enqueued(self, campaign_id: str) -> OptunaStudyRecord:
        cid = validate_identifier(campaign_id)
        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            conn.execute(
                "UPDATE optuna_studies SET startup_enqueued = 1, updated_at_utc = ? WHERE campaign_id = ?;",
                (now, cid),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=None,
                attempt=None,
                event_type="OPTUNA_STARTUP_TRIALS_ENQUEUED",
                payload={"startup_enqueued": True},
                created_at_utc=now,
            )
            row = conn.execute(
                "SELECT * FROM optuna_studies WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Missing optuna_studies record for {cid!r}")
            return _row_to_study(row)

    def is_optimization_closed(self, campaign_id: str) -> bool:
        camp = self.campaign_registry.get_campaign(campaign_id)
        return camp.optimization_closed

    def close_optimization(self, campaign_id: str, *, reason: str) -> None:
        """Permanently close optimization and terminalize any RETRY_PENDING work consistently (M2-P7-003)."""

        cid = validate_identifier(campaign_id)
        clean_reason = reason.strip()
        if not clean_reason or len(clean_reason) > 300:
            raise ValueError("Close reason must be 1..300 non-blank characters")
        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            row = conn.execute(
                "SELECT optimization_closed FROM campaigns WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                raise PersistenceError(f"Campaign {cid!r} not found")
            if bool(row["optimization_closed"]):
                return

            # M2-P7-003: Deterministically terminalize RETRY_PENDING experiments without allocating another execution
            self.campaign_registry._terminalize_unretryable_experiments_in_tx(
                conn,
                campaign_id=cid,
                now=now,
                reason=f"permanent_optimization_closure:{clean_reason[:120]}",
            )
            # Mark any RETRY_PENDING Optuna bindings (where no unresolved active attempt exists)
            # as TELL_PENDING FAIL so synchronization completes cleanly without retraining.
            binding_rows = conn.execute(
                """
                SELECT optuna_trial_number, study_name, last_reservation_id
                FROM optuna_trial_bindings
                WHERE campaign_id = ? AND lifecycle_state = ?;
                """,
                (cid, TrialLifecycleState.RETRY_PENDING.value),
            ).fetchall()
            for brow in binding_rows:
                att_row = None
                if brow["last_reservation_id"] is not None:
                    att_row = conn.execute(
                        "SELECT attempt_state FROM execution_attempts WHERE reservation_id = ?;",
                        (brow["last_reservation_id"],),
                    ).fetchone()
                # If last reservation already terminal (FAILED/INTERRUPTED/COMPLETED), transition binding to TELL_PENDING FAIL
                if att_row is None or att_row["attempt_state"] in ("FAILED", "INTERRUPTED", "COMPLETED"):
                    conn.execute(
                        """
                        UPDATE optuna_trial_bindings
                        SET lifecycle_state = ?,
                            intended_optuna_state = 'FAIL',
                            intended_objective_value = NULL,
                            reason = ?,
                            updated_at_utc = ?
                        WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                        """,
                        (
                            TrialLifecycleState.TELL_PENDING.value,
                            "retry_terminalized_on_permanent_closure",
                            now,
                            cid,
                            brow["study_name"],
                            brow["optuna_trial_number"],
                        ),
                    )

            conn.execute(
                """
                UPDATE campaigns
                SET optimization_closed = 1,
                    optimization_closed_at_utc = ?,
                    optimization_close_reason = ?,
                    updated_at_utc = ?
                WHERE campaign_id = ?;
                """,
                (now, clean_reason, now, cid),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=None,
                attempt=None,
                event_type="OPTIMIZATION_PERMANENTLY_CLOSED",
                payload={"reason": clean_reason},
                created_at_utc=now,
            )

    def record_asked_trial(
        self,
        *,
        campaign_id: str,
        study_name: str,
        optuna_trial_number: int,
        proposed_experiment_id: str,
        model_type: str | None = None,
    ) -> OptunaTrialBindingRecord:
        cid = validate_identifier(campaign_id)
        trial_num = validate_strict_int(optuna_trial_number, minimum=0)
        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            existing = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                """,
                (cid, study_name, trial_num),
            ).fetchone()
            if existing is not None:
                raise PersistenceError(
                    f"Optuna trial {trial_num} in {study_name!r} already recorded in trial bindings"
                )
            conn.execute(
                """
                INSERT INTO optuna_trial_bindings(
                    campaign_id, study_name, optuna_trial_number,
                    bound_experiment_id, proposed_experiment_id,
                    model_type, requested_hyperparameters_json, experiment_signature,
                    proposal_source, lifecycle_state, created_at_utc, updated_at_utc
                )
                VALUES (?, ?, ?, NULL, ?, ?, NULL, NULL, NULL, ?, ?, ?);
                """,
                (
                    cid,
                    study_name,
                    trial_num,
                    proposed_experiment_id,
                    model_type,
                    TrialLifecycleState.ASKED.value,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                """,
                (cid, study_name, trial_num),
            ).fetchone()
            assert row is not None
            return _row_to_binding(row)

    def update_binding(
        self,
        *,
        campaign_id: str,
        study_name: str,
        optuna_trial_number: int,
        lifecycle_state: TrialLifecycleState,
        proposed_experiment_id: str | None = None,
        bound_experiment_id: str | None = None,
        model_type: str | None = None,
        requested_hyperparameters: Mapping[str, Any] | None = None,
        experiment_signature: str | None = None,
        proposal_source: ProposalSource | None = None,
        intended_optuna_state: Literal["COMPLETE", "FAIL"] | None = None,
        intended_objective_value: float | None = None,
        told_optuna_state: Literal["COMPLETE", "FAIL"] | None = None,
        told_objective_value: float | None = None,
        last_reservation_id: str | None = None,
        reason: str | None = None,
        clear_intended_objective: bool = False,
    ) -> OptunaTrialBindingRecord:
        cid = validate_identifier(campaign_id)
        trial_num = validate_strict_int(optuna_trial_number, minimum=0)
        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            row = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                """,
                (cid, study_name, trial_num),
            ).fetchone()
            if row is None:
                raise PersistenceError(
                    f"Optuna trial binding not found for ({cid!r}, {study_name!r}, {trial_num})"
                )
            cur = _row_to_binding(row)
            new_bound_exp = (
                bound_experiment_id if bound_experiment_id is not None else cur.bound_experiment_id
            )
            new_proposed_exp = (
                proposed_experiment_id
                if proposed_experiment_id is not None
                else cur.proposed_experiment_id
            )
            new_model = model_type if model_type is not None else cur.model_type
            new_hp = (
                dict(requested_hyperparameters)
                if requested_hyperparameters is not None
                else cur.requested_hyperparameters
            )
            new_hp_json = (
                json.dumps(new_hp, sort_keys=True, allow_nan=False)
                if new_hp is not None
                else None
            )
            new_sig = (
                validate_sha256(experiment_signature)
                if experiment_signature is not None
                else cur.experiment_signature
            )
            new_src = proposal_source if proposal_source is not None else cur.proposal_source
            new_int_state = (
                intended_optuna_state
                if intended_optuna_state is not None
                else cur.intended_optuna_state
            )
            if clear_intended_objective:
                new_int_obj = None
            else:
                new_int_obj = (
                    intended_objective_value
                    if intended_objective_value is not None
                    else cur.intended_objective_value
                )
            new_told_state = (
                told_optuna_state if told_optuna_state is not None else cur.told_optuna_state
            )
            new_told_obj = (
                told_objective_value
                if told_objective_value is not None
                else cur.told_objective_value
            )
            new_res_id = (
                last_reservation_id if last_reservation_id is not None else cur.last_reservation_id
            )
            new_reason = reason if reason is not None else cur.reason

            try:
                conn.execute(
                    """
                    UPDATE optuna_trial_bindings
                    SET bound_experiment_id = ?,
                        proposed_experiment_id = ?,
                        model_type = ?,
                        requested_hyperparameters_json = ?,
                        experiment_signature = ?,
                        proposal_source = ?,
                        lifecycle_state = ?,
                        intended_optuna_state = ?,
                        intended_objective_value = ?,
                        told_optuna_state = ?,
                        told_objective_value = ?,
                        last_reservation_id = ?,
                        reason = ?,
                        updated_at_utc = ?
                    WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                    """,
                    (
                        new_bound_exp,
                        new_proposed_exp,
                        new_model,
                        new_hp_json,
                        new_sig,
                        new_src.value if new_src is not None else None,
                        lifecycle_state.value,
                        new_int_state,
                        new_int_obj,
                        new_told_state,
                        new_told_obj,
                        new_res_id,
                        new_reason,
                        now,
                        cid,
                        study_name,
                        trial_num,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise PersistenceError(
                    f"Optuna 1-to-1 trial/experiment binding uniqueness violation: {type(exc).__name__}"
                ) from exc

            updated = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                """,
                (cid, study_name, trial_num),
            ).fetchone()
            assert updated is not None
            return _row_to_binding(updated)

    def record_orphaned_trial_failed(
        self,
        *,
        campaign_id: str,
        study_name: str,
        optuna_trial_number: int,
        reason: str,
    ) -> OptunaTrialBindingRecord:
        cid = validate_identifier(campaign_id)
        trial_num = validate_strict_int(optuna_trial_number, minimum=0)
        now = utc_now_iso()
        with self.backend.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO optuna_trial_bindings(
                    campaign_id, study_name, optuna_trial_number,
                    bound_experiment_id, proposed_experiment_id,
                    lifecycle_state, intended_optuna_state, told_optuna_state,
                    reason, created_at_utc, updated_at_utc
                )
                VALUES (?, ?, ?, NULL, ?, ?, 'FAIL', 'FAIL', ?, ?, ?);
                """,
                (
                    cid,
                    study_name,
                    trial_num,
                    f"orphan-optuna-t{trial_num:04d}",
                    TrialLifecycleState.FAILED.value,
                    reason[:300],
                    now,
                    now,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=None,
                attempt=None,
                event_type="ORPHANED_OPTUNA_TRIAL_FAILED",
                payload={"optuna_trial_number": trial_num, "reason": reason[:200]},
                created_at_utc=now,
            )
            row = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND study_name = ? AND optuna_trial_number = ?;
                """,
                (cid, study_name, trial_num),
            ).fetchone()
            assert row is not None
            return _row_to_binding(row)

    def list_trial_bindings(self, campaign_id: str) -> list[OptunaTrialBindingRecord]:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ?
                ORDER BY optuna_trial_number ASC;
                """,
                (cid,),
            ).fetchall()
            return [_row_to_binding(r) for r in rows]

    def get_binding_by_trial(
        self, campaign_id: str, optuna_trial_number: int
    ) -> OptunaTrialBindingRecord | None:
        cid = validate_identifier(campaign_id)
        tnum = validate_strict_int(optuna_trial_number, minimum=0)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND optuna_trial_number = ?;
                """,
                (cid, tnum),
            ).fetchone()
            return _row_to_binding(row) if row is not None else None

    def get_binding_by_experiment(
        self, campaign_id: str, experiment_id: str
    ) -> OptunaTrialBindingRecord | None:
        cid = validate_identifier(campaign_id)
        eid = validate_identifier(experiment_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM optuna_trial_bindings
                WHERE campaign_id = ? AND bound_experiment_id = ?;
                """,
                (cid, eid),
            ).fetchone()
            return _row_to_binding(row) if row is not None else None
