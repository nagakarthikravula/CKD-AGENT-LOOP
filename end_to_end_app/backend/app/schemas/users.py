from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


ALLOWED_CAPACITIES = (100, 200, 300)
ALLOWED_PAGE_SIZES = (10, 20, 50)


class UserProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=2, max_length=120)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Display name must be at least 2 characters.")
        return cleaned


class UserSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worklist_capacity: Optional[int] = None
    default_page_size: Optional[int] = None
    compact_density: Optional[bool] = None

    @field_validator("worklist_capacity", mode="before")
    @classmethod
    def validate_capacity(cls, value: object) -> Optional[int]:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("worklist_capacity must be 100, 200, or 300.")
        if value not in ALLOWED_CAPACITIES:
            raise ValueError("worklist_capacity must be 100, 200, or 300.")
        return value

    @field_validator("default_page_size", mode="before")
    @classmethod
    def validate_page_size(cls, value: object) -> Optional[int]:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("default_page_size must be 10, 20, or 50.")
        if value not in ALLOWED_PAGE_SIZES:
            raise ValueError("default_page_size must be 10, 20, or 50.")
        return value


class UserSettingsResponse(BaseModel):
    worklist_capacity: int
    default_page_size: int
    compact_density: bool
    allowed_capacities: list[int] = [100, 200, 300]
    allowed_page_sizes: list[int] = [10, 20, 50]
    updated_at: datetime
