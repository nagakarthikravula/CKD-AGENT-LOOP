from typing import Literal

from pydantic import BaseModel


class DatabaseReadinessResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    database: Literal["connected", "unavailable"]
    schema_ready: bool
    detail: str
