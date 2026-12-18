"""Authoritative shared Pydantic v2 contracts (schema v1.0.0) for CKD Agent Loop.

Owned by Member 2 under bilateral architectural agreement M1-M2-007.
Production Judge policies (Member 3) and production Trainer/Runtime
implementations (Member 1) are intentionally excluded.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
import json
import math
import re
from types import MappingProxyType
from typing import Annotated, Any, Literal, Mapping, Sequence, TypeVar, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from shared.constants import (
    AUTHORIZED_V2_PREDICTORS,
    CALIBRATION_METHOD,
    CV_FOLDS,
    DATASET_VERSION,
    DECISION_THRESHOLD,
    EVALUATION_PROTOCOL_VERSION,
    FEATURE_BUNDLE,
    FEATURE_SCHEMA_VERSION,
    MANIFEST_FILENAME,
    MAX_ACTIVE_CAMPAIGN_ATTEMPT,
    MAX_GENERAL_ATTEMPT,
    METADATA_COLUMNS,
    METRIC_ABS_TOLERANCE,
    PIPELINE_FILENAME,
    PREPROCESSING_PROFILE,
    PROHIBITED_TARGET_AND_FUTURE_COLUMNS,
    PROVENANCE_FILENAME,
    RANDOM_SEED,
    SAFE_ERROR_CONTEXT_KEYS,
    SCHEMA_VERSION,
    SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
    SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
    SUPPORTED_MODELS,
    SUPPORTED_TRAINING_PROTOCOL_VERSIONS,
    TRAINING_PROTOCOL_VERSION,
)
from shared.hyperparameters import (
    ABSOLUTE_MAX_N_JOBS,
    DEFAULT_MAX_N_JOBS,
    validate_agent_hyperparameters,
    validate_initial_agent_search_parameters,
    validate_production_resolved_hyperparameters,
    validate_resolved_hyperparameters,
    validate_runtime_n_jobs,
)
from shared.validators import (
    strict_mapping_equal,
    strict_scalar_equal,
    validate_artifact_uri,
    validate_attempt,
    validate_finite_number,
    validate_git_commit,
    validate_identifier,
    validate_mlflow_run_id,
    validate_protocol_version,
    validate_sha256,
    validate_strict_int,
    validate_utc_datetime,
)


ScalarParam = Union[StrictBool, StrictInt, StrictFloat, StrictStr, None]

ImmutableScalarMap = Annotated[
    Mapping[StrictStr, ScalarParam],
    PlainSerializer(
        lambda value: dict(value),
        return_type=dict[str, Any],
        when_used="always",
    ),
]

ImmutableStrMap = Annotated[
    Mapping[StrictStr, StrictStr],
    PlainSerializer(
        lambda value: dict(value),
        return_type=dict[str, str],
        when_used="always",
    ),
]

TContract = TypeVar("TContract", bound="_StrictContractModel")

_NULLABLE_METRIC_NAMES: tuple[str, ...] = (
    "auroc",
    "average_precision",
    "brier_score",
    "accuracy",
    "precision",
    "recall",
    "f1",
    "specificity",
)

_NULLABLE_METRIC_BOUNDS: dict[str, tuple[float, float]] = {
    name: (0.0, 1.0) for name in _NULLABLE_METRIC_NAMES
}

_SENSITIVE_TEXT_MARKERS: tuple[str, ...] = (
    "traceback (most recent call last)",
    "password=",
    "password:",
    "api_key=",
    "api_key:",
    "secret=",
    "secret:",
    "token=",
    "token:",
    "credential=",
    "credential:",
    "authorization:",
    "bearer ",
    "patient_id=",
    "patient_id:",
    "landmark_id=",
    "landmark_id:",
)

_HOST_PATH_MARKERS: tuple[str, ...] = (
    "/etc/",
    "/home/",
    "/users/",
    "/var/",
    "/root/",
    "/mnt/",
    "/opt/",
    "/tmp/",
    "/private/",
    "\\users\\",
)

_WINDOWS_DRIVE_PATH_PATTERN = re.compile(r"(?:^|[\s'\"(=])[a-zA-Z]:[/\\]")
_UNC_OR_SHARE_PATH_PATTERN = re.compile(
    r"(?:^|[\s'\"(=])(?:\\\\|//)[^/\s\\]+[/\\][^/\s\\]+"
)

_SAFE_CONTEXT_INT_KEYS: frozenset[str] = frozenset({
    "attempt",
    "exit_code",
    "expected_count",
    "fold_index",
    "max_retries",
    "missing_column_count",
    "mlflow_status_code",
    "observed_count",
    "retry_attempt",
    "sample_count",
})

_SAFE_CONTEXT_FLOAT_KEYS: frozenset[str] = frozenset({
    "duration_seconds",
})

_SAFE_CONTEXT_BOOL_KEYS: frozenset[str] = frozenset({
    "fingerprint_matched",
})

_SAFE_CONTEXT_STR_KEYS: frozenset[str] = (
    SAFE_ERROR_CONTEXT_KEYS
    - _SAFE_CONTEXT_INT_KEYS
    - _SAFE_CONTEXT_FLOAT_KEYS
    - _SAFE_CONTEXT_BOOL_KEYS
)

_SAFE_CONTEXT_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SAFE_CONTEXT_CODE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_SAFE_CONTEXT_IDENT_TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_SAFE_CONTEXT_FIELD_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.\[\]-]{0,127}")
_SAFE_CONTEXT_DATASET_VERSION_PATTERN = re.compile(r"V[0-9]{1,3}(?:\.[0-9]{1,3})?")


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ModelType(str, Enum):
    """Canonical model identifiers."""

    DUMMY_PRIOR = "dummy_prior"
    LOGISTIC_REGRESSION = "logistic_regression"
    RANDOM_FOREST = "random_forest"
    XGBOOST = "xgboost"


class CalibrationMethod(str, Enum):
    """Probability calibration identifiers."""

    NONE = "none"
    SIGMOID = "sigmoid"
    ISOTONIC = "isotonic"


class EvaluationScope(str, Enum):
    """Distinct evaluation partition scopes; never interchangeable."""

    DEVELOPMENT_CV_OOF = "development_cv_oof"
    DEVELOPMENT_CV_FOLD = "development_cv_fold"
    OFFICIAL_VALIDATION_HOLDOUT = "official_validation_holdout"
    RESTRICTED_FINAL_EVALUATION = "restricted_final_evaluation"


class CandidateExecutionStatus(str, Enum):
    """Candidate training execution status."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class ErrorCode(str, Enum):
    """Machine-readable pipeline failure codes."""

    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_SCHEMA_VERSION = "UNSUPPORTED_SCHEMA_VERSION"
    DATASET_MISMATCH = "DATASET_MISMATCH"
    DATA_VALIDATION_FAILED = "DATA_VALIDATION_FAILED"
    SPLIT_VALIDATION_FAILED = "SPLIT_VALIDATION_FAILED"
    INVALID_HYPERPARAMETERS = "INVALID_HYPERPARAMETERS"
    PREPROCESSING_FAILED = "PREPROCESSING_FAILED"
    TRAINING_FAILED = "TRAINING_FAILED"
    EVALUATION_FAILED = "EVALUATION_FAILED"
    ARTIFACT_FAILED = "ARTIFACT_FAILED"
    TRACKING_FAILED = "TRACKING_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ErrorStage(str, Enum):
    """Execution stage where a failure occurred."""

    REQUEST_VALIDATION = "request_validation"
    CONFIGURATION = "configuration"
    DATA_LOADING = "data_loading"
    DATA_VALIDATION = "data_validation"
    SPLITTING = "splitting"
    PREPROCESSING = "preprocessing"
    MODEL_CONSTRUCTION = "model_construction"
    TRAINING = "training"
    EVALUATION = "evaluation"
    ARTIFACT_SERIALIZATION = "artifact_serialization"
    MLFLOW_TRACKING = "mlflow_tracking"
    INTERNAL = "internal"


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _coerce_mapping_input(value: Any, *, field_name: str) -> dict[Any, Any]:
    """Copy a dict or MappingProxyType input without retaining caller aliasing."""

    if type(value) is MappingProxyType:
        return dict(value)
    if type(value) is dict:
        return dict(value)
    raise ValueError(f"{field_name} must be a dictionary")


def _freeze_sorted_mapping(value: Mapping[str, Any]) -> MappingProxyType[str, Any]:
    """Return a read-only sorted MappingProxyType view over a copied dict."""

    ordered = {key: value[key] for key in sorted(value)}
    return MappingProxyType(ordered)


def _validate_non_blank_text(
    value: Any,
    *,
    field_name: str,
    max_length: int,
    allow_newlines: bool = False,
) -> str:
    """Validate non-empty, non-whitespace-only string without control chars."""

    if type(value) is not str:
        raise ValueError(f"{field_name} must be a string")

    if not value or len(value) > max_length or not value.strip():
        raise ValueError(f"{field_name} must be non-blank and <= {max_length} chars")

    forbidden_chars = ("\x00", "\v", "\f") if allow_newlines else ("\n", "\r", "\t", "\x00", "\v", "\f")
    if any(ch in value for ch in forbidden_chars):
        raise ValueError(f"{field_name} contains prohibited control characters")

    return value


def _validate_safe_text(value: str, *, field_name: str, max_length: int) -> str:
    """Reject raw tracebacks, obvious secret patterns, and host path prefixes."""

    checked = _validate_non_blank_text(
        value,
        field_name=field_name,
        max_length=max_length,
        allow_newlines=False,
    )
    lowered = checked.lower()
    if any(marker in lowered for marker in _SENSITIVE_TEXT_MARKERS):
        raise ValueError(f"{field_name} contains prohibited sensitive or traceback text")
    if "file \"" in lowered and ", line " in lowered:
        raise ValueError(f"{field_name} contains prohibited traceback location")
    if any(marker in lowered for marker in _HOST_PATH_MARKERS) or (
        _WINDOWS_DRIVE_PATH_PATTERN.search(checked) is not None
    ) or (
        _UNC_OR_SHARE_PATH_PATTERN.search(checked) is not None
    ):
        raise ValueError(f"{field_name} contains prohibited host filesystem path")
    return checked


