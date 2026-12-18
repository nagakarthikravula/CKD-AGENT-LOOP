"""Typed Pydantic models and controlled vocabulary for Phase 8 operational feedback processing."""

from __future__ import annotations

from enum import Enum
import re
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
)

from agent.mock_contracts import SyntheticRuntimeFacts
from agent.optimization.trial_models import OptimizationStepResult
from agent.registry_models import PersistentExecutionResult, RecoveryAssessment
from shared.schemas import ArtifactProvenance, CandidateResult, ExperimentRequest
from shared.validators import validate_attempt, validate_identifier, validate_sha256, validate_strict_int

FEEDBACK_POLICY_VERSION: Final[str] = "phase8-feedback-policy-1.0"

_EVIDENCE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")


class FeedbackCategory(str, Enum):
    """Typed operational feedback classifications (no empirical Judge acceptance categories)."""

    TERMINAL_VALID_DEVELOPMENT_RESULT = "TERMINAL_VALID_DEVELOPMENT_RESULT"
    RETRYABLE_TRANSIENT_FAILURE = "RETRYABLE_TRANSIENT_FAILURE"
    NON_RETRYABLE_TRAINING_FAILURE = "NON_RETRYABLE_TRAINING_FAILURE"
    CONFIGURATION_OR_CONTRACT_FAILURE = "CONFIGURATION_OR_CONTRACT_FAILURE"
    TRACKING_UNCERTAINTY = "TRACKING_UNCERTAINTY"
    UNRESOLVED_EXECUTION_UNCERTAINTY = "UNRESOLVED_EXECUTION_UNCERTAINTY"
    PENDING_OPTUNA_TELL_SYNC = "PENDING_OPTUNA_TELL_SYNC"
    BUDGET_OR_POLICY_EXHAUSTION = "BUDGET_OR_POLICY_EXHAUSTION"
    TIMING_OR_CLOCK_INCIDENT = "TIMING_OR_CLOCK_INCIDENT"
    INTEGRITY_INCIDENT = "INTEGRITY_INCIDENT"
    OPERATOR_PAUSE_OR_STOP = "OPERATOR_PAUSE_OR_STOP"
    UNAUTHORIZED_EVALUATION_FEEDBACK = "UNAUTHORIZED_EVALUATION_FEEDBACK"


class FeedbackSource(str, Enum):
    """Bounded operational feedback origins."""

    PERSISTENT_EXECUTION = "PERSISTENT_EXECUTION"
    OPTUNA_STEP = "OPTUNA_STEP"
    REGISTRY_STATE = "REGISTRY_STATE"
    RECOVERY_ASSESSMENT = "RECOVERY_ASSESSMENT"
    EXTERNAL_EVALUATION_FEEDBACK = "EXTERNAL_EVALUATION_FEEDBACK"
    OPERATOR_SIGNAL = "OPERATOR_SIGNAL"


class OrchestrationAction(str, Enum):
    """Deterministic orchestration control decisions derived from operational feedback."""

    CONTINUE_OPTIMIZATION = "CONTINUE_OPTIMIZATION"
    SCHEDULE_AUTHORIZED_RETRY = "SCHEDULE_AUTHORIZED_RETRY"
    SYNC_PENDING_OPTUNA_TELL = "SYNC_PENDING_OPTUNA_TELL"
    HALT_FOR_RECONCILIATION = "HALT_FOR_RECONCILIATION"
    PAUSE_CAMPAIGN = "PAUSE_CAMPAIGN"
    CLOSE_OPTIMIZATION_BUDGET = "CLOSE_OPTIMIZATION_BUDGET"
    CLOSE_OPTIMIZATION_FAILURE_POLICY = "CLOSE_OPTIMIZATION_FAILURE_POLICY"
    BLOCK_INTEGRITY_FAILURE = "BLOCK_INTEGRITY_FAILURE"
    NO_ACTION_ALREADY_PROCESSED = "NO_ACTION_ALREADY_PROCESSED"


class _StrictFeedbackModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


def validate_evidence_key(value: str) -> str:
    if type(value) is not str:
        raise ValueError("evidence_key must be a strict str")
    if not _EVIDENCE_KEY_RE.fullmatch(value):
        raise ValueError(
            "evidence_key must start with alphanumeric and contain only [A-Za-z0-9._:-] up to 160 chars"
        )
    return value


class FeedbackInput(_StrictFeedbackModel):
    """Normalized container for operational evidence submitted to FeedbackProcessor."""

    campaign_id: StrictStr
    source: FeedbackSource
    evidence_key: StrictStr
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = None
    optuna_trial_number: StrictInt | None = None
    reservation_id: StrictStr | None = None
    request: ExperimentRequest | None = None
    execution_result: PersistentExecutionResult | None = None
    step_result: OptimizationStepResult | None = None
    recovery_assessment: RecoveryAssessment | None = None
    candidate_result: CandidateResult | None = None
    provenance: ArtifactProvenance | None = None
    runtime_facts: SyntheticRuntimeFacts | None = None
    operator_signal: Literal["PAUSE", "PERMANENT_STOP"] | None = None
    timing_incident: StrictBool = False
    clock_anomaly: StrictBool = False
    clock_expired: StrictBool = False
    integrity_incident_reason_code: StrictStr | None = None
    external_payload: Any = None
    unknown_category_hint: StrictStr | None = None

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("experiment_id")
    @classmethod
    def _check_eid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_identifier(value)

    @field_validator("evidence_key")
    @classmethod
    def _check_ekey(cls, value: str) -> str:
        return validate_evidence_key(value)

    @field_validator("attempt")
    @classmethod
    def _check_att(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_attempt(value)

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_tnum(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_strict_int(value, minimum=0)


class FeedbackDecision(_StrictFeedbackModel):
    """Typed persisted decision emitted by FeedbackProcessor (never exposes sensitive payloads)."""

    decision_id: StrictStr
    campaign_id: StrictStr
    evidence_key: StrictStr
    evidence_digest: StrictStr
    feedback_category: FeedbackCategory
    action: OrchestrationAction
    reason_code: StrictStr = Field(min_length=1, max_length=120)
    policy_version: StrictStr = FEEDBACK_POLICY_VERSION
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = None
    optuna_trial_number: StrictInt | None = None
    operator_intervention_required: StrictBool
    scientific_proposal_permitted: StrictBool
    retry_permitted: StrictBool
    replayed: StrictBool = False
    message: StrictStr = Field(min_length=1, max_length=400)
    created_at_utc: StrictStr

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("evidence_key")
    @classmethod
    def _check_ekey(cls, value: str) -> str:
        return validate_evidence_key(value)

    @field_validator("evidence_digest")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("experiment_id")
    @classmethod
    def _check_eid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_att(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_attempt(value)

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_tnum(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_strict_int(value, minimum=0)


class ClassificationOutcome(_StrictFeedbackModel):
    """Internal result produced by the feedback classifier before applying precedence policy."""

    category: FeedbackCategory
    reason_code: StrictStr
    safe_detail: StrictStr
    detected_flags: tuple[StrictStr, ...] = ()
    effective_experiment_id: StrictStr | None = None
    effective_attempt: StrictInt | None = None
    effective_trial_number: StrictInt | None = None
