from datetime import datetime, timedelta, timezone
import math
import re
import unicodedata
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.clinical_catalog import (
    CLINICAL_PARAMETERS,
    validate_and_normalize_observation,
)


SyntheticSex = Literal["FEMALE", "MALE", "OTHER", "UNKNOWN"]
HistoryResponse = Literal["YES", "NO", "UNKNOWN"]
PatientOperationalStatus = Literal["ACTIVE", "INACTIVE", "ARCHIVED"]
PatientStatusSource = Literal["SYSTEM", "MANUAL"]
RegistrationStatus = Literal["COMPLETE", "INCOMPLETE"]
AssessmentStatus = Literal[
    "DRAFT",
    "VALIDATED",
    "SUBMITTED_AWAITING_MODEL",
    "CANCELLED",
    "UNAVAILABLE",
    "READY_FOR_MODEL",
    "COMPLETED",
]
PredictionStatus = Literal["UNAVAILABLE", "NOT_EXECUTED"]

OBSERVATION_CATALOG: dict[str, dict[str, str]] = {
    key: {"label": spec.label, "unit": spec.canonical_unit}
    for key, spec in CLINICAL_PARAMETERS.items()
}


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

PATIENT_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,63}$")


def validate_and_normalize_patient_name(value: str) -> str:
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise ValueError("Enter a valid patient name.")
    cleaned = re.sub(r"\s+", " ", value.strip())
    if not cleaned:
        raise ValueError("Enter the patient's name.")
    if len(cleaned) > 120:
        raise ValueError("The patient name exceeds the permitted length.")
    non_space = [ch for ch in cleaned if not ch.isspace()]
    if non_space and all(ch.isdigit() for ch in non_space):
        raise ValueError("Patient names cannot contain only numbers.")
    letter_count = sum(1 for ch in cleaned if unicodedata.category(ch).startswith("L"))
    if letter_count < 2:
        raise ValueError("Enter a patient name containing at least two letters.")
    return cleaned


# --- APP-A08: Clinical Dashboard ---


class DashboardPatientSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_code: str
    display_name: str
    is_active: bool
    created_at: datetime


class DashboardObservationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    observation_type: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    unit: Optional[str] = None


class DashboardAssessmentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    assessment_status: AssessmentStatus
    prediction_status: PredictionStatus
    has_research_prediction: bool = False
    research_prediction_score_percent: Optional[float] = None
    research_risk_category: Optional[str] = None
    research_executed_at: Optional[datetime] = None
    assessment_cutoff_at: datetime
    updated_at: datetime


class ClinicalDashboardResponse(BaseModel):
    total_patients: int
    active_patients: int
    archived_patients: int
    total_observations: int
    total_assessments: int
    draft_assessments: int
    submitted_assessments: int
    completed_assessments: int = 0
    saved_without_prediction: int = 0
    recent_patients: list[DashboardPatientSummary]
    recent_observations: list[DashboardObservationSummary]
    recent_assessments: list[DashboardAssessmentSummary]
    model_available: bool
    prediction_enabled: bool
    synthetic_only: bool


# --- APP-A09: Patient Management ---


class PatientCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_code: Optional[str] = Field(default=None, min_length=3, max_length=64)
    display_name: str = Field(min_length=2, max_length=120)
    synthetic_age_years: int = Field(ge=0, le=120)
    synthetic_sex: SyntheticSex
    diabetes_history: HistoryResponse = "UNKNOWN"
    hypertension_history: HistoryResponse = "UNKNOWN"
    registration_mode: Optional[RegistrationStatus] = None
    observed_at: Optional[datetime] = None
    observations: list["ObservationBulkEntry"] = Field(default_factory=list, max_length=25)

    @field_validator("patient_code")
    @classmethod
    def validate_patient_code(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            return None
        if not PATIENT_CODE_PATTERN.match(normalized):
            raise ValueError(
                "Patient code must be 3-64 uppercase alphanumeric or hyphen characters."
            )
        return normalized

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        return validate_and_normalize_patient_name(value)

    @field_validator("observed_at")
    @classmethod
    def normalize_observed_at(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        utc_dt = _to_utc(value)
        if utc_dt > datetime.now(timezone.utc) + timedelta(minutes=10):
            raise ValueError("Observation timestamp cannot be in the future.")
        return utc_dt

    @model_validator(mode="after")
    def validate_registration_completeness(self) -> "PatientCreateRequest":
        seen: set[str] = set()
        present_required: set[str] = set()
        for entry in self.observations:
            if entry.observation_type in seen:
                raise ValueError(
                    f"Duplicate observation type '{entry.observation_type}' in registration."
                )
            seen.add(entry.observation_type)
            if not entry.is_missing and entry.numeric_value is not None:
                present_required.add(entry.observation_type)

        if self.observations and self.observed_at is None:
            raise ValueError("Observation date and time is required when recording measurements.")

        if self.registration_mode == "COMPLETE":
            if self.observed_at is None:
                raise ValueError("Observation date and time is required to complete registration.")
            missing = [
                p
                for p in ("serum_creatinine", "systolic_bp", "diastolic_bp")
                if p not in present_required
            ]
            if missing:
                raise ValueError(
                    "Complete registration requires serum_creatinine, systolic_bp, and diastolic_bp."
                )
        return self


class PatientCompleteRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    synthetic_age_years: Optional[int] = Field(default=None, ge=0, le=120)
    synthetic_sex: Optional[SyntheticSex] = None
    diabetes_history: Optional[HistoryResponse] = None
    hypertension_history: Optional[HistoryResponse] = None
    observed_at: Optional[datetime] = None
    observations: list["ObservationBulkEntry"] = Field(default_factory=list, max_length=25)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_and_normalize_patient_name(value)

    @field_validator("observed_at")
    @classmethod
    def normalize_observed_at(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        utc_dt = _to_utc(value)
        if utc_dt > datetime.now(timezone.utc) + timedelta(minutes=10):
            raise ValueError("Observation timestamp cannot be in the future.")
        return utc_dt


class PatientStatusActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["mark_inactive", "reactivate", "confirm_monitoring", "archive", "restore"]
    reason: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_reason(self) -> "PatientStatusActionRequest":
        if self.action in ("mark_inactive", "archive"):
            cleaned = (self.reason or "").strip()
            if len(cleaned) < 3:
                raise ValueError("A clear reason (at least 3 characters) is required.")
            self.reason = cleaned
        elif self.reason is not None:
            self.reason = self.reason.strip() or None
        return self


class PatientUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    synthetic_age_years: Optional[int] = Field(default=None, ge=0, le=120)
    synthetic_sex: Optional[SyntheticSex] = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_and_normalize_patient_name(value)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "PatientUpdateRequest":
        if (
            self.display_name is None
            and self.synthetic_age_years is None
            and self.synthetic_sex is None
        ):
            raise ValueError("At least one patient detail field must be provided.")
        return self


class PatientRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_code: str
    display_name: str
    synthetic_age_years: Optional[int] = None
    synthetic_sex: Optional[SyntheticSex] = None
    is_synthetic: bool
    is_active: bool
    registration_status: RegistrationStatus = "COMPLETE"
    diabetes_history: HistoryResponse = "UNKNOWN"
    hypertension_history: HistoryResponse = "UNKNOWN"
    operational_status: PatientOperationalStatus = "ACTIVE"
    status_source: PatientStatusSource = "SYSTEM"
    status_reason: Optional[str] = None
    status_changed_at: Optional[datetime] = None
    last_meaningful_activity_at: Optional[datetime] = None
    inactivity_reviewed_at: Optional[datetime] = None
    days_since_last_activity: Optional[int] = None
    inactivity_review_required: bool = False
    inactivity_review_days: int = 90
    missing_registration_fields: list[str] = Field(default_factory=list)
    archived_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class PatientListResponse(BaseModel):
    items: list[PatientRecordResponse]
    total: int
    limit: int
    offset: int


class PatientSummaryResponse(BaseModel):
    patient: PatientRecordResponse
    observation_count: int
    latest_observed_at: Optional[datetime] = None
    assessment_count: int
    draft_assessment_count: int
    submitted_assessment_count: int


# --- APP-A10: Clinical Observations & Trends ---


class ObservationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_type: str = Field(min_length=1, max_length=64)
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool = False
    unit: str = Field(min_length=1, max_length=32)

    canonical_value: Optional[float] = Field(default=None, exclude=True)
    canonical_unit: Optional[str] = Field(default=None, exclude=True)
    original_value: Optional[float] = Field(default=None, exclude=True)
    original_unit: Optional[str] = Field(default=None, exclude=True)
    conversion_rule_version: Optional[str] = Field(default=None, exclude=True)

    @field_validator("observed_at")
    @classmethod
    def normalize_and_check_observed_at(cls, value: datetime) -> datetime:
        utc_dt = _to_utc(value)
        if utc_dt > datetime.now(timezone.utc) + timedelta(minutes=10):
            raise ValueError("Observation timestamp cannot be in the future.")
        return utc_dt

    @field_validator("observation_type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in CLINICAL_PARAMETERS:
            raise ValueError(
                f"Unsupported observation type '{value}'. Supported: {', '.join(sorted(CLINICAL_PARAMETERS))}."
            )
        return normalized

    @field_validator("numeric_value")
    @classmethod
    def validate_finite_non_negative(cls, value: Optional[float]) -> Optional[float]:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("Measurement value must be a finite number.")
        if value < 0:
            raise ValueError("Measurement value must be non-negative.")
        return value

    @model_validator(mode="after")
    def validate_unit_and_missing(self) -> "ObservationCreateRequest":
        c_val, c_unit, o_val, o_unit, rule_ver = validate_and_normalize_observation(
            observation_type=self.observation_type,
            numeric_value=self.numeric_value,
            is_missing=self.is_missing,
            raw_unit=self.unit,
        )
        self.canonical_value = c_val
        self.canonical_unit = c_unit
        self.original_value = o_val
        self.original_unit = o_unit
        self.conversion_rule_version = rule_ver
        return self


class ObservationBulkEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_type: str = Field(min_length=1, max_length=64)
    numeric_value: Optional[float] = None
    is_missing: bool = False
    unit: str = Field(min_length=1, max_length=32)

    canonical_value: Optional[float] = Field(default=None, exclude=True)
    canonical_unit: Optional[str] = Field(default=None, exclude=True)
    original_value: Optional[float] = Field(default=None, exclude=True)
    original_unit: Optional[str] = Field(default=None, exclude=True)
    conversion_rule_version: Optional[str] = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def normalize_entry(self) -> "ObservationBulkEntry":
        self.observation_type = self.observation_type.strip().lower()
        c_val, c_unit, o_val, o_unit, rule_ver = validate_and_normalize_observation(
            observation_type=self.observation_type,
            numeric_value=self.numeric_value,
            is_missing=self.is_missing,
            raw_unit=self.unit,
        )
        self.canonical_value = c_val
        self.canonical_unit = c_unit
        self.original_value = o_val
        self.original_unit = o_unit
        self.conversion_rule_version = rule_ver
        return self


class ObservationBulkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: datetime
    entries: list[ObservationBulkEntry] = Field(min_length=1, max_length=25)

    @field_validator("observed_at")
    @classmethod
    def normalize_bulk_observed_at(cls, value: datetime) -> datetime:
        utc_dt = _to_utc(value)
        if utc_dt > datetime.now(timezone.utc) + timedelta(minutes=10):
            raise ValueError("Observation timestamp cannot be in the future.")
        return utc_dt

    @model_validator(mode="after")
    def reject_duplicate_types_in_batch(self) -> "ObservationBulkCreateRequest":
        seen: set[str] = set()
        for entry in self.entries:
            if entry.observation_type in seen:
                raise ValueError(
                    f"Duplicate observation type '{entry.observation_type}' in bulk submission."
                )
            seen.add(entry.observation_type)
        return self


class ObservationRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    observation_type: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    unit: Optional[str] = None
    original_value: Optional[float] = None
    original_unit: Optional[str] = None
    conversion_rule_version: Optional[str] = None
    source: str
    is_synthetic: bool
    created_at: datetime

    @field_validator("observed_at", "created_at", mode="after")
    @classmethod
    def ensure_utc_tz(cls, value: datetime) -> datetime:
        return _to_utc(value)


class ObservationListResponse(BaseModel):
    items: list[ObservationRecordResponse]
    total: int
    limit: int
    offset: int


class TrendPoint(BaseModel):
    observation_id: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    original_value: Optional[float] = None
    original_unit: Optional[str] = None


class PreviousObservationItem(BaseModel):
    observation_id: str
    observation_type: str
    numeric_value: Optional[float] = None
    unit: Optional[str] = None
    original_value: Optional[float] = None
    original_unit: Optional[str] = None
    observed_at: datetime


class PreviousObservationsResponse(BaseModel):
    patient_id: str
    as_of: datetime
    items: dict[str, PreviousObservationItem]


class ObservationTrendSeries(BaseModel):
    observation_type: str
    label: str
    unit: str
    points: list[TrendPoint]
    latest_value: Optional[float] = None
    latest_observed_at: Optional[datetime] = None


class PatientTrendsResponse(BaseModel):
    patient_id: str
    series: list[ObservationTrendSeries]


class ObservationCatalogItem(BaseModel):
    observation_type: str
    label: str
    unit: str
    description: str
    category: str
    data_type: str
    canonical_unit: str
    supported_units: list[str]
    conversion_notes: dict[str, str]
    display_precision: int
    min_value: float
    max_value: float
    bounds_inclusive: bool
    missing_policy: str
    observation_required: bool
    assessment_required: bool
    prediction_requirement_status: str
    rule_source: str
    rule_revision: str
    limitations: str


# --- APP-A11: Structured CKD Assessments ---


class AssessmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: str
    assessment_cutoff_at: datetime
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    selected_observation_ids: list[str] = Field(default_factory=list, max_length=100)
    expected_source_digest: Optional[str] = Field(default=None, max_length=128)


class AssessmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment_cutoff_at: Optional[datetime] = None
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    selected_observation_ids: Optional[list[str]] = Field(default=None, max_length=100)
    expected_source_digest: Optional[str] = Field(default=None, max_length=128)


class AssessmentRecordResponse(BaseModel):
    id: str
    patient_id: str
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    created_by_user_id: Optional[str] = None
    assessment_cutoff_at: datetime
    assessment_status: AssessmentStatus
    prediction_status: PredictionStatus
    input_schema_version: str
    synthetic_provenance: str
    clinical_notes: Optional[str] = None
    selected_observation_ids: list[str]
    input_snapshot: Optional[dict[str, Any]] = None
    submitted_at: Optional[datetime] = None
    submitted_by_user_id: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
    prediction_executed: bool = False
    model_available: bool = False
    status_notice: str
    has_research_prediction: bool = False
    research_gradient_boosting_probability: Optional[float] = None
    research_logistic_regression_probability: Optional[float] = None
    research_prediction_score_percent: Optional[float] = None
    research_risk_category: Optional[str] = None
    research_risk_band_version: Optional[str] = None
    research_executed_at: Optional[datetime] = None


class AssessmentListResponse(BaseModel):
    items: list[AssessmentRecordResponse]
    total: int
    limit: int
    offset: int


class PatientMedicalHistorySummary(BaseModel):
    diabetes_status: HistoryResponse
    hypertension_status: HistoryResponse
    smoking_status: HistoryResponse
    cvd_history_status: HistoryResponse
    ckd_history_status: HistoryResponse
    prior_aki_status: HistoryResponse
    family_history_kidney_disease: HistoryResponse


class PreparedParameterMeasurement(BaseModel):
    observation_type: str
    label: str
    category: str
    canonical_unit: str
    observation_id: Optional[str] = None
    numeric_value: Optional[float] = None
    is_missing: bool
    original_value: Optional[float] = None
    original_unit: Optional[str] = None
    observed_at: Optional[datetime] = None
    record_count_as_of_cutoff: int
    has_same_timestamp_conflict: bool
    out_of_range: bool
    is_required_for_registration: bool


class HistoricalAvailabilitySummary(BaseModel):
    total_observations_as_of_cutoff: int
    total_observations_all_time: int
    excluded_future_observations: int
    earliest_observed_at: Optional[datetime] = None
    latest_observed_at: Optional[datetime] = None
    parameters_with_records: int
    parameters_with_repeated_measurements: int
    has_longitudinal_records: bool
    parameter_counts: dict[str, int]


class RecordQualityIssue(BaseModel):
    code: str
    severity: Literal["info", "warning"]
    observation_type: Optional[str] = None
    message: str


class RecordQualitySummary(BaseModel):
    category: Literal[
        "RECORDS_AVAILABLE",
        "RECORDS_REQUIRE_REVIEW",
        "NO_CLINICAL_RECORDS",
        "CLINICAL_INFORMATION_INCOMPLETE",
    ]
    summary_message: str
    model_eligibility_status: str
    model_eligibility_notice: str
    issues: list[RecordQualityIssue]


class AssessmentPreparationResponse(BaseModel):
    patient: PatientRecordResponse
    medical_history: PatientMedicalHistorySummary
    cutoff_at: datetime
    is_archived_patient: bool
    latest_measurements: list[PreparedParameterMeasurement]
    historical_summary: HistoricalAvailabilitySummary
    record_quality: RecordQualitySummary
    prepared_observation_ids: list[str]
    source_digest: str
    research_eligible: bool = False
    research_missing_inputs: list[str] = Field(default_factory=list)
    research_model_available: bool = False
