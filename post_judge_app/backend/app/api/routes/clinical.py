from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff
from app.database.session import get_db
from app.models.entities import User
from app.schemas.clinical import ClinicalDashboardResponse, ObservationCatalogItem
from app.services.clinical_dashboard_service import get_clinical_dashboard
from app.services.observation_service import list_observation_catalog


router = APIRouter(prefix="/clinical", tags=["Clinical"])


@router.get(
    "/dashboard",
    response_model=ClinicalDashboardResponse,
)
def clinical_dashboard(
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ClinicalDashboardResponse:
    return get_clinical_dashboard(db)


@router.get(
    "/observation-catalog",
    response_model=list[ObservationCatalogItem],
)
def observation_catalog(
    _staff: User = Depends(require_clinical_staff),
) -> list[ObservationCatalogItem]:
    return list_observation_catalog()
