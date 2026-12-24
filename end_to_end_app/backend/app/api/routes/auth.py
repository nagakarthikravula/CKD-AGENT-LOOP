from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_csrf
from app.core.config import settings
from app.core.rate_limit import enforce_auth_rate_limit
from app.database.session import get_db
from app.models.entities import User
from app.schemas.auth import (
    AuthUserResponse,
    ChangePasswordRequest,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    RegisterResponse,
)
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    record_logout,
    register_staff_account,
)


router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RegisterResponse:
    return register_staff_account(
        db,
        payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/login",
    response_model=AuthUserResponse,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthUserResponse:
    user_dto, access_token, csrf_token = authenticate_user(
        db,
        payload,
        request_id=getattr(request.state, "request_id", None),
    )

    max_age = settings.access_token_expire_minutes * 60
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=access_token,
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )
    return user_dto


@router.post(
    "/logout",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    record_logout(
        db,
        current_user,
        request_id=getattr(request.state, "request_id", None),
    )
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        samesite=settings.cookie_samesite,
        secure=settings.cookie_secure,
    )
    return MessageResponse(message="Logged out successfully.")


@router.get(
    "/me",
    response_model=AuthUserResponse,
)
def me(
    current_user: User = Depends(get_current_user),
) -> AuthUserResponse:
    return AuthUserResponse.model_validate(current_user)


@router.post(
    "/change-password",
    response_model=MessageResponse,
    dependencies=[Depends(require_csrf)],
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    change_user_password(
        db,
        current_user,
        payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return MessageResponse(message="Password updated successfully.")
