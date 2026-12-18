"""Transactional idempotent Phase 8 operational feedback processor."""

from __future__ import annotations

from collections.abc import Callable
import sqlite3
import uuid

from agent.errors import PersistenceError
from agent.feedback.classifier import (
    classify_feedback_input,
    compute_feedback_evidence_digest,
)
from agent.feedback.models import (
    FEEDBACK_POLICY_VERSION,
    FeedbackCategory,
    FeedbackDecision,
    FeedbackInput,
    OrchestrationAction,
)
from agent.feedback.policy import evaluate_feedback_policy
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import (
    BudgetPolicy,
    ExperimentCategory,
    LogicalExperimentState,
    UNRESOLVED_ATTEMPT_STATES,
)


class FeedbackProcessor:
    """Pure policy + persistent decision processor for Phase 8 operational feedback.

    Never directly invokes TrainerPort or MockJudgePort and never routes empirical
    validation or restricted evaluation metrics into Optuna optimization.
    """

    def __init__(
        self,
        campaign_registry: CampaignRegistry,
        *,
        trial_registry: OptunaTrialRegistry | None = None,
        policy: BudgetPolicy | None = None,
    ) -> None:
        self.campaign_registry = campaign_registry
        self.trial_registry = trial_registry or OptunaTrialRegistry(campaign_registry)
        self.policy = policy or BudgetPolicy()

    def list_decisions(self, campaign_id: str) -> tuple[FeedbackDecision, ...]:
        """Return ordered persisted FeedbackDecision records for a campaign."""

        with self.campaign_registry.backend.read_connection() as conn:
            rows = conn.execute(
                "SELECT decision_json FROM feedback_decisions WHERE campaign_id = ? ORDER BY rowid ASC;",
                (campaign_id,),
            ).fetchall()
        return tuple(FeedbackDecision.model_validate_json(row["decision_json"]) for row in rows)

    def get_decision(self, campaign_id: str, evidence_key: str) -> FeedbackDecision | None:
        """Fetch an existing persisted decision by `(campaign_id, evidence_key)` if present."""

        with self.campaign_registry.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT decision_json FROM feedback_decisions WHERE campaign_id = ? AND evidence_key = ?;",
                (campaign_id, evidence_key),
            ).fetchone()
        if row is None:
            return None
        return FeedbackDecision.model_validate_json(row["decision_json"])

    def _build_conflict_decision(
        self,
        validated: FeedbackInput,
        *,
        digest: str,
        now: str,
    ) -> FeedbackDecision:
        return FeedbackDecision(
            decision_id=f"fb-conflict-{uuid.uuid4().hex[:16]}",
            campaign_id=validated.campaign_id,
            evidence_key=validated.evidence_key,
            evidence_digest=digest,
            feedback_category=FeedbackCategory.INTEGRITY_INCIDENT,
            action=OrchestrationAction.BLOCK_INTEGRITY_FAILURE,
            reason_code="CONFLICTING_EVIDENCE_DIGEST_FOR_KEY",
            policy_version=FEEDBACK_POLICY_VERSION,
            experiment_id=validated.experiment_id,
            attempt=validated.attempt,
            optuna_trial_number=validated.optuna_trial_number,
            operator_intervention_required=True,
            scientific_proposal_permitted=False,
            retry_permitted=False,
            replayed=False,
            message="Conflicting evidence digest submitted under an already processed evidence_key; integrity blocked.",
            created_at_utc=now,
        )

    def _record_conflict_block_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        validated: FeedbackInput,
        expected_digest: str,
        received_digest: str,
        now: str,
        detection_path: str,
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
            (
                f"Conflicting feedback digest for evidence_key={validated.evidence_key}",
                now,
                validated.campaign_id,
            ),
        )
        self.campaign_registry.backend.append_event(
            conn,
            campaign_id=validated.campaign_id,
            experiment_id=validated.experiment_id,
            attempt=validated.attempt,
            event_type="FEEDBACK_CONFLICT_INTEGRITY_BLOCK",
            payload={
                "evidence_key": validated.evidence_key,
                "expected_digest": expected_digest,
                "received_digest": received_digest,
                "detection_path": detection_path,
            },
            created_at_utc=now,
        )

    def process(
        self,
        feedback_input: FeedbackInput,
        *,
        _pre_tx_hook: Callable[[], None] | None = None,
    ) -> FeedbackDecision:
        """Classify, apply 10-level precedence policy, deduplicate idempotently, and persist decision."""

        validated = FeedbackInput.model_validate(feedback_input)
        cid = validated.campaign_id
        digest = compute_feedback_evidence_digest(validated)
        now = utc_now_iso()

        # Check existing idempotency entry before mutating state
        with self.campaign_registry.backend.read_connection() as conn:
            existing_row = conn.execute(
                "SELECT * FROM feedback_decisions WHERE campaign_id = ? AND evidence_key = ?;",
                (cid, validated.evidence_key),
            ).fetchone()

        if existing_row is not None:
            if existing_row["evidence_digest"] == digest:
                prior = FeedbackDecision.model_validate_json(existing_row["decision_json"])
                return prior.model_copy(
                    update={
                        "action": OrchestrationAction.NO_ACTION_ALREADY_PROCESSED,
                        "replayed": True,
                        "reason_code": "ALREADY_PROCESSED_IDEMPOTENT",
                        "message": "Identical evidence_key already processed; returning idempotent NO_ACTION_ALREADY_PROCESSED.",
                    }
                )
            # Conflicting evidence digest under same key -> fail closed & block campaign integrity
            conflict_decision = self._build_conflict_decision(validated, digest=digest, now=now)
            try:
                with self.campaign_registry.backend.write_transaction() as conn:
                    self._record_conflict_block_in_tx(
                        conn,
                        validated=validated,
                        expected_digest=existing_row["evidence_digest"],
                        received_digest=digest,
                        now=now,
                        detection_path="initial_lookup",
                    )
            except (PersistenceError, sqlite3.Error) as exc:
                raise PersistenceError(
                    "Failed to persist integrity block after conflicting feedback on initial lookup; "
                    "persistence state uncertain pending operator inspection."
                ) from exc
            return conflict_decision

        # Load durable campaign state & bindings
        camp = self.campaign_registry.get_campaign(cid)
        snapshot = self.campaign_registry.get_budget_snapshot(cid)
        attempts = self.campaign_registry.list_execution_attempts(cid)
        experiments = self.campaign_registry.list_logical_experiments(cid)
        bindings = self.trial_registry.list_trial_bindings(cid)

        unresolved = any(a.attempt_state in UNRESOLVED_ATTEMPT_STATES for a in attempts)
        has_pending_tell = any(b.lifecycle_state == TrialLifecycleState.TELL_PENDING for b in bindings)
        baseline_exp = next(
            (e for e in experiments if e.category == ExperimentCategory.BASELINE),
            None,
        )
        baseline_terminally_failed = (
            baseline_exp is not None
            and baseline_exp.logical_state == LogicalExperimentState.FAILED
            and snapshot.baseline_remaining == 0
        )

        # Match specific prior attempt record if available
        attempt_record = None
        if validated.reservation_id is not None:
            attempt_record = next(
                (a for a in attempts if a.reservation_id == validated.reservation_id),
                None,
            )

        classification = classify_feedback_input(
            validated,
            attempt_record=attempt_record,
            has_pending_tell=has_pending_tell,
            has_unresolved_attempts=unresolved,
            campaign_blocked_integrity=camp.blocked_integrity,
        )

        # Re-match attempt_record using resolved experiment_id/attempt if reservation_id omitted
        if (
            attempt_record is None
            and classification.effective_experiment_id is not None
            and classification.effective_attempt is not None
        ):
            attempt_record = next(
                (
                    a
                    for a in attempts
                    if a.experiment_id == classification.effective_experiment_id
                    and a.attempt == classification.effective_attempt
                ),
                None,
            )
            if attempt_record is not None:
                classification = classify_feedback_input(
                    validated,
                    attempt_record=attempt_record,
                    has_pending_tell=has_pending_tell,
                    has_unresolved_attempts=unresolved,
                    campaign_blocked_integrity=camp.blocked_integrity,
                )

        resolution = evaluate_feedback_policy(
            classification,
            campaign=camp,
            snapshot=snapshot,
            policy=self.policy,
            baseline_terminally_failed=baseline_terminally_failed,
            timing_expired=validated.clock_expired,
        )

        decision = FeedbackDecision(
            decision_id=f"fb-{uuid.uuid4().hex[:16]}",
            campaign_id=cid,
            evidence_key=validated.evidence_key,
            evidence_digest=digest,
            feedback_category=resolution.category,
            action=resolution.action,
            reason_code=resolution.reason_code,
            policy_version=FEEDBACK_POLICY_VERSION,
            experiment_id=classification.effective_experiment_id,
            attempt=classification.effective_attempt,
            optuna_trial_number=classification.effective_trial_number,
            operator_intervention_required=resolution.operator_intervention_required,
            scientific_proposal_permitted=resolution.scientific_proposal_permitted,
            retry_permitted=resolution.retry_permitted,
            replayed=False,
            message=resolution.message,
            created_at_utc=now,
        )

        if _pre_tx_hook is not None:
            _pre_tx_hook()

        try:
            with self.campaign_registry.backend.write_transaction() as conn:
                row_again = conn.execute(
                    "SELECT evidence_digest, decision_json FROM feedback_decisions WHERE campaign_id = ? AND evidence_key = ?;",
                    (cid, validated.evidence_key),
                ).fetchone()
                if row_again is not None:
                    if row_again["evidence_digest"] == digest:
                        prior = FeedbackDecision.model_validate_json(row_again["decision_json"])
                        return prior.model_copy(
                            update={
                                "action": OrchestrationAction.NO_ACTION_ALREADY_PROCESSED,
                                "replayed": True,
                                "reason_code": "ALREADY_PROCESSED_IDEMPOTENT",
                                "message": "Identical evidence_key already processed; returning idempotent NO_ACTION_ALREADY_PROCESSED.",
                            }
                        )
                    self._record_conflict_block_in_tx(
                        conn,
                        validated=validated,
                        expected_digest=row_again["evidence_digest"],
                        received_digest=digest,
                        now=now,
                        detection_path="transactional_recheck",
                    )
                    return self._build_conflict_decision(validated, digest=digest, now=now)

                conn.execute(
                    """
                    INSERT INTO feedback_decisions(
                        decision_id, campaign_id, evidence_key, evidence_digest,
                        feedback_category, action, reason_code, policy_version,
                        experiment_id, attempt, optuna_trial_number,
                        operator_intervention_required, scientific_proposal_permitted,
                        retry_permitted, decision_json, created_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        decision.decision_id,
                        decision.campaign_id,
                        decision.evidence_key,
                        decision.evidence_digest,
                        decision.feedback_category.value,
                        decision.action.value,
                        decision.reason_code,
                        decision.policy_version,
                        decision.experiment_id,
                        decision.attempt,
                        decision.optuna_trial_number,
                        1 if decision.operator_intervention_required else 0,
                        1 if decision.scientific_proposal_permitted else 0,
                        1 if decision.retry_permitted else 0,
                        decision.model_dump_json(),
                        decision.created_at_utc,
                    ),
                )
                self.campaign_registry.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=decision.experiment_id,
                    attempt=decision.attempt,
                    event_type="FEEDBACK_PROCESSED",
                    payload={
                        "decision_id": decision.decision_id,
                        "evidence_key": decision.evidence_key,
                        "category": decision.feedback_category.value,
                        "action": decision.action.value,
                        "reason_code": decision.reason_code,
                    },
                    created_at_utc=now,
                )
                if decision.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE:
                    conn.execute(
                        """
                        UPDATE campaigns
                        SET blocked_integrity = 1,
                            integrity_block_reason = ?,
                            orchestration_state = 'BLOCKED_INTEGRITY',
                            updated_at_utc = ?
                        WHERE campaign_id = ?;
                        """,
                        (decision.message[:300], now, cid),
                    )
                    self.campaign_registry.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=decision.experiment_id,
                        attempt=decision.attempt,
                        event_type="INTEGRITY_INCIDENT_DETECTED",
                        payload={
                            "reason_code": decision.reason_code,
                            "decision_id": decision.decision_id,
                        },
                        created_at_utc=now,
                    )
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                "Failed to persist feedback decision or conflict integrity block; "
                "persistence state uncertain pending operator inspection."
            ) from exc

        return decision
