"""Typed domain models, state enums, and policy digests for Phase 5 persistence."""

from __future__ import annotations

from enum import Enum
import hashlib
import json
from typing import Literal, Optional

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

from agent.config import AgentConfig, ExecutionMode
from agent.mock_contracts import ExecutionEvent, ExecutionOutcomeStatus, MockJudgeVerdict
from shared.constants import MAX_ACTIVE_CAMPAIGN_ATTEMPT
from shared.schemas import CandidateExecutionStatus, StructuredError
from shared.validators import validate_attempt, validate_finite_number, validate_identifier, validate_sha256


REGISTRY_SCHEMA_VERSION = "1.6.0"
SUPPORTED_MIGRATABLE_SCHEMA_VERSIONS: frozenset[str] = frozenset({
    "1.0.0",
    "1.1.0",
    "1.2.0",
    "1.3.0",
    "1.4.0",
    "1.5.0",
    "1.6.0",
})


class CampaignState(str, Enum):
    """Durable lifecycle state of a campaign in SQLite."""

    ACTIVE = "ACTIVE"
    STOPPED_BUDGET = "STOPPED_BUDGET"
    STOPPED_CONSECUTIVE_FAILURES = "STOPPED_CONSECUTIVE_FAILURES"
    STOPPED_DUPLICATES = "STOPPED_DUPLICATES"
    BLOCKED_RECONCILIATION = "BLOCKED_RECONCILIATION"


class SessionStatus(str, Enum):
    """Status of an Agent execution session (`run_id`) within a campaign."""

    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class ExperimentCategory(str, Enum):
    """Category of logical experiment for campaign budget accounting."""

    BASELINE = "BASELINE"
    OPTIMIZED = "OPTIMIZED"


class AttemptState(str, Enum):
    """Durable execution attempt state machine."""

    RESERVED = "RESERVED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


ALLOWED_ATTEMPT_TRANSITIONS: dict[AttemptState, frozenset[AttemptState]] = {
    AttemptState.RESERVED: frozenset({
        AttemptState.RUNNING,
        AttemptState.RECONCILIATION_REQUIRED,
        AttemptState.INTERRUPTED,
    }),
    AttemptState.RUNNING: frozenset({
        AttemptState.COMPLETED,
        AttemptState.FAILED,
        AttemptState.RECONCILIATION_REQUIRED,
        AttemptState.INTERRUPTED,
    }),
    AttemptState.RECONCILIATION_REQUIRED: frozenset({
        AttemptState.INTERRUPTED,
    }),
    AttemptState.COMPLETED: frozenset(),
    AttemptState.FAILED: frozenset(),
    AttemptState.INTERRUPTED: frozenset(),
}

TERMINAL_ATTEMPT_STATES: frozenset[AttemptState] = frozenset({
    AttemptState.COMPLETED,
    AttemptState.FAILED,
    AttemptState.INTERRUPTED,
})

UNRESOLVED_ATTEMPT_STATES: frozenset[AttemptState] = frozenset({
    AttemptState.RESERVED,
    AttemptState.RUNNING,
    AttemptState.RECONCILIATION_REQUIRED,
})


class LogicalExperimentState(str, Enum):
    """Lifecycle state of a logical `(campaign_id, experiment_id)` experiment."""

    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    RETRY_PENDING = "RETRY_PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class RetryClassification(str, Enum):
    """Conservative retry classification recorded on each execution attempt."""

    INITIAL_ATTEMPT = "INITIAL_ATTEMPT"
    AUTHORIZED_RETRY = "AUTHORIZED_RETRY"
    NOT_RETRYABLE = "NOT_RETRYABLE"
    RETRY_ELIGIBLE_FAILURE = "RETRY_ELIGIBLE_FAILURE"
    UNCERTAIN = "UNCERTAIN"


