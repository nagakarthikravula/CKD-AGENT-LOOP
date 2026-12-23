from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.security import (
    create_access_token,
    generate_csrf_token,
    hash_password,
    verify_password,
)
from app.models.entities import StaffAccessRequest, User
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    AuthUserResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
)
from app.schemas.persistence import AuditEventCreate, UserCreate


def register_staff_account(
    session: Session,
    payload: RegisterRequest,
    *,
    request_id: Optional[str] = None,
) -> RegisterResponse:
    user_repo = UserRepository(session)
    audit_repo = AuditEventRepository(session)

    existing = user_repo.get_by_email(payload.email)
    if existing is not None:
        raise ApiError(
            status_code=409,
            code="EMAIL_ALREADY_REGISTERED",
            message="An account with this email already exists.",
        )

    user = user_repo.create(
        UserCreate(
            email=payload.email,
            display_name=payload.full_name,
            password_hash=hash_password(payload.password),
            role="CLINICAL_STAFF",
            account_status="PENDING",
        )
    )

    access_request = StaffAccessRequest(
        requesting_user_id=user.id,
        request_status="PENDING",
    )
    session.add(access_request)
    session.flush()

    audit_repo.create(
        AuditEventCreate(
            actor_user_id=user.id,
            event_type="STAFF_REGISTERED",
            entity_type="staff_access_request",
            entity_id=access_request.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Clinical staff access request submitted.",
        )
    )
    session.commit()

    return RegisterResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role="CLINICAL_STAFF",
        account_status="PENDING",
        message="Access request submitted. An administrator must approve your account before sign-in.",
    )


def authenticate_user(
    session: Session,
    payload: LoginRequest,
    *,
    request_id: Optional[str] = None,
) -> tuple[AuthUserResponse, str, str]:
    user_repo = UserRepository(session)
    audit_repo = AuditEventRepository(session)

    user = user_repo.get_by_email(payload.email)
    if user is None or not verify_password(user.password_hash, payload.password):
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id if user else None,
                event_type="AUTH_LOGIN_FAILED",
                entity_type="user",
                entity_id=user.id if user else None,
                outcome="FAILURE",
                request_id=request_id,
                summary="Invalid authentication credentials.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    if user.account_status == "PENDING":
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="AUTH_LOGIN_DENIED",
                entity_type="user",
                entity_id=user.id,
                outcome="DENIED",
                request_id=request_id,
                summary="Sign-in denied: account pending administrator approval.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=403,
            code="ACCOUNT_PENDING",
            message="Your staff access request is pending administrator approval.",
        )

    if user.account_status == "REJECTED":
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="AUTH_LOGIN_DENIED",
                entity_type="user",
                entity_id=user.id,
                outcome="DENIED",
                request_id=request_id,
                summary="Sign-in denied: access request rejected.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=403,
            code="ACCOUNT_REJECTED",
            message="Your access request was not approved.",
        )

    if user.account_status == "DISABLED":
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="AUTH_LOGIN_DENIED",
                entity_type="user",
                entity_id=user.id,
                outcome="DENIED",
                request_id=request_id,
                summary="Sign-in denied: account is disabled.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=403,
            code="ACCOUNT_DISABLED",
            message="Your account has been disabled by an administrator.",
        )

    if user.account_status == "ARCHIVED":
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="AUTH_LOGIN_DENIED",
                entity_type="user",
                entity_id=user.id,
                outcome="DENIED",
                request_id=request_id,
                summary="Sign-in denied: account is archived.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=403,
            code="ACCOUNT_ARCHIVED",
            message="Your account has been archived by an administrator.",
        )

    access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.token_version,
    )
    csrf_token = generate_csrf_token()

    audit_repo.create(
        AuditEventCreate(
            actor_user_id=user.id,
            event_type="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            entity_id=user.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"User signed in with role {user.role}.",
        )
    )
    session.commit()

    return AuthUserResponse.model_validate(user), access_token, csrf_token


def record_logout(
    session: Session,
    user: User,
    *,
    request_id: Optional[str] = None,
) -> None:
    user.token_version += 1
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=user.id,
            event_type="AUTH_LOGOUT",
            entity_type="user",
            entity_id=user.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="User signed out.",
        )
    )
    session.commit()


def change_user_password(
    session: Session,
    user: User,
    payload: ChangePasswordRequest,
    *,
    request_id: Optional[str] = None,
) -> None:
    audit_repo = AuditEventRepository(session)
    if not verify_password(user.password_hash, payload.current_password):
        audit_repo.create(
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="PASSWORD_CHANGE_FAILED",
                entity_type="user",
                entity_id=user.id,
                outcome="FAILURE",
                request_id=request_id,
                summary="Password change rejected: current password mismatch.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=400,
            code="INVALID_CURRENT_PASSWORD",
            message="Current password is incorrect.",
        )

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    audit_repo.create(
        AuditEventCreate(
            actor_user_id=user.id,
            event_type="PASSWORD_CHANGED",
            entity_type="user",
            entity_id=user.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="User password updated.",
        )
    )
    session.commit()
