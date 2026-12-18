"""Persistence-aware orchestration integrating CampaignRegistry with AgentController."""

from __future__ import annotations

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.controller import AgentController
from agent.errors import (
    BudgetExhaustedError,
    DuplicateProposalError,
    PersistenceError,
    ProductionModeUnsupportedError,
    ReconciliationRequiredError,
    RetryNotEligibleError,
    SequentialExecutionError,
    sanitize_exception_message,
)
from agent.mock_contracts import ExecutionOutcomeStatus
from agent.registry import CampaignRegistry
from agent.registry_models import PersistentExecutionResult
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import (
    ErrorCode,
    ErrorStage,
    ExperimentRequest,
    StructuredError,
    revalidate_experiment_request,
)
from shared.validators import validate_attempt, validate_identifier


def _err(
    code: ErrorCode,
    stage: ErrorStage,
    message: str,
    detail_code: str,
    *,
    retryable: bool = False,
) -> StructuredError:
    return StructuredError(
        error_code=code,
        stage=stage,
        message=message,
        retryable=retryable,
        safe_context={"error_detail_code": detail_code},
    )


class PersistentAgentController:
    """Single-candidate persistent controller preserving Phase 4 controller logic without locks across calls."""

    def __init__(
        self,
        config: AgentConfig,
        registry: CampaignRegistry,
        controller: AgentController,
    ) -> None:
        ensure_execution_mode_supported(
            config,
            trainer=controller.trainer,
            judge=controller.judge,
        )
        self.config = config
        self.registry = registry
        self.controller = controller

    def execute(
        self,
        request: ExperimentRequest,
        *,
        skip_mock_judge: bool = False,
    ) -> PersistentExecutionResult:
        """Reserve execution atomically, run single-candidate controller outside transactions, and persist outcome."""

        # Safe pre-validation identity extraction (M2-FND-003)
        try:
            safe_cid = (
                validate_identifier(getattr(request, "campaign_id", None))
                if getattr(request, "campaign_id", None) is not None
                else None
            )
        except Exception:
            safe_cid = None
        try:
            safe_eid = (
                validate_identifier(getattr(request, "experiment_id", None))
                if getattr(request, "experiment_id", None) is not None
                else None
            )
        except Exception:
            safe_eid = None
        try:
            safe_att = (
                validate_attempt(getattr(request, "attempt", None))
                if getattr(request, "attempt", None) is not None
                else None
            )
        except Exception:
            safe_att = None
        try:
            safe_rid = validate_identifier(getattr(request, "run_id", None))
        except Exception:
            safe_rid = "invalid-run-id"

        # 1. Execution mode fail-closed check before touching registry or Trainer
        try:
            ensure_execution_mode_supported(
                self.config,
                trainer=self.controller.trainer,
                judge=self.controller.judge,
            )
        except ProductionModeUnsupportedError as exc:
            return PersistentExecutionResult(
                campaign_id=safe_cid,
                experiment_id=safe_eid,
                attempt=safe_att,
                run_id=safe_rid,
                execution_status=ExecutionOutcomeStatus.UNSUPPORTED_PRODUCTION_MODE,
                trainer_invocation_count=0,
                judge_invocation_count=0,
                error_details=_err(
                    ErrorCode.INTERNAL_ERROR,
                    ErrorStage.CONFIGURATION,
                    sanitize_exception_message(exc, context_label="Mode check"),
                    "UNSUPPORTED_PRODUCTION_MODE",
                ),
            )

        # 2-3. Revalidate request & active search policy BEFORE reserving budget
        try:
            if not isinstance(request, ExperimentRequest):
                raise TypeError("request must be an ExperimentRequest instance")
            req = revalidate_experiment_request(request)
            validate_initial_agent_search_parameters(
                req.model_type.value,
                dict(req.hyperparameters),
                require_complete=True,
            )
            facts = self.controller.runtime_facts
            if (
                req.dataset_fingerprint != facts.dataset_fingerprint
                or req.split_manifest_id != facts.split_manifest_id
                or req.evaluation_protocol_version != facts.expected_evaluation_protocol_version
            ):
                raise ValueError("Request conflicts with expected synthetic runtime facts")
        except Exception as exc:
            return PersistentExecutionResult(
                campaign_id=safe_cid,
                experiment_id=safe_eid,
                attempt=safe_att,
                run_id=safe_rid,
                execution_status=ExecutionOutcomeStatus.INVALID_REQUEST,
                trainer_invocation_count=0,
                judge_invocation_count=0,
                error_details=_err(
                    ErrorCode.INVALID_REQUEST,
                    ErrorStage.REQUEST_VALIDATION,
                    sanitize_exception_message(exc, context_label="Request pre-validation"),
                    "INVALID_AGENT_REQUEST",
                ),
            )

        # 4-5. Reserve execution atomically in SQLite (commits duplicate accounting if duplicate)
        try:
            reservation = self.registry.reserve_execution(req, run_id=req.run_id)
        except DuplicateProposalError as exc:
            try:
                snap = self.registry.get_budget_snapshot(req.campaign_id)
            except Exception:
                snap = None
            return PersistentExecutionResult(
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                run_id=req.run_id,
                execution_status="DUPLICATE_REJECTED",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                budget_snapshot=snap,
                error_details=_err(
                    ErrorCode.INVALID_REQUEST,
                    ErrorStage.CONFIGURATION,
                    sanitize_exception_message(exc, context_label="Duplicate check"),
                    "DUPLICATE_PROPOSAL",
                ),
            )
        except (BudgetExhaustedError, SequentialExecutionError, ReconciliationRequiredError, RetryNotEligibleError) as exc:
            try:
                snap = self.registry.get_budget_snapshot(req.campaign_id)
            except Exception:
                snap = None
            reconcile_flag = isinstance(exc, (ReconciliationRequiredError, SequentialExecutionError))
            return PersistentExecutionResult(
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                run_id=req.run_id,
                execution_status="BUDGET_REJECTED",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                reconciliation_required=reconcile_flag,
                budget_snapshot=snap,
                error_details=_err(
                    ErrorCode.INVALID_REQUEST,
                    ErrorStage.CONFIGURATION,
                    sanitize_exception_message(exc, context_label="Policy/budget check"),
                    exc.error_code,
                ),
            )
        except Exception as exc:
            return PersistentExecutionResult(
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                run_id=req.run_id,
                execution_status="PERSISTENCE_FAILED",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                error_details=_err(
                    ErrorCode.INTERNAL_ERROR,
                    ErrorStage.CONFIGURATION,
                    sanitize_exception_message(exc, context_label="Reservation"),
                    "RESERVATION_FAILED",
                ),
            )

        # 6-7. Claim reservation exclusively & transition attempt to RUNNING (transaction closed BEFORE Trainer call)
        try:
            self.registry.claim_and_mark_running(
                reservation.reservation_id,
                run_id=req.run_id,
            )
        except Exception as exc:
            return PersistentExecutionResult(
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                run_id=req.run_id,
                reservation_id=reservation.reservation_id,
                execution_status="PERSISTENCE_FAILED",
                trainer_invocation_count=0,
                judge_invocation_count=0,
                reconciliation_required=True,
                error_details=_err(
                    ErrorCode.INTERNAL_ERROR,
                    ErrorStage.CONFIGURATION,
                    sanitize_exception_message(exc, context_label="Claim attempt"),
                    "CLAIM_FAILED",
                ),
            )

        # 8-9. Invoke single-candidate vertical slice outside any SQLite transaction
        outcome = self.controller.run_single_candidate(
            req,
            skip_mock_judge=skip_mock_judge,
        )

        # 10-14. Persist outcome transactionally; if result persistence fails, mark RECONCILIATION_REQUIRED
        try:
            return self.registry.record_execution_outcome(
                reservation.reservation_id,
                run_id=req.run_id,
                execution_result=outcome,
            )
        except Exception as exc:
            err_msg = sanitize_exception_message(exc, context_label="Outcome persistence")
            try:
                self.registry.mark_uncertain_persistence_failure(
                    reservation.reservation_id,
                    reason=err_msg,
                )
            except Exception:
                pass
            return PersistentExecutionResult(
                campaign_id=req.campaign_id,
                experiment_id=req.experiment_id,
                attempt=req.attempt,
                run_id=req.run_id,
                reservation_id=reservation.reservation_id,
                execution_status="PERSISTENCE_FAILED",
                trainer_status=outcome.trainer_status,
                mock_judge_verdict=(
                    outcome.mock_judge_feedback.verdict
                    if outcome.mock_judge_feedback is not None
                    else None
                ),
                objective_value=outcome.objective_value,
                trainer_invocation_count=outcome.trainer_invocation_count,
                judge_invocation_count=outcome.judge_invocation_count,
                reconciliation_required=True,
                error_details=_err(
                    ErrorCode.INTERNAL_ERROR,
                    ErrorStage.INTERNAL,
                    err_msg,
                    "OUTCOME_PERSISTENCE_FAILED",
                ),
                events=outcome.events,
            )