class _StrictRegistryModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class BudgetPolicy(_StrictRegistryModel):
    """Enforceable initial campaign durable execution budget policy (caps fixed at agreed maxes)."""

    max_dummy_baselines: StrictInt = Field(default=1, ge=1, le=1)
    max_optimized_experiments: StrictInt = Field(default=12, ge=1, le=12)
    max_retry_reservations: StrictInt = Field(default=2, ge=0, le=2)
    max_total_reservations: StrictInt = Field(default=15, ge=1, le=15)
    max_attempts_per_experiment: StrictInt = Field(
        default=MAX_ACTIVE_CAMPAIGN_ATTEMPT,
        ge=1,
        le=MAX_ACTIVE_CAMPAIGN_ATTEMPT,
    )
    max_consecutive_failed_experiments: StrictInt = Field(default=3, ge=1, le=3)
    max_duplicate_proposals: StrictInt = Field(default=20, ge=1, le=20)
    max_active_reservations: StrictInt = Field(default=1, ge=1, le=1)

    @model_validator(mode="after")
    def _check_policy_consistency(self) -> BudgetPolicy:
        if (
            self.max_total_reservations
            != self.max_dummy_baselines + self.max_optimized_experiments + self.max_retry_reservations
        ):
            raise ValueError(
                "max_total_reservations must equal max_dummy_baselines + max_optimized_experiments + max_retry_reservations"
            )
        if self.max_consecutive_failed_experiments > self.max_optimized_experiments:
            raise ValueError(
                "max_consecutive_failed_experiments cannot exceed max_optimized_experiments"
            )
        return self

    @classmethod
    def from_agent_config(cls, config: AgentConfig) -> BudgetPolicy:
        b = config.execution_budget
        return cls(
            max_dummy_baselines=b.dummy_baseline_runs,
            max_optimized_experiments=b.max_optimized_logical_experiments,
            max_retry_reservations=b.max_additional_retries,
            max_total_reservations=b.max_total_trainer_invocations,
            max_attempts_per_experiment=b.max_attempts_per_logical_experiment,
            max_consecutive_failed_experiments=b.max_consecutive_failed_logical_experiments,
            max_duplicate_proposals=b.max_duplicate_proposals,
            max_active_reservations=1,
        )


def compute_immutable_campaign_policy_payload(
    config: AgentConfig,
    *,
    dataset_fingerprint: str,
    split_manifest_id: str,
) -> dict[str, object]:
    """Build canonical policy payload bound to campaign creation (excludes run_id and timestamps)."""

    return {
        "project_id": config.project.project_id,
        "config_version": config.project.config_version,
        "execution_mode": config.project.execution_mode.value,
        "dataset_and_evaluation": config.dataset_and_evaluation.model_dump(mode="json"),
        "dataset_fingerprint": validate_sha256(dataset_fingerprint),
        "split_manifest_id": validate_sha256(split_manifest_id),
        "optimization": config.optimization.model_dump(mode="json"),
        "execution_budget": config.execution_budget.model_dump(mode="json"),
        "runtime_n_jobs": config.resource_policy.runtime_n_jobs,
        "tracking": config.tracking.model_dump(mode="json"),
        "judge": config.judge.model_dump(mode="json"),
    }


def compute_immutable_campaign_policy_sha256(
    config: AgentConfig,
    *,
    dataset_fingerprint: str,
    split_manifest_id: str,
) -> str:
    payload = compute_immutable_campaign_policy_payload(
        config,
        dataset_fingerprint=dataset_fingerprint,
        split_manifest_id=split_manifest_id,
    )
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class BudgetSnapshot(_StrictRegistryModel):
    """Observed durable campaign budget state derived strictly from SQLite records."""

    baseline_used: StrictInt = Field(ge=0)
    baseline_remaining: StrictInt = Field(ge=0)
    optimized_used: StrictInt = Field(ge=0)
    optimized_remaining: StrictInt = Field(ge=0)
    retries_used: StrictInt = Field(ge=0)
    retries_remaining: StrictInt = Field(ge=0)
    total_reservations_used: StrictInt = Field(ge=0)
    total_reservations_remaining: StrictInt = Field(ge=0)
    confirmed_invocations: StrictInt = Field(ge=0)
    completed_attempts: StrictInt = Field(ge=0)
    duplicate_proposals: StrictInt = Field(ge=0)
    duplicate_proposals_remaining: StrictInt = Field(ge=0)
    consecutive_failed_experiments: StrictInt = Field(ge=0)
    active_reservation_exists: StrictBool
    unresolved_attempts_count: StrictInt = Field(ge=0)
    campaign_state: CampaignState
    stop_reason: StrictStr | None = None


