"""Strict immutable Stage 12.1 tracking projection DTOs (internal observational models only)."""

from __future__ import annotations

import math
import re
from typing import Final, Literal, Union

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

from agent.tracking.errors import TrackingDiagnostic, TrackingOutcome
from shared.validators import validate_identifier, validate_sha256

# Portable MLflow 2.22.5 limits (conservative tag cap = 5000 per MlflowClient.set_tag docstring).
MAX_TRACKING_KEY_LENGTH: Final[int] = 250
MAX_TRACKING_PARAM_LENGTH: Final[int] = 6000
MAX_TRACKING_TAG_LENGTH: Final[int] = 5000

# Exact deferred Stage 12.4 observation keys (explicitly denied in Stage 12.1).
DEFERRED_STAGE12_4_OBSERVATION_KEYS: Final[frozenset[str]] = frozenset({
    "observed_terminal_outcome",
    "observed_verdict",
    "observed_usability_status",
    "observed_blocked_integrity",
    "ckd.observation_seq",
    "ckd.observation_freshness",
    "ckd.observed_at_utc",
})

PROHIBITED_TRACKING_KEYS: Final[frozenset[str]] = DEFERRED_STAGE12_4_OBSERVATION_KEYS | frozenset({
    "mlflow_run_id",
    "validation_metrics",
    "private_result_id",
    "private_result_digest",
    "authorization_id",
    "evaluation_op_id",
    "synthetic_holdout_id",
    "claim_token",
    "fence_seq",
    "owner_id",
    "claim_state",
    "n_jobs",
})

MetricKey = Literal[
    "auroc",
    "average_precision",
    "accuracy",
    "precision",
    "recall",
    "f1",
    "specificity",
    "brier_score",
]

METRIC_NAMES: Final[tuple[str, ...]] = (
    "auroc",
    "average_precision",
    "accuracy",
    "precision",
    "recall",
    "f1",
    "specificity",
    "brier_score",
)


class _StrictTrackingDTO(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


_DTO_CREDENTIAL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]*@|bearer\s+[a-z0-9._~+/=-]+|sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,})"
)
_DTO_UNSAFE_PATH_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)(?:^[a-z]:[\\/]|^\\\\|^//|^/(?:etc|usr|var|home|root|tmp|opt|users|projects)\b|file://|mlflow-artifacts://|https?://|postgresql://|sqlite://|(?:^|[\\/])\.\.(?:[\\/]|$))"
)
_DTO_CONTROL_CHAR_PATTERN: Final[re.Pattern[str]] = re.compile(r"[\x00-\x1f\x7f]")
_DTO_SAFE_PROTOCOL_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _check_dto_safe_string(value: str, *, max_len: int, name: str) -> str:
    if type(value) is not str:
        raise ValueError(f"{name} must be a strict str")
    if not value or len(value) > max_len:
        raise ValueError(f"{name} length invalid")
    if _DTO_CONTROL_CHAR_PATTERN.search(value):
        raise ValueError(f"{name} contains control characters")
    if _DTO_CREDENTIAL_PATTERN.search(value):
        raise ValueError(f"{name} contains credential-like content")
    if _DTO_UNSAFE_PATH_PATTERN.search(value):
        raise ValueError(f"{name} contains unsafe path or URI content")
    return value


def _check_finite_unit(value: float | None, *, name: str) -> float | None:
    if value is None:
        return None
    if type(value) is bool or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a strict finite float")
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0 or fval > 1.0:
        raise ValueError(f"{name} must be finite within [0.0, 1.0]")
    return fval


def _check_strict_int_range(value: int, *, minimum: int, maximum: int | None = None, name: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{name} must be a strict int (bool rejected)")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} out of allowed range")
    return value


