"""Typed Pydantic V2 schemas for Member 1 Phase 3 development configuration.

IMPORTANT:
- These schemas govern Member 1 local development configuration ONLY.
- They are NOT authoritative shared inter-member execution contracts.
- They do NOT grant runtime authorization to train, access validation/restricted
  datasets, publish artifacts, or connect to MLflow servers.
"""

from __future__ import annotations

import math
import re
import string
from enum import Enum
from types import MappingProxyType
from typing import Annotated, Any, Literal, Mapping, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from ml.config.errors import ConfigErrorCode, ConfigurationError
from ml.config.path_policy import (
    AUTHORIZED_ARTIFACT_ROOT_NAMESPACE,
    PROTECTED_PROJECT_NAMESPACES,
    _check_raw_relative_path_syntax,
)

# ---------------------------------------------------------------------------
# Verified V2 Constants & Provisional Phase 3 Tokens
# ---------------------------------------------------------------------------

EXPECTED_CONFIG_SCHEMA_VERSION = "3.0.0-dev"
EXPECTED_DATASET_VERSION = "V2"
EXPECTED_FEATURE_SCHEMA_VERSION = "2.0"
EXPECTED_FEATURE_BUNDLE = "full_v2"
EXPECTED_PREPROCESSING_PROFILE = "default_v2"
EXPECTED_EVALUATION_PROTOCOL_VERSION = "v2-sgkf5-dev-1.0"
EXPECTED_TRAINING_PIPELINE_PROTOCOL_VERSION = "v2-train-pipeline-1.0"
EXPECTED_MLFLOW_EXPERIMENT_NAME = "CKD_AGENT_LOOP_V2"

EXPECTED_RAW_TRAIN_SHA256 = (
    "f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b"
)

VERIFIED_V2_ELIGIBLE_PREDICTORS: tuple[str, ...] = (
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

VERIFIED_V2_CATEGORICAL_PREDICTORS: tuple[str, ...] = ("sex",)
VERIFIED_V2_NUMERIC_PREDICTORS: tuple[str, ...] = tuple(
    col for col in VERIFIED_V2_ELIGIBLE_PREDICTORS if col not in VERIFIED_V2_CATEGORICAL_PREDICTORS
)
VERIFIED_V2_BINARY_INDICATORS: tuple[str, ...] = (
    "diabetes_history",
    "hypertension_history",
    "kidney_marker_abnormal",
)

METADATA_EXCLUSIONS: tuple[str, ...] = (
    "landmark_id",
    "patient_id",
    "prediction_month",
    "split",
)
TARGET_EXCLUSIONS: tuple[str, ...] = (
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "future_egfr_change_12m",
)
PRIMARY_TARGET_COLUMN = "simulated_decline_5pct_12m"

REQUIRED_METRIC_INVENTORY: tuple[str, ...] = (
    "auroc",
    "average_precision",
    "accuracy",
    "balanced_accuracy",
    "precision",
    "recall",
    "specificity",
    "f1",
    "brier_score",
    "confusion_matrix_counts",
    "fold_stability",
)

PERMITTED_MODEL_FAMILIES: tuple[str, ...] = (
    "dummy_prior",
    "logistic_regression",
    "random_forest",
    "xgboost",
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,127}$")
_CREDENTIAL_URI_RE = re.compile(r"://[^/@]+:[^/@]*@")
_SENSITIVE_URI_TOKENS: tuple[str, ...] = (
    "password=",
    "passwd=",
    "token=",
    "secret=",
    "api_key=",
    "access_key=",
)

ScalarChoice = Union[StrictBool, StrictInt, float, StrictStr, None]
FrozenMapping = Annotated[
    Mapping[str, Any],
    PlainSerializer(lambda v: dict(v), return_type=dict),
]


def _validate_strict_number(value: Any, field_name: str) -> float:
    """Accept finite int/float while strictly rejecting bool, str, NaN, and Inf."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite int or float (not bool or string).")
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{field_name} must be finite (NaN and Infinity are prohibited).")
    return fval


def _validate_non_empty_safe_token(value: str, field_name: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{field_name} must be a non-empty string without leading/trailing whitespace.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field_name} must not contain control characters.")
    if not pattern.fullmatch(value):
        raise ValueError(f"{field_name} {value!r} does not match {pattern.pattern!r}.")
    return value


def _freeze_scalar_or_nested(value: Any, field_name: str) -> Any:
    """Ensure finite numbers and recursively freeze dicts/lists inside domain configs."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_name} must be finite (NaN and Infinity are prohibited).")
    if isinstance(value, Mapping):
        return MappingProxyType(
            {str(k): _freeze_scalar_or_nested(v, f"{field_name}.{k}") for k, v in value.items()}
        )
    if isinstance(value, list):
        return tuple(_freeze_scalar_or_nested(v, field_name) for v in value)
    return value


def validate_tracking_uri_safety(uri: str, *, allow_http_in_future: bool = False) -> str:
    """Validate tracking URI syntax, rejecting credentials, traversal, and remote fallback."""
    if not isinstance(uri, str) or not uri or uri != uri.strip():
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_TRACKING_INVALID,
            "tracking_uri must be a non-empty string without leading/trailing whitespace.",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in uri):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_TRACKING_INVALID,
            "tracking_uri must not contain control characters.",
        )
    lowered = uri.lower()
    if _CREDENTIAL_URI_RE.search(uri) or "@" in uri.split("://")[-1].split("/")[0]:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_TRACKING_INVALID,
            "tracking_uri must not contain embedded credentials or userinfo.",
        )
    if any(tok in lowered for tok in _SENSITIVE_URI_TOKENS):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_TRACKING_INVALID,
            "tracking_uri must not contain credential query parameters.",
        )
    if "\\" in uri or ".." in uri:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_TRACKING_INVALID,
            "tracking_uri must not contain backslashes or parent traversal ('..').",
        )
    if not allow_http_in_future:
        if not uri.startswith("file:./") or uri == "file:./":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                "Phase 3 development tracking_uri must be a safe local relative 'file:./<dir>' URI.",
            )
        rel_part = uri[len("file:./") :]
        if ":" in rel_part or rel_part.startswith("/") or "//" in rel_part:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                "Phase 3 development tracking_uri contains prohibited path syntax.",
            )
        first_seg = rel_part.split("/", 1)[0].lower()
        if first_seg in (set(PROTECTED_PROJECT_NAMESPACES) - {"mlruns"}):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                f"Phase 3 development tracking_uri cannot target protected namespace {first_seg!r}.",
            )
    else:
        if not (uri.startswith("file:./") or uri.startswith(("http://127.0.0.1", "http://localhost", "https://"))):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                "Unsupported tracking_uri scheme.",
            )
    return uri


