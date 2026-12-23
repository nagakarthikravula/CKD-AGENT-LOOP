# from fastapi import APIRouter

# from app.schemas.health import HealthResponse

# router = APIRouter(tags=["Health"])


# @router.get("/health", response_model=HealthResponse)
# def health_check() -> HealthResponse:
#     return HealthResponse(
#         status="healthy",
#         application="Jatayuu - CKD",
#         version="0.1.0",
#         mode="development",
#         model_status="unavailable",
#         prediction_enabled=False,
#         synthetic_only=True,
#     )

from fastapi import APIRouter

from app.schemas.health import HealthResponse
from app.services.health_service import (
    get_application_health,
)


router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
)
def health_check() -> HealthResponse:
    return get_application_health()
