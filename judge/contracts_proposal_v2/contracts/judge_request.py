"""Provisional JudgeRequest contracts for the isolated Judge V2 proposal.

These types are isolated Judge proposal envelopes and are not authoritative V4
shared schemas. Actual V4 CandidateResult inspection remains pending, so
``candidate_reference`` is a temporary typed reference rather than an embedded
authoritative CandidateResult.

Structural validation of a JudgeRequest does NOT authorize, reserve budget for,
or execute an evaluation.
"""

from typing import Any, Literal

from pydantic import ModelWrapValidatorHandler, model_validator

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import PortableId, SchemaVersion, StrictContract
from contracts.identity import CandidateExecutionIdentity


class JudgeRequestValidationError(ValueError):
    """Controlled structural validation error for JudgeRequest boundaries."""


class JudgeRequest(StrictContract):
    """Provisional Judge-local evaluation request envelope (VALIDATION scope only)."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    authorization_id: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_request_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeRequest"],
    ) -> "JudgeRequest":
        """Preserve subclass restrictions when initial requests cross general boundaries."""
        if cls is JudgeRequest and isinstance(data, InitialCampaignJudgeRequest):
            InitialCampaignJudgeRequest.model_validate(data)
        return handler(data)

    def candidate_identity(self) -> CandidateExecutionIdentity:
        """Derive candidate execution identity from the nested artifact reference."""
        return self.candidate_reference.identity


class InitialCampaignJudgeRequest(JudgeRequest):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference

    @model_validator(mode="before")
    @classmethod
    def _validate_general_request_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general requests to be revalidated under initial-campaign bounds."""
        if type(data) is JudgeRequest:
            validated = JudgeRequest.model_validate(data)
            return validated.model_dump()
        return data


def validate_judge_request(
    request: JudgeRequest,
) -> JudgeRequest:
    """Structurally revalidate a JudgeRequest and its nested reference bindings.

    Performs pure structural validation only; does not authorize, reserve
    budget for, or execute any evaluation.
    """
    if not isinstance(request, JudgeRequest):
        raise JudgeRequestValidationError(
            "JudgeRequest validation failed: invalid request type"
        )

    request_model = (
        InitialCampaignJudgeRequest
        if isinstance(request, InitialCampaignJudgeRequest)
        else JudgeRequest
    )
    validated = request_model.model_validate(request)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_judge_request(
    request: JudgeRequest,
) -> InitialCampaignJudgeRequest:
    """Structurally revalidate a JudgeRequest under initial-campaign bounds (attempt 1-2).

    Performs pure structural validation only; does not authorize, reserve
    budget for, or execute any evaluation.
    """
    if not isinstance(request, JudgeRequest):
        raise JudgeRequestValidationError(
            "InitialCampaignJudgeRequest validation failed: invalid request type"
        )

    validated = InitialCampaignJudgeRequest.model_validate(request)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated
