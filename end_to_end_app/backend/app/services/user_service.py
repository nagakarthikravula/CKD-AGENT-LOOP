from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.entities import User
from app.repositories.audit_repository import AuditEventRepository
from app.schemas.auth import AuthUserResponse
from app.schemas.persistence import AuditEventCreate
from app.schemas.users import (
    UserProfileUpdateRequest,
    UserSettingsResponse,
    UserSettingsUpdateRequest,
)
from app.services.worklist_service import ensure_user_setting, update_worklist_capacity


def update_self_profile(
    session: Session,
    *,
    current_user: User,
    payload: UserProfileUpdateRequest,
    request_id: Optional[str] = None,
) -> AuthUserResponse:
    current_user.display_name = payload.display_name
    current_user.updated_at = datetime.now(timezone.utc)

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=current_user.id,
            event_type="PROFILE_UPDATED",
            entity_type="user",
            entity_id=current_user.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Updated user display name.",
        )
    )
    session.commit()
    session.refresh(current_user)
    return AuthUserResponse.model_validate(current_user)


def get_self_settings(session: Session, current_user: User) -> UserSettingsResponse:
    setting = ensure_user_setting(session, current_user.id)
    return UserSettingsResponse(
        worklist_capacity=setting.worklist_capacity,
        default_page_size=setting.default_page_size,
        compact_density=setting.compact_density,
        updated_at=setting.updated_at,
    )


def update_self_settings(
    session: Session,
    *,
    current_user: User,
    payload: UserSettingsUpdateRequest,
    request_id: Optional[str] = None,
) -> UserSettingsResponse:
    setting = ensure_user_setting(session, current_user.id)

    if payload.worklist_capacity is not None:
        update_worklist_capacity(
            session,
            staff_user=current_user,
            new_capacity=payload.worklist_capacity,
            request_id=request_id,
        )
        session.refresh(setting)

    changed = False
    if payload.default_page_size is not None:
        setting.default_page_size = payload.default_page_size
        changed = True
    if payload.compact_density is not None:
        setting.compact_density = payload.compact_density
        changed = True

    if changed:
        setting.updated_at = datetime.now(timezone.utc)
        AuditEventRepository(session).create(
            AuditEventCreate(
                actor_user_id=current_user.id,
                event_type="PREFERENCES_UPDATED",
                entity_type="user_setting",
                entity_id=current_user.id,
                outcome="SUCCESS",
                request_id=request_id,
                summary=(
                    f"Updated preferences (page_size={setting.default_page_size}, "
                    f"compact={setting.compact_density})."
                ),
            )
        )
        session.commit()
        session.refresh(setting)

    return UserSettingsResponse(
        worklist_capacity=setting.worklist_capacity,
        default_page_size=setting.default_page_size,
        compact_density=setting.compact_density,
        updated_at=setting.updated_at,
    )