def _validate_utc_before(value: Any) -> Any:
    """Reject numeric Unix timestamps before Pydantic datetime parsing."""

    if type(value) is str:
        if value != value.strip():
            raise ValueError("created_at_utc must not contain leading or trailing whitespace")
        return value
    if isinstance(value, datetime):
        return value
    raise ValueError("created_at_utc must be an ISO-8601 UTC string or datetime")


def _validate_undefined_reasons_map(
    reasons: Mapping[str, str],
    values_by_metric: dict[str, float | None],
    *,
    context_label: str,
) -> None:
    """Enforce exact consistency between None metrics and undefined_metric_reasons."""

    unknown_keys = set(reasons) - set(_NULLABLE_METRIC_NAMES)
    if unknown_keys:
        raise ValueError(
            f"Unknown metric keys in {context_label}.undefined_metric_reasons: "
            f"{sorted(unknown_keys)}"
        )

    for metric_name in _NULLABLE_METRIC_NAMES:
        metric_val = values_by_metric[metric_name]
        has_reason = metric_name in reasons
        if metric_val is None:
            if not has_reason:
                raise ValueError(
                    f"Undefined metric {metric_name!r} (None) requires a non-empty entry "
                    f"in {context_label}.undefined_metric_reasons"
                )
            _validate_non_blank_text(
                reasons[metric_name],
                field_name=f"{context_label}.undefined_metric_reasons[{metric_name!r}]",
                max_length=500,
            )
        elif has_reason:
            raise ValueError(
                f"Defined metric {metric_name!r} must not appear in "
                f"{context_label}.undefined_metric_reasons"
            )


# ---------------------------------------------------------------------------
# Base Strict Contract Model
# ---------------------------------------------------------------------------


class _StrictContractModel(BaseModel):
    """Base contract enforcing strict boundaries, immutability, and JSON safety.

    Note: Python frozen models and MappingProxyType wrappers prevent accidental
    mutation through normal attribute/item assignment, but cannot prevent
    deliberate in-process bypasses (e.g. object.__setattr__ or model_construct).
    Callers crossing trust boundaries must invoke boundary revalidation.
    """

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


# ---------------------------------------------------------------------------
# Phase 2.3.3 — ExperimentRequest
# ---------------------------------------------------------------------------


