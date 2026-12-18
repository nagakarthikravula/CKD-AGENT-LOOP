"""Transactional SQLite repository operations for Phase 10 evaluation plans, selection & freeze."""

from __future__ import annotations

import json
import sqlite3
from typing import Callable

from agent.errors import (
    ChampionFreezeConflictError,
    ChampionFreezeIntegrityError,
    IntegrityIncidentError,
    PersistenceError,
    SelectionEvidenceError,
)
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import UNRESOLVED_ATTEMPT_STATES
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FrozenChampionRecord,
    ImmutableFreezeIntent,
    SelectionDecisionRecord,
    SelectionOutcomeStatus,
    SyntheticEvidenceSetRecord,
    SyntheticValidationFeedback,
    canonical_json_sha256,
    compute_evaluation_plan_digest,
    compute_evaluation_plan_intent_digest,
    compute_freeze_digest,
    compute_freeze_intent_digest,
)
from shared.validators import validate_identifier


class SelectionRepository:
    """Durable SQLite persistence over Phase 10 tables in registry schema v1.4.0."""

    def __init__(self, campaign_registry: CampaignRegistry) -> None:
        self.campaign_registry = campaign_registry
        self.backend = campaign_registry.backend

    def get_evaluation_plan(self, campaign_id: str) -> ExpectedEvaluationPlan | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return ExpectedEvaluationPlan.model_validate_json(row["record_json"]) if row else None

    def get_evidence_set(self, campaign_id: str) -> SyntheticEvidenceSetRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return SyntheticEvidenceSetRecord.model_validate_json(row["record_json"]) if row else None

    def list_feedback(self, campaign_id: str) -> tuple[SyntheticValidationFeedback, ...]:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            rows = conn.execute(
                "SELECT record_json FROM synthetic_validation_feedback WHERE campaign_id = ? ORDER BY rowid ASC;",
                (cid,),
            ).fetchall()
        return tuple(
            SyntheticValidationFeedback.model_validate_json(row["record_json"]) for row in rows
        )

    def get_selection_decision(
        self,
        campaign_id: str,
        *,
        evidence_set_id: str | None = None,
        handover_digest: str | None = None,
        selection_policy_version: str | None = None,
    ) -> SelectionDecisionRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            if (
                evidence_set_id is not None
                and handover_digest is not None
                and selection_policy_version is not None
            ):
                row = conn.execute(
                    """
                    SELECT record_json FROM selection_decisions
                    WHERE campaign_id = ? AND evidence_set_id = ? AND handover_digest = ? AND selection_policy_version = ?;
                    """,
                    (cid, evidence_set_id, handover_digest, selection_policy_version),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT record_json FROM selection_decisions WHERE campaign_id = ? ORDER BY rowid DESC LIMIT 1;",
                    (cid,),
                ).fetchone()
        return SelectionDecisionRecord.model_validate_json(row["record_json"]) if row else None

    def get_frozen_champion(self, campaign_id: str) -> FrozenChampionRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return FrozenChampionRecord.model_validate_json(row["record_json"]) if row else None

    def has_legacy_phase10_records_without_plan(self, campaign_id: str) -> bool:
        """Detect historical v1.3.0 Phase 10 rows migrated without an ExpectedEvaluationPlan row."""

        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            plan_row = conn.execute(
                "SELECT 1 FROM expected_evaluation_plans WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if plan_row is not None:
                return False
            for tbl in (
                "synthetic_validation_feedback",
                "selection_evidence_sets",
                "selection_decisions",
                "frozen_champions",
            ):
                hit = conn.execute(
                    f"SELECT 1 FROM {tbl} WHERE campaign_id = ? LIMIT 1;",
                    (cid,),
                ).fetchone()
                if hit is not None:
                    return True
        return False

    def _record_integrity_block_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        reason: str,
        event_type: str,
        payload: dict[str, object],
        experiment_id: str | None = None,
        attempt: int | None = None,
        now: str,
    ) -> None:
        conn.execute(
            """
            UPDATE campaigns
            SET blocked_integrity = 1,
                integrity_block_reason = ?,
                orchestration_state = 'BLOCKED_INTEGRITY',
                updated_at_utc = ?
            WHERE campaign_id = ?;
            """,
            (reason[:300], now, campaign_id),
        )
        self.backend.append_event(
            conn,
            campaign_id=campaign_id,
            experiment_id=experiment_id,
            attempt=attempt,
            event_type=event_type,
            payload=payload,
            created_at_utc=now,
        )

    def persist_evaluation_plan_atomically(
        self,
        plan: ExpectedEvaluationPlan,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[ExpectedEvaluationPlan, bool]:
        """Atomically persist immutable ExpectedEvaluationPlan (`(record, created)`), or commit conflict block."""

        if _pre_tx_hook is not None:
            _pre_tx_hook()

        checked = ExpectedEvaluationPlan.model_validate(plan.model_dump(mode="json"))
        if (
            compute_evaluation_plan_intent_digest(checked) != checked.plan_intent_digest
            or compute_evaluation_plan_digest(checked) != checked.plan_digest
        ):
            raise SelectionEvidenceError("ExpectedEvaluationPlan digest verification failed")

        now = utc_now_iso()
        conflict_reason: str | None = None
        try:
            with self.backend.write_transaction() as conn:
                camp_row = conn.execute(
                    "SELECT blocked_integrity, optimization_closed FROM campaigns WHERE campaign_id = ?;",
                    (checked.campaign_id,),
                ).fetchone()
                if camp_row is None:
                    raise PersistenceError(f"Campaign {checked.campaign_id!r} not found")
                if bool(camp_row["blocked_integrity"]):
                    raise IntegrityIncidentError(
                        f"Campaign {checked.campaign_id!r} already has active integrity block"
                    )
                if not bool(camp_row["optimization_closed"]):
                    raise SelectionEvidenceError(
                        "Cannot create ExpectedEvaluationPlan before permanent optimization closure"
                    )

                for tbl in (
                    "synthetic_validation_feedback",
                    "selection_evidence_sets",
                    "selection_decisions",
                    "frozen_champions",
                ):
                    if (
                        conn.execute(
                            "SELECT 1 FROM expected_evaluation_plans WHERE campaign_id = ?;",
                            (checked.campaign_id,),
                        ).fetchone()
                        is None
                        and conn.execute(
                            f"SELECT 1 FROM {tbl} WHERE campaign_id = ? LIMIT 1;",
                            (checked.campaign_id,),
                        ).fetchone()
                        is not None
                    ):
                        raise SelectionEvidenceError(
                            f"Historical pre-plan records exist in {tbl}; cannot fabricate evaluation plan provenance"
                        )

                existing = conn.execute(
                    "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                    (checked.campaign_id,),
                ).fetchone()
                if existing is not None:
                    prior = ExpectedEvaluationPlan.model_validate_json(existing["record_json"])
                    if (
                        prior.plan_intent_digest == checked.plan_intent_digest
                        and prior.plan_id == checked.plan_id
                    ):
                        return prior, False

                    conflict_reason = (
                        f"Conflicting ExpectedEvaluationPlan rejected for campaign {checked.campaign_id!r}: "
                        f"existing immutable plan={prior.plan_id} cannot be modified or replaced"
                    )
                    self._record_integrity_block_in_tx(
                        conn,
                        campaign_id=checked.campaign_id,
                        reason=conflict_reason,
                        event_type="PLAN_CONFLICT_INTEGRITY_BLOCK",
                        payload={
                            "existing_plan_id": prior.plan_id,
                            "existing_plan_intent_digest": prior.plan_intent_digest,
                            "incoming_plan_id": checked.plan_id,
                            "incoming_plan_intent_digest": checked.plan_intent_digest,
                        },
                        now=now,
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO expected_evaluation_plans(
                            plan_id, campaign_id, handover_package_id, handover_digest,
                            closure_id, dataset_fingerprint, split_manifest_id,
                            selection_policy_version, synthetic_validation_policy_version,
                            evaluation_membership_policy_version, baseline_experiment_id,
                            expected_experiment_ids_json, plan_digest, record_json, created_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            checked.plan_id,
                            checked.campaign_id,
                            checked.handover_package_id,
                            checked.handover_digest,
                            checked.closure_id,
                            checked.dataset_fingerprint,
                            checked.split_manifest_id,
                            checked.selection_policy_version,
                            checked.synthetic_validation_policy_version,
                            checked.evaluation_membership_policy_version,
                            checked.baseline_binding.experiment_id,
                            json.dumps(list(checked.expected_experiment_ids)),
                            checked.plan_digest,
                            checked.model_dump_json(),
                            checked.created_at_utc,
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=checked.campaign_id,
                        experiment_id=None,
                        attempt=None,
                        event_type="EXPECTED_EVALUATION_PLAN_FIXED",
                        payload={
                            "plan_id": checked.plan_id,
                            "plan_digest": checked.plan_digest,
                            "expected_experiment_ids": list(checked.expected_experiment_ids),
                            "candidate_limit": checked.candidate_limit,
                        },
                        created_at_utc=now,
                    )
        except (IntegrityIncidentError, SelectionEvidenceError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                "Failed to persist ExpectedEvaluationPlan or plan-conflict integrity block cleanly; reconciliation required"
            ) from exc

        if conflict_reason is not None:
            raise IntegrityIncidentError(conflict_reason)
        return checked, True

    def ingest_feedback_idempotently(
        self,
        feedback: SyntheticValidationFeedback,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[SyntheticValidationFeedback, bool]:
        """Insert synthetic validation feedback (returns `(record, created)`), or commit conflict block."""

        if _pre_tx_hook is not None:
            _pre_tx_hook()

        now = utc_now_iso()
        conflict_reason: str | None = None
        try:
            with self.backend.write_transaction() as conn:
                camp_row = conn.execute(
                    "SELECT blocked_integrity, optimization_closed FROM campaigns WHERE campaign_id = ?;",
                    (feedback.campaign_id,),
                ).fetchone()
                if camp_row is None:
                    raise PersistenceError(f"Campaign {feedback.campaign_id!r} not found")
                if bool(camp_row["blocked_integrity"]):
                    raise IntegrityIncidentError(
                        f"Campaign {feedback.campaign_id!r} already has active integrity block"
                    )
                if not bool(camp_row["optimization_closed"]):
                    raise SelectionEvidenceError(
                        "Synthetic validation feedback rejected before permanent optimization closure"
                    )

                plan_row = conn.execute(
                    "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                    (feedback.campaign_id,),
                ).fetchone()
                if plan_row is None:
                    raise SelectionEvidenceError(
                        "Synthetic validation feedback rejected before immutable ExpectedEvaluationPlan creation"
                    )
                plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
                if (
                    plan.handover_digest != feedback.handover_digest
                    or plan.dataset_fingerprint != feedback.dataset_fingerprint
                    or plan.split_manifest_id != feedback.split_manifest_id
                    or plan.synthetic_validation_policy_version != feedback.synthetic_validation_policy_version
                ):
                    raise SelectionEvidenceError(
                        "Synthetic validation feedback disagrees with persisted ExpectedEvaluationPlan identity/policy"
                    )
                allowed_ids = set(plan.expected_experiment_ids)
                if plan.require_baseline_validation_feedback:
                    allowed_ids.add(plan.baseline_binding.experiment_id)
                if feedback.experiment_id not in allowed_ids:
                    raise SelectionEvidenceError(
                        f"Candidate {feedback.experiment_id!r} is outside fixed ExpectedEvaluationPlan membership"
                    )

                existing_by_eval = conn.execute(
                    "SELECT record_json FROM synthetic_validation_feedback WHERE validation_eval_id = ?;",
                    (feedback.validation_eval_id,),
                ).fetchone()
                existing_by_cand = conn.execute(
                    """
                    SELECT record_json FROM synthetic_validation_feedback
                    WHERE campaign_id = ? AND experiment_id = ? AND attempt = ? AND handover_digest = ?;
                    """,
                    (
                        feedback.campaign_id,
                        feedback.experiment_id,
                        feedback.attempt,
                        feedback.handover_digest,
                    ),
                ).fetchone()

                existing_row = existing_by_eval or existing_by_cand
                if existing_row is not None:
                    prior = SyntheticValidationFeedback.model_validate_json(
                        existing_row["record_json"]
                    )
                    if prior == feedback:
                        return prior, False
                    conflict_reason = (
                        f"Conflicting synthetic validation feedback detected for "
                        f"eval={feedback.validation_eval_id} candidate={feedback.experiment_id} attempt={feedback.attempt}"
                    )
                    self._record_integrity_block_in_tx(
                        conn,
                        campaign_id=feedback.campaign_id,
                        reason=conflict_reason,
                        event_type="SELECTION_FEEDBACK_CONFLICT_BLOCK",
                        experiment_id=feedback.experiment_id,
                        attempt=feedback.attempt,
                        payload={
                            "validation_eval_id": feedback.validation_eval_id,
                            "prior_eval_id": prior.validation_eval_id,
                            "prior_digest": prior.feedback_evidence_digest,
                            "incoming_digest": feedback.feedback_evidence_digest,
                        },
                        now=now,
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO synthetic_validation_feedback(
                            validation_eval_id, campaign_id, experiment_id, attempt,
                            artifact_id, artifact_sha256, provenance_sha256, handover_digest,
                            feedback_evidence_digest, evaluation_status, verdict,
                            eligible_indication, record_json, created_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            feedback.validation_eval_id,
                            feedback.campaign_id,
                            feedback.experiment_id,
                            feedback.attempt,
                            feedback.artifact_id,
                            feedback.artifact_sha256,
                            feedback.provenance_sha256,
                            feedback.handover_digest,
                            feedback.feedback_evidence_digest,
                            feedback.evaluation_status.value,
                            feedback.verdict.value,
                            1 if feedback.eligible_indication else 0,
                            feedback.model_dump_json(),
                            now,
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=feedback.campaign_id,
                        experiment_id=feedback.experiment_id,
                        attempt=feedback.attempt,
                        event_type="SYNTHETIC_VALIDATION_FEEDBACK_INGESTED",
                        payload={
                            "validation_eval_id": feedback.validation_eval_id,
                            "plan_id": plan.plan_id,
                            "verdict": feedback.verdict.value,
                            "evaluation_status": feedback.evaluation_status.value,
                            "feedback_evidence_digest": feedback.feedback_evidence_digest,
                        },
                        created_at_utc=now,
                    )
        except (IntegrityIncidentError, SelectionEvidenceError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                "Failed to persist synthetic validation feedback or conflict integrity block cleanly"
            ) from exc

        if conflict_reason is not None:
            raise IntegrityIncidentError(conflict_reason)
        return feedback, True

    def upsert_evidence_set(
        self,
        *,
        campaign_id: str,
        evidence_set_id: str,
        handover_package_id: str,
        handover_digest: str,
        closure_id: str,
        caller_expected_experiment_ids: tuple[str, ...] | None = None,
        close: bool = True,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> SyntheticEvidenceSetRecord:
        """Close the immutable evaluation-set snapshot strictly from persisted ExpectedEvaluationPlan & complete feedback."""

        if _pre_tx_hook is not None:
            _pre_tx_hook()

        cid = validate_identifier(campaign_id)
        es_id = validate_identifier(evidence_set_id)
        now = utc_now_iso()
        adaptive_conflict_reason: str | None = None

        try:
            with self.backend.write_transaction() as conn:
                camp_row = conn.execute(
                    "SELECT blocked_integrity, optimization_closed FROM campaigns WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if camp_row is None:
                    raise PersistenceError(f"Campaign {cid!r} not found")
                if bool(camp_row["blocked_integrity"]):
                    raise IntegrityIncidentError(f"Campaign {cid!r} is integrity-blocked")
                if not bool(camp_row["optimization_closed"]):
                    raise SelectionEvidenceError(
                        "Cannot close selection evidence set before optimization closure"
                    )

                plan_row = conn.execute(
                    "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if plan_row is None:
                    raise SelectionEvidenceError(
                        "Immutable ExpectedEvaluationPlan must exist before evidence set closure"
                    )
                plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
                if plan.handover_digest != handover_digest or plan.closure_id != closure_id:
                    raise SelectionEvidenceError(
                        "Closure request handover/closure identity disagrees with ExpectedEvaluationPlan"
                    )

                planned_ids = plan.expected_experiment_ids
                if caller_expected_experiment_ids is not None:
                    caller_sorted = tuple(sorted(set(caller_expected_experiment_ids)))
                    if caller_sorted != planned_ids:
                        adaptive_conflict_reason = (
                            "Caller-supplied expected_experiment_ids disagrees with immutable ExpectedEvaluationPlan membership"
                        )
                        fb_count = conn.execute(
                            "SELECT COUNT(*) AS cnt FROM synthetic_validation_feedback WHERE campaign_id = ?;",
                            (cid,),
                        ).fetchone()["cnt"]
                        if fb_count > 0:
                            # Adaptive subset/superset attempt after feedback -> durable block!
                            self._record_integrity_block_in_tx(
                                conn,
                                campaign_id=cid,
                                reason=adaptive_conflict_reason,
                                event_type="ADAPTIVE_MEMBERSHIP_CLOSURE_BLOCKED",
                                payload={
                                    "plan_id": plan.plan_id,
                                    "planned_experiment_ids": list(planned_ids),
                                    "caller_experiment_ids": list(caller_sorted),
                                    "feedback_count": fb_count,
                                },
                                now=now,
                            )
                        else:
                            raise SelectionEvidenceError(adaptive_conflict_reason)

                if adaptive_conflict_reason is None:
                    # Enforce evidence completeness: every required candidate must already have valid feedback
                    required_ids = set(planned_ids)
                    if plan.require_baseline_validation_feedback:
                        required_ids.add(plan.baseline_binding.experiment_id)
                    fb_rows = conn.execute(
                        """
                        SELECT experiment_id FROM synthetic_validation_feedback
                        WHERE campaign_id = ? AND handover_digest = ?;
                        """,
                        (cid, plan.handover_digest),
                    ).fetchall()
                    present_ids = {r["experiment_id"] for r in fb_rows}
                    missing_ids = sorted(required_ids - present_ids)
                    if close and missing_ids:
                        raise SelectionEvidenceError(
                            f"Cannot close evidence set while required synthetic feedback is missing: {missing_ids}"
                        )

                    existing = conn.execute(
                        "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
                        (cid,),
                    ).fetchone()
                    if existing is not None:
                        cur = SyntheticEvidenceSetRecord.model_validate_json(existing["record_json"])
                        if (
                            cur.evidence_set_id != es_id
                            or cur.plan_digest != plan.plan_digest
                            or cur.handover_digest != handover_digest
                            or cur.expected_experiment_ids != planned_ids
                        ):
                            raise SelectionEvidenceError(
                                "Existing synthetic evidence set differs in plan, identity, handover, or expected candidates"
                            )
                        if cur.is_closed or not close:
                            return cur
                        closed_rec = cur.model_copy(
                            update={"is_closed": True, "closed_at_utc": now}
                        )
                        conn.execute(
                            """
                            UPDATE selection_evidence_sets
                            SET is_closed = 1, closed_at_utc = ?, record_json = ?, updated_at_utc = ?
                            WHERE campaign_id = ?;
                            """,
                            (now, closed_rec.model_dump_json(), now, cid),
                        )
                        self.backend.append_event(
                            conn,
                            campaign_id=cid,
                            experiment_id=None,
                            attempt=None,
                            event_type="SYNTHETIC_EVIDENCE_SET_CLOSED",
                            payload={
                                "evidence_set_id": closed_rec.evidence_set_id,
                                "plan_id": plan.plan_id,
                                "count": len(planned_ids),
                            },
                            created_at_utc=now,
                        )
                        return closed_rec

                    ev_digest = canonical_json_sha256({
                        "evidence_set_id": es_id,
                        "campaign_id": cid,
                        "evaluation_plan_id": plan.plan_id,
                        "plan_digest": plan.plan_digest,
                        "handover_package_id": handover_package_id,
                        "handover_digest": handover_digest,
                        "closure_id": closure_id,
                        "expected_experiment_ids": list(planned_ids),
                    })
                    rec = SyntheticEvidenceSetRecord(
                        evidence_set_id=es_id,
                        campaign_id=cid,
                        evaluation_plan_id=plan.plan_id,
                        plan_digest=plan.plan_digest,
                        handover_package_id=handover_package_id,
                        handover_digest=handover_digest,
                        closure_id=closure_id,
                        expected_experiment_ids=planned_ids,
                        is_closed=close,
                        closed_at_utc=now if close else None,
                        evidence_set_digest=ev_digest,
                        created_at_utc=now,
                    )
                    conn.execute(
                        """
                        INSERT INTO selection_evidence_sets(
                            campaign_id, evidence_set_id, handover_package_id, handover_digest,
                            closure_id, expected_experiment_ids_json, is_closed, closed_at_utc,
                            record_json, created_at_utc, updated_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            rec.campaign_id,
                            rec.evidence_set_id,
                            rec.handover_package_id,
                            rec.handover_digest,
                            rec.closure_id,
                            json.dumps(list(planned_ids)),
                            1 if rec.is_closed else 0,
                            rec.closed_at_utc,
                            rec.model_dump_json(),
                            now,
                            now,
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=None,
                        attempt=None,
                        event_type="SYNTHETIC_EVIDENCE_SET_CLOSED" if close else "SYNTHETIC_EVIDENCE_SET_DEFINED",
                        payload={
                            "evidence_set_id": rec.evidence_set_id,
                            "plan_id": plan.plan_id,
                            "count": len(planned_ids),
                        },
                        created_at_utc=now,
                    )
                    return rec
        except (IntegrityIncidentError, SelectionEvidenceError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError("Failed to persist synthetic evidence set closure cleanly") from exc

        raise SelectionEvidenceError(adaptive_conflict_reason)

    def persist_selection_decision_idempotently(
        self,
        decision: SelectionDecisionRecord,
        *,
        in_tx_verify_fn: Callable[[sqlite3.Connection, ExpectedEvaluationPlan, SyntheticEvidenceSetRecord], SelectionDecisionRecord] | None = None,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[SelectionDecisionRecord, bool]:
        """Atomically re-verify authoritative DB state & persist SelectionDecisionRecord (or block on conflict)."""

        if _pre_tx_hook is not None:
            _pre_tx_hook()

        now = utc_now_iso()
        conflict_reason: str | None = None
        stale_error: Exception | None = None
        try:
            with self.backend.write_transaction() as conn:
                cid = decision.campaign_id
                camp_row = conn.execute(
                    "SELECT blocked_integrity, optimization_closed FROM campaigns WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if camp_row is None:
                    raise PersistenceError(f"Campaign {cid!r} not found")
                if not bool(camp_row["optimization_closed"]):
                    raise SelectionEvidenceError(
                        "Cannot persist selection decision before permanent optimization closure"
                    )
                if bool(camp_row["blocked_integrity"]):
                    raise IntegrityIncidentError(
                        f"Campaign {cid!r} is integrity-blocked; refusing to persist selection decision"
                    )

                unresolved_count = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM execution_attempts
                    WHERE campaign_id = ? AND attempt_state IN ('RESERVED', 'RUNNING', 'RECONCILIATION_REQUIRED');
                    """,
                    (cid,),
                ).fetchone()["cnt"]
                if unresolved_count > 0:
                    raise SelectionEvidenceError(
                        "Unresolved execution attempts exist; refusing to persist selection decision"
                    )

                plan_row = conn.execute(
                    "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if plan_row is None:
                    raise SelectionEvidenceError(
                        "Immutable ExpectedEvaluationPlan missing; refusing selection persistence"
                    )
                plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
                if plan.plan_id != decision.evaluation_plan_id or plan.plan_digest != decision.plan_digest:
                    raise IntegrityIncidentError(
                        "ExpectedEvaluationPlan identity/digest changed before selection persistence"
                    )

                es_row = conn.execute(
                    "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if es_row is None:
                    raise SelectionEvidenceError(
                        "SyntheticEvidenceSetRecord missing; refusing selection persistence"
                    )
                es = SyntheticEvidenceSetRecord.model_validate_json(es_row["record_json"])
                if (
                    not es.is_closed
                    or es.evidence_set_id != decision.evidence_set_id
                    or es.evidence_set_digest != decision.evidence_set_digest
                    or es.plan_digest != plan.plan_digest
                ):
                    raise IntegrityIncidentError(
                        "SyntheticEvidenceSetRecord changed or unclosed before selection persistence"
                    )

                effective_decision = decision
                if in_tx_verify_fn is not None:
                    recomputed = in_tx_verify_fn(conn, plan, es)
                    if recomputed.selection_outcome == SelectionOutcomeStatus.BLOCKED_INTEGRITY:
                        conflict_reason = (
                            f"Integrity conflict discovered during transactional selection recheck for campaign {cid!r}"
                        )
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=conflict_reason,
                            event_type="SELECTION_TX_RECHECK_INTEGRITY_BLOCK",
                            payload={
                                "plan_id": plan.plan_id,
                                "evidence_set_id": es.evidence_set_id,
                                "incoming_selection_digest": decision.selection_digest,
                            },
                            now=now,
                        )
                        recomputed = None
                    elif recomputed.selection_outcome != decision.selection_outcome or (
                        recomputed.selection_digest != decision.selection_digest
                    ):
                        # Only selection_digest disagrees with stale pre-tx decision
                        stale_error = IntegrityIncidentError(
                            "Selection evidence changed between calculation and persistence transaction"
                        )
                        recomputed = None
                    else:
                        effective_decision = recomputed

                if conflict_reason is None and stale_error is None:
                    existing_same = conn.execute(
                        """
                        SELECT record_json FROM selection_decisions
                        WHERE campaign_id = ? AND evidence_set_id = ? AND handover_digest = ? AND selection_policy_version = ?;
                        """,
                        (
                            cid,
                            effective_decision.evidence_set_id,
                            effective_decision.handover_digest,
                            effective_decision.selection_policy_version,
                        ),
                    ).fetchone()
                    existing_any = conn.execute(
                        "SELECT record_json FROM selection_decisions WHERE campaign_id = ? ORDER BY rowid DESC LIMIT 1;",
                        (cid,),
                    ).fetchone()
                    row = existing_same or existing_any
                    if row is not None:
                        prior = SelectionDecisionRecord.model_validate_json(row["record_json"])
                        frozen_pair = {
                            SelectionOutcomeStatus.CHAMPION_SELECTED,
                            SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN,
                        }
                        same_outcome = (
                            prior.selection_outcome == effective_decision.selection_outcome
                            or (
                                prior.selection_outcome in frozen_pair
                                and effective_decision.selection_outcome in frozen_pair
                            )
                        )
                        if (
                            prior.selection_digest == effective_decision.selection_digest
                            and same_outcome
                            and prior.selected_experiment_id == effective_decision.selected_experiment_id
                            and prior.plan_digest == effective_decision.plan_digest
                            and prior.evidence_set_digest == effective_decision.evidence_set_digest
                        ):
                            return prior, False

                        conflict_reason = (
                            f"Conflicting SelectionDecisionRecord rejected for campaign {cid!r}: "
                            f"existing decision={prior.selection_id} cannot be overwritten"
                        )
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=conflict_reason,
                            event_type="SELECTION_CONFLICT_INTEGRITY_BLOCK",
                            experiment_id=effective_decision.selected_experiment_id,
                            attempt=effective_decision.selected_attempt,
                            payload={
                                "existing_selection_id": prior.selection_id,
                                "existing_selection_digest": prior.selection_digest,
                                "incoming_selection_id": effective_decision.selection_id,
                                "incoming_selection_digest": effective_decision.selection_digest,
                            },
                            now=now,
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO selection_decisions(
                                selection_id, campaign_id, evidence_set_id, handover_digest,
                                selection_policy_version, selection_outcome, selected_experiment_id,
                                selection_digest, record_json, created_at_utc
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                            """,
                            (
                                effective_decision.selection_id,
                                cid,
                                effective_decision.evidence_set_id,
                                effective_decision.handover_digest,
                                effective_decision.selection_policy_version,
                                effective_decision.selection_outcome.value,
                                effective_decision.selected_experiment_id,
                                effective_decision.selection_digest,
                                effective_decision.model_dump_json(),
                                effective_decision.created_at_utc,
                            ),
                        )
                        self.backend.append_event(
                            conn,
                            campaign_id=cid,
                            experiment_id=effective_decision.selected_experiment_id,
                            attempt=effective_decision.selected_attempt,
                            event_type="SELECTION_DECISION_PERSISTED",
                            payload={
                                "selection_id": effective_decision.selection_id,
                                "plan_id": effective_decision.evaluation_plan_id,
                                "outcome": effective_decision.selection_outcome.value,
                                "selected_experiment_id": effective_decision.selected_experiment_id,
                                "selection_digest": effective_decision.selection_digest,
                            },
                            created_at_utc=now,
                        )
                        return effective_decision, True
        except (IntegrityIncidentError, SelectionEvidenceError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                "Failed to persist selection decision or selection-conflict integrity block cleanly; explicit reconciliation required"
            ) from exc

        if stale_error is not None:
            raise stale_error
        if conflict_reason is not None:
            raise IntegrityIncidentError(conflict_reason)
        raise PersistenceError("Unexpected transactional selection outcome")  # pragma: no cover

    def persist_freeze_atomically(
        self,
        *,
        campaign_id: str,
        build_freeze_fn: Callable[[sqlite3.Connection], FrozenChampionRecord],
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> tuple[FrozenChampionRecord, bool]:
        """Atomically revalidate & persist FrozenChampionRecord (returns `(record, created)`)."""

        cid = validate_identifier(campaign_id)
        if _pre_tx_hook is not None:
            _pre_tx_hook()

        now = utc_now_iso()
        conflict_msg: str | None = None
        integrity_msg: str | None = None
        try:
            with self.backend.write_transaction() as conn:
                freeze_candidate = build_freeze_fn(conn)
                if (
                    compute_freeze_intent_digest(freeze_candidate) != freeze_candidate.freeze_intent_digest
                    or compute_freeze_digest(freeze_candidate) != freeze_candidate.freeze_digest
                ):
                    raise ChampionFreezeIntegrityError(
                        "Candidate FrozenChampionRecord failed self-digest validation prior to persistence"
                    )

                existing = conn.execute(
                    "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if existing is not None:
                    try:
                        prior = FrozenChampionRecord.model_validate_json(existing["record_json"])
                        if (
                            compute_freeze_intent_digest(prior) != prior.freeze_intent_digest
                            or compute_freeze_digest(prior) != prior.freeze_digest
                        ):
                            raise ChampionFreezeIntegrityError(
                                "Persisted FrozenChampionRecord checksum corrupted; cannot accept replay"
                            )
                    except ChampionFreezeIntegrityError as exc:
                        integrity_msg = str(exc)
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=integrity_msg,
                            event_type="CORRUPTED_FREEZE_RECORD_DETECTED",
                            payload={"error": integrity_msg},
                            now=now,
                        )
                    except Exception as exc:
                        integrity_msg = f"Persisted FrozenChampionRecord JSON corrupted: {type(exc).__name__}"
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=integrity_msg,
                            event_type="CORRUPTED_FREEZE_RECORD_DETECTED",
                            payload={"error_type": type(exc).__name__},
                            now=now,
                        )
                    else:
                        prior_intent = ImmutableFreezeIntent.from_frozen_record(prior)
                        cand_intent = ImmutableFreezeIntent.from_frozen_record(freeze_candidate)
                        if (
                            prior_intent == cand_intent
                            and prior.freeze_intent_digest == freeze_candidate.freeze_intent_digest
                            and prior.freeze_id == freeze_candidate.freeze_id
                        ):
                            return prior, False
                        conflict_msg = (
                            f"Conflicting freeze rejected for campaign {cid!r}: "
                            f"existing immutable freeze={prior.freeze_id} ({prior.selected_experiment_id}) cannot be overwritten"
                        )
                        self.backend.append_event(
                            conn,
                            campaign_id=cid,
                            experiment_id=freeze_candidate.selected_experiment_id,
                            attempt=freeze_candidate.selected_attempt,
                            event_type="CONFLICTING_FREEZE_ATTEMPTED",
                            payload={
                                "existing_freeze_id": prior.freeze_id,
                                "existing_freeze_intent_digest": prior.freeze_intent_digest,
                                "attempted_freeze_intent_digest": freeze_candidate.freeze_intent_digest,
                                "existing_experiment_id": prior.selected_experiment_id,
                                "attempted_experiment_id": freeze_candidate.selected_experiment_id,
                                "attempted_selection_id": freeze_candidate.selection_id,
                            },
                            created_at_utc=now,
                        )
                else:
                    conn.execute(
                        """
                        INSERT INTO frozen_champions(
                            freeze_id, campaign_id, selection_id, selected_experiment_id,
                            selected_attempt, artifact_id, artifact_sha256, provenance_sha256,
                            handover_digest, freeze_digest, frozen_at_utc, record_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            freeze_candidate.freeze_id,
                            freeze_candidate.campaign_id,
                            freeze_candidate.selection_id,
                            freeze_candidate.selected_experiment_id,
                            freeze_candidate.selected_attempt,
                            freeze_candidate.selected_artifact_id,
                            freeze_candidate.artifact_sha256,
                            freeze_candidate.provenance_sha256,
                            freeze_candidate.handover_digest,
                            freeze_candidate.freeze_digest,
                            freeze_candidate.frozen_at_utc,
                            freeze_candidate.model_dump_json(),
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=freeze_candidate.selected_experiment_id,
                        attempt=freeze_candidate.selected_attempt,
                        event_type="SYNTHETIC_CHAMPION_FROZEN",
                        payload={
                            "freeze_id": freeze_candidate.freeze_id,
                            "selection_id": freeze_candidate.selection_id,
                            "plan_id": freeze_candidate.evaluation_plan_id,
                            "freeze_intent_digest": freeze_candidate.freeze_intent_digest,
                            "freeze_digest": freeze_candidate.freeze_digest,
                        },
                        created_at_utc=now,
                    )
                    return freeze_candidate, True
        except (ChampionFreezeConflictError, ChampionFreezeIntegrityError, IntegrityIncidentError, SelectionEvidenceError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError("Failed to persist FrozenChampionRecord cleanly") from exc

        if integrity_msg is not None:
            raise ChampionFreezeIntegrityError(integrity_msg)
        if conflict_msg is not None:
            raise ChampionFreezeConflictError(conflict_msg)
        raise PersistenceError("Unexpected transactional freeze state")  # pragma: no cover
