"""Proposed Pydantic v2 shared contracts for CKD Agent Loop (Phase 2.1 Hardened).

STATUS: PROPOSAL ONLY — NOT TEAM-APPROVED SHARED SCHEMA.
Author: Member 1 (ML Pipeline Engineer).

These contracts reside under Member 1's owned namespace (`ml/`) while no
authoritative `shared/schemas.py` exists on GitHub (`main`, `feature/1-ml-pipeline`,
or `origin/feature/2-agent-loop`).

Phase 2.1 Hardening Summary:
- Correction A: Strict Logistic Regression (`elasticnet` requires non-null `l1_ratio`,
  exact solver-penalty compatibility) and Random Forest / XGBoost `n_jobs` + complete
  hyperparameter domain validation.
- Correction B: Disabled silent whitespace stripping (`str_strip_whitespace=False`)
  and replaced `$` regex matching with `re.fullmatch` + explicit control/whitespace/
  trailing-dot rejection across IDs, SHA-256 digests, git commits, and param names.
- Correction C: Enforced explicit supported evaluation & training protocol versions
  across ExperimentRequest, MetricsReport, ArtifactManifest, ArtifactProvenance,
  CandidateResult, and TrainingRuntimeContext.
- Correction D: Enforced exact canonical local artifact URI structure
  `artifacts/<run_id>/<experiment_id>/pipeline.joblib` (and `provenance.json`),
  added `run_id` and `provenance_sha256` to `ArtifactManifest`, rejected
  `mlflow-artifacts://` authorities, URL-encoded traversals, and cross-run references.
- Correction E: Enforced confusion-matrix mathematical consistency for accuracy,
  precision, recall, specificity, and F1 (`METRIC_CONSISTENCY_TOLERANCE = 1e-4`),
  zero-denominator undefined-metric rules, and single-class AUROC/AP rules;
  separated `FoldSummaryMetrics` from sample-level `MetricsReport`.
- Hardening: Added `frozen=True` immutability, `ArtifactProvenance`,
  `validate_request_result_binding()`, and `validate_candidate_judge_binding()`.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Literal, Union
from urllib.parse import unquote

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

# ---------------------------------------------------------------------------
# Protocol & V2 Dataset Constants
# ---------------------------------------------------------------------------

SUPPORTED_CONTRACT_SCHEMA_VERSIONS: tuple[str, ...] = ("2.0.0",)
DEFAULT_CONTRACT_SCHEMA_VERSION: str = "2.0.0"

DATASET_VERSION_V2: str = "V2"
FEATURE_SCHEMA_VERSION_V2: str = "2.0"

SUPPORTED_EVALUATION_PROTOCOL_VERSIONS: tuple[str, ...] = ("v2-sgkf5-dev-1.0",)
DEFAULT_EVALUATION_PROTOCOL_VERSION: str = "v2-sgkf5-dev-1.0"

SUPPORTED_TRAINING_PROTOCOL_VERSIONS: tuple[str, ...] = ("v2-train-pipeline-1.0",)
DEFAULT_TRAINING_PROTOCOL_VERSION: str = "v2-train-pipeline-1.0"

# Parallelism safety ceiling for request-level validation (no unbounded n_jobs=-1)
DEFAULT_MAX_REQUEST_N_JOBS: int = 8
ABSOLUTE_MAX_N_JOBS_CAP: int = 32

# Mathematical consistency tolerance between ConfusionMatrix and derived metrics
METRIC_CONSISTENCY_TOLERANCE: float = 1e-4

# Exact 37 authorized predictors from reports/ml/phase1/feature_manifest.json
AUTHORIZED_V2_PREDICTORS: tuple[str, ...] = (
    "age_years",
    "bmi_kg_m2",
    "bun_mg_dl",
    "diabetes_history",
    "diastolic_bp_mmhg",
    "egfr_change_12m",
    "egfr_change_6m",
    "egfr_max",
    "egfr_mean",
    "egfr_min",
    "egfr_slope_per_year",
    "egfr_std",
    "glucose_mg_dl",
    "hba1c_pct",
    "history_duration_months",
    "hypertension_history",
    "kidney_marker_abnormal",
    "latest_egfr",
    "latest_uacr",
    "mean_diastolic_bp",
    "mean_glucose",
    "mean_hba1c",
    "mean_systolic_bp",
    "months_since_last_visit",
    "potassium_mmol_l",
    "serum_albumin_g_dl",
    "serum_creatinine_mg_dl",
    "sex",
    "sodium_mmol_l",
    "systolic_bp_mmhg",
    "uacr_max",
    "uacr_mean",
    "uacr_slope_per_year",
    "uric_acid_mg_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    "visit_count",
)

METADATA_COLUMNS: frozenset[str] = frozenset(
    {"landmark_id", "patient_id", "prediction_month", "split"}
)
PROHIBITED_TARGET_AND_FUTURE_COLUMNS: frozenset[str] = frozenset(
    {
        "simulated_decline_5pct_12m",
        "simulated_decline_10pct_12m",
        "simulated_decline_15pct_12m",
        "simulated_decline_20pct_12m",
        "future_egfr_change_12m",
    }
)

_SAFE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,127}")
_MLFLOW_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_GIT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")
_HYPERPARAM_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_FORBIDDEN_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "patient_id",
        "patient_ids",
        "landmark_id",
        "landmark_ids",
        "raw_record",
        "raw_records",
        "traceback",
        "stack_trace",
        "password",
        "secret",
        "token",
        "api_key",
        "credential",
        "restricted_data",
    }
)
_CONTROL_OR_WHITESPACE_CHARS: tuple[str, ...] = ("\n", "\r", "\t", "\x00", "\v", "\f")

ScalarParam = Union[StrictBool, StrictInt, StrictFloat, StrictStr, None]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ModelType(str, Enum):
    """Supported model family identifiers (Phase 2 proposal)."""

    DUMMY_PRIOR = "dummy_prior"
    LOGISTIC_REGRESSION = "logistic_regression"
    RANDOM_FOREST = "random_forest"
    XGBOOST = "xgboost"


class PreprocessingProfile(str, Enum):
    """Proposed leakage-safe preprocessing profiles."""

    LINEAR_SCALED_MEDIAN_OHE = "linear_scaled_median_onehot"
    LINEAR_SCALED_MEDIAN_INDICATOR_OHE = "linear_scaled_median_indicator_onehot"
    TREE_MEDIAN_OHE = "tree_median_onehot"
    TREE_MEDIAN_INDICATOR_OHE = "tree_median_indicator_onehot"


class CalibrationMethod(str, Enum):
    """Supported probability calibration strategies."""

    NONE = "none"
    SIGMOID = "sigmoid"
    ISOTONIC = "isotonic"


class EvaluationScope(str, Enum):
    """Distinct sample-level evaluation scopes; never treat as interchangeable."""

    DEVELOPMENT_CV_OOF = "development_cv_oof"
    DEVELOPMENT_CV_FOLD = "development_cv_fold"
    OFFICIAL_VALIDATION_HOLDOUT = "official_validation_holdout"
    RESTRICTED_FINAL_EVALUATION = "restricted_final_evaluation"


class CandidateExecutionStatus(str, Enum):
    """ML pipeline execution outcome (distinct from Judge verdict)."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class JudgeVerdict(str, Enum):
    """Independent Judge gate verdict (Member 3 ownership)."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class ErrorCode(str, Enum):
    """Standardized failure categories across the ML pipeline boundary."""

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
    """Pipeline stage where a failure occurred."""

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
# Strict Validation Helpers
# ---------------------------------------------------------------------------


def _reject_control_or_whitespace(value: str, field_name: str) -> None:
    """Reject control characters and any whitespace without normalizing."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string.")
    if any(ch in value for ch in _CONTROL_OR_WHITESPACE_CHARS) or any(
        ch.isspace() for ch in value
    ):
        raise ValueError(
            f"{field_name} must not contain whitespace, newlines, tabs, or control characters."
        )


