"""Single-candidate Agent controller implementing the Phase 4 mock vertical slice."""

from __future__ import annotations

import hashlib
from typing import Any

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import ProductionModeUnsupportedError, sanitize_exception_message
from agent.interfaces import MockJudgePort, TrainerPort
from agent.mock_contracts import (
    AgentEventType,
    ExecutionEvent,
    ExecutionOutcomeStatus,
    MockExecutionResult,
    MockJudgeFeedback,
    MockJudgeRequest,
    MockProvenanceProvider,
    SyntheticRuntimeFacts,
)
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import (
    ArtifactProvenance,
    CandidateExecutionStatus,
    CandidateResult,
    ErrorCode,
    ErrorStage,
    ExperimentRequest,
    StructuredError,
    revalidate_artifact_provenance,
    revalidate_candidate_result,
    revalidate_experiment_request,
    serialize_canonical_json,
    validate_production_candidate_acceptance,
    validate_request_result_binding,
)
from shared.validators import validate_attempt, validate_identifier


class _ConfigTrustedRuntimeContext:
    """Adapter exposing configured runtime & independent synthetic facts for binding."""

    def __init__(self, config: AgentConfig, *, runtime_facts: SyntheticRuntimeFacts) -> None:
        effective_n_jobs = (
            runtime_facts.trusted_n_jobs
            if runtime_facts.trusted_n_jobs is not None
            else config.resource_policy.runtime_n_jobs
        )
        self.trusted_n_jobs = effective_n_jobs
        self.max_allowed_n_jobs = config.resource_policy.runtime_n_jobs
        self.trusted_development_patient_count = runtime_facts.expected_development_patient_count
        self.trusted_development_sample_count = runtime_facts.expected_development_sample_count
        self.allow_validation_holdout_scoring = False
        self.dataset_version = config.dataset_and_evaluation.dataset_version
        self.dataset_fingerprint = runtime_facts.dataset_fingerprint
        self.split_manifest_id = runtime_facts.split_manifest_id
        self.feature_schema_version = config.dataset_and_evaluation.feature_schema_version
        self.feature_bundle = config.dataset_and_evaluation.feature_bundle
        self.preprocessing_profile = config.dataset_and_evaluation.preprocessing_profile
        self.calibration_method = config.dataset_and_evaluation.calibration_method
        self.decision_threshold = config.dataset_and_evaluation.decision_threshold
        self.random_seed = config.dataset_and_evaluation.random_seed
        self.cv_folds = config.dataset_and_evaluation.cv_folds
        self.evaluation_protocol_version = runtime_facts.expected_evaluation_protocol_version
        self.training_protocol_version = runtime_facts.expected_training_protocol_version


def _safe_error(
    *,
    code: ErrorCode,
    stage: ErrorStage,
    message: str,
    retryable: bool,
    detail_code: str,
) -> StructuredError:
    return StructuredError(
        error_code=code,
        stage=stage,
        message=message,
        retryable=retryable,
        safe_context={"error_detail_code": detail_code},
    )


def _safe_extract_valid_id(request: Any, attr: str) -> str | None:
    try:
        raw = getattr(request, attr, None)
        return validate_identifier(raw) if raw is not None else None
    except Exception:
        return None


def _safe_extract_valid_attempt(request: Any) -> int | None:
    try:
        raw = getattr(request, "attempt", None)
        return validate_attempt(raw) if raw is not None else None
    except Exception:
        return None


