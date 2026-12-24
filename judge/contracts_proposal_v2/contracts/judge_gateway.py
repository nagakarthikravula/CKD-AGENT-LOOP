"""Provisional Agent-facing Judge gateway contracts for the isolated Judge V2 proposal.

These types are isolated Judge-local gateway envelopes and projections and are
NOT authoritative shared V4 schemas. They enforce structural separation between:
- Evaluation submission acknowledgement (``JudgeEvaluationAcknowledgement``)
- Authorized feedback retrieval request (``JudgeFeedbackRetrievalRequest``)
- Feedback retrieval result (``JudgeFeedbackRetrievalResult``)
- Explicitly released validation decision projection (``ReleasedValidationFeedback``)

Structural validation of any contract or binding helper in this module does NOT
authorize evaluation, reserve budget, verify gate completeness, close
optimization, authorize feedback release, or permit final holdout access.
"""

from typing import Any, Literal

from pydantic import ModelWrapValidatorHandler, StrictBool, model_validator

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import PortableId, SchemaVersion, StrictContract
from contracts.judge_feedback import (
    InitialCampaignJudgeFeedback,
    JudgeExecutionStatus,
    JudgeFeedback,
    JudgeVerdict,
    validate_initial_campaign_judge_feedback,
    validate_judge_feedback,
)
from contracts.judge_request import (
    JudgeRequest,
    validate_initial_campaign_judge_request,
    validate_judge_request,
)


AcknowledgementStatus = Literal[
    "ACCEPTED",
    "PENDING",
    "REJECTED",
    "RECONCILIATION_REQUIRED",
]

RetrievalStatus = Literal[
    "PENDING",
    "RELEASED",
    "WITHHELD",
    "REJECTED",
    "RECONCILIATION_REQUIRED",
]


class JudgeGatewayValidationError(ValueError):
    """Controlled structural validation error for Judge gateway boundaries."""


def _verify_shared_candidate_envelope_fields(
    left: StrictContract,
    right: StrictContract,
    error_prefix: str,
    exc_type: type[ValueError] = JudgeGatewayValidationError,
) -> None:
    """Compare the 13 shared evaluation, protocol, and candidate lineage fields."""
    for field_name in (
        "schema_version",
        "evaluation_id",
        "evaluation_scope",
        "evaluation_protocol_version",
    ):
        if getattr(left, field_name) != getattr(right, field_name):
            raise exc_type(f"{error_prefix}: {field_name}")

    left_ref = getattr(left, "candidate_reference")
    right_ref = getattr(right, "candidate_reference")

    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(left_ref.identity, ident_field) != getattr(
            right_ref.identity, ident_field
        ):
            raise exc_type(f"{error_prefix}: {ident_field}")

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(left_ref, ref_field) != getattr(right_ref, ref_field):
            raise exc_type(f"{error_prefix}: {ref_field}")


class JudgeEvaluationAcknowledgement(StrictContract):
    """Operational acknowledgement returned by evaluation submission (no empirical feedback)."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    acknowledgement_status: AcknowledgementStatus
    audit_reference: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_acknowledgement_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeEvaluationAcknowledgement"],
    ) -> "JudgeEvaluationAcknowledgement":
        """Preserve subclass restrictions when initial acknowledgements cross general boundaries."""
        if cls is JudgeEvaluationAcknowledgement and isinstance(
            data, InitialCampaignJudgeEvaluationAcknowledgement
        ):
            InitialCampaignJudgeEvaluationAcknowledgement.model_validate(data)
        return handler(data)


class InitialCampaignJudgeEvaluationAcknowledgement(JudgeEvaluationAcknowledgement):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference

    @model_validator(mode="before")
    @classmethod
    def _validate_general_acknowledgement_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general acknowledgements to convert under initial-campaign bounds."""
        if type(data) is JudgeEvaluationAcknowledgement:
            validated = JudgeEvaluationAcknowledgement.model_validate(data)
            return validated.model_dump()
        return data


