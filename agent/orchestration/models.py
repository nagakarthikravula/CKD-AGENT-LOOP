"""Typed Pydantic models and lifecycle state machine for Phase 9 autonomous orchestration."""

from __future__ import annotations

from enum import Enum
import hashlib
import json
from typing import Any, Literal, Mapping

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

from agent.feedback.models import FeedbackDecision, OrchestrationAction
from agent.optimization.trial_models import OptimizationStepResult, TrialLifecycleState
from agent.registry_models import (
    BudgetSnapshot,
    CampaignState,
    ExperimentCategory,
    LogicalExperimentState,
)
from shared.validators import validate_finite_number, validate_identifier, validate_sha256

HANDOVER_SCHEMA_VERSION = "1.1.0"
HANDOVER_DIGEST_ALGORITHM = "sha256"
HANDOVER_DIGEST_SCOPE = "complete_canonical_package_excluding_handover_digest"


class AutonomousLifecycleState(str, Enum):
    """Strict lifecycle state machine for autonomous campaign orchestration."""

    CREATED = "CREATED"
    INITIALIZED = "INITIALIZED"
    RUNNING_BASELINE = "RUNNING_BASELINE"
    OPTIMIZING = "OPTIMIZING"
    RETRY_PENDING = "RETRY_PENDING"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    PAUSED = "PAUSED"
    OPTIMIZATION_CLOSED = "OPTIMIZATION_CLOSED"
    DEVELOPMENT_EVIDENCE_READY = "DEVELOPMENT_EVIDENCE_READY"
    BLOCKED_INTEGRITY = "BLOCKED_INTEGRITY"
    FAILED_INIT = "FAILED_INIT"


