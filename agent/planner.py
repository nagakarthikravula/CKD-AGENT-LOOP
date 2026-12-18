"""Phase 6 ExperimentPlanner constructing validated, immutable-policy ExperimentRequest objects."""

from __future__ import annotations

from typing import Any, Mapping

from agent.budget import classify_prior_attempt_for_retry
from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.errors import (
    BudgetExhaustedError,
    PersistenceError,
    ReconciliationRequiredError,
    RetryNotEligibleError,
    SequentialExecutionError,
)
from agent.mock_contracts import SyntheticRuntimeFacts
from agent.planner_models import (
    ExperimentProposal,
    ProposalReasonCode,
    ProposalSource,
)
from agent.registry import CampaignRegistry
from agent.registry_models import (
    CampaignState,
    ExperimentCategory,
    LogicalExperimentState,
    RetryClassification,
)
from agent.search_space import OPTUNA_MODEL_SHORT_CODES
from agent.signatures import canonicalize_active_hyperparameters, compute_experiment_signature
from shared.constants import SCHEMA_VERSION
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import ExperimentRequest, revalidate_experiment_request
from shared.validators import validate_identifier


def make_baseline_experiment_id() -> str:
    return "exp-baseline-dummy-001"


def make_optuna_experiment_id(model_type: str, optuna_trial_number: int) -> str:
    short = OPTUNA_MODEL_SHORT_CODES.get(model_type)
    if short is None or model_type == "dummy_prior":
        raise ValueError(f"Model {model_type!r} cannot generate an Optuna experiment identifier")
    return validate_identifier(f"exp-opt-{short}-t{int(optuna_trial_number):04d}")