def _validate_safe_identifier(value: str, field_name: str) -> str:
    """Strictly validate portable filesystem-safe identifier without silent normalization."""
    _reject_control_or_whitespace(value, field_name)
    if ".." in value or "/" in value or "\\" in value:
        raise ValueError(f"{field_name} contains prohibited path or traversal characters.")
    if value.endswith("."):
        raise ValueError(f"{field_name} must not end with a period ('.').")
    if not _SAFE_ID_PATTERN.fullmatch(value):
        raise ValueError(
            f"{field_name} must fully match {_SAFE_ID_PATTERN.pattern!r} "
            "(alphanumeric start; only [A-Za-z0-9._-], length 2-128, no trailing period)."
        )
    stem = value.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"{field_name} uses a reserved operating-system identifier.")
    return value


def _validate_mlflow_run_id(value: str) -> str:
    """Strictly validate MLflow run identifier (no whitespace, slashes, or control chars)."""
    _reject_control_or_whitespace(value, "mlflow_run_id")
    if not _MLFLOW_RUN_ID_PATTERN.fullmatch(value):
        raise ValueError(
            "mlflow_run_id must fully match [A-Za-z0-9_-]{1,128}."
        )
    return value


def _validate_sha256(value: str, field_name: str) -> str:
    """Validate exact lowercase 64-character hex SHA-256 digest (no trailing newline)."""
    _reject_control_or_whitespace(value, field_name)
    if not _SHA256_PATTERN.fullmatch(value):
        raise ValueError(
            f"{field_name} must be an exact lowercase 64-character hexadecimal SHA-256 digest."
        )
    return value


def _validate_git_commit(value: str) -> str:
    """Validate exact lowercase 7-40 char hex Git commit hash."""
    _reject_control_or_whitespace(value, "git_commit")
    if not _GIT_COMMIT_PATTERN.fullmatch(value):
        raise ValueError("git_commit must be an exact lowercase 7-40 character hex commit SHA.")
    return value


def _validate_schema_version(value: str) -> str:
    """Reject unsupported contract schema versions."""
    _reject_control_or_whitespace(value, "schema_version")
    if value not in SUPPORTED_CONTRACT_SCHEMA_VERSIONS:
        raise ValueError(
            f"Unsupported contract schema_version {value!r}; "
            f"supported versions: {SUPPORTED_CONTRACT_SCHEMA_VERSIONS}."
        )
    return value


def _validate_protocol_version(
    value: str,
    field_name: str,
    supported_versions: tuple[str, ...],
) -> str:
    """Reject unknown or unsupported protocol versions."""
    _reject_control_or_whitespace(value, field_name)
    if value not in supported_versions:
        raise ValueError(
            f"Unsupported {field_name} {value!r}; supported versions: {supported_versions}."
        )
    return value


def _validate_finite_float(value: float, field_name: str) -> float:
    """Reject NaN, +inf, -inf, and boolean values disguised as numbers."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a float, not bool.")
    if not math.isfinite(value):
        raise ValueError(f"{field_name} must be finite (NaN and Infinity are prohibited).")
    return float(value)


def _validate_strict_int(value: Any, field_name: str) -> int:
    """Require an actual int (explicitly rejecting bool, float, and str)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer (not bool, float, or string).")
    return value