ALLOWED_AUTONOMOUS_TRANSITIONS: dict[AutonomousLifecycleState, frozenset[AutonomousLifecycleState]] = {
    AutonomousLifecycleState.CREATED: frozenset({
        AutonomousLifecycleState.INITIALIZED,
        AutonomousLifecycleState.FAILED_INIT,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.INITIALIZED: frozenset({
        AutonomousLifecycleState.RUNNING_BASELINE,
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
        AutonomousLifecycleState.FAILED_INIT,
    }),
    AutonomousLifecycleState.RUNNING_BASELINE: frozenset({
        AutonomousLifecycleState.INITIALIZED,
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.OPTIMIZING: frozenset({
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.RETRY_PENDING: frozenset({
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.PAUSED: frozenset({
        AutonomousLifecycleState.INITIALIZED,
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.RECONCILIATION_REQUIRED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.RECONCILIATION_REQUIRED: frozenset({
        AutonomousLifecycleState.INITIALIZED,
        AutonomousLifecycleState.OPTIMIZING,
        AutonomousLifecycleState.RETRY_PENDING,
        AutonomousLifecycleState.PAUSED,
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    # Terminal / permanent closure states never reopen to OPTIMIZING / RETRY_PENDING / PAUSED
    AutonomousLifecycleState.OPTIMIZATION_CLOSED: frozenset({
        AutonomousLifecycleState.OPTIMIZATION_CLOSED,
        AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY: frozenset({
        AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.BLOCKED_INTEGRITY: frozenset({
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
    AutonomousLifecycleState.FAILED_INIT: frozenset({
        AutonomousLifecycleState.FAILED_INIT,
        AutonomousLifecycleState.BLOCKED_INTEGRITY,
    }),
}


class _StrictOrchModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class OptimizationClosureRecord(_StrictOrchModel):
    """Durable, non-reopenable closure summary for an autonomous optimization campaign."""

    closure_id: StrictStr
    campaign_id: StrictStr
    policy_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    study_name: StrictStr | None = None
    close_reason: StrictStr
    closed_at_utc: StrictStr
    baseline_status: StrictStr
    baseline_auroc: StrictFloat | None = None
    total_logical_experiments: StrictInt = Field(ge=0)
    succeeded_experiments: StrictInt = Field(ge=0)
    failed_experiments: StrictInt = Field(ge=0)
    retries_used: StrictInt = Field(ge=0)
    duplicate_proposals_count: StrictInt = Field(ge=0)
    best_observed_experiment_id: StrictStr | None = None
    best_observed_model_type: StrictStr | None = None
    best_observed_oof_auroc: StrictFloat | None = None
    synthetic_handover_disclaimer: StrictStr = (
        "Development optimization closure only; NOT clinical approval, champion freeze, or final evaluation authorization."
    )

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("policy_sha256", "dataset_fingerprint", "split_manifest_id")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("baseline_auroc", "best_observed_oof_auroc")
    @classmethod
    def _check_auroc(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class DevelopmentCandidateSummary(_StrictOrchModel):
    """Verified development candidate metadata prepared for external Judge inspection."""

    experiment_id: StrictStr
    model_type: StrictStr
    category: ExperimentCategory
    logical_state: LogicalExperimentState
    attempts_count: StrictInt = Field(ge=0)
    experiment_signature: StrictStr
    oof_auroc: StrictFloat | None = None
    artifact_id: StrictStr | None = None
    artifact_uri: StrictStr | None = None
    provenance_sha256: StrictStr | None = None

    @field_validator("oof_auroc")
    @classmethod
    def _check_oof_auroc(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)

    @field_validator("experiment_signature")
    @classmethod
    def _check_sig(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("provenance_sha256")
    @classmethod
    def _check_prov_sha(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_sha256(value)


class HandoverTrialBindingSummary(_StrictOrchModel):
    """Canonical synchronized trial-binding snapshot bound into DevelopmentHandoverPackage."""

    optuna_trial_number: StrictInt = Field(ge=0)
    proposed_experiment_id: StrictStr
    bound_experiment_id: StrictStr | None = None
    model_type: StrictStr | None = None
    lifecycle_state: TrialLifecycleState
    told_optuna_state: Literal["COMPLETE", "FAIL"] | None = None
    told_objective_value: StrictFloat | None = None
    experiment_signature: StrictStr | None = None
    last_reservation_id: StrictStr | None = None

    @field_validator("told_objective_value")
    @classmethod
    def _check_obj(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)

    @field_validator("experiment_signature")
    @classmethod
    def _check_sig(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_sha256(value)


class DevelopmentHandoverPackage(_StrictOrchModel):
    """Agent-local mock development handover package (NOT an authoritative Member 3 Judge contract)."""

    handover_schema_version: Literal["1.1.0"] = HANDOVER_SCHEMA_VERSION
    handover_digest_algorithm: Literal["sha256"] = HANDOVER_DIGEST_ALGORITHM
    handover_digest_scope: Literal["complete_canonical_package_excluding_handover_digest"] = (
        HANDOVER_DIGEST_SCOPE
    )
    package_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    production_approved: Literal[False] = False
    champion_frozen: Literal[False] = False
    official_validation_performed: Literal[False] = False
    final_evaluation_authorized: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    campaign_id: StrictStr
    policy_sha256: StrictStr
    dataset_version: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr
    training_protocol_version: StrictStr
    study_name: StrictStr | None = None
    closure_record: OptimizationClosureRecord
    budget_snapshot: BudgetSnapshot
    baseline_summary: DevelopmentCandidateSummary
    succeeded_optimized_candidates: tuple[DevelopmentCandidateSummary, ...]
    failed_candidates_summaries: tuple[DevelopmentCandidateSummary, ...] = ()
    failed_candidates_count: StrictInt = Field(ge=0)
    trial_bindings_summary: tuple[HandoverTrialBindingSummary, ...] = ()
    unused_waiting_startup_trials: tuple[StrictInt, ...] = ()
    best_observed_experiment_id: StrictStr | None = None
    best_observed_oof_auroc: StrictFloat | None = None
    feedback_decisions_count: StrictInt = Field(ge=0)
    feedback_decision_digests: tuple[StrictStr, ...] = ()
    handover_ready_verified: Literal[True] = True
    verified_unresolved_attempts: Literal[0] = 0
    verified_pending_tells: Literal[0] = 0
    verified_blocked_integrity: Literal[False] = False
    created_at_utc: StrictStr
    handover_digest: StrictStr
    disclaimer: StrictStr = (
        "Agent-local mock development evidence handover for external Judge inspection only; "
        "NOT an authoritative Member 3 Judge contract or clinical approval."
    )

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("policy_sha256", "dataset_fingerprint", "split_manifest_id", "handover_digest")
    @classmethod
    def _check_digests(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("best_observed_oof_auroc")
    @classmethod
    def _check_best_auroc(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


def compute_handover_package_preimage(payload: DevelopmentHandoverPackage | Mapping[str, Any]) -> bytes:
    """Serialize complete canonical preimage (all package fields excluding `handover_digest`)."""

    raw = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    raw.pop("handover_digest", None)
    encoded = json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return encoded


def compute_handover_package_digest(payload: DevelopmentHandoverPackage | Mapping[str, Any]) -> str:
    """Compute SHA-256 checksum over the complete canonical handover preimage."""

    return hashlib.sha256(compute_handover_package_preimage(payload)).hexdigest()


class AutonomousCampaignSummary(_StrictOrchModel):
    """Structured campaign status view covering all required Phase 9 observability fields."""

    campaign_id: StrictStr
    lifecycle_state: AutonomousLifecycleState
    campaign_state: CampaignState
    execution_mode: StrictStr
    study_name: StrictStr | None = None
    optimization_closed: StrictBool
    paused: StrictBool
    blocked_integrity: StrictBool
    reconciliation_required: StrictBool
    budget_snapshot: BudgetSnapshot
    baseline_status: StrictStr
    best_observed_oof_auroc: StrictFloat | None = None
    best_observed_experiment_id: StrictStr | None = None
    best_observed_model_type: StrictStr | None = None
    last_feedback_action: OrchestrationAction | None = None
    handover_ready: StrictBool
    note: StrictStr = (
        "Synthetic mock development status only (no champion selection, no official validation, no final approval)."
    )


class AutonomousStepOutcome(_StrictOrchModel):
    """Result returned by a single bounded controller step."""

    campaign_id: StrictStr
    run_id: StrictStr
    lifecycle_state: AutonomousLifecycleState
    step_executed: StrictBool
    optimization_step: OptimizationStepResult | None = None
    feedback_decision: FeedbackDecision | None = None
    closure_record: OptimizationClosureRecord | None = None
    blocked_reason: StrictStr | None = None
    no_progress_streak: StrictInt = Field(default=0, ge=0)
    summary: AutonomousCampaignSummary


class AutonomousRunResult(_StrictOrchModel):
    """Complete result returned by AutonomousCampaignController.run_campaign(...)."""

    campaign_id: StrictStr
    run_id: StrictStr
    steps_executed: StrictInt = Field(ge=0)
    final_lifecycle_state: AutonomousLifecycleState
    terminated_reason: StrictStr
    steps: tuple[AutonomousStepOutcome, ...]
    closure_record: OptimizationClosureRecord | None = None
    summary: AutonomousCampaignSummary
