from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


WorklistReviewStatus = Literal["QUEUED", "IN_REVIEW", "REVIEWED", "DEFERRED"]
ALLOWED_CAPACITIES = (100, 200, 300)


class WorklistItemCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: str = Field(min_length=1, max_length=36)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class WorklistItemUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Optional[WorklistReviewStatus] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class WorklistCapacityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capacity: int

    @field_validator("capacity", mode="before")
    @classmethod
    def reject_non_int_and_bool(cls, value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Capacity must be an integer (100, 200, or 300).")
        if value not in ALLOWED_CAPACITIES:
            raise ValueError("Capacity must be 100, 200, or 300.")
        return value


class WorklistCapacityResponse(BaseModel):
    capacity: int
    occupied: int
    remaining: int
    utilization_percent: float
    allowed_capacities: list[int] = [100, 200, 300]


class WorklistItemResponse(BaseModel):
    id: str
    owner_user_id: str
    patient_id: str
    patient_code: str
    patient_display_name: str
    synthetic_age_years: Optional[int]
    synthetic_sex: Optional[str]
    patient_is_active: bool
    review_status: WorklistReviewStatus
    notes: Optional[str]
    latest_assessment_id: Optional[str]
    latest_assessment_status: Optional[str]
    latest_assessment_at: Optional[datetime]
    prediction_executed: bool = False
    created_at: datetime
    updated_at: datetime


class WorklistListResponse(BaseModel):
    items: list[WorklistItemResponse]
    total: int
    limit: int
    offset: int
    capacity: WorklistCapacityResponse


class WorklistSummaryResponse(BaseModel):
    capacity: WorklistCapacityResponse
    status_counts: dict[str, int]
    prediction_executed: bool = False
    is_synthetic_only: bool = True