class JudgeFeedbackRetrievalRequest(StrictContract):
    """Agent-facing request to retrieve released validation feedback."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    authorization_id: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_retrieval_request_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeFeedbackRetrievalRequest"],
    ) -> "JudgeFeedbackRetrievalRequest":
        """Preserve subclass restrictions when initial retrieval requests cross general boundaries."""
        if cls is JudgeFeedbackRetrievalRequest and isinstance(
            data, InitialCampaignJudgeFeedbackRetrievalRequest
        ):
            InitialCampaignJudgeFeedbackRetrievalRequest.model_validate(data)
        return handler(data)


class InitialCampaignJudgeFeedbackRetrievalRequest(JudgeFeedbackRetrievalRequest):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference

    @model_validator(mode="before")
    @classmethod
    def _validate_general_retrieval_request_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general retrieval requests to convert under initial-campaign bounds."""
        if type(data) is JudgeFeedbackRetrievalRequest:
            validated = JudgeFeedbackRetrievalRequest.model_validate(data)
            return validated.model_dump()
        return data


class ReleasedValidationFeedback(StrictContract):
    """Minimal allowlisted released validation decision projection (no private evidence)."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    judge_policy_version: PortableId
    execution_status: JudgeExecutionStatus
    verdict: JudgeVerdict
    eligible_for_champion_selection: StrictBool
    audit_reference: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_released_feedback_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["ReleasedValidationFeedback"],
    ) -> "ReleasedValidationFeedback":
        """Preserve subclass restrictions when initial projections cross general boundaries."""
        if cls is ReleasedValidationFeedback and isinstance(
            data, InitialCampaignReleasedValidationFeedback
        ):
            InitialCampaignReleasedValidationFeedback.model_validate(data)
        return handler(data)

    @model_validator(mode="after")
    def _validate_decision_consistency(self) -> "ReleasedValidationFeedback":
        if self.execution_status in ("REJECTED", "FAILED"):
            if self.verdict == "PASS":
                raise ValueError(
                    "REJECTED and FAILED released feedback must not have PASS verdict"
                )
            if self.eligible_for_champion_selection:
                raise ValueError(
                    "REJECTED and FAILED released feedback must not be champion-eligible"
                )

        if self.verdict in ("FAIL", "INCONCLUSIVE") and self.eligible_for_champion_selection:
            raise ValueError(
                "FAIL and INCONCLUSIVE released feedback must not be champion-eligible"
            )

        if self.eligible_for_champion_selection and (
            self.execution_status != "COMPLETED" or self.verdict != "PASS"
        ):
            raise ValueError(
                "Champion eligibility requires COMPLETED execution_status and PASS verdict"
            )

        return self


class InitialCampaignReleasedValidationFeedback(ReleasedValidationFeedback):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference

    @model_validator(mode="before")
    @classmethod
    def _validate_general_released_feedback_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general projections to convert under initial-campaign bounds."""
        if type(data) is ReleasedValidationFeedback:
            validated = ReleasedValidationFeedback.model_validate(data)
            return validated.model_dump()
        return data


