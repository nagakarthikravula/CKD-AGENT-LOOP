"""Strict YAML configuration loading and execution-mode checks for the Agent."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)
import yaml

from agent.errors import AgentConfigurationError, ProductionModeUnsupportedError
from shared.constants import (
    CALIBRATION_METHOD,
    CV_FOLDS,
    DATASET_VERSION,
    DECISION_THRESHOLD,
    EVALUATION_PROTOCOL_VERSION,
    FEATURE_BUNDLE,
    FEATURE_SCHEMA_VERSION,
    INITIAL_TRUSTED_RUNTIME_N_JOBS,
    MAX_ACTIVE_CAMPAIGN_ATTEMPT,
    OPTIMIZABLE_MODELS,
    OPTIMIZATION_DIRECTION,
    OPTIMIZATION_OBJECTIVE,
    PREPROCESSING_PROFILE,
    RANDOM_SEED,
    SCHEMA_VERSION,
    TRAINING_PROTOCOL_VERSION,
)
from shared.hyperparameters import ABSOLUTE_MAX_N_JOBS
from shared.validators import (
    validate_finite_number,
    validate_identifier,
    validate_protocol_version,
    validate_strict_int,
)


class ExecutionMode(str, Enum):
    """Explicit Agent runtime execution modes (only MOCK is operational)."""

    MOCK = "mock"
    PRODUCTION = "production"


class _StrictConfigModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class ProjectSection(_StrictConfigModel):
    project_id: StrictStr
    config_version: StrictStr = SCHEMA_VERSION
    execution_mode: ExecutionMode

    @field_validator("project_id")
    @classmethod
    def _check_project_id(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("config_version")
    @classmethod
    def _check_config_version(cls, value: str) -> str:
        return validate_protocol_version(
            value,
            field_name="config_version",
            supported_versions=(SCHEMA_VERSION,),
        )


class DatasetEvaluationSection(_StrictConfigModel):
    dataset_version: Literal["V2"] = DATASET_VERSION
    feature_schema_version: Literal["2.0"] = FEATURE_SCHEMA_VERSION
    feature_bundle: Literal["full_v2"] = FEATURE_BUNDLE
    preprocessing_profile: Literal["default_v2"] = PREPROCESSING_PROFILE
    evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    random_seed: StrictInt = RANDOM_SEED
    cv_folds: StrictInt = CV_FOLDS
    calibration_method: Literal["none"] = CALIBRATION_METHOD
    decision_threshold: StrictFloat = DECISION_THRESHOLD

    @field_validator("evaluation_protocol_version")
    @classmethod
    def _check_eval_protocol(cls, value: str) -> str:
        if value != EVALUATION_PROTOCOL_VERSION:
            raise ValueError(
                f"evaluation_protocol_version must equal {EVALUATION_PROTOCOL_VERSION!r}"
            )
        return value

    @field_validator("training_protocol_version")
    @classmethod
    def _check_train_protocol(cls, value: str) -> str:
        if value != TRAINING_PROTOCOL_VERSION:
            raise ValueError(
                f"training_protocol_version must equal {TRAINING_PROTOCOL_VERSION!r}"
            )
        return value

    @field_validator("random_seed")
    @classmethod
    def _check_seed(cls, value: int) -> int:
        return validate_strict_int(value, minimum=RANDOM_SEED, maximum=RANDOM_SEED)

    @field_validator("cv_folds")
    @classmethod
    def _check_folds(cls, value: int) -> int:
        return validate_strict_int(value, minimum=CV_FOLDS, maximum=CV_FOLDS)

    @field_validator("decision_threshold")
    @classmethod
    def _check_threshold(cls, value: float) -> float:
        checked = validate_finite_number(value)
        if checked != DECISION_THRESHOLD:
            raise ValueError(f"decision_threshold must equal {DECISION_THRESHOLD}")
        return checked


class OptimizationSection(_StrictConfigModel):
    objective: Literal["cv_metrics.auroc"] = OPTIMIZATION_OBJECTIVE
    direction: Literal["maximize"] = OPTIMIZATION_DIRECTION
    sampler: Literal["tpe"] = "tpe"
    sampler_seed: StrictInt = RANDOM_SEED
    startup_trials: StrictInt = Field(default=5, ge=1)
    sequential_only: Literal[True] = True
    supported_optimization_models: tuple[StrictStr, ...] = (
        "logistic_regression",
        "random_forest",
        "xgboost",
    )

    @field_validator("supported_optimization_models")
    @classmethod
    def _check_models(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("Duplicate model identifiers in supported_optimization_models")
        if frozenset(value) != OPTIMIZABLE_MODELS:
            raise ValueError(
                f"supported_optimization_models must match {sorted(OPTIMIZABLE_MODELS)}"
            )
        return value


class ExecutionBudgetSection(_StrictConfigModel):
    """Declared execution budget policy (enforced durably starting Phase 5+)."""

    dummy_baseline_runs: StrictInt = Field(default=1, ge=1, le=1)
    max_optimized_logical_experiments: StrictInt = Field(default=12, ge=1, le=12)
    max_additional_retries: StrictInt = Field(default=2, ge=0, le=2)
    max_total_trainer_invocations: StrictInt = Field(default=15, ge=1, le=15)
    max_attempts_per_logical_experiment: StrictInt = Field(
        default=MAX_ACTIVE_CAMPAIGN_ATTEMPT,
        ge=1,
        le=MAX_ACTIVE_CAMPAIGN_ATTEMPT,
    )
    max_consecutive_failed_logical_experiments: StrictInt = Field(default=3, ge=1, le=12)
    max_duplicate_proposals: StrictInt = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def _check_budget_consistency(self) -> ExecutionBudgetSection:
        expected_total = (
            self.dummy_baseline_runs
            + self.max_optimized_logical_experiments
            + self.max_additional_retries
        )
        if self.max_total_trainer_invocations != expected_total:
            raise ValueError(
                f"max_total_trainer_invocations ({self.max_total_trainer_invocations}) must equal "
                f"dummy_baseline_runs + max_optimized_logical_experiments + max_additional_retries ({expected_total})"
            )
        max_possible_retries = self.max_optimized_logical_experiments * (
            self.max_attempts_per_logical_experiment - 1
        )
        if self.max_additional_retries > max_possible_retries:
            raise ValueError(
                f"max_additional_retries ({self.max_additional_retries}) exceeds maximum "
                f"possible retries ({max_possible_retries}) given max_attempts_per_logical_experiment={self.max_attempts_per_logical_experiment}"
            )
        if self.max_consecutive_failed_logical_experiments > self.max_optimized_logical_experiments:
            raise ValueError(
                "max_consecutive_failed_logical_experiments cannot exceed max_optimized_logical_experiments"
            )
        return self


class ResourcePolicySection(_StrictConfigModel):
    """Declared resource limits (timeouts are provisional documentation until runtime enforcement)."""

    provisional_campaign_duration_minutes: StrictInt = Field(default=90, ge=1)
    provisional_per_training_duration_minutes: StrictInt = Field(default=10, ge=1)
    runtime_n_jobs: StrictInt = Field(
        default=INITIAL_TRUSTED_RUNTIME_N_JOBS,
        ge=1,
        le=ABSOLUTE_MAX_N_JOBS,
    )

    @model_validator(mode="after")
    def _check_durations(self) -> ResourcePolicySection:
        if (
            self.provisional_per_training_duration_minutes
            > self.provisional_campaign_duration_minutes
        ):
            raise ValueError(
                "provisional_per_training_duration_minutes cannot exceed campaign duration"
            )
        return self


class TrackingMode(str, Enum):
    """Approved Stage 12.1 tracking modes (no real MLflow or remote mode authorized)."""

    DISABLED = "disabled"
    IN_MEMORY_FAKE = "in_memory_fake"


class TrackingSection(_StrictConfigModel):
    mlflow_experiment_name: Literal["CKD_AGENT_LOOP_V2"] = "CKD_AGENT_LOOP_V2"
    enabled: StrictBool = False
    tracking_mode: TrackingMode = TrackingMode.DISABLED
    synthetic_experiment_namespace: Literal["CKD_AGENT_LOOP_V2_MOCK"] | None = None

    @model_validator(mode="after")
    def _check_tracking_semantics(self) -> TrackingSection:
        if not self.enabled:
            if self.tracking_mode != TrackingMode.DISABLED:
                raise ValueError(
                    "tracking_mode must be 'disabled' when tracking.enabled is false"
                )
            if self.synthetic_experiment_namespace is not None:
                raise ValueError(
                    "synthetic_experiment_namespace must be omitted/null when tracking is disabled"
                )
            return self

        if self.tracking_mode != TrackingMode.IN_MEMORY_FAKE:
            raise ValueError(
                "Stage 12.1 permits tracking.enabled=true only with tracking_mode='in_memory_fake'"
            )
        if self.synthetic_experiment_namespace != "CKD_AGENT_LOOP_V2_MOCK":
            raise ValueError(
                "tracking.enabled=true requires synthetic_experiment_namespace='CKD_AGENT_LOOP_V2_MOCK'"
            )
        return self


class JudgeSection(_StrictConfigModel):
    mode: Literal["mock_only"] = "mock_only"
    production_judge_available: Literal[False] = False
    final_evaluation_enabled: Literal[False] = False
    production_acceptance_thresholds_defined: Literal[False] = False


class AgentConfig(_StrictConfigModel):
    """Top-level typed Phase 3 Agent configuration."""

    project: ProjectSection
    dataset_and_evaluation: DatasetEvaluationSection
    optimization: OptimizationSection
    execution_budget: ExecutionBudgetSection
    resource_policy: ResourcePolicySection
    tracking: TrackingSection
    judge: JudgeSection

    @model_validator(mode="after")
    def _check_tracking_execution_mode(self) -> AgentConfig:
        if self.tracking.enabled and self.project.execution_mode != ExecutionMode.MOCK:
            raise ValueError(
                "Synthetic tracking may only be enabled when project.execution_mode is 'mock'"
            )
        return self


class _DuplicateKeyCheckingLoader(yaml.SafeLoader):
    """SafeLoader subclass that rejects duplicate keys within YAML mappings."""


def _construct_unique_mapping(
    loader: yaml.SafeLoader,
    node: yaml.nodes.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str):
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"expected string key, got {type(key).__name__}",
                key_node.start_mark,
            )
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate YAML key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_DuplicateKeyCheckingLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def load_agent_config(path: Path | str) -> AgentConfig:
    """Safely load and strictly validate AgentConfig from a YAML file without import-time I/O."""

    config_path = Path(path)
    if not config_path.is_file():
        raise AgentConfigurationError("Agent configuration file does not exist or is not a file")

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        raw_data = yaml.load(raw_text, Loader=_DuplicateKeyCheckingLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise AgentConfigurationError(f"Failed to parse YAML configuration: {type(exc).__name__}") from exc

    if type(raw_data) is not dict:
        raise AgentConfigurationError("Agent configuration root must be a YAML mapping")

    try:
        return AgentConfig.model_validate(raw_data)
    except (ValidationError, ValueError) as exc:
        raise AgentConfigurationError(f"Agent configuration validation failed: {exc}") from exc


def ensure_execution_mode_supported(
    config: AgentConfig,
    *,
    trainer: Any | None = None,
    judge: Any | None = None,
) -> None:
    """Fail closed whenever production execution mode is requested in Phase 3-4.

    Refuses both missing production adapters and mistakenly supplied mock adapters
    (zero silent mock fallback).
    """

    if not isinstance(config, AgentConfig):
        raise AgentConfigurationError("config must be a validated AgentConfig instance")

    config = AgentConfig.model_validate(config.model_dump())
    if config.project.execution_mode == ExecutionMode.PRODUCTION:
        detail = (
            "no production Trainer/Judge adapters provided"
            if trainer is None or judge is None
            else "mock or unverified adapters cannot be substituted for production execution"
        )
        raise ProductionModeUnsupportedError(
            f"Execution mode 'production' is not operational in Phase 3-4 ({detail}); fail closed without mock fallback."
        )
