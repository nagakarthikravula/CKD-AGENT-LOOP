"""Trusted Phase 8 training request validation, authorization boundaries, and dataset/split checks.

Hardened under M1-A15:
- P8-R01: Integrates persistent assignment-wide fit ledger & strict zero-predictive-fit gate under M1-A15.
- P8-R02: Verifies ResearchDatasetContext HMAC loader provenance (`verify_trusted_synthetic_context_provenance`).
- P8-R03: Enforces fixed non-interpolated public error messages and strict value-validated `safe_context`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import pandas as pd

from ml.config import METADATA_EXCLUSIONS, PRIMARY_TARGET_COLUMN, TARGET_EXCLUSIONS
from ml.cross_validation import (
    CV_PROTOCOL_VERSION,
    EXPECTED_N_SPLITS,
    GroupedCVSplitCollection,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
)
from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS
from ml.metric_validation import APPROVED_DECISION_THRESHOLD
from ml.model_configuration import (
    APPROVED_PHASE6_MODEL_IDS,
    ModelConfigurationError,
    ValidatedModelConfiguration,
    load_accepted_development_config,
    validate_model_configuration,
)
from ml.model_weighting import (
    ACTIVE_DEVELOPMENT_WEIGHTING_POLICIES_BY_MODEL,
    ModelWeightingResolution,
    WeightingPolicy,
    resolve_model_weighting,
    validate_active_development_weighting,
)
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_PROVENANCE_MODE,
    SYNTHETIC_TEST_PROVENANCE_MODE,
    ResearchDatasetContext,
    verify_trusted_actual_context_provenance,
    verify_trusted_synthetic_context_provenance,
)

TRAINING_PIPELINE_PROTOCOL_VERSION = PREPROCESSING_PROTOCOL_VERSION
TRAINING_AUTHORIZATION_MODE_SYNTHETIC = "synthetic-research"
TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING = "synthetic-nonfitting-validation"
TRAINING_AUTHORIZATION_MODE_ACTUAL = "actual-research"
APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE = "M1-A15-FOCUSED-REMEDIATION-NO-PREDICTIVE-FIT-01"
APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE = "M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01"
APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE = "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01"
APPROVED_M1_A19_STAGE8D_AUTH_REFERENCE = "M1-A19-STAGE8D-V2-DEVELOPMENT-PREPROCESSING-ONLY-01"
APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE = "M1-A20-STAGE8E-V2-DEVELOPMENT-15FIT-01"
APPROVED_M1_A22_PHASE10_AUTH_REFERENCE = "M1-A22-PHASE10-OPTIONC-18FIT-ARTIFACT-MLFLOW-01"
# Historical M1-A14 and superseded M1-A15/M1-A19 tokens retained in blocklist as non-reusable
EXPIRED_STAGE8ABC_AUTH_REFERENCE = "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01"
APPROVED_STAGE8ABC_AUTH_REFERENCE = APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE

SYNTHETIC_EXECUTION_SCOPE = "DEVELOPMENT_TRAINING_SYNTHETIC_ONLY"
ACTUAL_DEV_EXECUTION_SCOPE = "RESEARCH_V2_DEVELOPMENT_TRAINING_ONLY"
DEFAULT_CUMULATIVE_FIT_BUDGET = 60
DEFAULT_MAX_SYNTHETIC_ROWS = 300
DEFAULT_MAX_SYNTHETIC_PATIENTS = 100
DEFAULT_MAX_RUN_SECONDS = 600.0
STAGE8E_MAX_RUN_SECONDS = 1200.0
STAGE8E_MAX_CUMULATIVE_SECONDS = 3600.0
PHASE10_MAX_RUN_SECONDS = 1800.0
PHASE10_MAX_CUMULATIVE_SECONDS = 5400.0

_HISTORICAL_AUTH_REFERENCES: frozenset[str] = frozenset(
    {
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A12-SYNTHETIC-ONLY-01",
        "M1-A13-SYNTHETIC-METRICS-ONLY-01",
        EXPIRED_STAGE8ABC_AUTH_REFERENCE,
        APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE,
        APPROVED_M1_A19_STAGE8D_AUTH_REFERENCE,
    }
)
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_SAFE_ERROR_KEYS: frozenset[str] = frozenset(
    {
        "model_type",
        "mode",
        "stage",
        "fold_id",
        "parameter_name",
        "policy",
        "expected_count",
        "observed_count",
        "access_state",
        "budget_used",
        "budget_limit",
    }
)

_APPROVED_MODES: frozenset[str] = frozenset(
    {
        TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
        TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        TRAINING_AUTHORIZATION_MODE_ACTUAL,
    }
)
_APPROVED_STAGES: frozenset[str] = frozenset(
    {
        "training",
        "authorization",
        "budget_init",
        "fit_budget",
        "ledger_validation",
        "predictive_fit_tripwire",
        "request_validation",
        "weighting_validation",
        "dataset_validation",
        "provenance_validation",
        "split_validation",
        "pipeline_construction",
        "effective_configuration_verification",
        "lifecycle_verification",
        "preprocessing_validation",
        "preprocessing_transform",
        "estimator_fit",
        "held_out_prediction",
        "prediction_validation",
        "fold_metrics",
        "oof_assembly",
        "oof_aggregation",
        "result_validation",
        "result_construction",
    }
)
_APPROVED_ACCESS_STATES: frozenset[str] = frozenset(
    {
        "REJECTED_BEFORE_ACCESS",
        "ACCESS_ATTEMPTED",
        "ACCESS_COMPLETED",
        "ACCESS_STATUS_UNKNOWN",
    }
)
_APPROVED_PARAMETER_NAMES: frozenset[str] = frozenset(
    {
        "C",
        "penalty",
        "class_weight",
        "solver",
        "max_iter",
        "random_state",
        "n_estimators",
        "max_depth",
        "min_samples_split",
        "min_samples_leaf",
        "max_features",
        "bootstrap",
        "warm_start",
        "n_jobs",
        "learning_rate",
        "subsample",
        "colsample_bytree",
        "min_child_weight",
        "reg_lambda",
        "scale_pos_weight",
        "gamma",
        "reg_alpha",
        "tree_method",
        "eval_metric",
        "objective",
        "device",
    }
)
_APPROVED_POLICIES: frozenset[str] = frozenset(p.value for p in WeightingPolicy)


class TrainingErrorCode(str, Enum):
    """Structured fail-closed error taxonomy for Phase 8 training orchestration."""

    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    INVALID_TRAINING_REQUEST = "INVALID_TRAINING_REQUEST"
    INVALID_DATASET_CONTEXT = "INVALID_DATASET_CONTEXT"
    DATASET_PROVENANCE_MISMATCH = "DATASET_PROVENANCE_MISMATCH"
    INVALID_GROUPED_SPLIT = "INVALID_GROUPED_SPLIT"
    UNSUPPORTED_MODEL = "UNSUPPORTED_MODEL"
    INVALID_HYPERPARAMETER = "INVALID_HYPERPARAMETER"
    UNSUPPORTED_WEIGHTING_POLICY = "UNSUPPORTED_WEIGHTING_POLICY"
    INVALID_RESOLVED_WEIGHTING_VALUE = "INVALID_RESOLVED_WEIGHTING_VALUE"
    EFFECTIVE_CONFIGURATION_MISMATCH = "EFFECTIVE_CONFIGURATION_MISMATCH"
    PRE_FITTED_COMPONENT_DETECTED = "PRE_FITTED_COMPONENT_DETECTED"
    PREPROCESSING_FAILURE = "PREPROCESSING_FAILURE"
    ESTIMATOR_FITTING_FAILURE = "ESTIMATOR_FITTING_FAILURE"
    PREDICTION_FAILURE = "PREDICTION_FAILURE"
    METRIC_VALIDATION_FAILURE = "METRIC_VALIDATION_FAILURE"
    OOF_ALIGNMENT_FAILURE = "OOF_ALIGNMENT_FAILURE"
    INCOMPLETE_FOLD_EXECUTION = "INCOMPLETE_FOLD_EXECUTION"
    RESOURCE_BUDGET_EXCEEDED = "RESOURCE_BUDGET_EXCEEDED"


# P8-R03: Static fixed public messages per error code (zero caller-input/exception interpolation)
_PUBLIC_ERROR_MESSAGES: dict[TrainingErrorCode, str] = {
    TrainingErrorCode.AUTHORIZATION_DENIED: "Execution authorization was denied for the requested mode or scope.",
    TrainingErrorCode.INVALID_TRAINING_REQUEST: "The training request failed structural or policy validation.",
    TrainingErrorCode.INVALID_DATASET_CONTEXT: "The dataset context failed schema, alignment, or integrity validation.",
    TrainingErrorCode.DATASET_PROVENANCE_MISMATCH: "The dataset context failed trusted synthetic loader provenance verification.",
    TrainingErrorCode.INVALID_GROUPED_SPLIT: "The grouped cross-validation split failed validation or zero-overlap checks.",
    TrainingErrorCode.UNSUPPORTED_MODEL: "The requested model identifier is not supported.",
    TrainingErrorCode.INVALID_HYPERPARAMETER: "One or more hyperparameters failed active development domain validation.",
    TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY: "The requested weighting policy is not permitted in active development training.",
    TrainingErrorCode.INVALID_RESOLVED_WEIGHTING_VALUE: "The resolved class or sample weighting value is outside the permitted domain.",
    TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH: "The live pipeline effective configuration failed reference correspondence verification.",
    TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED: "A pre-fitted or reused pipeline component was detected before fitting.",
    TrainingErrorCode.PREPROCESSING_FAILURE: "Preprocessing validation or transformation failed.",
    TrainingErrorCode.ESTIMATOR_FITTING_FAILURE: "Predictive estimator fitting failed or was blocked.",
    TrainingErrorCode.PREDICTION_FAILURE: "Held-out prediction generation or strict interface validation failed.",
    TrainingErrorCode.METRIC_VALIDATION_FAILURE: "Evaluation metric input or calculation failed validation.",
    TrainingErrorCode.OOF_ALIGNMENT_FAILURE: "Out-of-fold prediction record integrity or alignment failed verification.",
    TrainingErrorCode.INCOMPLETE_FOLD_EXECUTION: "Complete five-fold cross-validation did not complete atomically.",
    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED: "Assignment fit allowance, ledger state, or resource budget check failed.",
}


def sanitize_training_error_context(context: Mapping[str, Any] | None) -> dict[str, Any]:
    """Strictly validate BOTH keys and values against approved enums & bounded integers (P8-R03)."""
    if not isinstance(context, Mapping) or not context:
        return {}
    out: dict[str, Any] = {}
    for k, v in context.items():
        if not isinstance(k, str) or k not in _SAFE_ERROR_KEYS:
            continue
        if k == "model_type":
            out[k] = v if (isinstance(v, str) and v in APPROVED_PHASE6_MODEL_IDS) else "<REDACTED_MODEL>"
        elif k == "mode":
            out[k] = v if (isinstance(v, str) and v in _APPROVED_MODES) else "<UNSUPPORTED_MODE>"
        elif k == "stage":
            out[k] = v if (isinstance(v, str) and v in _APPROVED_STAGES) else "training"
        elif k == "parameter_name":
            out[k] = v if (isinstance(v, str) and v in _APPROVED_PARAMETER_NAMES) else "<UNTRUSTED_PARAM>"
        elif k == "policy":
            out[k] = v if (isinstance(v, str) and v in _APPROVED_POLICIES) else "<UNTRUSTED_POLICY>"
        elif k == "access_state":
            out[k] = v if (isinstance(v, str) and v in _APPROVED_ACCESS_STATES) else "ACCESS_STATUS_UNKNOWN"
        elif k in {"fold_id", "expected_count", "observed_count", "budget_used", "budget_limit"}:
            if not isinstance(v, bool) and isinstance(v, int) and 0 <= v <= 1_000_000:
                out[k] = int(v)
    return out


class TrainingPipelineError(Exception):
    """Fail-closed sanitized exception emitting fixed public messages without leaking inputs or tracebacks."""

    def __init__(
        self,
        code: TrainingErrorCode,
        internal_message: str = "",
        *,
        stage: str = "training",
        safe_context: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.stage = stage if (isinstance(stage, str) and stage in _APPROVED_STAGES) else "training"
        self.safe_context = sanitize_training_error_context(safe_context)
        self.public_message = _PUBLIC_ERROR_MESSAGES[code]
        # Internal note preserved strictly on private attribute; never emitted in str(self) or to_dict()
        self._internal_diagnostic = str(internal_message)
        super().__init__(f"[{code.value}] {self.public_message}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code.value,
            "stage": self.stage,
            "message": f"[{self.code.value}] {self.public_message}",
            "safe_context": dict(self.safe_context),
        }


@dataclass(frozen=True)
class ResearchTrainingRequest:
    """Validated local research training request preserving Member 2 contract field semantics."""

    campaign_id: str
    trial_id: str
    model_type: str
    hyperparameters: Mapping[str, Any]
    dataset_fingerprint: str
    weighting_policy: str | None = None
    calibration_method: str = "none"
    decision_threshold: float = APPROVED_DECISION_THRESHOLD
    cv_protocol_version: str = CV_PROTOCOL_VERSION
    execution_scope: str = SYNTHETIC_EXECUTION_SCOPE


@dataclass(frozen=True)
class ResearchTrainingExecutionContext:
    """Execution governance context enforcing default denial and explicit bounds."""

    mode: str = TRAINING_AUTHORIZATION_MODE_SYNTHETIC
    authorized: bool = False
    authorization_reference: str | None = None
    allow_actual_data: bool = False
    runtime_n_jobs: int | None = None
    max_fit_attempts: int = DEFAULT_CUMULATIVE_FIT_BUDGET
    max_synthetic_rows: int = DEFAULT_MAX_SYNTHETIC_ROWS
    max_synthetic_patients: int = DEFAULT_MAX_SYNTHETIC_PATIENTS
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS
    cpu_only: bool = True
    ledger_path: Path | None = None


@dataclass
class FitBudgetTracker:
    """Process-local fit reservation counter strictly capped by assignment-wide effective allowance."""

    max_fit_attempts: int = 0
    attempts_used: int = 0
    per_model_attempts: dict[str, int] = field(default_factory=dict)
    attempt_records: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_fit_attempts, bool)
            or not isinstance(self.max_fit_attempts, int)
            or not (0 <= self.max_fit_attempts <= DEFAULT_CUMULATIVE_FIT_BUDGET)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Invalid max_fit_attempts bound.",
                stage="budget_init",
                safe_context={"budget_limit": DEFAULT_CUMULATIVE_FIT_BUDGET},
            )

    @property
    def remaining(self) -> int:
        return max(0, self.max_fit_attempts - self.attempts_used)

    def constrain_to_effective_allowance(self, effective_allowance: int) -> None:
        """Tighten tracker bound to min(tracker.max_fit_attempts, effective_allowance); never increases."""
        if (
            isinstance(effective_allowance, bool)
            or not isinstance(effective_allowance, int)
            or effective_allowance < 0
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Invalid effective_allowance bound.",
                stage="budget_init",
            )
        self.max_fit_attempts = min(self.max_fit_attempts, effective_allowance)

    def reserve_attempt(self, *, model_type: str, fold_id: int, run_label: str = "training") -> int:
        if self.attempts_used >= self.max_fit_attempts:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Predictive fit budget exhausted.",
                stage="fit_budget",
                safe_context={
                    "model_type": model_type,
                    "fold_id": fold_id,
                    "budget_used": self.attempts_used,
                    "budget_limit": self.max_fit_attempts,
                },
            )
        self.attempts_used += 1
        self.per_model_attempts[model_type] = self.per_model_attempts.get(model_type, 0) + 1
        seq_id = self.attempts_used
        self.attempt_records.append(
            {
                "attempt_seq": seq_id,
                "model_type": model_type,
                "fold_id": fold_id,
                "run_label": run_label,
                "status": "STARTED",
            }
        )
        return seq_id

    def finalize_attempt(self, seq_id: int, *, status: str) -> None:
        for rec in self.attempt_records:
            if rec["attempt_seq"] == seq_id:
                rec["status"] = status
                return


def validate_training_authorization(
    ctx: ResearchTrainingExecutionContext,
    *,
    allow_nonfitting_orchestration: bool = False,
) -> dict[str, Any]:
    """Validate execution mode, ledger state, and strict zero-predictive-fit policy under M1-A15."""
    from ml.training_accounting import (
        DEFAULT_ASSIGNMENT_LEDGER_PATH,
        load_assignment_ledger,
        resolve_authorization_fit_allowance,
    )

    if not isinstance(ctx, ResearchTrainingExecutionContext):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Invalid execution_context type.",
            stage="authorization",
            safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.mode == TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING and ctx.allow_actual_data is True:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Actual V2 data access prohibited in nonfitting mode.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    is_stage8e_actual = (
        ctx.mode == TRAINING_AUTHORIZATION_MODE_ACTUAL
        and ctx.allow_actual_data is True
        and ctx.authorization_reference in {APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE, APPROVED_M1_A22_PHASE10_AUTH_REFERENCE}
        and not allow_nonfitting_orchestration
    )
    if (ctx.mode == TRAINING_AUTHORIZATION_MODE_ACTUAL or ctx.allow_actual_data is True) and not is_stage8e_actual:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Actual V2 training disabled.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.mode not in {
        TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
        TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        TRAINING_AUTHORIZATION_MODE_ACTUAL,
    }:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Unsupported execution mode.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.authorized is not True:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Execution disabled by default.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.authorization_reference in _HISTORICAL_AUTH_REFERENCES:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Historical authorization reference cannot be reused.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if (
        isinstance(ctx.authorization_reference, str)
        and ctx.authorization_reference.startswith("SIMULATION_")
    ) or ctx.authorization_reference not in {
        APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE,
        APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE,
        APPROVED_M1_A22_PHASE10_AUTH_REFERENCE,
    }:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Invalid or non-genuine authorization_reference.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.authorization_reference in {APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE, APPROVED_M1_A22_PHASE10_AUTH_REFERENCE} and not is_stage8e_actual:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Actual V2 authorization reference requires mode='actual-research' and allow_actual_data=True.",
            stage="authorization",
            safe_context={"mode": ctx.mode, "access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if ctx.cpu_only is not True:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "cpu_only must be True.",
            stage="authorization",
        )
    if not is_stage8e_actual:
        if (
            isinstance(ctx.max_synthetic_rows, bool)
            or not isinstance(ctx.max_synthetic_rows, int)
            or not (1 <= ctx.max_synthetic_rows <= DEFAULT_MAX_SYNTHETIC_ROWS)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "max_synthetic_rows exceeded.",
                stage="authorization",
            )
        if (
            isinstance(ctx.max_synthetic_patients, bool)
            or not isinstance(ctx.max_synthetic_patients, int)
            or not (1 <= ctx.max_synthetic_patients <= DEFAULT_MAX_SYNTHETIC_PATIENTS)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "max_synthetic_patients exceeded.",
                stage="authorization",
            )
    max_allowed_seconds = (
        PHASE10_MAX_RUN_SECONDS
        if ctx.authorization_reference == APPROVED_M1_A22_PHASE10_AUTH_REFERENCE
        else (STAGE8E_MAX_RUN_SECONDS if is_stage8e_actual else DEFAULT_MAX_RUN_SECONDS)
    )
    if (
        not isinstance(ctx.max_run_seconds, (int, float))
        or isinstance(ctx.max_run_seconds, bool)
        or not math.isfinite(float(ctx.max_run_seconds))
        or not (0.0 < float(ctx.max_run_seconds) <= max_allowed_seconds)
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "max_run_seconds invalid.",
            stage="authorization",
        )

    ledger_target = ctx.ledger_path if ctx.ledger_path is not None else DEFAULT_ASSIGNMENT_LEDGER_PATH
    snap = load_assignment_ledger(
        ledger_target,
        expected_authorization_reference=ctx.authorization_reference,
    )
    if snap.authorization_state != "ACTIVE":
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Assignment ledger authorization has been closed and permits no further execution.",
            stage="authorization",
            safe_context={
                "mode": ctx.mode,
                "access_state": "REJECTED_BEFORE_ACCESS",
                "budget_used": snap.total_cumulative_used,
                "budget_limit": snap.original_assignment_ceiling,
            },
        )
    policy_allowance = resolve_authorization_fit_allowance(ctx.authorization_reference)
    bk = snap.compute_allowance_breakdown()
    if (
        isinstance(ctx.max_fit_attempts, bool)
        or not isinstance(ctx.max_fit_attempts, int)
        or ctx.max_fit_attempts < 0
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "max_fit_attempts must be a non-negative integer.",
            stage="authorization",
        )
    effective_allowance = min(
        bk["effective_remaining"],
        policy_allowance,
        int(ctx.max_fit_attempts),
    )

    if ctx.mode == TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING and allow_nonfitting_orchestration:
        return {
            "mode": ctx.mode,
            "authorized": True,
            "authorization_reference": ctx.authorization_reference,
            "actual_access_state": "REJECTED_BEFORE_ACCESS",
            "effective_predictive_fit_allowance": effective_allowance,
            "historical_imported_usage": snap.historical_imported_usage,
            "original_assignment_ceiling": snap.original_assignment_ceiling,
            "nonfitting_orchestration_only": True,
        }

    # Predictive fitting allowance in M1-A16 is strictly 0! Fail closed before any fit.
    if effective_allowance <= 0:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Predictive estimator fitting authorization is 0 under M1-A16.",
            stage="authorization",
            safe_context={
                "mode": ctx.mode,
                "access_state": "REJECTED_BEFORE_ACCESS",
                "budget_used": snap.total_cumulative_used,
                "budget_limit": snap.original_assignment_ceiling,
            },
        )

    return {
        "mode": ctx.mode,
        "authorized": True,
        "authorization_reference": ctx.authorization_reference,
        "actual_access_state": "STAGE8E_AUTHORIZED_V2_ONLY" if is_stage8e_actual else "REJECTED_BEFORE_ACCESS",
        "effective_predictive_fit_allowance": effective_allowance,
    }


def _validate_safe_id(val: Any) -> str:
    if not isinstance(val, str) or not _SAFE_ID_RE.fullmatch(val) or ".." in val:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Invalid campaign/trial identifier.",
            stage="request_validation",
        )
    return val


def validate_training_request(
    request: ResearchTrainingRequest,
    *,
    runtime_n_jobs: int | None = None,
    allowed_execution_scopes: tuple[str, ...] = (SYNTHETIC_EXECUTION_SCOPE,),
) -> tuple[ValidatedModelConfiguration, ModelWeightingResolution]:
    """Validate request identifiers, active HP domains, and active weighting policies."""
    if not isinstance(request, ResearchTrainingRequest):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Invalid request type.",
            stage="request_validation",
        )

    _validate_safe_id(request.campaign_id)
    _validate_safe_id(request.trial_id)

    if not isinstance(request.dataset_fingerprint, str) or not _SHA256_RE.fullmatch(request.dataset_fingerprint):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Invalid dataset_fingerprint format.",
            stage="request_validation",
        )
    if request.calibration_method != "none":
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Calibration fitting prohibited.",
            stage="request_validation",
        )
    if (
        isinstance(request.decision_threshold, bool)
        or not isinstance(request.decision_threshold, (int, float))
        or float(request.decision_threshold) != APPROVED_DECISION_THRESHOLD
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Decision threshold modification prohibited.",
            stage="request_validation",
        )
    if request.cv_protocol_version != CV_PROTOCOL_VERSION:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Unsupported cv_protocol_version.",
            stage="request_validation",
        )
    if request.execution_scope not in allowed_execution_scopes:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Invalid execution_scope.",
            stage="request_validation",
        )

    if not isinstance(request.model_type, str) or request.model_type not in APPROVED_PHASE6_MODEL_IDS:
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_MODEL,
            "Unsupported model identifier.",
            stage="request_validation",
            safe_context={"model_type": request.model_type if isinstance(request.model_type, str) else ""},
        )

    if request.weighting_policy is not None and not isinstance(request.weighting_policy, str):
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            "Invalid weighting_policy type.",
            stage="request_validation",
            safe_context={"model_type": request.model_type},
        )

    dev_cfg = load_accepted_development_config()
    if dev_cfg.scientific_metrics.calibration_method != "none":
        raise TrainingPipelineError(
            TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
            "Unexpected calibration method in config.",
            stage="request_validation",
        )

    try:
        vcfg = validate_model_configuration(
            request.model_type,
            request.hyperparameters,
            weighting_policy=request.weighting_policy,
            runtime_n_jobs=runtime_n_jobs,
            dev_config=dev_cfg,
        )
    except ModelConfigurationError as exc:
        err_code = TrainingErrorCode.INVALID_HYPERPARAMETER
        if exc.code.value == "UNSUPPORTED_WEIGHTING_POLICY":
            err_code = TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY
        elif exc.code.value == "UNSUPPORTED_MODEL_IDENTIFIER":
            err_code = TrainingErrorCode.UNSUPPORTED_MODEL
        elif exc.code.value in ("OUT_OF_RANGE_PARAMETER",) and exc.safe_context.get("parameter_name") in (
            "scale_pos_weight",
            "class_weight",
        ):
            err_code = TrainingErrorCode.INVALID_RESOLVED_WEIGHTING_VALUE
        raise TrainingPipelineError(
            err_code,
            "Model configuration validation failed.",
            stage="request_validation",
            safe_context=exc.safe_context,
        ) from None

    scale_choice = vcfg.validated_hyperparameters.get("scale_pos_weight") if request.model_type == "xgboost" else None
    try:
        w_res = resolve_model_weighting(
            request.model_type,
            policy=vcfg.requested_weighting_policy,
            scale_pos_weight_choice=scale_choice if vcfg.requested_weighting_policy != "training_fold_ratio" else None,
        )
        validate_active_development_weighting(request.model_type, w_res)
    except ModelConfigurationError as exc:
        err_code = (
            TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY
            if exc.code.value in ("UNSUPPORTED_WEIGHTING_POLICY", "INVALID_TRAINING_FOLD_LABELS")
            else TrainingErrorCode.INVALID_RESOLVED_WEIGHTING_VALUE
        )
        raise TrainingPipelineError(
            err_code,
            "Active weighting policy validation failed.",
            stage="weighting_validation",
            safe_context=exc.safe_context,
        ) from None

    return vcfg, w_res


def validate_synthetic_dataset_and_splits(
    dataset_context: Any,
    *,
    expected_dataset_fingerprint: str,
    max_synthetic_rows: int = DEFAULT_MAX_SYNTHETIC_ROWS,
    max_synthetic_patients: int = DEFAULT_MAX_SYNTHETIC_PATIENTS,
) -> tuple[ResearchDatasetContext, GroupedCVSplitCollection, dict[str, Any]]:
    """Validate loader HMAC provenance (P8-R02), strict schema, and 5-fold grouped splits."""
    if not isinstance(dataset_context, ResearchDatasetContext):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Expected ResearchDatasetContext instance.",
            stage="dataset_validation",
        )

    if dataset_context.provenance_mode == RESEARCH_PROVENANCE_MODE:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Actual provenance prohibited in synthetic mode.",
            stage="provenance_validation",
        )
    if dataset_context.provenance_mode != SYNTHETIC_TEST_PROVENANCE_MODE:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Invalid provenance_mode.",
            stage="provenance_validation",
        )
    if dataset_context.dataset_scope != RESEARCH_DATASET_SCOPE:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Invalid dataset_scope.",
            stage="dataset_validation",
        )
    if dataset_context.production_lineage_eligible is not False or dataset_context.restricted_runtime_isolation_verified is not False:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Invalid lineage flags.",
            stage="provenance_validation",
        )

    # Verify HMAC-bound loader origin AND full frame/report integrity (P8-R02)
    try:
        verify_trusted_synthetic_context_provenance(dataset_context)
    except Exception:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Dataset context failed trusted loader provenance check.",
            stage="provenance_validation",
        ) from None

    X = dataset_context.X
    y = dataset_context.y
    groups = dataset_context.groups
    if not isinstance(X, pd.DataFrame) or not isinstance(y, pd.Series) or not isinstance(groups, pd.Series):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Invalid X/y/groups types.",
            stage="dataset_validation",
        )
    cols = tuple(X.columns)
    prohibited = set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS) | {PRIMARY_TARGET_COLUMN}
    if any(c in prohibited or str(c).startswith(("future_", "simulated_decline_")) for c in cols):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Prohibited metadata or target column present.",
            stage="dataset_validation",
        )
    if cols != ORDERED_V2_PREDICTORS:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Feature ordering mismatch.",
            stage="dataset_validation",
        )
    if len(X) != len(y) or len(X) != len(groups) or len(X) == 0:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Row count mismatch.",
            stage="dataset_validation",
        )
    if len(X) > max_synthetic_rows:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Synthetic row cap exceeded.",
            stage="dataset_validation",
            safe_context={"observed_count": int(len(X)), "expected_count": int(max_synthetic_rows)},
        )
    if int(groups.nunique()) > max_synthetic_patients:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Synthetic patient cap exceeded.",
            stage="dataset_validation",
            safe_context={"observed_count": int(groups.nunique()), "expected_count": int(max_synthetic_patients)},
        )
    if dataset_context.canonical_dataset_fingerprint != expected_dataset_fingerprint:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Fingerprint mismatch against request.",
            stage="provenance_validation",
        )
    if not X.index.equals(y.index) or not X.index.equals(groups.index):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Index alignment mismatch.",
            stage="dataset_validation",
        )

    try:
        splits = build_grouped_cv_splits(dataset_context)
        split_diag = validate_grouped_cv_splits(splits, dataset_context=dataset_context)
    except Exception:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Grouped CV split construction or validation failed.",
            stage="split_validation",
        ) from None

    if len(splits.folds) != EXPECTED_N_SPLITS or not split_diag.get("zero_patient_overlap_all_folds") or not split_diag.get("zero_row_overlap_all_folds"):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Grouped CV split failed overlap checks.",
            stage="split_validation",
        )

    return dataset_context, splits, split_diag


def validate_actual_development_dataset_and_splits(
    dataset_context: Any,
    *,
    expected_dataset_fingerprint: str,
    expected_split_fingerprint: str = "904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35",
) -> tuple[ResearchDatasetContext, GroupedCVSplitCollection, dict[str, Any]]:
    """Validate actual V2 development ResearchDatasetContext provenance, structure, and 5-fold grouped splits."""
    if not isinstance(dataset_context, ResearchDatasetContext):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Expected ResearchDatasetContext instance.",
            stage="dataset_validation",
        )

    if dataset_context.provenance_mode == SYNTHETIC_TEST_PROVENANCE_MODE:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Synthetic provenance prohibited in actual Stage 8E training mode.",
            stage="provenance_validation",
        )
    if dataset_context.provenance_mode != RESEARCH_PROVENANCE_MODE:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Invalid provenance_mode.",
            stage="provenance_validation",
        )
    if dataset_context.dataset_scope != RESEARCH_DATASET_SCOPE:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Invalid dataset_scope.",
            stage="dataset_validation",
        )
    if dataset_context.production_lineage_eligible is not False or dataset_context.restricted_runtime_isolation_verified is not False:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Invalid lineage flags.",
            stage="provenance_validation",
        )
    if (
        dataset_context.raw_source_size_bytes != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES
        or dataset_context.canonical_dataset_fingerprint != EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT
        or dataset_context.canonical_dataset_fingerprint != expected_dataset_fingerprint
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Actual V2 dataset identity mismatches approved baseline.",
            stage="provenance_validation",
        )

    try:
        verify_trusted_actual_context_provenance(dataset_context)
    except Exception:
        raise TrainingPipelineError(
            TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
            "Actual dataset context failed trusted loader provenance check.",
            stage="provenance_validation",
        ) from None

    X = dataset_context.X
    y = dataset_context.y
    groups = dataset_context.groups
    if not isinstance(X, pd.DataFrame) or not isinstance(y, pd.Series) or not isinstance(groups, pd.Series):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Invalid X/y/groups types.",
            stage="dataset_validation",
        )
    cols = tuple(X.columns)
    prohibited = set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS) | {PRIMARY_TARGET_COLUMN}
    if any(c in prohibited or str(c).startswith(("future_", "simulated_decline_")) for c in cols):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Prohibited metadata or target column present.",
            stage="dataset_validation",
        )
    if cols != ORDERED_V2_PREDICTORS:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Feature ordering mismatch.",
            stage="dataset_validation",
        )
    if len(X) != 21000 or int(groups.nunique()) != 7000 or len(X) != len(y) or len(X) != len(groups):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Actual V2 row or patient count mismatch.",
            stage="dataset_validation",
        )
    if not X.index.equals(y.index) or not X.index.equals(groups.index):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_DATASET_CONTEXT,
            "Index alignment mismatch.",
            stage="dataset_validation",
        )

    try:
        splits = build_grouped_cv_splits(dataset_context)
        split_diag = validate_grouped_cv_splits(splits, dataset_context=dataset_context)
    except Exception:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Grouped CV split construction or validation failed.",
            stage="split_validation",
        ) from None

    if (
        len(splits.folds) != EXPECTED_N_SPLITS
        or splits.split_fingerprint != expected_split_fingerprint
        or not split_diag.get("zero_patient_overlap_all_folds")
        or not split_diag.get("zero_row_overlap_all_folds")
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Actual grouped CV split failed fingerprint or overlap checks.",
            stage="split_validation",
        )

    return dataset_context, splits, split_diag