class JudgeFeedbackRetrievalResult(StrictContract):
    """Agent-facing response envelope for authorized feedback retrieval."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    retrieval_status: RetrievalStatus
    released_feedback: ReleasedValidationFeedback | None = None
    audit_reference: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_retrieval_result_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeFeedbackRetrievalResult"],
    ) -> "JudgeFeedbackRetrievalResult":
        """Preserve subclass restrictions when initial results cross general boundaries."""
        if cls is JudgeFeedbackRetrievalResult and isinstance(
            data, InitialCampaignJudgeFeedbackRetrievalResult
        ):
            InitialCampaignJudgeFeedbackRetrievalResult.model_validate(data)
        return handler(data)

    @model_validator(mode="after")
    def _validate_retrieval_consistency(self) -> "JudgeFeedbackRetrievalResult":
        if self.retrieval_status == "RELEASED":
            if self.released_feedback is None:
                raise ValueError(
                    "RELEASED retrieval_status requires a released_feedback projection"
                )
            _verify_shared_candidate_envelope_fields(
                self,
                self.released_feedback,
                "Retrieval result to released_feedback binding mismatch",
                exc_type=ValueError,
            )
        elif self.released_feedback is not None:
            raise ValueError(
                "Non-RELEASED retrieval_status must not include released_feedback"
            )

        return self


class InitialCampaignJudgeFeedbackRetrievalResult(JudgeFeedbackRetrievalResult):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference
    released_feedback: InitialCampaignReleasedValidationFeedback | None = None

    @model_validator(mode="before")
    @classmethod
    def _validate_general_retrieval_result_under_initial_policy(cls, data: Any) -> Any:
        """Allow validated general retrieval results to convert under initial-campaign bounds."""
        if type(data) is JudgeFeedbackRetrievalResult:
            validated = JudgeFeedbackRetrievalResult.model_validate(data)
            return validated.model_dump()
        return data


# ---------------------------------------------------------------------------
# General and initial-campaign revalidation helpers
# ---------------------------------------------------------------------------


def validate_evaluation_acknowledgement(
    acknowledgement: JudgeEvaluationAcknowledgement,
) -> JudgeEvaluationAcknowledgement:
    """Structurally revalidate JudgeEvaluationAcknowledgement and nested references."""
    if not isinstance(acknowledgement, JudgeEvaluationAcknowledgement):
        raise JudgeGatewayValidationError(
            "JudgeEvaluationAcknowledgement validation failed: invalid type"
        )
    model_cls = (
        InitialCampaignJudgeEvaluationAcknowledgement
        if isinstance(acknowledgement, InitialCampaignJudgeEvaluationAcknowledgement)
        else JudgeEvaluationAcknowledgement
    )
    validated = model_cls.model_validate(acknowledgement)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_evaluation_acknowledgement(
    acknowledgement: JudgeEvaluationAcknowledgement,
) -> InitialCampaignJudgeEvaluationAcknowledgement:
    """Structurally revalidate acknowledgement under initial-campaign bounds (attempt 1-2)."""
    if not isinstance(acknowledgement, JudgeEvaluationAcknowledgement):
        raise JudgeGatewayValidationError(
            "InitialCampaignJudgeEvaluationAcknowledgement validation failed: invalid type"
        )
    validated = InitialCampaignJudgeEvaluationAcknowledgement.model_validate(
        acknowledgement
    )
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_feedback_retrieval_request(
    request: JudgeFeedbackRetrievalRequest,
) -> JudgeFeedbackRetrievalRequest:
    """Structurally revalidate JudgeFeedbackRetrievalRequest and nested references."""
    if not isinstance(request, JudgeFeedbackRetrievalRequest):
        raise JudgeGatewayValidationError(
            "JudgeFeedbackRetrievalRequest validation failed: invalid type"
        )
    model_cls = (
        InitialCampaignJudgeFeedbackRetrievalRequest
        if isinstance(request, InitialCampaignJudgeFeedbackRetrievalRequest)
        else JudgeFeedbackRetrievalRequest
    )
    validated = model_cls.model_validate(request)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_feedback_retrieval_request(
    request: JudgeFeedbackRetrievalRequest,
) -> InitialCampaignJudgeFeedbackRetrievalRequest:
    """Structurally revalidate retrieval request under initial-campaign bounds (attempt 1-2)."""
    if not isinstance(request, JudgeFeedbackRetrievalRequest):
        raise JudgeGatewayValidationError(
            "InitialCampaignJudgeFeedbackRetrievalRequest validation failed: invalid type"
        )
    validated = InitialCampaignJudgeFeedbackRetrievalRequest.model_validate(request)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_released_validation_feedback(
    feedback: ReleasedValidationFeedback,
) -> ReleasedValidationFeedback:
    """Structurally revalidate ReleasedValidationFeedback and nested references."""
    if not isinstance(feedback, ReleasedValidationFeedback):
        raise JudgeGatewayValidationError(
            "ReleasedValidationFeedback validation failed: invalid type"
        )
    model_cls = (
        InitialCampaignReleasedValidationFeedback
        if isinstance(feedback, InitialCampaignReleasedValidationFeedback)
        else ReleasedValidationFeedback
    )
    validated = model_cls.model_validate(feedback)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_released_validation_feedback(
    feedback: ReleasedValidationFeedback,
) -> InitialCampaignReleasedValidationFeedback:
    """Structurally revalidate released projection under initial-campaign bounds (attempt 1-2)."""
    if not isinstance(feedback, ReleasedValidationFeedback):
        raise JudgeGatewayValidationError(
            "InitialCampaignReleasedValidationFeedback validation failed: invalid type"
        )
    validated = InitialCampaignReleasedValidationFeedback.model_validate(feedback)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_feedback_retrieval_result(
    result: JudgeFeedbackRetrievalResult,
) -> JudgeFeedbackRetrievalResult:
    """Structurally revalidate JudgeFeedbackRetrievalResult and nested references/projection."""
    if not isinstance(result, JudgeFeedbackRetrievalResult):
        raise JudgeGatewayValidationError(
            "JudgeFeedbackRetrievalResult validation failed: invalid type"
        )
    model_cls = (
        InitialCampaignJudgeFeedbackRetrievalResult
        if isinstance(result, InitialCampaignJudgeFeedbackRetrievalResult)
        else JudgeFeedbackRetrievalResult
    )
    validated = model_cls.model_validate(result)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    if validated.released_feedback is not None:
        validate_released_validation_feedback(validated.released_feedback)
    return validated


def validate_initial_campaign_feedback_retrieval_result(
    result: JudgeFeedbackRetrievalResult,
) -> InitialCampaignJudgeFeedbackRetrievalResult:
    """Structurally revalidate retrieval result under initial-campaign bounds (attempt 1-2)."""
    if not isinstance(result, JudgeFeedbackRetrievalResult):
        raise JudgeGatewayValidationError(
            "InitialCampaignJudgeFeedbackRetrievalResult validation failed: invalid type"
        )
    validated = InitialCampaignJudgeFeedbackRetrievalResult.model_validate(result)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    if validated.released_feedback is not None:
        validate_initial_campaign_released_validation_feedback(
            validated.released_feedback
        )
    return validated


# ---------------------------------------------------------------------------
# Cross-contract binding helpers
# ---------------------------------------------------------------------------


def validate_request_acknowledgement_binding(
    request: JudgeRequest,
    acknowledgement: JudgeEvaluationAcknowledgement,
) -> None:
    """Revalidate and verify exact binding between JudgeRequest and acknowledgement."""
    if not isinstance(request, JudgeRequest):
        raise JudgeGatewayValidationError(
            "Request-to-acknowledgement binding failed: invalid request type"
        )
    if not isinstance(acknowledgement, JudgeEvaluationAcknowledgement):
        raise JudgeGatewayValidationError(
            "Request-to-acknowledgement binding failed: invalid acknowledgement type"
        )

    validated_request = validate_judge_request(request)
    validated_ack = validate_evaluation_acknowledgement(acknowledgement)
    _verify_shared_candidate_envelope_fields(
        validated_request,
        validated_ack,
        "Request-to-acknowledgement binding mismatch",
    )


def validate_initial_campaign_request_acknowledgement_binding(
    request: JudgeRequest,
    acknowledgement: JudgeEvaluationAcknowledgement,
) -> None:
    """Enforce attempts 1-2 and verify exact binding between request and acknowledgement."""
    if not isinstance(request, JudgeRequest):
        raise JudgeGatewayValidationError(
            "Initial campaign request-to-acknowledgement binding failed: invalid request type"
        )
    if not isinstance(acknowledgement, JudgeEvaluationAcknowledgement):
        raise JudgeGatewayValidationError(
            "Initial campaign request-to-acknowledgement binding failed: invalid acknowledgement type"
        )

    validated_request = validate_initial_campaign_judge_request(request)
    validated_ack = validate_initial_campaign_evaluation_acknowledgement(
        acknowledgement
    )
    _verify_shared_candidate_envelope_fields(
        validated_request,
        validated_ack,
        "Request-to-acknowledgement binding mismatch",
    )


def validate_retrieval_request_result_binding(
    retrieval_request: JudgeFeedbackRetrievalRequest,
    retrieval_result: JudgeFeedbackRetrievalResult,
) -> None:
    """Revalidate and verify exact binding between retrieval request and result."""
    if not isinstance(retrieval_request, JudgeFeedbackRetrievalRequest):
        raise JudgeGatewayValidationError(
            "Retrieval request-to-result binding failed: invalid request type"
        )
    if not isinstance(retrieval_result, JudgeFeedbackRetrievalResult):
        raise JudgeGatewayValidationError(
            "Retrieval request-to-result binding failed: invalid result type"
        )

    validated_request = validate_feedback_retrieval_request(retrieval_request)
    validated_result = validate_feedback_retrieval_result(retrieval_result)
    _verify_shared_candidate_envelope_fields(
        validated_request,
        validated_result,
        "Retrieval request-to-result binding mismatch",
    )


def validate_initial_campaign_retrieval_request_result_binding(
    retrieval_request: JudgeFeedbackRetrievalRequest,
    retrieval_result: JudgeFeedbackRetrievalResult,
) -> None:
    """Enforce attempts 1-2 and verify exact binding between retrieval request and result."""
    if not isinstance(retrieval_request, JudgeFeedbackRetrievalRequest):
        raise JudgeGatewayValidationError(
            "Initial campaign retrieval binding failed: invalid request type"
        )
    if not isinstance(retrieval_result, JudgeFeedbackRetrievalResult):
        raise JudgeGatewayValidationError(
            "Initial campaign retrieval binding failed: invalid result type"
        )

    validated_request = validate_initial_campaign_feedback_retrieval_request(
        retrieval_request
    )
    validated_result = validate_initial_campaign_feedback_retrieval_result(
        retrieval_result
    )
    _verify_shared_candidate_envelope_fields(
        validated_request,
        validated_result,
        "Retrieval request-to-result binding mismatch",
    )


def _verify_private_released_decision_binding(
    validated_private: JudgeFeedback,
    validated_released: ReleasedValidationFeedback,
) -> None:
    _verify_shared_candidate_envelope_fields(
        validated_private,
        validated_released,
        "Private-to-released feedback binding mismatch",
    )
    for field_name in (
        "judge_policy_version",
        "execution_status",
        "verdict",
        "eligible_for_champion_selection",
        "audit_reference",
    ):
        if getattr(validated_private, field_name) != getattr(
            validated_released, field_name
        ):
            raise JudgeGatewayValidationError(
                f"Private-to-released feedback binding mismatch: {field_name}"
            )


def validate_private_released_feedback_binding(
    private_feedback: JudgeFeedback,
    released_feedback: ReleasedValidationFeedback,
) -> None:
    """Verify structural correspondence between private JudgeFeedback and released projection.

    Performs structural correspondence validation only; does not create,
    authorize, or execute feedback release.
    """
    if not isinstance(private_feedback, JudgeFeedback):
        raise JudgeGatewayValidationError(
            "Private-to-released feedback binding failed: invalid private_feedback type"
        )
    if not isinstance(released_feedback, ReleasedValidationFeedback):
        raise JudgeGatewayValidationError(
            "Private-to-released feedback binding failed: invalid released_feedback type"
        )

    validated_private = validate_judge_feedback(private_feedback)
    validated_released = validate_released_validation_feedback(released_feedback)
    _verify_private_released_decision_binding(validated_private, validated_released)


def validate_initial_campaign_private_released_feedback_binding(
    private_feedback: JudgeFeedback,
    released_feedback: ReleasedValidationFeedback,
) -> None:
    """Enforce attempts 1-2 and verify correspondence between private and released feedback.

    Performs structural correspondence validation only; does not create,
    authorize, or execute feedback release.
    """
    if not isinstance(private_feedback, JudgeFeedback):
        raise JudgeGatewayValidationError(
            "Initial campaign private-to-released binding failed: invalid private_feedback type"
        )
    if not isinstance(released_feedback, ReleasedValidationFeedback):
        raise JudgeGatewayValidationError(
            "Initial campaign private-to-released binding failed: invalid released_feedback type"
        )

    validated_private = validate_initial_campaign_judge_feedback(private_feedback)
    validated_released = validate_initial_campaign_released_validation_feedback(
        released_feedback
    )
    _verify_private_released_decision_binding(validated_private, validated_released)
