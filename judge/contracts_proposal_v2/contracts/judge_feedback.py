"""Provisional private JudgeFeedback contracts for the isolated Judge V2 proposal.

These types represent a private Judge-side evaluation record and are NOT
authoritative shared V4 schemas or Agent-facing responses. Structural
validation of JudgeFeedback does not authorize evaluation, verify gate
completeness, approve a champion, or authorize feedback release.
"""

from typing import Any, Literal

from pydantic import (
    ModelWrapValidatorHandler,
    StrictBool,
    ValidationInfo,
    model_validator,
)

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import (
    NonNegativeFloat,
    PortableId,
    SchemaVersion,
    StrictContract,
)
from contracts.gate_result import (
    AGGREGATE_FEEDBACK_CODE,
    GateResult,
    validate_gate_result,
)
from contracts.judge_request import (
    JudgeRequest,
    validate_initial_campaign_judge_request,
    validate_judge_request,
)
from contracts.metrics_envelope import (
    InitialCampaignJudgeMetricsEnvelope,
    JudgeMetricsEnvelope,
    validate_initial_campaign_metrics_envelope,
    validate_initial_campaign_request_metrics_binding,
    validate_metrics_envelope,
    validate_request_metrics_binding,
)


JudgeExecutionStatus = Literal[
    "COMPLETED",
    "REJECTED",
    "FAILED",
]

JudgeVerdict = Literal[
    "PASS",
    "FAIL",
    "INCONCLUSIVE",
]

JudgeFeedbackCode = Literal[
    "ALL_REQUIRED_GATES_PASSED",
    "INVALID_JUDGE_REQUEST",
    "UNSUPPORTED_SCHEMA_VERSION",
    "CANDIDATE_NOT_SUCCESSFUL",
    "ARTIFACT_NOT_FOUND",
    "ARTIFACT_INTEGRITY_FAILED",
    "ARTIFACT_ORIGIN_UNTRUSTED",
    "PROVENANCE_MISMATCH",
    "PROVENANCE_INCOMPLETE",
    "DATASET_MISMATCH",
    "FEATURE_SCHEMA_MISMATCH",
    "CONFIGURATION_POLICY_VIOLATION",
    "UNSUPPORTED_EVALUATION_PROTOCOL",
    "LEAKAGE_DETECTED",
    "LEAKAGE_EVIDENCE_INCOMPLETE",
    "INVALID_PROBABILITIES",
    "UNDEFINED_REQUIRED_METRIC",
    "METRIC_MISMATCH",
    "PERFORMANCE_GATE_FAILED",
    "BASELINE_COMPARISON_FAILED",
    "EXCESSIVE_FOLD_VARIATION",
    "GENERALIZATION_GATE_FAILED",
    "CALIBRATION_GATE_FAILED",
    "GATE_CONFIGURATION_INCOMPLETE",
    "DUMMY_BASELINE_NOT_ELIGIBLE",
    "VALIDATION_NOT_AUTHORIZED",
    "VALIDATION_BUDGET_EXHAUSTED",
    "DUPLICATE_EVALUATION",
    "EVALUATION_IDENTITY_CONFLICT",
    "EVALUATION_FAILED",
    "EVALUATION_INTERRUPTED",
    "TRACKING_FAILED",
    "OPTIMIZATION_NOT_CLOSED",
    "FEEDBACK_RELEASE_NOT_AUTHORIZED",
    "REPRODUCIBILITY_EVIDENCE_INCOMPLETE",
]


class JudgeFeedbackValidationError(ValueError):
    """Controlled validation error raised on JudgeFeedback or binding failure."""


def _verify_feedback_metrics_consistency(
    feedback: "JudgeFeedback",
    envelope: JudgeMetricsEnvelope,
) -> None:
    """Verify exact agreement on all 14 shared fields between feedback and metrics envelope."""
    for field_name in (
        "schema_version",
        "evaluation_id",
        "evaluation_scope",
        "evaluation_protocol_version",
        "judge_policy_version",
    ):
        if getattr(feedback, field_name) != getattr(envelope, field_name):
            raise ValueError(f"Feedback-to-metrics binding mismatch: {field_name}")

    fb_ref = feedback.candidate_reference
    env_ref = envelope.candidate_reference

    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(fb_ref.identity, ident_field) != getattr(
            env_ref.identity, ident_field
        ):
            raise ValueError(f"Feedback-to-metrics binding mismatch: {ident_field}")

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(fb_ref, ref_field) != getattr(env_ref, ref_field):
            raise ValueError(f"Feedback-to-metrics binding mismatch: {ref_field}")


