"""Phase 11 Agent-local synthetic independent final approval models and canonical digests.

NOTE: All contracts in this module are strictly mock/synthetic Phase 11 representations
owned by Member 2. They are NOT authoritative Member 3 Judge schemas, do NOT modify
`shared/schemas.py`, and do NOT confer production approval, clinical approval, or
restricted dataset access.
"""

from __future__ import annotations

from enum import Enum
import hashlib
import json
import re
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from agent.errors import FinalProjectionError
from agent.selection.models import canonical_json_sha256
from shared.validators import validate_attempt, validate_finite_number, validate_identifier, validate_sha256

SYNTHETIC_FINAL_CONTRACT_VERSION: Final[str] = "1.0.0-synthetic"
FINAL_AUTHORIZATION_SCHEMA_VERSION: Final[str] = "1.0.0"
FINAL_EVALUATION_REQUEST_SCHEMA_VERSION: Final[str] = "1.0.0"
FINAL_RESERVATION_SCHEMA_VERSION: Final[str] = "1.0.0"
FINAL_PRIVATE_RESULT_SCHEMA_VERSION: Final[str] = "1.0.0"
FINAL_PUBLIC_RESULT_SCHEMA_VERSION: Final[str] = "1.0.0"
MOCK_APPROVED_REFERENCE_SCHEMA_VERSION: Final[str] = "1.0.0"
FINAL_DECISION_SCHEMA_VERSION: Final[str] = "1.0.0"

SYNTHETIC_HOLDOUT_ID_DEFAULT: Final[str] = "mock-holdout-ckd-v2-001"
SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT: Final[str] = hashlib.sha256(
    b"ckd-agent-loop:synthetic-holdout-lineage:ckd-v2-001"
).hexdigest()
SYNTHETIC_FINAL_PROTOCOL_VERSION: Final[str] = "mock-v2-final-eval-1.0"
SYNTHETIC_FINAL_POLICY_VERSION: Final[str] = "phase11-mock-final-policy-1.0"
DEFAULT_EXECUTION_LEASE_TTL_SECONDS: Final[int] = 60

_FEEDBACK_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,79}$")
_AUDIT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")
_FORBIDDEN_PUBLIC_TOKENS: tuple[str, ...] = (
    "auroc",
    "pr_auc",
    "brier",
    "sensitivity",
    "specificity",
    "traceback",
    "exception",
    "c:\\",
    "c:/",
    "/users/",
    "/etc/",
    "patient_id",
    "secret",
    "token",
    "password",
)


def compute_holdout_allowance_key(
    canonical_holdout_id: str,
    *,
    synthetic_dataset_lineage: str = SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
) -> str:
    """Derive canonical global allowance key from trusted canonical holdout identity & dataset lineage.

    Protocol/policy renaming, development split changes, or campaign_id changes cannot alter this key
    for a registered protected synthetic holdout identity.
    """

    hid = validate_identifier(canonical_holdout_id)
    lineage = validate_sha256(synthetic_dataset_lineage)
    digest = canonical_json_sha256(
        {
            "canonical_holdout_id": hid.casefold(),
            "synthetic_dataset_lineage": lineage,
        }
    )
    return f"allow-{digest[:24]}"


def compute_allowance_namespace_digest(
    *,
    synthetic_holdout_id: str,
    dataset_fingerprint: str,
    split_manifest_id: str,
    synthetic_final_protocol_version: str,
    synthetic_final_policy_version: str,
    canonical_holdout_id: str | None = None,
    synthetic_dataset_lineage: str = SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
) -> str:
    """Compute contextual namespace digest recorded alongside global holdout allowance."""

    canon_id = validate_identifier(canonical_holdout_id or synthetic_holdout_id)
    return canonical_json_sha256(
        {
            "canonical_holdout_id": canon_id.casefold(),
            "synthetic_dataset_lineage": validate_sha256(synthetic_dataset_lineage),
            "synthetic_holdout_id": validate_identifier(synthetic_holdout_id).casefold(),
            "dataset_fingerprint": validate_sha256(dataset_fingerprint),
            "split_manifest_id": validate_sha256(split_manifest_id),
            "synthetic_final_protocol_version": synthetic_final_protocol_version,
            "synthetic_final_policy_version": synthetic_final_policy_version,
        }
    )


