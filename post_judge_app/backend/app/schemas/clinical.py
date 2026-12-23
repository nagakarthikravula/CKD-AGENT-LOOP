from datetime import datetime
import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


SyntheticSex = Literal["FEMALE", "MALE", "OTHER", "UNKNOWN"]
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
    "serum_creatinine": {"label": "Serum Creatinine", "unit": "mg/dL"},
    "egfr": {"label": "eGFR", "unit": "mL/min/1.73m2"},
    "uacr": {"label": "UACR", "unit": "mg/g"},
    "systolic_bp": {"label": "Systolic Blood Pressure", "unit": "mmHg"},
    "diastolic_bp": {"label": "Diastolic Blood Pressure", "unit": "mmHg"},
    "blood_urea_nitrogen": {"label": "Blood Urea Nitrogen", "unit": "mg/dL"},
    "serum_albumin": {"label": "Serum Albumin", "unit": "g/dL"},
    "hba1c": {"label": "HbA1c", "unit": "%"},
    "blood_glucose": {"label": "Blood Glucose", "unit": "mg/dL"},
    "bmi": {"label": "BMI", "unit": "kg/m2"},
    "potassium": {"label": "Potassium", "unit": "mEq/L"},
    "sodium": {"label": "Sodium", "unit": "mEq/L"},
    "uric_acid": {"label": "Uric Acid", "unit": "mg/dL"},
}

PATIENT_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,63}$")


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
    observation_type: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    unit: Optional[str] = None


class DashboardAssessmentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    assessment_status: AssessmentStatus
    prediction_status: PredictionStatus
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
    recent_patients: list[DashboardPatientSummary]
    recent_observations: list[DashboardObservationSummary]
    recent_assessments: list[DashboardAssessmentSummary]
    model_available: bool
    prediction_enabled: bool
    synthetic_only: bool


# --- APP-A09: Patient Management ---


class PatientCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_code: str = Field(min_length=3, max_length=64)
    display_name: str = Field(min_length=2, max_length=120)
    synthetic_age_years: Optional[int] = Field(default=None, ge=0, le=120)
    synthetic_sex: Optional[SyntheticSex] = None

    @field_validator("patient_code")
    @classmethod
    def validate_patient_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not PATIENT_CODE_PATTERN.match(normalized):
            raise ValueError(
                "Patient code must be 3-64 uppercase alphanumeric or hyphen characters."
            )
        return normalized

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Display name must be at least 2 characters.")
        return cleaned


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
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Display name must be at least 2 characters.")
        return cleaned

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "PatientUpdateRequest":
        if (
            self.display_name is None
            and self.synthetic_age_years is None
            and self.synthetic_sex is None
        ):
            raise ValueError("At least one demographic field must be provided.")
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

    @field_validator("observation_type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in OBSERVATION_CATALOG:
            raise ValueError(
                f"Unsupported observation type '{value}'. Supported: {', '.join(sorted(OBSERVATION_CATALOG))}."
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
        expected_unit = OBSERVATION_CATALOG[self.observation_type]["unit"]
        if self.unit.strip() != expected_unit:
            raise ValueError(
                f"Unit for {self.observation_type} must be '{expected_unit}'."
            )
        if self.is_missing and self.numeric_value is not None:
            raise ValueError("Missing observations must not carry a numeric_value.")
        if not self.is_missing and self.numeric_value is None:
            raise ValueError("Non-missing observations must include a numeric_value.")
        return self


class ObservationRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_id: str
    observation_type: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    unit: Optional[str] = None
    source: str
    is_synthetic: bool
    created_at: datetime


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


# --- APP-A11: Structured CKD Assessments ---


class AssessmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: str
    assessment_cutoff_at: datetime
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    selected_observation_ids: list[str] = Field(default_factory=list, max_length=100)


class AssessmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment_cutoff_at: Optional[datetime] = None
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    selected_observation_ids: Optional[list[str]] = Field(default=None, max_length=100)


class AssessmentRecordResponse(BaseModel):
    id: str
    patient_id: str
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
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
    prediction_executed: bool = False
    model_available: bool = False
    status_notice: str


class AssessmentListResponse(BaseModel):
    items: list[AssessmentRecordResponse]
    total: int
    limit: int
    offset: int