class CampaignMetadataProjection(_StrictTrackingDTO):
    """Exact 13 campaign metadata field definitions."""

    campaign_id: StrictStr
    execution_mode: Literal["mock"] = "mock"
    tracking_scope: Literal["synthetic_mock"] = "synthetic_mock"
    dataset_version: Literal["V2"] = "V2"
    feature_schema_version: Literal["2.0"] = "2.0"
    feature_bundle: Literal["full_v2"] = "full_v2"
    evaluation_protocol_version: StrictStr
    training_protocol_version: StrictStr
    preprocessing_profile: Literal["default_v2"] = "default_v2"
    calibration_method: Literal["none"] = "none"
    decision_threshold: StrictFloat = Field(gt=0.0, lt=1.0)
    random_seed: StrictInt
    cv_folds: Literal[5] = 5

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("evaluation_protocol_version", "training_protocol_version")
    @classmethod
    def _check_protocols(cls, value: str, info) -> str:
        checked = _check_dto_safe_string(value, max_len=64, name=info.field_name)
        if _DTO_SAFE_PROTOCOL_PATTERN.fullmatch(checked) is None:
            raise ValueError(f"{info.field_name} contains disallowed characters")
        return checked

    @field_validator("random_seed")
    @classmethod
    def _check_seed(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=0, name="random_seed")

    def to_tags_and_params(self) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]:
        tags = (
            ("ckd.campaign_id", self.campaign_id),
            ("ckd.execution_mode", self.execution_mode),
            ("ckd.tracking_scope", self.tracking_scope),
        )
        params = (
            ("dataset_version", self.dataset_version),
            ("feature_schema_version", self.feature_schema_version),
            ("feature_bundle", self.feature_bundle),
            ("evaluation_protocol_version", self.evaluation_protocol_version),
            ("training_protocol_version", self.training_protocol_version),
            ("preprocessing_profile", self.preprocessing_profile),
            ("calibration_method", self.calibration_method),
            ("decision_threshold", str(self.decision_threshold)),
            ("random_seed", str(self.random_seed)),
            ("cv_folds", str(self.cv_folds)),
        )
        return tags, params


class AttemptIdentityProjection(_StrictTrackingDTO):
    """Exact 7 attempt identity field definitions (mock mlflow_run_id deliberately excluded)."""

    campaign_id: StrictStr
    session_run_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt
    model_type: Literal["dummy_prior", "logistic_regression", "random_forest", "xgboost"]
    optuna_trial_number: StrictInt | None = None
    artifact_id: StrictStr | None = None

    @field_validator("campaign_id", "session_run_id", "experiment_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("artifact_id")
    @classmethod
    def _check_art_id(cls, value: str | None) -> str | None:
        return None if value is None else validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=1, name="attempt")

    @field_validator("optuna_trial_number")
    @classmethod
    def _check_trial(cls, value: int | None) -> int | None:
        return None if value is None else _check_strict_int_range(value, minimum=0, name="optuna_trial_number")

    def to_tags_and_params(self) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]:
        tags: list[tuple[str, str]] = [
            ("ckd.campaign_id", self.campaign_id),
            ("ckd.session_run_id", self.session_run_id),
            ("ckd.experiment_id", self.experiment_id),
            ("ckd.attempt", str(self.attempt)),
        ]
        if self.optuna_trial_number is not None:
            tags.append(("ckd.optuna_trial_number", str(self.optuna_trial_number)))
        if self.artifact_id is not None:
            tags.append(("ckd.artifact_id", self.artifact_id))
        return tuple(tags), (("model_type", self.model_type),)


# --- Requested hyperparameter models (1 + 3 + 6 + 8 = 18 exact fields) ---

class RequestedDummyHyperparams(_StrictTrackingDTO):
    model_type: Literal["dummy_prior"] = "dummy_prior"
    strategy: Literal["prior"]

    def to_params(self) -> tuple[tuple[str, str], ...]:
        return (("hp.dummy_prior.strategy", self.strategy),)


class RequestedLogRegHyperparams(_StrictTrackingDTO):
    model_type: Literal["logistic_regression"] = "logistic_regression"
    C: StrictFloat = Field(ge=0.01, le=10.0)
    penalty: Literal["l1", "l2"]
    class_weight: Literal["balanced"] | None

    def to_params(self) -> tuple[tuple[str, str], ...]:
        cw = "None" if self.class_weight is None else self.class_weight
        return (
            ("hp.logistic_regression.C", str(self.C)),
            ("hp.logistic_regression.penalty", self.penalty),
            ("hp.logistic_regression.class_weight", cw),
        )