class JudgeFeedback(StrictContract):
    """Provisional private Judge-side evaluation feedback record (VALIDATION scope)."""

    schema_version: SchemaVersion = "1.0.0"
    evaluation_id: PortableId
    candidate_reference: CandidateArtifactReference
    evaluation_scope: Literal["VALIDATION"]
    evaluation_protocol_version: PortableId
    judge_policy_version: PortableId
    execution_status: JudgeExecutionStatus
    verdict: JudgeVerdict
    eligible_for_champion_selection: StrictBool
    metrics_envelope: JudgeMetricsEnvelope | None = None
    gate_results: tuple[GateResult, ...] = ()
    feedback_codes: tuple[JudgeFeedbackCode, ...]
    audit_reference: PortableId
    mlflow_run_id: PortableId | None = None
    duration_seconds: NonNegativeFloat | None = None

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_feedback_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["JudgeFeedback"],
        info: ValidationInfo,
    ) -> "JudgeFeedback":
        """Preserve subclass restrictions when initial feedback crosses general boundaries."""
        if cls is JudgeFeedback and isinstance(data, InitialCampaignJudgeFeedback):
            InitialCampaignJudgeFeedback.model_validate(data)
        if info.mode == "json" and isinstance(data, dict):
            normalized = dict(data)
            if isinstance(normalized.get("feedback_codes"), list):
                normalized["feedback_codes"] = tuple(normalized["feedback_codes"])
            if isinstance(normalized.get("gate_results"), list):
                normalized["gate_results"] = tuple(
                    {**gate, "safe_context": tuple(gate["safe_context"])}
                    if isinstance(gate, dict) and isinstance(gate.get("safe_context"), list)
                    else gate
                    for gate in normalized["gate_results"]
                )
            return handler(normalized)
        return handler(data)

    @model_validator(mode="after")
    def _validate_structural_consistency(self) -> "JudgeFeedback":
        if not self.feedback_codes:
            raise ValueError("feedback_codes must not be empty")
        if len(set(self.feedback_codes)) != len(self.feedback_codes):
            raise ValueError("Duplicate feedback_codes are not permitted")

        seen_gate_ids: set[str] = set()
        for gate in self.gate_results:
            if gate.gate_id in seen_gate_ids:
                raise ValueError("Duplicate gate_results gate_id values are not permitted")
            seen_gate_ids.add(gate.gate_id)
            if gate.feedback_code is not None and gate.feedback_code not in self.feedback_codes:
                raise ValueError(
                    "Non-null gate feedback_code must appear in feedback_codes"
                )

        if self.metrics_envelope is not None:
            _verify_feedback_metrics_consistency(self, self.metrics_envelope)

        if self.execution_status == "REJECTED":
            if self.metrics_envelope is not None:
                raise ValueError("REJECTED feedback must not include metrics_envelope")
            if self.verdict == "PASS":
                raise ValueError("REJECTED feedback must not have PASS verdict")
            if self.eligible_for_champion_selection:
                raise ValueError("REJECTED feedback must not be champion-eligible")

        if self.execution_status == "FAILED":
            if self.verdict == "PASS":
                raise ValueError("FAILED feedback must not have PASS verdict")
            if self.eligible_for_champion_selection:
                raise ValueError("FAILED feedback must not be champion-eligible")

        has_blocking_fail = any(
            g.blocking and g.outcome == "FAIL" for g in self.gate_results
        )
        has_blocking_inconclusive = any(
            g.blocking and g.outcome == "INCONCLUSIVE" for g in self.gate_results
        )
        has_blocking_pass = any(
            g.blocking and g.outcome == "PASS" for g in self.gate_results
        )

        if self.verdict == "PASS":
            if self.execution_status != "COMPLETED":
                raise ValueError("PASS verdict requires COMPLETED execution_status")
            if self.metrics_envelope is None:
                raise ValueError("PASS verdict requires a non-null metrics_envelope")
            if not self.gate_results:
                raise ValueError("PASS verdict requires non-empty gate_results")
            if self.feedback_codes != (AGGREGATE_FEEDBACK_CODE,):
                raise ValueError(
                    "PASS verdict requires ALL_REQUIRED_GATES_PASSED as sole feedback_code"
                )
            if has_blocking_fail or has_blocking_inconclusive:
                raise ValueError(
                    "PASS verdict must not contain blocking FAIL or INCONCLUSIVE gates"
                )
            if not has_blocking_pass:
                raise ValueError("PASS verdict requires at least one blocking PASS gate")
        elif self.verdict == "FAIL":
            if self.eligible_for_champion_selection:
                raise ValueError("FAIL verdict must not be champion-eligible")
            if AGGREGATE_FEEDBACK_CODE in self.feedback_codes:
                raise ValueError("FAIL verdict must not include ALL_REQUIRED_GATES_PASSED")
            if not has_blocking_fail:
                raise ValueError("FAIL verdict requires at least one blocking FAIL gate")
        elif self.verdict == "INCONCLUSIVE":
            if self.eligible_for_champion_selection:
                raise ValueError("INCONCLUSIVE verdict must not be champion-eligible")
            if AGGREGATE_FEEDBACK_CODE in self.feedback_codes:
                raise ValueError(
                    "INCONCLUSIVE verdict must not include ALL_REQUIRED_GATES_PASSED"
                )
            if has_blocking_fail:
                raise ValueError(
                    "INCONCLUSIVE verdict must not hide a recorded blocking FAIL gate"
                )

        return self