class _StrictConfigModel(BaseModel):
    """Base model enforcing strict types, extra-field rejection, and immutability."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class OperationScope(str, Enum):
    """Execution track scope identifiers (only DEVELOPMENT_TRAINING allowed in Phase 3)."""

    DEVELOPMENT_TRAINING = "DEVELOPMENT_TRAINING"
    OFFICIAL_VALIDATION = "OFFICIAL_VALIDATION"
    RESTRICTED_FINAL_EVALUATION = "RESTRICTED_FINAL_EVALUATION"
    PRODUCTION = "PRODUCTION"


class ModelFamily(str, Enum):
    """Permitted Phase 3 candidate model families."""

    DUMMY_PRIOR = "dummy_prior"
    LOGISTIC_REGRESSION = "logistic_regression"
    RANDOM_FOREST = "random_forest"
    XGBOOST = "xgboost"


class ConfigIdentityConfig(_StrictConfigModel):
    config_id: StrictStr
    config_version: StrictStr
    component: Literal["member1_ml_pipeline"]
    phase: Literal["phase3_development_configuration"]
    approval_status: Literal["PROVISIONAL_DEVELOPMENT_ONLY"]

    @field_validator("config_id")
    @classmethod
    def _check_config_id(cls, v: str) -> str:
        return _validate_non_empty_safe_token(v, "config_identity.config_id", _SAFE_NAME_RE)

    @field_validator("config_version")
    @classmethod
    def _check_config_version(cls, v: str) -> str:
        token = _validate_non_empty_safe_token(v, "config_identity.config_version", _VERSION_TOKEN_RE)
        if token != EXPECTED_CONFIG_SCHEMA_VERSION:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION,
                f"Unsupported config_version {token!r}; expected {EXPECTED_CONFIG_SCHEMA_VERSION!r}.",
            )
        return token


class DevelopmentExecutionPolicyConfig(_StrictConfigModel):
    operation_scope: StrictStr
    training_execution_enabled: StrictBool = False
    allow_official_validation: StrictBool = False
    allow_restricted_evaluation: StrictBool = False
    allow_production_execution: StrictBool = False
    allow_judge_approval: StrictBool = False
    allow_champion_registration: StrictBool = False
    runtime_authorization_required: StrictBool = True
    runtime_authorization_status: Literal["UNIMPLEMENTED_FUTURE_PREREQUISITE_PHASE8"] = (
        "UNIMPLEMENTED_FUTURE_PREREQUISITE_PHASE8"
    )

    @field_validator("operation_scope")
    @classmethod
    def _check_scope(cls, v: str) -> str:
        if v != OperationScope.DEVELOPMENT_TRAINING.value:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                f"Unsupported operation_scope {v!r}; only {OperationScope.DEVELOPMENT_TRAINING.value!r} is permitted.",
                safe_context={"operation_scope": v},
            )
        return v

    @model_validator(mode="after")
    def _check_flags(self) -> DevelopmentExecutionPolicyConfig:
        if self.training_execution_enabled:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                "training_execution_enabled must be False in Phase 3 configuration.",
            )
        if (
            self.allow_official_validation
            or self.allow_restricted_evaluation
            or self.allow_production_execution
            or self.allow_judge_approval
            or self.allow_champion_registration
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                "Official validation, restricted evaluation, production, judge approval, and champion registration are prohibited.",
            )
        if not self.runtime_authorization_required:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                "runtime_authorization_required must remain True.",
            )
        return self


class DatasetIdentityConfig(_StrictConfigModel):
    dataset_version: StrictStr
    dataset_package: Literal["CKD_ML_Handover_V2"]
    development_relative_path: StrictStr
    raw_training_file_sha256: StrictStr
    expected_rows: StrictInt = Field(gt=0)
    expected_patients: StrictInt = Field(gt=0)
    landmarks_per_patient: StrictInt = Field(gt=0)
    prediction_months: tuple[StrictInt, ...]
    total_columns: StrictInt = Field(gt=0)
    eligible_predictor_count: StrictInt = Field(gt=0)
    positive_target_rows: StrictInt = Field(ge=0)
    negative_target_rows: StrictInt = Field(ge=0)
    clinical_validation: StrictBool = False
    canonical_dataset_fingerprint_status: Literal["PENDING_PHASE4"] = "PENDING_PHASE4"
    split_manifest_sha256_status: Literal["PENDING_PHASE5"] = "PENDING_PHASE5"

    @field_validator("dataset_version")
    @classmethod
    def _check_dataset_version(cls, v: str) -> str:
        if v != EXPECTED_DATASET_VERSION:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION,
                f"Unsupported dataset_version {v!r}; expected {EXPECTED_DATASET_VERSION!r}.",
            )
        return v

    @field_validator("raw_training_file_sha256")
    @classmethod
    def _check_sha256(cls, v: str) -> str:
        if not _SHA256_RE.fullmatch(v):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "raw_training_file_sha256 must be a lowercase 64-character hex digest.",
            )
        if v != EXPECTED_RAW_TRAIN_SHA256:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "raw_training_file_sha256 does not match the verified Phase 2.D V2 training checksum.",
            )
        return v

    @model_validator(mode="after")
    def _check_dataset_invariants(self) -> DatasetIdentityConfig:
        if self.expected_rows != 21000 or self.expected_patients != 7000:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "V2 development dataset requires 21,000 rows and 7,000 patients.",
            )
        if self.landmarks_per_patient != 3 or self.prediction_months != (0, 6, 12):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "V2 development dataset requires 3 landmarks at prediction_months (0, 6, 12).",
            )
        if self.expected_patients * self.landmarks_per_patient != self.expected_rows:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "expected_patients * landmarks_per_patient must equal expected_rows.",
            )
        if self.positive_target_rows != 5305 or self.negative_target_rows != 15695:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "V2 development dataset requires 5,305 positive and 15,695 negative rows.",
            )
        if self.positive_target_rows + self.negative_target_rows != self.expected_rows:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "positive_target_rows + negative_target_rows must equal expected_rows.",
            )
        if self.total_columns != 42 or self.eligible_predictor_count != 37:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "V2 development dataset requires 42 total columns and 37 eligible predictors.",
            )
        if self.clinical_validation:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
                "clinical_validation must remain False for synthetic V2 dataset.",
            )
        return self


class FeatureTargetPolicyConfig(_StrictConfigModel):
    feature_schema_version: StrictStr
    feature_bundle: StrictStr
    feature_bundle_status: Literal["PROVISIONAL"] = "PROVISIONAL"
    feature_ordering_policy: Literal["DEFERRED_TO_PHASE4_SOURCE_SCHEMA"] = (
        "DEFERRED_TO_PHASE4_SOURCE_SCHEMA"
    )
    eligible_predictors: tuple[StrictStr, ...]
    categorical_predictors: tuple[StrictStr, ...]
    numeric_predictors: tuple[StrictStr, ...]
    binary_indicator_predictors: tuple[StrictStr, ...]
    primary_target: StrictStr
    positive_class: StrictInt
    negative_class: StrictInt
    metadata_exclusions: tuple[StrictStr, ...]
    target_exclusions: tuple[StrictStr, ...]

    @field_validator("feature_schema_version")
    @classmethod
    def _check_feature_schema_version(cls, v: str) -> str:
        if v != EXPECTED_FEATURE_SCHEMA_VERSION:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION,
                f"Unsupported feature_schema_version {v!r}; expected {EXPECTED_FEATURE_SCHEMA_VERSION!r}.",
            )
        return v

    @field_validator("feature_bundle")
    @classmethod
    def _check_feature_bundle(cls, v: str) -> str:
        if v != EXPECTED_FEATURE_BUNDLE:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                f"Unsupported feature_bundle {v!r}; expected provisional bundle {EXPECTED_FEATURE_BUNDLE!r}.",
            )
        return v

    @model_validator(mode="after")
    def _validate_features_and_targets(self) -> FeatureTargetPolicyConfig:
        if self.primary_target != PRIMARY_TARGET_COLUMN:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                f"primary_target must be {PRIMARY_TARGET_COLUMN!r}, got {self.primary_target!r}.",
            )
        if self.positive_class != 1 or self.negative_class != 0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "positive_class must be 1 and negative_class must be 0.",
            )
        if tuple(self.metadata_exclusions) != METADATA_EXCLUSIONS:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                f"metadata_exclusions must match exact V2 exclusions {METADATA_EXCLUSIONS}.",
            )
        if tuple(self.target_exclusions) != TARGET_EXCLUSIONS:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                f"target_exclusions must match exact V2 target exclusions {TARGET_EXCLUSIONS}.",
            )

        if len(set(self.eligible_predictors)) != len(self.eligible_predictors):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "Duplicate identifiers in eligible_predictors are prohibited.",
            )
        if "mean_hba1c_pct" in self.eligible_predictors:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "Invalid predictor 'mean_hba1c_pct' rejected; V2 source defines 'mean_hba1c'.",
            )

        excluded_all = set(self.metadata_exclusions) | set(self.target_exclusions)
        overlap = set(self.eligible_predictors) & excluded_all
        if overlap:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                f"Eligible predictors overlap with excluded metadata/target columns: {sorted(overlap)}.",
                safe_context={"overlap": sorted(overlap)},
            )

        expected_set = set(VERIFIED_V2_ELIGIBLE_PREDICTORS)
        actual_set = set(self.eligible_predictors)
        if actual_set != expected_set:
            unknown = sorted(actual_set - expected_set)
            missing = sorted(expected_set - actual_set)
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                f"eligible_predictors must match verified 37 V2 predictors (unknown={unknown}, missing={missing}).",
                safe_context={"unknown": unknown, "missing": missing},
            )

        if len(set(self.categorical_predictors)) != len(self.categorical_predictors):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "Duplicate identifiers in categorical_predictors are prohibited.",
            )
        if len(set(self.numeric_predictors)) != len(self.numeric_predictors):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "Duplicate identifiers in numeric_predictors are prohibited.",
            )
        if tuple(self.categorical_predictors) != VERIFIED_V2_CATEGORICAL_PREDICTORS:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "categorical_predictors must be ('sex',).",
            )
        if set(self.numeric_predictors) != set(VERIFIED_V2_NUMERIC_PREDICTORS):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "numeric_predictors must match the 36 verified V2 numeric predictors.",
            )
        if set(self.binary_indicator_predictors) != set(VERIFIED_V2_BINARY_INDICATORS):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "binary_indicator_predictors must match the 3 verified V2 binary indicators.",
            )
        return self


class CrossValidationConfig(_StrictConfigModel):
    evaluation_protocol_version: StrictStr
    training_pipeline_protocol_version: StrictStr
    protocol_status: Literal["PROVISIONAL"] = "PROVISIONAL"
    splitter: StrictStr
    n_splits: StrictInt
    grouping_key: StrictStr
    stratification_target: StrictStr
    random_seed: StrictInt
    shuffle: StrictBool
    shuffle_policy_status: Literal["PROVISIONAL_PENDING_PHASE5"] = "PROVISIONAL_PENDING_PHASE5"
    dataset_scope: StrictStr
    single_oof_assignment_per_row: StrictBool = True
    patient_overlap_allowed: StrictBool = False
    fold_local_preprocessing_only: StrictBool = True
    row_level_random_split_allowed: StrictBool = False
    pre_split_oversampling_allowed: StrictBool = False
    held_out_threshold_tuning_allowed: StrictBool = False

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_proto(cls, v: str) -> str:
        token = _validate_non_empty_safe_token(v, "evaluation_protocol_version", _VERSION_TOKEN_RE)
        if token != EXPECTED_EVALUATION_PROTOCOL_VERSION:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION,
                f"Unsupported evaluation_protocol_version {token!r}; expected {EXPECTED_EVALUATION_PROTOCOL_VERSION!r}.",
            )
        return token

    @field_validator("training_pipeline_protocol_version")
    @classmethod
    def _check_train_proto(cls, v: str) -> str:
        token = _validate_non_empty_safe_token(
            v, "training_pipeline_protocol_version", _VERSION_TOKEN_RE
        )
        if token != EXPECTED_TRAINING_PIPELINE_PROTOCOL_VERSION:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION,
                f"Unsupported training_pipeline_protocol_version {token!r}; expected {EXPECTED_TRAINING_PIPELINE_PROTOCOL_VERSION!r}.",
            )
        return token

    @model_validator(mode="after")
    def _check_cv_invariants(self) -> CrossValidationConfig:
        if self.splitter != "StratifiedGroupKFold":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Unsupported splitter {self.splitter!r}; only 'StratifiedGroupKFold' is permitted.",
            )
        if self.n_splits != 5:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Development protocol requires n_splits=5, got {self.n_splits}.",
            )
        if self.grouping_key != "patient_id":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"grouping_key must be 'patient_id', got {self.grouping_key!r}.",
            )
        if self.stratification_target != PRIMARY_TARGET_COLUMN:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                f"stratification_target must be {PRIMARY_TARGET_COLUMN!r}.",
            )
        if not (0 <= self.random_seed <= 2_147_483_647) or self.random_seed != 42:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "Development protocol requires random_seed=42.",
            )
        if self.dataset_scope != "DEVELOPMENT_TRAINING_ONLY":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE,
                f"CV dataset_scope must be 'DEVELOPMENT_TRAINING_ONLY', got {self.dataset_scope!r}.",
            )
        if (
            not self.single_oof_assignment_per_row
            or self.patient_overlap_allowed
            or not self.fold_local_preprocessing_only
            or self.row_level_random_split_allowed
            or self.pre_split_oversampling_allowed
            or self.held_out_threshold_tuning_allowed
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "Leakage-prevention CV invariants cannot be relaxed.",
            )
        return self


class PreprocessingConfig(_StrictConfigModel):
    profile: StrictStr
    profile_status: Literal["PROVISIONAL"] = "PROVISIONAL"
    fit_scope: StrictStr
    imputation_strategy: Literal["median"] = "median"
    missingness_indicators_policy: Literal["PENDING_PHASE5_PROFILE_SELECTION"] = (
        "PENDING_PHASE5_PROFILE_SELECTION"
    )
    numeric_scaling_for_logistic_regression: StrictBool = True
    categorical_encoding: Literal["one_hot"] = "one_hot"
    categorical_feature: Literal["sex"] = "sex"
    known_sex_categories: tuple[StrictStr, ...] = ("female", "male")
    handle_unknown_categories: Literal["ignore"] = "ignore"
    constant_feature_policy: StrictStr
    dataset_mutation_allowed: StrictBool = False
    future_derived_features_allowed: StrictBool = False
    pre_split_oversampling_allowed: StrictBool = False

    @model_validator(mode="after")
    def _check_preprocessing(self) -> PreprocessingConfig:
        if self.profile != EXPECTED_PREPROCESSING_PROFILE:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Unsupported preprocessing profile {self.profile!r}; expected {EXPECTED_PREPROCESSING_PROFILE!r}.",
            )
        if self.fit_scope != "TRAINING_FOLD_ONLY":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Preprocessing fit_scope must be 'TRAINING_FOLD_ONLY', got {self.fit_scope!r}.",
            )
        if self.constant_feature_policy != "FOLD_LOCAL_PENDING_PHASE5":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "constant_feature_policy must be 'FOLD_LOCAL_PENDING_PHASE5'; global predictor removal is prohibited.",
            )
        if self.known_sex_categories != ("female", "male"):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "known_sex_categories must be ('female', 'male').",
            )
        if (
            not self.numeric_scaling_for_logistic_regression
            or self.dataset_mutation_allowed
            or self.future_derived_features_allowed
            or self.pre_split_oversampling_allowed
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "Leakage-safe preprocessing prohibitions cannot be relaxed.",
            )
        return self


class IntRangeDomain(_StrictConfigModel):
    type: Literal["int_range"]
    min: StrictInt
    max: StrictInt
    step: StrictInt = 1
    log: StrictBool = False

    @model_validator(mode="after")
    def _check_bounds(self) -> IntRangeDomain:
        if self.min > self.max:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"int_range min ({self.min}) must not exceed max ({self.max}).",
            )
        if self.step <= 0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"int_range step ({self.step}) must be strictly positive.",
            )
        if self.log and self.min <= 0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Logarithmic int_range min ({self.min}) must be strictly positive.",
            )
        return self


class FloatRangeDomain(_StrictConfigModel):
    type: Literal["float_range"]
    min: float
    max: float
    log: StrictBool = False

    @field_validator("min", "max", mode="before")
    @classmethod
    def _check_strict_num(cls, v: Any, info: Any) -> float:
        return _validate_strict_number(v, f"float_range.{info.field_name}")

    @model_validator(mode="after")
    def _check_bounds(self) -> FloatRangeDomain:
        if self.min > self.max:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"float_range min ({self.min}) must not exceed max ({self.max}).",
            )
        if self.log and self.min <= 0.0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Logarithmic float_range min ({self.min}) must be strictly positive.",
            )
        return self


class CategoricalDomain(_StrictConfigModel):
    type: Literal["categorical"]
    choices: tuple[ScalarChoice, ...]

    @field_validator("choices", mode="before")
    @classmethod
    def _validate_choices(cls, v: Any) -> tuple[Any, ...]:
        if not isinstance(v, (list, tuple)) or len(v) == 0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "categorical domain choices must be a non-empty list.",
            )
        seen: set[tuple[type, Any]] = set()
        cleaned: list[Any] = []
        for item in v:
            if isinstance(item, float):
                item = _validate_strict_number(item, "categorical.choice")
            key = (type(item), item)
            if key in seen:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"Duplicate categorical choice {item!r} is prohibited.",
                )
            seen.add(key)
            cleaned.append(item)
        return tuple(cleaned)


DomainSpec = Union[IntRangeDomain, FloatRangeDomain, CategoricalDomain]


class ModelFamilyDomainConfig(_StrictConfigModel):
    model_family: ModelFamily
    is_mandatory_baseline: StrictBool
    eligible_as_champion: StrictBool
    active_domain: FrozenMapping
    fixed_parameters: FrozenMapping
    runtime_resolved_parameters: tuple[StrictStr, ...] = ()

    @field_validator("model_family", mode="before")
    @classmethod
    def _check_family(cls, v: Any) -> ModelFamily:
        if not isinstance(v, str) or v not in PERMITTED_MODEL_FAMILIES:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Unknown or unsupported model family {v!r}; permitted: {PERMITTED_MODEL_FAMILIES}.",
            )
        return ModelFamily(v)

    @field_validator("active_domain", mode="before")
    @classmethod
    def _validate_active_domain(cls, v: Any) -> dict[str, DomainSpec]:
        if not isinstance(v, Mapping):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "active_domain must be a mapping.",
            )
        parsed: dict[str, DomainSpec] = {}
        for k, raw_spec in v.items():
            if not isinstance(k, str) or not k:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    "active_domain parameter names must be non-empty strings.",
                )
            if not isinstance(raw_spec, Mapping) or "type" not in raw_spec:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"active_domain[{k!r}] must specify a valid domain object with 'type'.",
                )
            dtype = raw_spec["type"]
            if dtype == "int_range":
                parsed[k] = IntRangeDomain.model_validate(raw_spec)
            elif dtype == "float_range":
                parsed[k] = FloatRangeDomain.model_validate(raw_spec)
            elif dtype == "categorical":
                parsed[k] = CategoricalDomain.model_validate(raw_spec)
            else:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"Unsupported domain type {dtype!r} for parameter {k!r}.",
                )
        return parsed

    @field_validator("fixed_parameters", mode="before")
    @classmethod
    def _validate_fixed_params(cls, v: Any) -> dict[str, Any]:
        if not isinstance(v, Mapping):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "fixed_parameters must be a mapping.",
            )
        for k, val in v.items():
            if isinstance(val, float) and not math.isfinite(val):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"fixed_parameters[{k!r}] must be finite.",
                )
            if not isinstance(val, (bool, int, float, str)) and val is not None:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"fixed_parameters[{k!r}] must be a scalar value.",
                )
        return dict(v)

    @field_validator("active_domain", "fixed_parameters", mode="after")
    @classmethod
    def _freeze_mappings(cls, v: Mapping[str, Any]) -> Mapping[str, Any]:
        return MappingProxyType(dict(v))

    @model_validator(mode="after")
    def _check_domain_consistency(self) -> ModelFamilyDomainConfig:
        active_keys = set(self.active_domain.keys())
        fixed_keys = set(self.fixed_parameters.keys())
        runtime_keys = set(self.runtime_resolved_parameters)

        if len(runtime_keys) != len(self.runtime_resolved_parameters):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "Duplicate entries in runtime_resolved_parameters are prohibited.",
            )

        overlap_af = active_keys & fixed_keys
        if overlap_af:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Parameters cannot be both fixed and tunable in {self.model_family.value}: {sorted(overlap_af)}.",
            )
        overlap_rt = runtime_keys & (active_keys | fixed_keys)
        if overlap_rt:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Runtime-resolved parameters must not appear in active_domain or fixed_parameters: {sorted(overlap_rt)}.",
            )
        if "n_jobs" in active_keys or "n_jobs" in fixed_keys:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "n_jobs is runtime-resolved and cannot be placed in active_domain or fixed_parameters.",
            )
        if any(k not in {"n_jobs"} for k in runtime_keys):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Unsupported runtime_resolved_parameters in {self.model_family.value}: {sorted(runtime_keys)}.",
            )

        if self.model_family == ModelFamily.DUMMY_PRIOR:
            if not self.is_mandatory_baseline or self.eligible_as_champion:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    "dummy_prior must be a mandatory baseline and ineligible as champion.",
                )
        else:
            if self.is_mandatory_baseline or not self.eligible_as_champion:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{self.model_family.value} must have is_mandatory_baseline=False and eligible_as_champion=True.",
                )

        # M1-P3-004 & M1-P3-005: Exact model-specific active domain, fixed params, and runtime params
        _validate_exact_model_family_specs(
            model_family=self.model_family,
            active_domain=self.active_domain,
            fixed_parameters=self.fixed_parameters,
            runtime_resolved_parameters=self.runtime_resolved_parameters,
        )
        return self


_EXPECTED_ACTIVE_SPECS: dict[ModelFamily, dict[str, tuple[Any, ...]]] = {
    ModelFamily.DUMMY_PRIOR: {},
    ModelFamily.LOGISTIC_REGRESSION: {
        "C": ("float_range", 0.01, 10.0, True),
        "penalty": ("categorical", ((str, "l1"), (str, "l2"))),
        "class_weight": ("categorical", ((type(None), None), (str, "balanced"))),
    },
    ModelFamily.RANDOM_FOREST: {
        "n_estimators": ("int_range", 100, 250, 50, False),
        "max_depth": ("categorical", ((int, 4), (int, 8), (int, 12), (int, 16))),
        "min_samples_split": ("int_range", 2, 12, 1, False),
        "min_samples_leaf": ("int_range", 1, 5, 1, False),
        "max_features": ("categorical", ((str, "sqrt"), (float, 0.5))),
        "class_weight": (
            "categorical",
            ((type(None), None), (str, "balanced"), (str, "balanced_subsample")),
        ),
    },
    ModelFamily.XGBOOST: {
        "n_estimators": ("int_range", 100, 250, 50, False),
        "max_depth": ("int_range", 2, 5, 1, False),
        "learning_rate": ("float_range", 0.02, 0.2, True),
        "subsample": ("float_range", 0.7, 1.0, False),
        "colsample_bytree": ("float_range", 0.7, 1.0, False),
        "min_child_weight": ("int_range", 1, 5, 1, False),
        "reg_lambda": ("float_range", 0.1, 5.0, True),
        "scale_pos_weight": ("categorical", ((int, 1), (int, 2), (int, 3))),
    },
}

_EXPECTED_FIXED_SPECS: dict[ModelFamily, dict[str, tuple[tuple[type, ...], Any]]] = {
    ModelFamily.DUMMY_PRIOR: {
        "strategy": ((str,), "prior"),
    },
    ModelFamily.LOGISTIC_REGRESSION: {
        "solver": ((str,), "liblinear"),
        "max_iter": ((int,), 2000),
        "random_state": ((int,), 42),
    },
    ModelFamily.RANDOM_FOREST: {
        "bootstrap": ((bool,), True),
        "random_state": ((int,), 42),
    },
    ModelFamily.XGBOOST: {
        "gamma": ((int, float), 0),
        "reg_alpha": ((int, float), 0),
        "tree_method": ((str,), "hist"),
        "eval_metric": ((str,), "logloss"),
        "objective": ((str,), "binary:logistic"),
        "device": ((str,), "cpu"),
        "random_state": ((int,), 42),
    },
}

_EXPECTED_RUNTIME_SPECS: dict[ModelFamily, tuple[str, ...]] = {
    ModelFamily.DUMMY_PRIOR: (),
    ModelFamily.LOGISTIC_REGRESSION: (),
    ModelFamily.RANDOM_FOREST: ("n_jobs",),
    ModelFamily.XGBOOST: ("n_jobs",),
}


def _validate_exact_model_family_specs(
    *,
    model_family: ModelFamily,
    active_domain: Mapping[str, Any],
    fixed_parameters: Mapping[str, Any],
    runtime_resolved_parameters: tuple[str, ...],
) -> None:
    expected_active = _EXPECTED_ACTIVE_SPECS[model_family]
    actual_active_keys = set(active_domain.keys())
    expected_active_keys = set(expected_active.keys())
    if actual_active_keys != expected_active_keys:
        missing = sorted(expected_active_keys - actual_active_keys)
        extra = sorted(actual_active_keys - expected_active_keys)
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
            f"{model_family.value}.active_domain must exactly match provisional parameter inventory "
            f"(missing={missing}, unexpected={extra}).",
            safe_context={"model_family": model_family.value, "missing": missing, "unexpected": extra},
        )

    for param_name, spec in expected_active.items():
        dom = active_domain[param_name]
        kind = spec[0]
        if kind == "int_range":
            _, exp_min, exp_max, exp_step, exp_log = spec
            if not isinstance(dom, IntRangeDomain):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} must be an int_range domain.",
                )
            if (dom.min, dom.max, dom.step, dom.log) != (exp_min, exp_max, exp_step, exp_log):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} domain does not match provisional bounds/step/log.",
                )
        elif kind == "float_range":
            _, exp_min, exp_max, exp_log = spec
            if not isinstance(dom, FloatRangeDomain):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} must be a float_range domain.",
                )
            if (dom.min, dom.max, dom.log) != (exp_min, exp_max, exp_log):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} domain does not match provisional bounds/log.",
                )
        elif kind == "categorical":
            _, exp_typed_choices = spec
            if not isinstance(dom, CategoricalDomain):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} must be a categorical domain.",
                )
            actual_typed = {(type(c), c) for c in dom.choices}
            expected_typed = set(exp_typed_choices)
            if actual_typed != expected_typed:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"{model_family.value}.{param_name} categorical choices do not match provisional choices.",
                )

    expected_fixed = _EXPECTED_FIXED_SPECS[model_family]
    actual_fixed_keys = set(fixed_parameters.keys())
    expected_fixed_keys = set(expected_fixed.keys())
    if actual_fixed_keys != expected_fixed_keys:
        missing = sorted(expected_fixed_keys - actual_fixed_keys)
        extra = sorted(actual_fixed_keys - expected_fixed_keys)
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
            f"{model_family.value}.fixed_parameters must exactly match allowed fixed parameters "
            f"(missing={missing}, unexpected={extra}).",
            safe_context={"model_family": model_family.value, "missing": missing, "unexpected": extra},
        )

    for param_name, (allowed_types, expected_val) in expected_fixed.items():
        actual_val = fixed_parameters[param_name]
        # Exact type check prevents bool (False/True) masquerading as int/float (0/1)
        if type(actual_val) not in allowed_types or actual_val != expected_val:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"{model_family.value}.fixed_parameters[{param_name!r}] must be {expected_val!r} "
                f"of type {[t.__name__ for t in allowed_types]}.",
            )

    expected_runtime = _EXPECTED_RUNTIME_SPECS[model_family]
    if tuple(sorted(runtime_resolved_parameters)) != tuple(sorted(expected_runtime)):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
            f"{model_family.value}.runtime_resolved_parameters must be {list(expected_runtime)}.",
        )


class ModelSearchDomainsConfig(_StrictConfigModel):
    domain_status: Literal["PROVISIONAL_ACTIVE_DOMAINS"] = "PROVISIONAL_ACTIVE_DOMAINS"
    models: FrozenMapping

    @field_validator("models", mode="before")
    @classmethod
    def _validate_models_map(cls, v: Any) -> dict[str, ModelFamilyDomainConfig]:
        if not isinstance(v, Mapping):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                "model_search_domains.models must be a mapping.",
            )
        parsed: dict[str, ModelFamilyDomainConfig] = {}
        for k, val in v.items():
            if not isinstance(k, str) or k not in PERMITTED_MODEL_FAMILIES:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"Unknown model family {k!r}; permitted: {PERMITTED_MODEL_FAMILIES}.",
                )
            model_cfg = ModelFamilyDomainConfig.model_validate(val)
            if model_cfg.model_family.value != k:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                    f"Model key {k!r} mismatches model_family {model_cfg.model_family.value!r}.",
                )
            parsed[k] = model_cfg
        if set(parsed.keys()) != set(PERMITTED_MODEL_FAMILIES):
            missing = sorted(set(PERMITTED_MODEL_FAMILIES) - set(parsed.keys()))
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID,
                f"Missing required model families: {missing}.",
            )
        return parsed

    @field_validator("models", mode="after")
    @classmethod
    def _freeze_models_map(cls, v: Mapping[str, ModelFamilyDomainConfig]) -> Mapping[str, ModelFamilyDomainConfig]:
        return MappingProxyType(dict(v))


class UndefinedMetricPolicyConfig(_StrictConfigModel):
    single_class_auroc: Literal["undefined"] = "undefined"
    no_positive_average_precision: Literal["undefined"] = "undefined"
    all_positive_average_precision: float = 1.0
    zero_denominator_classification_metrics: Literal["undefined"] = "undefined"
    brier_score_valid_nonempty: Literal["defined"] = "defined"
    replace_undefined_with_zero: Literal[False] = False

    @field_validator("all_positive_average_precision", mode="before")
    @classmethod
    def _check_all_pos_ap(cls, v: Any) -> float:
        fval = _validate_strict_number(v, "all_positive_average_precision")
        if fval != 1.0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "all_positive_average_precision must equal 1.0.",
            )
        return fval


class ScientificMetricsConfig(_StrictConfigModel):
    policy_status: Literal["PROVISIONAL"] = "PROVISIONAL"
    positive_class: StrictInt
    decision_threshold: float
    threshold_comparison_rule: StrictStr
    absolute_comparison_tolerance: float
    relative_comparison_tolerance: float
    fold_std_convention: StrictStr
    full_precision_storage: StrictBool = True
    require_explicit_defined_fold_counts: StrictBool = True
    require_exact_confusion_matrix_counts: StrictBool = True
    required_metrics: tuple[StrictStr, ...]
    undefined_metric_policy: UndefinedMetricPolicyConfig
    calibration_method: StrictStr
    ece_mce_diagnostic_only: StrictBool = True
    diagnostic_calibration_bins: StrictInt = Field(default=10, ge=2, le=50)
    gov06_acceptance_thresholds_status: Literal["UNAPPROVED_EXCLUDED"] = "UNAPPROVED_EXCLUDED"

    @field_validator(
        "decision_threshold",
        "absolute_comparison_tolerance",
        "relative_comparison_tolerance",
        mode="before",
    )
    @classmethod
    def _check_strict_floats(cls, v: Any, info: Any) -> float:
        return _validate_strict_number(v, f"scientific_metrics.{info.field_name}")

    @model_validator(mode="after")
    def _check_metric_policy(self) -> ScientificMetricsConfig:
        if self.positive_class != 1:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"positive_class must be 1, got {self.positive_class}.",
            )
        if not (0.0 < self.decision_threshold < 1.0) or self.decision_threshold != 0.5:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Provisional decision_threshold must be 0.5, got {self.decision_threshold}.",
            )
        if self.threshold_comparison_rule != "greater_than_or_equal":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"threshold_comparison_rule must be 'greater_than_or_equal', got {self.threshold_comparison_rule!r}.",
            )
        if self.absolute_comparison_tolerance != 1e-6:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"absolute_comparison_tolerance must be 1e-6, got {self.absolute_comparison_tolerance}.",
            )
        if self.relative_comparison_tolerance != 0.0:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"relative_comparison_tolerance must be 0.0, got {self.relative_comparison_tolerance}.",
            )
        if self.fold_std_convention != "population_ddof_0":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"fold_std_convention must be 'population_ddof_0', got {self.fold_std_convention!r}.",
            )
        if not (
            self.full_precision_storage
            and self.require_explicit_defined_fold_counts
            and self.require_exact_confusion_matrix_counts
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "Full precision storage, defined-fold counts, and exact confusion-matrix counts are mandatory.",
            )
        if len(set(self.required_metrics)) != len(self.required_metrics) or set(
            self.required_metrics
        ) != set(REQUIRED_METRIC_INVENTORY):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"required_metrics must match {REQUIRED_METRIC_INVENTORY}.",
            )
        if self.calibration_method != "none":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"Provisional Phase 3 calibration_method must be 'none', got {self.calibration_method!r}.",
            )
        if not self.ece_mce_diagnostic_only:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "ECE and MCE must remain diagnostic-only unless separately approved.",
            )
        return self


class ResourcesConfig(_StrictConfigModel):
    random_seed: StrictInt
    default_estimator_n_jobs: StrictInt
    max_structural_n_jobs: StrictInt
    execution_device: StrictStr
    gpu_enabled: StrictBool = False
    trusted_runtime_authorization_required: StrictBool = True

    @model_validator(mode="after")
    def _check_resources(self) -> ResourcesConfig:
        if not (0 <= self.random_seed <= 2_147_483_647):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "random_seed must be in [0, 2147483647].",
            )
        if not (1 <= self.max_structural_n_jobs <= 32):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "max_structural_n_jobs must be in [1, 32].",
            )
        if not (1 <= self.default_estimator_n_jobs <= self.max_structural_n_jobs):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                f"default_estimator_n_jobs must be in [1, {self.max_structural_n_jobs}].",
            )
        if self.execution_device != "cpu" or self.gpu_enabled:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "Only CPU execution (execution_device='cpu', gpu_enabled=False) is permitted.",
            )
        if not self.trusted_runtime_authorization_required:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "trusted_runtime_authorization_required must remain True.",
            )
        return self


EXPECTED_ARTIFACT_LAYOUT_TEMPLATE = "{campaign_id}/{experiment_id}/attempt_{attempt:03d}"


def _validate_exact_artifact_layout_template(template: str) -> None:
    """Enforce exact provisional artifact layout template without traversal or extra syntax.

    Note: Validating the template string does NOT validate runtime values supplied for
    campaign_id, experiment_id, or attempt; Phase 8/10 runtime artifact publication must
    independently validate runtime identifiers and filesystem containment.
    """
    if not isinstance(template, str) or not template:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_SCHEMA_INVALID,
            "artifacts.layout_template must be a non-empty string.",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in template):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            "artifacts.layout_template must not contain whitespace or control characters.",
        )
    if "\\" in template or ".." in template or template.startswith("/"):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_ESCAPE,
            "artifacts.layout_template must not contain traversal ('..'), backslashes, or leading '/'.",
        )
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_SCHEMA_INVALID,
            "artifacts.layout_template has invalid format-string syntax.",
        ) from exc

    fields = [
        (literal_text, field_name, format_spec, conversion)
        for literal_text, field_name, format_spec, conversion in parsed
    ]
    expected_parsed = [
        ("", "campaign_id", "", None),
        ("/", "experiment_id", "", None),
        ("/attempt_", "attempt", "03d", None),
    ]
    if fields != expected_parsed or template != EXPECTED_ARTIFACT_LAYOUT_TEMPLATE:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_SCHEMA_INVALID,
            f"artifacts.layout_template must exactly equal {EXPECTED_ARTIFACT_LAYOUT_TEMPLATE!r}.",
        )


class ArtifactPolicyConfig(_StrictConfigModel):
    policy_status: Literal["PROVISIONAL"] = "PROVISIONAL"
    local_root: StrictStr
    layout_template: StrictStr
    attempt_dir_pattern: StrictStr
    expected_files: tuple[StrictStr, ...]
    allow_silent_overwrite: StrictBool = False
    require_sha256_evidence: StrictBool = True
    require_lineage_fields: tuple[StrictStr, ...]
    create_directories_on_load: StrictBool = False

    @model_validator(mode="after")
    def _check_artifact_policy(self) -> ArtifactPolicyConfig:
        # M1-P3-003: Enforce syntax & authorized artifacts namespace even on direct schema validation
        parts = _check_raw_relative_path_syntax(
            self.local_root, field_name="artifacts.local_root"
        )
        if parts[0].lower() in PROTECTED_PROJECT_NAMESPACES:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_ESCAPE,
                f"artifacts.local_root {self.local_root!r} overlaps a protected project or dataset namespace.",
                safe_context={"field": "artifacts.local_root", "relative_path": self.local_root},
            )
        if parts[0] != AUTHORIZED_ARTIFACT_ROOT_NAMESPACE:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_INVALID,
                f"artifacts.local_root must reside inside {AUTHORIZED_ARTIFACT_ROOT_NAMESPACE!r}.",
                safe_context={"field": "artifacts.local_root", "relative_path": self.local_root},
            )

        # M1-P3-002: Enforce exact provisional layout template without traversal or extra segments
        _validate_exact_artifact_layout_template(self.layout_template)
        if self.attempt_dir_pattern != r"^attempt_\d{3}$":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "artifacts.attempt_dir_pattern must be '^attempt_\\d{3}$'.",
            )
        expected = ("pipeline.joblib", "manifest.json", "provenance.json", "metrics.json")
        if tuple(self.expected_files) != expected:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"artifacts.expected_files must match {expected}.",
            )
        if self.allow_silent_overwrite:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "artifacts.allow_silent_overwrite must be False.",
            )
        if not self.require_sha256_evidence:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "artifacts.require_sha256_evidence must be True.",
            )
        if self.create_directories_on_load:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                "artifacts.create_directories_on_load must be False.",
            )
        required_lineage = {"campaign_id", "experiment_id", "attempt", "run_id"}
        if set(self.require_lineage_fields) != required_lineage or len(
            set(self.require_lineage_fields)
        ) != len(self.require_lineage_fields):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_SCHEMA_INVALID,
                f"artifacts.require_lineage_fields must contain {sorted(required_lineage)}.",
            )
        return self


class TrackingPolicyConfig(_StrictConfigModel):
    provider: Literal["mlflow"] = "mlflow"
    tracking_state: Literal["INACTIVE_PHASE3"] = "INACTIVE_PHASE3"
    active: StrictBool = False
    experiment_name: StrictStr
    tracking_uri: StrictStr
    auto_create_experiment: StrictBool = False
    auto_create_run: StrictBool = False
    allow_network_on_load: StrictBool = False
    allow_production_fallback: StrictBool = False
    allow_restricted_metrics: StrictBool = False
    allow_env_tracking_uri_override: StrictBool = False

    @model_validator(mode="after")
    def _check_tracking(self) -> TrackingPolicyConfig:
        _validate_non_empty_safe_token(
            self.experiment_name, "tracking.experiment_name", _SAFE_NAME_RE
        )
        if self.experiment_name != EXPECTED_MLFLOW_EXPERIMENT_NAME:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                f"Provisional Phase 3 experiment_name must be {EXPECTED_MLFLOW_EXPERIMENT_NAME!r}.",
            )
        validate_tracking_uri_safety(self.tracking_uri, allow_http_in_future=False)
        if (
            self.active
            or self.auto_create_experiment
            or self.auto_create_run
            or self.allow_network_on_load
            or self.allow_production_fallback
            or self.allow_restricted_metrics
            or self.allow_env_tracking_uri_override
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TRACKING_INVALID,
                "Phase 3 tracking must remain inactive with no auto-creation, network access, production fallback, or env overrides.",
            )
        return self


class DevelopmentConfig(_StrictConfigModel):
    """Top-level Member 1 Phase 3 development configuration."""

    config_identity: ConfigIdentityConfig
    execution_policy: DevelopmentExecutionPolicyConfig
    dataset_identity: DatasetIdentityConfig
    feature_target_policy: FeatureTargetPolicyConfig
    cross_validation: CrossValidationConfig
    preprocessing: PreprocessingConfig
    model_search_domains: ModelSearchDomainsConfig
    scientific_metrics: ScientificMetricsConfig
    resources: ResourcesConfig
    artifacts: ArtifactPolicyConfig
    tracking: TrackingPolicyConfig

    @model_validator(mode="after")
    def _check_cross_section_consistency(self) -> DevelopmentConfig:
        if self.resources.random_seed != self.cross_validation.random_seed:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_RESOURCE_INVALID,
                "resources.random_seed must match cross_validation.random_seed.",
            )
        if self.feature_target_policy.primary_target != self.cross_validation.stratification_target:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_TARGET_LEAKAGE,
                "feature_target_policy.primary_target must match cross_validation.stratification_target.",
            )
        if self.dataset_identity.eligible_predictor_count != len(
            self.feature_target_policy.eligible_predictors
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_FEATURE_INVALID,
                "dataset_identity.eligible_predictor_count must match len(eligible_predictors).",
            )
        return self
