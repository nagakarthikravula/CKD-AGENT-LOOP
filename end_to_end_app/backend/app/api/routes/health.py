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

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.database import DatabaseReadinessResponse
from app.schemas.health import HealthResponse
from app.services.database_service import check_database_readiness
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


@router.get(
    "/health/db",
    response_model=DatabaseReadinessResponse,
    responses={
        503: {"description": "Database unavailable or not initialized"}
    },
)
def database_readiness(
    db: Session = Depends(get_db),
):
    payload, status_code = check_database_readiness(db)
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content=payload.model_dump(),
        )
    return payload