class FinalAuthorizationState(str, Enum):
    """Durable lifecycle state of an independent synthetic final authorization."""

    ISSUED = "ISSUED"
    RESERVED = "RESERVED"
    CONSUMED = "CONSUMED"
    REVOKED = "REVOKED"


class AllowanceStatus(str, Enum):
    """Durable state of a protected synthetic holdout one-time allowance."""

    RESERVED = "RESERVED"
    CONSUMED = "CONSUMED"
    UNCERTAIN_LOCKED = "UNCERTAIN_LOCKED"


class FinalEvaluationExecutionStatus(str, Enum):
    """Execution lifecycle status for a reserved synthetic final evaluation operation."""

    RESERVED = "RESERVED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    INTERRUPTED_OR_UNKNOWN = "INTERRUPTED_OR_UNKNOWN"


TERMINAL_EVAL_EXECUTION_STATUSES: frozenset[FinalEvaluationExecutionStatus] = frozenset({
    FinalEvaluationExecutionStatus.COMPLETED,
    FinalEvaluationExecutionStatus.FAILED,
    FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN,
})


class FinalEvaluationVerdict(str, Enum):
    """Synthetic scientific final verdict produced only when execution status is COMPLETED."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class FinalApprovalOutcome(str, Enum):
    """Explicit public mock final approval outcomes (Section 23)."""

    MOCK_FINAL_APPROVED = "MOCK_FINAL_APPROVED"
    MOCK_FINAL_REJECTED = "MOCK_FINAL_REJECTED"
    MOCK_FINAL_INCONCLUSIVE = "MOCK_FINAL_INCONCLUSIVE"
    MOCK_FINAL_FAILED = "MOCK_FINAL_FAILED"
    MOCK_FINAL_UNKNOWN = "MOCK_FINAL_UNKNOWN"


class FinalApprovalLifecycleState(str, Enum):
    """Explicit Agent terminal lifecycle state machine for Phase 11 (Section 26)."""

    FROZEN_AWAITING_AUTHORIZATION = "FROZEN_AWAITING_AUTHORIZATION"
    MOCK_AUTHORIZED = "MOCK_AUTHORIZED"
    MOCK_FINAL_RESERVED = "MOCK_FINAL_RESERVED"
    MOCK_FINAL_RUNNING = "MOCK_FINAL_RUNNING"
    MOCK_FINAL_APPROVED = "MOCK_FINAL_APPROVED"
    MOCK_FINAL_REJECTED = "MOCK_FINAL_REJECTED"
    MOCK_FINAL_INCONCLUSIVE = "MOCK_FINAL_INCONCLUSIVE"
    MOCK_FINAL_FAILED = "MOCK_FINAL_FAILED"
    MOCK_FINAL_UNKNOWN = "MOCK_FINAL_UNKNOWN"
    MOCK_FINAL_INTEGRITY_INVALIDATED = "MOCK_FINAL_INTEGRITY_INVALIDATED"


class ApprovalUsabilityStatus(str, Enum):
    """Operational approval usability distinct from preserved historical verdict."""

    NOT_APPLICABLE = "NOT_APPLICABLE"
    USABLE_MOCK_APPROVED = "USABLE_MOCK_APPROVED"
    INVALIDATED_INTEGRITY_BLOCKED = "INVALIDATED_INTEGRITY_BLOCKED"
    INVALIDATED_TAMPERED_LINEAGE = "INVALIDATED_TAMPERED_LINEAGE"
    HISTORICAL_UNVERIFIED_DENIED = "HISTORICAL_UNVERIFIED_DENIED"


class FinalExecutionClaimState(str, Enum):
    """Durable execution ownership & lease/fencing state for RUNNING final evaluations."""

    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"
    FENCED_OUT = "FENCED_OUT"
    COMPLETED = "COMPLETED"
    INTERRUPTED = "INTERRUPTED"


TERMINAL_FINAL_LIFECYCLE_STATES: frozenset[FinalApprovalLifecycleState] = frozenset({
    FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
    FinalApprovalLifecycleState.MOCK_FINAL_REJECTED,
    FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE,
    FinalApprovalLifecycleState.MOCK_FINAL_FAILED,
    FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
    FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED,
})


class FinalEvaluatorScenario(str, Enum):
    """Deterministic scenarios supported by isolated MockFinalEvaluator (Section 19)."""

    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    CONTROLLED_EXECUTION_FAILURE = "controlled_execution_failure"
    INTERRUPTED_OR_UNKNOWN = "interrupted_or_unknown"


class _StrictFinalModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


def _check_feedback_codes(codes: tuple[str, ...]) -> tuple[str, ...]:
    if not codes:
        raise ValueError("feedback_codes must contain at least one code")
    for c in codes:
        if not _FEEDBACK_CODE_RE.fullmatch(c):
            raise ValueError(f"Invalid controlled feedback code {c!r}")
        low = c.lower()
        if any(tok in low for tok in ("auroc", "brier", "pr_auc", "sensitivity", "specificity")):
            raise FinalProjectionError(f"Metric identifier prohibited in feedback code {c!r}")
    return codes


def _check_audit_ref(value: str) -> str:
    if not _AUDIT_REF_RE.fullmatch(value):
        raise ValueError(f"Invalid audit_ref format: {value!r}")
    low = value.lower()
    if any(tok in low for tok in _FORBIDDEN_PUBLIC_TOKENS):
        raise FinalProjectionError(f"Forbidden token inside audit_ref: {value!r}")
    return value


def _check_protocol_label(value: str, *, field_name: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}", value):
        raise ValueError(f"Invalid protocol/policy label {field_name}: {value!r}")
    return value


_AUTH_INTENT_FIELDS: tuple[str, ...] = (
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
    "canonical_holdout_id",
    "synthetic_dataset_lineage",
    "synthetic_holdout_id",
    "allowance_key",
    "allowance_namespace_digest",
    "synthetic_final_protocol_version",
    "synthetic_final_policy_version",
    "operator_id",
)


class MockFinalAuthorization(_StrictFinalModel):
    """Independent operator-issued synthetic authorization bound to verified freeze & holdout allowance."""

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
    canonical_holdout_id: StrictStr
    synthetic_dataset_lineage: StrictStr
    allowance_key: StrictStr
    allowance_namespace_digest: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    operator_id: StrictStr
    authorized_at_utc: StrictStr

    # Lifecycle fields persisted in DB column/envelope without altering issued authorization_digest
    authorization_state: FinalAuthorizationState = FinalAuthorizationState.ISSUED
    revoked_at_utc: StrictStr | None = None
    revocation_reason: StrictStr | None = None

    authorization_intent_digest: StrictStr
    authorization_digest: StrictStr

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
        "canonical_holdout_id",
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

    @field_validator("synthetic_final_protocol_version", "synthetic_final_policy_version")
    @classmethod
    def _check_protocols(cls, value: str, info) -> str:
        return _check_protocol_label(value, field_name=info.field_name)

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
        "synthetic_dataset_lineage",
        "allowance_namespace_digest",
        "authorization_intent_digest",
        "authorization_digest",
    )
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)

    @model_validator(mode="after")
    def _check_invariants(self) -> MockFinalAuthorization:
        if self.selected_experiment_id == self.baseline_experiment_id:
            raise ValueError("selected_experiment_id cannot equal baseline_experiment_id")
        if self.selected_model_type == "dummy_prior":
            raise ValueError("dummy_prior cannot be authorized as final champion")
        if self.authorization_state == FinalAuthorizationState.REVOKED and not self.revoked_at_utc:
            raise ValueError("REVOKED authorization must include revoked_at_utc")
        return self


def compute_authorization_intent_digest(payload: MockFinalAuthorization | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    subset = {k: data[k] for k in _AUTH_INTENT_FIELDS}
    return canonical_json_sha256(subset)


def compute_authorization_digest(payload: MockFinalAuthorization | dict[str, Any]) -> str:
    """Compute immutable issued authorization digest excluding mutable lifecycle transition fields."""

    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    for excluded in ("authorization_digest", "authorization_state", "revoked_at_utc", "revocation_reason"):
        data.pop(excluded, None)
    return canonical_json_sha256(data)


class SyntheticHoldoutSpec(_StrictFinalModel):
    """Operator-controlled trusted synthetic holdout registration bound to dataset lineage."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    canonical_holdout_id: StrictStr
    synthetic_dataset_lineage: StrictStr
    expected_dataset_fingerprint: StrictStr
    registered_aliases: tuple[StrictStr, ...] = ()
    registered_by_operator_id: StrictStr
    immutable: Literal[True] = True
    created_at_utc: StrictStr
    registration_digest: StrictStr

    @field_validator("canonical_holdout_id", "registered_by_operator_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("registered_aliases")
    @classmethod
    def _check_aliases(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for alias in value:
            checked = validate_identifier(alias)
            cf = checked.casefold()
            if cf in seen:
                raise ValueError(f"Duplicate holdout alias {checked!r}")
            seen.add(cf)
            out.append(checked)
        return tuple(out)

    @field_validator("synthetic_dataset_lineage", "expected_dataset_fingerprint", "registration_digest")
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)


def compute_holdout_registration_digest(payload: SyntheticHoldoutSpec | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("registration_digest", None)
    return canonical_json_sha256(data)


class MockHoldoutAllowanceRecord(_StrictFinalModel):
    """Durable protected synthetic holdout one-time allowance ledger row."""

    allowance_key: StrictStr
    synthetic_holdout_id: StrictStr
    canonical_holdout_id: StrictStr | None = None
    synthetic_dataset_lineage: StrictStr | None = None
    historical_unverified: StrictBool = False
    allowance_namespace_digest: StrictStr
    allowance_status: AllowanceStatus
    campaign_id: StrictStr
    authorization_id: StrictStr
    evaluation_op_id: StrictStr
    request_digest: StrictStr
    frozen_champion_digest: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    created_at_utc: StrictStr
    updated_at_utc: StrictStr


class MockFinalEvaluationRequest(_StrictFinalModel):
    """Narrow request passed across authorization -> reservation -> isolated mock evaluator boundary."""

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
    canonical_holdout_id: StrictStr
    synthetic_dataset_lineage: StrictStr
    allowance_key: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    request_digest: StrictStr

    @field_validator(
        "authorization_id",
        "campaign_id",
        "freeze_id",
        "selected_experiment_id",
        "selected_artifact_id",
        "baseline_experiment_id",
        "baseline_artifact_id",
        "synthetic_holdout_id",
        "canonical_holdout_id",
        "allowance_key",
    )
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator(
        "freeze_digest",
        "artifact_sha256",
        "provenance_sha256",
        "baseline_artifact_sha256",
        "baseline_provenance_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "handover_digest",
        "plan_digest",
        "evidence_set_digest",
        "selection_digest",
        "synthetic_dataset_lineage",
        "request_digest",
    )
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)


def compute_final_request_digest(payload: MockFinalEvaluationRequest | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("request_digest", None)
    return canonical_json_sha256(data)


class MockFinalEvaluationReservation(_StrictFinalModel):
    """Durable atomic one-time evaluation reservation bound to exact request & authorization."""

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
    canonical_holdout_id: StrictStr
    synthetic_dataset_lineage: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    request_digest: StrictStr
    reserved_at_utc: StrictStr
    reservation_digest: StrictStr

    @field_validator(
        "evaluation_op_id",
        "allowance_key",
        "authorization_id",
        "campaign_id",
        "freeze_id",
        "synthetic_holdout_id",
        "canonical_holdout_id",
    )
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("freeze_digest", "synthetic_dataset_lineage", "request_digest", "reservation_digest")
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)


def compute_final_reservation_digest(payload: MockFinalEvaluationReservation | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("reservation_digest", None)
    return canonical_json_sha256(data)


class MockFinalExecutionClaim(_StrictFinalModel):
    """Durable execution ownership, lease activity, and monotonic fencing claim for RUNNING evaluations."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    evaluation_op_id: StrictStr
    campaign_id: StrictStr
    owner_token: StrictStr
    fencing_token: StrictInt = Field(ge=1)
    claim_state: FinalExecutionClaimState
    claimed_at_utc: StrictStr
    heartbeat_at_utc: StrictStr
    lease_expires_at_utc: StrictStr
    operator_inactivity_confirmed: StrictBool = False
    inactivity_confirmed_by: StrictStr | None = None
    inactivity_confirmed_at_utc: StrictStr | None = None
    inactivity_reason: StrictStr | None = None
    claim_intent_digest: StrictStr
    claim_digest: StrictStr

    @field_validator("evaluation_op_id", "campaign_id", "owner_token")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("inactivity_confirmed_by")
    @classmethod
    def _check_opt_id(cls, value: str | None) -> str | None:
        return validate_identifier(value) if value is not None else None

    @field_validator("claim_intent_digest", "claim_digest")
    @classmethod
    def _check_shas(cls, value: str) -> str:
        return validate_sha256(value)


def compute_execution_claim_intent_digest(payload: MockFinalExecutionClaim | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    subset = {
        "evaluation_op_id": data["evaluation_op_id"],
        "campaign_id": data["campaign_id"],
        "owner_token": data["owner_token"],
        "claimed_at_utc": data["claimed_at_utc"],
    }
    return canonical_json_sha256(subset)


def compute_execution_claim_digest(payload: MockFinalExecutionClaim | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("claim_digest", None)
    return canonical_json_sha256(data)


class MockFinalOperationRecord(_StrictFinalModel):
    """Durable view of a synthetic final evaluation operation."""

    evaluation_op_id: StrictStr
    campaign_id: StrictStr
    authorization_id: StrictStr
    allowance_key: StrictStr
    freeze_id: StrictStr
    execution_status: FinalEvaluationExecutionStatus
    invocation_count: StrictInt = Field(ge=0, le=1)
    active_owner_token: StrictStr | None = None
    fencing_token: StrictInt = Field(default=0, ge=0)
    claim_state: FinalExecutionClaimState | None = None
    heartbeat_at_utc: StrictStr | None = None
    lease_expires_at_utc: StrictStr | None = None
    execution_claim: MockFinalExecutionClaim | None = None
    request: MockFinalEvaluationRequest
    reservation: MockFinalEvaluationReservation
    error_code: StrictStr | None = None
    error_summary: StrictStr | None = None
    created_at_utc: StrictStr
    updated_at_utc: StrictStr


class MockPrivateFinalEvaluationRecord(_StrictFinalModel):
    """Private synthetic evaluator record (never exposed through Agent-facing status/projection APIs)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    private_result_schema_version: Literal["1.0.0"] = FINAL_PRIVATE_RESULT_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True
    synthetic_final_execution_completed: StrictBool

    private_result_id: StrictStr
    evaluation_op_id: StrictStr
    authorization_id: StrictStr
    campaign_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    selected_experiment_id: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    baseline_experiment_id: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr
    synthetic_holdout_id: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr

    execution_status: Literal[
        FinalEvaluationExecutionStatus.COMPLETED,
        FinalEvaluationExecutionStatus.FAILED,
        FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN,
    ]
    verdict: FinalEvaluationVerdict | None = None
    feedback_codes: tuple[StrictStr, ...] = Field(min_length=1)
    synthetic_diagnostic_metrics: dict[StrictStr, StrictFloat] = Field(default_factory=dict)
    synthetic_audit_ref: StrictStr
    error_code: StrictStr | None = None
    error_summary: StrictStr | None = None
    evaluated_at_utc: StrictStr
    private_result_digest: StrictStr

    @field_validator("feedback_codes")
    @classmethod
    def _check_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _check_feedback_codes(value)

    @field_validator("synthetic_audit_ref")
    @classmethod
    def _check_ref(cls, value: str) -> str:
        return _check_audit_ref(value)

    @field_validator("synthetic_diagnostic_metrics")
    @classmethod
    def _check_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        out: dict[str, float] = {}
        for k, v in value.items():
            out[str(k)] = validate_finite_number(v)
        return out

    @model_validator(mode="after")
    def _check_status_and_verdict(self) -> MockPrivateFinalEvaluationRecord:
        if self.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
            if self.verdict is None or not self.synthetic_final_execution_completed:
                raise ValueError("COMPLETED private result must have verdict and synthetic_final_execution_completed=True")
        else:
            if self.verdict is not None or self.synthetic_final_execution_completed:
                raise ValueError(
                    "Non-COMPLETED private result must have verdict=None and synthetic_final_execution_completed=False"
                )
            if self.synthetic_diagnostic_metrics:
                raise ValueError("Non-COMPLETED private result must not fabricate diagnostic metrics")
        return self


def compute_private_result_digest(payload: MockPrivateFinalEvaluationRecord | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("private_result_digest", None)
    return canonical_json_sha256(data)


class MockPublicFinalEvaluationResult(_StrictFinalModel):
    """Minimal public terminal projection derived strictly from verified private evidence (Section 22)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    public_result_schema_version: Literal["1.0.0"] = FINAL_PUBLIC_RESULT_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: Literal[True] = True
    synthetic_final_execution_completed: StrictBool

    public_result_id: StrictStr
    private_result_id: StrictStr
    private_result_digest: StrictStr
    campaign_id: StrictStr
    authorization_id: StrictStr
    evaluation_op_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    selected_experiment_id: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    synthetic_holdout_id: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr

    execution_status: Literal[
        FinalEvaluationExecutionStatus.COMPLETED,
        FinalEvaluationExecutionStatus.FAILED,
        FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN,
    ]
    verdict: FinalEvaluationVerdict | None = None
    terminal_outcome: FinalApprovalOutcome
    feedback_codes: tuple[StrictStr, ...] = Field(min_length=1)
    audit_ref: StrictStr
    evaluated_at_utc: StrictStr
    projected_at_utc: StrictStr
    public_result_digest: StrictStr

    @field_validator("feedback_codes")
    @classmethod
    def _check_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _check_feedback_codes(value)

    @field_validator("audit_ref")
    @classmethod
    def _check_ref(cls, value: str) -> str:
        return _check_audit_ref(value)

    @model_validator(mode="after")
    def _check_outcome_mapping(self) -> MockPublicFinalEvaluationResult:
        expected_map = {
            (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.PASS): FinalApprovalOutcome.MOCK_FINAL_APPROVED,
            (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.FAIL): FinalApprovalOutcome.MOCK_FINAL_REJECTED,
            (FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.INCONCLUSIVE): FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE,
            (FinalEvaluationExecutionStatus.FAILED, None): FinalApprovalOutcome.MOCK_FINAL_FAILED,
            (FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN, None): FinalApprovalOutcome.MOCK_FINAL_UNKNOWN,
        }
        expected = expected_map.get((self.execution_status, self.verdict))
        if expected != self.terminal_outcome:
            raise ValueError(
                f"Invalid (execution_status={self.execution_status.value}, verdict={self.verdict}) -> {self.terminal_outcome.value}"
            )
        if self.execution_status == FinalEvaluationExecutionStatus.COMPLETED:
            if not self.synthetic_final_execution_completed:
                raise ValueError("COMPLETED public result must set synthetic_final_execution_completed=True")
        elif self.synthetic_final_execution_completed:
            raise ValueError("Non-COMPLETED public result must set synthetic_final_execution_completed=False")
        return self


def compute_public_result_digest(payload: MockPublicFinalEvaluationResult | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("public_result_digest", None)
    return canonical_json_sha256(data)


class MockApprovedReference(_StrictFinalModel):
    """Immutable mock-approved reference created ONLY on COMPLETED + PASS -> MOCK_FINAL_APPROVED (Section 24)."""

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
    canonical_holdout_id: StrictStr
    synthetic_dataset_lineage: StrictStr
    synthetic_final_protocol_version: StrictStr
    synthetic_final_policy_version: StrictStr
    terminal_outcome: Literal[FinalApprovalOutcome.MOCK_FINAL_APPROVED] = FinalApprovalOutcome.MOCK_FINAL_APPROVED
    approved_at_utc: StrictStr
    approval_digest: StrictStr


def compute_approved_reference_digest(payload: MockApprovedReference | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("approval_digest", None)
    return canonical_json_sha256(data)


class MockFinalApprovalDecision(_StrictFinalModel):
    """Agent terminal decision & state projection record stored durably in SQLite (zero private metrics)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_FINAL_CONTRACT_VERSION
    decision_schema_version: Literal["1.0.0"] = FINAL_DECISION_SCHEMA_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    synthetic_final_authorized: StrictBool
    synthetic_final_execution_completed: StrictBool

    decision_id: StrictStr
    campaign_id: StrictStr
    freeze_id: StrictStr
    freeze_digest: StrictStr
    terminal_state: FinalApprovalLifecycleState
    terminal_outcome: FinalApprovalOutcome | None = None
    authorization_id: StrictStr | None = None
    evaluation_op_id: StrictStr | None = None
    public_result_id: StrictStr | None = None
    public_result_digest: StrictStr | None = None
    approval_id: StrictStr | None = None
    approval_digest: StrictStr | None = None
    requires_reconciliation: StrictBool = False
    reconciliation_reason: StrictStr | None = None
    decided_at_utc: StrictStr
    decision_digest: StrictStr


def compute_final_decision_digest(payload: MockFinalApprovalDecision | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    data.pop("decision_digest", None)
    return canonical_json_sha256(data)


class MockFinalRecoveryReport(_StrictFinalModel):
    """Structured interruption & recovery inspection summary."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    campaign_id: StrictStr
    lifecycle_state: FinalApprovalLifecycleState
    requires_explicit_reconciliation: StrictBool
    recovered_projection_from_private: StrictBool = False
    recovered_terminal_decision_from_public: StrictBool = False
    allowance_consumed_or_locked: StrictBool
    safe_to_reserve_new_evaluation: StrictBool
    authorization_id: StrictStr | None = None
    evaluation_op_id: StrictStr | None = None
    public_result_id: StrictStr | None = None
    approval_id: StrictStr | None = None
    message: StrictStr


class MockApprovalUsabilityAssessment(_StrictFinalModel):
    """Explicit operational approval usability assessment distinct from preserved historical verdict."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False

    campaign_id: StrictStr
    usability_status: ApprovalUsabilityStatus
    currently_usable: StrictBool
    historical_approval_present: StrictBool
    historical_approval_id: StrictStr | None = None
    blocked_integrity: StrictBool
    denial_reason: StrictStr | None = None
    approved_reference: MockApprovedReference | None = None

    @model_validator(mode="after")
    def _check_usability_invariants(self) -> MockApprovalUsabilityAssessment:
        if self.blocked_integrity and self.currently_usable:
            raise ValueError("blocked_integrity=True cannot yield currently_usable=True")
        if self.currently_usable:
            if (
                self.usability_status != ApprovalUsabilityStatus.USABLE_MOCK_APPROVED
                or self.approved_reference is None
            ):
                raise ValueError("currently_usable=True requires USABLE_MOCK_APPROVED and approved_reference")
        elif self.approved_reference is not None:
            raise ValueError("approved_reference must be None whenever currently_usable=False")
        return self


class MockFinalStatusSummary(_StrictFinalModel):
    """Agent-safe read-only Phase 11 status (never exposes private evaluation evidence)."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False

    campaign_id: StrictStr
    lifecycle_state: FinalApprovalLifecycleState
    blocked_integrity: StrictBool
    freeze_id: StrictStr | None = None
    authorization_id: StrictStr | None = None
    authorization_state: FinalAuthorizationState | None = None
    allowance_status: AllowanceStatus | None = None
    evaluation_op_id: StrictStr | None = None
    execution_status: FinalEvaluationExecutionStatus | None = None
    terminal_outcome: FinalApprovalOutcome | None = None
    historical_terminal_outcome: FinalApprovalOutcome | None = None
    public_result_id: StrictStr | None = None
    approval_id: StrictStr | None = None
    historical_approval_id: StrictStr | None = None
    current_approval_usable: StrictBool = False
    approval_usability_status: ApprovalUsabilityStatus = ApprovalUsabilityStatus.NOT_APPLICABLE
    optimization_reopened: Literal[False] = False

    @model_validator(mode="after")
    def _check_status_invariants(self) -> MockFinalStatusSummary:
        if self.blocked_integrity:
            if self.current_approval_usable or self.approval_id is not None:
                raise ValueError("blocked_integrity=True cannot report an operationally usable approval_id")
            if self.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED:
                raise ValueError("blocked_integrity=True cannot report lifecycle_state=MOCK_FINAL_APPROVED")
        return self