class ExecutionReservation(_StrictRegistryModel):
    """Atomic execution slot allocated before invoking the external Trainer."""

    reservation_id: StrictStr
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    run_id: StrictStr
    category: ExperimentCategory
    experiment_signature: StrictStr
    retry_classification: RetryClassification
    reserved_at_utc: StrictStr

    @field_validator("campaign_id", "experiment_id", "run_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("experiment_signature")
    @classmethod
    def _check_sig(cls, value: str) -> str:
        return validate_sha256(value)


class ReservationDecision(_StrictRegistryModel):
    """Structured outcome of an atomic reservation evaluation."""

    granted: StrictBool
    reason: StrictStr
    reservation: ExecutionReservation | None = None
    budget_snapshot: BudgetSnapshot
    duplicate_detected: StrictBool = False


class CampaignRecord(_StrictRegistryModel):
    campaign_id: StrictStr
    campaign_id_casefold: StrictStr
    execution_mode: ExecutionMode
    config_sha256: StrictStr
    dataset_version: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr
    training_protocol_version: StrictStr
    campaign_state: CampaignState
    stop_reason: StrictStr | None = None
    optimization_closed: StrictBool = False
    optimization_closed_at_utc: StrictStr | None = None
    optimization_close_reason: StrictStr | None = None
    optimization_deadline_utc: StrictStr | None = None
    last_observed_utc: StrictStr | None = None
    paused: StrictBool = False
    pause_reason: StrictStr | None = None
    paused_at_utc: StrictStr | None = None
    blocked_integrity: StrictBool = False
    integrity_block_reason: StrictStr | None = None
    orchestration_state: StrictStr = "CREATED"
    created_at_utc: StrictStr
    updated_at_utc: StrictStr


class ControllerLeaseRecord(_StrictRegistryModel):
    """Durable campaign-scoped autonomous controller ownership & fencing record."""

    campaign_id: StrictStr
    owner_token: StrictStr
    run_id: StrictStr
    host_pid: StrictInt = Field(ge=1)
    fencing_token: StrictInt = Field(ge=1)
    lease_state: Literal["ACTIVE", "RELEASED"]
    acquired_at_utc: StrictStr
    heartbeat_at_utc: StrictStr
    expires_at_utc: StrictStr
    released_at_utc: StrictStr | None = None


class SessionRecord(_StrictRegistryModel):
    run_id: StrictStr
    campaign_id: StrictStr
    session_status: SessionStatus
    started_at_utc: StrictStr
    ended_at_utc: StrictStr | None = None


class LogicalExperimentRecord(_StrictRegistryModel):
    campaign_id: StrictStr
    experiment_id: StrictStr
    experiment_id_casefold: StrictStr
    model_type: StrictStr
    requested_hyperparameters: dict[str, object]
    experiment_signature: StrictStr
    category: ExperimentCategory
    logical_state: LogicalExperimentState
    creation_order: StrictInt = Field(ge=1)
    terminal_order: StrictInt | None = Field(default=None, ge=1)
    created_at_utc: StrictStr
    updated_at_utc: StrictStr


class ExecutionAttemptRecord(_StrictRegistryModel):
    reservation_id: StrictStr
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    run_id: StrictStr
    attempt_state: AttemptState
    reserved_at_utc: StrictStr
    started_at_utc: StrictStr | None = None
    completed_at_utc: StrictStr | None = None
    confirmed_invoked: StrictBool = False
    objective_value: StrictFloat | None = None
    trainer_status: CandidateExecutionStatus | None = None
    mock_judge_verdict: MockJudgeVerdict | None = None
    error_details: StructuredError | None = None
    retry_classification: RetryClassification
    artifact_id: StrictStr | None = None
    artifact_uri: StrictStr | None = None
    provenance_sha256: StrictStr | None = None
    reconciliation_reason: StrictStr | None = None

    @field_validator("objective_value")
    @classmethod
    def _check_obj(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class RegistryEventRecord(_StrictRegistryModel):
    event_seq: StrictInt = Field(ge=1)
    campaign_id: StrictStr
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = None
    event_type: StrictStr
    payload: dict[str, object]
    created_at_utc: StrictStr


class DuplicateProposalRecord(_StrictRegistryModel):
    id: StrictInt = Field(ge=1)
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    run_id: StrictStr
    proposal_signature: StrictStr
    detected_at_utc: StrictStr


class RecoveryAssessment(_StrictRegistryModel):
    """Conservative assessment of a campaign when opening/resuming a session."""

    campaign_id: StrictStr
    campaign_state: CampaignState
    unresolved_attempts: tuple[ExecutionAttemptRecord, ...]
    safe_to_execute_new_work: StrictBool
    requires_explicit_operator_recovery: StrictBool
    same_session_unresolved: StrictBool
    other_session_unresolved: StrictBool
    message: StrictStr


class PersistentExecutionResult(_StrictRegistryModel):
    """Result returned by PersistentAgentController.execute(...) combining DB & mock outcome."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    campaign_id: StrictStr | None = None
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = None
    run_id: StrictStr
    reservation_id: StrictStr | None = None
    execution_status: ExecutionOutcomeStatus | Literal["DUPLICATE_REJECTED", "BUDGET_REJECTED", "PERSISTENCE_FAILED"]
    trainer_status: CandidateExecutionStatus | None = None
    mock_judge_verdict: MockJudgeVerdict | None = None
    objective_value: StrictFloat | None = None
    trainer_invocation_count: StrictInt = Field(ge=0)
    judge_invocation_count: StrictInt = Field(ge=0, le=1)
    production_approved: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    reconciliation_required: StrictBool = False
    budget_snapshot: Optional[BudgetSnapshot] = None
    error_details: StructuredError | None = None
    events: tuple[ExecutionEvent, ...] = ()