class InitialCampaignJudgeFeedback(JudgeFeedback):
    """Strict specialization enforcing initial campaign attempts 1 or 2."""

    candidate_reference: InitialCampaignArtifactReference
    metrics_envelope: InitialCampaignJudgeMetricsEnvelope | None = None

    @model_validator(mode="before")
    @classmethod
    def _validate_general_feedback_under_initial_policy(cls, data: Any) -> Any:
        """Validate general feedback completely before converting to initial policy."""
        if type(data) is JudgeFeedback:
            validated = validate_judge_feedback(data)
            return validated.model_dump()
        return data


def validate_judge_feedback(
    feedback: JudgeFeedback,
) -> JudgeFeedback:
    """Structurally revalidate JudgeFeedback and all nested references, envelopes, and gates."""
    if not isinstance(feedback, JudgeFeedback):
        raise JudgeFeedbackValidationError(
            "JudgeFeedback validation failed: invalid feedback type"
        )

    feedback_model = (
        InitialCampaignJudgeFeedback
        if isinstance(feedback, InitialCampaignJudgeFeedback)
        else JudgeFeedback
    )
    validated = feedback_model.model_validate(feedback)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    if validated.metrics_envelope is not None:
        validate_metrics_envelope(validated.metrics_envelope)
    for gate in validated.gate_results:
        validate_gate_result(gate)
    return validated


def validate_initial_campaign_judge_feedback(
    feedback: JudgeFeedback,
) -> InitialCampaignJudgeFeedback:
    """Structurally revalidate JudgeFeedback under initial-campaign attempt bounds (1-2)."""
    if not isinstance(feedback, JudgeFeedback):
        raise JudgeFeedbackValidationError(
            "InitialCampaignJudgeFeedback validation failed: invalid feedback type"
        )

    validated = InitialCampaignJudgeFeedback.model_validate(feedback)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    if validated.metrics_envelope is not None:
        validate_initial_campaign_metrics_envelope(validated.metrics_envelope)
    for gate in validated.gate_results:
        validate_gate_result(gate)
    return validated


def _verify_request_feedback_candidate_binding(
    validated_request: JudgeRequest,
    validated_feedback: JudgeFeedback,
) -> None:
    """Compare all 13 shared request-to-candidate binding fields."""
    for field_name in (
        "schema_version",
        "evaluation_id",
        "evaluation_scope",
        "evaluation_protocol_version",
    ):
        if getattr(validated_request, field_name) != getattr(
            validated_feedback, field_name
        ):
            raise JudgeFeedbackValidationError(
                f"Request-to-feedback binding mismatch: {field_name}"
            )

    req_ref = validated_request.candidate_reference
    fb_ref = validated_feedback.candidate_reference

    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(req_ref.identity, ident_field) != getattr(
            fb_ref.identity, ident_field
        ):
            raise JudgeFeedbackValidationError(
                f"Request-to-feedback binding mismatch: {ident_field}"
            )

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(req_ref, ref_field) != getattr(fb_ref, ref_field):
            raise JudgeFeedbackValidationError(
                f"Request-to-feedback binding mismatch: {ref_field}"
            )


def validate_request_feedback_binding(
    request: JudgeRequest,
    feedback: JudgeFeedback,
) -> None:
    """Revalidate and verify exact binding between JudgeRequest and JudgeFeedback."""
    if not isinstance(request, JudgeRequest):
        raise JudgeFeedbackValidationError(
            "Request-to-feedback binding failed: invalid request type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise JudgeFeedbackValidationError(
            "Request-to-feedback binding failed: invalid feedback type"
        )

    validated_request = validate_judge_request(request)
    validated_feedback = validate_judge_feedback(feedback)
    _verify_request_feedback_candidate_binding(validated_request, validated_feedback)
    if validated_feedback.metrics_envelope is not None:
        validate_request_metrics_binding(
            validated_request,
            validated_feedback.metrics_envelope,
        )


def validate_initial_campaign_request_feedback_binding(
    request: JudgeRequest,
    feedback: JudgeFeedback,
) -> None:
    """Enforce attempts 1-2 and verify exact binding between request and feedback."""
    if not isinstance(request, JudgeRequest):
        raise JudgeFeedbackValidationError(
            "Initial campaign request-to-feedback binding failed: invalid request type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise JudgeFeedbackValidationError(
            "Initial campaign request-to-feedback binding failed: invalid feedback type"
        )

    validated_request = validate_initial_campaign_judge_request(request)
    validated_feedback = validate_initial_campaign_judge_feedback(feedback)
    _verify_request_feedback_candidate_binding(validated_request, validated_feedback)
    if validated_feedback.metrics_envelope is not None:
        validate_initial_campaign_request_metrics_binding(
            validated_request,
            validated_feedback.metrics_envelope,
        )
