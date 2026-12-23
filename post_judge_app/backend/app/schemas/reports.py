from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


class SnapshotPatientInfo(BaseModel):
    id: str
    patient_code: str
    synthetic_age_years: Optional[int] = None
    synthetic_sex: Optional[str] = None
    is_synthetic: bool = True


class SnapshotObservationItem(BaseModel):
    id: str
    observation_type: str
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool
    unit: Optional[str] = None


class CurrentPatientSummary(BaseModel):
    id: str
    patient_code: str
    display_name: str
    synthetic_age_years: Optional[int] = None
    synthetic_sex: Optional[str] = None
    is_active: bool


class AssessmentResultResponse(BaseModel):
    assessment_id: str
    patient_id: str
    assessment_status: str
    prediction_status: str
    input_schema_version: str
    synthetic_provenance: str
    assessment_cutoff_at: datetime
    created_at: datetime
    submitted_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    responsible_staff_name: Optional[str] = None
    clinical_notes: Optional[str] = None
    snapshot_available: bool
    snapshot_patient: Optional[SnapshotPatientInfo] = None
    snapshot_observations: list[SnapshotObservationItem]
    current_patient: CurrentPatientSummary
    report_eligible: bool
    model_available: Literal[False] = False
    prediction_executed: Literal[False] = False
    explanation_available: Literal[False] = False
    status_notice: str


class ExplanationAvailabilityResponse(BaseModel):
    assessment_id: str
    assessment_status: str
    prediction_executed: Literal[False] = False
    explanation_available: Literal[False] = False
    model_available: Literal[False] = False
    reason_code: Literal[
        "MODEL_UNAVAILABLE",
        "PREDICTION_NOT_EXECUTED",
        "EXPLANATION_UNAVAILABLE",
        "ASSESSMENT_NOT_SUBMITTED",
    ]
    message: str
    predicted_outcome: None = None
    feature_contributions: None = None
    explanation_summary: None = None
    model_version: None = None
    explanation_method: None = None


class ReportGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: Literal["SYNTHETIC_ASSESSMENT_SUMMARY"] = "SYNTHETIC_ASSESSMENT_SUMMARY"


class AssessmentReportResponse(BaseModel):
    id: str
    assessment_id: str
    patient_id: str
    patient_code: str
    generated_by_user_id: Optional[str] = None
    report_type: str
    template_version: str
    report_version: int
    lifecycle_status: Literal["GENERATED", "FAILED", "UNAVAILABLE"]
    content_sha256: str
    assessment_snapshot_sha256: str
    content_size_bytes: int
    is_synthetic: bool
    archived_at: Optional[datetime] = None
    created_at: datetime


class AssessmentReportListResponse(BaseModel):
    items: list[AssessmentReportResponse]
    total: int
    limit: int
    offset: int