class ExperimentPlanner:
    """Deterministic planner building canonical requests strictly under campaign policy & budgets."""

    def __init__(
        self,
        config: AgentConfig,
        registry: CampaignRegistry,
        *,
        runtime_facts: SyntheticRuntimeFacts | None = None,
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = config
        self.registry = registry
        self.runtime_facts = (
            SyntheticRuntimeFacts()
            if runtime_facts is None
            else SyntheticRuntimeFacts.model_validate(runtime_facts.model_dump())
        )

    def _assert_campaign_ready_for_planning(
        self,
        campaign_id: str,
        *,
        run_id: str,
    ) -> None:
        camp = self.registry.get_campaign(campaign_id)
        if camp.dataset_fingerprint != self.runtime_facts.dataset_fingerprint:
            raise PersistenceError("Campaign dataset_fingerprint does not match trusted runtime_facts")
        if camp.split_manifest_id != self.runtime_facts.split_manifest_id:
            raise PersistenceError("Campaign split_manifest_id does not match trusted runtime_facts")
        if camp.evaluation_protocol_version != self.config.dataset_and_evaluation.evaluation_protocol_version:
            raise PersistenceError("Campaign evaluation_protocol_version conflicts with AgentConfig")
        if camp.training_protocol_version != self.config.dataset_and_evaluation.training_protocol_version:
            raise PersistenceError("Campaign training_protocol_version conflicts with AgentConfig")

        assessment = self.registry.assess_recovery(campaign_id, current_run_id=run_id)
        if assessment.requires_explicit_operator_recovery:
            raise ReconciliationRequiredError(assessment.message)
        if camp.campaign_state != CampaignState.ACTIVE:
            raise BudgetExhaustedError(
                f"Campaign is stopped ({camp.campaign_state.value}): {camp.stop_reason}"
            )

    def build_request_from_proposal(
        self,
        proposal: ExperimentProposal,
        *,
        parent_mlflow_run_id: str | None = None,
    ) -> ExperimentRequest:
        """Convert a validated ExperimentProposal into a canonical V4 ExperimentRequest."""

        prop = ExperimentProposal.model_validate(proposal.model_dump())
        de = self.config.dataset_and_evaluation
        req = ExperimentRequest.model_validate({
            "schema_version": SCHEMA_VERSION,
            "campaign_id": prop.campaign_id,
            "run_id": prop.run_id,
            "experiment_id": prop.experiment_id,
            "attempt": prop.attempt,
            "model_type": prop.model_type,
            "hyperparameters": dict(prop.hyperparameters),
            "dataset_version": de.dataset_version,
            "feature_schema_version": de.feature_schema_version,
            "dataset_fingerprint": self.runtime_facts.dataset_fingerprint,
            "split_manifest_id": self.runtime_facts.split_manifest_id,
            "feature_bundle": de.feature_bundle,
            "random_seed": de.random_seed,
            "cv_folds": de.cv_folds,
            "preprocessing_profile": de.preprocessing_profile,
            "calibration_method": de.calibration_method,
            "decision_threshold": de.decision_threshold,
            "evaluation_protocol_version": de.evaluation_protocol_version,
            "optuna_trial_number": prop.optuna_trial_number,
            "parent_mlflow_run_id": parent_mlflow_run_id,
        })
        expected_sig = compute_experiment_signature(
            req,
            training_protocol_version=de.training_protocol_version,
        )
        if expected_sig != prop.experiment_signature:
            raise ValueError("ExperimentProposal.experiment_signature mismatch against built request")
        return revalidate_experiment_request(req)

    def _compute_signature_for_values(
        self,
        *,
        campaign_id: str,
        run_id: str,
        experiment_id: str,
        attempt: int,
        model_type: str,
        hyperparameters: Mapping[str, Any],
        optuna_trial_number: int | None,
    ) -> tuple[dict[str, Any], str, ExperimentRequest]:
        canonical_hp = canonicalize_active_hyperparameters(model_type, dict(hyperparameters))
        de = self.config.dataset_and_evaluation
        req = ExperimentRequest.model_validate({
            "schema_version": SCHEMA_VERSION,
            "campaign_id": campaign_id.lower(),
            "run_id": run_id,
            "experiment_id": experiment_id.lower(),
            "attempt": attempt,
            "model_type": model_type,
            "hyperparameters": dict(canonical_hp),
            "dataset_version": de.dataset_version,
            "feature_schema_version": de.feature_schema_version,
            "dataset_fingerprint": self.runtime_facts.dataset_fingerprint,
            "split_manifest_id": self.runtime_facts.split_manifest_id,
            "feature_bundle": de.feature_bundle,
            "random_seed": de.random_seed,
            "cv_folds": de.cv_folds,
            "preprocessing_profile": de.preprocessing_profile,
            "calibration_method": de.calibration_method,
            "decision_threshold": de.decision_threshold,
            "evaluation_protocol_version": de.evaluation_protocol_version,
            "optuna_trial_number": optuna_trial_number,
            "parent_mlflow_run_id": None,
        })
        sig = compute_experiment_signature(
            req,
            training_protocol_version=de.training_protocol_version,
        )
        return canonical_hp, sig, req

    def plan_dummy_baseline(
        self,
        *,
        campaign_id: str,
        run_id: str,
    ) -> tuple[ExperimentProposal, ExperimentRequest]:
        """Plan the separate initial dummy_prior baseline proposal (outside Optuna)."""

        ensure_execution_mode_supported(self.config)
        self._assert_campaign_ready_for_planning(campaign_id, run_id=run_id)
        snap = self.registry.get_budget_snapshot(campaign_id)
        if snap.baseline_remaining <= 0 or snap.total_reservations_remaining <= 0:
            raise BudgetExhaustedError("Dummy baseline slot or total reservation budget exhausted")

        exp_id = make_baseline_experiment_id()
        canonical_hp, sig, req = self._compute_signature_for_values(
            campaign_id=campaign_id,
            run_id=run_id,
            experiment_id=exp_id,
            attempt=1,
            model_type="dummy_prior",
            hyperparameters={"strategy": "prior"},
            optuna_trial_number=None,
        )
        proposal = ExperimentProposal(
            campaign_id=req.campaign_id,
            run_id=req.run_id,
            experiment_id=req.experiment_id,
            attempt=1,
            model_type="dummy_prior",
            category=ExperimentCategory.BASELINE,
            hyperparameters=canonical_hp,
            experiment_signature=sig,
            proposal_source=ProposalSource.BASELINE_POLICY,
            optuna_trial_number=None,
            reason_code=ProposalReasonCode.INITIAL_DUMMY_BASELINE,
            rationale="Required initial dummy_prior baseline outside Optuna search.",
        )
        return proposal, req

    def plan_optimized_proposal(
        self,
        *,
        campaign_id: str,
        run_id: str,
        model_type: str,
        hyperparameters: Mapping[str, Any],
        optuna_trial_number: int,
        proposal_source: ProposalSource = ProposalSource.OPTUNA_TPE,
        experiment_id: str | None = None,
    ) -> tuple[ExperimentProposal, ExperimentRequest]:
        """Validate and package an Optuna-suggested or startup optimized proposal."""

        ensure_execution_mode_supported(self.config)
        self._assert_campaign_ready_for_planning(campaign_id, run_id=run_id)
        if model_type not in self.config.optimization.supported_optimization_models:
            raise ValueError(
                f"Model {model_type!r} is not in supported_optimization_models"
            )
        snap = self.registry.get_budget_snapshot(campaign_id)
        if snap.optimized_remaining <= 0 or snap.total_reservations_remaining <= 0:
            raise BudgetExhaustedError("Optimized logical experiment or total budget exhausted")

        validate_initial_agent_search_parameters(
            model_type,
            dict(hyperparameters),
            require_complete=True,
        )
        resolved_exp_id = (
            make_optuna_experiment_id(model_type, optuna_trial_number)
            if experiment_id is None
            else validate_identifier(experiment_id)
        )
        canonical_hp, sig, req = self._compute_signature_for_values(
            campaign_id=campaign_id,
            run_id=run_id,
            experiment_id=resolved_exp_id,
            attempt=1,
            model_type=model_type,
            hyperparameters=hyperparameters,
            optuna_trial_number=optuna_trial_number,
        )
        if proposal_source == ProposalSource.STARTUP_COVERAGE:
            reason_code = ProposalReasonCode.STARTUP_FAMILY_COVERAGE
            rationale = (
                f"Deterministic startup coverage proposal for {model_type} "
                f"(Optuna trial {optuna_trial_number})."
            )
        else:
            reason_code = ProposalReasonCode.OPTUNA_TPE_SUGGESTION
            rationale = (
                f"Optuna TPESampler suggestion for {model_type} "
                f"(trial {optuna_trial_number})."
            )
        proposal = ExperimentProposal(
            campaign_id=req.campaign_id,
            run_id=req.run_id,
            experiment_id=req.experiment_id,
            attempt=1,
            model_type=model_type,
            category=ExperimentCategory.OPTIMIZED,
            hyperparameters=canonical_hp,
            experiment_signature=sig,
            proposal_source=proposal_source,
            optuna_trial_number=optuna_trial_number,
            reason_code=reason_code,
            rationale=rationale,
        )
        return proposal, req

    def plan_authorized_retry(
        self,
        *,
        campaign_id: str,
        run_id: str,
        experiment_id: str,
        optuna_trial_number: int | None = None,
    ) -> tuple[ExperimentProposal, ExperimentRequest]:
        """Build an attempt=2 retry proposal preserving exact identity, params, and signature."""

        ensure_execution_mode_supported(self.config)
        self._assert_campaign_ready_for_planning(campaign_id, run_id=run_id)
        snap = self.registry.get_budget_snapshot(campaign_id)
        if snap.retries_remaining <= 0 or snap.total_reservations_remaining <= 0:
            raise BudgetExhaustedError("Retry or total execution reservation budget exhausted")

        exps = self.registry.list_logical_experiments(campaign_id)
        exp = next((e for e in exps if e.experiment_id == experiment_id), None)
        if exp is None:
            raise RetryNotEligibleError(f"Logical experiment {experiment_id!r} not found")
        if exp.logical_state != LogicalExperimentState.RETRY_PENDING:
            raise RetryNotEligibleError(
                f"Logical experiment {experiment_id!r} is in state {exp.logical_state.value}, not RETRY_PENDING"
            )
        attempts = [a for a in self.registry.list_execution_attempts(campaign_id) if a.experiment_id == experiment_id]
        if len(attempts) != 1:
            raise RetryNotEligibleError(
                f"Expected exactly 1 prior attempt before retry, found {len(attempts)}"
            )
        prior_attempt = attempts[0]
        if classify_prior_attempt_for_retry(prior_attempt) != RetryClassification.RETRY_ELIGIBLE_FAILURE:
            raise RetryNotEligibleError("Prior attempt does not meet conservative transient retry rules")

        effective_trial_num = optuna_trial_number
        if exp.category == ExperimentCategory.BASELINE:
            effective_trial_num = None
        elif effective_trial_num is None:
            raise SequentialExecutionError(
                "Optimized retry proposal requires the bound optuna_trial_number from attempt 1"
            )

        canonical_hp, sig, req = self._compute_signature_for_values(
            campaign_id=campaign_id,
            run_id=run_id,
            experiment_id=exp.experiment_id,
            attempt=2,
            model_type=exp.model_type,
            hyperparameters=exp.requested_hyperparameters,
            optuna_trial_number=effective_trial_num,
        )
        if sig != exp.experiment_signature:
            raise RetryNotEligibleError("Reconstructed retry signature mismatches persisted logical experiment")

        proposal = ExperimentProposal(
            campaign_id=req.campaign_id,
            run_id=req.run_id,
            experiment_id=req.experiment_id,
            attempt=2,
            model_type=exp.model_type,
            category=exp.category,
            hyperparameters=canonical_hp,
            experiment_signature=sig,
            proposal_source=ProposalSource.RETRY_POLICY,
            optuna_trial_number=effective_trial_num,
            reason_code=ProposalReasonCode.RETRY_TRANSIENT_FAILURE,
            rationale=(
                f"Authorized attempt 2 retry following approved synthetic transient TRAINING_FAILED "
                f"for {exp.experiment_id}."
            ),
        )
        return proposal, req
