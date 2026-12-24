from fastapi import APIRouter

from app.api.routes.admin import router as admin_router
from app.api.routes.analytics import router as analytics_router
from app.api.routes.assessments import router as assessments_router
from app.api.routes.auth import router as auth_router
from app.api.routes.clinical import router as clinical_router
from app.api.routes.health import (
    router as health_router,
)
from app.api.routes.models import (
    router as models_router,
)
from app.api.routes.patients import router as patients_router
from app.api.routes.reports import router as reports_router
from app.api.routes.users import router as users_router
from app.api.routes.worklists import router as worklists_router


api_router = APIRouter()

api_router.include_router(health_router)
api_router.include_router(models_router)
api_router.include_router(auth_router)
api_router.include_router(admin_router)
api_router.include_router(clinical_router)
api_router.include_router(patients_router)
api_router.include_router(assessments_router)
api_router.include_router(reports_router)
api_router.include_router(worklists_router)
api_router.include_router(analytics_router)
api_router.include_router(users_router)
