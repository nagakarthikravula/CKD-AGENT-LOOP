"""Provisional candidate identity contracts for the isolated Judge V2 proposal.

These types are isolated Judge proposal types and are not authoritative V4
shared schemas. Field names, serialization, and structure have not yet been
verified against actual V4 source.
"""

from typing import Any

from pydantic import ModelWrapValidatorHandler, model_validator

from contracts.common import (
    AttemptNumber,
    InitialCampaignAttempt,
    PortableId,
    StrictContract,
)


class LogicalExperimentIdentity(StrictContract):
    """Canonical logical experiment identity: (campaign_id, experiment_id)."""

    campaign_id: PortableId
    experiment_id: PortableId

    def logical_key(self) -> tuple[str, str]:
        """Return canonical logical experiment key (campaign_id, experiment_id)."""
        return (self.campaign_id, self.experiment_id)


class CandidateExecutionIdentity(StrictContract):
    """Canonical execution identity: (campaign_id, experiment_id, attempt).

    ``run_id`` is preserved as execution session lineage evidence and is
    excluded from both ``logical_key`` and ``execution_key``.
    """

    campaign_id: PortableId
    run_id: PortableId
    experiment_id: PortableId
    attempt: AttemptNumber

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_subclass_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["CandidateExecutionIdentity"],
    ) -> "CandidateExecutionIdentity":
        """Preserve subclass restrictions when specialized instances cross general boundaries."""
        if cls is CandidateExecutionIdentity and isinstance(
            data, InitialCampaignExecutionIdentity
        ):
            InitialCampaignExecutionIdentity.model_validate(data)
        return handler(data)

    def logical_key(self) -> tuple[str, str]:
        """Return canonical logical experiment key (campaign_id, experiment_id)."""
        return (self.campaign_id, self.experiment_id)

    def execution_key(self) -> tuple[str, str, int]:
        """Return canonical execution key (campaign_id, experiment_id, attempt)."""
        return (self.campaign_id, self.experiment_id, self.attempt)


class InitialCampaignExecutionIdentity(CandidateExecutionIdentity):
    """Strict specialization restricting initial campaign attempts to 1 or 2."""

    attempt: InitialCampaignAttempt

    @model_validator(mode="before")
    @classmethod
    def _validate_general_identity_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general identities to be revalidated under initial-campaign bounds."""
        if type(data) is CandidateExecutionIdentity:
            validated = CandidateExecutionIdentity.model_validate(data)
            return validated.model_dump()
        return data
