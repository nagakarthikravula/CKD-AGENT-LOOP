"""Provisional FrozenChampion and FrozenBaseline contracts for Judge V2 proposal.

These types are isolated Judge-local freeze contracts and are NOT authoritative
shared V4 schemas. Structural validation or binding of these contracts does NOT
perform candidate selection, authorize an operational freeze, prove artifact or
provenance byte integrity, verify optimization closure, or permit final holdout
evaluation access.
"""

from datetime import datetime, timezone
import math
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    ModelWrapValidatorHandler,
    StringConstraints,
    model_validator,
)

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import (
    PortableId,
    Probability,
    SchemaVersion,
    Sha256Hex,
    StrictContract,
)
from contracts.judge_feedback import (
    JudgeFeedback,
    validate_initial_campaign_judge_feedback,
    validate_judge_feedback,
)
from contracts.judge_gateway import (
    ReleasedValidationFeedback,
    validate_initial_campaign_released_validation_feedback,
    validate_released_validation_feedback,
)


INITIAL_CAMPAIGN_DECISION_THRESHOLD = 0.5


class FrozenCandidateValidationError(ValueError):
    """Controlled structural validation error for frozen candidate boundaries."""


def _validate_frozen_utc_timestamp(value: str) -> str:
    """Validate canonical Gregorian UTC timestamp format YYYY-MM-DDTHH:MM:SSZ."""
    year = int(value[0:4])
    month = int(value[5:7])
    day = int(value[8:10])
    hour = int(value[11:13])
    minute = int(value[14:16])
    second = int(value[17:19])

    # Rejects impossible calendar dates, invalid leap days, hour 24, minute 60, leap seconds (:60), and year 0000.
    parsed = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise ValueError("Invalid canonical UTC timestamp format")
    return value


FrozenUtcTimestamp = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=20,
        max_length=20,
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$",
    ),
    AfterValidator(_validate_frozen_utc_timestamp),
]


def _require_exact_initial_campaign_threshold(value: float) -> float:
    """Enforce exact numeric equality to 0.5 without tolerance."""
    if type(value) is bool or not math.isfinite(value) or value != INITIAL_CAMPAIGN_DECISION_THRESHOLD:
        raise ValueError("Initial campaign decision_threshold must equal 0.5")
    return value


InitialCampaignDecisionThreshold = Annotated[
    Probability,
    AfterValidator(_require_exact_initial_campaign_threshold),
]


class FrozenChampion(StrictContract):
    """Provisional structural claim representing a frozen candidate champion."""

    schema_version: SchemaVersion = "1.0.0"
    freeze_id: PortableId
    candidate_reference: CandidateArtifactReference
    dataset_fingerprint: Sha256Hex
    training_protocol_version: PortableId
    development_protocol_version: PortableId
    validation_protocol_version: PortableId
    validation_evaluation_id: PortableId
    judge_policy_version: PortableId
    selection_policy_version: PortableId
    decision_threshold: Probability
    frozen_at_utc: FrozenUtcTimestamp

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_champion_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["FrozenChampion"],
    ) -> "FrozenChampion":
        """Preserve subclass restrictions when initial champions cross general boundaries."""
        if cls is FrozenChampion and isinstance(data, InitialCampaignFrozenChampion):
            InitialCampaignFrozenChampion.model_validate(data)
        return handler(data)


class InitialCampaignFrozenChampion(FrozenChampion):
    """Strict specialization enforcing attempts 1-2 and exact threshold 0.5."""

    candidate_reference: InitialCampaignArtifactReference
    decision_threshold: InitialCampaignDecisionThreshold

    @model_validator(mode="before")
    @classmethod
    def _validate_general_champion_under_initial_policy(cls, data: Any) -> Any:
        """Fully validate a general champion before converting to initial-campaign policy."""
        if type(data) is FrozenChampion:
            validated = FrozenChampion.model_validate(data)
            validate_artifact_identity_binding(
                validated.candidate_reference.identity,
                validated.candidate_reference,
            )
            return validated.model_dump()
        return data


class FrozenBaseline(StrictContract):
    """Provisional structural claim representing a frozen comparison baseline."""

    schema_version: SchemaVersion = "1.0.0"
    baseline_freeze_id: PortableId
    candidate_reference: CandidateArtifactReference
    dataset_fingerprint: Sha256Hex
    training_protocol_version: PortableId
    development_protocol_version: PortableId
    validation_protocol_version: PortableId
    validation_evaluation_id: PortableId
    judge_policy_version: PortableId
    decision_threshold: Probability
    frozen_at_utc: FrozenUtcTimestamp

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_baseline_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["FrozenBaseline"],
    ) -> "FrozenBaseline":
        """Preserve subclass restrictions when initial baselines cross general boundaries."""
        if cls is FrozenBaseline and isinstance(data, InitialCampaignFrozenBaseline):
            InitialCampaignFrozenBaseline.model_validate(data)
        return handler(data)


