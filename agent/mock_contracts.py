"""Provisional mock-only Judge and single-candidate execution outcome contracts.

NOTE: These types are strictly scoped to Phase 3-4 mock-first development inside
`agent/` and are NOT authoritative Member 3 Judge schemas.
"""

from __future__ import annotations

from enum import Enum
import hashlib
from types import MappingProxyType
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator

from shared.constants import EVALUATION_PROTOCOL_VERSION, TRAINING_PROTOCOL_VERSION
from shared.hyperparameters import ABSOLUTE_MAX_N_JOBS, validate_runtime_n_jobs
from shared.schemas import (
    ArtifactProvenance,
    CVSummary,
    CandidateExecutionStatus,
    CandidateResult,
    ExperimentRequest,
    MetricsReport,
    ModelType,
    StructuredError,
)
from shared.validators import validate_attempt, validate_finite_number, validate_identifier, validate_sha256


class _StrictMockModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )


class MockJudgeVerdict(str, Enum):
    """Provisional mock-only verdict categories (never authoritative clinical verdicts)."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class MockScenario(str, Enum):
    """Deterministic synthetic execution scenarios for Phase 4 verification."""

    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    TRAINER_FAILURE = "trainer_failure"
    TRANSIENT_TRAINING_FAILURE = "transient_training_failure"
    UNDEFINED_AUROC = "undefined_auroc"
    INVALID_IDENTITY = "invalid_identity"
    UNEXPECTED_EXCEPTION = "unexpected_exception"


class AgentEventType(str, Enum):
    """Agent-local in-memory workflow lifecycle events."""

    REQUEST_VALIDATED = "REQUEST_VALIDATED"
    TRAINER_STARTED = "TRAINER_STARTED"
    TRAINER_COMPLETED = "TRAINER_COMPLETED"
    CANDIDATE_VALIDATED = "CANDIDATE_VALIDATED"
    MOCK_JUDGE_STARTED = "MOCK_JUDGE_STARTED"
    MOCK_JUDGE_COMPLETED = "MOCK_JUDGE_COMPLETED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"


class ExecutionOutcomeStatus(str, Enum):
    """Terminal synthetic controller execution status."""

    SYNTHETIC_EVALUATION_COMPLETED = "SYNTHETIC_EVALUATION_COMPLETED"
    TRAINER_FAILED = "TRAINER_FAILED"
    INVALID_TRAINER_RESPONSE = "INVALID_TRAINER_RESPONSE"
    JUDGE_FAILED = "JUDGE_FAILED"
    INVALID_JUDGE_RESPONSE = "INVALID_JUDGE_RESPONSE"
    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_PRODUCTION_MODE = "UNSUPPORTED_PRODUCTION_MODE"


class MockJudgeRequest(_StrictMockModel):
    """Provisional mock Judge evaluation input constructed strictly from validated evidence."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    final_evaluation_requested: Literal[False] = False
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    model_type: ModelType
    candidate_status: Literal["SUCCESS"] = "SUCCESS"
    optimization_score: StrictFloat | None = None
    cv_metrics: MetricsReport
    cv_summary: CVSummary
    artifact_uri: StrictStr
    provenance_sha256: StrictStr
    warnings: tuple[StrictStr, ...] = ()

    @field_validator("campaign_id", "experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("provenance_sha256")
    @classmethod
    def _check_hash(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("optimization_score")
    @classmethod
    def _check_score(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


class MockJudgeFeedback(_StrictMockModel):
    """Provisional mock-only Judge feedback explicitly carrying synthetic safeguards."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    independent_production_approval: Literal[False] = False
    final_evaluation_performed: Literal[False] = False
    campaign_id: StrictStr
    experiment_id: StrictStr
    attempt: StrictInt = Field(ge=1)
    artifact_id: StrictStr
    candidate_result_reference: StrictStr
    verdict: MockJudgeVerdict
    mock_feedback_codes: tuple[StrictStr, ...] = Field(min_length=1)
    message: StrictStr = Field(min_length=1, max_length=500)

    @field_validator("campaign_id", "experiment_id", "artifact_id")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_attempt(cls, value: int) -> int:
        return validate_attempt(value)

    @field_validator("mock_feedback_codes")
    @classmethod
    def _check_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for code in value:
            if not code.startswith("MOCK_"):
                raise ValueError("Mock feedback codes must carry explicit 'MOCK_' prefix")
        return value


class ExecutionEvent(_StrictMockModel):
    """Immutable in-memory execution audit event."""

    sequence: StrictInt = Field(ge=1)
    event_type: AgentEventType
    message: StrictStr = Field(min_length=1, max_length=300)


class MockExecutionResult(_StrictMockModel):
    """Typed Phase 4 single-candidate synthetic execution outcome."""

    execution_mode: Literal["mock"] = "mock"
    synthetic: Literal[True] = True
    validated_identity: StrictBool = True
    campaign_id: StrictStr | None = None
    experiment_id: StrictStr | None = None
    attempt: StrictInt | None = Field(default=None, ge=1)
    execution_status: ExecutionOutcomeStatus
    trainer_status: CandidateExecutionStatus | None = None
    candidate_result: CandidateResult | None = None
    mock_judge_feedback: MockJudgeFeedback | None = None
    objective_value: StrictFloat | None = None
    trainer_invocation_count: StrictInt = Field(ge=0)
    judge_invocation_count: StrictInt = Field(ge=0, le=1)
    final_evaluation_performed: Literal[False] = False
    production_approved: Literal[False] = False
    error_details: StructuredError | None = None
    events: tuple[ExecutionEvent, ...] = ()

    @field_validator("campaign_id", "experiment_id")
    @classmethod
    def _check_optional_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_identifier(value)

    @field_validator("attempt")
    @classmethod
    def _check_optional_attempt(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_attempt(value)

    @field_validator("objective_value")
    @classmethod
    def _check_objective(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return validate_finite_number(value, minimum=0.0, maximum=1.0)


SYNTHETIC_DEV_PATIENT_COUNT = 250
SYNTHETIC_DEV_SAMPLE_COUNT = 500
SYNTHETIC_DATASET_SHA256 = hashlib.sha256(
    b'{"fixture_role":"synthetic_v2_dataset_placeholder","version":"V2"}'
).hexdigest()
SYNTHETIC_SPLIT_MANIFEST_SHA256 = hashlib.sha256(
    b'{"cv_folds":5,"dataset_version":"V2","fixture_role":"synthetic_test_only","random_seed":42}'
).hexdigest()


class SyntheticRuntimeFacts(_StrictMockModel):
    """Independent synthetic runtime facts not derived from CandidateResult.

    NOTE: Synthetic mock fixture configuration only; does not represent actual
    V2 dataset row counts or production TrainingRuntimeContext facts.
    """

    synthetic: Literal[True] = True
    dataset_fingerprint: StrictStr = SYNTHETIC_DATASET_SHA256
    split_manifest_id: StrictStr = SYNTHETIC_SPLIT_MANIFEST_SHA256
    expected_development_sample_count: StrictInt = Field(
        default=SYNTHETIC_DEV_SAMPLE_COUNT,
        ge=5,
    )
    expected_development_patient_count: StrictInt = Field(
        default=SYNTHETIC_DEV_PATIENT_COUNT,
        ge=5,
    )
    expected_evaluation_protocol_version: StrictStr = EVALUATION_PROTOCOL_VERSION
    expected_training_protocol_version: StrictStr = TRAINING_PROTOCOL_VERSION
    trusted_n_jobs: StrictInt | None = None

    @field_validator("dataset_fingerprint", "split_manifest_id")
    @classmethod
    def _check_digests(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("trusted_n_jobs")
    @classmethod
    def _check_trusted_n_jobs(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return validate_runtime_n_jobs(value, maximum=ABSOLUTE_MAX_N_JOBS)


@runtime_checkable
class MockProvenanceProvider(Protocol):
    """Optional mock-only protocol exposing synthetic provenance without altering CandidateResult."""

    def get_last_provenance(self, request: ExperimentRequest) -> ArtifactProvenance | None:
        ...


def make_synthetic_placeholder_notice() -> MappingProxyType[str, str]:
    """Read-only descriptor explaining synthetic artifact placeholder semantics."""

    return MappingProxyType({
        "kind": "SYNTHETIC_FIXTURE_METADATA_ONLY",
        "real_model_binary_written": "false",
    })
