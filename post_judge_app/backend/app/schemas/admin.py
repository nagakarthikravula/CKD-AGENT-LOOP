from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class AdminAuditItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    actor_user_id: Optional[str] = None
    event_type: str
    entity_type: str
    entity_id: Optional[str] = None
    outcome: Literal["SUCCESS", "FAILURE", "DENIED"]
    request_id: Optional[str] = None
    summary: Optional[str] = None
    occurred_at: datetime


class AdminDashboardResponse(BaseModel):
    total_staff: int
    pending_requests: int
    approved_staff: int
    rejected_or_disabled_staff: int
    synthetic_patient_count: int
    database_ready: bool
    approved_model_available: bool
    prediction_enabled: bool
    recent_activity: list[AdminAuditItem]


class AdminStaffItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    display_name: str
    role: Literal["ADMIN", "CLINICAL_STAFF"]
    account_status: Literal["PENDING", "APPROVED", "REJECTED", "DISABLED", "ARCHIVED"]
    approved_by_user_id: Optional[str] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class AdminStaffListResponse(BaseModel):
    items: list[AdminStaffItem]
    total: int
    limit: int
    offset: int


class StaffAccessRequestItem(BaseModel):
    id: str
    requesting_user_id: str
    email: str
    display_name: str
    role: Literal["ADMIN", "CLINICAL_STAFF"]
    account_status: Literal["PENDING", "APPROVED", "REJECTED", "DISABLED", "ARCHIVED"]
    request_status: Literal["PENDING", "APPROVED", "REJECTED", "CANCELLED"]
    reviewer_user_id: Optional[str] = None
    rejection_reason: Optional[str] = None
    requested_at: datetime
    reviewed_at: Optional[datetime] = None


class StaffAccessRequestListResponse(BaseModel):
    items: list[StaffAccessRequestItem]
    total: int
    limit: int
    offset: int


class RejectStaffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(default=None, max_length=500)


class InactivityPolicyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inactivity_review_days: Literal[30, 60, 90, 180]


class SystemSettingsResponse(BaseModel):
    patient_inactivity_review_days: int
    updated_at: datetime


class AdminAuditListResponse(BaseModel):
    items: list[AdminAuditItem]
    total: int
    limit: int
    offset: int
