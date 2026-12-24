"""Typed Pydantic proposal representations for Phase 6 experiment planning."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from agent.registry_models import ExperimentCategory
from shared.constants import MAX_ACTIVE_CAMPAIGN_ATTEMPT, SUPPORTED_MODELS
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.validators import (
    validate_attempt,
    validate_identifier,
    validate_sha256,
    validate_strict_int,
)


class ProposalSource(str, Enum):
    """Origin of a planned experiment proposal."""

    BASELINE_POLICY = "baseline_policy"
    STARTUP_COVERAGE = "startup_coverage"
    OPTUNA_TPE = "optuna_tpe"
    RETRY_POLICY = "retry_policy"


class ProposalReasonCode(str, Enum):
    """Deterministic non-LLM rationale codes describing planner selection rules."""

    INITIAL_DUMMY_BASELINE = "INITIAL_DUMMY_BASELINE"
    STARTUP_FAMILY_COVERAGE = "STARTUP_FAMILY_COVERAGE"
    OPTUNA_TPE_SUGGESTION = "OPTUNA_TPE_SUGGESTION"
    RETRY_TRANSIENT_FAILURE = "RETRY_TRANSIENT_FAILURE"


class _StrictPlannerModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class ExperimentProposal(_StrictPlannerModel):
    """Typed planner output convertible into a validated ExperimentRequest."""

    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1, le=MAX_ACTIVE_CAMPAIGN_ATTEMPT)
    model_type: StrictStr
    category: ExperimentCategory
    hyperparameters: dict[str, Any]
    experiment_signature: StrictStr
    proposal_source: ProposalSource
    optuna_trial_number: StrictInt | None = None
    reason_code: ProposalReasonCode
    rationale: StrictStr = Field(min_length=5, max_length=300)

    @field_validator("campaign_id", "run_id", "experiment_id")
    @classmethod
    def _check_lowercase_ids(cls, value: str, info) -> str:
        checked = validate_identifier(value)
        if info.field_name in ("campaign_id", "experiment_id") and checked != checked.lower():
            raise ValueError(f"{info.field_name} must use lowercase ASCII")
        return checked

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value, maximum=MAX_ACTIVE_CAMPAIGN_ATTEMPT)

    @field_validator("model_type")
    @classmethod
    def _check_model(cls, value: str) -> str:
        if value not in SUPPORTED_MODELS:
            raise ValueError(f"Unsupported model_type: {value!r}")
        return value

    @field_validator("experiment_signature")
    @classmethod
    def _check_sig(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_trial_num(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_strict_int(value, minimum=0)

    @model_validator(mode="after")
    def _check_consistency(self) -> ExperimentProposal:
        is_dummy = self.model_type == "dummy_prior"
        if is_dummy:
            if self.category != ExperimentCategory.BASELINE:
                raise ValueError("dummy_prior proposal must have category=BASELINE")
            if self.optuna_trial_number is not None:
                raise ValueError("dummy_prior baseline must not bind an Optuna trial number")
            if self.proposal_source not in (
                ProposalSource.BASELINE_POLICY,
                ProposalSource.RETRY_POLICY,
            ):
                raise ValueError("dummy_prior cannot originate from Optuna search")
        else:
            if self.category != ExperimentCategory.OPTIMIZED:
                raise ValueError("Non-dummy proposal must have category=OPTIMIZED")
            if self.optuna_trial_number is None:
                raise ValueError("Optimized proposal must carry optuna_trial_number")
        validate_initial_agent_search_parameters(
            self.model_type,
            self.hyperparameters,
            require_complete=True,
        )
        return self
