"""Explicit persisted-record compatibility models & trusted migration checks for Phase 11 V1 (1.5.0).

NOTE: Legacy compatibility applies ONLY when trusted SQLite migration metadata
(`migrated_from_version` + `legacy_1_5_0_inventory` digest verification) establishes that the row
originated prior to V2/V3 1.6.0. Current models remain strictly validated without optional lineage.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator, model_validator

from agent.errors import FinalProjectionError
from agent.final_approval.models import (
    FINAL_AUTHORIZATION_SCHEMA_VERSION,
    FINAL_EVALUATION_REQUEST_SCHEMA_VERSION,
    FINAL_RESERVATION_SCHEMA_VERSION,
    FinalAuthorizationState,
    FinalEvaluationExecutionStatus,
    MOCK_APPROVED_REFERENCE_SCHEMA_VERSION,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_approved_reference_digest,
    compute_authorization_digest,
    compute_final_request_digest,
    compute_final_reservation_digest,
)
from agent.selection.models import canonical_json_sha256
from shared.validators import validate_attempt, validate_identifier, validate_sha256

LEGACY_V1_ORIGIN_TAG: Final[str] = "LEGACY_V1_1_5_0_UNVERIFIED"
LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG: Final[str] = "LEGACY_V1_1_5_0_V2_MIGRATED_NO_INVENTORY"

_LEGACY_V1_AUTH_INTENT_FIELDS: tuple[str, ...] = (
    "synthetic_contract_version",
    "authorization_schema_version",
    "execution_mode",
    "synthetic",
    "production_approved",
    "clinical_approved",
    "final_evaluation_authorized",
    "final_evaluation_performed",
    "synthetic_final_authorized",
    "campaign_id",
    "freeze_id",
    "freeze_digest",
    "freeze_intent_digest",
    "selected_experiment_id",
    "selected_model_type",
    "selected_attempt",
    "selected_experiment_signature",
    "selected_artifact_id",
    "artifact_sha256",
    "provenance_sha256",
    "baseline_experiment_id",
    "baseline_model_type",
    "baseline_attempt",
    "baseline_experiment_signature",
    "baseline_artifact_id",
    "baseline_artifact_sha256",
    "baseline_provenance_sha256",
    "dataset_fingerprint",
    "split_manifest_id",
    "handover_package_id",
    "handover_digest",
    "closure_id",
    "evaluation_plan_id",
    "plan_digest",
    "evidence_set_id",
    "evidence_set_digest",
    "selection_id",
    "selection_digest",
    "synthetic_holdout_id",
    "allowance_key",
    "allowance_namespace_digest",
    "synthetic_final_protocol_version",
    "synthetic_final_policy_version",
    "operator_id",
)


class _StrictLegacyV1Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


def compute_legacy_v1_allowance_key(synthetic_holdout_id: str) -> str:
    hid = validate_identifier(synthetic_holdout_id)
    return f"allow-{canonical_json_sha256({'synthetic_holdout_id': hid.casefold()})[:24]}"


def compute_legacy_v1_allowance_namespace_digest(
    *,
    synthetic_holdout_id: str,
    dataset_fingerprint: str,
    split_manifest_id: str,
    synthetic_final_protocol_version: str,
    synthetic_final_policy_version: str,
) -> str:
    return canonical_json_sha256(
        {
            "synthetic_holdout_id": validate_identifier(synthetic_holdout_id).casefold(),
            "dataset_fingerprint": validate_sha256(dataset_fingerprint),
            "split_manifest_id": validate_sha256(split_manifest_id),
            "synthetic_final_protocol_version": synthetic_final_protocol_version,
            "synthetic_final_policy_version": synthetic_final_policy_version,
        }
    )


def compute_legacy_v1_authorization_intent_digest(payload: BaseModel | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    return canonical_json_sha256({k: data[k] for k in _LEGACY_V1_AUTH_INTENT_FIELDS})


class LegacyMockFinalAuthorization(_StrictLegacyV1Model):
    """Exact Phase 11 V1 (1.5.0) persisted authorization structure (explicitly unverified lineage)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    authorization_schema_version: Literal["1.0.0"] = FINAL_AUTHORIZATION_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True

    authorization_id: StrictStr
    campaign_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    freeze_intent_digest: StrictStr
    selected_experiment_id: StrictStr
    selected_model_type: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    selected_experiment_signature: StrictStr
    selected_artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr

    baseline_experiment_id: StrictStr
    baseline_model_type: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_experiment_signature: StrictStr
    baseline_artifact_id: StrictStr
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr

    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    handover_package_id: StrictStr
    handover_digest: StrictStr
    closure_id: StrictStr
    evaluation_plan_id: StrictStr
    plan_digest: StrictStr
    evidence_set_id: StrictStr
    evidence_set_digest: StrictStr
    selection_id: StrictStr
    selection_digest: StrictStr

    synthetic_holdout_id: StrictStr
    allowance_key: StrictStr
    allowance_namespace_digest: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    operator_id: StrictStr
    authorized_at_utc: StrictStr

    authorization_state: FinalAuthorizationState = FinalAuthorizationState.ISSUED
    revoked_at_utc: StrictStr | None = None
    revocation_reason: StrictStr | None = None

    authorization_intent_digest: StrictStr
    authorization_digest: StrictStr

    @property
    def canonical_holdout_id(self) -> None:
        return None

    @property
    def synthetic_dataset_lineage(self) -> None:
        return None

    @property
    def historical_unverified(self) -> bool:
        return True

    @field_validator(
        "authorization_id",
        "campaign_id",
        "freeze_id",
        "selected_experiment_id",
        "selected_artifact_id",
        "baseline_experiment_id",
        "baseline_artifact_id",
        "handover_package_id",
        "closure_id",
        "evaluation_plan_id",
        "evidence_set_id",
        "selection_id",
        "synthetic_holdout_id",
        "allowance_key",
        "operator_id",
    )
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("selected_attempt", "baseline_attempt")
    @classmethod
    def _check_attempts(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator(
        "freeze_digest",
        "freeze_intent_digest",
        "selected_experiment_signature",
        "artifact_sha256",
        "provenance_sha256",
        "baseline_experiment_signature",
        "baseline_artifact_sha256",
        "baseline_provenance_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "handover_digest",
        "plan_digest",
        "evidence_set_digest",
        "selection_digest",
        "allowance_namespace_digest",
        "authorization_intent_digest",
        "authorization_digest",
    )
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)


