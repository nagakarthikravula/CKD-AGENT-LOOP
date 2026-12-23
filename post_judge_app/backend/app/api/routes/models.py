from fastapi import APIRouter

from app.services.prediction_service import (
    get_approved_model,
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
