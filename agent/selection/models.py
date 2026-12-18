"""Phase 10 Agent-local synthetic validation, selection, and immutable champion freeze models.

NOTE: These schemas are strictly scoped to Agent mock/synthetic Phase 10 operation and are NOT
authoritative Member 3 production Judge contracts or shared/schemas.py definitions.
"""

from __future__ import annotations

from enum import Enum
import hashlib
import json
import re
from typing import Any, Final, Literal, Mapping, Protocol, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from agent.registry_models import ExperimentCategory, LogicalExperimentState
from shared.constants import DECISION_THRESHOLD, EVALUATION_PROTOCOL_VERSION, TRAINING_PROTOCOL_VERSION
from shared.validators import validate_attempt, validate_finite_number, validate_identifier, validate_sha256

SYNTHETIC_SELECTION_CONTRACT_VERSION: Final[str] = "1.0.0-synthetic"
EVALUATION_PLAN_SCHEMA_VERSION: Final[str] = "1.0.0"
EVALUATION_MEMBERSHIP_POLICY_VERSION: Final[str] = "phase10-mock-eval-membership-1.0"
SELECTION_POLICY_VERSION: Final[str] = "phase10-selection-policy-1.0"
SYNTHETIC_VALIDATION_POLICY_VERSION: Final[str] = "phase10-mock-validation-policy-1.0"
FREEZE_SCHEMA_VERSION: Final[str] = "1.0.0"
FREEZE_INTENT_SCHEMA_VERSION: Final[str] = "1.0.0"
FREEZE_DIGEST_ALGORITHM: Final[str] = "sha256"
FREEZE_DIGEST_SCOPE: Final[str] = "complete_canonical_freeze_excluding_freeze_digest"

_REASON_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,79}$")
_AUDIT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")


class SyntheticValidationVerdict(str, Enum):
    """Provisional mock-only empirical validation verdict."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class SyntheticEvaluationStatus(str, Enum):
    """Provisional execution outcome for a synthetic validation evaluation."""

    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"


class PlanLifecycleState(str, Enum):
    """Explicit post-closure Phase 10 evaluation-plan and selection lifecycle."""

    PLAN_NOT_CREATED = "PLAN_NOT_CREATED"
    PLAN_FIXED = "PLAN_FIXED"
    EVIDENCE_COLLECTING = "EVIDENCE_COLLECTING"
    EVIDENCE_COMPLETE = "EVIDENCE_COMPLETE"
    EVIDENCE_CLOSED = "EVIDENCE_CLOSED"
    SELECTION_RECORDED = "SELECTION_RECORDED"
    CHAMPION_FROZEN = "CHAMPION_FROZEN"


class CandidateEvidenceState(str, Enum):
    """Candidate's explicit state relative to closed synthetic evidence set."""

    NOT_IN_EVALUATION_SET = "NOT_IN_EVALUATION_SET"
    AWAITING_FEEDBACK = "AWAITING_FEEDBACK"
    EVALUATED_TERMINAL = "EVALUATED_TERMINAL"
    REJECTED_INTEGRITY = "REJECTED_INTEGRITY"


class SelectionOutcomeStatus(str, Enum):
    """Durable outcomes for Phase 10 synthetic selection lifecycle."""

    PENDING_REQUIRED_EVIDENCE = "PENDING_REQUIRED_EVIDENCE"
    BLOCKED_INTEGRITY = "BLOCKED_INTEGRITY"
    BLOCKED_INVALID_HANDOVER = "BLOCKED_INVALID_HANDOVER"
    NO_ELIGIBLE_CHAMPION = "NO_ELIGIBLE_CHAMPION"
    CHAMPION_SELECTED = "CHAMPION_SELECTED"
    CHAMPION_ALREADY_FROZEN = "CHAMPION_ALREADY_FROZEN"


class _StrictSelectionModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


def _validate_reason_codes(codes: tuple[str, ...]) -> tuple[str, ...]:
    if not codes:
        raise ValueError("reason_codes must contain at least one controlled reason token")
    for c in codes:
        if type(c) is not str or not _REASON_CODE_RE.fullmatch(c):
            raise ValueError(f"Invalid controlled reason code: {c!r}")
    return codes


