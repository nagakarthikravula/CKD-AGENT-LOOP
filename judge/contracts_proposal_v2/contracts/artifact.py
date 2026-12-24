"""Provisional candidate artifact reference and binding contracts.

These types are isolated Judge proposal types and are not authoritative V4
shared schemas. Field names, serialization, and canonical path layout have not
yet been verified against actual V4 source.
"""

import re
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    ModelWrapValidatorHandler,
    StringConstraints,
    model_validator,
)

from contracts.common import PortableId, Sha256Hex, StrictContract
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)

CANONICAL_ARTIFACT_FILENAME = "pipeline.joblib"

_CONTROL_OR_WHITESPACE_RE = re.compile(r"[\x00-\x1f\x7f\s]")
_SCHEME_OR_DRIVE_RE = re.compile(r"(^[a-zA-Z]:|://)")


class ArtifactIdentityBindingError(ValueError):
    """Controlled validation error raised on artifact-to-identity binding failure."""


def _validate_artifact_relative_path(value: str) -> str:
    """Validate strict lexical requirements for a canonical relative artifact URI."""
    if not value:
        raise ValueError("artifact_uri must not be empty")
    if _CONTROL_OR_WHITESPACE_RE.search(value):
        raise ValueError("artifact_uri must not contain whitespace or control characters")
    if "\\" in value or value.startswith("/") or value.endswith("/"):
        raise ValueError("artifact_uri must be a relative POSIX-style path")
    if "//" in value or _SCHEME_OR_DRIVE_RE.search(value):
        raise ValueError("artifact_uri must not contain URI schemes, drive prefixes, or empty segments")
    if any(marker in value for marker in ("?", "#", "%")):
        raise ValueError("artifact_uri must not contain query strings, fragments, or percent encoding")

    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("artifact_uri contains prohibited path traversal or empty segment")
    return value


ArtifactRelativePath = Annotated[
    str,
    StringConstraints(strict=True, min_length=1),
    AfterValidator(_validate_artifact_relative_path),
]


def _format_canonical_artifact_uri(identity: CandidateExecutionIdentity) -> str:
    """Format canonical relative artifact URI from an already-validated identity."""
    return (
        f"{identity.campaign_id}/"
        f"{identity.experiment_id}/"
        f"attempt_{identity.attempt:03d}/"
        f"{CANONICAL_ARTIFACT_FILENAME}"
    )


def canonical_artifact_uri(identity: CandidateExecutionIdentity) -> str:
    """Revalidate identity at boundary and derive the proposed canonical artifact URI."""
    if not isinstance(identity, CandidateExecutionIdentity):
        raise ArtifactIdentityBindingError(
            "Canonical artifact URI failed: identity type"
        )
    expected_model = (
        InitialCampaignExecutionIdentity
        if isinstance(identity, InitialCampaignExecutionIdentity)
        else CandidateExecutionIdentity
    )
    validated_identity = expected_model.model_validate(identity)
    return _format_canonical_artifact_uri(validated_identity)


class CandidateArtifactReference(StrictContract):
    """Provisional Judge-local artifact reference and provenance digest bindings."""

    identity: CandidateExecutionIdentity
    artifact_id: PortableId
    artifact_uri: ArtifactRelativePath
    artifact_sha256: Sha256Hex
    provenance_sha256: Sha256Hex
    split_manifest_id: Sha256Hex

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_reference_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["CandidateArtifactReference"],
    ) -> "CandidateArtifactReference":
        """Preserve subclass restrictions when initial references cross general boundaries."""
        if cls is CandidateArtifactReference and isinstance(
            data, InitialCampaignArtifactReference
        ):
            InitialCampaignArtifactReference.model_validate(data)
        return handler(data)

    @model_validator(mode="after")
    def _enforce_canonical_artifact_uri(self) -> "CandidateArtifactReference":
        expected_uri = _format_canonical_artifact_uri(self.identity)
        if self.artifact_uri != expected_uri:
            raise ValueError("artifact_uri does not match canonical identity path")
        return self


class InitialCampaignArtifactReference(CandidateArtifactReference):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    identity: InitialCampaignExecutionIdentity

    @model_validator(mode="before")
    @classmethod
    def _validate_general_reference_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general references to be revalidated under initial-campaign bounds."""
        if type(data) is CandidateArtifactReference:
            validated = CandidateArtifactReference.model_validate(data)
            return validated.model_dump()
        return data


def _verify_identity_reference_inputs(
    expected_identity: object,
    artifact_reference: object,
) -> None:
    if not isinstance(expected_identity, CandidateExecutionIdentity):
        raise ArtifactIdentityBindingError(
            "Artifact identity binding failed: expected_identity type"
        )
    if not isinstance(artifact_reference, CandidateArtifactReference):
        raise ArtifactIdentityBindingError(
            "Artifact identity binding failed: artifact_reference type"
        )


def _verify_binding_match(
    validated_expected: CandidateExecutionIdentity,
    validated_reference: CandidateArtifactReference,
) -> None:
    for field_name in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(validated_expected, field_name) != getattr(
            validated_reference.identity, field_name
        ):
            raise ArtifactIdentityBindingError(
                f"Artifact identity binding mismatch: {field_name}"
            )

    if validated_reference.artifact_uri != _format_canonical_artifact_uri(
        validated_reference.identity
    ):
        raise ArtifactIdentityBindingError(
            "Artifact identity binding mismatch: artifact_uri"
        )


def validate_artifact_identity_binding(
    expected_identity: CandidateExecutionIdentity,
    artifact_reference: CandidateArtifactReference,
) -> None:
    """Revalidate and verify exact lineage binding between identity and artifact reference."""
    _verify_identity_reference_inputs(expected_identity, artifact_reference)

    expected_model = (
        InitialCampaignExecutionIdentity
        if isinstance(expected_identity, InitialCampaignExecutionIdentity)
        else CandidateExecutionIdentity
    )
    validated_expected = expected_model.model_validate(expected_identity)
    reference_model = (
        InitialCampaignArtifactReference
        if isinstance(artifact_reference, InitialCampaignArtifactReference)
        else CandidateArtifactReference
    )
    validated_reference = reference_model.model_validate(artifact_reference)

    _verify_binding_match(validated_expected, validated_reference)


def validate_initial_campaign_artifact_binding(
    expected_identity: CandidateExecutionIdentity,
    artifact_reference: CandidateArtifactReference,
) -> None:
    """Enforce initial-campaign bounds (attempt 1-2) and exact lineage binding."""
    _verify_identity_reference_inputs(expected_identity, artifact_reference)

    validated_expected = InitialCampaignExecutionIdentity.model_validate(
        expected_identity
    )
    validated_reference = InitialCampaignArtifactReference.model_validate(
        artifact_reference
    )

    _verify_binding_match(validated_expected, validated_reference)