class RequestedRFHyperparams(_StrictTrackingDTO):
    model_type: Literal["random_forest"] = "random_forest"
    n_estimators: Literal[100, 150, 200, 250]
    max_depth: Literal[4, 8, 12, 16]
    min_samples_split: StrictInt
    min_samples_leaf: StrictInt
    max_features: Literal["sqrt"] | StrictFloat
    class_weight: Literal["balanced", "balanced_subsample"] | None

    @field_validator("n_estimators", "max_depth", "min_samples_split", "min_samples_leaf", mode="before")
    @classmethod
    def _reject_bool_ints(cls, value: int) -> int:
        if type(value) is not int:
            raise ValueError("Strict int required (bool rejected)")
        return value

    @field_validator("min_samples_split")
    @classmethod
    def _check_split(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=2, maximum=12, name="min_samples_split")

    @field_validator("min_samples_leaf")
    @classmethod
    def _check_leaf(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=1, maximum=5, name="min_samples_leaf")

    @field_validator("max_features")
    @classmethod
    def _check_mf(cls, value: str | float) -> str | float:
        if type(value) is bool:
            raise ValueError("bool not permitted for max_features")
        if value == "sqrt":
            return value
        if isinstance(value, float) and value == 0.5:
            return value
        raise ValueError("max_features must be 'sqrt' or 0.5")

    def to_params(self) -> tuple[tuple[str, str], ...]:
        cw = "None" if self.class_weight is None else self.class_weight
        return (
            ("hp.random_forest.n_estimators", str(self.n_estimators)),
            ("hp.random_forest.max_depth", str(self.max_depth)),
            ("hp.random_forest.min_samples_split", str(self.min_samples_split)),
            ("hp.random_forest.min_samples_leaf", str(self.min_samples_leaf)),
            ("hp.random_forest.max_features", str(self.max_features)),
            ("hp.random_forest.class_weight", cw),
        )


class RequestedXGBHyperparams(_StrictTrackingDTO):
    model_type: Literal["xgboost"] = "xgboost"
    n_estimators: Literal[100, 150, 200, 250]
    max_depth: StrictInt
    learning_rate: StrictFloat = Field(ge=0.02, le=0.2)
    subsample: StrictFloat = Field(ge=0.7, le=1.0)
    colsample_bytree: StrictFloat = Field(ge=0.7, le=1.0)
    min_child_weight: StrictInt | StrictFloat
    reg_lambda: StrictFloat = Field(ge=0.1, le=5.0)
    scale_pos_weight: Literal[1, 2, 3]

    @field_validator("n_estimators", "max_depth", "scale_pos_weight", mode="before")
    @classmethod
    def _reject_bool_ints(cls, value: int) -> int:
        if type(value) is not int:
            raise ValueError("Strict int required (bool rejected)")
        return value

    @field_validator("max_depth")
    @classmethod
    def _check_depth(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=2, maximum=5, name="max_depth")

    @field_validator("min_child_weight")
    @classmethod
    def _check_mcw(cls, value: int | float) -> int | float:
        if type(value) is bool:
            raise ValueError("bool not permitted for min_child_weight")
        import math

        if not math.isfinite(float(value)) or float(value) < 1.0 or float(value) > 5.0:
            raise ValueError("min_child_weight must be finite within [1, 5]")
        return value

    def to_params(self) -> tuple[tuple[str, str], ...]:
        return (
            ("hp.xgboost.n_estimators", str(self.n_estimators)),
            ("hp.xgboost.max_depth", str(self.max_depth)),
            ("hp.xgboost.learning_rate", str(self.learning_rate)),
            ("hp.xgboost.subsample", str(self.subsample)),
            ("hp.xgboost.colsample_bytree", str(self.colsample_bytree)),
            ("hp.xgboost.min_child_weight", str(self.min_child_weight)),
            ("hp.xgboost.reg_lambda", str(self.reg_lambda)),
            ("hp.xgboost.scale_pos_weight", str(self.scale_pos_weight)),
        )


RequestedHyperparamsProjection = Union[
    RequestedDummyHyperparams,
    RequestedLogRegHyperparams,
    RequestedRFHyperparams,
    RequestedXGBHyperparams,
]


# --- Resolved hyperparameter models (1 + 6 + 8 + 15 = 30 exact fields; n_jobs EXCLUDED) ---

class ResolvedDummyHyperparams(_StrictTrackingDTO):
    model_type: Literal["dummy_prior"] = "dummy_prior"
    strategy: Literal["prior"]

    def to_params(self) -> tuple[tuple[str, str], ...]:
        return (("resolved.dummy_prior.strategy", self.strategy),)


