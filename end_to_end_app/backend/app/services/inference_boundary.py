from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, Protocol

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ModelUnavailableError
from app.models.entities import Patient
from app.services.observation_service import list_patient_observations_as_of
from app.services.patient_service import get_patient_or_404


class EligibilityStatus(str, Enum):
    UNDETERMINED_AWAITING_CONTRACT = "UNDETERMINED_AWAITING_CONTRACT"
    INSUFFICIENT_CLINICAL_INPUTS = "INSUFFICIENT_CLINICAL_INPUTS"
    ELIGIBLE_PENDING_MODEL = "ELIGIBLE_PENDING_MODEL"
    BLOCKED_ARCHIVED_PATIENT = "BLOCKED_ARCHIVED_PATIENT"


class ReleaseVerificationStatus(str, Enum):
    UNAVAILABLE = "UNAVAILABLE"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"
    INCOMPATIBLE = "INCOMPATIBLE"
    REVOKED = "REVOKED"


RELEASE_VERIFICATION_CATEGORIES: tuple[str, ...] = (
    "model_identity",
    "artifact_identity",
    "manifest_identity",
    "trusted_artifact_origin",
    "artifact_integrity",
    "release_authorization",
    "preprocessing_correspondence",
    "feature_schema_compatibility",
    "runtime_compatibility",
    "authorized_artifact_loading",
    "release_limitations",
    "revocation_or_unavailability",
)


@dataclass(frozen=True)
class ReleaseVerificationMetadata:
    """Provisional holder for future upstream release verification inputs (non-authoritative)."""

    model_identity: Optional[str] = None
    artifact_identity: Optional[str] = None
    manifest_identity: Optional[str] = None
    trusted_artifact_origin: Optional[str] = None
    artifact_sha256: Optional[str] = None
    release_authorized: bool = False
    preprocessing_correspondence_verified: bool = False
    feature_schema_compatible: bool = False
    runtime_compatible: bool = False
    authorized_loader_verified: bool = False
    release_limitations: tuple[str, ...] = ()
    revoked: bool = False


@dataclass(frozen=True)
class ReleaseVerificationResult:
    """Fail-closed release verification outcome; checksum match alone never authorizes inference."""

    status: ReleaseVerificationStatus
    is_authorized: bool
    checked_categories: tuple[str, ...]
    missing_or_failed_categories: tuple[str, ...]
    message: str


def verify_provisional_release_metadata(
    metadata: Optional[ReleaseVerificationMetadata],
) -> ReleaseVerificationResult:
    """Evaluate provisional release metadata; always fails closed while prediction is disabled."""
    if not settings.prediction_enabled:
        return ReleaseVerificationResult(
            status=ReleaseVerificationStatus.NOT_AUTHORIZED,
            is_authorized=False,
            checked_categories=RELEASE_VERIFICATION_CATEGORIES,
            missing_or_failed_categories=("release_authorization", "authorized_artifact_loading"),
            message="Model prediction activation is disabled; no release is authorized.",
        )

    if metadata is None:
        return ReleaseVerificationResult(
            status=ReleaseVerificationStatus.UNAVAILABLE,
            is_authorized=False,
            checked_categories=RELEASE_VERIFICATION_CATEGORIES,
            missing_or_failed_categories=RELEASE_VERIFICATION_CATEGORIES,
            message="Approved release metadata is unavailable.",
        )

    if metadata.revoked:
        return ReleaseVerificationResult(
            status=ReleaseVerificationStatus.REVOKED,
            is_authorized=False,
            checked_categories=RELEASE_VERIFICATION_CATEGORIES,
            missing_or_failed_categories=("revocation_or_unavailability",),
            message="Model release has been revoked.",
        )

    failures: list[str] = []
    if not metadata.model_identity:
        failures.append("model_identity")
    if not metadata.artifact_identity:
        failures.append("artifact_identity")
    if not metadata.manifest_identity:
        failures.append("manifest_identity")
    if not metadata.trusted_artifact_origin:
        failures.append("trusted_artifact_origin")
    if not metadata.artifact_sha256:
        failures.append("artifact_integrity")
    if not metadata.release_authorized:
        failures.append("release_authorization")
    if not metadata.preprocessing_correspondence_verified:
        failures.append("preprocessing_correspondence")
    if not metadata.feature_schema_compatible:
        failures.append("feature_schema_compatibility")
    if not metadata.runtime_compatible:
        failures.append("runtime_compatibility")
    if not metadata.authorized_loader_verified:
        failures.append("authorized_artifact_loading")

    if failures:
        status = (
            ReleaseVerificationStatus.INCOMPATIBLE
            if any(c in failures for c in ("preprocessing_correspondence", "feature_schema_compatibility", "runtime_compatibility"))
            else ReleaseVerificationStatus.NOT_AUTHORIZED
        )
        return ReleaseVerificationResult(
            status=status,
            is_authorized=False,
            checked_categories=RELEASE_VERIFICATION_CATEGORIES,
            missing_or_failed_categories=tuple(failures),
            message="Release metadata failed mandatory verification categories; checksum alone is insufficient.",
        )

    # Even if all provisional fields are populated, no artifact loader is authorized yet.
    return ReleaseVerificationResult(
        status=ReleaseVerificationStatus.NOT_AUTHORIZED,
        is_authorized=False,
        checked_categories=RELEASE_VERIFICATION_CATEGORIES,
        missing_or_failed_categories=("authorized_artifact_loading",),
        message="Controlled artifact loading is not authorized in this phase.",
    )


