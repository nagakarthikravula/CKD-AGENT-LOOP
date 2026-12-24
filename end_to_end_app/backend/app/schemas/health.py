from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["healthy"]
    application: str
    version: str
    mode: Literal["development"]
    model_status: Literal["unavailable"]
    prediction_enabled: bool
    synthetic_only: bool
