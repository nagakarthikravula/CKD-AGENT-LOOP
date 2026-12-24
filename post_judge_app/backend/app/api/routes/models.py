from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.models.entities import User
from app.services.prediction_service import (
    get_approved_model,
)
from app.services.research_inference_service import (
    ResearchModelStatusResponse,
    get_research_model_status,
)


router = APIRouter(
    prefix="/models",
    tags=["Models"],
)


@router.get(
    "/approved",
    responses={
        503: {
            "description": "Approved model unavailable"
        }
    },
)
def approved_model():
    return get_approved_model()


@router.get(
    "/research",
    response_model=ResearchModelStatusResponse,
)
def research_model_status(
    _user: User = Depends(get_current_user),
) -> ResearchModelStatusResponse:
    return get_research_model_status()