class LegacyMockFinalEvaluationRequest(_StrictLegacyV1Model):
    """Exact Phase 11 V1 (1.5.0) persisted request structure."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    request_schema_version: Literal["1.0.0"] = FINAL_EVALUATION_REQUEST_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True

    authorization_id: StrictStr
    campaign_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    selected_experiment_id: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    selected_artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    baseline_experiment_id: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_artifact_id: StrictStr
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    handover_digest: StrictStr
    plan_digest: StrictStr
    evidence_set_digest: StrictStr
    selection_digest: StrictStr
    synthetic_holdout_id: StrictStr
    allowance_key: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    request_digest: StrictStr

    @property
    def historical_unverified(self) -> bool:
        return True


class LegacyMockFinalEvaluationReservation(_StrictLegacyV1Model):
    """Exact Phase 11 V1 (1.5.0) persisted reservation structure."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    reservation_schema_version: Literal["1.0.0"] = FINAL_RESERVATION_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True

    evaluation_op_id: StrictStr
    allowance_key: StrictStr
    authorization_id: StrictStr
    campaign_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    synthetic_holdout_id: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    request_digest: StrictStr
    reserved_at_utc: StrictStr
    reservation_digest: StrictStr

    @property
    def historical_unverified(self) -> bool:
        return True