class InitialCampaignFrozenBaseline(FrozenBaseline):
    """Strict specialization enforcing attempts 1-2 and exact threshold 0.5."""

    candidate_reference: InitialCampaignArtifactReference
    decision_threshold: InitialCampaignDecisionThreshold

    @model_validator(mode="before")
    @classmethod
    def _validate_general_baseline_under_initial_policy(cls, data: Any) -> Any:
        """Fully validate a general baseline before converting to initial-campaign policy."""
        if type(data) is FrozenBaseline:
            validated = FrozenBaseline.model_validate(data)
            validate_artifact_identity_binding(
                validated.candidate_reference.identity,
                validated.candidate_reference,
            )
            return validated.model_dump()
        return data


# ---------------------------------------------------------------------------
# Standalone frozen candidate revalidation helpers
# ---------------------------------------------------------------------------


def validate_frozen_champion(
    champion: FrozenChampion,
) -> FrozenChampion:
    """Structurally revalidate FrozenChampion and nested candidate lineage."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "FrozenChampion validation failed: invalid champion type"
        )
    model_cls = (
        InitialCampaignFrozenChampion
        if isinstance(champion, InitialCampaignFrozenChampion)
        else FrozenChampion
    )
    validated = model_cls.model_validate(champion)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_frozen_champion(
    champion: FrozenChampion,
) -> InitialCampaignFrozenChampion:
    """Structurally revalidate FrozenChampion under initial-campaign bounds (attempt 1-2, threshold 0.5)."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "InitialCampaignFrozenChampion validation failed: invalid champion type"
        )
    validated = InitialCampaignFrozenChampion.model_validate(champion)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_frozen_baseline(
    baseline: FrozenBaseline,
) -> FrozenBaseline:
    """Structurally revalidate FrozenBaseline and nested candidate lineage."""
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "FrozenBaseline validation failed: invalid baseline type"
        )
    model_cls = (
        InitialCampaignFrozenBaseline
        if isinstance(baseline, InitialCampaignFrozenBaseline)
        else FrozenBaseline
    )
    validated = model_cls.model_validate(baseline)
    validate_artifact_identity_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


def validate_initial_campaign_frozen_baseline(
    baseline: FrozenBaseline,
) -> InitialCampaignFrozenBaseline:
    """Structurally revalidate FrozenBaseline under initial-campaign bounds (attempt 1-2, threshold 0.5)."""
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "InitialCampaignFrozenBaseline validation failed: invalid baseline type"
        )
    validated = InitialCampaignFrozenBaseline.model_validate(baseline)
    validate_initial_campaign_artifact_binding(
        validated.candidate_reference.identity,
        validated.candidate_reference,
    )
    return validated


# ---------------------------------------------------------------------------
# Internal shared comparison helpers
# ---------------------------------------------------------------------------


def _verify_frozen_candidate_feedback_shared_fields(
    frozen_record: FrozenChampion | FrozenBaseline,
    feedback: JudgeFeedback | ReleasedValidationFeedback,
    error_prefix: str,
) -> None:
    """Verify exact agreement on all 13 shared lineage, evaluation, and policy fields."""
    if frozen_record.schema_version != feedback.schema_version:
        raise FrozenCandidateValidationError(f"{error_prefix}: schema_version")

    rec_ref = frozen_record.candidate_reference
    fb_ref = feedback.candidate_reference

    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(rec_ref.identity, ident_field) != getattr(
            fb_ref.identity, ident_field
        ):
            raise FrozenCandidateValidationError(f"{error_prefix}: {ident_field}")

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(rec_ref, ref_field) != getattr(fb_ref, ref_field):
            raise FrozenCandidateValidationError(f"{error_prefix}: {ref_field}")

    if frozen_record.validation_evaluation_id != feedback.evaluation_id:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: validation_evaluation_id"
        )
    if frozen_record.validation_protocol_version != feedback.evaluation_protocol_version:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: validation_protocol_version"
        )
    if frozen_record.judge_policy_version != feedback.judge_policy_version:
        raise FrozenCandidateValidationError(f"{error_prefix}: judge_policy_version")


def _verify_champion_feedback_requirements(
    validated_champion: FrozenChampion,
    validated_feedback: JudgeFeedback | ReleasedValidationFeedback,
    error_prefix: str,
) -> None:
    _verify_frozen_candidate_feedback_shared_fields(
        validated_champion,
        validated_feedback,
        error_prefix,
    )
    if validated_feedback.evaluation_scope != "VALIDATION":
        raise FrozenCandidateValidationError(f"{error_prefix}: evaluation_scope")
    if validated_feedback.execution_status != "COMPLETED":
        raise FrozenCandidateValidationError(f"{error_prefix}: execution_status")
    if validated_feedback.verdict != "PASS":
        raise FrozenCandidateValidationError(f"{error_prefix}: verdict")
    if validated_feedback.eligible_for_champion_selection is not True:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: eligible_for_champion_selection"
        )


