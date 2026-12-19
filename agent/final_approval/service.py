"""Agent-facing Phase 11 FinalApprovalService (cannot issue authorizations or read private metrics)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, NoReturn

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import (
    FinalAuthorizationError,
    FinalEvaluationError,
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
    FinalReservationError,
    IntegrityIncidentError,
    ReconciliationRequiredError,
)
from agent.final_approval.interfaces import SyntheticFinalEvaluatorPort
from agent.final_approval.legacy_v1 import LegacyMockFinalAuthorization, LegacyMockFinalOperationRecord
from agent.final_approval.lifecycle import derive_final_approval_lifecycle_state
from agent.final_approval.models import (
    AllowanceStatus,
    ApprovalUsabilityStatus,
    DEFAULT_EXECUTION_LEASE_TTL_SECONDS,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalAuthorizationState,
    FinalEvaluationExecutionStatus,
    FinalExecutionClaimState,
    MockApprovalUsabilityAssessment,
    MockApprovedReference,
    MockFinalApprovalDecision,
    MockFinalEvaluationReservation,
    MockFinalOperationRecord,
    MockFinalRecoveryReport,
    MockFinalStatusSummary,
    MockPublicFinalEvaluationResult,
)
from agent.final_approval.recovery import (
    assess_final_approval_recovery,
    reconcile_final_approval_operation,
)
from agent.final_approval.repository import FinalApprovalRepository
from agent.final_approval.reservation import (
    build_final_evaluation_request,
    build_final_evaluation_reservation,
)
from agent.final_approval.verification import (
    verify_authoritative_execution_claim_binding,
    verify_authorization_integrity,
    verify_decision_integrity,
    verify_public_result_integrity,
)
from agent.registry import CampaignRegistry
from agent.selection.models import FrozenChampionRecord
from agent.selection.verification import verify_freeze_integrity
from shared.validators import validate_identifier


class _InjectedCrashError(RuntimeError):
    """Deterministic test hook exception simulating process crash after DB commit."""


class FinalApprovalService:
    """Agent-facing coordinator for Phase 11 reservation, public result retrieval & terminal state.

    Capability separation invariants:
    - Exposes NO `issue_authorization` or `revoke_authorization` method.
    - Exposes NO private evaluation metrics or raw private evaluation records.
    - Fails closed in `production` execution mode without mock fallback.
    """

    def __init__(
        self,
        *,
        config: AgentConfig,
        campaign_registry: CampaignRegistry,
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = AgentConfig.model_validate(config.model_dump())
        self.campaign_registry = campaign_registry
        self.repository = FinalApprovalRepository(campaign_registry)

    def reject_self_authorization(self, *_args: Any, **_kwargs: Any) -> NoReturn:
        """Explicitly block any Agent attempt to grant itself final evaluation authorization."""

        raise FinalAuthorizationError(
            "Agent cannot grant itself synthetic final evaluation authorization; "
            "independent MockIndependentOperator action is required"
        )

    def verify_frozen_campaign(self, campaign_id: str) -> FrozenChampionRecord:
        cid = validate_identifier(campaign_id)
        with self.campaign_registry.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        if row is None:
            raise FinalAuthorizationError(
                f"Campaign {cid!r} has no immutable FrozenChampionRecord"
            )
        freeze = FrozenChampionRecord.model_validate_json(row["record_json"])
        return verify_freeze_integrity(freeze, campaign_registry=self.campaign_registry)

    def reserve_final_evaluation(
        self,
        campaign_id: str,
        *,
        authorization_id: str | None = None,
        evaluation_op_id: str | None = None,
    ) -> tuple[MockFinalOperationRecord, bool]:
        """Atomically verify persisted operator authorization & reserve one-time holdout allowance."""

        ensure_execution_mode_supported(self.config)
        cid = validate_identifier(campaign_id)

        target_auth_id = authorization_id
        if target_auth_id is None:
            active_auth = self.repository.get_active_authorization(cid)
            if active_auth is None:
                raise FinalAuthorizationError(
                    f"Campaign {cid!r} has no active independent final authorization"
                )
            target_auth_id = active_auth.authorization_id

        def _build_pair(
            freeze: FrozenChampionRecord,
            auth,
        ):
            verified_auth = verify_authorization_integrity(auth, freeze=freeze)
            req = build_final_evaluation_request(verified_auth)
            res = build_final_evaluation_reservation(req, evaluation_op_id=evaluation_op_id)
            return req, res

        return self.repository.reserve_evaluation_atomically(
            campaign_id=cid,
            authorization_id=target_auth_id,
            build_pair_fn=_build_pair,
        )

    def execute_reserved_evaluation(
        self,
        campaign_id: str,
        *,
        evaluator: SyntheticFinalEvaluatorPort,
        authorization_id: str | None = None,
        evaluation_op_id: str | None = None,
        lease_ttl_seconds: int = DEFAULT_EXECUTION_LEASE_TTL_SECONDS,
        _crash_after_running: bool = False,
        _crash_after_private: bool = False,
        _crash_after_public: bool = False,
    ) -> tuple[
        MockPublicFinalEvaluationResult,
        MockApprovedReference | None,
        MockFinalApprovalDecision,
        bool,
    ]:
        """Reserve (or idempotently replay) and run isolated mock evaluator outside SQLite transaction."""

        ensure_execution_mode_supported(self.config)
        cid = validate_identifier(campaign_id)

        camp = self.campaign_registry.get_campaign(cid)
        if camp.blocked_integrity:
            raise IntegrityIncidentError(
                f"Campaign {cid!r} is integrity-blocked: {camp.integrity_block_reason}"
            )

        op = self.repository.get_operation(cid)
        if op is None:
            op, _ = self.reserve_final_evaluation(
                cid,
                authorization_id=authorization_id,
                evaluation_op_id=evaluation_op_id,
            )
        else:
            # Verify caller's replay identity agrees with existing operation
            if authorization_id is not None and authorization_id != op.authorization_id:
                raise FinalReservationError(
                    f"Conflicting authorization_id {authorization_id!r} for existing operation {op.evaluation_op_id!r}"
                )
            if evaluation_op_id is not None and evaluation_op_id != op.evaluation_op_id:
                raise FinalReservationError(
                    f"Conflicting evaluation_op_id {evaluation_op_id!r}; existing op={op.evaluation_op_id!r}"
                )

        existing_priv = self.repository.get_private_result(cid)
        existing_pub = self.repository.get_public_result(cid)
        existing_dec = self.repository.get_terminal_decision(cid)

        # Idempotent replay if already completed/projected/decided (ZERO extra evaluator calls)
        if existing_pub is not None and existing_dec is not None:
            verify_decision_integrity(existing_dec)
            if existing_priv is not None:
                verify_public_result_integrity(existing_pub, private_result=existing_priv)
            if (
                existing_dec.campaign_id != cid
                or existing_pub.campaign_id != cid
                or existing_dec.evaluation_op_id != existing_pub.evaluation_op_id
                or existing_dec.public_result_id != existing_pub.public_result_id
                or existing_dec.public_result_digest != existing_pub.public_result_digest
            ):
                raise FinalProjectionError("Cached terminal decision disagrees with public result")
            if isinstance(op, LegacyMockFinalOperationRecord):
                # Historical V1 (1.5.0) record: never fabricate a claim; PASS still fails closed via get_approved_reference
                existing_app = self.repository.get_approved_reference(cid)
                return existing_pub, existing_app, existing_dec, False
            assert isinstance(op, MockFinalOperationRecord)
            if existing_priv is None:
                raise FinalProjectionError(
                    f"Cached terminal replay for operation {op.evaluation_op_id!r} requires persisted private evidence"
                )
            if existing_pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED:
                existing_app = self.repository.get_approved_reference(cid)
                return existing_pub, existing_app, existing_dec, False
            replay_auth = self.repository.get_authorization_by_id(op.authorization_id)
            if replay_auth is None or isinstance(replay_auth, LegacyMockFinalAuthorization):
                raise FinalAuthorizationError(
                    f"Authoritative 1.6.0 authorization missing for cached replay of {op.evaluation_op_id!r}"
                )
            if existing_pub.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
                verify_authoritative_execution_claim_binding(
                    claim=op.execution_claim,
                    operation=op,
                    allowed_claim_states=(FinalExecutionClaimState.COMPLETED,),
                    require_claim=True,
                    require_inactivity_confirmed=False,
                    authorization=replay_auth,
                    private_result=existing_priv,
                    public_result=existing_pub,
                    decision=existing_dec,
                )
            elif existing_pub.execution_status == FinalEvaluationExecutionStatus.FAILED:
                verify_authoritative_execution_claim_binding(
                    claim=op.execution_claim,
                    operation=op,
                    allowed_claim_states=(
                        FinalExecutionClaimState.COMPLETED,
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op.invocation_count == 1),
                    authorization=replay_auth,
                    private_result=existing_priv,
                    public_result=existing_pub,
                    decision=existing_dec,
                )
            else:
                verify_authoritative_execution_claim_binding(
                    claim=op.execution_claim,
                    operation=op,
                    allowed_claim_states=(
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op.invocation_count == 1),
                    authorization=replay_auth,
                    private_result=existing_priv,
                    public_result=existing_pub,
                    decision=existing_dec,
                )
            existing_app = self.repository.get_approved_reference(cid)
            return existing_pub, existing_app, existing_dec, False

        if isinstance(op, LegacyMockFinalOperationRecord):
            if op.execution_status == FinalEvaluationExecutionStatus.RUNNING:
                raise FinalExecutionOwnershipError(
                    f"Legacy 1.5.0 operation {op.evaluation_op_id!r} is RUNNING without durable execution claim evidence; failing closed"
                )
            raise FinalHoldoutRegistryError(
                f"Legacy 1.5.0 operation {op.evaluation_op_id!r} lacks authoritative 1.6.0 holdout lineage; execution denied"
            )

        # Incomplete crash recovery windows requiring explicit reconciliation or clean projection
        if op.execution_status == FinalEvaluationExecutionStatus.RUNNING and existing_priv is None:
            raise ReconciliationRequiredError(
                f"Operation {op.evaluation_op_id!r} is unresolved in RUNNING state; explicit reconciliation required"
            )
        if existing_priv is not None:
            raise ReconciliationRequiredError(
                f"Private result {existing_priv.private_result_id!r} already exists; use explicit reconciliation to complete projection without reevaluation"
            )

        # Transition RESERVED -> RUNNING atomically BEFORE calling external evaluator port
        running_op = self.repository.claim_evaluation_running_atomically(
            campaign_id=cid,
            evaluation_op_id=op.evaluation_op_id,
            lease_ttl_seconds=lease_ttl_seconds,
        )
        assert running_op.execution_claim is not None
        if _crash_after_running:
            raise _InjectedCrashError("Simulated crash immediately after RUNNING commit")

        # Execute isolated mock evaluator WITHOUT holding any SQLite write lock
        priv_result = evaluator.evaluate_reserved(
            request=running_op.request,
            reservation=running_op.reservation,
        )
        self.repository.persist_private_result_atomically(
            private_result=priv_result,
            owner_token=running_op.execution_claim.owner_token,
            fencing_token=running_op.execution_claim.fencing_token,
        )
        if _crash_after_private:
            raise _InjectedCrashError("Simulated crash immediately after private result commit")

        pub_result, _ = self.repository.persist_public_projection_atomically(campaign_id=cid)
        if _crash_after_public:
            raise _InjectedCrashError("Simulated crash immediately after public projection commit")

        decision, approved_ref, _ = self.repository.persist_terminal_decision_atomically(
            campaign_id=cid
        )
        return pub_result, approved_ref, decision, True

    def assess_recovery(self, campaign_id: str) -> MockFinalRecoveryReport:
        return assess_final_approval_recovery(self.repository, campaign_id)

    def reconcile(
        self,
        campaign_id: str,
        *,
        now_utc: datetime | None = None,
    ) -> MockFinalRecoveryReport:
        ensure_execution_mode_supported(self.config)
        return reconcile_final_approval_operation(
            self.repository,
            campaign_id,
            now_utc=now_utc,
        )

    def get_public_result(self, campaign_id: str) -> MockPublicFinalEvaluationResult | None:
        return self.repository.get_public_result(campaign_id)

    def assess_approved_reference_usability(
        self,
        campaign_id: str,
    ) -> MockApprovalUsabilityAssessment:
        """Read-only operational approval usability check distinguishing history from usability."""

        return self.repository.assess_approved_reference_usability(campaign_id)

    def get_approved_reference(self, campaign_id: str) -> MockApprovedReference | None:
        return self.repository.get_approved_reference(campaign_id)

    def get_terminal_decision(self, campaign_id: str) -> MockFinalApprovalDecision | None:
        return self.repository.get_terminal_decision(campaign_id)

    def inspect_status(self, campaign_id: str) -> MockFinalStatusSummary:
        """Read-only Phase 11 summary (strictly free of private metrics; never presents invalidated approval as usable)."""

        cid = validate_identifier(campaign_id)
        usability = self.repository.assess_approved_reference_usability(cid)
        camp = self.campaign_registry.get_campaign(cid)
        tampered_read = False
        try:
            auth = self.repository.get_active_authorization(cid)
        except (FinalAuthorizationError, FinalExecutionOwnershipError, FinalProjectionError):
            auth = None
            tampered_read = True
        try:
            op = self.repository.get_operation(cid)
        except (FinalAuthorizationError, FinalExecutionOwnershipError, FinalProjectionError):
            op = None
            tampered_read = True
        pub = self.repository.get_public_result(cid)
        dec = self.repository.get_terminal_decision(cid)

        freeze_id: str | None = None
        with self.campaign_registry.backend.read_connection() as conn:
            frow = conn.execute(
                "SELECT freeze_id FROM frozen_champions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if frow is not None:
                freeze_id = frow["freeze_id"]

        allow_status: AllowanceStatus | None = None
        if auth is not None:
            allow_rec = self.repository.get_allowance(auth.canonical_holdout_id or auth.synthetic_holdout_id)
            if allow_rec is not None:
                allow_status = allow_rec.allowance_status
        elif op is not None:
            allow_rec = self.repository.get_allowance(op.allowance_key)
            if allow_rec is not None:
                allow_status = allow_rec.allowance_status
        elif pub is not None:
            allow_rec = self.repository.get_allowance(pub.synthetic_holdout_id)
            if allow_rec is not None:
                allow_status = allow_rec.allowance_status

        invalidated = camp.blocked_integrity or tampered_read or (
            usability.historical_approval_present and not usability.currently_usable
        )
        usable_app = usability.approved_reference if usability.currently_usable else None
        state = derive_final_approval_lifecycle_state(
            authorization=auth,
            operation=op,
            public_result=pub,
            decision=dec,
            approved_reference=usable_app,
            blocked_integrity=invalidated,
        )
        return MockFinalStatusSummary(
            campaign_id=cid,
            lifecycle_state=state,
            blocked_integrity=bool(camp.blocked_integrity or invalidated),
            freeze_id=freeze_id,
            authorization_id=auth.authorization_id if auth else None,
            authorization_state=auth.authorization_state if auth else None,
            allowance_status=allow_status,
            evaluation_op_id=op.evaluation_op_id if op else None,
            execution_status=op.execution_status if op else None,
            terminal_outcome=None if invalidated else (pub.terminal_outcome if pub else None),
            historical_terminal_outcome=pub.terminal_outcome if pub else None,
            public_result_id=pub.public_result_id if pub else None,
            approval_id=usable_app.approval_id if usable_app else None,
            historical_approval_id=usability.historical_approval_id,
            current_approval_usable=usability.currently_usable,
            approval_usability_status=usability.usability_status,
            optimization_reopened=False,
        )

    def export_permitted_terminal_evidence(self, campaign_id: str) -> dict[str, Any]:
        """Export Agent-safe public Phase 11 terminal evidence JSON dict (never private metrics)."""

        usability = self.assess_approved_reference_usability(campaign_id)
        status = self.inspect_status(campaign_id)
        pub = self.get_public_result(campaign_id)
        dec = self.get_terminal_decision(campaign_id)
        usable_app = usability.approved_reference if usability.currently_usable else None
        return {
            "execution_mode": "mock",
            "synthetic": True,
            "production_approved": False,
            "clinical_approved": False,
            "final_evaluation_authorized": False,
            "final_evaluation_performed": False,
            "current_approval_usable": usability.currently_usable,
            "approval_usability_status": usability.usability_status.value,
            "approval_denial_reason": usability.denial_reason,
            "historical_terminal_outcome": (
                status.historical_terminal_outcome.value if status.historical_terminal_outcome else None
            ),
            "historical_approval_id": usability.historical_approval_id,
            "status": status.model_dump(mode="json"),
            "public_result": pub.model_dump(mode="json") if pub is not None else None,
            "terminal_decision": dec.model_dump(mode="json") if dec is not None else None,
            "approved_reference": usable_app.model_dump(mode="json") if usable_app is not None else None,
        }
