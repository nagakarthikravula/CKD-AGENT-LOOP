from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff
from app.database.session import get_db
from app.models.entities import User
from app.schemas.analytics import OperationalAnalyticsResponse
from app.services.analytics_service import get_operational_analytics


router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/overview", response_model=OperationalAnalyticsResponse)
def get_analytics_overview_route(
    range_preset: Literal["7d", "30d", "90d", "all"] = Query(
        default="30d", alias="range"
    ),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> OperationalAnalyticsResponse:
    return get_operational_analytics(
        db,
        staff_user=staff_user,
        range_preset=range_preset,
        date_from=date_from,
        date_to=date_to,
    )
