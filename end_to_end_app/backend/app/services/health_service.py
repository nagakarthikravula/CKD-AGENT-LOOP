from app.core.config import settings
from app.schemas.health import HealthResponse


def get_application_health() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        application=settings.app_name,
        version=settings.app_version,
        mode="development",
        model_status="unavailable",
        prediction_enabled=False,
        synthetic_only=True,
    )
