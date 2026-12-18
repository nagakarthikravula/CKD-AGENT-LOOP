"""Typed internal Python Agent tool layer (never arbitrary SQL, FS, or external LLM tools)."""

from __future__ import annotations

from typing import Any

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.planner_models import ExperimentProposal
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetSnapshot, PersistentExecutionResult, RecoveryAssessment
from agent.search_space import get_active_search_space_spec
from agent.signatures import compute_experiment_signature as _compute_sig
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import ExperimentRequest, revalidate_experiment_request


class AgentInternalTools:
    """Narrow typed internal operations exposed to local planning/optimization code."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        registry: CampaignRegistry,
        planner: ExperimentPlanner,
        persistent_controller: PersistentAgentController | None = None,
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = config
        self.registry = registry
        self.planner = planner
        self.persistent_controller = persistent_controller

    def get_campaign_status(
        self,
        campaign_id: str,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        campaign = self.registry.get_campaign(campaign_id)
        budget = self.registry.get_budget_snapshot(campaign_id)
        recovery = self.registry.assess_recovery(campaign_id, current_run_id=run_id)
        return {
            "campaign": campaign.model_dump(mode="json"),
            "budget_snapshot": budget.model_dump(mode="json"),
            "recovery_assessment": recovery.model_dump(mode="json"),
        }

    def get_budget_snapshot(self, campaign_id: str) -> BudgetSnapshot:
        return self.registry.get_budget_snapshot(campaign_id)

    def get_experiment_history(self, campaign_id: str) -> dict[str, Any]:
        return {
            "logical_experiments": [
                exp.model_dump(mode="json")
                for exp in self.registry.list_logical_experiments(campaign_id)
            ],
            "execution_attempts": [
                att.model_dump(mode="json")
                for att in self.registry.list_execution_attempts(campaign_id)
            ],
            "duplicate_proposals": [
                dup.model_dump(mode="json")
                for dup in self.registry.list_duplicate_proposals(campaign_id)
            ],
            "events": [
                ev.model_dump(mode="json")
                for ev in self.registry.list_events(campaign_id)
            ],
        }

    def get_active_search_space(self) -> dict[str, Any]:
        return get_active_search_space_spec()

    def build_experiment_request(
        self,
        proposal: ExperimentProposal,
        *,
        parent_mlflow_run_id: str | None = None,
    ) -> ExperimentRequest:
        return self.planner.build_request_from_proposal(
            proposal,
            parent_mlflow_run_id=parent_mlflow_run_id,
        )

    def validate_experiment_proposal(
        self,
        target: ExperimentProposal | ExperimentRequest,
    ) -> dict[str, Any]:
        if isinstance(target, ExperimentProposal):
            validated_prop = ExperimentProposal.model_validate(target.model_dump())
            built = self.planner.build_request_from_proposal(validated_prop)
            return {
                "valid": True,
                "model_type": built.model_type.value,
                "experiment_id": built.experiment_id,
                "experiment_signature": validated_prop.experiment_signature,
            }
        if isinstance(target, ExperimentRequest):
            req = revalidate_experiment_request(target)
            validate_initial_agent_search_parameters(
                req.model_type.value,
                dict(req.hyperparameters),
                require_complete=True,
            )
            sig = _compute_sig(
                req,
                training_protocol_version=self.config.dataset_and_evaluation.training_protocol_version,
            )
            return {
                "valid": True,
                "model_type": req.model_type.value,
                "experiment_id": req.experiment_id,
                "experiment_signature": sig,
            }
        raise TypeError("Expected ExperimentProposal or ExperimentRequest")

    def compute_experiment_signature(self, request: ExperimentRequest) -> str:
        return _compute_sig(
            request,
            training_protocol_version=self.config.dataset_and_evaluation.training_protocol_version,
        )

    def inspect_recovery_state(
        self,
        campaign_id: str,
        *,
        current_run_id: str | None = None,
    ) -> RecoveryAssessment:
        return self.registry.assess_recovery(campaign_id, current_run_id=current_run_id)

    def execute_reserved_candidate(
        self,
        request: ExperimentRequest,
    ) -> PersistentExecutionResult:
        if self.persistent_controller is None:
            raise RuntimeError("PersistentAgentController is not configured on AgentInternalTools")
        return self.persistent_controller.execute(request)