def _verify_baseline_feedback_requirements(
    validated_baseline: FrozenBaseline,
    validated_feedback: JudgeFeedback,
    error_prefix: str,
) -> None:
    _verify_frozen_candidate_feedback_shared_fields(
        validated_baseline,
        validated_feedback,
        error_prefix,
    )
    if validated_feedback.evaluation_scope != "VALIDATION":
        raise FrozenCandidateValidationError(f"{error_prefix}: evaluation_scope")
    if validated_feedback.execution_status != "COMPLETED":
        raise FrozenCandidateValidationError(f"{error_prefix}: execution_status")
    if validated_feedback.eligible_for_champion_selection is not False:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: eligible_for_champion_selection"
        )
    if validated_feedback.metrics_envelope is None:
        raise FrozenCandidateValidationError(f"{error_prefix}: metrics_envelope")


def _verify_pair_consistency(
    validated_champion: FrozenChampion,
    validated_baseline: FrozenBaseline,
) -> None:
    """Enforce campaign-level alignment and strict role/identity separation between champion and baseline."""
    error_prefix = "Champion-to-baseline pair binding mismatch"

    if validated_champion.schema_version != validated_baseline.schema_version:
        raise FrozenCandidateValidationError(f"{error_prefix}: schema_version")

    champ_ref = validated_champion.candidate_reference
    base_ref = validated_baseline.candidate_reference
    champ_ident = champ_ref.identity
    base_ident = base_ref.identity

    if champ_ident.campaign_id != base_ident.campaign_id:
        raise FrozenCandidateValidationError(f"{error_prefix}: campaign_id")

    for shared_field in (
        "dataset_fingerprint",
        "training_protocol_version",
        "development_protocol_version",
        "validation_protocol_version",
        "judge_policy_version",
        "decision_threshold",
    ):
        if getattr(validated_champion, shared_field) != getattr(
            validated_baseline, shared_field
        ):
            raise FrozenCandidateValidationError(f"{error_prefix}: {shared_field}")

    if champ_ref.split_manifest_id != base_ref.split_manifest_id:
        raise FrozenCandidateValidationError(f"{error_prefix}: split_manifest_id")

    if champ_ident.logical_key() == base_ident.logical_key():
        raise FrozenCandidateValidationError(
            f"{error_prefix}: logical experiment identity must be distinct"
        )
    if champ_ident.execution_key() == base_ident.execution_key():
        raise FrozenCandidateValidationError(
            f"{error_prefix}: execution identity must be distinct"
        )
    if champ_ref.artifact_id == base_ref.artifact_id:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: artifact_id must be distinct"
        )
    if champ_ref.artifact_uri == base_ref.artifact_uri:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: artifact_uri must be distinct"
        )
    if champ_ref.artifact_sha256 == base_ref.artifact_sha256:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: artifact_sha256 must be distinct"
        )
    if (
        validated_champion.validation_evaluation_id
        == validated_baseline.validation_evaluation_id
    ):
        raise FrozenCandidateValidationError(
            f"{error_prefix}: validation_evaluation_id must be distinct"
        )
    if validated_champion.freeze_id == validated_baseline.baseline_freeze_id:
        raise FrozenCandidateValidationError(
            f"{error_prefix}: freeze_id and baseline_freeze_id must be distinct"
        )


# ---------------------------------------------------------------------------
# Cross-contract binding helpers
# ---------------------------------------------------------------------------


def validate_champion_validation_binding(
    champion: FrozenChampion,
    feedback: JudgeFeedback,
) -> None:
    """Revalidate and verify structural binding between FrozenChampion and private JudgeFeedback."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Champion-to-feedback binding failed: invalid champion type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise FrozenCandidateValidationError(
            "Champion-to-feedback binding failed: invalid feedback type"
        )

    validated_champion = validate_frozen_champion(champion)
    validated_feedback = validate_judge_feedback(feedback)
    _verify_champion_feedback_requirements(
        validated_champion,
        validated_feedback,
        "Champion-to-feedback binding mismatch",
    )


def validate_initial_campaign_champion_validation_binding(
    champion: FrozenChampion,
    feedback: JudgeFeedback,
) -> None:
    """Enforce initial-campaign policy and verify FrozenChampion binding to private JudgeFeedback."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Initial campaign champion-to-feedback binding failed: invalid champion type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise FrozenCandidateValidationError(
            "Initial campaign champion-to-feedback binding failed: invalid feedback type"
        )

    validated_champion = validate_initial_campaign_frozen_champion(champion)
    validated_feedback = validate_initial_campaign_judge_feedback(feedback)
    _verify_champion_feedback_requirements(
        validated_champion,
        validated_feedback,
        "Champion-to-feedback binding mismatch",
    )