def canonical_json_sha256(
    payload: BaseModel | Mapping[str, Any],
    *,
    exclude_fields: tuple[str, ...] = (),
) -> str:
    """Compute canonical UTF-8 sorted-key SHA-256 checksum over serialized payload."""

    raw = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    for key in exclude_fields:
        raw.pop(key, None)
    encoded = json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_synthetic_feedback_digest(
    payload: SyntheticValidationFeedback | Mapping[str, Any],
) -> str:
    """Compute canonical SHA-256 over SyntheticValidationFeedback excluding `feedback_evidence_digest`."""

    return canonical_json_sha256(payload, exclude_fields=("feedback_evidence_digest",))


def compute_freeze_digest(payload: FrozenChampionRecord | Mapping[str, Any]) -> str:
    """Compute complete canonical SHA-256 over FrozenChampionRecord excluding `freeze_digest`."""

    return canonical_json_sha256(payload, exclude_fields=("freeze_digest",))


def compute_evaluation_plan_intent_digest(payload: ExpectedEvaluationPlan | Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 over immutable semantic evaluation-plan intent."""

    return canonical_json_sha256(
        payload,
        exclude_fields=("plan_intent_digest", "plan_digest", "created_at_utc"),
    )


def compute_evaluation_plan_digest(payload: ExpectedEvaluationPlan | Mapping[str, Any]) -> str:
    """Compute complete canonical SHA-256 over ExpectedEvaluationPlan excluding `plan_digest`."""

    return canonical_json_sha256(payload, exclude_fields=("plan_digest",))


class PlannedCandidateBinding(_StrictSelectionModel):
    """Development-locked candidate execution & artifact identity inside ExpectedEvaluationPlan."""

    experiment_id: StrictStr
    model_type: StrictStr
    category: ExperimentCategory
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    artifact_uri: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    experiment_signature: StrictStr
    oof_auroc: StrictFloat = Field(ge=0.0, le=1.0)

    @field_validator("experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_att(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("artifact_sha256", "provenance_sha256", "experiment_signature")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("oof_auroc")
    @classmethod
    def _check_auroc(cls, value: float) -> float:
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class ExpectedEvaluationPlan(_StrictSelectionModel):
    """Immutable post-closure expected evaluation plan fixed BEFORE any empirical feedback."""

    plan_schema_version: Literal["1.0.0"] = EVALUATION_PLAN_SCHEMA_VERSION
    plan_id: StrictStr
    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    handover_package_id: StrictStr
    handover_digest: StrictStr
    closure_id: StrictStr
    policy_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    evaluation_membership_policy_version: StrictStr = EVALUATION_MEMBERSHIP_POLICY_VERSION
    candidate_limit: StrictInt | None = Field(default=None, ge=1)
    require_baseline_validation_feedback: StrictBool = False
    baseline_binding: PlannedCandidateBinding
    expected_candidates: tuple[PlannedCandidateBinding, ...]
    expected_experiment_ids: tuple[StrictStr, ...]
    plan_intent_digest: StrictStr
    plan_digest: StrictStr
    created_at_utc: StrictStr

    @field_validator("plan_id", "campaign_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("expected_experiment_ids")
    @classmethod
    def _check_exp_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for eid in value:
            validate_identifier(eid)
        if len(value) != len(set(value)):
            raise ValueError("Duplicate experiment_id in expected_experiment_ids")
        return value

    @field_validator(
        "handover_digest",
        "policy_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "plan_intent_digest",
        "plan_digest",
    )
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)


class SelectionMetricEvidence(_StrictSelectionModel):
    """Full-precision development metrics extracted from validated CandidateResult."""

    oof_auroc: StrictFloat = Field(ge=0.0, le=1.0)
    average_precision: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    brier_score: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    recall: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    fold_auroc_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("oof_auroc")
    @classmethod
    def _check_primary(cls, value: float) -> float:
        return validate_finite_number(value, minimum=0.0, maximum=1.0)

    @field_validator("average_precision", "brier_score", "recall", "fold_auroc_std")
    @classmethod
    def _check_opt_metrics(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class SelectionCandidateEvidence(_StrictSelectionModel):
    """Verified closed-handover candidate snapshot prepared for Phase 10 eligibility & ranking."""

    experiment_id: StrictStr
    model_type: StrictStr
    category: ExperimentCategory
    logical_state: LogicalExperimentState
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    artifact_uri: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    experiment_signature: StrictStr
    metrics: SelectionMetricEvidence | None = None

    @field_validator("experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_att(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("artifact_sha256", "provenance_sha256", "experiment_signature")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)


class SelectionInputSnapshot(_StrictSelectionModel):
    """Immutable selection baseline derived from verified DevelopmentHandoverPackage + registry."""

    snapshot_id: StrictStr
    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    handover_package_id: StrictStr
    handover_schema_version: Literal["1.1.0"] = "1.1.0"
    handover_digest: StrictStr
    closure_id: StrictStr
    policy_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr
    training_protocol_version: StrictStr
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    baseline_candidate: SelectionCandidateEvidence
    optimized_candidates: tuple[SelectionCandidateEvidence, ...]
    selection_evidence_digest: StrictStr

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator(
        "handover_digest",
        "policy_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "selection_evidence_digest",
    )
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)


class SyntheticValidationFeedback(_StrictSelectionModel):
    """Agent-local provisional synthetic validation feedback contract (non-authoritative)."""

    synthetic_contract_version: Literal["1.0.0-synthetic"] = SYNTHETIC_SELECTION_CONTRACT_VERSION
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    validation_eval_id: StrictStr
    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    handover_digest: StrictStr
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    evaluation_status: SyntheticEvaluationStatus
    verdict: SyntheticValidationVerdict
    eligible_indication: StrictBool
    reason_codes: tuple[StrictStr, ...] = Field(min_length=1)
    synthetic_audit_ref: StrictStr
    feedback_evidence_digest: StrictStr

    @field_validator("validation_eval_id", "campaign_id", "run_id", "experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_att(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator(
        "artifact_sha256",
        "provenance_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "handover_digest",
        "feedback_evidence_digest",
    )
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("reason_codes")
    @classmethod
    def _check_reasons(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_reason_codes(value)

    @field_validator("synthetic_audit_ref")
    @classmethod
    def _check_audit_ref(cls, value: str) -> str:
        if type(value) is not str or not _AUDIT_REF_RE.fullmatch(value):
            raise ValueError("Invalid synthetic_audit_ref format")
        return value


class NormalizedValidationEvidence(_StrictSelectionModel):
    """Adapter output consumed cleanly by eligibility & selection logic regardless of Judge origin."""

    synthetic: StrictBool
    evaluation_status: SyntheticEvaluationStatus
    verdict: SyntheticValidationVerdict
    eligible_indication: StrictBool
    validation_eval_id: StrictStr
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    handover_digest: StrictStr
    policy_version: StrictStr
    reason_codes: tuple[StrictStr, ...]
    evidence_digest: StrictStr


@runtime_checkable
class ValidationFeedbackAdapter(Protocol):
    """Boundary adapter translating Judge/synthetic feedback into normalized selection evidence."""

    def normalize(self, feedback: SyntheticValidationFeedback) -> NormalizedValidationEvidence:
        ...


class SyntheticFeedbackAdapter:
    """Default Phase 10 mock adapter enforcing synthetic provenance & self-digest."""

    def normalize(self, feedback: SyntheticValidationFeedback) -> NormalizedValidationEvidence:
        checked = SyntheticValidationFeedback.model_validate(feedback.model_dump())
        expected = compute_synthetic_feedback_digest(checked)
        return NormalizedValidationEvidence(
            synthetic=checked.synthetic and (expected == checked.feedback_evidence_digest),
            evaluation_status=checked.evaluation_status,
            verdict=checked.verdict,
            eligible_indication=checked.eligible_indication,
            validation_eval_id=checked.validation_eval_id,
            campaign_id=checked.campaign_id,
            experiment_id=checked.experiment_id,
            attempt=checked.attempt,
            artifact_id=checked.artifact_id,
            artifact_sha256=checked.artifact_sha256,
            provenance_sha256=checked.provenance_sha256,
            dataset_fingerprint=checked.dataset_fingerprint,
            split_manifest_id=checked.split_manifest_id,
            handover_digest=checked.handover_digest,
            policy_version=checked.synthetic_validation_policy_version,
            reason_codes=checked.reason_codes,
            evidence_digest=checked.feedback_evidence_digest,
        )


class SyntheticEvidenceSetRecord(_StrictSelectionModel):
    """Explicit immutable evaluation-set closure snapshot bound to ExpectedEvaluationPlan."""

    evidence_set_id: StrictStr
    campaign_id: StrictStr
    evaluation_plan_id: StrictStr
    plan_digest: StrictStr
    handover_package_id: StrictStr
    handover_digest: StrictStr
    closure_id: StrictStr
    expected_experiment_ids: tuple[StrictStr, ...]
    is_closed: StrictBool
    closed_at_utc: StrictStr | None = None
    evidence_set_digest: StrictStr
    synthetic: Literal[True] = True
    created_at_utc: StrictStr

    @field_validator("evidence_set_id", "campaign_id", "evaluation_plan_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("expected_experiment_ids")
    @classmethod
    def _check_exp_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for eid in value:
            validate_identifier(eid)
        if len(value) != len(set(value)):
            raise ValueError("Duplicate experiment_id in expected_experiment_ids")
        return value

    @field_validator("plan_digest", "handover_digest", "evidence_set_digest")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)


class CandidateEligibilityDecision(_StrictSelectionModel):
    """Structured per-candidate eligibility verdict emitted by Phase 10 eligibility policy."""

    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    model_type: StrictStr
    category: ExperimentCategory
    evidence_state: CandidateEvidenceState
    eligible: StrictBool
    reason_codes: tuple[StrictStr, ...] = Field(min_length=1)
    integrity_conflict: StrictBool = False
    validation_eval_id: StrictStr | None = None
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION


class RankedCandidateEntry(_StrictSelectionModel):
    """Deterministically ordered eligible candidate with tie-breaking attribution."""

    rank: StrictInt = Field(ge=1)
    experiment_id: StrictStr
    model_type: StrictStr
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    metrics: SelectionMetricEvidence
    tie_break_criterion: StrictStr | None = None


class SelectionRationale(_StrictSelectionModel):
    """Deterministic structured rationale explaining champion selection or exclusion."""

    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    ordered_eligible_experiment_ids: tuple[StrictStr, ...]
    selected_experiment_id: StrictStr | None = None
    selected_metrics: SelectionMetricEvidence | None = None
    tie_break_criterion: StrictStr | None = None
    excluded_candidates: tuple[CandidateEligibilityDecision, ...]
    evidence_set_id: StrictStr
    handover_digest: StrictStr
    rationale_digest: StrictStr


class SelectionDecisionRecord(_StrictSelectionModel):
    """Durable Phase 10 synthetic selection decision persisted per campaign/evidence-set/policy."""

    selection_id: StrictStr
    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    handover_package_id: StrictStr
    handover_digest: StrictStr
    evaluation_plan_id: StrictStr
    plan_digest: StrictStr
    evidence_set_id: StrictStr
    evidence_set_digest: StrictStr
    selection_outcome: SelectionOutcomeStatus
    eligible_count: StrictInt = Field(ge=0)
    excluded_count: StrictInt = Field(ge=0)
    eligibility_decisions: tuple[CandidateEligibilityDecision, ...]
    ranked_candidates: tuple[RankedCandidateEntry, ...]
    selected_experiment_id: StrictStr | None = None
    selected_attempt: StrictInt | None = None
    selected_artifact_id: StrictStr | None = None
    selected_artifact_sha256: StrictStr | None = None
    selected_provenance_sha256: StrictStr | None = None
    validation_eval_id: StrictStr | None = None
    feedback_evidence_digest: StrictStr | None = None
    rationale: SelectionRationale | None = None
    selection_digest: StrictStr
    created_at_utc: StrictStr

    @field_validator("campaign_id", "evaluation_plan_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("handover_digest", "plan_digest", "evidence_set_digest", "selection_digest")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)


class ImmutableFreezeIntent(_StrictSelectionModel):
    """Canonical immutable scientific + security intent excluding timestamp/instance metadata."""

    freeze_intent_schema_version: Literal["1.0.0"] = FREEZE_INTENT_SCHEMA_VERSION
    freeze_schema_version: Literal["1.0.0"] = FREEZE_SCHEMA_VERSION
    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    closure_id: StrictStr
    handover_package_id: StrictStr
    handover_digest: StrictStr
    evaluation_plan_id: StrictStr
    plan_digest: StrictStr
    evidence_set_id: StrictStr
    evidence_set_digest: StrictStr
    selection_id: StrictStr
    selection_digest: StrictStr
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    decision_threshold: StrictFloat = DECISION_THRESHOLD
    selected_experiment_id: StrictStr
    selected_model_type: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    selected_experiment_signature: StrictStr
    selected_artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    validation_eval_id: StrictStr
    feedback_evidence_digest: StrictStr
    rationale_digest: StrictStr
    baseline_experiment_id: StrictStr
    baseline_model_type: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_experiment_signature: StrictStr
    baseline_artifact_id: StrictStr
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr

    @classmethod
    def from_frozen_record(cls, record: FrozenChampionRecord) -> ImmutableFreezeIntent:
        return cls(
            freeze_schema_version=record.freeze_schema_version,
            campaign_id=record.campaign_id,
            execution_mode=record.execution_mode,
            synthetic=record.synthetic,
            production_approved=record.production_approved,
            clinical_approved=record.clinical_approved,
            final_evaluation_performed=record.final_evaluation_performed,
            final_evaluation_authorized=record.final_evaluation_authorized,
            closure_id=record.closure_id,
            handover_package_id=record.handover_package_id,
            handover_digest=record.handover_digest,
            evaluation_plan_id=record.evaluation_plan_id,
            plan_digest=record.plan_digest,
            evidence_set_id=record.evidence_set_id,
            evidence_set_digest=record.evidence_set_digest,
            selection_id=record.selection_id,
            selection_digest=record.selection_digest,
            selection_policy_version=record.selection_policy_version,
            synthetic_validation_policy_version=record.synthetic_validation_policy_version,
            evaluation_protocol_version=record.evaluation_protocol_version,
            training_protocol_version=record.training_protocol_version,
            dataset_fingerprint=record.dataset_fingerprint,
            split_manifest_id=record.split_manifest_id,
            decision_threshold=record.decision_threshold,
            selected_experiment_id=record.selected_experiment_id,
            selected_model_type=record.selected_model_type,
            selected_attempt=record.selected_attempt,
            selected_experiment_signature=record.selected_experiment_signature,
            selected_artifact_id=record.selected_artifact_id,
            artifact_sha256=record.artifact_sha256,
            provenance_sha256=record.provenance_sha256,
            validation_eval_id=record.validation_eval_id,
            feedback_evidence_digest=record.feedback_evidence_digest,
            rationale_digest=record.rationale_digest,
            baseline_experiment_id=record.baseline_experiment_id,
            baseline_model_type=record.baseline_model_type,
            baseline_attempt=record.baseline_attempt,
            baseline_experiment_signature=record.baseline_experiment_signature,
            baseline_artifact_id=record.baseline_artifact_id,
            baseline_artifact_sha256=record.baseline_artifact_sha256,
            baseline_provenance_sha256=record.baseline_provenance_sha256,
        )


def compute_freeze_intent_digest(payload: FrozenChampionRecord | ImmutableFreezeIntent | Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 over ImmutableFreezeIntent excluding record metadata (timestamp, digest)."""

    if isinstance(payload, FrozenChampionRecord):
        intent = ImmutableFreezeIntent.from_frozen_record(payload)
        return canonical_json_sha256(intent)
    if isinstance(payload, ImmutableFreezeIntent):
        return canonical_json_sha256(payload)
    intent = ImmutableFreezeIntent.model_validate({
        k: v for k, v in payload.items() if k in ImmutableFreezeIntent.model_fields
    })
    return canonical_json_sha256(intent)


class FrozenChampionRecord(_StrictSelectionModel):
    """Immutable synthetic champion freeze record (strictly pre-Phase-11; zero clinical/final approval)."""

    freeze_schema_version: Literal["1.0.0"] = FREEZE_SCHEMA_VERSION
    freeze_intent_schema_version: Literal["1.0.0"] = FREEZE_INTENT_SCHEMA_VERSION
    freeze_digest_algorithm: Literal["sha256"] = FREEZE_DIGEST_ALGORITHM
    freeze_digest_scope: Literal["complete_canonical_freeze_excluding_freeze_digest"] = (
        FREEZE_DIGEST_SCOPE
    )
    freeze_id: StrictStr
    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    clinical_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    selected_experiment_id: StrictStr
    selected_model_type: StrictStr
    selected_attempt: StrictInt = Field(ge=1)
    selected_experiment_signature: StrictStr
    selected_artifact_id: StrictStr
    artifact_sha256: StrictStr
    provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    closure_id: StrictStr
    handover_package_id: StrictStr
    handover_digest: StrictStr
    evaluation_plan_id: StrictStr
    plan_digest: StrictStr
    evidence_set_id: StrictStr
    evidence_set_digest: StrictStr
    selection_id: StrictStr
    selection_digest: StrictStr
    selection_policy_version: StrictStr = SELECTION_POLICY_VERSION
    validation_eval_id: StrictStr
    feedback_evidence_digest: StrictStr
    synthetic_validation_policy_version: StrictStr = SYNTHETIC_VALIDATION_POLICY_VERSION
    rationale_digest: StrictStr
    baseline_experiment_id: StrictStr
    baseline_model_type: StrictStr
    baseline_attempt: StrictInt = Field(ge=1)
    baseline_experiment_signature: StrictStr
    baseline_artifact_id: StrictStr
    baseline_artifact_sha256: StrictStr
    baseline_provenance_sha256: StrictStr
    decision_threshold: StrictFloat = DECISION_THRESHOLD
    freeze_intent_digest: StrictStr
    frozen_at_utc: StrictStr
    freeze_digest: StrictStr

    @field_validator(
        "freeze_id",
        "campaign_id",
        "evaluation_plan_id",
        "evidence_set_id",
        "selected_experiment_id",
        "selected_artifact_id",
        "validation_eval_id",
        "baseline_experiment_id",
        "baseline_artifact_id",
    )
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("selected_attempt", "baseline_attempt")
    @classmethod
    def _check_att(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator(
        "selected_experiment_signature",
        "artifact_sha256",
        "provenance_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "handover_digest",
        "plan_digest",
        "evidence_set_digest",
        "selection_digest",
        "feedback_evidence_digest",
        "rationale_digest",
        "baseline_experiment_signature",
        "baseline_artifact_sha256",
        "baseline_provenance_sha256",
        "freeze_intent_digest",
        "freeze_digest",
    )
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("decision_threshold")
    @classmethod
    def _check_thresh(cls, value: float) -> float:
        checked = validate_finite_number(value, minimum=0.0, maximum=1.0)
        if checked != DECISION_THRESHOLD:
            raise ValueError(f"decision_threshold must equal {DECISION_THRESHOLD}")
        return checked


class SelectionStatusSummary(_StrictSelectionModel):
    """Controlled CLI and service inspection summary for Phase 10 synthetic selection & freeze."""

    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    plan_lifecycle_state: PlanLifecycleState = PlanLifecycleState.PLAN_NOT_CREATED
    selection_state: SelectionOutcomeStatus
    evaluation_plan_id: StrictStr | None = None
    plan_digest: StrictStr | None = None
    evidence_set_id: StrictStr | None = None
    evidence_set_closed: StrictBool = False
    feedback_received_count: StrictInt = Field(default=0, ge=0)
    eligible_count: StrictInt = Field(default=0, ge=0)
    excluded_count: StrictInt = Field(default=0, ge=0)
    selected_experiment_id: StrictStr | None = None
    freeze_id: StrictStr | None = None
    freeze_digest: StrictStr | None = None
    blocked_integrity: StrictBool = False
    message: StrictStr