def _validate_strict_number(value: Any, field_name: str) -> float:
    """Require a finite int or float (explicitly rejecting bool and str)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number (not bool or string).")
    return _validate_finite_float(float(value), field_name)


def _validate_canonical_local_artifact_uri(
    uri: str,
    run_id: str,
    experiment_id: str,
    expected_filename: str,
    field_name: str = "artifact_uri",
) -> str:
    """Enforce exact canonical portable local artifact URI structure.

    Expected form: `artifacts/<run_id>/<experiment_id>/<expected_filename>`.
    Defers `mlflow-artifacts:/` URI acceptance until team approval (DEC-14)
    and explicitly rejects authority-bearing `mlflow-artifacts://...`, absolute
    paths, Windows drive paths, backslashes, encoded separators/traversal,
    control characters, and cross-run/cross-experiment references.
    """
    _reject_control_or_whitespace(uri, field_name)
    if "\\" in uri or ":" in uri or "%" in uri:
        raise ValueError(
            f"{field_name} contains prohibited backslash, scheme/drive colon, or percent-encoding."
        )
    decoded = unquote(uri)
    if decoded != uri or ".." in uri or "//" in uri:
        raise ValueError(
            f"{field_name} contains prohibited normalization, traversal, or double-slash segments."
        )
    expected = f"artifacts/{run_id}/{experiment_id}/{expected_filename}"
    if uri != expected:
        raise ValueError(
            f"{field_name} must strictly match canonical relative path {expected!r}, got {uri!r}."
        )
    return uri


def _validate_hyperparameters_for_model(
    model_type: ModelType, hyperparameters: dict[str, ScalarParam]
) -> dict[str, ScalarParam]:
    """Validate parameter names, types, compatibility, and domains per model family."""
    for key, val in hyperparameters.items():
        if not isinstance(key, str) or not _HYPERPARAM_NAME_PATTERN.fullmatch(key):
            raise ValueError(f"Invalid hyperparameter name {key!r}.")
        if isinstance(val, float) and not math.isfinite(val):
            raise ValueError(f"Hyperparameter {key!r} must be finite.")
        if isinstance(val, str) and any(
            token in val.lower() for token in ("eval(", "exec(", "__", "import ", "lambda ")
        ):
            raise ValueError(f"Hyperparameter {key!r} contains prohibited expression text.")

    allowed_specs: dict[ModelType, set[str]] = {
        ModelType.DUMMY_PRIOR: {"strategy"},
        ModelType.LOGISTIC_REGRESSION: {
            "C",
            "penalty",
            "solver",
            "max_iter",
            "class_weight",
            "l1_ratio",
        },
        ModelType.RANDOM_FOREST: {
            "n_estimators",
            "max_depth",
            "min_samples_split",
            "min_samples_leaf",
            "max_features",
            "class_weight",
            "n_jobs",
        },
        ModelType.XGBOOST: {
            "n_estimators",
            "max_depth",
            "learning_rate",
            "subsample",
            "colsample_bytree",
            "min_child_weight",
            "reg_alpha",
            "reg_lambda",
            "scale_pos_weight",
            "n_jobs",
        },
    }

    allowed = allowed_specs[model_type]
    unknown = set(hyperparameters) - allowed
    if unknown:
        raise ValueError(
            f"Unsupported hyperparameters for {model_type.value}: {sorted(unknown)}."
        )

    if model_type == ModelType.DUMMY_PRIOR:
        if "strategy" in hyperparameters:
            strategy = hyperparameters["strategy"]
            if not isinstance(strategy, str) or strategy not in {
                "prior",
                "most_frequent",
                "stratified",
            }:
                raise ValueError(
                    "dummy_prior.strategy must be one of 'prior', 'most_frequent', 'stratified'."
                )

    elif model_type == ModelType.LOGISTIC_REGRESSION:
        if "C" in hyperparameters:
            c_val = _validate_strict_number(hyperparameters["C"], "logistic_regression.C")
            if c_val <= 0.0:
                raise ValueError("logistic_regression.C must be > 0.0.")
        if "max_iter" in hyperparameters:
            max_iter = _validate_strict_int(
                hyperparameters["max_iter"], "logistic_regression.max_iter"
            )
            if not (50 <= max_iter <= 100_000):
                raise ValueError("logistic_regression.max_iter must be in [50, 100000].")

        penalty = hyperparameters.get("penalty", "l2")
        solver = hyperparameters.get("solver", "lbfgs")
        if penalty is not None and (
            not isinstance(penalty, str) or penalty not in {"l1", "l2", "elasticnet"}
        ):
            raise ValueError(f"Unsupported logistic_regression.penalty: {penalty!r}.")
        if not isinstance(solver, str) or solver not in {
            "lbfgs",
            "liblinear",
            "saga",
            "newton-cg",
        }:
            raise ValueError(f"Unsupported logistic_regression.solver: {solver!r}.")

        solver_penalties: dict[str, set[str | None]] = {
            "lbfgs": {"l2", None},
            "newton-cg": {"l2", None},
            "liblinear": {"l1", "l2"},
            "saga": {"l1", "l2", "elasticnet", None},
        }
        if penalty not in solver_penalties[solver]:
            raise ValueError(
                f"Incompatible logistic_regression combination: penalty={penalty!r} "
                f"with solver={solver!r}."
            )

        if penalty == "elasticnet":
            if "l1_ratio" not in hyperparameters or hyperparameters["l1_ratio"] is None:
                raise ValueError(
                    "logistic_regression penalty='elasticnet' requires a non-null numeric l1_ratio in [0.0, 1.0]."
                )
            l1_ratio = _validate_strict_number(
                hyperparameters["l1_ratio"], "logistic_regression.l1_ratio"
            )
            if not (0.0 <= l1_ratio <= 1.0):
                raise ValueError("logistic_regression.l1_ratio must be in [0.0, 1.0].")
        elif "l1_ratio" in hyperparameters and hyperparameters["l1_ratio"] is not None:
            raise ValueError(
                "logistic_regression.l1_ratio must be omitted or None unless penalty='elasticnet'."
            )

        if "class_weight" in hyperparameters:
            cw = hyperparameters["class_weight"]
            if cw is not None and (not isinstance(cw, str) or cw != "balanced"):
                raise ValueError("logistic_regression.class_weight must be None or 'balanced'.")

    elif model_type == ModelType.RANDOM_FOREST:
        if "n_estimators" in hyperparameters:
            n_est = _validate_strict_int(
                hyperparameters["n_estimators"], "random_forest.n_estimators"
            )
            if not (1 <= n_est <= 2000):
                raise ValueError("random_forest.n_estimators must be an int in [1, 2000].")
        if "max_depth" in hyperparameters and hyperparameters["max_depth"] is not None:
            md = _validate_strict_int(hyperparameters["max_depth"], "random_forest.max_depth")
            if not (1 <= md <= 128):
                raise ValueError("random_forest.max_depth must be None or an int in [1, 128].")
        if "min_samples_split" in hyperparameters:
            mss = _validate_strict_int(
                hyperparameters["min_samples_split"], "random_forest.min_samples_split"
            )
            if mss < 2:
                raise ValueError("random_forest.min_samples_split must be an int >= 2.")
        if "min_samples_leaf" in hyperparameters:
            msl = _validate_strict_int(
                hyperparameters["min_samples_leaf"], "random_forest.min_samples_leaf"
            )
            if msl < 1:
                raise ValueError("random_forest.min_samples_leaf must be an int >= 1.")
        if "max_features" in hyperparameters:
            mf = hyperparameters["max_features"]
            if isinstance(mf, str):
                if mf not in {"sqrt", "log2"}:
                    raise ValueError("random_forest.max_features string must be 'sqrt' or 'log2'.")
            elif isinstance(mf, float):
                val_mf = _validate_finite_float(mf, "random_forest.max_features")
                if not (0.0 < val_mf <= 1.0):
                    raise ValueError("random_forest.max_features float must be in (0.0, 1.0].")
            elif isinstance(mf, int) and not isinstance(mf, bool):
                if mf < 1:
                    raise ValueError("random_forest.max_features int must be >= 1.")
            elif mf is not None:
                raise ValueError("Invalid random_forest.max_features type.")
        if "class_weight" in hyperparameters:
            cw = hyperparameters["class_weight"]
            if cw is not None and (
                not isinstance(cw, str) or cw not in {"balanced", "balanced_subsample"}
            ):
                raise ValueError("Invalid random_forest.class_weight.")
        if "n_jobs" in hyperparameters:
            n_jobs = _validate_strict_int(hyperparameters["n_jobs"], "random_forest.n_jobs")
            if not (1 <= n_jobs <= DEFAULT_MAX_REQUEST_N_JOBS):
                raise ValueError(
                    f"random_forest.n_jobs must be an int in [1, {DEFAULT_MAX_REQUEST_N_JOBS}]; "
                    "unbounded parallelism (-1/0) is prohibited without trusted runtime authorization."
                )

    elif model_type == ModelType.XGBOOST:
        if "n_estimators" in hyperparameters:
            n_est = _validate_strict_int(hyperparameters["n_estimators"], "xgboost.n_estimators")
            if not (1 <= n_est <= 5000):
                raise ValueError("xgboost.n_estimators must be an int in [1, 5000].")
        if "max_depth" in hyperparameters:
            md = _validate_strict_int(hyperparameters["max_depth"], "xgboost.max_depth")
            if not (1 <= md <= 16):
                raise ValueError("xgboost.max_depth must be an int in [1, 16].")
        if "learning_rate" in hyperparameters:
            lr = _validate_strict_number(hyperparameters["learning_rate"], "xgboost.learning_rate")
            if not (0.0 < lr <= 1.0):
                raise ValueError("xgboost.learning_rate must be in (0.0, 1.0].")
        for unit_param in ("subsample", "colsample_bytree"):
            if unit_param in hyperparameters:
                up = _validate_strict_number(hyperparameters[unit_param], f"xgboost.{unit_param}")
                if not (0.0 < up <= 1.0):
                    raise ValueError(f"xgboost.{unit_param} must be in (0.0, 1.0].")
        for nonneg_param in ("min_child_weight", "reg_alpha", "reg_lambda"):
            if nonneg_param in hyperparameters:
                np_val = _validate_strict_number(
                    hyperparameters[nonneg_param], f"xgboost.{nonneg_param}"
                )
                if np_val < 0.0:
                    raise ValueError(f"xgboost.{nonneg_param} must be >= 0.0.")
        if "scale_pos_weight" in hyperparameters:
            spw = _validate_strict_number(
                hyperparameters["scale_pos_weight"], "xgboost.scale_pos_weight"
            )
            if spw <= 0.0:
                raise ValueError("xgboost.scale_pos_weight must be > 0.0.")
        if "n_jobs" in hyperparameters:
            n_jobs = _validate_strict_int(hyperparameters["n_jobs"], "xgboost.n_jobs")
            if not (1 <= n_jobs <= DEFAULT_MAX_REQUEST_N_JOBS):
                raise ValueError(
                    f"xgboost.n_jobs must be an int in [1, {DEFAULT_MAX_REQUEST_N_JOBS}]; "
                    "unbounded parallelism (-1/0) is prohibited without trusted runtime authorization."
                )

    return hyperparameters


# ---------------------------------------------------------------------------
# Base Model Configuration
# ---------------------------------------------------------------------------


class _StrictContractModel(BaseModel):
    """Base contract model enforcing strict schema boundaries, immutability, and JSON safety."""

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


# ---------------------------------------------------------------------------
# Contract F — StructuredError
# ---------------------------------------------------------------------------


class StructuredError(_StrictContractModel):
    """Safe, structured error representation without patient records or secrets."""

    error_code: ErrorCode
    stage: ErrorStage
    message: StrictStr = Field(min_length=1, max_length=1000)
    retryable: StrictBool
    safe_context: dict[StrictStr, ScalarParam] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def _reject_traceback_or_blank_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("StructuredError.message must not be blank.")
        if "traceback (most recent call last)" in value.lower():
            raise ValueError("StructuredError.message must not embed raw Python tracebacks.")
        return value

    @field_validator("safe_context")
    @classmethod
    def _validate_safe_context(cls, value: dict[str, ScalarParam]) -> dict[str, ScalarParam]:
        for key, item in value.items():
            if key.lower() in _FORBIDDEN_CONTEXT_KEYS:
                raise ValueError(
                    f"StructuredError.safe_context must not expose forbidden key {key!r}."
                )
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError(f"StructuredError.safe_context[{key!r}] must be finite.")
        return value


# ---------------------------------------------------------------------------
# Supporting Sub-Models for MetricsReport & ArtifactManifest
# ---------------------------------------------------------------------------


class ConfusionMatrix(_StrictContractModel):
    """Binary classification confusion matrix counts for positive class = 1."""

    tn: StrictInt = Field(ge=0)
    fp: StrictInt = Field(ge=0)
    fn: StrictInt = Field(ge=0)
    tp: StrictInt = Field(ge=0)


class CalibrationSummary(_StrictContractModel):
    """Aggregate probability calibration diagnostics (no patient-level records)."""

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
    def _check_finite(cls, value: float | None, info: Any) -> float | None:
        if value is not None:
            return _validate_finite_float(value, info.field_name)
        return value


class FoldSummaryMetrics(_StrictContractModel):
    """Cross-fold dispersion summary (mean/std across folds; distinct from MetricsReport).

    Never applies pooled confusion-matrix invariants because fold means are
    averages over per-fold ratios rather than counts from a single confusion matrix.
    """

    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION
    fold_count: StrictInt = Field(ge=2, le=20)
    auroc_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    auroc_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    average_precision_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    average_precision_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    brier_score_mean: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    brier_score_std: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "evaluation_protocol_version", SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
        )


class TransformedFeatureMetadata(_StrictContractModel):
    """Metadata describing training-fitted transformations applied to 37 predictors."""

    input_feature_count: Literal[37] = 37
    output_feature_count: StrictInt = Field(ge=1)
    dropped_constant_features: list[StrictStr] = Field(default_factory=list)
    missing_indicator_features: list[StrictStr] = Field(default_factory=list)
    categorical_encoding: StrictStr = Field(min_length=1, max_length=128)
    scaler_policy: StrictStr = Field(min_length=1, max_length=128)
    pipeline_steps: list[StrictStr] = Field(min_length=1)

    @field_validator("dropped_constant_features", "missing_indicator_features")
    @classmethod
    def _must_be_authorized_predictors(cls, value: list[str]) -> list[str]:
        authorized = set(AUTHORIZED_V2_PREDICTORS)
        invalid = [name for name in value if name not in authorized]
        if invalid:
            raise ValueError(f"Unexpected predictor names in transformed metadata: {invalid}.")
        if len(set(value)) != len(value):
            raise ValueError("Duplicate feature names in transformed metadata.")
        return value


# ---------------------------------------------------------------------------
# Contract A — ExperimentRequest
# ---------------------------------------------------------------------------


class ExperimentRequest(_StrictContractModel):
    """Validated candidate experiment request issued by Member 2 (Agent)."""

    schema_version: StrictStr = DEFAULT_CONTRACT_SCHEMA_VERSION
    run_id: StrictStr
    experiment_id: StrictStr
    model_type: ModelType
    hyperparameters: dict[StrictStr, ScalarParam] = Field(default_factory=dict)
    dataset_version: Literal["V2"] = DATASET_VERSION_V2
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION_V2
    dataset_fingerprint: StrictStr
    random_seed: StrictInt = Field(default=42, ge=0, le=2_147_483_647)
    cv_folds: StrictInt = Field(default=5, ge=2, le=20)
    preprocessing_profile: PreprocessingProfile = PreprocessingProfile.LINEAR_SCALED_MEDIAN_OHE
    calibration_method: CalibrationMethod = CalibrationMethod.NONE
    decision_threshold: StrictFloat = Field(default=0.5, gt=0.0, lt=1.0)
    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return _validate_schema_version(value)

    @field_validator("run_id", "experiment_id")
    @classmethod
    def _check_ids(cls, value: str, info: Any) -> str:
        return _validate_safe_identifier(value, info.field_name)

    @field_validator("dataset_fingerprint")
    @classmethod
    def _check_fingerprint(cls, value: str) -> str:
        return _validate_sha256(value, "dataset_fingerprint")

    @field_validator("decision_threshold")
    @classmethod
    def _check_threshold(cls, value: float) -> float:
        return _validate_finite_float(value, "decision_threshold")

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "evaluation_protocol_version", SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
        )

    @model_validator(mode="after")
    def _validate_model_and_hyperparameters(self) -> ExperimentRequest:
        _validate_hyperparameters_for_model(self.model_type, self.hyperparameters)
        return self


# ---------------------------------------------------------------------------
# Contract B — MetricsReport
# ---------------------------------------------------------------------------


_NULLABLE_METRIC_BOUNDS: dict[str, tuple[float, float]] = {
    "auroc": (0.0, 1.0),
    "average_precision": (0.0, 1.0),
    "accuracy": (0.0, 1.0),
    "precision": (0.0, 1.0),
    "recall": (0.0, 1.0),
    "f1": (0.0, 1.0),
    "specificity": (0.0, 1.0),
    "brier_score": (0.0, 1.0),
}


class MetricsReport(_StrictContractModel):
    """Sample-level metrics calculated under an explicitly scoped evaluation protocol."""

    evaluation_scope: EvaluationScope
    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION
    fold_index: StrictInt | None = Field(default=None, ge=0)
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
    brier_score: StrictFloat | None = None
    confusion_matrix: ConfusionMatrix
    calibration_summary: CalibrationSummary | None = None
    undefined_metric_reasons: dict[StrictStr, StrictStr] = Field(default_factory=dict)

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "evaluation_protocol_version", SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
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
        if value is None:
            return None
        val = _validate_finite_float(value, info.field_name)
        if info.field_name in _NULLABLE_METRIC_BOUNDS:
            low, high = _NULLABLE_METRIC_BOUNDS[info.field_name]
            if not (low <= val <= high):
                raise ValueError(
                    f"{info.field_name} must be within [{low}, {high}], got {val}."
                )
        return val

    @model_validator(mode="after")
    def _validate_consistency(self) -> MetricsReport:
        if self.positive_count + self.negative_count != self.sample_count:
            raise ValueError("positive_count + negative_count must equal sample_count.")

        cm = self.confusion_matrix
        cm_total = cm.tn + cm.fp + cm.fn + cm.tp
        if cm_total != self.sample_count:
            raise ValueError(
                f"confusion_matrix total ({cm_total}) must equal sample_count ({self.sample_count})."
            )
        if cm.tp + cm.fn != self.positive_count:
            raise ValueError(
                f"confusion_matrix (tp + fn = {cm.tp + cm.fn}) must equal positive_count ({self.positive_count})."
            )
        if cm.tn + cm.fp != self.negative_count:
            raise ValueError(
                f"confusion_matrix (tn + fp = {cm.tn + cm.fp}) must equal negative_count ({self.negative_count})."
            )

        if self.evaluation_scope == EvaluationScope.DEVELOPMENT_CV_FOLD:
            if self.fold_index is None:
                raise ValueError(
                    "fold_index is required when evaluation_scope is development_cv_fold."
                )
        elif self.fold_index is not None:
            raise ValueError(
                "fold_index must be None unless evaluation_scope is development_cv_fold."
            )

        # Confusion-matrix-derived metric consistency and zero-denominator enforcement
        expected_derived: dict[str, float | None] = {
            "accuracy": (cm.tp + cm.tn) / cm_total,
            "precision": cm.tp / (cm.tp + cm.fp) if (cm.tp + cm.fp) > 0 else None,
            "recall": cm.tp / (cm.tp + cm.fn) if (cm.tp + cm.fn) > 0 else None,
            "specificity": cm.tn / (cm.tn + cm.fp) if (cm.tn + cm.fp) > 0 else None,
            "f1": (2 * cm.tp) / (2 * cm.tp + cm.fp + cm.fn)
            if (2 * cm.tp + cm.fp + cm.fn) > 0
            else None,
        }
        for name, expected_val in expected_derived.items():
            actual_val = getattr(self, name)
            if expected_val is None:
                if actual_val is not None:
                    raise ValueError(
                        f"{name} is mathematically undefined (zero denominator) and must be None, "
                        f"got {actual_val}."
                    )
            else:
                if actual_val is None:
                    raise ValueError(
                        f"{name} is mathematically defined ({expected_val:.6f}) and cannot be None."
                    )
                if abs(actual_val - expected_val) > METRIC_CONSISTENCY_TOLERANCE:
                    raise ValueError(
                        f"{name}={actual_val} is inconsistent with confusion matrix "
                        f"(expected {expected_val:.6f} +/- {METRIC_CONSISTENCY_TOLERANCE})."
                    )

        # Single-class checks for probability ranking metrics (without deriving values from CM)
        if (self.positive_count == 0 or self.negative_count == 0) and self.auroc is not None:
            raise ValueError(
                "auroc is undefined on single-class slices (positive_count == 0 or negative_count == 0) "
                "and must be None."
            )
        if self.positive_count == 0 and self.average_precision is not None:
            raise ValueError(
                "average_precision is undefined when positive_count == 0 and must be None."
            )

        # Undefined-metric reason consistency
        for metric_name in _NULLABLE_METRIC_BOUNDS:
            metric_val = getattr(self, metric_name)
            has_reason = metric_name in self.undefined_metric_reasons
            if metric_val is None:
                reason = self.undefined_metric_reasons.get(metric_name, "").strip()
                if not reason:
                    raise ValueError(
                        f"Undefined metric {metric_name!r} (None) must have a non-empty entry "
                        "in undefined_metric_reasons."
                    )
            elif has_reason:
                raise ValueError(
                    f"Defined metric {metric_name!r} must not appear in undefined_metric_reasons."
                )

        unknown_reasons = set(self.undefined_metric_reasons) - set(_NULLABLE_METRIC_BOUNDS)
        if unknown_reasons:
            raise ValueError(
                f"Unknown metric keys in undefined_metric_reasons: {sorted(unknown_reasons)}."
            )

        return self


# ---------------------------------------------------------------------------
# Contract C — ArtifactManifest & ArtifactProvenance
# ---------------------------------------------------------------------------


class ArtifactProvenance(_StrictContractModel):
    """Schema for artifacts/<run_id>/<experiment_id>/provenance.json."""

    schema_version: StrictStr = DEFAULT_CONTRACT_SCHEMA_VERSION
    run_id: StrictStr
    experiment_id: StrictStr
    artifact_id: StrictStr
    dataset_fingerprint: StrictStr
    fold_fingerprint: StrictStr
    cv_folds: StrictInt = Field(ge=2, le=20)
    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = DEFAULT_TRAINING_PROTOCOL_VERSION
    preprocessing_profile: PreprocessingProfile
    calibration_method: CalibrationMethod
    decision_threshold: StrictFloat = Field(gt=0.0, lt=1.0)
    random_seed: StrictInt = Field(ge=0, le=2_147_483_647)
    git_commit: StrictStr
    dependency_versions: dict[StrictStr, StrictStr] = Field(min_length=1)
    created_at_utc: datetime

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return _validate_schema_version(value)

    @field_validator("run_id", "experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str, info: Any) -> str:
        return _validate_safe_identifier(value, info.field_name)

    @field_validator("dataset_fingerprint", "fold_fingerprint")
    @classmethod
    def _check_hashes(cls, value: str, info: Any) -> str:
        return _validate_sha256(value, info.field_name)

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "evaluation_protocol_version", SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
        )

    @field_validator("training_protocol_version")
    @classmethod
    def _check_train_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "training_protocol_version", SUPPORTED_TRAINING_PROTOCOL_VERSIONS
        )

    @field_validator("decision_threshold")
    @classmethod
    def _check_threshold(cls, value: float) -> float:
        return _validate_finite_float(value, "decision_threshold")

    @field_validator("git_commit")
    @classmethod
    def _check_git_commit(cls, value: str) -> str:
        return _validate_git_commit(value)

    @field_validator("dependency_versions")
    @classmethod
    def _check_dependencies(cls, value: dict[str, str]) -> dict[str, str]:
        required_keys = {"python", "scikit_learn"}
        missing = required_keys - set(value)
        if missing:
            raise ValueError(
                f"dependency_versions missing mandatory provenance keys: {sorted(missing)}."
            )
        for pkg, ver in value.items():
            if not ver.strip():
                raise ValueError(f"dependency_versions[{pkg!r}] must be non-empty.")
        return value

    @field_validator("created_at_utc")
    @classmethod
    def _check_utc_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise ValueError("created_at_utc must be timezone-aware UTC (+00:00).")
        return value


class ArtifactManifest(_StrictContractModel):
    """Identity, integrity, and provenance manifest for a candidate pipeline artifact.

    Phase 2.1 proposal addition: includes `run_id`, `evaluation_protocol_version`,
    `provenance_uri`, and `provenance_sha256` to bind artifacts strictly to their
    run and integrity-verified provenance document.
    """

    schema_version: StrictStr = DEFAULT_CONTRACT_SCHEMA_VERSION
    artifact_id: StrictStr
    run_id: StrictStr
    experiment_id: StrictStr
    artifact_uri: StrictStr
    serialization_format: Literal["joblib"] = "joblib"
    sha256: StrictStr
    artifact_size_bytes: StrictInt = Field(gt=0)
    provenance_uri: StrictStr
    provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION_V2
    authorized_feature_names: list[StrictStr] = Field(min_length=37, max_length=37)
    transformed_feature_metadata: TransformedFeatureMetadata
    model_type: ModelType
    hyperparameters: dict[StrictStr, ScalarParam] = Field(default_factory=dict)
    random_seed: StrictInt = Field(ge=0, le=2_147_483_647)
    training_protocol_version: StrictStr = DEFAULT_TRAINING_PROTOCOL_VERSION
    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION
    git_commit: StrictStr
    dependency_versions: dict[StrictStr, StrictStr] = Field(min_length=1)
    created_at_utc: datetime

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return _validate_schema_version(value)

    @field_validator("artifact_id", "run_id", "experiment_id")
    @classmethod
    def _check_ids(cls, value: str, info: Any) -> str:
        return _validate_safe_identifier(value, info.field_name)

    @field_validator("sha256", "provenance_sha256", "dataset_fingerprint")
    @classmethod
    def _check_hashes(cls, value: str, info: Any) -> str:
        return _validate_sha256(value, info.field_name)

    @field_validator("training_protocol_version")
    @classmethod
    def _check_train_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "training_protocol_version", SUPPORTED_TRAINING_PROTOCOL_VERSIONS
        )

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        return _validate_protocol_version(
            value, "evaluation_protocol_version", SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
        )

    @field_validator("git_commit")
    @classmethod
    def _check_git_commit(cls, value: str) -> str:
        return _validate_git_commit(value)

    @field_validator("authorized_feature_names")
    @classmethod
    def _check_authorized_features(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("authorized_feature_names must not contain duplicates.")
        if tuple(value) != AUTHORIZED_V2_PREDICTORS:
            raise ValueError(
                "authorized_feature_names must match the exact ordered 37 V2 authorized predictors."
            )
        if set(value) & (METADATA_COLUMNS | PROHIBITED_TARGET_AND_FUTURE_COLUMNS):
            raise ValueError("Prohibited metadata or target column found in authorized_feature_names.")
        return value

    @field_validator("dependency_versions")
    @classmethod
    def _check_dependencies(cls, value: dict[str, str]) -> dict[str, str]:
        required_keys = {"python", "scikit_learn"}
        missing = required_keys - set(value)
        if missing:
            raise ValueError(
                f"dependency_versions missing mandatory provenance keys: {sorted(missing)}."
            )
        for pkg, ver in value.items():
            if not ver.strip():
                raise ValueError(f"dependency_versions[{pkg!r}] must be non-empty.")
        return value

    @field_validator("created_at_utc")
    @classmethod
    def _check_utc_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise ValueError("created_at_utc must be timezone-aware UTC (+00:00).")
        return value

    @model_validator(mode="after")
    def _check_manifest_consistency(self) -> ArtifactManifest:
        _validate_canonical_local_artifact_uri(
            self.artifact_uri, self.run_id, self.experiment_id, "pipeline.joblib", "artifact_uri"
        )
        _validate_canonical_local_artifact_uri(
            self.provenance_uri,
            self.run_id,
            self.experiment_id,
            "provenance.json",
            "provenance_uri",
        )
        _validate_hyperparameters_for_model(self.model_type, self.hyperparameters)
        return self


# ---------------------------------------------------------------------------
# Contract D — CandidateResult
# ---------------------------------------------------------------------------


class CandidateResult(_StrictContractModel):
    """ML pipeline response to an ExperimentRequest (Member 1 -> Member 2 & Member 3)."""

    schema_version: StrictStr = DEFAULT_CONTRACT_SCHEMA_VERSION
    run_id: StrictStr
    experiment_id: StrictStr
    status: CandidateExecutionStatus
    model_type: ModelType
    hyperparameters: dict[StrictStr, ScalarParam] = Field(default_factory=dict)
    development_cv_metrics: MetricsReport | None = None
    validation_metrics: MetricsReport | None = None
    artifact_manifest: ArtifactManifest | None = None
    mlflow_run_id: StrictStr | None = None
    duration_seconds: StrictFloat = Field(ge=0.0)
    warnings: list[StrictStr] = Field(default_factory=list)
    error_details: StructuredError | None = None

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return _validate_schema_version(value)

    @field_validator("run_id", "experiment_id")
    @classmethod
    def _check_ids(cls, value: str, info: Any) -> str:
        return _validate_safe_identifier(value, info.field_name)

    @field_validator("mlflow_run_id")
    @classmethod
    def _check_mlflow_run_id(cls, value: str | None) -> str | None:
        if value is not None:
            return _validate_mlflow_run_id(value)
        return None

    @field_validator("duration_seconds")
    @classmethod
    def _check_duration(cls, value: float) -> float:
        return _validate_finite_float(value, "duration_seconds")

    @model_validator(mode="after")
    def _validate_status_invariants(self) -> CandidateResult:
        _validate_hyperparameters_for_model(self.model_type, self.hyperparameters)

        if self.status == CandidateExecutionStatus.SUCCESS:
            if self.error_details is not None:
                raise ValueError("Successful CandidateResult must not include error_details.")
            if self.development_cv_metrics is None:
                raise ValueError("Successful CandidateResult requires development_cv_metrics.")
            if (
                self.development_cv_metrics.evaluation_scope
                != EvaluationScope.DEVELOPMENT_CV_OOF
            ):
                raise ValueError(
                    "development_cv_metrics must have evaluation_scope='development_cv_oof'."
                )
            if self.validation_metrics is not None and (
                self.validation_metrics.evaluation_scope
                != EvaluationScope.OFFICIAL_VALIDATION_HOLDOUT
            ):
                raise ValueError(
                    "validation_metrics must have evaluation_scope='official_validation_holdout'."
                )
            if self.artifact_manifest is None:
                raise ValueError("Successful CandidateResult requires artifact_manifest.")
            if self.mlflow_run_id is None:
                raise ValueError("Successful CandidateResult requires mlflow_run_id.")
            if self.artifact_manifest.run_id != self.run_id:
                raise ValueError(
                    "artifact_manifest.run_id does not match CandidateResult.run_id."
                )
            if self.artifact_manifest.experiment_id != self.experiment_id:
                raise ValueError(
                    "artifact_manifest.experiment_id does not match CandidateResult.experiment_id."
                )
            if self.artifact_manifest.model_type != self.model_type:
                raise ValueError(
                    "artifact_manifest.model_type does not match CandidateResult.model_type."
                )
            if self.artifact_manifest.hyperparameters != self.hyperparameters:
                raise ValueError(
                    "artifact_manifest.hyperparameters must match CandidateResult.hyperparameters."
                )
            if (
                self.development_cv_metrics.evaluation_protocol_version
                != self.artifact_manifest.evaluation_protocol_version
            ):
                raise ValueError(
                    "development_cv_metrics.evaluation_protocol_version does not match "
                    "artifact_manifest.evaluation_protocol_version."
                )
            if (
                self.validation_metrics is not None
                and self.validation_metrics.evaluation_protocol_version
                != self.development_cv_metrics.evaluation_protocol_version
            ):
                raise ValueError(
                    "validation_metrics.evaluation_protocol_version does not match "
                    "development_cv_metrics.evaluation_protocol_version."
                )

        else:  # CandidateExecutionStatus.FAILED
            if self.error_details is None:
                raise ValueError("Failed CandidateResult requires structured error_details.")
            if (
                self.development_cv_metrics is not None
                or self.validation_metrics is not None
                or self.artifact_manifest is not None
            ):
                raise ValueError(
                    "Failed CandidateResult must not emit fabricated metrics or artifact_manifest."
                )

        return self


# ---------------------------------------------------------------------------
# Contract E — JudgeFeedback
# ---------------------------------------------------------------------------


class JudgeFeedback(_StrictContractModel):
    """Proposed Judge integration contract (subject to Member 3 approval)."""

    schema_version: StrictStr = DEFAULT_CONTRACT_SCHEMA_VERSION
    run_id: StrictStr
    experiment_id: StrictStr
    artifact_id: StrictStr | None = None
    verdict: JudgeVerdict
    eligible_for_champion_selection: StrictBool
    failed_gates: list[StrictStr] = Field(default_factory=list)
    warnings: list[StrictStr] = Field(default_factory=list)
    independently_verified_metrics: MetricsReport | None = None
    feedback_codes: list[StrictStr] = Field(default_factory=list)
    feedback_message: StrictStr = Field(min_length=1, max_length=2000)

    @field_validator("schema_version")
    @classmethod
    def _check_schema_version(cls, value: str) -> str:
        return _validate_schema_version(value)

    @field_validator("run_id", "experiment_id")
    @classmethod
    def _check_ids(cls, value: str, info: Any) -> str:
        return _validate_safe_identifier(value, info.field_name)

    @field_validator("artifact_id")
    @classmethod
    def _check_artifact_id(cls, value: str | None) -> str | None:
        if value is not None:
            return _validate_safe_identifier(value, "artifact_id")
        return None

    @field_validator("feedback_message")
    @classmethod
    def _check_feedback_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("feedback_message must not be blank.")
        return value

    @model_validator(mode="after")
    def _validate_verdict_rules(self) -> JudgeFeedback:
        if self.verdict in {JudgeVerdict.FAIL, JudgeVerdict.INCONCLUSIVE}:
            if self.eligible_for_champion_selection:
                raise ValueError(
                    f"Candidates with Judge verdict {self.verdict.value!r} cannot be "
                    "marked eligible_for_champion_selection=True."
                )
        if self.verdict == JudgeVerdict.PASS:
            if self.artifact_id is None:
                raise ValueError("PASS JudgeFeedback requires artifact_id.")
            if self.failed_gates:
                raise ValueError("PASS JudgeFeedback must have empty failed_gates.")
            if self.independently_verified_metrics is None:
                raise ValueError("PASS JudgeFeedback requires independently_verified_metrics.")
        if self.verdict == JudgeVerdict.FAIL and not (self.failed_gates or self.feedback_codes):
            raise ValueError("FAIL JudgeFeedback must list at least one failed_gate or feedback_code.")
        if self.independently_verified_metrics is not None and (
            self.independently_verified_metrics.evaluation_scope
            == EvaluationScope.RESTRICTED_FINAL_EVALUATION
        ):
            raise ValueError(
                "Restricted final evaluation metrics must never be exposed through "
                "agent-loop JudgeFeedback."
            )
        return self


# ---------------------------------------------------------------------------
# Cross-Contract Consistency & Binding Validators (Phase 2.1 Hardening)
# ---------------------------------------------------------------------------


class TrainingRuntimeContext(_StrictContractModel):
    """Trusted runtime dependency-injection context supplied by the caller/host."""

    data_dir: StrictStr = "data"
    artifacts_root: StrictStr = "artifacts"
    mlflow_tracking_uri: StrictStr = "file:./mlruns"
    mlflow_experiment_name: StrictStr = "ckd_agent_loop_v2_dev"
    allow_validation_holdout_scoring: StrictBool = False
    max_allowed_n_jobs: StrictInt = Field(
        default=DEFAULT_MAX_REQUEST_N_JOBS, ge=1, le=ABSOLUTE_MAX_N_JOBS_CAP
    )
    supported_evaluation_protocol_versions: tuple[StrictStr, ...] = (
        SUPPORTED_EVALUATION_PROTOCOL_VERSIONS
    )
    supported_training_protocol_versions: tuple[StrictStr, ...] = (
        SUPPORTED_TRAINING_PROTOCOL_VERSIONS
    )
    training_protocol_version: StrictStr = DEFAULT_TRAINING_PROTOCOL_VERSION
    evaluation_protocol_version: StrictStr = DEFAULT_EVALUATION_PROTOCOL_VERSION

    @model_validator(mode="after")
    def _validate_runtime_protocols(self) -> TrainingRuntimeContext:
        if not self.supported_evaluation_protocol_versions:
            raise ValueError("supported_evaluation_protocol_versions must not be empty.")
        if not self.supported_training_protocol_versions:
            raise ValueError("supported_training_protocol_versions must not be empty.")
        _validate_protocol_version(
            self.evaluation_protocol_version,
            "evaluation_protocol_version",
            self.supported_evaluation_protocol_versions,
        )
        _validate_protocol_version(
            self.training_protocol_version,
            "training_protocol_version",
            self.supported_training_protocol_versions,
        )
        return self


def validate_request_result_binding(
    request: ExperimentRequest,
    result: CandidateResult,
    provenance: ArtifactProvenance | None = None,
    runtime_context: TrainingRuntimeContext | None = None,
) -> None:
    """Verify end-to-end binding between an ExperimentRequest and its CandidateResult.

    Distinguishes requested hyperparameters from resolved estimator defaults:
    - Exact equality required: schema_version, run_id, experiment_id, model_type,
      dataset_fingerprint, random_seed, evaluation_protocol_version, decision_threshold,
      calibration_method, preprocessing_profile, and canonical artifact_uri.
    - Subset + manifest match for hyperparameters: every key/value specified in
      `request.hyperparameters` must appear unchanged in `result.hyperparameters`
      (while `result.hyperparameters` may include resolved estimator defaults) and
      `result.hyperparameters` must equal `artifact_manifest.hyperparameters`.
    """
    if result.schema_version != request.schema_version:
        raise ValueError("CandidateResult.schema_version does not match ExperimentRequest.")
    if result.run_id != request.run_id:
        raise ValueError("CandidateResult.run_id does not match ExperimentRequest.run_id.")
    if result.experiment_id != request.experiment_id:
        raise ValueError(
            "CandidateResult.experiment_id does not match ExperimentRequest.experiment_id."
        )
    if result.model_type != request.model_type:
        raise ValueError("CandidateResult.model_type does not match ExperimentRequest.model_type.")

    for key, req_val in request.hyperparameters.items():
        if key not in result.hyperparameters or result.hyperparameters[key] != req_val:
            raise ValueError(
                f"Requested hyperparameter {key!r}={req_val!r} was altered or dropped in CandidateResult."
            )

    if runtime_context is not None:
        if (
            request.evaluation_protocol_version
            not in runtime_context.supported_evaluation_protocol_versions
        ):
            raise ValueError(
                "ExperimentRequest.evaluation_protocol_version is not registered in TrainingRuntimeContext."
            )
        if "n_jobs" in request.hyperparameters:
            n_jobs_val = int(request.hyperparameters["n_jobs"])  # validated strict int
            if n_jobs_val > runtime_context.max_allowed_n_jobs:
                raise ValueError(
                    f"Requested n_jobs={n_jobs_val} exceeds runtime max_allowed_n_jobs="
                    f"{runtime_context.max_allowed_n_jobs}."
                )
        if (
            result.validation_metrics is not None
            and not runtime_context.allow_validation_holdout_scoring
        ):
            raise ValueError(
                "CandidateResult contains validation_metrics while runtime_context forbids holdout scoring."
            )

    if result.status == CandidateExecutionStatus.FAILED:
        return

    assert result.artifact_manifest is not None
    assert result.development_cv_metrics is not None
    manifest = result.artifact_manifest
    dev_metrics = result.development_cv_metrics

    if manifest.dataset_fingerprint != request.dataset_fingerprint:
        raise ValueError(
            "ArtifactManifest.dataset_fingerprint does not match ExperimentRequest.dataset_fingerprint."
        )
    if manifest.random_seed != request.random_seed:
        raise ValueError("ArtifactManifest.random_seed does not match ExperimentRequest.random_seed.")
    if manifest.evaluation_protocol_version != request.evaluation_protocol_version:
        raise ValueError(
            "ArtifactManifest.evaluation_protocol_version does not match ExperimentRequest."
        )
    if dev_metrics.evaluation_protocol_version != request.evaluation_protocol_version:
        raise ValueError(
            "development_cv_metrics.evaluation_protocol_version does not match ExperimentRequest."
        )
    if dev_metrics.decision_threshold != request.decision_threshold:
        raise ValueError(
            "development_cv_metrics.decision_threshold does not match ExperimentRequest.decision_threshold."
        )
    if (
        dev_metrics.calibration_summary is not None
        and dev_metrics.calibration_summary.method != request.calibration_method
    ):
        raise ValueError(
            "development_cv_metrics.calibration_summary.method does not match ExperimentRequest.calibration_method."
        )
    if result.validation_metrics is not None:
        if result.validation_metrics.evaluation_protocol_version != request.evaluation_protocol_version:
            raise ValueError(
                "validation_metrics.evaluation_protocol_version does not match ExperimentRequest."
            )
        if result.validation_metrics.decision_threshold != request.decision_threshold:
            raise ValueError(
                "validation_metrics.decision_threshold does not match ExperimentRequest.decision_threshold."
            )

    expected_uri = f"artifacts/{request.run_id}/{request.experiment_id}/pipeline.joblib"
    if manifest.artifact_uri != expected_uri:
        raise ValueError(f"ArtifactManifest.artifact_uri must equal {expected_uri!r}.")

    if provenance is not None:
        if provenance.run_id != request.run_id or provenance.experiment_id != request.experiment_id:
            raise ValueError("ArtifactProvenance run_id/experiment_id mismatch against request.")
        if provenance.artifact_id != manifest.artifact_id:
            raise ValueError("ArtifactProvenance.artifact_id does not match ArtifactManifest.artifact_id.")
        if provenance.dataset_fingerprint != request.dataset_fingerprint:
            raise ValueError("ArtifactProvenance.dataset_fingerprint mismatch against request.")
        if provenance.cv_folds != request.cv_folds:
            raise ValueError("ArtifactProvenance.cv_folds mismatch against request.")
        if provenance.evaluation_protocol_version != request.evaluation_protocol_version:
            raise ValueError(
                "ArtifactProvenance.evaluation_protocol_version mismatch against request."
            )
        if provenance.training_protocol_version != manifest.training_protocol_version:
            raise ValueError(
                "ArtifactProvenance.training_protocol_version mismatch against ArtifactManifest."
            )
        if provenance.preprocessing_profile != request.preprocessing_profile:
            raise ValueError(
                "ArtifactProvenance.preprocessing_profile mismatch against request."
            )
        if provenance.calibration_method != request.calibration_method:
            raise ValueError("ArtifactProvenance.calibration_method mismatch against request.")
        if provenance.decision_threshold != request.decision_threshold:
            raise ValueError("ArtifactProvenance.decision_threshold mismatch against request.")
        if provenance.random_seed != request.random_seed:
            raise ValueError("ArtifactProvenance.random_seed mismatch against request.")


def validate_candidate_judge_binding(
    candidate: CandidateResult,
    feedback: JudgeFeedback,
) -> None:
    """Verify integration binding between a CandidateResult and JudgeFeedback.

    Does NOT implement Judge acceptance gates; enforces structural identity
    and champion-pool safety invariants only.
    """
    if feedback.schema_version != candidate.schema_version:
        raise ValueError("JudgeFeedback.schema_version does not match CandidateResult.")
    if feedback.run_id != candidate.run_id:
        raise ValueError("JudgeFeedback.run_id does not match CandidateResult.run_id.")
    if feedback.experiment_id != candidate.experiment_id:
        raise ValueError(
            "JudgeFeedback.experiment_id does not match CandidateResult.experiment_id."
        )

    if candidate.status == CandidateExecutionStatus.FAILED:
        if feedback.verdict == JudgeVerdict.PASS:
            raise ValueError("A FAILED CandidateResult cannot receive JudgeVerdict.PASS.")
        if feedback.eligible_for_champion_selection:
            raise ValueError(
                "A FAILED CandidateResult cannot be eligible_for_champion_selection=True."
            )
    else:
        assert candidate.artifact_manifest is not None
        if (
            feedback.artifact_id is not None
            and feedback.artifact_id != candidate.artifact_manifest.artifact_id
        ):
            raise ValueError(
                "JudgeFeedback.artifact_id does not match CandidateResult.artifact_manifest.artifact_id."
            )

    if candidate.model_type == ModelType.DUMMY_PRIOR and feedback.eligible_for_champion_selection:
        raise ValueError(
            "dummy_prior is a reference baseline and can never be marked "
            "eligible_for_champion_selection=True."
        )


# ---------------------------------------------------------------------------
# Reusable Training Interface (Phase 2 Behavioral Contract Stub)
# ---------------------------------------------------------------------------


def train_candidate(
    request: ExperimentRequest,
    runtime_context: TrainingRuntimeContext | None = None,
) -> CandidateResult:
    """Proposed public training interface for Member 1 (Phase 2 behavioral stub).

    In Phase 8 (Reusable Candidate Trainer), this entry point will orchestrate
    Phases 4–7 (data validation, grouped CV + fold-isolated preprocessing, model
    construction, evaluation, atomic artifact writing, and MLflow logging) and
    return a ``CandidateResult``.

    Raises:
        NotImplementedError: Always raised in Phase 2 / 2.1 because Phases 3–8
            implementations are not permitted in this phase.
    """
    _ = (request, runtime_context)
    raise NotImplementedError(
        "train_candidate() is a Phase 2 behavioral contract stub only; "
        "execution is deferred to Phase 8."
    )