def validate_baseline_validation_binding(
    baseline: FrozenBaseline,
    feedback: JudgeFeedback,
) -> None:
    """Revalidate and verify structural binding between FrozenBaseline and private JudgeFeedback."""
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "Baseline-to-feedback binding failed: invalid baseline type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise FrozenCandidateValidationError(
            "Baseline-to-feedback binding failed: invalid feedback type"
        )

    validated_baseline = validate_frozen_baseline(baseline)
    validated_feedback = validate_judge_feedback(feedback)
    _verify_baseline_feedback_requirements(
        validated_baseline,
        validated_feedback,
        "Baseline-to-feedback binding mismatch",
    )


def validate_initial_campaign_baseline_validation_binding(
    baseline: FrozenBaseline,
    feedback: JudgeFeedback,
) -> None:
    """Enforce initial-campaign policy and verify FrozenBaseline binding to private JudgeFeedback."""
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "Initial campaign baseline-to-feedback binding failed: invalid baseline type"
        )
    if not isinstance(feedback, JudgeFeedback):
        raise FrozenCandidateValidationError(
            "Initial campaign baseline-to-feedback binding failed: invalid feedback type"
        )

    validated_baseline = validate_initial_campaign_frozen_baseline(baseline)
    validated_feedback = validate_initial_campaign_judge_feedback(feedback)
    _verify_baseline_feedback_requirements(
        validated_baseline,
        validated_feedback,
        "Baseline-to-feedback binding mismatch",
    )


def validate_champion_released_feedback_binding(
    champion: FrozenChampion,
    released_feedback: ReleasedValidationFeedback,
) -> None:
    """Revalidate and verify structural binding between FrozenChampion and ReleasedValidationFeedback."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Champion-to-released feedback binding failed: invalid champion type"
        )
    if not isinstance(released_feedback, ReleasedValidationFeedback):
        raise FrozenCandidateValidationError(
            "Champion-to-released feedback binding failed: invalid released_feedback type"
        )

    validated_champion = validate_frozen_champion(champion)
    validated_released = validate_released_validation_feedback(released_feedback)
    _verify_champion_feedback_requirements(
        validated_champion,
        validated_released,
        "Champion-to-released feedback binding mismatch",
    )


def validate_initial_campaign_champion_released_feedback_binding(
    champion: FrozenChampion,
    released_feedback: ReleasedValidationFeedback,
) -> None:
    """Enforce initial-campaign policy and verify FrozenChampion binding to ReleasedValidationFeedback."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Initial campaign champion-to-released binding failed: invalid champion type"
        )
    if not isinstance(released_feedback, ReleasedValidationFeedback):
        raise FrozenCandidateValidationError(
            "Initial campaign champion-to-released binding failed: invalid released_feedback type"
        )

    validated_champion = validate_initial_campaign_frozen_champion(champion)
    validated_released = validate_initial_campaign_released_validation_feedback(
        released_feedback
    )
    _verify_champion_feedback_requirements(
        validated_champion,
        validated_released,
        "Champion-to-released feedback binding mismatch",
    )


def validate_frozen_candidate_pair(
    champion: FrozenChampion,
    baseline: FrozenBaseline,
) -> None:
    """Revalidate and verify structural consistency and separation between FrozenChampion and FrozenBaseline."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Frozen candidate pair validation failed: invalid champion type"
        )
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "Frozen candidate pair validation failed: invalid baseline type"
        )

    validated_champion = validate_frozen_champion(champion)
    validated_baseline = validate_frozen_baseline(baseline)
    _verify_pair_consistency(validated_champion, validated_baseline)


def validate_initial_campaign_frozen_candidate_pair(
    champion: FrozenChampion,
    baseline: FrozenBaseline,
) -> None:
    """Enforce initial-campaign policy and verify structural consistency between champion and baseline."""
    if not isinstance(champion, FrozenChampion):
        raise FrozenCandidateValidationError(
            "Initial campaign frozen pair validation failed: invalid champion type"
        )
    if not isinstance(baseline, FrozenBaseline):
        raise FrozenCandidateValidationError(
            "Initial campaign frozen pair validation failed: invalid baseline type"
        )

    validated_champion = validate_initial_campaign_frozen_champion(champion)
    validated_baseline = validate_initial_campaign_frozen_baseline(baseline)
    _verify_pair_consistency(validated_champion, validated_baseline)