class ExperimentRequest(_StrictContractModel):
    """Authoritative candidate training request contract (schema v1.0.0)."""

    schema_version: StrictStr = SCHEMA_VERSION
    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1, le=MAX_GENERAL_ATTEMPT)
    model_type: ModelType
    hyperparameters: ImmutableScalarMap = Field(
        default_factory=lambda: MappingProxyType({})
    )
    dataset_version: Literal["V2"] = DATASET_VERSION
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    feature_bundle: Literal["full_v2"] = FEATURE_BUNDLE
    random_seed: StrictInt = RANDOM_SEED
    cv_folds: StrictInt = CV_FOLDS
    preprocessing_profile: Literal["default_v2"] = PREPROCESSING_PROFILE
    calibration_method: Literal["none"] = CALIBRATION_METHOD
    decision_threshold: StrictFloat = DECISION_THRESHOLD
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    optuna_trial_number: StrictInt | None = Field(default=None, ge=0)
    parent_mlflow_run_id: StrictStr | None = None

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="schema_version",
            supported_versions=SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
        )

    @field_validator("campaign_id", "run_id", "experiment_id")
    @classmethod
    def _check_identifiers(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("dataset_fingerprint", "split_manifest_id")
    @classmethod
    def _check_dataset_and_split_fingerprints(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("random_seed")
    @classmethod
    def _check_random_seed(cls, value: int) -> int:
        return validate_strict_int(value, minimum=RANDOM_SEED, maximum=RANDOM_SEED)

    @field_validator("cv_folds")
    @classmethod
    def _check_cv_folds(cls, value: int) -> int:
        return validate_strict_int(value, minimum=CV_FOLDS, maximum=CV_FOLDS)

    @field_validator("decision_threshold")
    @classmethod
    def _check_decision_threshold(cls, value: float) -> float:
        checked = validate_finite_number(value)
        if checked != DECISION_THRESHOLD:
            raise ValueError(
                f"decision_threshold must equal fixed setting {DECISION_THRESHOLD}"
            )
        return checked

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_optuna_trial_number(cls, value: int | None) -> int | None:
        if value is not None:
            return validate_strict_int(value, minimum=0)
        return None

    @field_validator("parent_mlflow_run_id")
    @classmethod
    def _check_parent_mlflow_run_id(cls, value: str | None) -> str | None:
        if value is not None:
            return validate_mlflow_run_id(value)
        return None

    @field_validator("hyperparameters", mode="before")
    @classmethod
    def _copy_hyperparameters(cls, value: Any) -> dict[Any, Any]:
        return _coerce_mapping_input(value, field_name="hyperparameters")

    @field_validator("hyperparameters", mode="after")
    @classmethod
    def _freeze_hyperparameters(
        cls, value: Mapping[str, ScalarParam]
    ) -> MappingProxyType[str, ScalarParam]:
        return _freeze_sorted_mapping(value)

    @model_validator(mode="after")
    def _validate_agent_request_hyperparameters(self) -> ExperimentRequest:
        validate_agent_hyperparameters(
            self.model_type.value,
            dict(self.hyperparameters),
        )
        return self

    @property
    def logical_identity(self) -> tuple[str, str]:
        """Logical experiment identity within a campaign."""

        return (self.campaign_id, self.experiment_id)

    @property
    def execution_identity(self) -> tuple[str, str, int]:
        """Unique execution attempt identity."""

        return (self.campaign_id, self.experiment_id, self.attempt)


# ---------------------------------------------------------------------------
# Phase 2.3.4 — MetricsReport, FoldMetrics, CVSummary
# ---------------------------------------------------------------------------


class ConfusionMatrix(_StrictContractModel):
    """Binary classification confusion matrix counts (positive class = 1)."""

    tn: StrictInt = Field(ge=0)
    fp: StrictInt = Field(ge=0)
    fn: StrictInt = Field(ge=0)
    tp: StrictInt = Field(ge=0)


class CalibrationSummary(_StrictContractModel):
    """Aggregate probability calibration diagnostics without patient data."""

    method: CalibrationMethod
    num_bins: StrictInt = Field(ge=2, le=50)
    expected_calibration_error: StrictFloat = Field(ge=0.0, le=1.0)
    maximum_calibration_error: StrictFloat = Field(ge=0.0, le=1.0)
    calibration_slope: StrictFloat | None = None
    calibration_intercept: StrictFloat | None = None

    @field_validator(
        "expected_calibration_error",
        "maximum_calibration_error",
        "calibration_slope",
        "calibration_intercept",
    )
    @classmethod
    def _check_finite(cls, value: float | None) -> float | None:
        if value is not None:
            return validate_finite_number(value)
        return None

    @model_validator(mode="after")
    def _check_ece_le_mce(self) -> CalibrationSummary:
        if self.expected_calibration_error > self.maximum_calibration_error + METRIC_ABS_TOLERANCE:
            raise ValueError(
                "expected_calibration_error cannot exceed maximum_calibration_error "
                f"(within tolerance {METRIC_ABS_TOLERANCE})"
            )
        return self


class MetricsReport(_StrictContractModel):
    """Sample-level metrics for a single evaluation slice."""

    evaluation_scope: EvaluationScope
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    fold_index: StrictInt | None = Field(default=None, ge=0, le=CV_FOLDS - 1)
    sample_count: StrictInt = Field(gt=0)
    positive_count: StrictInt = Field(ge=0)
    negative_count: StrictInt = Field(ge=0)
    decision_threshold: StrictFloat = Field(gt=0.0, lt=1.0)
    auroc: StrictFloat | None = None
    average_precision: StrictFloat | None = None
    accuracy: StrictFloat | None = None
    precision: StrictFloat | None = None
    recall: StrictFloat | None = None
    f1: StrictFloat | None = None
    specificity: StrictFloat | None = None
    brier_score: StrictFloat
    confusion_matrix: ConfusionMatrix
    calibration_summary: CalibrationSummary | None = None
    undefined_metric_reasons: ImmutableStrMap = Field(
        default_factory=lambda: MappingProxyType({})
    )

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator(
        "decision_threshold",
        "auroc",
        "average_precision",
        "accuracy",
        "precision",
        "recall",
        "f1",
        "specificity",
        "brier_score",
    )
    @classmethod
    def _check_metric_range(cls, value: float | None, info: Any) -> float | None:
        if info.field_name == "brier_score":
            if value is None:
                raise ValueError(
                    "brier_score must be defined and finite in [0.0, 1.0] for non-empty probability evaluations"
                )
            return validate_finite_number(value, minimum=0.0, maximum=1.0)
        if value is None:
            return None
        bounds = _NULLABLE_METRIC_BOUNDS.get(info.field_name)
        if bounds is None:
            val = validate_finite_number(value)
            if not (0.0 < val < 1.0):
                raise ValueError("decision_threshold must lie in (0.0, 1.0)")
            return val
        low, high = bounds
        return validate_finite_number(value, minimum=low, maximum=high)

    @field_validator("undefined_metric_reasons", mode="before")
    @classmethod
    def _copy_reasons(cls, value: Any) -> dict[Any, Any]:
        return _coerce_mapping_input(value, field_name="undefined_metric_reasons")

    @field_validator("undefined_metric_reasons", mode="after")
    @classmethod
    def _freeze_reasons(
        cls, value: Mapping[str, str]
    ) -> MappingProxyType[str, str]:
        return _freeze_sorted_mapping(value)

    @model_validator(mode="after")
    def _validate_consistency(self) -> MetricsReport:
        if self.positive_count + self.negative_count != self.sample_count:
            raise ValueError("positive_count + negative_count must equal sample_count")

        cm = self.confusion_matrix
        cm_total = cm.tn + cm.fp + cm.fn + cm.tp
        if cm_total != self.sample_count:
            raise ValueError(
                f"confusion_matrix total ({cm_total}) must equal sample_count ({self.sample_count})"
            )
        if cm.tp + cm.fn != self.positive_count:
            raise ValueError(
                f"confusion_matrix (tp + fn = {cm.tp + cm.fn}) must equal "
                f"positive_count ({self.positive_count})"
            )
        if cm.tn + cm.fp != self.negative_count:
            raise ValueError(
                f"confusion_matrix (tn + fp = {cm.tn + cm.fp}) must equal "
                f"negative_count ({self.negative_count})"
            )

        if self.evaluation_scope == EvaluationScope.DEVELOPMENT_CV_FOLD:
            if self.fold_index is None:
                raise ValueError(
                    "fold_index is required when evaluation_scope is development_cv_fold"
                )
        elif self.fold_index is not None:
            raise ValueError(
                "fold_index must be None unless evaluation_scope is development_cv_fold"
            )

        expected_derived: dict[str, float | None] = {
            "accuracy": (cm.tp + cm.tn) / cm_total,
            "precision": cm.tp / (cm.tp + cm.fp) if (cm.tp + cm.fp) > 0 else None,
            "recall": cm.tp / (cm.tp + cm.fn) if (cm.tp + cm.fn) > 0 else None,
            "specificity": cm.tn / (cm.tn + cm.fp) if (cm.tn + cm.fp) > 0 else None,
            "f1": (
                (2 * cm.tp) / (2 * cm.tp + cm.fp + cm.fn)
                if (2 * cm.tp + cm.fp + cm.fn) > 0
                else None
            ),
        }

        for name, expected_val in expected_derived.items():
            actual_val = getattr(self, name)
            if expected_val is None:
                if actual_val is not None:
                    raise ValueError(
                        f"{name} is mathematically undefined (zero denominator) "
                        f"and must be None, got {actual_val}"
                    )
            else:
                if actual_val is None:
                    raise ValueError(
                        f"{name} is mathematically defined ({expected_val}) "
                        "and cannot be None"
                    )
                if abs(actual_val - expected_val) > METRIC_ABS_TOLERANCE:
                    raise ValueError(
                        f"{name}={actual_val} is inconsistent with confusion matrix "
                        f"(expected {expected_val} +/- {METRIC_ABS_TOLERANCE})"
                    )

        if (self.positive_count == 0 or self.negative_count == 0) and self.auroc is not None:
            raise ValueError(
                "auroc is undefined on single-class slices and must be None"
            )
        if self.positive_count == 0 and self.average_precision is not None:
            raise ValueError(
                "average_precision is undefined when positive_count == 0 and must be None"
            )

        values_by_metric = {
            name: getattr(self, name) for name in _NULLABLE_METRIC_NAMES
        }
        _validate_undefined_reasons_map(
            self.undefined_metric_reasons,
            values_by_metric,
            context_label="MetricsReport",
        )

        return self


class FoldMetrics(_StrictContractModel):
    """Per-fold evaluation evidence and reported patient-separation metadata."""

    fold_index: StrictInt = Field(ge=0, le=CV_FOLDS - 1)
    train_sample_count: StrictInt = Field(gt=0)
    eval_sample_count: StrictInt = Field(gt=0)
    train_patient_count: StrictInt = Field(gt=0)
    eval_patient_count: StrictInt = Field(gt=0)
    patient_overlap_count: StrictInt = Field(default=0, ge=0, le=0)
    metrics: MetricsReport

    @model_validator(mode="after")
    def _validate_fold_consistency(self) -> FoldMetrics:
        if self.train_patient_count > self.train_sample_count:
            raise ValueError(
                "train_patient_count cannot exceed train_sample_count"
            )
        if self.eval_patient_count > self.eval_sample_count:
            raise ValueError(
                "eval_patient_count cannot exceed eval_sample_count"
            )
        if self.patient_overlap_count != 0:
            raise ValueError(
                "patient_overlap_count must be 0 across train and evaluation splits"
            )
        if self.metrics.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_FOLD:
            raise ValueError(
                "FoldMetrics.metrics must have evaluation_scope='development_cv_fold'"
            )
        if self.metrics.fold_index != self.fold_index:
            raise ValueError(
                "FoldMetrics.metrics.fold_index must match FoldMetrics.fold_index"
            )
        if self.metrics.sample_count != self.eval_sample_count:
            raise ValueError(
                "FoldMetrics.metrics.sample_count must equal eval_sample_count"
            )
        return self


class CVSummary(_StrictContractModel):
    """Cross-fold mean and population std (ddof=0) summary across 5 CV folds.

    Fold-averaged summaries are secondary dispersion indicators and must never
    be substituted for pooled OOF optimization metrics.
    """

    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    fold_count: StrictInt = CV_FOLDS
    auroc_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    auroc_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    auroc_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    average_precision_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    average_precision_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    average_precision_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    brier_score_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    brier_score_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    brier_score_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    accuracy_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    accuracy_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    accuracy_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    precision_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    precision_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    precision_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    recall_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    recall_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    recall_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    f1_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    f1_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    f1_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    specificity_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    specificity_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    specificity_defined_folds: StrictInt = Field(ge=0, le=CV_FOLDS)
    undefined_metric_reasons: ImmutableStrMap = Field(
        default_factory=lambda: MappingProxyType({})
    )

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator("fold_count")
    @classmethod
    def _check_fold_count(cls, value: int) -> int:
        return validate_strict_int(value, minimum=CV_FOLDS, maximum=CV_FOLDS)

    @field_validator("undefined_metric_reasons", mode="before")
    @classmethod
    def _copy_reasons(cls, value: Any) -> dict[Any, Any]:
        return _coerce_mapping_input(value, field_name="undefined_metric_reasons")

    @field_validator("undefined_metric_reasons", mode="after")
    @classmethod
    def _freeze_reasons(
        cls, value: Mapping[str, str]
    ) -> MappingProxyType[str, str]:
        return _freeze_sorted_mapping(value)

    @model_validator(mode="after")
    def _validate_summary_invariants(self) -> CVSummary:
        mean_values: dict[str, float | None] = {}
        for metric_name in _NULLABLE_METRIC_NAMES:
            defined_folds = getattr(self, f"{metric_name}_defined_folds")
            mean_val = getattr(self, f"{metric_name}_mean")
            std_val = getattr(self, f"{metric_name}_std")

            if mean_val is not None:
                validate_finite_number(mean_val, minimum=0.0, maximum=1.0)
            if std_val is not None:
                validate_finite_number(std_val, minimum=0.0, maximum=1.0)

            if defined_folds == 0:
                if mean_val is not None or std_val is not None:
                    raise ValueError(
                        f"{metric_name} has 0 defined folds; mean and std must be None"
                    )
            else:
                if mean_val is None or std_val is None:
                    raise ValueError(
                        f"{metric_name} has {defined_folds} defined folds; "
                        "mean and std cannot be None"
                    )
                if defined_folds == 1 and abs(std_val) > METRIC_ABS_TOLERANCE:
                    raise ValueError(
                        f"{metric_name} with 1 defined fold must have population std 0.0"
                    )
            mean_values[metric_name] = mean_val

        _validate_undefined_reasons_map(
            self.undefined_metric_reasons,
            mean_values,
            context_label="CVSummary",
        )
        return self


def compute_population_mean_std(values: Sequence[float]) -> tuple[float, float]:
    """Compute arithmetic mean and population std (ddof=0) for non-empty values."""

    if not values:
        raise ValueError("Cannot compute mean and std of empty sequence")
    mean = sum(values) / len(values)
    variance = sum((item - mean) ** 2 for item in values) / len(values)
    return mean, math.sqrt(variance)


def build_cv_summary(
    fold_metrics: Sequence[FoldMetrics],
    *,
    evaluation_protocol_version: str = EVALUATION_PROTOCOL_VERSION,
) -> CVSummary:
    """Build a canonical CVSummary from 5 FoldMetrics using population std (ddof=0)."""

    if len(fold_metrics) != CV_FOLDS:
        raise ValueError(f"Expected exactly {CV_FOLDS} folds, got {len(fold_metrics)}")

    payload: dict[str, Any] = {
        "evaluation_protocol_version": evaluation_protocol_version,
        "fold_count": len(fold_metrics),
    }
    reasons: dict[str, str] = {}

    for metric_name in _NULLABLE_METRIC_NAMES:
        defined_vals = [
            float(getattr(fold.metrics, metric_name))
            for fold in fold_metrics
            if getattr(fold.metrics, metric_name) is not None
        ]
        payload[f"{metric_name}_defined_folds"] = len(defined_vals)
        if defined_vals:
            mean_val, std_val = compute_population_mean_std(defined_vals)
            payload[f"{metric_name}_mean"] = mean_val
            payload[f"{metric_name}_std"] = std_val
        else:
            payload[f"{metric_name}_mean"] = None
            payload[f"{metric_name}_std"] = None
            reasons[metric_name] = (
                f"Metric {metric_name!r} was undefined across all {CV_FOLDS} CV folds."
            )

    payload["undefined_metric_reasons"] = reasons
    return CVSummary.model_validate(payload)


# ---------------------------------------------------------------------------
# Phase 2.3.5 — TransformedFeatureMetadata, ArtifactProvenance, ArtifactManifest
# ---------------------------------------------------------------------------


class TransformedFeatureMetadata(_StrictContractModel):
    """Metadata describing training-fitted preprocessing over 37 V2 predictors."""

    input_feature_count: Literal[37] = 37
    output_feature_count: StrictInt = Field(ge=1)
    dropped_constant_features: tuple[StrictStr, ...] = ()
    missing_indicator_features: tuple[StrictStr, ...] = ()
    categorical_encoding: StrictStr = Field(min_length=1, max_length=128)
    scaler_policy: StrictStr = Field(min_length=1, max_length=128)
    pipeline_steps: tuple[StrictStr, ...] = Field(min_length=1)

    @field_validator("dropped_constant_features", "missing_indicator_features")
    @classmethod
    def _check_predictor_subset(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        authorized = set(AUTHORIZED_V2_PREDICTORS)
        invalid = [name for name in value if name not in authorized]
        if invalid:
            raise ValueError(
                f"Unauthorized feature names in transformed metadata: {invalid}"
            )
        if len(set(value)) != len(value):
            raise ValueError("Duplicate feature names in transformed metadata")
        return value

    @field_validator("categorical_encoding", "scaler_policy")
    @classmethod
    def _check_non_blank_policy(cls, value: str, info: Any) -> str:
        return _validate_non_blank_text(
            value,
            field_name=info.field_name,
            max_length=128,
        )

    @field_validator("pipeline_steps")
    @classmethod
    def _check_pipeline_steps(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for step in value:
            _validate_non_blank_text(step, field_name="pipeline_steps[]", max_length=128)
        return value


class ArtifactProvenance(_StrictContractModel):
    """Integrity-bound provenance metadata (<campaign_id>/<experiment_id>/attempt_NNN/provenance.json).

    Written prior to ArtifactManifest so ArtifactManifest.provenance_sha256
    binds provenance bytes without circular checksum dependencies.
    """

    schema_version: StrictStr = SCHEMA_VERSION
    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1, le=MAX_GENERAL_ATTEMPT)
    artifact_id: StrictStr
    dataset_version: Literal["V2"] = DATASET_VERSION
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    fold_fingerprint: StrictStr
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION
    feature_bundle: Literal["full_v2"] = FEATURE_BUNDLE
    authorized_feature_names: tuple[StrictStr, ...] = Field(min_length=37, max_length=37)
    transformed_feature_metadata: TransformedFeatureMetadata
    model_type: ModelType
    requested_hyperparameters: ImmutableScalarMap = Field(
        default_factory=lambda: MappingProxyType({})
    )
    resolved_hyperparameters: ImmutableScalarMap = Field(
        default_factory=lambda: MappingProxyType({})
    )
    preprocessing_profile: Literal["default_v2"] = PREPROCESSING_PROFILE
    calibration_method: Literal["none"] = CALIBRATION_METHOD
    decision_threshold: StrictFloat = DECISION_THRESHOLD
    random_seed: StrictInt = RANDOM_SEED
    cv_folds: StrictInt = CV_FOLDS
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    dependency_versions: ImmutableStrMap = Field(min_length=1)
    git_commit: StrictStr
    created_at_utc: datetime

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="schema_version",
            supported_versions=SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
        )

    @field_validator(
        "campaign_id",
        "run_id",
        "experiment_id",
        "artifact_id",
    )
    @classmethod
    def _check_identifiers(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("dataset_fingerprint", "split_manifest_id", "fold_fingerprint")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("authorized_feature_names")
    @classmethod
    def _check_authorized_features(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if set(value) & (METADATA_COLUMNS | PROHIBITED_TARGET_AND_FUTURE_COLUMNS):
            raise ValueError(
                "Prohibited metadata, target, or future column in authorized_feature_names"
            )
        if len(set(value)) != len(value):
            raise ValueError("authorized_feature_names must not contain duplicates")
        if value != AUTHORIZED_V2_PREDICTORS:
            raise ValueError(
                "authorized_feature_names must match exact ordered 37 V2 predictors"
            )
        return value

    @field_validator("decision_threshold")
    @classmethod
    def _check_threshold(cls, value: float) -> float:
        checked = validate_finite_number(value)
        if checked != DECISION_THRESHOLD:
            raise ValueError(
                f"decision_threshold must equal fixed setting {DECISION_THRESHOLD}"
            )
        return checked

    @field_validator("random_seed")
    @classmethod
    def _check_random_seed(cls, value: int) -> int:
        return validate_strict_int(value, minimum=RANDOM_SEED, maximum=RANDOM_SEED)

    @field_validator("cv_folds")
    @classmethod
    def _check_cv_folds(cls, value: int) -> int:
        return validate_strict_int(value, minimum=CV_FOLDS, maximum=CV_FOLDS)

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator("training_protocol_version")
    @classmethod
    def _check_train_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="training_protocol_version",
            supported_versions=SUPPORTED_TRAINING_PROTOCOL_VERSIONS,
        )

    @field_validator(
        "requested_hyperparameters",
        "resolved_hyperparameters",
        "dependency_versions",
        mode="before",
    )
    @classmethod
    def _copy_mappings(cls, value: Any, info: Any) -> dict[Any, Any]:
        return _coerce_mapping_input(value, field_name=info.field_name)

    @field_validator(
        "requested_hyperparameters",
        "resolved_hyperparameters",
        "dependency_versions",
        mode="after",
    )
    @classmethod
    def _freeze_mappings(
        cls, value: Mapping[str, Any]
    ) -> MappingProxyType[str, Any]:
        return _freeze_sorted_mapping(value)

    @field_validator("dependency_versions")
    @classmethod
    def _check_dependency_versions(
        cls, value: Mapping[str, str]
    ) -> Mapping[str, str]:
        required = {"python", "scikit_learn"}
        missing = required - set(value)
        if missing:
            raise ValueError(
                f"dependency_versions missing mandatory keys: {sorted(missing)}"
            )
        for pkg, ver in value.items():
            _validate_non_blank_text(pkg, field_name="dependency_versions key", max_length=64)
            _validate_non_blank_text(
                ver,
                field_name=f"dependency_versions[{pkg!r}]",
                max_length=64,
            )
        return value

    @field_validator("git_commit")
    @classmethod
    def _check_git_commit(cls, value: str) -> str:
        return validate_git_commit(value)

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _pre_check_timestamp(cls, value: Any) -> Any:
        return _validate_utc_before(value)

    @field_validator("created_at_utc")
    @classmethod
    def _check_timestamp(cls, value: datetime) -> datetime:
        return validate_utc_datetime(value)

    @model_validator(mode="after")
    def _check_hyperparameters(self) -> ArtifactProvenance:
        validate_agent_hyperparameters(
            self.model_type.value,
            dict(self.requested_hyperparameters),
        )
        validate_resolved_hyperparameters(
            self.model_type.value,
            dict(self.resolved_hyperparameters),
            max_allowed_n_jobs=ABSOLUTE_MAX_N_JOBS,
        )
        for key, req_val in self.requested_hyperparameters.items():
            if key not in self.resolved_hyperparameters or not strict_scalar_equal(
                self.resolved_hyperparameters[key],
                req_val,
            ):
                raise ValueError(
                    f"Requested hyperparameter {key!r} altered or omitted in resolved_hyperparameters"
                )
        return self


class ArtifactManifest(_StrictContractModel):
    """Canonical artifact manifest (<campaign_id>/<experiment_id>/attempt_NNN/manifest.json)."""

    schema_version: StrictStr = SCHEMA_VERSION
    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1, le=MAX_GENERAL_ATTEMPT)
    artifact_id: StrictStr
    artifact_uri: StrictStr
    manifest_uri: StrictStr
    provenance_uri: StrictStr
    serialization_format: Literal["joblib"] = "joblib"
    artifact_sha256: StrictStr
    artifact_size_bytes: StrictInt = Field(gt=0)
    provenance_sha256: StrictStr
    model_type: ModelType
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    created_at_utc: datetime

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="schema_version",
            supported_versions=SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
        )

    @field_validator(
        "campaign_id",
        "run_id",
        "experiment_id",
        "artifact_id",
    )
    @classmethod
    def _check_identifiers(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator(
        "artifact_sha256",
        "provenance_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
    )
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("artifact_size_bytes")
    @classmethod
    def _check_size(cls, value: int) -> int:
        return validate_strict_int(value, minimum=1)

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator("training_protocol_version")
    @classmethod
    def _check_train_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="training_protocol_version",
            supported_versions=SUPPORTED_TRAINING_PROTOCOL_VERSIONS,
        )

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _pre_check_timestamp(cls, value: Any) -> Any:
        return _validate_utc_before(value)

    @field_validator("created_at_utc")
    @classmethod
    def _check_timestamp(cls, value: datetime) -> datetime:
        return validate_utc_datetime(value)

    @model_validator(mode="after")
    def _check_canonical_uris(self) -> ArtifactManifest:
        validate_artifact_uri(
            self.artifact_uri,
            campaign_id=self.campaign_id,
            experiment_id=self.experiment_id,
            attempt=self.attempt,
            filename=PIPELINE_FILENAME,
        )
        validate_artifact_uri(
            self.manifest_uri,
            campaign_id=self.campaign_id,
            experiment_id=self.experiment_id,
            attempt=self.attempt,
            filename=MANIFEST_FILENAME,
        )
        validate_artifact_uri(
            self.provenance_uri,
            campaign_id=self.campaign_id,
            experiment_id=self.experiment_id,
            attempt=self.attempt,
            filename=PROVENANCE_FILENAME,
        )
        return self


# ---------------------------------------------------------------------------
# Phase 2.3.6 — StructuredError & CandidateResult
# ---------------------------------------------------------------------------


class StructuredError(_StrictContractModel):
    """Privacy-preserving failure payload using an explicit safe_context allowlist.

    Note: Arbitrary free-text messages still require trusted producer-side
    sanitization before constructing StructuredError.
    """

    error_code: ErrorCode
    stage: ErrorStage
    message: StrictStr = Field(min_length=1, max_length=1000)
    retryable: StrictBool
    safe_context: ImmutableScalarMap = Field(
        default_factory=lambda: MappingProxyType({})
    )

    @field_validator("message")
    @classmethod
    def _check_message(cls, value: str) -> str:
        return _validate_safe_text(
            value,
            field_name="StructuredError.message",
            max_length=1000,
        )

    @field_validator("safe_context", mode="before")
    @classmethod
    def _copy_safe_context(cls, value: Any) -> dict[Any, Any]:
        return _coerce_mapping_input(value, field_name="safe_context")

    @field_validator("safe_context", mode="after")
    @classmethod
    def _validate_safe_context(
        cls, value: Mapping[str, ScalarParam]
    ) -> MappingProxyType[str, ScalarParam]:
        valid_stages = {stage.value for stage in ErrorStage}
        for key, item in value.items():
            if key not in SAFE_ERROR_CONTEXT_KEYS:
                raise ValueError(
                    f"StructuredError.safe_context key {key!r} is not in allowlist"
                )
            if key in _SAFE_CONTEXT_INT_KEYS:
                if key == "attempt":
                    validate_attempt(item)
                elif key == "fold_index":
                    validate_strict_int(item, minimum=0, maximum=CV_FOLDS - 1)
                elif key == "missing_column_count":
                    validate_strict_int(item, minimum=0, maximum=10_000)
                elif key == "max_retries":
                    validate_strict_int(item, minimum=0, maximum=100)
                elif key == "retry_attempt":
                    validate_strict_int(item, minimum=0, maximum=MAX_GENERAL_ATTEMPT)
                elif key == "mlflow_status_code":
                    validate_strict_int(item, minimum=0, maximum=999)
                elif key == "exit_code":
                    validate_strict_int(item, minimum=-(2**31), maximum=2**31 - 1)
                else:
                    validate_strict_int(item, minimum=0, maximum=10**9)
            elif key in _SAFE_CONTEXT_FLOAT_KEYS:
                validate_finite_number(item, minimum=0.0, maximum=10_000_000.0)
            elif key in _SAFE_CONTEXT_BOOL_KEYS:
                if type(item) is not bool:
                    raise ValueError(
                        f"StructuredError.safe_context[{key!r}] must be a strict bool"
                    )
            elif key in _SAFE_CONTEXT_STR_KEYS:
                checked = _validate_safe_text(
                    item,
                    field_name=f"StructuredError.safe_context[{key!r}]",
                    max_length=256,
                )
                if key in ("campaign_id", "run_id", "experiment_id"):
                    validate_identifier(checked)
                elif key == "split_manifest_id":
                    validate_sha256(checked)
                elif key == "schema_version":
                    validate_protocol_version(
                        checked,
                        field_name="schema_version",
                        supported_versions=SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
                    )
                elif key in ("dataset_version", "expected_dataset_version"):
                    if checked != DATASET_VERSION:
                        raise ValueError(
                            f"StructuredError.safe_context[{key!r}] must equal {DATASET_VERSION!r}"
                        )
                elif key == "observed_dataset_version":
                    if _SAFE_CONTEXT_DATASET_VERSION_PATTERN.fullmatch(checked) is None:
                        raise ValueError(
                            "StructuredError.safe_context['observed_dataset_version'] invalid"
                        )
                elif key == "feature_schema_version":
                    if checked != FEATURE_SCHEMA_VERSION:
                        raise ValueError(
                            f"StructuredError.safe_context['feature_schema_version'] must equal {FEATURE_SCHEMA_VERSION!r}"
                        )
                elif key == "feature_bundle":
                    if checked != FEATURE_BUNDLE:
                        raise ValueError(
                            f"StructuredError.safe_context['feature_bundle'] must equal {FEATURE_BUNDLE!r}"
                        )
                elif key == "preprocessing_profile":
                    if checked != PREPROCESSING_PROFILE:
                        raise ValueError(
                            f"StructuredError.safe_context['preprocessing_profile'] must equal {PREPROCESSING_PROFILE!r}"
                        )
                elif key == "evaluation_protocol_version":
                    validate_protocol_version(
                        checked,
                        field_name="evaluation_protocol_version",
                        supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
                    )
                elif key == "training_protocol_version":
                    validate_protocol_version(
                        checked,
                        field_name="training_protocol_version",
                        supported_versions=SUPPORTED_TRAINING_PROTOCOL_VERSIONS,
                    )
                elif key == "model_type":
                    if checked not in SUPPORTED_MODELS:
                        raise ValueError("StructuredError.safe_context['model_type'] unsupported")
                elif key == "stage":
                    if checked not in valid_stages:
                        raise ValueError("StructuredError.safe_context['stage'] invalid ErrorStage")
                elif key == "error_detail_code":
                    if _SAFE_CONTEXT_CODE_PATTERN.fullmatch(checked) is None:
                        raise ValueError(
                            "StructuredError.safe_context['error_detail_code'] must match uppercase code pattern"
                        )
                elif key in ("column_name", "parameter_name"):
                    if _SAFE_CONTEXT_IDENT_TOKEN_PATTERN.fullmatch(checked) is None:
                        raise ValueError(
                            f"StructuredError.safe_context[{key!r}] contains invalid token characters"
                        )
                elif key == "field_name":
                    if (
                        ".." in checked
                        or _SAFE_CONTEXT_FIELD_NAME_PATTERN.fullmatch(checked) is None
                    ):
                        raise ValueError(
                            "StructuredError.safe_context['field_name'] invalid"
                        )
                elif key in ("expected_version", "observed_version"):
                    if (
                        ".." in checked
                        or _SAFE_CONTEXT_TOKEN_PATTERN.fullmatch(checked) is None
                    ):
                        raise ValueError(
                            f"StructuredError.safe_context[{key!r}] must be a safe version token"
                        )
        return _freeze_sorted_mapping(value)


class CandidateResult(_StrictContractModel):
    """Authoritative candidate training result returned to Agent orchestration."""

    schema_version: StrictStr = SCHEMA_VERSION
    campaign_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1, le=MAX_GENERAL_ATTEMPT)
    status: CandidateExecutionStatus
    model_type: ModelType
    hyperparameters: ImmutableScalarMap = Field(
        default_factory=lambda: MappingProxyType({})
    )
    resolved_hyperparameters: ImmutableScalarMap | None = None
    dataset_version: Literal["V2"] = DATASET_VERSION
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr
    feature_bundle: Literal["full_v2"] = FEATURE_BUNDLE
    preprocessing_profile: Literal["default_v2"] = PREPROCESSING_PROFILE
    calibration_method: Literal["none"] = CALIBRATION_METHOD
    decision_threshold: StrictFloat = DECISION_THRESHOLD
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    cv_metrics: MetricsReport | None = None
    fold_metrics: tuple[FoldMetrics, ...] | None = None
    cv_summary: CVSummary | None = None
    validation_metrics: MetricsReport | None = None
    artifact_manifest: ArtifactManifest | None = None
    mlflow_run_id: StrictStr | None = None
    optuna_trial_number: StrictInt | None = Field(default=None, ge=0)
    parent_mlflow_run_id: StrictStr | None = None
    duration_seconds: StrictFloat = Field(ge=0.0)
    warnings: tuple[StrictStr, ...] = ()
    error_details: StructuredError | None = None

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="schema_version",
            supported_versions=SUPPORTED_CONTRACT_SCHEMA_VERSIONS,
        )

    @field_validator("campaign_id", "run_id", "experiment_id")
    @classmethod
    def _check_identifiers(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("dataset_fingerprint", "split_manifest_id")
    @classmethod
    def _check_dataset_and_split_fingerprints(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("decision_threshold")
    @classmethod
    def _check_threshold(cls, value: float) -> float:
        checked = validate_finite_number(value)
        if checked != DECISION_THRESHOLD:
            raise ValueError(
                f"decision_threshold must equal fixed setting {DECISION_THRESHOLD}"
            )
        return checked

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="evaluation_protocol_version",
            supported_versions=SUPPORTED_EVALUATION_PROTOCOL_VERSIONS,
        )

    @field_validator("mlflow_run_id", "parent_mlflow_run_id")
    @classmethod
    def _check_mlflow_run_ids(cls, value: str | None) -> str | None:
        if value is not None:
            return validate_mlflow_run_id(value)
        return None

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_optuna_trial_number(cls, value: int | None) -> int | None:
        if value is not None:
            return validate_strict_int(value, minimum=0)
        return None

    @field_validator("duration_seconds")
    @classmethod
    def _check_duration(cls, value: float) -> float:
        return validate_finite_number(value, minimum=0.0)

    @field_validator("warnings")
    @classmethod
    def _check_warnings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            _validate_non_blank_text(item, field_name="warnings[]", max_length=500)
        return value

    @field_validator("hyperparameters", "resolved_hyperparameters", mode="before")
    @classmethod
    def _copy_hyperparameters(cls, value: Any, info: Any) -> dict[Any, Any] | None:
        if value is None and info.field_name == "resolved_hyperparameters":
            return None
        return _coerce_mapping_input(value, field_name=info.field_name)

    @field_validator("hyperparameters", "resolved_hyperparameters", mode="after")
    @classmethod
    def _freeze_hyperparameters(
        cls, value: Mapping[str, ScalarParam] | None
    ) -> MappingProxyType[str, ScalarParam] | None:
        if value is None:
            return None
        return _freeze_sorted_mapping(value)

    @model_validator(mode="after")
    def _validate_result_invariants(self) -> CandidateResult:
        validate_agent_hyperparameters(
            self.model_type.value,
            dict(self.hyperparameters),
        )
        if self.resolved_hyperparameters is not None:
            validate_resolved_hyperparameters(
                self.model_type.value,
                dict(self.resolved_hyperparameters),
                max_allowed_n_jobs=ABSOLUTE_MAX_N_JOBS,
            )
            for key, req_val in self.hyperparameters.items():
                if key not in self.resolved_hyperparameters or not strict_scalar_equal(
                    self.resolved_hyperparameters[key],
                    req_val,
                ):
                    raise ValueError(
                        f"Requested hyperparameter {key!r} altered or omitted in resolved_hyperparameters"
                    )

        # Never expose restricted final evaluation scope anywhere in CandidateResult
        for report in (self.cv_metrics, self.validation_metrics):
            if (
                report is not None
                and report.evaluation_scope == EvaluationScope.RESTRICTED_FINAL_EVALUATION
            ):
                raise ValueError(
                    "Restricted final evaluation metrics are forbidden in CandidateResult"
                )
        if self.fold_metrics is not None:
            for fold in self.fold_metrics:
                if (
                    fold.metrics.evaluation_scope
                    == EvaluationScope.RESTRICTED_FINAL_EVALUATION
                ):
                    raise ValueError(
                        "Restricted final evaluation metrics are forbidden in fold_metrics"
                    )

        if self.status == CandidateExecutionStatus.FAILED:
            if self.error_details is None:
                raise ValueError("FAILED CandidateResult requires structured error_details")
            if any(
                item is not None
                for item in (
                    self.cv_metrics,
                    self.fold_metrics,
                    self.cv_summary,
                    self.validation_metrics,
                    self.artifact_manifest,
                )
            ):
                raise ValueError(
                    "FAILED CandidateResult must not emit fabricated metrics or artifact_manifest"
                )
            return self

        # SUCCESS invariants
        if self.error_details is not None:
            raise ValueError("SUCCESS CandidateResult must not include error_details")
        if self.resolved_hyperparameters is None:
            raise ValueError("SUCCESS CandidateResult requires resolved_hyperparameters")
        if self.cv_metrics is None:
            raise ValueError("SUCCESS CandidateResult requires cv_metrics")
        if self.cv_metrics.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_OOF:
            raise ValueError(
                "cv_metrics must have evaluation_scope='development_cv_oof'"
            )
        if self.cv_metrics.evaluation_protocol_version != self.evaluation_protocol_version:
            raise ValueError(
                "cv_metrics.evaluation_protocol_version must match CandidateResult"
            )
        if self.cv_metrics.decision_threshold != self.decision_threshold:
            raise ValueError(
                "cv_metrics.decision_threshold must match CandidateResult.decision_threshold"
            )
        if (
            self.cv_metrics.calibration_summary is not None
            and self.cv_metrics.calibration_summary.method.value != self.calibration_method
        ):
            raise ValueError(
                "cv_metrics.calibration_summary.method must match calibration_method"
            )

        if self.fold_metrics is None:
            raise ValueError("SUCCESS CandidateResult requires fold_metrics")
        if len(self.fold_metrics) != CV_FOLDS:
            raise ValueError(f"fold_metrics must contain exactly {CV_FOLDS} folds")
        fold_indices = [fold.fold_index for fold in self.fold_metrics]
        if set(fold_indices) != set(range(CV_FOLDS)):
            raise ValueError(
                f"fold_metrics must have unique fold indices 0..{CV_FOLDS - 1}"
            )

        for fold in self.fold_metrics:
            if fold.metrics.evaluation_protocol_version != self.evaluation_protocol_version:
                raise ValueError(
                    "Each fold evaluation_protocol_version must match CandidateResult"
                )
            if fold.metrics.decision_threshold != self.decision_threshold:
                raise ValueError(
                    "Each fold decision_threshold must match CandidateResult"
                )
            if (
                fold.metrics.calibration_summary is not None
                and fold.metrics.calibration_summary.method.value != self.calibration_method
            ):
                raise ValueError(
                    "Each fold calibration_summary.method must match calibration_method"
                )

        # Fold-to-pooled OOF count & confusion matrix aggregation invariants
        total_eval = sum(f.eval_sample_count for f in self.fold_metrics)
        total_pos = sum(f.metrics.positive_count for f in self.fold_metrics)
        total_neg = sum(f.metrics.negative_count for f in self.fold_metrics)
        total_tn = sum(f.metrics.confusion_matrix.tn for f in self.fold_metrics)
        total_fp = sum(f.metrics.confusion_matrix.fp for f in self.fold_metrics)
        total_fn = sum(f.metrics.confusion_matrix.fn for f in self.fold_metrics)
        total_tp = sum(f.metrics.confusion_matrix.tp for f in self.fold_metrics)

        if total_eval != self.cv_metrics.sample_count:
            raise ValueError(
                f"Aggregate fold eval_sample_count ({total_eval}) must equal "
                f"cv_metrics.sample_count ({self.cv_metrics.sample_count})"
            )
        if total_pos != self.cv_metrics.positive_count:
            raise ValueError(
                f"Aggregate fold positive_count ({total_pos}) must equal "
                f"cv_metrics.positive_count ({self.cv_metrics.positive_count})"
            )
        if total_neg != self.cv_metrics.negative_count:
            raise ValueError(
                f"Aggregate fold negative_count ({total_neg}) must equal "
                f"cv_metrics.negative_count ({self.cv_metrics.negative_count})"
            )
        cm = self.cv_metrics.confusion_matrix
        if (total_tn, total_fp, total_fn, total_tp) != (cm.tn, cm.fp, cm.fn, cm.tp):
            raise ValueError(
                "Aggregate fold confusion matrix does not match pooled cv_metrics.confusion_matrix"
            )

        # Structural fold partition consistency (does not prove real patient disjointness)
        for fold in self.fold_metrics:
            if fold.train_sample_count + fold.eval_sample_count != self.cv_metrics.sample_count:
                raise ValueError(
                    f"Fold {fold.fold_index} train_sample_count + eval_sample_count "
                    f"must equal cv_metrics.sample_count ({self.cv_metrics.sample_count})"
                )
        patient_totals = {
            fold.train_patient_count + fold.eval_patient_count
            for fold in self.fold_metrics
        }
        if len(patient_totals) != 1:
            raise ValueError(
                "Total reported patient count (train_patient_count + eval_patient_count) "
                "must be consistent across all 5 CV folds"
            )

        if self.cv_summary is None:
            raise ValueError("SUCCESS CandidateResult requires cv_summary")
        if self.cv_summary.evaluation_protocol_version != self.evaluation_protocol_version:
            raise ValueError(
                "cv_summary.evaluation_protocol_version must match CandidateResult"
            )
        if self.cv_summary.fold_count != CV_FOLDS:
            raise ValueError(f"cv_summary.fold_count must equal {CV_FOLDS}")

        expected_summary = build_cv_summary(
            self.fold_metrics,
            evaluation_protocol_version=self.evaluation_protocol_version,
        )
        for metric_name in _NULLABLE_METRIC_NAMES:
            actual_defined = getattr(self.cv_summary, f"{metric_name}_defined_folds")
            expected_defined = getattr(expected_summary, f"{metric_name}_defined_folds")
            if actual_defined != expected_defined:
                raise ValueError(
                    f"cv_summary.{metric_name}_defined_folds={actual_defined} "
                    f"does not match fold_metrics ({expected_defined})"
                )
            actual_mean = getattr(self.cv_summary, f"{metric_name}_mean")
            expected_mean = getattr(expected_summary, f"{metric_name}_mean")
            actual_std = getattr(self.cv_summary, f"{metric_name}_std")
            expected_std = getattr(expected_summary, f"{metric_name}_std")
            if expected_mean is not None:
                assert actual_mean is not None and actual_std is not None and expected_std is not None
                if abs(actual_mean - expected_mean) > METRIC_ABS_TOLERANCE:
                    raise ValueError(
                        f"cv_summary.{metric_name}_mean={actual_mean} inconsistent with "
                        f"fold_metrics mean {expected_mean}"
                    )
                if abs(actual_std - expected_std) > METRIC_ABS_TOLERANCE:
                    raise ValueError(
                        f"cv_summary.{metric_name}_std={actual_std} inconsistent with "
                        f"fold_metrics population std (ddof=0) {expected_std}"
                    )

        if self.validation_metrics is not None:
            if (
                self.validation_metrics.evaluation_scope
                != EvaluationScope.OFFICIAL_VALIDATION_HOLDOUT
            ):
                raise ValueError(
                    "validation_metrics must have evaluation_scope='official_validation_holdout'"
                )
            if (
                self.validation_metrics.evaluation_protocol_version
                != self.evaluation_protocol_version
            ):
                raise ValueError(
                    "validation_metrics.evaluation_protocol_version must match CandidateResult"
                )
            if self.validation_metrics.decision_threshold != self.decision_threshold:
                raise ValueError(
                    "validation_metrics.decision_threshold must match CandidateResult"
                )
            if (
                self.validation_metrics.calibration_summary is not None
                and self.validation_metrics.calibration_summary.method.value
                != self.calibration_method
            ):
                raise ValueError(
                    "validation_metrics.calibration_summary.method must match calibration_method"
                )

        if self.artifact_manifest is None:
            raise ValueError("SUCCESS CandidateResult requires artifact_manifest")
        if self.mlflow_run_id is None:
            raise ValueError("SUCCESS CandidateResult requires mlflow_run_id")

        manifest = self.artifact_manifest
        for attr in (
            "schema_version",
            "campaign_id",
            "run_id",
            "experiment_id",
            "attempt",
            "model_type",
            "dataset_fingerprint",
            "split_manifest_id",
            "evaluation_protocol_version",
        ):
            if getattr(manifest, attr) != getattr(self, attr):
                raise ValueError(
                    f"artifact_manifest.{attr} does not match CandidateResult.{attr}"
                )

        return self

    @property
    def has_usable_optimization_score(self) -> bool:
        """True only when SUCCESS and pooled OOF primary AUROC is defined."""

        return (
            self.status == CandidateExecutionStatus.SUCCESS
            and self.cv_metrics is not None
            and self.cv_metrics.auroc is not None
        )

    @property
    def optimization_score(self) -> float | None:
        """Pooled OOF AUROC optimization score, or None when undefined/failed."""

        if not self.has_usable_optimization_score:
            return None
        assert self.cv_metrics is not None
        return self.cv_metrics.auroc

    @property
    def logical_identity(self) -> tuple[str, str]:
        """Logical experiment identity within a campaign."""

        return (self.campaign_id, self.experiment_id)

    @property
    def execution_identity(self) -> tuple[str, str, int]:
        """Unique execution attempt identity."""

        return (self.campaign_id, self.experiment_id, self.attempt)


# ---------------------------------------------------------------------------
# Boundary Revalidation, Deterministic Serialization & Cross-Contract Binding
# ---------------------------------------------------------------------------


def _extract_raw_value(value: Any) -> Any:
    """Recursively convert contract instances and containers to raw Python values."""

    if isinstance(value, BaseModel):
        raw: dict[str, Any] = {}
        for key, item in value.__dict__.items():
            raw[key] = _extract_raw_value(item)
        extra = getattr(value, "__pydantic_extra__", None)
        if extra:
            for key, item in extra.items():
                raw[key] = _extract_raw_value(item)
        return raw
    if isinstance(value, Mapping):
        return {k: _extract_raw_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_extract_raw_value(item) for item in value]
    if isinstance(value, tuple):
        return [_extract_raw_value(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    return value


def revalidate_contract(
    instance: Any,
    expected_type: type[TContract],
) -> TContract:
    """Revalidate an existing contract instance from its actual current values.

    Catches in-process nested mutation, model_construct bypasses, and
    model_copy(update=...) bypasses before crossing trust boundaries.
    """

    if not isinstance(instance, expected_type):
        raise TypeError(
            f"Expected {expected_type.__name__}, got {type(instance).__name__}"
        )
    raw_payload = _extract_raw_value(instance)
    return expected_type.model_validate(raw_payload)


def revalidate_experiment_request(request: ExperimentRequest) -> ExperimentRequest:
    """Boundary-revalidate an ExperimentRequest instance."""

    return revalidate_contract(request, ExperimentRequest)


def revalidate_candidate_result(result: CandidateResult) -> CandidateResult:
    """Boundary-revalidate a CandidateResult instance."""

    return revalidate_contract(result, CandidateResult)


def revalidate_artifact_manifest(manifest: ArtifactManifest) -> ArtifactManifest:
    """Boundary-revalidate an ArtifactManifest instance."""

    return revalidate_contract(manifest, ArtifactManifest)


def revalidate_artifact_provenance(
    provenance: ArtifactProvenance,
) -> ArtifactProvenance:
    """Boundary-revalidate an ArtifactProvenance instance."""

    return revalidate_contract(provenance, ArtifactProvenance)


def serialize_canonical_json(model: _StrictContractModel) -> str:
    """Serialize a revalidated contract deterministically to canonical JSON."""

    revalidated = revalidate_contract(model, type(model))
    payload = revalidated.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False)


def validate_manifest_provenance_binding(
    manifest: ArtifactManifest,
    provenance: ArtifactProvenance,
) -> None:
    """Verify strict identity and configuration binding between manifest and provenance."""

    manifest = revalidate_artifact_manifest(manifest)
    provenance = revalidate_artifact_provenance(provenance)

    for attr in (
        "schema_version",
        "campaign_id",
        "run_id",
        "experiment_id",
        "attempt",
        "artifact_id",
        "model_type",
        "dataset_fingerprint",
        "split_manifest_id",
        "evaluation_protocol_version",
        "training_protocol_version",
    ):
        if getattr(manifest, attr) != getattr(provenance, attr):
            raise ValueError(
                f"ArtifactProvenance.{attr} does not match ArtifactManifest.{attr}"
            )


def validate_request_result_binding(
    request: ExperimentRequest,
    result: CandidateResult,
    *,
    provenance: ArtifactProvenance | None = None,
    runtime_context: Any | None = None,
    allow_validation_holdout_scoring: bool = False,
    max_allowed_n_jobs: int = DEFAULT_MAX_N_JOBS,
    supported_evaluation_protocol_versions: tuple[str, ...] = (
        SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
    ),
    supported_training_protocol_versions: tuple[str, ...] = (
        SUPPORTED_TRAINING_PROTOCOL_VERSIONS
    ),
    require_provenance: bool = False,
) -> None:
    """Verify request-to-result binding (partial identity check if provenance=None).

    When provenance is None and require_provenance is False, this validates
    Request/Result/Manifest identity and hyperparameter binding only; seed,
    feature-allowlist, and split-lineage provenance require passing `provenance`
    (or calling `validate_complete_candidate_lineage`).
    """

    request = revalidate_experiment_request(request)
    result = revalidate_candidate_result(result)
    if provenance is not None:
        provenance = revalidate_artifact_provenance(provenance)

    if runtime_context is not None:
        if hasattr(runtime_context, "allow_validation_holdout_scoring"):
            raw_holdout = getattr(runtime_context, "allow_validation_holdout_scoring")
            if type(raw_holdout) is not bool:
                raise ValueError(
                    "runtime_context.allow_validation_holdout_scoring must be a strict bool"
                )
            allow_validation_holdout_scoring = raw_holdout
        if hasattr(runtime_context, "max_allowed_n_jobs"):
            max_allowed_n_jobs = getattr(runtime_context, "max_allowed_n_jobs")
        if hasattr(runtime_context, "supported_evaluation_protocol_versions"):
            supported_evaluation_protocol_versions = tuple(
                getattr(runtime_context, "supported_evaluation_protocol_versions")
            )
        if hasattr(runtime_context, "supported_training_protocol_versions"):
            supported_training_protocol_versions = tuple(
                getattr(runtime_context, "supported_training_protocol_versions")
            )

    if type(allow_validation_holdout_scoring) is not bool:
        raise ValueError("allow_validation_holdout_scoring must be a strict bool")

    validate_runtime_n_jobs(1, maximum=max_allowed_n_jobs)

    if request.evaluation_protocol_version not in supported_evaluation_protocol_versions:
        raise ValueError(
            "ExperimentRequest.evaluation_protocol_version is not supported by runtime policy"
        )

    # Fields that must agree across Request and Result (including FAILED results)
    for attr in (
        "schema_version",
        "campaign_id",
        "run_id",
        "experiment_id",
        "attempt",
        "model_type",
        "dataset_version",
        "feature_schema_version",
        "dataset_fingerprint",
        "split_manifest_id",
        "feature_bundle",
        "preprocessing_profile",
        "calibration_method",
        "decision_threshold",
        "evaluation_protocol_version",
        "optuna_trial_number",
        "parent_mlflow_run_id",
    ):
        if getattr(result, attr) != getattr(request, attr):
            raise ValueError(
                f"CandidateResult.{attr} does not match ExperimentRequest.{attr}"
            )

    if not strict_mapping_equal(request.hyperparameters, result.hyperparameters):
        raise ValueError(
            "CandidateResult.hyperparameters must exactly match requested hyperparameters"
        )

    if result.resolved_hyperparameters is not None:
        for key, req_val in request.hyperparameters.items():
            if key not in result.resolved_hyperparameters or not strict_scalar_equal(
                result.resolved_hyperparameters[key],
                req_val,
            ):
                raise ValueError(
                    f"Requested hyperparameter {key!r} altered or omitted in resolved_hyperparameters"
                )
        if "n_jobs" in result.resolved_hyperparameters:
            validate_runtime_n_jobs(
                result.resolved_hyperparameters["n_jobs"],
                maximum=max_allowed_n_jobs,
            )
        if "random_state" in result.resolved_hyperparameters and not strict_scalar_equal(
            result.resolved_hyperparameters["random_state"],
            request.random_seed,
        ):
            raise ValueError(
                "CandidateResult.resolved_hyperparameters['random_state'] must match request.random_seed"
            )

    if result.validation_metrics is not None:
        if not allow_validation_holdout_scoring:
            raise ValueError(
                "CandidateResult contains validation_metrics without trusted holdout scoring authorization"
            )
        if (
            result.validation_metrics.calibration_summary is not None
            and result.validation_metrics.calibration_summary.method.value
            != request.calibration_method
        ):
            raise ValueError(
                "validation_metrics.calibration_summary.method does not match request.calibration_method"
            )

    if result.status == CandidateExecutionStatus.FAILED:
        if provenance is not None:
            raise ValueError(
                "FAILED CandidateResult must not be paired with ArtifactProvenance"
            )
        return

    if require_provenance and provenance is None:
        raise ValueError(
            "Complete lineage verification requires ArtifactProvenance for SUCCESS CandidateResult"
        )

    # SUCCESS cross-contract checks
    assert result.fold_metrics is not None
    assert result.cv_summary is not None
    assert result.artifact_manifest is not None

    if len(result.fold_metrics) != request.cv_folds:
        raise ValueError(
            f"CandidateResult fold count ({len(result.fold_metrics)}) "
            f"does not match request.cv_folds ({request.cv_folds})"
        )
    if result.cv_summary.fold_count != request.cv_folds:
        raise ValueError(
            f"cv_summary.fold_count ({result.cv_summary.fold_count}) "
            f"does not match request.cv_folds ({request.cv_folds})"
        )

    manifest = result.artifact_manifest
    if manifest.training_protocol_version not in supported_training_protocol_versions:
        raise ValueError(
            "ArtifactManifest.training_protocol_version is not supported by runtime policy"
        )

    if provenance is not None:
        validate_manifest_provenance_binding(manifest, provenance)

        for attr in (
            "dataset_version",
            "feature_schema_version",
            "feature_bundle",
            "preprocessing_profile",
            "calibration_method",
            "decision_threshold",
            "random_seed",
            "cv_folds",
        ):
            if getattr(provenance, attr) != getattr(request, attr):
                raise ValueError(
                    f"ArtifactProvenance.{attr} does not match ExperimentRequest.{attr}"
                )

        if not strict_mapping_equal(
            request.hyperparameters,
            provenance.requested_hyperparameters,
        ):
            raise ValueError(
                "ArtifactProvenance.requested_hyperparameters does not match ExperimentRequest"
            )

        assert result.resolved_hyperparameters is not None
        if not strict_mapping_equal(
            result.resolved_hyperparameters,
            provenance.resolved_hyperparameters,
        ):
            raise ValueError(
                "ArtifactProvenance.resolved_hyperparameters does not match CandidateResult"
            )


def validate_complete_candidate_lineage(
    request: ExperimentRequest,
    result: CandidateResult,
    *,
    provenance: ArtifactProvenance | None,
    runtime_context: Any | None = None,
    allow_validation_holdout_scoring: bool = False,
    max_allowed_n_jobs: int = DEFAULT_MAX_N_JOBS,
    supported_evaluation_protocol_versions: tuple[str, ...] = (
        SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
    ),
    supported_training_protocol_versions: tuple[str, ...] = (
        SUPPORTED_TRAINING_PROTOCOL_VERSIONS
    ),
) -> None:
    """Enforce complete end-to-end lineage verification across Request, Result, Manifest, and Provenance.

    Requires valid ArtifactProvenance for SUCCESS results (never silently skips
    random_seed, feature-allowlist, or split-lineage checks), while allowing
    provenance=None for legitimate FAILED results.
    """

    validate_request_result_binding(
        request,
        result,
        provenance=provenance,
        runtime_context=runtime_context,
        allow_validation_holdout_scoring=allow_validation_holdout_scoring,
        max_allowed_n_jobs=max_allowed_n_jobs,
        supported_evaluation_protocol_versions=supported_evaluation_protocol_versions,
        supported_training_protocol_versions=supported_training_protocol_versions,
        require_provenance=True,
    )


def _validate_optional_runtime_context_bindings(
    runtime_context: Any,
    request: ExperimentRequest,
    result: CandidateResult,
    provenance: ArtifactProvenance | None,
) -> None:
    """Validate optional identity/protocol/sample fields exposed by a trusted runtime context."""

    for attr in (
        "dataset_version",
        "feature_schema_version",
        "feature_bundle",
        "preprocessing_profile",
        "calibration_method",
        "evaluation_protocol_version",
    ):
        if hasattr(runtime_context, attr):
            val = getattr(runtime_context, attr)
            if type(val) is not str:
                raise ValueError(f"runtime_context.{attr} must be a strict str")
            if getattr(request, attr) != val:
                raise ValueError(
                    f"ExperimentRequest.{attr} does not match runtime_context.{attr}"
                )

    for digest_attr in ("dataset_fingerprint", "split_manifest_id"):
        if hasattr(runtime_context, digest_attr):
            digest = validate_sha256(getattr(runtime_context, digest_attr))
            if getattr(request, digest_attr) != digest:
                raise ValueError(
                    f"ExperimentRequest.{digest_attr} does not match runtime_context.{digest_attr}"
                )

    if hasattr(runtime_context, "decision_threshold"):
        thresh = validate_finite_number(getattr(runtime_context, "decision_threshold"))
        if request.decision_threshold != thresh:
            raise ValueError(
                "ExperimentRequest.decision_threshold does not match runtime_context.decision_threshold"
            )

    for int_attr in ("random_seed", "cv_folds"):
        if hasattr(runtime_context, int_attr):
            int_val = validate_strict_int(getattr(runtime_context, int_attr), minimum=1)
            if getattr(request, int_attr) != int_val:
                raise ValueError(
                    f"ExperimentRequest.{int_attr} does not match runtime_context.{int_attr}"
                )

    if hasattr(runtime_context, "training_protocol_version"):
        tp_val = getattr(runtime_context, "training_protocol_version")
        if type(tp_val) is not str:
            raise ValueError("runtime_context.training_protocol_version must be a strict str")
        if result.artifact_manifest is not None and result.artifact_manifest.training_protocol_version != tp_val:
            raise ValueError(
                "ArtifactManifest.training_protocol_version does not match runtime_context.training_protocol_version"
            )
        if provenance is not None and provenance.training_protocol_version != tp_val:
            raise ValueError(
                "ArtifactProvenance.training_protocol_version does not match runtime_context.training_protocol_version"
            )

    if hasattr(runtime_context, "trusted_development_sample_count"):
        sample_total = validate_strict_int(
            getattr(runtime_context, "trusted_development_sample_count"),
            minimum=1,
        )
        if result.cv_metrics is not None and result.cv_metrics.sample_count != sample_total:
            raise ValueError(
                f"cv_metrics.sample_count ({result.cv_metrics.sample_count}) does not match "
                f"runtime_context.trusted_development_sample_count ({sample_total})"
            )
        if result.fold_metrics is not None:
            for fold in result.fold_metrics:
                fold_samples = fold.train_sample_count + fold.eval_sample_count
                if fold_samples != sample_total:
                    raise ValueError(
                        f"Fold {fold.fold_index} sample total ({fold_samples}) does not match "
                        f"runtime_context.trusted_development_sample_count ({sample_total})"
                    )


def validate_production_candidate_acceptance(
    request: ExperimentRequest,
    result: CandidateResult,
    *,
    provenance: ArtifactProvenance | None,
    trusted_n_jobs: int | None = None,
    trusted_development_patient_count: int | None = None,
    runtime_context: Any | None = None,
    allow_validation_holdout_scoring: bool | None = None,
    max_active_attempt: int = MAX_ACTIVE_CAMPAIGN_ATTEMPT,
) -> None:
    """Authoritative ML-facing initial production acceptance boundary (V4).

    Enforces M1-M2-015 / M1-M2-016 and M1-V3-001 through M1-V3-004:
    - Authoritative single source when runtime_context is provided (rejects conflicting
      explicit overrides for trusted_n_jobs, trusted_development_patient_count, and
      allow_validation_holdout_scoring; never uses bool() coercion on authorization).
    - Preserves scalar-only testing when runtime_context is None (note: scalar arguments
      alone do not prove trusted production runtime origin).
    - Enforces initial campaign attempt cap (attempt <= 2; max_active_attempt cannot relax > 2).
    - Enforces active search policy on request.hyperparameters and complete production
      resolved_hyperparameters for SUCCESS candidates.
    - Binds canonical SHA-256 split_manifest_id and fold patient counts to trusted policy.
    """

    if allow_validation_holdout_scoring is not None and type(allow_validation_holdout_scoring) is not bool:
        raise ValueError("allow_validation_holdout_scoring must be a strict bool when specified")

    if runtime_context is not None:
        if not hasattr(runtime_context, "trusted_n_jobs"):
            raise ValueError(
                "runtime_context must expose required attribute 'trusted_n_jobs'"
            )
        if not hasattr(runtime_context, "trusted_development_patient_count"):
            raise ValueError(
                "runtime_context must expose required attribute 'trusted_development_patient_count'"
            )

        ctx_n_jobs = validate_runtime_n_jobs(
            getattr(runtime_context, "trusted_n_jobs"),
            maximum=ABSOLUTE_MAX_N_JOBS,
        )
        if trusted_n_jobs is not None:
            explicit_n_jobs = validate_runtime_n_jobs(
                trusted_n_jobs,
                maximum=ABSOLUTE_MAX_N_JOBS,
            )
            if explicit_n_jobs != ctx_n_jobs:
                raise ValueError(
                    f"Conflicting runtime policy: explicit trusted_n_jobs={explicit_n_jobs} "
                    f"contradicts runtime_context.trusted_n_jobs={ctx_n_jobs}"
                )
        checked_n_jobs = ctx_n_jobs

        ctx_patients = validate_strict_int(
            getattr(runtime_context, "trusted_development_patient_count"),
            minimum=1,
        )
        if trusted_development_patient_count is not None:
            explicit_patients = validate_strict_int(
                trusted_development_patient_count,
                minimum=1,
            )
            if explicit_patients != ctx_patients:
                raise ValueError(
                    f"Conflicting runtime policy: explicit trusted_development_patient_count={explicit_patients} "
                    f"contradicts runtime_context.trusted_development_patient_count={ctx_patients}"
                )
        checked_patient_count = ctx_patients

        if hasattr(runtime_context, "allow_validation_holdout_scoring"):
            ctx_holdout = getattr(runtime_context, "allow_validation_holdout_scoring")
            if type(ctx_holdout) is not bool:
                raise ValueError(
                    "runtime_context.allow_validation_holdout_scoring must be a strict bool"
                )
            if (
                allow_validation_holdout_scoring is not None
                and allow_validation_holdout_scoring != ctx_holdout
            ):
                raise ValueError(
                    f"Conflicting runtime policy: explicit allow_validation_holdout_scoring={allow_validation_holdout_scoring} "
                    f"contradicts runtime_context.allow_validation_holdout_scoring={ctx_holdout}"
                )
            effective_holdout_scoring = ctx_holdout
        else:
            effective_holdout_scoring = (
                False if allow_validation_holdout_scoring is None else allow_validation_holdout_scoring
            )

        if hasattr(runtime_context, "max_allowed_n_jobs"):
            runtime_ceiling = validate_runtime_n_jobs(
                getattr(runtime_context, "max_allowed_n_jobs"),
                maximum=ABSOLUTE_MAX_N_JOBS,
            )
            if checked_n_jobs > runtime_ceiling:
                raise ValueError(
                    f"trusted_n_jobs={checked_n_jobs} exceeds runtime_context.max_allowed_n_jobs={runtime_ceiling}"
                )
    else:
        if trusted_n_jobs is None:
            raise ValueError(
                "Explicit trusted_n_jobs runtime allocation is required at the production acceptance boundary"
            )
        if trusted_development_patient_count is None:
            raise ValueError(
                "Explicit trusted_development_patient_count is required at the production acceptance boundary"
            )
        checked_n_jobs = validate_runtime_n_jobs(
            trusted_n_jobs,
            maximum=ABSOLUTE_MAX_N_JOBS,
        )
        checked_patient_count = validate_strict_int(
            trusted_development_patient_count,
            minimum=1,
        )
        effective_holdout_scoring = (
            False if allow_validation_holdout_scoring is None else allow_validation_holdout_scoring
        )

    checked_max_attempt = validate_attempt(
        max_active_attempt,
        maximum=MAX_GENERAL_ATTEMPT,
    )
    if checked_max_attempt > MAX_ACTIVE_CAMPAIGN_ATTEMPT:
        raise ValueError(
            f"max_active_attempt={checked_max_attempt} cannot relax the initial campaign maximum ({MAX_ACTIVE_CAMPAIGN_ATTEMPT})"
        )

    request = revalidate_experiment_request(request)
    result = revalidate_candidate_result(result)
    if provenance is not None:
        provenance = revalidate_artifact_provenance(provenance)

    if runtime_context is not None:
        _validate_optional_runtime_context_bindings(runtime_context, request, result, provenance)

    if request.attempt > checked_max_attempt:
        raise ValueError(
            f"ExperimentRequest.attempt={request.attempt} exceeds active campaign limit ({checked_max_attempt})"
        )
    if result.attempt > checked_max_attempt:
        raise ValueError(
            f"CandidateResult.attempt={result.attempt} exceeds active campaign limit ({checked_max_attempt})"
        )

    if request.evaluation_protocol_version != EVALUATION_PROTOCOL_VERSION:
        raise ValueError(
            f"Production acceptance requires evaluation_protocol_version={EVALUATION_PROTOCOL_VERSION!r}"
        )

    validate_initial_agent_search_parameters(
        request.model_type.value,
        dict(request.hyperparameters),
        require_complete=True,
    )

    validate_complete_candidate_lineage(
        request,
        result,
        provenance=provenance,
        runtime_context=runtime_context,
        allow_validation_holdout_scoring=effective_holdout_scoring,
        max_allowed_n_jobs=checked_n_jobs,
        supported_evaluation_protocol_versions=(EVALUATION_PROTOCOL_VERSION,),
        supported_training_protocol_versions=(TRAINING_PROTOCOL_VERSION,),
    )

    if result.status == CandidateExecutionStatus.FAILED:
        return

    assert provenance is not None
    assert result.resolved_hyperparameters is not None
    assert result.fold_metrics is not None
    assert result.cv_metrics is not None
    assert result.artifact_manifest is not None

    if provenance.training_protocol_version != TRAINING_PROTOCOL_VERSION:
        raise ValueError(
            f"Production acceptance requires training_protocol_version={TRAINING_PROTOCOL_VERSION!r}"
        )
    if result.artifact_manifest.training_protocol_version != TRAINING_PROTOCOL_VERSION:
        raise ValueError(
            f"Production acceptance requires ArtifactManifest.training_protocol_version={TRAINING_PROTOCOL_VERSION!r}"
        )

    validate_production_resolved_hyperparameters(
        result.model_type.value,
        dict(result.resolved_hyperparameters),
        trusted_n_jobs=checked_n_jobs,
    )

    for fold in result.fold_metrics:
        fold_patients = fold.train_patient_count + fold.eval_patient_count
        if fold_patients != checked_patient_count:
            raise ValueError(
                f"Fold {fold.fold_index} reported patient total ({fold_patients}) "
                f"does not match trusted_development_patient_count ({checked_patient_count})"
            )
        if fold.patient_overlap_count != 0:
            raise ValueError("Fold patient_overlap_count must be 0")

    # Enforce defined finite brier_score in [0.0, 1.0] across all non-empty ML-facing probability evaluations
    reports_to_check = [result.cv_metrics, *(fold.metrics for fold in result.fold_metrics)]
    if result.validation_metrics is not None:
        reports_to_check.append(result.validation_metrics)
    for report in reports_to_check:
        validate_finite_number(report.brier_score, minimum=0.0, maximum=1.0)