class LegacyMockFinalOperationRecord(_StrictLegacyV1Model):
    """Compatibility projection of an unverified historical V1 (1.5.0) operation."""

    evaluation_op_id: StrictStr
    campaign_id: StrictStr
    authorization_id: StrictStr
    allowance_key: StrictStr
    freeze_id: StrictStr
    execution_status: FinalEvaluationExecutionStatus
    invocation_count: StrictInt = Field(ge=0, le=1)
    request: LegacyMockFinalEvaluationRequest
    reservation: LegacyMockFinalEvaluationReservation
    error_code: StrictStr | None = None
    error_summary: StrictStr | None = None
    created_at_utc: StrictStr
    updated_at_utc: StrictStr
    historical_unverified: Literal[True] = True
    origin_tag: Literal[
        "LEGACY_V1_1_5_0_UNVERIFIED",
        "LEGACY_V1_1_5_0_V2_MIGRATED_NO_INVENTORY",
    ] = LEGACY_V1_ORIGIN_TAG

    @property
    def execution_claim(self) -> None:
        return None


class LegacyMockApprovedReference(_StrictLegacyV1Model):
    """Exact Phase 11 V1 (1.5.0) persisted MockApprovedReference structure (NEVER operationally usable)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    approval_schema_version: Literal["1.0.0"] = MOCK_APPROVED_REFERENCE_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True
    synthetic_final_execution_completed: Literal[True] = True

    approval_id: StrictStr
    campaign_id: StrictStr
    authorization_id: StrictStr
    evaluation_op_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr

    selected_experiment_id: StrictStr
    selected_model_type: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    selected_artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr

    baseline_experiment_id: StrictStr
    baseline_model_type: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_artifact_id: StrictStr
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr

    public_result_id: StrictStr
    public_result_digest: StrictStr
    synthetic_holdout_id: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    terminal_outcome: StrictStr
    approved_at_utc: StrictStr
    approval_digest: StrictStr

    @property
    def historical_unverified(self) -> bool:
        return True

    @property
    def canonical_holdout_id(self) -> None:
        return None

    @property
    def synthetic_dataset_lineage(self) -> None:
        return None


def _sha256_text(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def verify_legacy_v1_authorization_integrity(raw_json: str) -> LegacyMockFinalAuthorization:
    """Parse and verify original V1 (1.5.0) authorization JSON and SHA-256 digests without fabrication."""

    auth = LegacyMockFinalAuthorization.model_validate_json(raw_json)
    exp_key = compute_legacy_v1_allowance_key(auth.synthetic_holdout_id)
    if auth.allowance_key != exp_key:
        raise FinalProjectionError("Legacy V1 authorization allowance_key mismatch")
    exp_ns = compute_legacy_v1_allowance_namespace_digest(
        synthetic_holdout_id=auth.synthetic_holdout_id,
        dataset_fingerprint=auth.dataset_fingerprint,
        split_manifest_id=auth.split_manifest_id,
        synthetic_final_protocol_version=auth.synthetic_final_protocol_version,
        synthetic_final_policy_version=auth.synthetic_final_policy_version,
    )
    if not hmac.compare_digest(exp_ns, auth.allowance_namespace_digest):
        raise FinalProjectionError("Legacy V1 authorization allowance_namespace_digest tampered")
    exp_intent = compute_legacy_v1_authorization_intent_digest(auth)
    if not hmac.compare_digest(exp_intent, auth.authorization_intent_digest):
        raise FinalProjectionError("Legacy V1 authorization intent_digest tampered")
    exp_digest = compute_authorization_digest(auth)
    if not hmac.compare_digest(exp_digest, auth.authorization_digest):
        raise FinalProjectionError("Legacy V1 authorization_digest tampered")
    return auth


def verify_legacy_v1_operation_integrity(
    request_json: str, reservation_json: str
) -> tuple[LegacyMockFinalEvaluationRequest, LegacyMockFinalEvaluationReservation]:
    """Parse and verify original V1 (1.5.0) request/reservation JSON and V1 SHA-256 digests."""

    req = LegacyMockFinalEvaluationRequest.model_validate_json(request_json)
    if not hmac.compare_digest(compute_final_request_digest(req), req.request_digest):
        raise FinalProjectionError("Legacy V1 request_digest tampered")
    res = LegacyMockFinalEvaluationReservation.model_validate_json(reservation_json)
    if not hmac.compare_digest(compute_final_reservation_digest(res), res.reservation_digest):
        raise FinalProjectionError("Legacy V1 reservation_digest tampered")
    if res.request_digest != req.request_digest or res.authorization_id != req.authorization_id:
        raise FinalProjectionError("Legacy V1 reservation disagrees with request")
    return req, res


def verify_legacy_v1_approved_reference_integrity(raw_json: str) -> LegacyMockApprovedReference:
    """Parse and verify original V1 (1.5.0) approved-reference JSON and V1 SHA-256 digest."""

    app = LegacyMockApprovedReference.model_validate_json(raw_json)
    if not hmac.compare_digest(compute_approved_reference_digest(app), app.approval_digest):
        raise FinalProjectionError("Legacy V1 approval_digest tampered")
    return app


def has_trusted_legacy_1_5_0_migration_evidence(
    conn: sqlite3.Connection,
    *,
    category: Literal["authorizations", "operations", "approved_references"],
    record_id: str,
    raw_json: str | None = None,
    request_json: str | None = None,
    reservation_json: str | None = None,
) -> bool:
    """Return True ONLY if trusted persisted migration inventory proves record is an unmodified V1 (1.5.0) row."""

    meta = {
        row["key"]: row["value"]
        for row in conn.execute(
            "SELECT key, value FROM schema_metadata WHERE key IN ('migrated_from_version', 'legacy_1_5_0_inventory');"
        ).fetchall()
    }
    if meta.get("migrated_from_version") not in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"):
        return False
    inv_raw = meta.get("legacy_1_5_0_inventory")
    if not inv_raw:
        return False
    try:
        inv = json.loads(inv_raw)
    except Exception:
        return False
    bucket = inv.get(category)
    if not isinstance(bucket, dict) or record_id not in bucket:
        return False
    entry = bucket[record_id]
    if not isinstance(entry, dict):
        return False

    if category == "operations":
        if request_json is None or reservation_json is None:
            return False
        return (
            entry.get("request_sha256") == _sha256_text(request_json)
            and entry.get("reservation_sha256") == _sha256_text(reservation_json)
        )
    if raw_json is None:
        return False
    return entry.get("record_sha256") == _sha256_text(raw_json)


def _is_prior_v2_migration_without_inventory(conn: sqlite3.Connection) -> bool:
    """Return True ONLY when schema_metadata indicates prior 1.5.0->1.6.0 migration with NO inventory key."""

    meta = {
        row["key"]: row["value"]
        for row in conn.execute(
            "SELECT key, value FROM schema_metadata WHERE key IN ('migrated_from_version', 'migration_mode', 'legacy_1_5_0_inventory');"
        ).fetchall()
    }
    if "legacy_1_5_0_inventory" in meta:
        return False
    from_ver = meta.get("migrated_from_version")
    if from_ver not in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"):
        return False
    return meta.get("migration_mode") == f"explicit_{from_ver}_to_1.6.0_preserve_rows"


def _allowance_is_unverified_legacy(conn: sqlite3.Connection, allowance_key: str) -> tuple[bool, bool]:
    """Return (row_exists, is_strictly_unverified_legacy_1_5_0_row)."""

    arow = conn.execute(
        """
        SELECT historical_unverified, canonical_holdout_id, synthetic_dataset_lineage
        FROM synthetic_holdout_allowances
        WHERE allowance_key = ?;
        """,
        (allowance_key,),
    ).fetchone()
    if arow is None:
        return False, False
    is_legacy = (
        int(arow["historical_unverified"] or 0) == 1
        and arow["canonical_holdout_id"] is None
        and arow["synthetic_dataset_lineage"] is None
    )
    return True, is_legacy


def classify_legacy_v1_record_origin(
    conn: sqlite3.Connection,
    *,
    category: Literal["authorizations", "operations", "approved_references"],
    record_id: str,
    raw_json: str | None = None,
    request_json: str | None = None,
    reservation_json: str | None = None,
) -> Literal[
    "LEGACY_V1_1_5_0_UNVERIFIED",
    "LEGACY_V1_1_5_0_V2_MIGRATED_NO_INVENTORY",
] | None:
    """Classify unmodified V1 (1.5.0) record origin strictly without fabricating inventory or authority.

    Returns:
      - `LEGACY_V1_1_5_0_UNVERIFIED` when migration-time `legacy_1_5_0_inventory` matches exact raw SHA-256.
      - `LEGACY_V1_1_5_0_V2_MIGRATED_NO_INVENTORY` ONLY when `legacy_1_5_0_inventory` key is absent from a
        prior `1.5.0 -> 1.6.0` migration AND row structure + allowance flags match pre-V3 V2-migrated state.
      - `None` otherwise (current 1.6.0 validation applies strictly, failing closed on missing fields).
    """

    if has_trusted_legacy_1_5_0_migration_evidence(
        conn,
        category=category,
        record_id=record_id,
        raw_json=raw_json,
        request_json=request_json,
        reservation_json=reservation_json,
    ):
        return LEGACY_V1_ORIGIN_TAG

    if not _is_prior_v2_migration_without_inventory(conn):
        return None

    try:
        if category == "operations":
            if request_json is None or reservation_json is None:
                return None
            req_d = json.loads(request_json)
            res_d = json.loads(reservation_json)
            if not isinstance(req_d, dict) or not isinstance(res_d, dict):
                return None
            if (
                "canonical_holdout_id" in req_d
                or "synthetic_dataset_lineage" in req_d
                or "canonical_holdout_id" in res_d
                or "synthetic_dataset_lineage" in res_d
            ):
                return None
            allow_key = str(res_d.get("allowance_key", ""))
            exists, is_legacy_allow = _allowance_is_unverified_legacy(conn, allow_key)
            if not (exists and is_legacy_allow):
                return None
            return LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG

        if raw_json is None:
            return None
        obj = json.loads(raw_json)
        if not isinstance(obj, dict):
            return None
        if "canonical_holdout_id" in obj or "synthetic_dataset_lineage" in obj:
            return None

        if category == "authorizations":
            allow_key = str(obj.get("allowance_key", ""))
            exists, is_legacy_allow = _allowance_is_unverified_legacy(conn, allow_key)
            if exists:
                return LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG if is_legacy_allow else None
            # Unreserved V1 ISSUED/REVOKED authorization has no allowance row yet
            auth_state = obj.get("authorization_state")
            if auth_state not in ("ISSUED", "REVOKED"):
                return None
            op_row = conn.execute(
                "SELECT 1 FROM synthetic_final_operations WHERE authorization_id = ?;",
                (record_id,),
            ).fetchone()
            return LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG if op_row is None else None

        if category == "approved_references":
            aid = str(obj.get("authorization_id", ""))
            if not aid:
                return None
            arow = conn.execute(
                "SELECT record_json FROM synthetic_final_authorizations WHERE authorization_id = ?;",
                (aid,),
            ).fetchone()
            if arow is None:
                return None
            a_origin = classify_legacy_v1_record_origin(
                conn,
                category="authorizations",
                record_id=aid,
                raw_json=str(arow["record_json"]),
            )
            return LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG if a_origin is not None else None
    except Exception:
        return None
    return None
