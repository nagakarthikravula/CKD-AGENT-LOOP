from fastapi import Depends, Request
import jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.security import decode_access_token, verify_csrf_tokens
from app.database.session import get_db
from app.models.entities import User
from app.repositories.user_repository import UserRepository


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(settings.auth_cookie_name)
    if not token:
        raise ApiError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Authentication is required.",
        )

    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(
            status_code=401,
            code="SESSION_EXPIRED",
            message="Your session has expired. Please sign in again.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise ApiError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Authentication credentials are invalid.",
        ) from exc

    user_id = payload.get("sub")
    if not user_id:
        raise ApiError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Authentication credentials are invalid.",
        )

    user = UserRepository(db).get_by_id(str(user_id))
    if user is None:
        raise ApiError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Authentication credentials are invalid.",
        )

    if user.account_status != "APPROVED":
        raise ApiError(
            status_code=403,
            code="ACCOUNT_NOT_ACTIVE",
            message="Your account is not active.",
        )

    if payload.get("tv") != user.token_version:
        raise ApiError(
            status_code=401,
            code="SESSION_INVALIDATED",
            message="Your session is no longer valid. Please sign in again.",
        )

    return user


def require_csrf(request: Request) -> None:
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        cookie_token = request.cookies.get(settings.csrf_cookie_name)
        header_token = request.headers.get(settings.csrf_header_name)
        if not verify_csrf_tokens(cookie_token, header_token):
            raise ApiError(
                status_code=403,
                code="CSRF_VALIDATION_FAILED",
                message="CSRF verification failed.",
            )


def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role != "ADMIN":
        raise ApiError(
            status_code=403,
            code="FORBIDDEN",
            message="Administrator access is required.",
        )
    return current_user


def require_clinical_staff(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role != "CLINICAL_STAFF":
        raise ApiError(
            status_code=403,
            code="FORBIDDEN",
            message="Clinical staff access is required.",
        )
    return current_user
