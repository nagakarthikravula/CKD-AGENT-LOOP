"""Typed Pydantic models and lifecycle enums for Phase 7 Optuna persistence."""

from __future__ import annotations

from enum import Enum
import math
from typing import Any, Literal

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

from agent.planner_models import ProposalSource
from agent.registry_models import BudgetSnapshot
from shared.validators import (
    validate_finite_number,
    validate_identifier,
    validate_sha256,
    validate_strict_int,
)


class TrialLifecycleState(str, Enum):
    """Explicit orchestration synchronization state between Optuna and CampaignRegistry."""

    ASKED = "ASKED"
    PROPOSAL_VALIDATED = "PROPOSAL_VALIDATED"
    BOUND = "BOUND"
    EXECUTION_RESERVED = "EXECUTION_RESERVED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    TELL_PENDING = "TELL_PENDING"
    TOLD = "TOLD"
    DUPLICATE_REJECTED = "DUPLICATE_REJECTED"
    INVALID_PROPOSAL = "INVALID_PROPOSAL"
    RETRY_PENDING = "RETRY_PENDING"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    FAILED = "FAILED"


TERMINAL_BINDING_STATES: frozenset[TrialLifecycleState] = frozenset({
    TrialLifecycleState.TOLD,
    TrialLifecycleState.DUPLICATE_REJECTED,
    TrialLifecycleState.INVALID_PROPOSAL,
    TrialLifecycleState.FAILED,
})


class _StrictOptModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class OptunaStudyRecord(_StrictOptModel):
    """Campaign-bound persisted Optuna study metadata."""

    campaign_id: StrictStr
    study_name: StrictStr
    direction: Literal["maximize"] = "maximize"
    objective_name: Literal["cv_metrics.auroc"] = "cv_metrics.auroc"
    sampler_name: Literal["tpe"] = "tpe"
    sampler_seed: StrictInt
    startup_trials: StrictInt = Field(ge=1)
    search_space_digest: StrictStr
    startup_enqueued: StrictBool = False
    created_at_utc: StrictStr
    updated_at_utc: StrictStr

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("search_space_digest")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        return validate_sha256(value)


class OptunaTrialBindingRecord(_StrictOptModel):
    """1-to-1 persisted binding between an Optuna trial and a logical experiment."""

    campaign_id: StrictStr
    study_name: StrictStr
    optuna_trial_number: StrictInt
    bound_experiment_id: StrictStr | None = None
    proposed_experiment_id: StrictStr
    model_type: StrictStr | None = None
    requested_hyperparameters: dict[str, Any] | None = None
    experiment_signature: StrictStr | None = None
    proposal_source: ProposalSource | None = None
    lifecycle_state: TrialLifecycleState
    intended_optuna_state: Literal["COMPLETE", "FAIL"] | None = None
    intended_objective_value: StrictFloat | None = None
    told_optuna_state: Literal["COMPLETE", "FAIL"] | None = None
    told_objective_value: StrictFloat | None = None
    last_reservation_id: StrictStr | None = None
    reason: StrictStr | None = None
    created_at_utc: StrictStr
    updated_at_utc: StrictStr

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_trial_num(cls, value: int) -> int:
        return validate_strict_int(value, minimum=0)

    @field_validator("intended_objective_value", "told_objective_value")
    @classmethod
    def _check_obj(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class ObjectiveExtractionResult(_StrictOptModel):
    """Result of validating CandidateResult for Optuna objective reporting."""

    valid: StrictBool
    objective_value: StrictFloat | None = None
    terminal_optuna_state: Literal["COMPLETE", "FAIL"]
    reason: StrictStr

    @field_validator("objective_value")
    @classmethod
    def _check_val(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("Non-finite objective value")
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class OptimizationStepResult(_StrictOptModel):
    """Structured outcome of one step executed by MockOptimizationDriver."""

    status: Literal[
        "BASELINE_COMPLETED",
        "TRIAL_COMPLETED",
        "TRIAL_FAILED",
        "RETRY_PENDING",
        "RETRY_COMPLETED",
        "RETRY_FAILED",
        "DUPLICATE_REJECTED",
        "OPTIMIZATION_CLOSED",
        "RECONCILIATION_REQUIRED",
    ]
    campaign_id: StrictStr
    run_id: StrictStr
    study_name: StrictStr | None = None
    optuna_trial_number: StrictInt | None = None
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = None
    model_type: StrictStr | None = None
    proposal_source: ProposalSource | None = None
    objective_value: StrictFloat | None = None
    optuna_trial_state: Literal["RUNNING", "COMPLETE", "FAIL"] | None = None
    trainer_invocation_count: StrictInt = Field(default=0, ge=0)
    judge_invocation_count: StrictInt = Field(default=0, ge=0, le=0)
    optimization_closed: StrictBool = False
    reconciliation_required: StrictBool = False
    budget_snapshot: BudgetSnapshot | None = None
    reason: StrictStr


class OptimizationRunSummary(_StrictOptModel):
    """Bounded driver run summary (statistics only — best_observed_auroc is NOT an approved champion)."""

    campaign_id: StrictStr
    run_id: StrictStr
    study_name: StrictStr
    steps_executed: StrictInt = Field(ge=0)
    baseline_executed: StrictBool
    trials_completed: StrictInt = Field(ge=0)
    trials_failed: StrictInt = Field(ge=0)
    duplicates_rejected: StrictInt = Field(ge=0)
    retries_executed: StrictInt = Field(ge=0)
    best_observed_auroc: StrictFloat | None = None
    best_experiment_id: StrictStr | None = None
    best_model_type: StrictStr | None = None
    optimization_closed: StrictBool
    close_reason: StrictStr | None = None
    budget_snapshot: BudgetSnapshot
    steps: tuple[OptimizationStepResult, ...]
    note: StrictStr = (
        "Synthetic study summary only (no production Judge validation, champion freeze, or clinical claim)."
    )


class OptimizationReconciliationReport(_StrictOptModel):
    """Report produced when synchronizing/reconciling CampaignRegistry and Optuna storage."""

    campaign_id: StrictStr
    study_name: StrictStr | None = None
    pending_tells_synced: StrictInt = Field(ge=0)
    orphaned_trials_failed: StrictInt = Field(ge=0)
    pre_reservation_trials_failed: StrictInt = Field(ge=0)
    interrupted_bindings_failed: StrictInt = Field(ge=0)
    reconciliation_required: StrictBool
    safe_to_continue: StrictBool
    blocking_reasons: tuple[StrictStr, ...] = ()