class ResolvedLogRegHyperparams(_StrictTrackingDTO):
    model_type: Literal["logistic_regression"] = "logistic_regression"
    C: StrictFloat = Field(gt=0.0)
    penalty: Literal["l1", "l2"]
    solver: Literal["liblinear"]
    max_iter: StrictInt = Field(gt=0)
    class_weight: Literal["balanced"] | None
    random_state: Literal[42]

    @field_validator("max_iter", "random_state")
    @classmethod
    def _reject_bool_ints(cls, value: int) -> int:
        if type(value) is not int:
            raise ValueError("Strict int required (bool rejected)")
        return value

    def to_params(self) -> tuple[tuple[str, str], ...]:
        cw = "None" if self.class_weight is None else self.class_weight
        return (
            ("resolved.logistic_regression.C", str(self.C)),
            ("resolved.logistic_regression.penalty", self.penalty),
            ("resolved.logistic_regression.solver", self.solver),
            ("resolved.logistic_regression.max_iter", str(self.max_iter)),
            ("resolved.logistic_regression.class_weight", cw),
            ("resolved.logistic_regression.random_state", str(self.random_state)),
        )


class ResolvedRFHyperparams(_StrictTrackingDTO):
    model_type: Literal["random_forest"] = "random_forest"
    n_estimators: StrictInt = Field(gt=0)
    max_depth: StrictInt | None = Field(default=None, gt=0)
    min_samples_split: StrictInt = Field(ge=2)
    min_samples_leaf: StrictInt = Field(ge=1)
    max_features: Literal["sqrt"] | StrictFloat
    class_weight: Literal["balanced", "balanced_subsample"] | None
    random_state: Literal[42]
    bootstrap: StrictBool

    @field_validator("n_estimators", "min_samples_split", "min_samples_leaf", "random_state")
    @classmethod
    def _reject_bool_ints(cls, value: int) -> int:
        if type(value) is not int:
            raise ValueError("Strict int required (bool rejected)")
        return value

    @field_validator("max_depth")
    @classmethod
    def _reject_bool_depth(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if type(value) is not int or value <= 0:
            raise ValueError("max_depth must be strict int > 0 or None")
        return value

    @field_validator("max_features")
    @classmethod
    def _check_mf(cls, value: str | float) -> str | float:
        if type(value) is bool:
            raise ValueError("bool not permitted for max_features")
        if value == "sqrt":
            return value
        import math

        if isinstance(value, float) and math.isfinite(value) and 0.0 < value <= 1.0:
            return value
        raise ValueError("max_features must be 'sqrt' or finite (0, 1]")

    def to_params(self) -> tuple[tuple[str, str], ...]:
        md = "None" if self.max_depth is None else str(self.max_depth)
        cw = "None" if self.class_weight is None else self.class_weight
        return (
            ("resolved.random_forest.n_estimators", str(self.n_estimators)),
            ("resolved.random_forest.max_depth", md),
            ("resolved.random_forest.min_samples_split", str(self.min_samples_split)),
            ("resolved.random_forest.min_samples_leaf", str(self.min_samples_leaf)),
            ("resolved.random_forest.max_features", str(self.max_features)),
            ("resolved.random_forest.class_weight", cw),
            ("resolved.random_forest.random_state", str(self.random_state)),
            ("resolved.random_forest.bootstrap", str(self.bootstrap)),
        )


class ResolvedXGBHyperparams(_StrictTrackingDTO):
    model_type: Literal["xgboost"] = "xgboost"
    n_estimators: StrictInt = Field(gt=0)
    max_depth: StrictInt = Field(gt=0)
    learning_rate: StrictFloat = Field(gt=0.0)
    subsample: StrictFloat = Field(gt=0.0, le=1.0)
    colsample_bytree: StrictFloat = Field(gt=0.0, le=1.0)
    min_child_weight: StrictInt | StrictFloat
    gamma: StrictInt | StrictFloat
    reg_alpha: StrictInt | StrictFloat
    reg_lambda: StrictInt | StrictFloat
    scale_pos_weight: StrictInt | StrictFloat
    random_state: Literal[42]
    tree_method: Literal["hist", "approx", "exact"]
    eval_metric: Literal["logloss", "auc", "aucpr"]
    objective: Literal["binary:logistic"]
    device: Literal["cpu"]

    @field_validator("n_estimators", "max_depth", "random_state")
    @classmethod
    def _reject_bool_ints(cls, value: int) -> int:
        if type(value) is not int:
            raise ValueError("Strict int required (bool rejected)")
        return value

    @field_validator("min_child_weight", "gamma", "reg_alpha", "reg_lambda")
    @classmethod
    def _check_non_neg(cls, value: int | float) -> int | float:
        import math

        if type(value) is bool or not math.isfinite(float(value)) or float(value) < 0.0:
            raise ValueError("Parameter must be finite >= 0 (bool rejected)")
        return value

    @field_validator("scale_pos_weight")
    @classmethod
    def _check_pos(cls, value: int | float) -> int | float:
        import math

        if type(value) is bool or not math.isfinite(float(value)) or float(value) <= 0.0:
            raise ValueError("scale_pos_weight must be finite > 0 (bool rejected)")
        return value

    def to_params(self) -> tuple[tuple[str, str], ...]:
        return (
            ("resolved.xgboost.n_estimators", str(self.n_estimators)),
            ("resolved.xgboost.max_depth", str(self.max_depth)),
            ("resolved.xgboost.learning_rate", str(self.learning_rate)),
            ("resolved.xgboost.subsample", str(self.subsample)),
            ("resolved.xgboost.colsample_bytree", str(self.colsample_bytree)),
            ("resolved.xgboost.min_child_weight", str(self.min_child_weight)),
            ("resolved.xgboost.gamma", str(self.gamma)),
            ("resolved.xgboost.reg_alpha", str(self.reg_alpha)),
            ("resolved.xgboost.reg_lambda", str(self.reg_lambda)),
            ("resolved.xgboost.scale_pos_weight", str(self.scale_pos_weight)),
            ("resolved.xgboost.random_state", str(self.random_state)),
            ("resolved.xgboost.tree_method", self.tree_method),
            ("resolved.xgboost.eval_metric", self.eval_metric),
            ("resolved.xgboost.objective", self.objective),
            ("resolved.xgboost.device", self.device),
        )


ResolvedHyperparamsProjection = Union[
    ResolvedDummyHyperparams,
    ResolvedLogRegHyperparams,
    ResolvedRFHyperparams,
    ResolvedXGBHyperparams,
]


# --- Metric projections (8 pooled + 40 fold + 24 summary = 72 exact fields) ---

class _MetricVector(_StrictTrackingDTO):
    auroc: StrictFloat | None = None
    average_precision: StrictFloat | None = None
    accuracy: StrictFloat | None = None
    precision: StrictFloat | None = None
    recall: StrictFloat | None = None
    f1: StrictFloat | None = None
    specificity: StrictFloat | None = None
    brier_score: StrictFloat

    @field_validator(*METRIC_NAMES)
    @classmethod
    def _check_unit(cls, value: float | None, info) -> float | None:
        return _check_finite_unit(value, name=info.field_name)


class PooledOOFMetricsProjection(_MetricVector):
    """Exact 8 pooled OOF development metrics."""

    def to_metrics(self) -> tuple[tuple[str, float], ...]:
        items: list[tuple[str, float]] = []
        for name in METRIC_NAMES:
            val = getattr(self, name)
            if val is not None:
                items.append((f"cv_oof_{name}", float(val)))
        return tuple(items)


class FoldMetricProjection(_MetricVector):
    """Exact 8 metrics for a single development fold index in 0..4."""

    fold_index: Literal[0, 1, 2, 3, 4]

    @field_validator("fold_index", mode="before")
    @classmethod
    def _check_fold(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=0, maximum=4, name="fold_index")

    def to_metrics(self) -> tuple[tuple[str, float], ...]:
        items: list[tuple[str, float]] = []
        for name in METRIC_NAMES:
            val = getattr(self, name)
            if val is not None:
                items.append((f"cv_fold_{self.fold_index}_{name}", float(val)))
        return tuple(items)


class CVSummaryMetricsProjection(_StrictTrackingDTO):
    """Exact 24 CV summary metric definitions (mean, std, defined_folds for 8 metrics)."""

    auroc_mean: StrictFloat | None = None
    auroc_std: StrictFloat | None = None
    auroc_defined_folds: StrictInt
    average_precision_mean: StrictFloat | None = None
    average_precision_std: StrictFloat | None = None
    average_precision_defined_folds: StrictInt
    accuracy_mean: StrictFloat | None = None
    accuracy_std: StrictFloat | None = None
    accuracy_defined_folds: StrictInt
    precision_mean: StrictFloat | None = None
    precision_std: StrictFloat | None = None
    precision_defined_folds: StrictInt
    recall_mean: StrictFloat | None = None
    recall_std: StrictFloat | None = None
    recall_defined_folds: StrictInt
    f1_mean: StrictFloat | None = None
    f1_std: StrictFloat | None = None
    f1_defined_folds: StrictInt
    specificity_mean: StrictFloat | None = None
    specificity_std: StrictFloat | None = None
    specificity_defined_folds: StrictInt
    brier_score_mean: StrictFloat | None = None
    brier_score_std: StrictFloat | None = None
    brier_score_defined_folds: StrictInt

    @field_validator(*[f"{m}_{s}" for m in METRIC_NAMES for s in ("mean", "std")])
    @classmethod
    def _check_stats(cls, value: float | None, info) -> float | None:
        return _check_finite_unit(value, name=info.field_name)

    @field_validator(*[f"{m}_defined_folds" for m in METRIC_NAMES])
    @classmethod
    def _check_counts(cls, value: int, info) -> int:
        return _check_strict_int_range(value, minimum=0, maximum=5, name=info.field_name)

    def to_metrics(self) -> tuple[tuple[str, float | int], ...]:
        items: list[tuple[str, float | int]] = []
        for m in METRIC_NAMES:
            mean_v = getattr(self, f"{m}_mean")
            std_v = getattr(self, f"{m}_std")
            cnt_v = getattr(self, f"{m}_defined_folds")
            if mean_v is not None:
                items.append((f"cv_summary_{m}_mean", float(mean_v)))
            if std_v is not None:
                items.append((f"cv_summary_{m}_std", float(std_v)))
            items.append((f"cv_summary_{m}_defined_folds", int(cnt_v)))
        return tuple(items)


# --- Artifact reference projection (10 exact reference-only fields) ---

class ArtifactReferenceProjection(_StrictTrackingDTO):
    """Exact 10 reference-only artifact metadata fields (syntax != authenticity)."""

    artifact_id: StrictStr
    artifact_uri: StrictStr
    manifest_uri: StrictStr
    provenance_uri: StrictStr
    serialization_format: Literal["joblib"]
    artifact_sha256: StrictStr
    artifact_size_bytes: StrictInt
    provenance_sha256: StrictStr
    dataset_fingerprint: StrictStr
    split_manifest_id: StrictStr

    @field_validator("artifact_id")
    @classmethod
    def _check_aid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("artifact_uri", "manifest_uri", "provenance_uri")
    @classmethod
    def _check_rel_uris(cls, value: str, info) -> str:
        checked = _check_dto_safe_string(value, max_len=MAX_TRACKING_TAG_LENGTH, name=info.field_name)
        if "\\" in checked or "%" in checked or ":" in checked:
            raise ValueError(f"{info.field_name} must be a clean relative POSIX path")
        return checked

    @field_validator("artifact_sha256", "provenance_sha256", "dataset_fingerprint", "split_manifest_id")
    @classmethod
    def _check_hashes(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("artifact_size_bytes")
    @classmethod
    def _check_size(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=1, name="artifact_size_bytes")

    def to_tags(self) -> tuple[tuple[str, str], ...]:
        return (
            ("ckd.artifact_id", self.artifact_id),
            ("ckd.artifact_uri", self.artifact_uri),
            ("ckd.manifest_uri", self.manifest_uri),
            ("ckd.provenance_uri", self.provenance_uri),
            ("ckd.serialization_format", self.serialization_format),
            ("ckd.artifact_sha256", self.artifact_sha256),
            ("ckd.artifact_size_bytes", str(self.artifact_size_bytes)),
            ("ckd.provenance_sha256", self.provenance_sha256),
            ("ckd.dataset_fingerprint", self.dataset_fingerprint),
            ("ckd.split_manifest_id", self.split_manifest_id),
        )


# --- Tracking lifecycle status projection (2 exact fields) ---

class TrackingLifecycleStatusProjection(_StrictTrackingDTO):
    """Exact 2 lifecycle status fields (observational only — never mutates authority)."""

    authoritative_state: Literal["SUCCEEDED", "FAILED", "INTERRUPTED", "BLOCKED_INTEGRITY", "CANCELLED"]
    mlflow_terminal_status: Literal["FINISHED", "FAILED", "KILLED"]

    @model_validator(mode="after")
    def _check_status_map(self) -> TrackingLifecycleStatusProjection:
        expected = {
            "SUCCEEDED": "FINISHED",
            "FAILED": "FAILED",
            "INTERRUPTED": "KILLED",
            "BLOCKED_INTEGRITY": "KILLED",
            "CANCELLED": "KILLED",
        }[self.authoritative_state]
        if self.mlflow_terminal_status != expected:
            raise ValueError("mlflow_terminal_status inconsistent with authoritative_state")
        return self

    def to_tags(self) -> tuple[tuple[str, str], ...]:
        return (
            ("ckd.authoritative_state", self.authoritative_state),
            ("ckd.mlflow_terminal_status", self.mlflow_terminal_status),
        )


# --- Composite attempt tracking bundle ---

class AttemptTrackingPayload(_StrictTrackingDTO):
    """Immutable pre-projected bundle passed to Stage 12.1 TrackingPort adapters."""

    campaign: CampaignMetadataProjection
    attempt: AttemptIdentityProjection
    requested_hyperparameters: RequestedHyperparamsProjection
    resolved_hyperparameters: ResolvedHyperparamsProjection | None = None
    pooled_oof_metrics: PooledOOFMetricsProjection | None = None
    fold_metrics: tuple[FoldMetricProjection, ...] = ()
    cv_summary_metrics: CVSummaryMetricsProjection | None = None
    artifact_reference: ArtifactReferenceProjection | None = None
    lifecycle_status: TrackingLifecycleStatusProjection | None = None

    @model_validator(mode="after")
    def _check_cross_consistency(self) -> AttemptTrackingPayload:
        if self.campaign.campaign_id != self.attempt.campaign_id:
            raise ValueError("campaign_id mismatch between campaign and attempt projections")
        if self.requested_hyperparameters.model_type != self.attempt.model_type:
            raise ValueError("requested_hyperparameters.model_type mismatch")
        if (
            self.resolved_hyperparameters is not None
            and self.resolved_hyperparameters.model_type != self.attempt.model_type
        ):
            raise ValueError("resolved_hyperparameters.model_type mismatch")
        if self.fold_metrics:
            idxs = [fm.fold_index for fm in self.fold_metrics]
            if len(idxs) != len(set(idxs)) or idxs != sorted(idxs):
                raise ValueError("fold_metrics must contain unique sorted fold indices in 0..4")
        if self.artifact_reference is not None and self.attempt.artifact_id is not None:
            if self.artifact_reference.artifact_id != self.attempt.artifact_id:
                raise ValueError("artifact_id mismatch between attempt and artifact_reference")
        if self.artifact_reference is not None:
            from shared.validators import validate_artifact_uri

            for uri, fname in (
                (self.artifact_reference.artifact_uri, "pipeline.joblib"),
                (self.artifact_reference.manifest_uri, "manifest.json"),
                (self.artifact_reference.provenance_uri, "provenance.json"),
            ):
                validate_artifact_uri(
                    uri,
                    campaign_id=self.attempt.campaign_id,
                    experiment_id=self.attempt.experiment_id,
                    attempt=self.attempt.attempt,
                    filename=fname,
                )
        return self


class TrackingOperationResult(_StrictTrackingDTO):
    """Typed observational outcome returned by Stage 12.1 TrackingPort methods."""

    outcome: TrackingOutcome
    synthetic: Literal[True] = True
    disabled: StrictBool = False
    recorded_count: StrictInt = Field(default=0, ge=0)
    diagnostic: TrackingDiagnostic | None = None

    @field_validator("recorded_count")
    @classmethod
    def _check_count(cls, value: int) -> int:
        return _check_strict_int_range(value, minimum=0, name="recorded_count")
