"""Transactional SQLite repository for Phase 11 final approval persistence (schema v1.5.0)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
import hmac
import sqlite3
from typing import Callable
import uuid

from agent.config import AgentConfig
from agent.errors import (
    ClockAnomalyError,
    FinalAuthorizationError,
    FinalEvaluationError,
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
    FinalReservationError,
    IntegrityIncidentError,
    PersistenceError,
)
from agent.final_approval.authorization import verify_authorization_preconditions_in_tx
from agent.final_approval.holdout_registry import (
    register_holdout_alias_in_tx,
    register_synthetic_holdout_in_tx,
    resolve_trusted_holdout_in_tx,
)
from agent.final_approval.legacy_v1 import (
    LEGACY_V1_ORIGIN_TAG,
    LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG,
    LegacyMockApprovedReference,
    LegacyMockFinalAuthorization,
    LegacyMockFinalOperationRecord,
    classify_legacy_v1_record_origin,
    verify_legacy_v1_approved_reference_integrity,
    verify_legacy_v1_authorization_integrity,
    verify_legacy_v1_operation_integrity,
)
from agent.final_approval.lifecycle import (
    outcome_to_lifecycle_state,
    validate_final_lifecycle_transition,
)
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
    MockFinalAuthorization,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    MockFinalExecutionClaim,
    MockFinalOperationRecord,
    MockHoldoutAllowanceRecord,
    MockPrivateFinalEvaluationRecord,
    MockPublicFinalEvaluationResult,
    SyntheticHoldoutSpec,
    compute_execution_claim_digest,
    compute_execution_claim_intent_digest,
)
from agent.final_approval.projection import (
    build_final_approval_decision,
    build_mock_approved_reference,
    project_public_result,
)
from agent.final_approval.verification import (
    verify_approved_reference_integrity,
    verify_authoritative_execution_claim_binding,
    verify_authorization_integrity,
    verify_decision_integrity,
    verify_evaluation_request_integrity,
    verify_execution_claim_integrity,
    verify_operational_approval_lineage,
    verify_private_result_integrity,
    verify_public_result_integrity,
    verify_reservation_integrity,
)
from agent.orchestration.models import DevelopmentHandoverPackage
from agent.registry import CampaignRegistry, utc_now_iso
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FrozenChampionRecord,
    SelectionDecisionRecord,
    canonical_json_sha256,
)
from agent.selection.verification import verify_freeze_integrity
from agent.orchestration.models import OptimizationClosureRecord
from shared.validators import validate_identifier, validate_strict_int


class FinalApprovalRepository:
    """Durable SQLite persistence for synthetic Phase 11 authorization, allowance & results."""

    def __init__(self, campaign_registry: CampaignRegistry) -> None:
        self.campaign_registry = campaign_registry
        self.backend = campaign_registry.backend

    def _record_integrity_block_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        reason: str,
        event_type: str,
        payload: dict[str, object],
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
            experiment_id=None,
            attempt=None,
            event_type=event_type,
            payload=payload,
            created_at_utc=now,
        )

    @staticmethod
    def _parse_utc(ts: str, *, label: str) -> datetime:
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError as exc:
            raise PersistenceError(f"Invalid UTC timestamp for {label}: {ts!r}") from exc
        if dt.tzinfo is None:
            raise PersistenceError(f"Naive timestamp rejected for {label}")
        return dt.astimezone(timezone.utc)

    def _check_and_advance_clock_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        now_dt: datetime,
        min_monotonic_ts: tuple[tuple[str, str], ...] = (),
    ) -> tuple[str, str | None]:
        """Enforce monotonic UTC progress and record integrity block before caller raises ClockAnomalyError."""

        now_iso = now_dt.isoformat()
        crow = conn.execute(
            "SELECT last_observed_utc FROM campaigns WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        anchors: list[tuple[str, str]] = list(min_monotonic_ts)
        if crow is not None and crow["last_observed_utc"] is not None:
            anchors.append(("campaigns.last_observed_utc", crow["last_observed_utc"]))

        for label, anchor_iso in anchors:
            anchor_dt = self._parse_utc(anchor_iso, label=label)
            if now_dt < (anchor_dt - timedelta(seconds=5)):
                reason = f"Suspicious backwards clock anomaly detected against {label}"
                self._record_integrity_block_in_tx(
                    conn,
                    campaign_id=campaign_id,
                    reason=reason,
                    event_type="FINAL_APPROVAL_CLOCK_ANOMALY",
                    payload={"anchor": label, "observed_utc": now_iso, "anchor_utc": anchor_iso},
                    now=now_iso,
                )
                return now_iso, reason

        if crow is not None:
            latest_iso = now_iso
            if crow["last_observed_utc"] is not None:
                prev_dt = self._parse_utc(crow["last_observed_utc"], label="campaigns.last_observed_utc")
                if prev_dt > now_dt:
                    latest_iso = prev_dt.isoformat()
            conn.execute(
                "UPDATE campaigns SET last_observed_utc = ?, updated_at_utc = ? WHERE campaign_id = ?;",
                (latest_iso, now_iso, campaign_id),
            )
        return now_iso, None

    def _verify_authoritative_chain_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        freeze_id: str | None = None,
        freeze_digest: str | None = None,
        authorization_id: str | None = None,
        allow_integrity_blocked: bool = False,
    ) -> tuple[
        dict[str, object],
        FrozenChampionRecord,
        ExpectedEvaluationPlan,
        SelectionDecisionRecord,
        MockFinalAuthorization,
        bool,
    ]:
        """Verify campaign, closure, plan, selection, freeze, and authorization inside BEGIN IMMEDIATE."""

        camp_row = conn.execute(
            "SELECT * FROM campaigns WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if camp_row is None:
            raise FinalProjectionError(f"Campaign {campaign_id!r} missing")
        camp = self.campaign_registry.backend.row_to_campaign(camp_row)
        blocked = bool(camp.blocked_integrity)
        if blocked and not allow_integrity_blocked:
            raise IntegrityIncidentError(
                f"Campaign {campaign_id!r} is integrity-blocked; authoritative final-approval operation denied"
            )
        if not camp.optimization_closed:
            raise FinalProjectionError(f"Campaign {campaign_id!r} optimization is not permanently closed")

        cls_row = conn.execute(
            "SELECT record_json FROM closure_records WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if cls_row is None:
            raise FinalProjectionError(f"OptimizationClosureRecord missing for {campaign_id!r}")
        cls_rec = OptimizationClosureRecord.model_validate_json(cls_row["record_json"])
        if (
            cls_rec.campaign_id != campaign_id
            or cls_rec.dataset_fingerprint != camp.dataset_fingerprint
            or cls_rec.split_manifest_id != camp.split_manifest_id
        ):
            raise FinalProjectionError(f"OptimizationClosureRecord disagrees with campaign {campaign_id!r}")

        freeze_row = conn.execute(
            "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if freeze_row is None:
            raise FinalProjectionError(f"FrozenChampionRecord missing for {campaign_id!r}")
        raw_freeze = FrozenChampionRecord.model_validate_json(freeze_row["record_json"])
        if allow_integrity_blocked:
            # Verify structural & campaign-independent digests/signature without choking on blocked_integrity itself
            from agent.selection.verification import verify_freeze_integrity as _vfi

            if camp.blocked_integrity:
                # Revalidate structural digests directly using closure/plan/selection
                if raw_freeze.campaign_id != campaign_id:
                    raise FinalProjectionError("Freeze campaign_id mismatch")
                freeze = raw_freeze
            else:
                freeze = _vfi(raw_freeze, campaign_registry=self.campaign_registry)
        else:
            freeze = verify_freeze_integrity(raw_freeze, campaign_registry=self.campaign_registry)

        if freeze_id is not None and freeze.freeze_id != freeze_id:
            raise FinalProjectionError("FrozenChampionRecord freeze_id disagrees with operation")
        if freeze_digest is not None and freeze.freeze_digest != freeze_digest:
            raise FinalProjectionError("FrozenChampionRecord freeze_digest disagrees with operation")

        plan_row = conn.execute(
            "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
            (campaign_id,),
        ).fetchone()
        if plan_row is None:
            raise FinalProjectionError(f"ExpectedEvaluationPlan missing for {campaign_id!r}")
        plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])
        if (
            plan.campaign_id != campaign_id
            or plan.plan_digest != freeze.plan_digest
            or plan.handover_digest != freeze.handover_digest
        ):
            raise FinalProjectionError(f"ExpectedEvaluationPlan disagrees with freeze for {campaign_id!r}")

        sel_row = conn.execute(
            """
            SELECT record_json FROM selection_decisions
            WHERE campaign_id = ? AND selection_id = ?;
            """,
            (campaign_id, freeze.selection_id),
        ).fetchone()
        if sel_row is None:
            raise FinalProjectionError(f"SelectionDecisionRecord missing for {campaign_id!r}")
        sel = SelectionDecisionRecord.model_validate_json(sel_row["record_json"])
        if (
            sel.campaign_id != campaign_id
            or sel.selection_digest != freeze.selection_digest
            or sel.selected_experiment_id != freeze.selected_experiment_id
        ):
            raise FinalProjectionError(f"SelectionDecisionRecord disagrees with freeze for {campaign_id!r}")

        if authorization_id is not None:
            auth_row = conn.execute(
                "SELECT authorization_state, record_json FROM synthetic_final_authorizations WHERE authorization_id = ? AND campaign_id = ?;",
                (authorization_id, campaign_id),
            ).fetchone()
        else:
            auth_row = conn.execute(
                """
                SELECT authorization_state, record_json
                FROM synthetic_final_authorizations
                WHERE campaign_id = ? AND authorization_state != 'REVOKED'
                ORDER BY rowid DESC LIMIT 1;
                """,
                (campaign_id,),
            ).fetchone()
        if auth_row is None:
            raise FinalAuthorizationError(f"Authorization missing for campaign {campaign_id!r}")
        auth = self._parse_authorization_row_in_tx(conn, auth_row, allow_legacy=False)
        assert isinstance(auth, MockFinalAuthorization)
        auth = verify_authorization_integrity(auth, freeze=freeze)

        return (
            {
                "campaign": camp,
                "closure": cls_rec,
            },
            freeze,
            plan,
            sel,
            auth,
            blocked,
        )

    def _parse_authorization_row_in_tx(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        allow_legacy: bool,
    ) -> MockFinalAuthorization | LegacyMockFinalAuthorization:
        raw_json = str(row["record_json"])
        try:
            raw_obj = json.loads(raw_json)
        except Exception as exc:
            raise FinalProjectionError(f"Malformed authorization record_json ({type(exc).__name__})") from exc
        aid = str(raw_obj.get("authorization_id", "")) if isinstance(raw_obj, dict) else ""
        origin_tag = (
            classify_legacy_v1_record_origin(
                conn,
                category="authorizations",
                record_id=aid,
                raw_json=raw_json,
            )
            if aid
            else None
        )
        if origin_tag is not None:
            if not allow_legacy:
                raise FinalHoldoutRegistryError(
                    f"Legacy Phase 11 V1 (1.5.0) authorization {aid!r} ({origin_tag}) lacks authoritative 1.6.0 holdout lineage; operation denied"
                )
            auth_legacy = verify_legacy_v1_authorization_integrity(raw_json)
            if auth_legacy.authorization_state.value != row["authorization_state"]:
                raise FinalProjectionError("Legacy V1 authorization column/record_json state mismatch")
            return auth_legacy

        auth = MockFinalAuthorization.model_validate_json(raw_json)
        if auth.authorization_state.value != row["authorization_state"]:
            raise FinalProjectionError("Authorization column/record_json state mismatch")
        return auth

    def _verify_and_extract_claim_row(
        self,
        claim_row: sqlite3.Row,
        *,
        expected_op_id: str,
        expected_campaign_id: str,
    ) -> MockFinalExecutionClaim:
        claim = verify_execution_claim_integrity(
            MockFinalExecutionClaim.model_validate_json(claim_row["record_json"]),
            expected_op_id=expected_op_id,
            expected_campaign_id=expected_campaign_id,
        )
        if (
            claim_row["evaluation_op_id"] != claim.evaluation_op_id
            or claim_row["campaign_id"] != claim.campaign_id
            or claim_row["owner_token"] != claim.owner_token
            or int(claim_row["fencing_token"]) != claim.fencing_token
            or claim_row["claim_state"] != claim.claim_state.value
            or bool(claim_row["operator_inactivity_confirmed"]) != claim.operator_inactivity_confirmed
            or claim_row["inactivity_confirmed_by"] != claim.inactivity_confirmed_by
            or claim_row["inactivity_confirmed_at_utc"] != claim.inactivity_confirmed_at_utc
            or claim_row["inactivity_reason"] != claim.inactivity_reason
            or claim_row["claim_intent_digest"] != claim.claim_intent_digest
            or claim_row["claim_digest"] != claim.claim_digest
        ):
            raise FinalExecutionOwnershipError(
                f"Execution claim SQLite columns disagree with record_json for operation {expected_op_id!r}"
            )
        return claim

    def _row_to_operation_and_claim_in_tx(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        allow_legacy: bool,
    ) -> tuple[MockFinalOperationRecord | LegacyMockFinalOperationRecord, MockFinalExecutionClaim | None]:
        op_id = str(row["evaluation_op_id"])
        cid = str(row["campaign_id"])
        req_json = str(row["request_json"])
        res_json = str(row["reservation_json"])

        origin_tag = classify_legacy_v1_record_origin(
            conn,
            category="operations",
            record_id=op_id,
            request_json=req_json,
            reservation_json=res_json,
        )
        if origin_tag is not None:
            if not allow_legacy:
                raise FinalExecutionOwnershipError(
                    f"Legacy Phase 11 V1 (1.5.0) operation {op_id!r} ({origin_tag}) lacks authoritative 1.6.0 lineage/claim; operation denied"
                )
            req_v1, res_v1 = verify_legacy_v1_operation_integrity(req_json, res_json)
            if (
                req_v1.campaign_id != cid
                or req_v1.authorization_id != row["authorization_id"]
                or res_v1.evaluation_op_id != op_id
                or res_v1.allowance_key != row["allowance_key"]
                or req_v1.freeze_id != row["freeze_id"]
            ):
                raise FinalProjectionError(f"Legacy V1 operation {op_id!r} SQLite columns disagree with JSON")
            extra_claims = conn.execute(
                "SELECT 1 FROM synthetic_final_execution_claims WHERE campaign_id = ? OR evaluation_op_id = ?;",
                (cid, op_id),
            ).fetchone()
            if (
                extra_claims is not None
                or row["active_owner_token"] is not None
                or int(row["fencing_token"] or 0) != 0
                or row["claim_state"] is not None
            ):
                raise FinalExecutionOwnershipError(
                    f"Legacy V1 operation {op_id!r} carries unexpected claim metadata"
                )
            legacy_op = LegacyMockFinalOperationRecord(
                evaluation_op_id=op_id,
                campaign_id=cid,
                authorization_id=str(row["authorization_id"]),
                allowance_key=str(row["allowance_key"]),
                freeze_id=str(row["freeze_id"]),
                execution_status=FinalEvaluationExecutionStatus(row["execution_status"]),
                invocation_count=int(row["invocation_count"]),
                request=req_v1,
                reservation=res_v1,
                error_code=row["error_code"],
                error_summary=row["error_summary"],
                created_at_utc=str(row["created_at_utc"]),
                updated_at_utc=str(row["updated_at_utc"]),
                origin_tag=origin_tag,
            )
            return legacy_op, None

        req = verify_evaluation_request_integrity(MockFinalEvaluationRequest.model_validate_json(req_json))
        res = verify_reservation_integrity(
            MockFinalEvaluationReservation.model_validate_json(res_json),
            request=req,
        )
        if (
            req.campaign_id != cid
            or req.authorization_id != row["authorization_id"]
            or res.evaluation_op_id != op_id
            or res.allowance_key != row["allowance_key"]
            or req.freeze_id != row["freeze_id"]
        ):
            raise FinalProjectionError(f"Operation {op_id!r} SQLite columns disagree with request/reservation")

        claim_rows = conn.execute(
            "SELECT * FROM synthetic_final_execution_claims WHERE campaign_id = ? OR evaluation_op_id = ?;",
            (cid, op_id),
        ).fetchall()
        claim: MockFinalExecutionClaim | None = None
        if len(claim_rows) > 1:
            raise FinalExecutionOwnershipError(f"Multiple execution claims found for campaign {cid!r} / op {op_id!r}")
        if len(claim_rows) == 1:
            claim = self._verify_and_extract_claim_row(
                claim_rows[0],
                expected_op_id=op_id,
                expected_campaign_id=cid,
            )

        op = MockFinalOperationRecord(
            evaluation_op_id=op_id,
            campaign_id=cid,
            authorization_id=str(row["authorization_id"]),
            allowance_key=str(row["allowance_key"]),
            freeze_id=str(row["freeze_id"]),
            execution_status=FinalEvaluationExecutionStatus(row["execution_status"]),
            invocation_count=int(row["invocation_count"]),
            active_owner_token=row["active_owner_token"],
            fencing_token=int(row["fencing_token"] or 0),
            claim_state=(
                FinalExecutionClaimState(row["claim_state"])
                if row["claim_state"] is not None
                else None
            ),
            heartbeat_at_utc=row["heartbeat_at_utc"],
            lease_expires_at_utc=row["lease_expires_at_utc"],
            execution_claim=claim,
            request=req,
            reservation=res,
            error_code=row["error_code"],
            error_summary=row["error_summary"],
            created_at_utc=str(row["created_at_utc"]),
            updated_at_utc=str(row["updated_at_utc"]),
        )
        return op, claim

    def _parse_approved_reference_row_in_tx(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        allow_legacy: bool,
    ) -> tuple[MockApprovedReference | LegacyMockApprovedReference, bool]:
        raw_json = str(row["record_json"])
        aid = str(row["approval_id"])
        origin_tag = classify_legacy_v1_record_origin(
            conn,
            category="approved_references",
            record_id=aid,
            raw_json=raw_json,
        )
        if origin_tag is not None:
            if not allow_legacy:
                raise IntegrityIncidentError(
                    f"Historical Phase 11 V1 (1.5.0) approved reference {aid!r} ({origin_tag}) lacks authoritative 1.6.0 lineage/claim"
                )
            return verify_legacy_v1_approved_reference_integrity(raw_json), origin_tag
        return MockApprovedReference.model_validate_json(raw_json), None

    # ------------------------------------------------------------------
    # Read Queries
    # ------------------------------------------------------------------

    def get_active_authorization(
        self, campaign_id: str
    ) -> MockFinalAuthorization | LegacyMockFinalAuthorization | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                """
                SELECT authorization_state, record_json
                FROM synthetic_final_authorizations
                WHERE campaign_id = ? AND authorization_state != 'REVOKED'
                ORDER BY rowid DESC LIMIT 1;
                """,
                (cid,),
            ).fetchone()
            if row is None:
                return None
            return self._parse_authorization_row_in_tx(conn, row, allow_legacy=True)

    def get_authorization_by_id(
        self, authorization_id: str
    ) -> MockFinalAuthorization | LegacyMockFinalAuthorization | None:
        aid = validate_identifier(authorization_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                """
                SELECT authorization_state, record_json
                FROM synthetic_final_authorizations
                WHERE authorization_id = ?;
                """,
                (aid,),
            ).fetchone()
            if row is None:
                return None
            return self._parse_authorization_row_in_tx(conn, row, allow_legacy=True)

    def list_authorizations(
        self, campaign_id: str
    ) -> tuple[MockFinalAuthorization | LegacyMockFinalAuthorization, ...]:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            rows = conn.execute(
                "SELECT authorization_state, record_json FROM synthetic_final_authorizations WHERE campaign_id = ? ORDER BY rowid ASC;",
                (cid,),
            ).fetchall()
            return tuple(self._parse_authorization_row_in_tx(conn, r, allow_legacy=True) for r in rows)

    def get_registered_holdout(self, holdout_id_or_alias: str) -> SyntheticHoldoutSpec | None:
        hid = validate_identifier(holdout_id_or_alias).casefold()
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM synthetic_holdout_registry WHERE holdout_id_casefold = ?;",
                (hid,),
            ).fetchone()
            if row is not None:
                return SyntheticHoldoutSpec.model_validate_json(row["record_json"])
            arow = conn.execute(
                "SELECT canonical_holdout_id FROM synthetic_holdout_aliases WHERE alias_label_casefold = ?;",
                (hid,),
            ).fetchone()
            if arow is not None:
                row2 = conn.execute(
                    "SELECT record_json FROM synthetic_holdout_registry WHERE canonical_holdout_id = ?;",
                    (arow["canonical_holdout_id"],),
                ).fetchone()
                if row2 is not None:
                    return SyntheticHoldoutSpec.model_validate_json(row2["record_json"])
        return None

    def register_synthetic_holdout_atomically(
        self,
        *,
        operator_id: str,
        canonical_holdout_id: str,
        synthetic_dataset_lineage: str,
        expected_dataset_fingerprint: str,
        aliases: tuple[str, ...] = (),
    ) -> tuple[SyntheticHoldoutSpec, bool]:
        """Operator-only durable registration of canonical protected synthetic holdout."""

        with self.backend.write_transaction() as conn:
            return register_synthetic_holdout_in_tx(
                conn,
                operator_id=operator_id,
                canonical_holdout_id=canonical_holdout_id,
                synthetic_dataset_lineage=synthetic_dataset_lineage,
                expected_dataset_fingerprint=expected_dataset_fingerprint,
                aliases=aliases,
            )

    def register_holdout_alias_atomically(
        self,
        *,
        operator_id: str,
        canonical_holdout_id: str,
        alias_label: str,
    ) -> SyntheticHoldoutSpec:
        """Operator-only alias binding sharing exact canonical allowance."""

        with self.backend.write_transaction() as conn:
            return register_holdout_alias_in_tx(
                conn,
                operator_id=operator_id,
                canonical_holdout_id=canonical_holdout_id,
                alias_label=alias_label,
            )

    def get_allowance(self, synthetic_holdout_id: str) -> MockHoldoutAllowanceRecord | None:
        hid = validate_identifier(synthetic_holdout_id)
        cf = hid.casefold()
        with self.backend.read_connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM synthetic_holdout_allowances
                WHERE allowance_key = ?
                   OR LOWER(synthetic_holdout_id) = ?
                   OR LOWER(COALESCE(canonical_holdout_id, '')) = ?;
                """,
                (hid, cf, cf),
            ).fetchone()
            if row is None:
                arow = conn.execute(
                    "SELECT canonical_holdout_id FROM synthetic_holdout_aliases WHERE alias_label_casefold = ?;",
                    (cf,),
                ).fetchone()
                if arow is not None:
                    row = conn.execute(
                        """
                        SELECT * FROM synthetic_holdout_allowances
                        WHERE canonical_holdout_id = ? OR LOWER(synthetic_holdout_id) = ?;
                        """,
                        (arow["canonical_holdout_id"], arow["canonical_holdout_id"].casefold()),
                    ).fetchone()
        if row is None:
            return None
        return MockHoldoutAllowanceRecord(
            allowance_key=row["allowance_key"],
            synthetic_holdout_id=row["synthetic_holdout_id"],
            canonical_holdout_id=row["canonical_holdout_id"],
            synthetic_dataset_lineage=row["synthetic_dataset_lineage"],
            historical_unverified=bool(row["historical_unverified"]),
            allowance_namespace_digest=row["allowance_namespace_digest"],
            allowance_status=AllowanceStatus(row["allowance_status"]),
            campaign_id=row["campaign_id"],
            authorization_id=row["authorization_id"],
            evaluation_op_id=row["evaluation_op_id"],
            request_digest=row["request_digest"],
            frozen_champion_digest=row["frozen_champion_digest"],
            synthetic_final_protocol_version=row["synthetic_final_protocol_version"],
            synthetic_final_policy_version=row["synthetic_final_policy_version"],
            created_at_utc=row["created_at_utc"],
            updated_at_utc=row["updated_at_utc"],
        )

    def get_execution_claim(self, campaign_id: str) -> MockFinalExecutionClaim | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM synthetic_final_execution_claims WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                return None
            return self._verify_and_extract_claim_row(
                row,
                expected_op_id=str(row["evaluation_op_id"]),
                expected_campaign_id=cid,
            )

    def get_operation(
        self, campaign_id: str
    ) -> MockFinalOperationRecord | LegacyMockFinalOperationRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM synthetic_final_operations WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                return None
            op, _ = self._row_to_operation_and_claim_in_tx(conn, row, allow_legacy=True)
            return op

    def get_private_result(self, campaign_id: str) -> MockPrivateFinalEvaluationRecord | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM synthetic_final_private_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return (
            MockPrivateFinalEvaluationRecord.model_validate_json(row["record_json"])
            if row is not None
            else None
        )

    def get_public_result(self, campaign_id: str) -> MockPublicFinalEvaluationResult | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM synthetic_final_public_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return (
            MockPublicFinalEvaluationResult.model_validate_json(row["record_json"])
            if row is not None
            else None
        )

    def get_raw_historical_approved_reference(
        self, campaign_id: str
    ) -> MockApprovedReference | LegacyMockApprovedReference | None:
        """Internal audit-only getter for preserved historical approved-reference row (does NOT imply usability)."""

        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT approval_id, record_json FROM mock_approved_references WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if row is None:
                return None
            app, _ = self._parse_approved_reference_row_in_tx(conn, row, allow_legacy=True)
            return app

    def assess_approved_reference_usability(
        self,
        campaign_id: str,
        *,
        record_tampering_incident: bool = True,
    ) -> MockApprovalUsabilityAssessment:
        """Verify campaign integrity, complete lineage, and execution claim before permitting operational approval use."""

        cid = validate_identifier(campaign_id)
        camp = self.campaign_registry.get_campaign(cid)
        with self.backend.read_connection() as conn:
            app_row = conn.execute(
                "SELECT approval_id, record_json FROM mock_approved_references WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if app_row is None:
                return MockApprovalUsabilityAssessment(
                    campaign_id=cid,
                    usability_status=ApprovalUsabilityStatus.NOT_APPLICABLE,
                    currently_usable=False,
                    historical_approval_present=False,
                    historical_approval_id=None,
                    blocked_integrity=camp.blocked_integrity,
                    denial_reason=(
                        f"Campaign is integrity-blocked: {camp.integrity_block_reason}"
                        if camp.blocked_integrity
                        else "No approved reference exists"
                    ),
                    approved_reference=None,
                )

            hist_app_id = str(app_row["approval_id"])
            if camp.blocked_integrity:
                return MockApprovalUsabilityAssessment(
                    campaign_id=cid,
                    usability_status=ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED,
                    currently_usable=False,
                    historical_approval_present=True,
                    historical_approval_id=hist_app_id,
                    blocked_integrity=True,
                    denial_reason=f"Campaign {cid!r} has active integrity block; historical approval is NOT operationally usable",
                    approved_reference=None,
                )

            try:
                parsed_app, legacy_origin_tag = self._parse_approved_reference_row_in_tx(
                    conn, app_row, allow_legacy=True
                )
                priv_row = conn.execute(
                    "SELECT record_json FROM synthetic_final_private_results WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                pub_row = conn.execute(
                    "SELECT record_json FROM synthetic_final_public_results WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                dec_row = conn.execute(
                    "SELECT record_json FROM synthetic_final_decisions WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if priv_row is None or pub_row is None or dec_row is None:
                    raise FinalProjectionError("Missing private/public/decision evidence for approved reference")
                priv = verify_private_result_integrity(
                    MockPrivateFinalEvaluationRecord.model_validate_json(priv_row["record_json"])
                )
                pub = verify_public_result_integrity(
                    MockPublicFinalEvaluationResult.model_validate_json(pub_row["record_json"]),
                    private_result=priv,
                )
                dec = verify_decision_integrity(
                    MockFinalApprovalDecision.model_validate_json(dec_row["record_json"])
                )
                if legacy_origin_tag is not None:
                    assert isinstance(parsed_app, LegacyMockApprovedReference)
                    auth_row = conn.execute(
                        "SELECT authorization_state, record_json FROM synthetic_final_authorizations WHERE authorization_id = ? AND campaign_id = ?;",
                        (parsed_app.authorization_id, cid),
                    ).fetchone()
                    if auth_row is None:
                        raise FinalAuthorizationError("Legacy V1 authorization missing")
                    self._parse_authorization_row_in_tx(conn, auth_row, allow_legacy=True)
                    if (
                        pub.public_result_id != parsed_app.public_result_id
                        or pub.public_result_digest != parsed_app.public_result_digest
                        or dec.approval_id != parsed_app.approval_id
                        or dec.approval_digest != parsed_app.approval_digest
                    ):
                        raise FinalProjectionError("Legacy V1 approved reference disagrees with public/decision record")
                    detail_note = (
                        " (prior V2 migration lacking migration-time inventory; observed without retroactive hash fabrication)"
                        if legacy_origin_tag == LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG
                        else ""
                    )
                    return MockApprovalUsabilityAssessment(
                        campaign_id=cid,
                        usability_status=ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED,
                        currently_usable=False,
                        historical_approval_present=True,
                        historical_approval_id=hist_app_id,
                        blocked_integrity=False,
                        denial_reason=(
                            "Historical Phase 11 V1 (1.5.0) approved reference lacks authoritative 1.6.0 "
                            f"holdout lineage and execution claim{detail_note}; operational approval denied without fabrication"
                        ),
                        approved_reference=None,
                    )

                raw_app = parsed_app
                assert isinstance(raw_app, MockApprovedReference)
                _, freeze, plan, sel, auth, _ = self._verify_authoritative_chain_in_tx(
                    conn,
                    campaign_id=cid,
                    freeze_id=raw_app.freeze_id,
                    freeze_digest=raw_app.freeze_digest,
                    authorization_id=raw_app.authorization_id,
                    allow_integrity_blocked=False,
                )
                op_row = conn.execute(
                    "SELECT * FROM synthetic_final_operations WHERE campaign_id = ? AND evaluation_op_id = ?;",
                    (cid, raw_app.evaluation_op_id),
                ).fetchone()
                if op_row is None:
                    raise FinalExecutionOwnershipError(
                        f"Authoritative operation {raw_app.evaluation_op_id!r} missing for approved reference"
                    )
                op, claim = self._row_to_operation_and_claim_in_tx(conn, op_row, allow_legacy=False)
                assert isinstance(op, MockFinalOperationRecord)
                checked_app = verify_operational_approval_lineage(
                    freeze=freeze,
                    plan=plan,
                    selection=sel,
                    authorization=auth,
                    private_result=priv,
                    public_result=pub,
                    decision=dec,
                    approved_reference=raw_app,
                    operation=op,
                    execution_claim=claim,
                )
            except Exception as exc:
                safe_reason = f"Operational approval lineage verification failed ({type(exc).__name__})"
                if record_tampering_incident and not camp.blocked_integrity:
                    try:
                        self.campaign_registry.record_integrity_incident(
                            cid,
                            reason=safe_reason,
                            detail_code="POST_APPROVAL_LINEAGE_INVALIDATED",
                        )
                    except Exception:
                        pass
                return MockApprovalUsabilityAssessment(
                    campaign_id=cid,
                    usability_status=ApprovalUsabilityStatus.INVALIDATED_TAMPERED_LINEAGE,
                    currently_usable=False,
                    historical_approval_present=True,
                    historical_approval_id=hist_app_id,
                    blocked_integrity=True if record_tampering_incident else camp.blocked_integrity,
                    denial_reason=safe_reason,
                    approved_reference=None,
                )

            return MockApprovalUsabilityAssessment(
                campaign_id=cid,
                usability_status=ApprovalUsabilityStatus.USABLE_MOCK_APPROVED,
                currently_usable=True,
                historical_approval_present=True,
                historical_approval_id=checked_app.approval_id,
                blocked_integrity=False,
                denial_reason=None,
                approved_reference=checked_app,
            )

    def get_approved_reference(self, campaign_id: str) -> MockApprovedReference | None:
        """Return currently usable MockApprovedReference, or fail closed if historical approval is invalidated."""

        assessment = self.assess_approved_reference_usability(campaign_id)
        if not assessment.historical_approval_present:
            return None
        if assessment.currently_usable and assessment.approved_reference is not None:
            return assessment.approved_reference
        raise IntegrityIncidentError(
            assessment.denial_reason or "Historical approved reference invalidated; operational approval denied"
        )

    def get_terminal_decision(self, campaign_id: str) -> MockFinalApprovalDecision | None:
        cid = validate_identifier(campaign_id)
        with self.backend.read_connection() as conn:
            row = conn.execute(
                "SELECT record_json FROM synthetic_final_decisions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
        return (
            MockFinalApprovalDecision.model_validate_json(row["record_json"])
            if row is not None
            else None
        )

    # ------------------------------------------------------------------
    # Transactional Mutations
    # ------------------------------------------------------------------

    def persist_authorization_atomically(
        self,
        *,
        config: AgentConfig,
        campaign_id: str,
        build_auth_fn: Callable[[FrozenChampionRecord, int, str, str], MockFinalAuthorization],
        synthetic_holdout_id: str,
        synthetic_final_protocol_version: str,
        synthetic_final_policy_version: str,
        handover: DevelopmentHandoverPackage | None = None,
    ) -> tuple[MockFinalAuthorization, bool]:
        """Atomically verify all 12 preconditions & persist independent MockFinalAuthorization."""

        cid = validate_identifier(campaign_id)
        now = utc_now_iso()
        conflict_msg: str | None = None
        integrity_msg: str | None = None

        try:
            with self.backend.write_transaction() as conn:
                existing_row = conn.execute(
                    """
                    SELECT authorization_id, authorization_state, record_json
                    FROM synthetic_final_authorizations
                    WHERE campaign_id = ? AND authorization_state != 'REVOKED'
                    ORDER BY rowid DESC LIMIT 1;
                    """,
                    (cid,),
                ).fetchone()

                freeze, canon_id, lineage, allowance_key, ns_digest = verify_authorization_preconditions_in_tx(
                    conn,
                    config=config,
                    campaign_registry=self.campaign_registry,
                    campaign_id=cid,
                    synthetic_holdout_id=synthetic_holdout_id,
                    synthetic_final_protocol_version=synthetic_final_protocol_version,
                    synthetic_final_policy_version=synthetic_final_policy_version,
                    handover=handover,
                    ignore_existing_active_auth_id=(
                        existing_row["authorization_id"] if existing_row is not None else None
                    ),
                )

                rev_count_row = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM synthetic_final_authorizations
                    WHERE campaign_id = ? AND authorization_state = 'REVOKED';
                    """,
                    (cid,),
                ).fetchone()
                revision = int(rev_count_row["cnt"]) + 1 if rev_count_row is not None else 1

                cand_auth = verify_authorization_integrity(
                    build_auth_fn(freeze, revision, canon_id, lineage), freeze=freeze
                )
                if (
                    cand_auth.canonical_holdout_id != canon_id
                    or cand_auth.synthetic_dataset_lineage != lineage
                    or cand_auth.allowance_key != allowance_key
                    or cand_auth.allowance_namespace_digest != ns_digest
                ):
                    raise FinalAuthorizationError("Authorization allowance binding mismatch")

                if existing_row is not None:
                    try:
                        prior = MockFinalAuthorization.model_validate_json(existing_row["record_json"])
                        if prior.authorization_state.value != existing_row["authorization_state"]:
                            raise FinalProjectionError("Persisted authorization column/JSON state mismatch")
                        prior = verify_authorization_integrity(prior, freeze=freeze)
                    except Exception as exc:
                        integrity_msg = f"Persisted MockFinalAuthorization corrupted: {exc}"
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=integrity_msg,
                            event_type="CORRUPTED_FINAL_AUTHORIZATION_DETECTED",
                            payload={"error": integrity_msg},
                            now=now,
                        )
                    else:
                        if hmac.compare_digest(
                            prior.authorization_intent_digest,
                            cand_auth.authorization_intent_digest,
                        ):
                            return prior, False
                        conflict_msg = (
                            f"Conflicting final authorization rejected for campaign {cid!r}: "
                            f"active authorization {prior.authorization_id!r} cannot be overwritten"
                        )
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=conflict_msg,
                            event_type="CONFLICTING_FINAL_AUTHORIZATION_ATTEMPTED",
                            payload={
                                "existing_authorization_id": prior.authorization_id,
                                "existing_intent_digest": prior.authorization_intent_digest,
                                "attempted_intent_digest": cand_auth.authorization_intent_digest,
                            },
                            now=now,
                        )
                else:
                    conn.execute(
                        """
                        INSERT INTO synthetic_final_authorizations(
                            authorization_id, campaign_id, freeze_id, freeze_digest,
                            allowance_key, synthetic_holdout_id,
                            synthetic_final_protocol_version, synthetic_final_policy_version,
                            operator_id, authorization_state, authorization_intent_digest,
                            authorization_digest, record_json, created_at_utc, updated_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            cand_auth.authorization_id,
                            cand_auth.campaign_id,
                            cand_auth.freeze_id,
                            cand_auth.freeze_digest,
                            cand_auth.allowance_key,
                            cand_auth.synthetic_holdout_id,
                            cand_auth.synthetic_final_protocol_version,
                            cand_auth.synthetic_final_policy_version,
                            cand_auth.operator_id,
                            cand_auth.authorization_state.value,
                            cand_auth.authorization_intent_digest,
                            cand_auth.authorization_digest,
                            cand_auth.model_dump_json(),
                            now,
                            now,
                        ),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=freeze.selected_experiment_id,
                        attempt=freeze.selected_attempt,
                        event_type="SYNTHETIC_FINAL_AUTHORIZED",
                        payload={
                            "authorization_id": cand_auth.authorization_id,
                            "operator_id": cand_auth.operator_id,
                            "freeze_id": cand_auth.freeze_id,
                            "synthetic_holdout_id": cand_auth.synthetic_holdout_id,
                            "authorization_digest": cand_auth.authorization_digest,
                        },
                        created_at_utc=now,
                    )
                    return cand_auth, True
        except (FinalAuthorizationError, FinalProjectionError, IntegrityIncidentError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                f"Failed to persist MockFinalAuthorization cleanly ({type(exc).__name__})"
            ) from exc

        if integrity_msg is not None:
            raise FinalProjectionError(integrity_msg)
        if conflict_msg is not None:
            raise FinalAuthorizationError(conflict_msg)
        raise PersistenceError("Unexpected authorization persistence branch")  # pragma: no cover

    def revoke_authorization_atomically(
        self,
        *,
        campaign_id: str,
        authorization_id: str,
        reason: str,
    ) -> MockFinalAuthorization:
        """Revoke unused authorization strictly prior to allowance reservation; preserves historical row."""

        cid = validate_identifier(campaign_id)
        aid = validate_identifier(authorization_id)
        clean_reason = reason.strip()
        if not clean_reason or len(clean_reason) > 256:
            raise FinalAuthorizationError("Revocation reason must be 1..256 characters")
        now = utc_now_iso()

        try:
            with self.backend.write_transaction() as conn:
                row = conn.execute(
                    """
                    SELECT authorization_state, record_json
                    FROM synthetic_final_authorizations
                    WHERE campaign_id = ? AND authorization_id = ?;
                    """,
                    (cid, aid),
                ).fetchone()
                if row is None:
                    raise FinalAuthorizationError(
                        f"Authorization {aid!r} not found for campaign {cid!r}"
                    )
                auth = self._parse_authorization_row_in_tx(conn, row, allow_legacy=False)
                assert isinstance(auth, MockFinalAuthorization)
                auth = verify_authorization_integrity(auth)

                op_exists = conn.execute(
                    "SELECT 1 FROM synthetic_final_operations WHERE authorization_id = ?;",
                    (aid,),
                ).fetchone()
                if op_exists is not None or auth.authorization_state in (
                    FinalAuthorizationState.RESERVED,
                    FinalAuthorizationState.CONSUMED,
                ):
                    raise FinalAuthorizationError(
                        f"Cannot revoke authorization {aid!r} in state {auth.authorization_state.value}: allowance already reserved/consumed"
                    )
                if auth.authorization_state == FinalAuthorizationState.REVOKED:
                    return auth

                revoked = auth.model_copy(
                    update={
                        "authorization_state": FinalAuthorizationState.REVOKED,
                        "revoked_at_utc": now,
                        "revocation_reason": clean_reason,
                    }
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_authorizations
                    SET authorization_state = 'REVOKED',
                        record_json = ?,
                        updated_at_utc = ?
                    WHERE authorization_id = ? AND authorization_state = 'ISSUED';
                    """,
                    (revoked.model_dump_json(), now, aid),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=auth.selected_experiment_id,
                    attempt=auth.selected_attempt,
                    event_type="SYNTHETIC_FINAL_AUTHORIZATION_REVOKED",
                    payload={"authorization_id": aid, "reason": clean_reason},
                    created_at_utc=now,
                )
                return revoked
        except (FinalAuthorizationError, FinalProjectionError):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                f"Failed to revoke authorization cleanly ({type(exc).__name__})"
            ) from exc

    def reserve_evaluation_atomically(
        self,
        *,
        campaign_id: str,
        authorization_id: str,
        build_pair_fn: Callable[
            [FrozenChampionRecord, MockFinalAuthorization],
            tuple[MockFinalEvaluationRequest, MockFinalEvaluationReservation],
        ],
    ) -> tuple[MockFinalOperationRecord, bool]:
        """Atomically verify authorization/freeze/allowance and reserve synthetic final evaluation."""

        cid = validate_identifier(campaign_id)
        aid = validate_identifier(authorization_id)
        now = utc_now_iso()
        conflict_msg: str | None = None
        integrity_msg: str | None = None

        try:
            with self.backend.write_transaction() as conn:
                camp_row = conn.execute(
                    "SELECT * FROM campaigns WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if camp_row is None:
                    raise FinalReservationError(f"Campaign {cid!r} does not exist")
                camp = self.campaign_registry.backend.row_to_campaign(camp_row)
                if camp.blocked_integrity:
                    raise IntegrityIncidentError(
                        f"Campaign {cid!r} is integrity-blocked; evaluation reservation refused"
                    )
                if not camp.optimization_closed:
                    raise FinalReservationError("Campaign optimization is not permanently closed")

                freeze_row = conn.execute(
                    "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if freeze_row is None:
                    raise FinalReservationError("No FrozenChampionRecord exists for campaign")
                freeze = verify_freeze_integrity(
                    FrozenChampionRecord.model_validate_json(freeze_row["record_json"]),
                    campaign_registry=self.campaign_registry,
                )

                auth_row = conn.execute(
                    """
                    SELECT authorization_state, record_json
                    FROM synthetic_final_authorizations
                    WHERE authorization_id = ? AND campaign_id = ?;
                    """,
                    (aid, cid),
                ).fetchone()
                if auth_row is None:
                    raise FinalAuthorizationError(
                        f"Authorization {aid!r} does not exist for campaign {cid!r}"
                    )
                auth = self._parse_authorization_row_in_tx(conn, auth_row, allow_legacy=False)
                assert isinstance(auth, MockFinalAuthorization)
                auth = verify_authorization_integrity(auth, freeze=freeze)

                if auth.authorization_state == FinalAuthorizationState.REVOKED:
                    raise FinalAuthorizationError(f"Authorization {aid!r} has been REVOKED")

                req, res = build_pair_fn(freeze, auth)
                req = verify_evaluation_request_integrity(req, authorization=auth, freeze=freeze)
                res = verify_reservation_integrity(res, request=req, authorization=auth)

                existing_op_row = conn.execute(
                    "SELECT * FROM synthetic_final_operations WHERE campaign_id = ?;",
                    (cid,),
                ).fetchone()
                if existing_op_row is not None:
                    try:
                        prior_req = verify_evaluation_request_integrity(
                            MockFinalEvaluationRequest.model_validate_json(existing_op_row["request_json"]),
                            authorization=auth,
                            freeze=freeze,
                        )
                        prior_res = verify_reservation_integrity(
                            MockFinalEvaluationReservation.model_validate_json(existing_op_row["reservation_json"]),
                            request=prior_req,
                            authorization=auth,
                        )
                        prior_op = MockFinalOperationRecord(
                            evaluation_op_id=existing_op_row["evaluation_op_id"],
                            campaign_id=existing_op_row["campaign_id"],
                            authorization_id=existing_op_row["authorization_id"],
                            allowance_key=existing_op_row["allowance_key"],
                            freeze_id=existing_op_row["freeze_id"],
                            execution_status=FinalEvaluationExecutionStatus(existing_op_row["execution_status"]),
                            invocation_count=existing_op_row["invocation_count"],
                            request=prior_req,
                            reservation=prior_res,
                            error_code=existing_op_row["error_code"],
                            error_summary=existing_op_row["error_summary"],
                            created_at_utc=existing_op_row["created_at_utc"],
                            updated_at_utc=existing_op_row["updated_at_utc"],
                        )
                    except Exception as exc:
                        integrity_msg = f"Persisted final operation corrupted: {exc}"
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=integrity_msg,
                            event_type="CORRUPTED_FINAL_OPERATION_DETECTED",
                            payload={"error": integrity_msg},
                            now=now,
                        )
                    else:
                        if (
                            prior_op.authorization_id == res.authorization_id
                            and prior_op.request.request_digest == req.request_digest
                            and prior_op.evaluation_op_id == res.evaluation_op_id
                        ):
                            return prior_op, False
                        conflict_msg = (
                            f"Conflicting evaluation request/operation identity for campaign {cid!r}: "
                            f"existing op={prior_op.evaluation_op_id!r}, attempted op={res.evaluation_op_id!r}"
                        )
                        self._record_integrity_block_in_tx(
                            conn,
                            campaign_id=cid,
                            reason=conflict_msg,
                            event_type="CONFLICTING_FINAL_RESERVATION_ATTEMPTED",
                            payload={
                                "existing_evaluation_op_id": prior_op.evaluation_op_id,
                                "attempted_evaluation_op_id": res.evaluation_op_id,
                                "existing_request_digest": prior_op.request.request_digest,
                                "attempted_request_digest": req.request_digest,
                            },
                            now=now,
                        )
                else:
                    if auth.authorization_state != FinalAuthorizationState.ISSUED:
                        raise FinalAuthorizationError(
                            f"Authorization {aid!r} in state {auth.authorization_state.value} is not available for new reservation"
                        )
                    resolved_spec = resolve_trusted_holdout_in_tx(
                        conn,
                        requested_holdout_id=auth.synthetic_holdout_id,
                        dataset_fingerprint=freeze.dataset_fingerprint,
                    )
                    if (
                        resolved_spec.canonical_holdout_id != auth.canonical_holdout_id
                        or resolved_spec.synthetic_dataset_lineage != auth.synthetic_dataset_lineage
                    ):
                        raise FinalHoldoutRegistryError(
                            "Authorization canonical holdout lineage disagrees with trusted registry"
                        )
                    allow_hit = conn.execute(
                        """
                        SELECT allowance_status, campaign_id, evaluation_op_id
                        FROM synthetic_holdout_allowances
                        WHERE allowance_key = ?
                           OR canonical_holdout_id = ?
                           OR synthetic_dataset_lineage = ?
                           OR LOWER(synthetic_holdout_id) IN (?, ?);
                        """,
                        (
                            res.allowance_key,
                            auth.canonical_holdout_id,
                            auth.synthetic_dataset_lineage,
                            res.synthetic_holdout_id.casefold(),
                            auth.canonical_holdout_id.casefold(),
                        ),
                    ).fetchone()
                    if allow_hit is not None:
                        raise FinalReservationError(
                            f"Protected synthetic holdout {auth.canonical_holdout_id!r} allowance already "
                            f"{allow_hit['allowance_status']} by campaign {allow_hit['campaign_id']!r} "
                            f"(op={allow_hit['evaluation_op_id']!r}); bypass refused"
                        )

                    conn.execute(
                        """
                        INSERT INTO synthetic_holdout_allowances(
                            allowance_key, synthetic_holdout_id, canonical_holdout_id,
                            synthetic_dataset_lineage, historical_unverified,
                            allowance_namespace_digest,
                            allowance_status, campaign_id, authorization_id, evaluation_op_id,
                            request_digest, frozen_champion_digest,
                            synthetic_final_protocol_version, synthetic_final_policy_version,
                            created_at_utc, updated_at_utc
                        )
                        VALUES (?, ?, ?, ?, 0, ?, 'RESERVED', ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            res.allowance_key,
                            auth.canonical_holdout_id,
                            auth.canonical_holdout_id,
                            auth.synthetic_dataset_lineage,
                            auth.allowance_namespace_digest,
                            cid,
                            aid,
                            res.evaluation_op_id,
                            req.request_digest,
                            freeze.freeze_digest,
                            res.synthetic_final_protocol_version,
                            res.synthetic_final_policy_version,
                            now,
                            now,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO synthetic_final_operations(
                            evaluation_op_id, campaign_id, authorization_id, allowance_key,
                            freeze_id, request_digest, reservation_digest, execution_status,
                            invocation_count, request_json, reservation_json,
                            error_code, error_summary, created_at_utc, updated_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'RESERVED', 0, ?, ?, NULL, NULL, ?, ?);
                        """,
                        (
                            res.evaluation_op_id,
                            cid,
                            aid,
                            res.allowance_key,
                            freeze.freeze_id,
                            req.request_digest,
                            res.reservation_digest,
                            req.model_dump_json(),
                            res.model_dump_json(),
                            now,
                            now,
                        ),
                    )
                    reserved_auth = auth.model_copy(
                        update={"authorization_state": FinalAuthorizationState.RESERVED}
                    )
                    conn.execute(
                        """
                        UPDATE synthetic_final_authorizations
                        SET authorization_state = 'RESERVED',
                            record_json = ?,
                            updated_at_utc = ?
                        WHERE authorization_id = ? AND authorization_state = 'ISSUED';
                        """,
                        (reserved_auth.model_dump_json(), now, aid),
                    )
                    self.backend.append_event(
                        conn,
                        campaign_id=cid,
                        experiment_id=freeze.selected_experiment_id,
                        attempt=freeze.selected_attempt,
                        event_type="SYNTHETIC_FINAL_EVAL_RESERVED",
                        payload={
                            "evaluation_op_id": res.evaluation_op_id,
                            "authorization_id": aid,
                            "allowance_key": res.allowance_key,
                            "request_digest": req.request_digest,
                            "reservation_digest": res.reservation_digest,
                        },
                        created_at_utc=now,
                    )
                    op = MockFinalOperationRecord(
                        evaluation_op_id=res.evaluation_op_id,
                        campaign_id=cid,
                        authorization_id=aid,
                        allowance_key=res.allowance_key,
                        freeze_id=freeze.freeze_id,
                        execution_status=FinalEvaluationExecutionStatus.RESERVED,
                        invocation_count=0,
                        request=req,
                        reservation=res,
                        error_code=None,
                        error_summary=None,
                        created_at_utc=now,
                        updated_at_utc=now,
                    )
                    return op, True
        except (
            FinalAuthorizationError,
            FinalProjectionError,
            FinalReservationError,
            IntegrityIncidentError,
        ):
            raise
        except (PersistenceError, sqlite3.Error) as exc:
            raise PersistenceError(
                f"Failed to reserve synthetic final evaluation cleanly ({type(exc).__name__})"
            ) from exc

        if integrity_msg is not None:
            raise FinalProjectionError(integrity_msg)
        if conflict_msg is not None:
            raise FinalReservationError(conflict_msg)
        raise PersistenceError("Unexpected reservation persistence branch")  # pragma: no cover

    def claim_evaluation_running_atomically(
        self,
        *,
        campaign_id: str,
        evaluation_op_id: str,
        owner_token: str | None = None,
        lease_ttl_seconds: int = DEFAULT_EXECUTION_LEASE_TTL_SECONDS,
        now_utc: datetime | None = None,
    ) -> MockFinalOperationRecord:
        """Transition RESERVED -> RUNNING, bind durable owner/fencing claim, and lock allowance CONSUMED."""

        cid = validate_identifier(campaign_id)
        op_id = validate_identifier(evaluation_op_id)
        ttl = validate_strict_int(lease_ttl_seconds, minimum=5, maximum=3600)
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        tok = validate_identifier(owner_token) if owner_token is not None else f"fexec-{uuid.uuid4().hex[:20]}"

        clock_anomaly_reason: str | None = None
        result_op: MockFinalOperationRecord | None = None

        with self.backend.write_transaction() as conn:
            now_iso, clock_anomaly_reason = self._check_and_advance_clock_in_tx(
                conn, campaign_id=cid, now_dt=now_dt
            )
            if clock_anomaly_reason is None:
                expires_iso = (now_dt + timedelta(seconds=ttl)).isoformat()

                op_row = conn.execute(
                    "SELECT * FROM synthetic_final_operations WHERE campaign_id = ? AND evaluation_op_id = ?;",
                    (cid, op_id),
                ).fetchone()
                if op_row is None:
                    raise FinalReservationError(
                        f"Reserved operation {op_id!r} not found for campaign {cid!r}"
                    )
                if op_row["execution_status"] != FinalEvaluationExecutionStatus.RESERVED.value:
                    raise FinalReservationError(
                        f"Operation {op_id!r} is in state {op_row['execution_status']!r}, cannot re-claim for execution"
                    )
                if int(op_row["invocation_count"]) != 0:
                    raise FinalReservationError(f"Operation {op_id!r} already invoked")

                existing_claim = conn.execute(
                    "SELECT 1 FROM synthetic_final_execution_claims WHERE evaluation_op_id = ?;",
                    (op_id,),
                ).fetchone()
                if existing_claim is not None:
                    raise FinalExecutionOwnershipError(
                        f"Execution claim already exists for operation {op_id!r}; cannot re-claim"
                    )

                op_parsed, _ = self._row_to_operation_and_claim_in_tx(conn, op_row, allow_legacy=False)
                assert isinstance(op_parsed, MockFinalOperationRecord)
                req = op_parsed.request
                res = op_parsed.reservation
                _, freeze, _, _, auth, _ = self._verify_authoritative_chain_in_tx(
                    conn,
                    campaign_id=cid,
                    freeze_id=req.freeze_id,
                    freeze_digest=req.freeze_digest,
                    authorization_id=req.authorization_id,
                    allow_integrity_blocked=False,
                )
                verify_evaluation_request_integrity(req, authorization=auth, freeze=freeze)

                if auth.authorization_state != FinalAuthorizationState.RESERVED:
                    raise FinalAuthorizationError(
                        f"Authorization {auth.authorization_id!r} must be RESERVED to start running"
                    )

                fencing_token = max(1, int(op_row["fencing_token"] or 0) + 1)
                claim_intent = {
                    "evaluation_op_id": op_id,
                    "campaign_id": cid,
                    "owner_token": tok,
                    "claimed_at_utc": now_iso,
                }
                claim_intent_digest = compute_execution_claim_intent_digest(claim_intent)
                pre_claim = {
                    "synthetic_contract_version": "1.0.0-synthetic",
                    "execution_mode": "mock",
                    "synthetic": True,
                    "evaluation_op_id": op_id,
                    "campaign_id": cid,
                    "owner_token": tok,
                    "fencing_token": fencing_token,
                    "claim_state": FinalExecutionClaimState.ACTIVE.value,
                    "claimed_at_utc": now_iso,
                    "heartbeat_at_utc": now_iso,
                    "lease_expires_at_utc": expires_iso,
                    "operator_inactivity_confirmed": False,
                    "inactivity_confirmed_by": None,
                    "inactivity_confirmed_at_utc": None,
                    "inactivity_reason": None,
                    "claim_intent_digest": claim_intent_digest,
                }
                claim_digest = compute_execution_claim_digest(pre_claim)
                claim = verify_execution_claim_integrity(
                    MockFinalExecutionClaim.model_validate({**pre_claim, "claim_digest": claim_digest}),
                    expected_op_id=op_id,
                    expected_campaign_id=cid,
                )

                consumed_auth = auth.model_copy(
                    update={"authorization_state": FinalAuthorizationState.CONSUMED}
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_authorizations
                    SET authorization_state = 'CONSUMED',
                        record_json = ?,
                        updated_at_utc = ?
                    WHERE authorization_id = ? AND authorization_state = 'RESERVED';
                    """,
                    (consumed_auth.model_dump_json(), now_iso, auth.authorization_id),
                )
                conn.execute(
                    """
                    UPDATE synthetic_holdout_allowances
                    SET allowance_status = 'CONSUMED',
                        updated_at_utc = ?
                    WHERE allowance_key = ? AND evaluation_op_id = ?;
                    """,
                    (now_iso, res.allowance_key, op_id),
                )
                conn.execute(
                    """
                    INSERT INTO synthetic_final_execution_claims(
                        evaluation_op_id, campaign_id, owner_token, fencing_token, claim_state,
                        claimed_at_utc, heartbeat_at_utc, lease_expires_at_utc,
                        operator_inactivity_confirmed, inactivity_confirmed_by,
                        inactivity_confirmed_at_utc, inactivity_reason,
                        claim_intent_digest, claim_digest, record_json, updated_at_utc
                    )
                    VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?, ?, 0, NULL, NULL, NULL, ?, ?, ?, ?);
                    """,
                    (
                        claim.evaluation_op_id,
                        claim.campaign_id,
                        claim.owner_token,
                        claim.fencing_token,
                        claim.claimed_at_utc,
                        claim.heartbeat_at_utc,
                        claim.lease_expires_at_utc,
                        claim.claim_intent_digest,
                        claim.claim_digest,
                        claim.model_dump_json(),
                        now_iso,
                    ),
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_operations
                    SET execution_status = 'RUNNING',
                        invocation_count = 1,
                        active_owner_token = ?,
                        fencing_token = ?,
                        claim_state = 'ACTIVE',
                        heartbeat_at_utc = ?,
                        lease_expires_at_utc = ?,
                        updated_at_utc = ?
                    WHERE evaluation_op_id = ? AND execution_status = 'RESERVED' AND invocation_count = 0;
                    """,
                    (tok, fencing_token, now_iso, expires_iso, now_iso, op_id),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=req.selected_experiment_id,
                    attempt=req.selected_attempt,
                    event_type="SYNTHETIC_FINAL_EVAL_RUNNING",
                    payload={
                        "evaluation_op_id": op_id,
                        "authorization_id": req.authorization_id,
                        "fencing_token": fencing_token,
                    },
                    created_at_utc=now_iso,
                )
                result_op = MockFinalOperationRecord(
                    evaluation_op_id=op_id,
                    campaign_id=cid,
                    authorization_id=req.authorization_id,
                    allowance_key=res.allowance_key,
                    freeze_id=req.freeze_id,
                    execution_status=FinalEvaluationExecutionStatus.RUNNING,
                    invocation_count=1,
                    active_owner_token=tok,
                    fencing_token=fencing_token,
                    claim_state=FinalExecutionClaimState.ACTIVE,
                    heartbeat_at_utc=now_iso,
                    lease_expires_at_utc=expires_iso,
                    execution_claim=claim,
                    request=req,
                    reservation=res,
                    error_code=None,
                    error_summary=None,
                    created_at_utc=op_row["created_at_utc"],
                    updated_at_utc=now_iso,
                )
        if clock_anomaly_reason is not None:
            raise ClockAnomalyError(clock_anomaly_reason)
        assert result_op is not None
        return result_op

    def heartbeat_execution_claim_atomically(
        self,
        *,
        campaign_id: str,
        evaluation_op_id: str,
        owner_token: str,
        fencing_token: int,
        lease_ttl_seconds: int = DEFAULT_EXECUTION_LEASE_TTL_SECONDS,
        now_utc: datetime | None = None,
    ) -> MockFinalExecutionClaim:
        """Renew active execution lease only for the valid active claim owner & fencing generation."""

        cid = validate_identifier(campaign_id)
        op_id = validate_identifier(evaluation_op_id)
        tok = validate_identifier(owner_token)
        ttl = validate_strict_int(lease_ttl_seconds, minimum=5, maximum=3600)
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)

        clock_anomaly_reason: str | None = None
        updated_claim: MockFinalExecutionClaim | None = None

        with self.backend.write_transaction() as conn:
            claim_row = conn.execute(
                "SELECT record_json FROM synthetic_final_execution_claims WHERE campaign_id = ? AND evaluation_op_id = ?;",
                (cid, op_id),
            ).fetchone()
            if claim_row is None:
                raise FinalExecutionOwnershipError(f"Execution claim missing for operation {op_id!r}")
            claim = verify_execution_claim_integrity(
                MockFinalExecutionClaim.model_validate_json(claim_row["record_json"]),
                expected_op_id=op_id,
                expected_campaign_id=cid,
            )
            now_iso, clock_anomaly_reason = self._check_and_advance_clock_in_tx(
                conn,
                campaign_id=cid,
                now_dt=now_dt,
                min_monotonic_ts=(
                    ("execution_claim.claimed_at_utc", claim.claimed_at_utc),
                    ("execution_claim.heartbeat_at_utc", claim.heartbeat_at_utc),
                ),
            )
            if clock_anomaly_reason is None:
                if (
                    claim.claim_state != FinalExecutionClaimState.ACTIVE
                    or claim.operator_inactivity_confirmed
                    or not hmac.compare_digest(claim.owner_token, tok)
                    or claim.fencing_token != fencing_token
                ):
                    raise FinalExecutionOwnershipError(
                        f"Heartbeat rejected for stale/fenced execution claim on operation {op_id!r}"
                    )
                expires_iso = (now_dt + timedelta(seconds=ttl)).isoformat()
                pre = {
                    **claim.model_dump(mode="json", exclude={"claim_digest"}),
                    "heartbeat_at_utc": now_iso,
                    "lease_expires_at_utc": expires_iso,
                }
                updated_claim = verify_execution_claim_integrity(
                    MockFinalExecutionClaim.model_validate(
                        {**pre, "claim_digest": compute_execution_claim_digest(pre)}
                    ),
                    expected_op_id=op_id,
                    expected_campaign_id=cid,
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_execution_claims
                    SET heartbeat_at_utc = ?, lease_expires_at_utc = ?,
                        claim_digest = ?, record_json = ?, updated_at_utc = ?
                    WHERE evaluation_op_id = ? AND owner_token = ? AND fencing_token = ?;
                    """,
                    (
                        now_iso,
                        expires_iso,
                        updated_claim.claim_digest,
                        updated_claim.model_dump_json(),
                        now_iso,
                        op_id,
                        tok,
                        fencing_token,
                    ),
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_operations
                    SET heartbeat_at_utc = ?, lease_expires_at_utc = ?, updated_at_utc = ?
                    WHERE evaluation_op_id = ?;
                    """,
                    (now_iso, expires_iso, now_iso, op_id),
                )
        if clock_anomaly_reason is not None:
            raise ClockAnomalyError(clock_anomaly_reason)
        assert updated_claim is not None
        return updated_claim

    def confirm_execution_inactivity_atomically(
        self,
        *,
        operator_id: str,
        campaign_id: str,
        reason: str,
        evaluation_op_id: str | None = None,
        verified_worker_inactive: bool = False,
        now_utc: datetime | None = None,
    ) -> MockFinalExecutionClaim:
        """Operator-only explicit inactivity attestation that fences out active/stale RUNNING worker."""

        op_actor = validate_identifier(operator_id)
        cid = validate_identifier(campaign_id)
        clean_reason = reason.strip()
        if not clean_reason or len(clean_reason) > 256:
            raise FinalExecutionOwnershipError("Inactivity confirmation reason must be 1..256 chars")
        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)

        clock_anomaly_reason: str | None = None
        fenced_result: MockFinalExecutionClaim | None = None

        with self.backend.write_transaction() as conn:
            op_row = conn.execute(
                "SELECT * FROM synthetic_final_operations WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if op_row is None:
                raise FinalExecutionOwnershipError(f"No Phase 11 operation exists for campaign {cid!r}")
            op_id = str(op_row["evaluation_op_id"])
            if evaluation_op_id is not None and op_id != validate_identifier(evaluation_op_id):
                raise FinalExecutionOwnershipError(
                    f"evaluation_op_id mismatch ({evaluation_op_id!r} != {op_id!r})"
                )
            if op_row["execution_status"] != FinalEvaluationExecutionStatus.RUNNING.value:
                raise FinalExecutionOwnershipError(
                    f"Operation {op_id!r} is in state {op_row['execution_status']!r}, not RUNNING"
                )
            claim_row = conn.execute(
                "SELECT record_json FROM synthetic_final_execution_claims WHERE evaluation_op_id = ?;",
                (op_id,),
            ).fetchone()
            if claim_row is None:
                raise FinalExecutionOwnershipError(
                    f"Operation {op_id!r} is RUNNING without durable execution claim evidence; failing closed"
                )
            claim = verify_execution_claim_integrity(
                MockFinalExecutionClaim.model_validate_json(claim_row["record_json"]),
                expected_op_id=op_id,
                expected_campaign_id=cid,
            )
            now_iso, clock_anomaly_reason = self._check_and_advance_clock_in_tx(
                conn,
                campaign_id=cid,
                now_dt=now_dt,
                min_monotonic_ts=(
                    ("execution_claim.claimed_at_utc", claim.claimed_at_utc),
                    ("execution_claim.heartbeat_at_utc", claim.heartbeat_at_utc),
                ),
            )
            if clock_anomaly_reason is None:
                if claim.claim_state == FinalExecutionClaimState.FENCED_OUT and claim.operator_inactivity_confirmed:
                    return claim
                if claim.claim_state != FinalExecutionClaimState.ACTIVE:
                    raise FinalExecutionOwnershipError(
                        f"Execution claim for {op_id!r} is {claim.claim_state.value}, cannot fence"
                    )
                exp_dt = self._parse_utc(claim.lease_expires_at_utc, label="execution_claim.lease_expires_at_utc")
                if now_dt < exp_dt and not verified_worker_inactive:
                    raise FinalExecutionOwnershipError(
                        f"Operation {op_id!r} holds an active unexpired lease until {claim.lease_expires_at_utc}; "
                        "cannot confirm inactivity without verified_worker_inactive attestation or lease expiry"
                    )

                new_fencing = claim.fencing_token + 1
                pre = {
                    **claim.model_dump(mode="json", exclude={"claim_digest"}),
                    "fencing_token": new_fencing,
                    "claim_state": FinalExecutionClaimState.FENCED_OUT.value,
                    "operator_inactivity_confirmed": True,
                    "inactivity_confirmed_by": op_actor,
                    "inactivity_confirmed_at_utc": now_iso,
                    "inactivity_reason": clean_reason,
                }
                fenced_result = verify_execution_claim_integrity(
                    MockFinalExecutionClaim.model_validate(
                        {**pre, "claim_digest": compute_execution_claim_digest(pre)}
                    ),
                    expected_op_id=op_id,
                    expected_campaign_id=cid,
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_execution_claims
                    SET fencing_token = ?,
                        claim_state = 'FENCED_OUT',
                        operator_inactivity_confirmed = 1,
                        inactivity_confirmed_by = ?,
                        inactivity_confirmed_at_utc = ?,
                        inactivity_reason = ?,
                        claim_digest = ?,
                        record_json = ?,
                        updated_at_utc = ?
                    WHERE evaluation_op_id = ?;
                    """,
                    (
                        fenced_result.fencing_token,
                        op_actor,
                        now_iso,
                        clean_reason,
                        fenced_result.claim_digest,
                        fenced_result.model_dump_json(),
                        now_iso,
                        op_id,
                    ),
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_operations
                    SET active_owner_token = NULL,
                        fencing_token = ?,
                        claim_state = 'FENCED_OUT',
                        updated_at_utc = ?
                    WHERE evaluation_op_id = ?;
                    """,
                    (fenced_result.fencing_token, now_iso, op_id),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=None,
                    attempt=None,
                    event_type="SYNTHETIC_FINAL_INACTIVITY_CONFIRMED",
                    payload={
                        "evaluation_op_id": op_id,
                        "operator_id": op_actor,
                        "new_fencing_token": fenced_result.fencing_token,
                        "verified_worker_inactive": verified_worker_inactive,
                    },
                    created_at_utc=now_iso,
                )
        if clock_anomaly_reason is not None:
            raise ClockAnomalyError(clock_anomaly_reason)
        assert fenced_result is not None
        return fenced_result

    def persist_private_result_atomically(
        self,
        *,
        private_result: MockPrivateFinalEvaluationRecord,
        owner_token: str | None = None,
        fencing_token: int | None = None,
        allow_from_reserved: bool = False,
    ) -> MockPrivateFinalEvaluationRecord:
        """Atomically verify ownership/fencing & integrity chain, then persist private evidence (or quarantine on block)."""

        checked_priv = verify_private_result_integrity(private_result)
        cid = checked_priv.campaign_id
        op_id = checked_priv.evaluation_op_id
        now = utc_now_iso()
        quarantine_block_reason: str | None = None

        with self.backend.write_transaction() as conn:
            op_row = conn.execute(
                "SELECT * FROM synthetic_final_operations WHERE campaign_id = ? AND evaluation_op_id = ?;",
                (cid, op_id),
            ).fetchone()
            if op_row is None:
                raise FinalEvaluationError(f"Operation {op_id!r} missing")
            op_rec, claim = self._row_to_operation_and_claim_in_tx(conn, op_row, allow_legacy=False)
            assert isinstance(op_rec, MockFinalOperationRecord)
            req = op_rec.request
            res = op_rec.reservation
            checked_priv = verify_private_result_integrity(
                checked_priv, request=req, reservation=res
            )

            cur_status = op_rec.execution_status

            # Verify execution ownership & fencing BEFORE any result persistence or idempotent return
            if allow_from_reserved:
                if checked_priv.execution_status != FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN:
                    raise FinalExecutionOwnershipError(
                        "Reconciliation private persistence is restricted to INTERRUPTED_OR_UNKNOWN"
                    )
                if cur_status == FinalEvaluationExecutionStatus.RESERVED:
                    if int(op_row["invocation_count"]) != 0 or claim is not None:
                        raise FinalExecutionOwnershipError(
                            f"Operation {op_id!r} RESERVED row carries unexpected invocation or claim state"
                        )
                elif cur_status == FinalEvaluationExecutionStatus.RUNNING:
                    if claim is None:
                        raise FinalExecutionOwnershipError(
                            f"Operation {op_id!r} RUNNING lacks durable execution claim evidence; failing closed"
                        )
                    if (
                        claim.claim_state != FinalExecutionClaimState.FENCED_OUT
                        or not claim.operator_inactivity_confirmed
                    ):
                        raise FinalExecutionOwnershipError(
                            f"Cannot reconcile RUNNING operation {op_id!r} while execution claim is {claim.claim_state.value} "
                            "without operator inactivity confirmation"
                        )
                elif cur_status != FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN:
                    raise FinalEvaluationError(
                        f"Cannot reconcile operation {op_id!r} from status {cur_status.value}"
                    )
            else:
                if claim is None:
                    raise FinalExecutionOwnershipError(
                        f"Authoritative private result write for operation {op_id!r} requires valid persisted execution claim"
                    )
                if (
                    owner_token is None
                    or fencing_token is None
                    or type(fencing_token) is not int
                    or claim.claim_state != FinalExecutionClaimState.ACTIVE
                    or claim.operator_inactivity_confirmed
                    or not hmac.compare_digest(claim.owner_token, owner_token)
                    or claim.fencing_token != fencing_token
                    or op_row["active_owner_token"] != claim.owner_token
                    or int(op_row["fencing_token"] or 0) != claim.fencing_token
                ):
                    raise FinalExecutionOwnershipError(
                        f"Rejected stale or unauthorized execution claim for operation {op_id!r} "
                        f"(claim_state={claim.claim_state.value}, op_status={cur_status.value})"
                    )
                if cur_status != FinalEvaluationExecutionStatus.RUNNING:
                    raise FinalEvaluationError(
                        f"Cannot persist private result from operation status {cur_status.value}"
                    )

            existing_priv = conn.execute(
                "SELECT record_json FROM synthetic_final_private_results WHERE evaluation_op_id = ?;",
                (op_id,),
            ).fetchone()
            if existing_priv is not None:
                prior = MockPrivateFinalEvaluationRecord.model_validate_json(
                    existing_priv["record_json"]
                )
                prior = verify_private_result_integrity(prior, request=req, reservation=res)
                if hmac.compare_digest(prior.private_result_digest, checked_priv.private_result_digest):
                    return prior
                raise FinalProjectionError(
                    f"Conflicting private result rejected for operation {op_id!r}"
                )

            existing_dec = conn.execute(
                "SELECT 1 FROM synthetic_final_decisions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if existing_dec is not None:
                raise FinalProjectionError(f"Terminal decision already exists for campaign {cid!r}")

            _, freeze, _, _, auth, blocked = self._verify_authoritative_chain_in_tx(
                conn,
                campaign_id=cid,
                freeze_id=req.freeze_id,
                freeze_digest=req.freeze_digest,
                authorization_id=req.authorization_id,
                allow_integrity_blocked=True,
            )
            verify_evaluation_request_integrity(req, authorization=auth, freeze=freeze)

            if blocked:
                # Section 18: Quarantine non-operational diagnostic evidence privately and deny authoritative persistence!
                qid = f"fquar-{canonical_json_sha256({'op': op_id, 'dig': checked_priv.private_result_digest, 'ts': now})[:16]}"
                quarantine_block_reason = (
                    f"Campaign {cid!r} is integrity-blocked; private result quarantined non-operationally without approval publication"
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO synthetic_final_quarantined_evidence(
                        quarantine_id, evaluation_op_id, campaign_id, authorization_id,
                        freeze_id, reason, private_result_digest, record_json, quarantined_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        qid,
                        op_id,
                        cid,
                        checked_priv.authorization_id,
                        checked_priv.freeze_id,
                        quarantine_block_reason,
                        checked_priv.private_result_digest,
                        checked_priv.model_dump_json(),
                        now,
                    ),
                )
                if claim is not None and claim.claim_state == FinalExecutionClaimState.ACTIVE:
                    q_pre = {
                        **claim.model_dump(mode="json", exclude={"claim_digest"}),
                        "claim_state": FinalExecutionClaimState.INTERRUPTED.value,
                    }
                    q_claim = MockFinalExecutionClaim.model_validate(
                        {**q_pre, "claim_digest": compute_execution_claim_digest(q_pre)}
                    )
                    conn.execute(
                        """
                        UPDATE synthetic_final_execution_claims
                        SET claim_state = 'INTERRUPTED', claim_digest = ?, record_json = ?, updated_at_utc = ?
                        WHERE evaluation_op_id = ?;
                        """,
                        (q_claim.claim_digest, q_claim.model_dump_json(), now, op_id),
                    )
                conn.execute(
                    """
                    UPDATE synthetic_holdout_allowances
                    SET allowance_status = 'UNCERTAIN_LOCKED', updated_at_utc = ?
                    WHERE allowance_key = ?;
                    """,
                    (now, res.allowance_key),
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_operations
                    SET execution_status = 'FAILED',
                        active_owner_token = NULL,
                        claim_state = ?,
                        error_code = 'QUARANTINED_INTEGRITY_BLOCKED',
                        error_summary = 'Non-operational quarantine on integrity incident',
                        updated_at_utc = ?
                    WHERE evaluation_op_id = ?;
                    """,
                    (
                        FinalExecutionClaimState.INTERRUPTED.value if claim is not None else None,
                        now,
                        op_id,
                    ),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=checked_priv.selected_experiment_id,
                    attempt=checked_priv.selected_attempt,
                    event_type="SYNTHETIC_FINAL_EVIDENCE_QUARANTINED",
                    payload={"quarantine_id": qid, "evaluation_op_id": op_id},
                    created_at_utc=now,
                )
            else:
                allow_status = (
                    AllowanceStatus.UNCERTAIN_LOCKED.value
                    if checked_priv.execution_status == FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN
                    else AllowanceStatus.CONSUMED.value
                )
                if auth.authorization_state != FinalAuthorizationState.CONSUMED:
                    consumed_auth = auth.model_copy(
                        update={"authorization_state": FinalAuthorizationState.CONSUMED}
                    )
                    conn.execute(
                        """
                        UPDATE synthetic_final_authorizations
                        SET authorization_state = 'CONSUMED', record_json = ?, updated_at_utc = ?
                        WHERE authorization_id = ?;
                        """,
                        (consumed_auth.model_dump_json(), now, auth.authorization_id),
                    )

                next_claim_state: str | None = None
                if claim is not None:
                    next_claim_state = (
                        FinalExecutionClaimState.INTERRUPTED.value
                        if checked_priv.execution_status == FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN
                        else FinalExecutionClaimState.COMPLETED.value
                    )
                    upd_pre = {
                        **claim.model_dump(mode="json", exclude={"claim_digest"}),
                        "claim_state": next_claim_state,
                    }
                    upd_claim = MockFinalExecutionClaim.model_validate(
                        {**upd_pre, "claim_digest": compute_execution_claim_digest(upd_pre)}
                    )
                    conn.execute(
                        """
                        UPDATE synthetic_final_execution_claims
                        SET claim_state = ?, claim_digest = ?, record_json = ?, updated_at_utc = ?
                        WHERE evaluation_op_id = ?;
                        """,
                        (next_claim_state, upd_claim.claim_digest, upd_claim.model_dump_json(), now, op_id),
                    )

                conn.execute(
                    """
                    UPDATE synthetic_holdout_allowances
                    SET allowance_status = ?, updated_at_utc = ?
                    WHERE allowance_key = ?;
                    """,
                    (allow_status, now, res.allowance_key),
                )
                conn.execute(
                    """
                    UPDATE synthetic_final_operations
                    SET execution_status = ?,
                        active_owner_token = NULL,
                        claim_state = COALESCE(?, claim_state),
                        error_code = ?,
                        error_summary = ?,
                        updated_at_utc = ?
                    WHERE evaluation_op_id = ?;
                    """,
                    (
                        checked_priv.execution_status.value,
                        next_claim_state,
                        checked_priv.error_code,
                        checked_priv.error_summary,
                        now,
                        op_id,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO synthetic_final_private_results(
                        private_result_id, evaluation_op_id, campaign_id, authorization_id,
                        freeze_id, execution_status, verdict, private_result_digest,
                        record_json, created_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        checked_priv.private_result_id,
                        checked_priv.evaluation_op_id,
                        checked_priv.campaign_id,
                        checked_priv.authorization_id,
                        checked_priv.freeze_id,
                        checked_priv.execution_status.value,
                        checked_priv.verdict.value if checked_priv.verdict is not None else None,
                        checked_priv.private_result_digest,
                        checked_priv.model_dump_json(),
                        now,
                    ),
                )
                self.backend.append_event(
                    conn,
                    campaign_id=cid,
                    experiment_id=checked_priv.selected_experiment_id,
                    attempt=checked_priv.selected_attempt,
                    event_type="SYNTHETIC_FINAL_PRIVATE_RESULT_PERSISTED",
                    payload={
                        "private_result_id": checked_priv.private_result_id,
                        "evaluation_op_id": checked_priv.evaluation_op_id,
                        "execution_status": checked_priv.execution_status.value,
                        "verdict": checked_priv.verdict.value if checked_priv.verdict else None,
                    },
                    created_at_utc=now,
                )
        if quarantine_block_reason is not None:
            raise IntegrityIncidentError(quarantine_block_reason)
        return checked_priv

    def persist_public_projection_atomically(
        self,
        *,
        campaign_id: str,
    ) -> tuple[MockPublicFinalEvaluationResult, bool]:
        """Atomically verify integrity chain & private evidence inside tx and persist public projection."""

        cid = validate_identifier(campaign_id)
        now = utc_now_iso()

        with self.backend.write_transaction() as conn:
            priv_row = conn.execute(
                "SELECT record_json FROM synthetic_final_private_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if priv_row is None:
                raise FinalProjectionError(
                    f"Cannot project public final result without persisted private evidence for {cid!r}"
                )
            try:
                priv = verify_private_result_integrity(
                    MockPrivateFinalEvaluationRecord.model_validate_json(priv_row["record_json"])
                )
            except Exception as exc:
                self._record_integrity_block_in_tx(
                    conn,
                    campaign_id=cid,
                    reason=f"Private evaluation record corrupted ({type(exc).__name__})",
                    event_type="CORRUPTED_FINAL_PRIVATE_RESULT_DETECTED",
                    payload={"error_type": type(exc).__name__},
                    now=now,
                )
                raise FinalProjectionError(
                    f"Private evaluation record corrupted ({type(exc).__name__})"
                ) from exc

            _, freeze, _, _, auth, _ = self._verify_authoritative_chain_in_tx(
                conn,
                campaign_id=cid,
                freeze_id=priv.freeze_id,
                freeze_digest=priv.freeze_digest,
                authorization_id=priv.authorization_id,
                allow_integrity_blocked=False,
            )
            op_row = conn.execute(
                "SELECT * FROM synthetic_final_operations WHERE campaign_id = ? AND evaluation_op_id = ?;",
                (cid, priv.evaluation_op_id),
            ).fetchone()
            if op_row is None:
                raise FinalProjectionError(f"Operation {priv.evaluation_op_id!r} missing")
            op_rec, claim = self._row_to_operation_and_claim_in_tx(conn, op_row, allow_legacy=False)
            assert isinstance(op_rec, MockFinalOperationRecord)
            if priv.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(FinalExecutionClaimState.COMPLETED,),
                    require_claim=True,
                    require_inactivity_confirmed=False,
                    authorization=auth,
                    private_result=priv,
                )
            elif priv.execution_status == FinalEvaluationExecutionStatus.FAILED:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(
                        FinalExecutionClaimState.COMPLETED,
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op_rec.invocation_count == 1),
                    authorization=auth,
                    private_result=priv,
                )
            else:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op_rec.invocation_count == 1),
                    authorization=auth,
                    private_result=priv,
                )

            pub_row = conn.execute(
                "SELECT record_json FROM synthetic_final_public_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if pub_row is not None:
                prior_pub = MockPublicFinalEvaluationResult.model_validate_json(pub_row["record_json"])
                prior_pub = verify_public_result_integrity(prior_pub, private_result=priv)
                return prior_pub, False

            projected = project_public_result(priv, projected_at_utc=now)
            verify_public_result_integrity(projected, private_result=priv)
            conn.execute(
                """
                INSERT INTO synthetic_final_public_results(
                    public_result_id, evaluation_op_id, private_result_id, campaign_id,
                    freeze_id, execution_status, verdict, terminal_outcome,
                    private_result_digest, public_result_digest, record_json, created_at_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    projected.public_result_id,
                    projected.evaluation_op_id,
                    projected.private_result_id,
                    projected.campaign_id,
                    projected.freeze_id,
                    projected.execution_status.value,
                    projected.verdict.value if projected.verdict is not None else None,
                    projected.terminal_outcome.value,
                    projected.private_result_digest,
                    projected.public_result_digest,
                    projected.model_dump_json(),
                    now,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=projected.selected_experiment_id,
                attempt=projected.selected_attempt,
                event_type="SYNTHETIC_FINAL_PUBLIC_RESULT_PROJECTED",
                payload={
                    "public_result_id": projected.public_result_id,
                    "terminal_outcome": projected.terminal_outcome.value,
                    "public_result_digest": projected.public_result_digest,
                },
                created_at_utc=now,
            )
            return projected, True

    def persist_terminal_decision_atomically(
        self,
        *,
        campaign_id: str,
    ) -> tuple[MockFinalApprovalDecision, MockApprovedReference | None, bool]:
        """Atomically verify freeze + authorization + private + public result and persist terminal decision (+ MockApprovedReference if PASS)."""

        cid = validate_identifier(campaign_id)
        now = utc_now_iso()

        with self.backend.write_transaction() as conn:
            priv_row = conn.execute(
                "SELECT record_json FROM synthetic_final_private_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            pub_row = conn.execute(
                "SELECT record_json FROM synthetic_final_public_results WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            if priv_row is None or pub_row is None:
                raise FinalProjectionError(
                    f"Both private and public results are required prior to terminal decision for {cid!r}"
                )
            priv = verify_private_result_integrity(
                MockPrivateFinalEvaluationRecord.model_validate_json(priv_row["record_json"])
            )
            pub = verify_public_result_integrity(
                MockPublicFinalEvaluationResult.model_validate_json(pub_row["record_json"]),
                private_result=priv,
            )
            _, freeze, plan, sel, auth, _ = self._verify_authoritative_chain_in_tx(
                conn,
                campaign_id=cid,
                freeze_id=pub.freeze_id,
                freeze_digest=pub.freeze_digest,
                authorization_id=pub.authorization_id,
                allow_integrity_blocked=False,
            )
            op_row = conn.execute(
                "SELECT * FROM synthetic_final_operations WHERE campaign_id = ? AND evaluation_op_id = ?;",
                (cid, pub.evaluation_op_id),
            ).fetchone()
            if op_row is None:
                raise FinalProjectionError(f"Operation {pub.evaluation_op_id!r} missing")
            op_rec, claim = self._row_to_operation_and_claim_in_tx(conn, op_row, allow_legacy=False)
            assert isinstance(op_rec, MockFinalOperationRecord)
            if pub.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(FinalExecutionClaimState.COMPLETED,),
                    require_claim=True,
                    require_inactivity_confirmed=False,
                    authorization=auth,
                    private_result=priv,
                    public_result=pub,
                )
            elif pub.execution_status == FinalEvaluationExecutionStatus.FAILED:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(
                        FinalExecutionClaimState.COMPLETED,
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op_rec.invocation_count == 1),
                    authorization=auth,
                    private_result=priv,
                    public_result=pub,
                )
            else:
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(
                        FinalExecutionClaimState.INTERRUPTED,
                        FinalExecutionClaimState.FENCED_OUT,
                    ),
                    require_claim=(op_rec.invocation_count == 1),
                    authorization=auth,
                    private_result=priv,
                    public_result=pub,
                )

            existing_dec_row = conn.execute(
                "SELECT record_json FROM synthetic_final_decisions WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()
            existing_app_row = conn.execute(
                "SELECT record_json FROM mock_approved_references WHERE campaign_id = ?;",
                (cid,),
            ).fetchone()

            if existing_dec_row is not None:
                prior_dec = verify_decision_integrity(
                    MockFinalApprovalDecision.model_validate_json(existing_dec_row["record_json"])
                )
                prior_app = (
                    verify_operational_approval_lineage(
                        freeze=freeze,
                        plan=plan,
                        selection=sel,
                        authorization=auth,
                        private_result=priv,
                        public_result=pub,
                        decision=prior_dec,
                        approved_reference=MockApprovedReference.model_validate_json(existing_app_row["record_json"]),
                        operation=op_rec,
                        execution_claim=claim,
                    )
                    if existing_app_row is not None
                    else None
                )
                if prior_dec.public_result_digest != pub.public_result_digest:
                    raise FinalProjectionError("Persisted terminal decision disagrees with public result")
                return prior_dec, prior_app, False

            approved_ref: MockApprovedReference | None = None
            if pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED:
                approved_ref = build_mock_approved_reference(
                    freeze=freeze,
                    authorization=auth,
                    public_result=pub,
                    approved_at_utc=now,
                )
                verify_authoritative_execution_claim_binding(
                    claim=claim,
                    operation=op_rec,
                    allowed_claim_states=(FinalExecutionClaimState.COMPLETED,),
                    require_claim=True,
                    require_inactivity_confirmed=False,
                    authorization=auth,
                    private_result=priv,
                    public_result=pub,
                    approved_reference=approved_ref,
                )
                verify_approved_reference_integrity(
                    approved_ref, public_result=pub, authorization=auth, freeze=freeze
                )
                conn.execute(
                    """
                    INSERT INTO mock_approved_references(
                        approval_id, campaign_id, authorization_id, evaluation_op_id,
                        freeze_id, public_result_id, approval_digest, record_json, approved_at_utc
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        approved_ref.approval_id,
                        approved_ref.campaign_id,
                        approved_ref.authorization_id,
                        approved_ref.evaluation_op_id,
                        approved_ref.freeze_id,
                        approved_ref.public_result_id,
                        approved_ref.approval_digest,
                        approved_ref.model_dump_json(),
                        approved_ref.approved_at_utc,
                    ),
                )

            target_state = outcome_to_lifecycle_state(pub.terminal_outcome)
            validate_final_lifecycle_transition(
                FinalApprovalLifecycleState.MOCK_FINAL_RUNNING,
                target_state,
            )

            decision = build_final_approval_decision(
                freeze=freeze,
                public_result=pub,
                approved_reference=approved_ref,
                decided_at_utc=now,
            )
            conn.execute(
                """
                INSERT INTO synthetic_final_decisions(
                    decision_id, campaign_id, freeze_id, terminal_state, terminal_outcome,
                    evaluation_op_id, public_result_id, approval_id, decision_digest,
                    record_json, updated_at_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    decision.decision_id,
                    decision.campaign_id,
                    decision.freeze_id,
                    decision.terminal_state.value,
                    decision.terminal_outcome.value if decision.terminal_outcome else None,
                    decision.evaluation_op_id,
                    decision.public_result_id,
                    decision.approval_id,
                    decision.decision_digest,
                    decision.model_dump_json(),
                    now,
                ),
            )
            self.backend.append_event(
                conn,
                campaign_id=cid,
                experiment_id=freeze.selected_experiment_id,
                attempt=freeze.selected_attempt,
                event_type="SYNTHETIC_FINAL_DECISION_RECORDED",
                payload={
                    "decision_id": decision.decision_id,
                    "terminal_state": decision.terminal_state.value,
                    "terminal_outcome": decision.terminal_outcome.value if decision.terminal_outcome else None,
                    "approval_id": decision.approval_id,
                },
                created_at_utc=now,
            )
            return decision, approved_ref, True