@dataclass(frozen=True)
class InputEligibilityResult:
    """Provisional clinical input eligibility assessment (never fabricates missing history)."""

    patient_id: str
    patient_code: str
    registration_status: str
    operational_status: str
    eligibility_status: EligibilityStatus
    observation_count_as_of_cutoff: int
    available_observation_types: tuple[str, ...]
    unknown_history_fields: tuple[str, ...]
    missing_notes: tuple[str, ...]
    authoritative_contract_approved: bool = False
    model_available: bool = False


def assess_provisional_input_eligibility(
    session: Session,
    *,
    patient_id: str,
    cutoff_at: Optional[datetime] = None,
) -> InputEligibilityResult:
    """Inspect patient registration, unknown medical history, and observations up to cutoff."""
    patient: Patient = get_patient_or_404(session, patient_id)
    effective_cutoff = cutoff_at or datetime.now(timezone.utc)
    obs_res = list_patient_observations_as_of(
        session,
        patient_id=patient.id,
        cutoff_at=effective_cutoff,
        include_archived_patient=True,
    )
    available_types = tuple(
        sorted({o.observation_type for o in obs_res.items if not o.is_missing and o.numeric_value is not None})
    )
    unknown_history: list[str] = []
    if patient.diabetes_history == "UNKNOWN":
        unknown_history.append("diabetes_history")
    if patient.hypertension_history == "UNKNOWN":
        unknown_history.append("hypertension_history")

    notes: list[str] = []
    if patient.operational_status == "ARCHIVED" or not patient.is_active:
        status = EligibilityStatus.BLOCKED_ARCHIVED_PATIENT
        notes.append("Patient is archived and excluded from new inference workflows.")
    elif not available_types:
        status = EligibilityStatus.INSUFFICIENT_CLINICAL_INPUTS
        notes.append("No non-missing clinical observations recorded up to the cutoff.")
    else:
        status = EligibilityStatus.UNDETERMINED_AWAITING_CONTRACT
        notes.append("Authoritative upstream model feature contract and longitudinal rules remain pending.")

    return InputEligibilityResult(
        patient_id=patient.id,
        patient_code=patient.patient_code,
        registration_status=patient.registration_status,
        operational_status=patient.operational_status,
        eligibility_status=status,
        observation_count_as_of_cutoff=len(obs_res.items),
        available_observation_types=available_types,
        unknown_history_fields=tuple(unknown_history),
        missing_notes=tuple(notes),
        authoritative_contract_approved=False,
        model_available=False,
    )


@dataclass(frozen=True)
class ProvisionalInferenceResult:
    """Provisional inference response contract; never returns numeric probabilities while disabled."""

    prediction_executed: bool
    model_available: bool
    target_name: str
    prediction_horizon_months: int
    probability: Optional[float]
    explanation_available: bool
    status_code: str
    message: str
    release_verification: ReleaseVerificationResult
    extra_metadata: dict[str, Any] = field(default_factory=dict)


class InferenceProviderProtocol(Protocol):
    """Abstract provisional inference provider boundary."""

    def check_availability(self) -> ReleaseVerificationResult: ...

    def predict(
        self,
        *,
        eligibility: InputEligibilityResult,
        release_metadata: Optional[ReleaseVerificationMetadata] = None,
    ) -> ProvisionalInferenceResult: ...


class FailClosedInferenceProvider:
    """Default fail-closed provider: never loads artifacts or emits numeric predictions."""

    TARGET_NAME = "simulated_decline_5pct_12m"
    HORIZON_MONTHS = 12

    def check_availability(self) -> ReleaseVerificationResult:
        return verify_provisional_release_metadata(None)

    def predict(
        self,
        *,
        eligibility: InputEligibilityResult,
        release_metadata: Optional[ReleaseVerificationMetadata] = None,
    ) -> ProvisionalInferenceResult:
        verification = verify_provisional_release_metadata(release_metadata)
        raise ModelUnavailableError(
            "Approved model integration is not authorized; inference provider failed closed."
        )
