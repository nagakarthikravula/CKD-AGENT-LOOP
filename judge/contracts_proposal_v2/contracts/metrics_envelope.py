"""Provisional metrics evidence envelope contracts for the isolated Judge V2 proposal.

These types are isolated Judge-local evidence-binding contracts and are NOT
authoritative shared V4 schemas. They must not be treated as MetricsReport,
ConfusionMatrix, or CalibrationSummary, nor as proof of metric computation or
evaluation authorization.
"""

from typing import Any, Literal

from pydantic import ModelWrapValidatorHandler, model_validator

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import PortableId, SchemaVersion, Sha256Hex, StrictContract
from contracts.judge_request import (
    JudgeRequest,
    validate_initial_campaign_judge_request,
    validate_judge_request,
)


class MetricsEnvelopeValidationError(ValueError):
    """Controlled validation error raised on metrics envelope or binding failure."""


class JudgeMetricsEnvelope(StrictContract):
    """Provisional Judge-local reference binding a metrics report to an evaluation."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    evaluation_dataset_identity: Sha256Hex
    judge_policy_version: PortableId
    metrics_report_sha256: Sha256Hex

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_envelope_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeMetricsEnvelope"],
    ) -> "JudgeMetricsEnvelope":
        """Preserve subclass restrictions when initial envelopes cross general boundaries."""
        if cls is JudgeMetricsEnvelope and isinstance(
            data, InitialCampaignJudgeMetricsEnvelope
        ):
            InitialCampaignJudgeMetricsEnvelope.model_validate(data)
        return handler(data)


class InitialCampaignJudgeMetricsEnvelope(JudgeMetricsEnvelope):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference

    @model_validator(mode="before")
    @classmethod
    def _validate_general_envelope_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general envelopes to be revalidated under initial-campaign bounds."""
        if type(data) is JudgeMetricsEnvelope:
            validated = JudgeMetricsEnvelope.model_validate(data)
            return validated.model_dump()
        return data


def validate_metrics_envelope(
    envelope: JudgeMetricsEnvelope,
) -> JudgeMetricsEnvelope:
    """Structurally revalidate a JudgeMetricsEnvelope and its nested reference."""
    if not isinstance(envelope, JudgeMetricsEnvelope):
        raise MetricsEnvelopeValidationError(
            "JudgeMetricsEnvelope validation failed: invalid envelope type"
        )
    envelope_model = (
        InitialCampaignJudgeMetricsEnvelope
        if isinstance(envelope, InitialCampaignJudgeMetricsEnvelope)
        else JudgeMetricsEnvelope
    )
    validated = envelope_model.model_validate(envelope)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_metrics_envelope(
    envelope: JudgeMetricsEnvelope,
) -> InitialCampaignJudgeMetricsEnvelope:
    """Structurally revalidate an envelope under initial-campaign attempt bounds (1-2)."""
    if not isinstance(envelope, JudgeMetricsEnvelope):
        raise MetricsEnvelopeValidationError(
            "InitialCampaignJudgeMetricsEnvelope validation failed: invalid envelope type"
        )
    validated = InitialCampaignJudgeMetricsEnvelope.model_validate(envelope)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def _verify_request_envelope_binding(
    validated_request: JudgeRequest,
    validated_envelope: JudgeMetricsEnvelope,
) -> None:
    """Compare all 13 request-to-envelope binding fields using static error messages."""
    for field_name in (
        "schema_version",
        "evaluation_id",
        "evaluation_scope",
        "evaluation_protocol_version",
    ):
        if getattr(validated_request, field_name) != getattr(
            validated_envelope, field_name
        ):
            raise MetricsEnvelopeValidationError(
                f"Request-to-metrics binding mismatch: {field_name}"
            )

    req_ref = validated_request.candidate_reference
    env_ref = validated_envelope.candidate_reference

    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(req_ref.identity, ident_field) != getattr(
            env_ref.identity, ident_field
        ):
            raise MetricsEnvelopeValidationError(
                f"Request-to-metrics binding mismatch: {ident_field}"
            )

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(req_ref, ref_field) != getattr(env_ref, ref_field):
            raise MetricsEnvelopeValidationError(
                f"Request-to-metrics binding mismatch: {ref_field}"
            )


def validate_request_metrics_binding(
    request: JudgeRequest,
    envelope: JudgeMetricsEnvelope,
) -> None:
    """Revalidate and verify exact binding between JudgeRequest and JudgeMetricsEnvelope."""
    if not isinstance(request, JudgeRequest):
        raise MetricsEnvelopeValidationError(
            "Request-to-metrics binding failed: invalid request type"
        )
    if not isinstance(envelope, JudgeMetricsEnvelope):
        raise MetricsEnvelopeValidationError(
            "Request-to-metrics binding failed: invalid envelope type"
        )

    validated_request = validate_judge_request(request)
    validated_envelope = validate_metrics_envelope(envelope)
    _verify_request_envelope_binding(validated_request, validated_envelope)


def validate_initial_campaign_request_metrics_binding(
    request: JudgeRequest,
    envelope: JudgeMetricsEnvelope,
) -> None:
    """Enforce attempts 1-2 and verify exact binding between request and metrics envelope."""
    if not isinstance(request, JudgeRequest):
        raise MetricsEnvelopeValidationError(
            "Initial campaign request-to-metrics binding failed: invalid request type"
        )
    if not isinstance(envelope, JudgeMetricsEnvelope):
        raise MetricsEnvelopeValidationError(
            "Initial campaign request-to-metrics binding failed: invalid envelope type"
        )

    validated_request = validate_initial_campaign_judge_request(request)
    validated_envelope = validate_initial_campaign_metrics_envelope(envelope)
    _verify_request_envelope_binding(validated_request, validated_envelope)
