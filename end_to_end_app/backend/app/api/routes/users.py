from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.auth import AuthUserResponse
from app.schemas.users import (
    UserProfileUpdateRequest,
    UserSettingsResponse,
    UserSettingsUpdateRequest,
)
from app.services.user_service import (
    get_self_settings,
    update_self_profile,
    update_self_settings,
)


router = APIRouter(prefix="/users", tags=["Users"])


@router.patch(
    "/me",
    response_model=AuthUserResponse,
    dependencies=[Depends(require_csrf)],
)
def update_my_profile_route(
    payload: UserProfileUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthUserResponse:
    return update_self_profile(
        db,
        current_user=current_user,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/me/settings", response_model=UserSettingsResponse)
def get_my_settings_route(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserSettingsResponse:
    return get_self_settings(db, current_user)


@router.patch(
    "/me/settings",
    response_model=UserSettingsResponse,
    dependencies=[Depends(require_csrf)],
)
def update_my_settings_route(
    payload: UserSettingsUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserSettingsResponse:
    return update_self_settings(
        db,
        current_user=current_user,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