class AgentController:
    """Single-candidate synthetic orchestration controller (no optimization or retries)."""

    def __init__(
        self,
        config: AgentConfig,
        trainer: TrainerPort,
        judge: MockJudgePort | None = None,
        *,
        runtime_facts: SyntheticRuntimeFacts | None = None,
    ) -> None:
        ensure_execution_mode_supported(config, trainer=trainer, judge=judge)
        self.config = config
        self.trainer = trainer
        self.judge = judge
        facts = (
            SyntheticRuntimeFacts()
            if runtime_facts is None
            else SyntheticRuntimeFacts.model_validate(runtime_facts.model_dump())
        )
        if (
            facts.trusted_n_jobs is not None
            and facts.trusted_n_jobs != config.resource_policy.runtime_n_jobs
        ):
            raise ValueError(
                "SyntheticRuntimeFacts.trusted_n_jobs conflicts with AgentConfig.resource_policy.runtime_n_jobs"
            )
        self.runtime_facts = facts

    def run_single_candidate(
        self,
        request: ExperimentRequest,
        *,
        skip_mock_judge: bool = False,
    ) -> MockExecutionResult:
        """Execute a single synthetic candidate without automatic retries or optimization.

        When `skip_mock_judge=True`, completes after candidate & lineage validation without
        invoking MockJudgePort (used by Phase 7 scientific optimization so empirical Judge
        feedback stays isolated from Optuna).
        """

        events: list[ExecutionEvent] = []

        def emit(event_type: AgentEventType, message: str) -> None:
            events.append(
                ExecutionEvent(
                    sequence=len(events) + 1,
                    event_type=event_type,
                    message=message,
                )
            )

        safe_campaign = _safe_extract_valid_id(request, "campaign_id")
        safe_exp = _safe_extract_valid_id(request, "experiment_id")
        safe_attempt = _safe_extract_valid_attempt(request)
        id_present = (
            safe_campaign is not None
            and safe_exp is not None
            and safe_attempt is not None
        )

        # 1. Execution mode & configuration checks before touching dependencies
        try:
            ensure_execution_mode_supported(self.config, trainer=self.trainer, judge=self.judge)
        except ProductionModeUnsupportedError as exc:
            emit(AgentEventType.EXECUTION_FAILED, "Production mode rejected fail-closed.")
            return MockExecutionResult(
                validated_identity=id_present,
                campaign_id=safe_campaign,
                experiment_id=safe_exp,
                attempt=safe_attempt,
                execution_status=ExecutionOutcomeStatus.UNSUPPORTED_PRODUCTION_MODE,
                trainer_invocation_count=0,
                judge_invocation_count=0,
                error_details=_safe_error(
                    code=ErrorCode.INTERNAL_ERROR,
                    stage=ErrorStage.CONFIGURATION,
                    message=sanitize_exception_message(exc, context_label="Mode check"),
                    retryable=False,
                    detail_code="UNSUPPORTED_PRODUCTION_MODE",
                ),
                events=tuple(events),
            )

        # 2-4. Revalidate request + config agreement + runtime_facts + active search policy BEFORE Trainer call
        try:
            if not isinstance(request, ExperimentRequest):
                raise TypeError("request must be an ExperimentRequest instance")
            req = revalidate_experiment_request(request)
            if (
                req.evaluation_protocol_version
                != self.config.dataset_and_evaluation.evaluation_protocol_version
                or req.evaluation_protocol_version
                != self.runtime_facts.expected_evaluation_protocol_version
                or req.random_seed != self.config.dataset_and_evaluation.random_seed
                or req.cv_folds != self.config.dataset_and_evaluation.cv_folds
                or req.dataset_fingerprint != self.runtime_facts.dataset_fingerprint
                or req.split_manifest_id != self.runtime_facts.split_manifest_id
            ):
                raise ValueError(
                    "ExperimentRequest conflicts with AgentConfig or expected synthetic runtime facts"
                )
            if (
                req.model_type.value != "dummy_prior"
                and req.model_type.value
                not in self.config.optimization.supported_optimization_models
            ):
                raise ValueError(f"Model {req.model_type.value!r} not enabled in optimization config")
            if req.attempt > self.config.execution_budget.max_attempts_per_logical_experiment:
                raise ValueError("ExperimentRequest.attempt exceeds active campaign attempt limit")
            validate_initial_agent_search_parameters(
                req.model_type.value,
                dict(req.hyperparameters),
                require_complete=True,
            )
            emit(AgentEventType.REQUEST_VALIDATED, "Validated request and active search policy.")
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "Request validation rejected before Trainer.")
            return MockExecutionResult(
                validated_identity=id_present,
                campaign_id=safe_campaign,
                experiment_id=safe_exp,
                attempt=safe_attempt,
                execution_status=ExecutionOutcomeStatus.INVALID_REQUEST,
                trainer_invocation_count=0,
                judge_invocation_count=0,
                error_details=_safe_error(
                    code=ErrorCode.INVALID_REQUEST,
                    stage=ErrorStage.REQUEST_VALIDATION,
                    message=sanitize_exception_message(exc, context_label="Request validation"),
                    retryable=False,
                    detail_code="INVALID_AGENT_REQUEST",
                ),
                events=tuple(events),
            )

        # 5. Invoke injected Trainer exactly once
        trainer_invocations = 0
        emit(AgentEventType.TRAINER_STARTED, f"Invoking TrainerPort for {req.model_type.value}.")
        try:
            trainer_invocations = 1
            raw_result = self.trainer.train_candidate(req)
            emit(AgentEventType.TRAINER_COMPLETED, "TrainerPort invocation returned.")
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "TrainerPort raised an unexpected error.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=0,
                error_details=_safe_error(
                    code=ErrorCode.TRAINING_FAILED,
                    stage=ErrorStage.TRAINING,
                    message=sanitize_exception_message(exc, context_label="Trainer invocation"),
                    retryable=False,
                    detail_code="TRAINER_EXCEPTION",
                ),
                events=tuple(events),
            )

        # 6-7. Revalidate CandidateResult & basic identity binding
        runtime_ctx = _ConfigTrustedRuntimeContext(
            self.config,
            runtime_facts=self.runtime_facts,
        )
        try:
            if not isinstance(raw_result, CandidateResult):
                raise TypeError("TrainerPort must return a CandidateResult instance")
            res = revalidate_candidate_result(raw_result)
            validate_request_result_binding(
                req,
                res,
                provenance=None,
                runtime_context=runtime_ctx,
            )
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "CandidateResult validation or binding failed.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=0,
                error_details=_safe_error(
                    code=ErrorCode.INVALID_REQUEST,
                    stage=ErrorStage.EVALUATION,
                    message=sanitize_exception_message(exc, context_label="Candidate validation"),
                    retryable=False,
                    detail_code="INVALID_CANDIDATE_RESULT",
                ),
                events=tuple(events),
            )

        # 8. Stop appropriately for FAILED Trainer results (never invoke Judge)
        if res.status == CandidateExecutionStatus.FAILED:
            emit(AgentEventType.CANDIDATE_VALIDATED, "Validated structured FAILED CandidateResult.")
            emit(AgentEventType.EXECUTION_FAILED, "Stopped before MockJudge on Trainer FAILED result.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.TRAINER_FAILED,
                trainer_status=res.status,
                candidate_result=res,
                objective_value=None,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=0,
                error_details=res.error_details,
                events=tuple(events),
            )

        # 9. Retrieve & validate synthetic provenance inside controlled boundary (M2-FND-001 & M2-FND-002)
        try:
            if not isinstance(self.trainer, MockProvenanceProvider):
                raise TypeError("Trainer does not implement MockProvenanceProvider")
            raw_prov = self.trainer.get_last_provenance(req)
            if raw_prov is None:
                raise ValueError("Missing ArtifactProvenance for SUCCESS CandidateResult")
            if not isinstance(raw_prov, ArtifactProvenance):
                raise TypeError("Provenance provider must return an ArtifactProvenance instance")
            provenance = revalidate_artifact_provenance(raw_prov)
            assert res.artifact_manifest is not None
            computed_prov_sha = hashlib.sha256(
                serialize_canonical_json(provenance).encode("utf-8")
            ).hexdigest()
            if computed_prov_sha != res.artifact_manifest.provenance_sha256:
                raise ValueError(
                    "ArtifactProvenance SHA-256 digest does not match ArtifactManifest.provenance_sha256"
                )
            validate_production_candidate_acceptance(
                req,
                res,
                provenance=provenance,
                runtime_context=runtime_ctx,
            )
            emit(AgentEventType.CANDIDATE_VALIDATED, "Validated synthetic SUCCESS candidate lineage.")
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "Synthetic provenance or acceptance validation failed.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE,
                trainer_status=res.status,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=0,
                error_details=_safe_error(
                    code=ErrorCode.ARTIFACT_FAILED,
                    stage=ErrorStage.EVALUATION,
                    message=sanitize_exception_message(exc, context_label="Provenance validation"),
                    retryable=False,
                    detail_code="PROVENANCE_VALIDATION_FAILED",
                ),
                events=tuple(events),
            )

        # 10-12. If Judge evaluation is skipped (Phase 7 optimization path), stop cleanly here
        if skip_mock_judge:
            emit(
                AgentEventType.EXECUTION_COMPLETED,
                "Synthetic candidate validated cleanly without invoking MockJudgePort.",
            )
            return MockExecutionResult(
                execution_mode="mock",
                synthetic=True,
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED,
                trainer_status=res.status,
                candidate_result=res,
                mock_judge_feedback=None,
                objective_value=res.optimization_score,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=0,
                final_evaluation_performed=False,
                production_approved=False,
                error_details=None,
                events=tuple(events),
            )

        assert res.artifact_manifest is not None
        assert res.cv_metrics is not None
        assert res.cv_summary is not None
        judge_req = MockJudgeRequest(
            execution_mode="mock",
            synthetic=True,
            final_evaluation_requested=False,
            campaign_id=res.campaign_id,
            experiment_id=res.experiment_id,
            attempt=res.attempt,
            artifact_id=res.artifact_manifest.artifact_id,
            model_type=res.model_type,
            candidate_status="SUCCESS",
            optimization_score=res.optimization_score,
            cv_metrics=res.cv_metrics,
            cv_summary=res.cv_summary,
            artifact_uri=res.artifact_manifest.artifact_uri,
            provenance_sha256=res.artifact_manifest.provenance_sha256,
            warnings=res.warnings,
        )

        judge_invocations = 0
        emit(AgentEventType.MOCK_JUDGE_STARTED, "Invoking MockJudgePort.")
        try:
            if self.judge is None:
                raise RuntimeError("MockJudgePort is not configured")
            judge_invocations = 1
            raw_feedback = self.judge.evaluate_candidate(judge_req)
            emit(AgentEventType.MOCK_JUDGE_COMPLETED, "MockJudgePort invocation returned.")
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "MockJudgePort raised an unexpected error.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.JUDGE_FAILED,
                trainer_status=res.status,
                candidate_result=res,
                objective_value=res.optimization_score,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=judge_invocations,
                error_details=_safe_error(
                    code=ErrorCode.INTERNAL_ERROR,
                    stage=ErrorStage.INTERNAL,
                    message=sanitize_exception_message(exc, context_label="Judge invocation"),
                    retryable=False,
                    detail_code="MOCK_JUDGE_EXCEPTION",
                ),
                events=tuple(events),
            )

        # 13. Validate MockJudgeFeedback identity and mock safeguards
        try:
            if not isinstance(raw_feedback, MockJudgeFeedback):
                raise TypeError("MockJudgePort must return MockJudgeFeedback")
            feedback = MockJudgeFeedback.model_validate(raw_feedback.model_dump())
            if (
                feedback.campaign_id != req.campaign_id
                or feedback.experiment_id != req.experiment_id
                or feedback.attempt != req.attempt
                or feedback.artifact_id != res.artifact_manifest.artifact_id
            ):
                raise ValueError("MockJudgeFeedback identity does not match CandidateResult")
        except Exception as exc:
            emit(AgentEventType.EXECUTION_FAILED, "MockJudgeFeedback validation failed.")
            return MockExecutionResult(
                validated_identity=True,
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                execution_status=ExecutionOutcomeStatus.INVALID_JUDGE_RESPONSE,
                trainer_status=res.status,
                candidate_result=res,
                objective_value=res.optimization_score,
                trainer_invocation_count=trainer_invocations,
                judge_invocation_count=judge_invocations,
                error_details=_safe_error(
                    code=ErrorCode.EVALUATION_FAILED,
                    stage=ErrorStage.EVALUATION,
                    message=sanitize_exception_message(exc, context_label="Judge validation"),
                    retryable=False,
                    detail_code="INVALID_JUDGE_RESPONSE",
                ),
                events=tuple(events),
            )

        # 14-15. Return typed synthetic execution outcome
        emit(
            AgentEventType.EXECUTION_COMPLETED,
            f"Synthetic single-candidate execution completed ({feedback.verdict.value}).",
        )
        return MockExecutionResult(
            execution_mode="mock",
            synthetic=True,
            validated_identity=True,
            campaign_id=req.campaign_id,
            experiment_id=req.experiment_id,
            attempt=req.attempt,
            execution_status=ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED,
            trainer_status=res.status,
            candidate_result=res,
            mock_judge_feedback=feedback,
            objective_value=res.optimization_score,
            trainer_invocation_count=trainer_invocations,
            judge_invocation_count=judge_invocations,
            final_evaluation_performed=False,
            production_approved=False,
            error_details=None,
            events=tuple(events),
        )
