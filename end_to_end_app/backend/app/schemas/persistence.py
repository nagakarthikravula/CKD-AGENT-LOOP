from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


UserRole = Literal["ADMIN", "CLINICAL_STAFF"]
AccountStatus = Literal["PENDING", "APPROVED", "REJECTED", "DISABLED"]
SyntheticSex = Literal["FEMALE", "MALE", "OTHER", "UNKNOWN"]
AuditOutcome = Literal["SUCCESS", "FAILURE", "DENIED"]


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(min_length=1, max_length=120)
    password_hash: str = Field(min_length=1, max_length=255)
    role: UserRole
    account_status: AccountStatus = "PENDING"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized:
            raise ValueError("Email must contain '@'.")
        return normalized


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    display_name: str
    role: UserRole
    account_status: AccountStatus
    approved_by_user_id: Optional[str] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class PatientCreate(BaseModel):
    patient_code: str = Field(min_length=3, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    synthetic_age_years: Optional[int] = Field(default=None, ge=0, le=120)
    synthetic_sex: Optional[SyntheticSex] = None
    is_synthetic: Literal[True] = True
    is_active: bool = True
    registration_status: Literal["COMPLETE", "INCOMPLETE"] = "COMPLETE"
    diabetes_history: Literal["YES", "NO", "UNKNOWN"] = "UNKNOWN"
    hypertension_history: Literal["YES", "NO", "UNKNOWN"] = "UNKNOWN"
    operational_status: Literal["ACTIVE", "INACTIVE", "ARCHIVED"] = "ACTIVE"
    status_source: Literal["SYSTEM", "MANUAL"] = "SYSTEM"
    last_meaningful_activity_at: Optional[datetime] = None
    created_by_user_id: Optional[str] = None


class PatientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    patient_code: str
    display_name: str
    synthetic_age_years: Optional[int] = None
    synthetic_sex: Optional[SyntheticSex] = None
    is_synthetic: bool
    is_active: bool
    created_by_user_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ClinicalObservationCreate(BaseModel):
    patient_id: str
    observation_type: str = Field(min_length=1, max_length=64)
    observed_at: datetime
    numeric_value: Optional[float] = None
    is_missing: bool = False
    unit: Optional[str] = Field(default=None, max_length=32)
    source: str = Field(default="synthetic_fixture", min_length=1, max_length=64)
    is_synthetic: Literal[True] = True

    @model_validator(mode="after")
    def validate_missing_consistency(self) -> "ClinicalObservationCreate":
        if self.is_missing and self.numeric_value is not None:
            raise ValueError("Missing observations must not carry a numeric_value.")
        if not self.is_missing and self.numeric_value is None:
            raise ValueError("Non-missing observations must include a numeric_value.")
        return self


class ClinicalObservationRead(BaseModel):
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


class AuditEventCreate(BaseModel):
    actor_user_id: Optional[str] = None
    event_type: str = Field(min_length=1, max_length=64)
    entity_type: str = Field(min_length=1, max_length=64)
    entity_id: Optional[str] = Field(default=None, max_length=64)
    outcome: AuditOutcome
    request_id: Optional[str] = Field(default=None, max_length=64)
    summary: Optional[str] = Field(default=None, max_length=255)


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    actor_user_id: Optional[str] = None
    event_type: str
    entity_type: str
    entity_id: Optional[str] = None
    outcome: AuditOutcome
    request_id: Optional[str] = None
    summary: Optional[str] = None
    occurred_at: datetime
