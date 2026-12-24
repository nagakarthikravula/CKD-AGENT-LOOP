from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models.entities import AuditEvent, Patient, StaffAccessRequest, SystemSetting, User
from app.repositories.audit_repository import AuditEventRepository
from app.schemas.admin import (
    AdminAuditItem,
    AdminAuditListResponse,
    AdminDashboardResponse,
    AdminStaffItem,
    AdminStaffListResponse,
    StaffAccessRequestItem,
    StaffAccessRequestListResponse,
    SystemSettingsResponse,
)
from app.schemas.persistence import AuditEventCreate
from app.services.database_service import check_database_readiness


def get_admin_dashboard(session: Session) -> AdminDashboardResponse:
    total_staff = int(
        session.scalar(
            select(func.count()).select_from(User).where(User.role == "CLINICAL_STAFF")
        )
        or 0
    )
    pending_requests = int(
        session.scalar(
            select(func.count())
            .select_from(StaffAccessRequest)
            .where(StaffAccessRequest.request_status == "PENDING")
        )
        or 0
    )
    approved_staff = int(
        session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == "CLINICAL_STAFF", User.account_status == "APPROVED")
        )
        or 0
    )
    rejected_or_disabled_staff = int(
        session.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == "CLINICAL_STAFF",
                User.account_status.in_(("REJECTED", "DISABLED")),
            )
        )
        or 0
    )
    synthetic_patient_count = int(
        session.scalar(select(func.count()).select_from(Patient)) or 0
    )

    readiness, _ = check_database_readiness(session)
    recent_events = AuditEventRepository(session).list_recent(limit=10)

    return AdminDashboardResponse(
        total_staff=total_staff,
        pending_requests=pending_requests,
        approved_staff=approved_staff,
        rejected_or_disabled_staff=rejected_or_disabled_staff,
        synthetic_patient_count=synthetic_patient_count,
        database_ready=readiness.schema_ready and readiness.status == "ready",
        approved_model_available=False,
        prediction_enabled=False,
        recent_activity=[AdminAuditItem.model_validate(e) for e in recent_events],
    )


def list_staff_users(
    session: Session,
    *,
    search: Optional[str] = None,
    status: Optional[str] = None,
    role: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> AdminStaffListResponse:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)

    filters = []
    if search:
        term = f"%{search.strip().lower()}%"
        filters.append(
            or_(
                func.lower(User.email).like(term),
                func.lower(User.display_name).like(term),
            )
        )
    if status:
        filters.append(User.account_status == status)
    if role:
        filters.append(User.role == role)

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(User.created_at.desc()).limit(limit).offset(offset)
    ).all()

    return AdminStaffListResponse(
        items=[AdminStaffItem.model_validate(u) for u in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def list_staff_access_requests(
    session: Session,
    *,
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> StaffAccessRequestListResponse:
    stmt = select(StaffAccessRequest, User).join(
        User, StaffAccessRequest.requesting_user_id == User.id
    )
    count_stmt = select(func.count()).select_from(StaffAccessRequest)

    if status:
        stmt = stmt.where(StaffAccessRequest.request_status == status)
        count_stmt = count_stmt.where(StaffAccessRequest.request_status == status)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.execute(
        stmt.order_by(StaffAccessRequest.requested_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = [
        StaffAccessRequestItem(
            id=req.id,
            requesting_user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            account_status=user.account_status,
            request_status=req.request_status,
            reviewer_user_id=req.reviewer_user_id,
            rejection_reason=req.rejection_reason,
            requested_at=req.requested_at,
            reviewed_at=req.reviewed_at,
        )
        for req, user in rows
    ]

    return StaffAccessRequestListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


def approve_staff_request(
    session: Session,
    *,
    request_id_param: str,
    admin_user: User,
    audit_request_id: Optional[str] = None,
) -> StaffAccessRequestItem:
    req = session.get(StaffAccessRequest, request_id_param)
    if req is None:
        raise ApiError(
            status_code=404,
            code="REQUEST_NOT_FOUND",
            message="Staff access request not found.",
        )

    if req.request_status != "PENDING":
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only pending access requests can be approved.",
        )

    target_user = session.get(User, req.requesting_user_id)
    if target_user is None:
        raise ApiError(
            status_code=404,
            code="USER_NOT_FOUND",
            message="Requesting user not found.",
        )

    now = datetime.now(timezone.utc)
    req.request_status = "APPROVED"
    req.reviewer_user_id = admin_user.id
    req.reviewed_at = now

    target_user.account_status = "APPROVED"
    target_user.approved_by_user_id = admin_user.id
    target_user.approved_at = now

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="STAFF_REQUEST_APPROVED",
            entity_type="staff_access_request",
            entity_id=req.id,
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Approved clinical staff account {target_user.email}.",
        )
    )
    session.commit()
    session.refresh(req)
    session.refresh(target_user)

    return StaffAccessRequestItem(
        id=req.id,
        requesting_user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=target_user.role,
        account_status=target_user.account_status,
        request_status=req.request_status,
        reviewer_user_id=req.reviewer_user_id,
        rejection_reason=req.rejection_reason,
        requested_at=req.requested_at,
        reviewed_at=req.reviewed_at,
    )


def reject_staff_request(
    session: Session,
    *,
    request_id_param: str,
    admin_user: User,
    reason: Optional[str] = None,
    audit_request_id: Optional[str] = None,
) -> StaffAccessRequestItem:
    req = session.get(StaffAccessRequest, request_id_param)
    if req is None:
        raise ApiError(
            status_code=404,
            code="REQUEST_NOT_FOUND",
            message="Staff access request not found.",
        )

    if req.request_status != "PENDING":
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only pending access requests can be rejected.",
        )

    target_user = session.get(User, req.requesting_user_id)
    if target_user is None:
        raise ApiError(
            status_code=404,
            code="USER_NOT_FOUND",
            message="Requesting user not found.",
        )

    now = datetime.now(timezone.utc)
    cleaned_reason = reason.strip() if reason else None
    req.request_status = "REJECTED"
    req.reviewer_user_id = admin_user.id
    req.reviewed_at = now
    req.rejection_reason = cleaned_reason

    target_user.account_status = "REJECTED"

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="STAFF_REQUEST_REJECTED",
            entity_type="staff_access_request",
            entity_id=req.id,
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Rejected clinical staff account {target_user.email}.",
        )
    )
    session.commit()
    session.refresh(req)
    session.refresh(target_user)

    return StaffAccessRequestItem(
        id=req.id,
        requesting_user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=target_user.role,
        account_status=target_user.account_status,
        request_status=req.request_status,
        reviewer_user_id=req.reviewer_user_id,
        rejection_reason=req.rejection_reason,
        requested_at=req.requested_at,
        reviewed_at=req.reviewed_at,
    )


def disable_staff_user(
    session: Session,
    *,
    target_user_id: str,
    admin_user: User,
    audit_request_id: Optional[str] = None,
) -> AdminStaffItem:
    target_user = session.get(User, target_user_id)
    if target_user is None:
        raise ApiError(
            status_code=404,
            code="USER_NOT_FOUND",
            message="User not found.",
        )

    if target_user.id == admin_user.id:
        raise ApiError(
            status_code=409,
            code="CANNOT_DISABLE_SELF",
            message="You cannot disable your own active administrator account.",
        )

    if target_user.role == "ADMIN" and target_user.account_status == "APPROVED":
        active_admins = int(
            session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == "ADMIN", User.account_status == "APPROVED")
            )
            or 0
        )
        if active_admins <= 1:
            raise ApiError(
                status_code=409,
                code="LAST_ADMIN_PROTECTED",
                message="Cannot disable the last active administrator.",
            )

    if target_user.account_status != "APPROVED":
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only approved accounts can be disabled.",
        )

    target_user.account_status = "DISABLED"
    target_user.token_version += 1

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="STAFF_DISABLED",
            entity_type="user",
            entity_id=target_user.id,
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Disabled account {target_user.email}.",
        )
    )
    session.commit()
    session.refresh(target_user)
    return AdminStaffItem.model_validate(target_user)


def enable_staff_user(
    session: Session,
    *,
    target_user_id: str,
    admin_user: User,
    audit_request_id: Optional[str] = None,
) -> AdminStaffItem:
    target_user = session.get(User, target_user_id)
    if target_user is None:
        raise ApiError(
            status_code=404,
            code="USER_NOT_FOUND",
            message="User not found.",
        )

    if target_user.account_status not in ("DISABLED", "ARCHIVED"):
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only disabled or archived accounts can be re-enabled.",
        )

    now = datetime.now(timezone.utc)
    target_user.account_status = "APPROVED"
    target_user.approved_by_user_id = admin_user.id
    target_user.approved_at = now

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="STAFF_ENABLED",
            entity_type="user",
            entity_id=target_user.id,
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Re-enabled account {target_user.email}.",
        )
    )
    session.commit()
    session.refresh(target_user)
    return AdminStaffItem.model_validate(target_user)


def list_audit_events(
    session: Session,
    *,
    event_type: Optional[str] = None,
    outcome: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> AdminAuditListResponse:
    stmt = select(AuditEvent)
    count_stmt = select(func.count()).select_from(AuditEvent)

    filters = []
    if event_type:
        filters.append(AuditEvent.event_type == event_type)
    if outcome:
        filters.append(AuditEvent.outcome == outcome)

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(AuditEvent.occurred_at.desc()).limit(limit).offset(offset)
    ).all()

    return AdminAuditListResponse(
        items=[AdminAuditItem.model_validate(e) for e in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def archive_staff_user(
    session: Session,
    *,
    target_user_id: str,
    admin_user: User,
    audit_request_id: Optional[str] = None,
) -> AdminStaffItem:
    target_user = session.get(User, target_user_id)
    if target_user is None:
        raise ApiError(status_code=404, code="USER_NOT_FOUND", message="User not found.")
    if target_user.id == admin_user.id:
        raise ApiError(
            status_code=409,
            code="CANNOT_ARCHIVE_SELF",
            message="You cannot archive your own active administrator account.",
        )
    if target_user.role == "ADMIN" and target_user.account_status == "APPROVED":
        active_admins = int(
            session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == "ADMIN", User.account_status == "APPROVED")
            )
            or 0
        )
        if active_admins <= 1:
            raise ApiError(
                status_code=409,
                code="LAST_ADMIN_PROTECTED",
                message="Cannot archive the last active administrator.",
            )
    if target_user.account_status == "ARCHIVED":
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Account is already archived.",
        )

    target_user.account_status = "ARCHIVED"
    target_user.token_version += 1

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="STAFF_ARCHIVED",
            entity_type="user",
            entity_id=target_user.id,
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Archived account {target_user.email}; clinical records and attribution preserved.",
        )
    )
    session.commit()
    session.refresh(target_user)
    return AdminStaffItem.model_validate(target_user)


def get_system_settings(session: Session) -> SystemSettingsResponse:
    row = session.get(SystemSetting, "patient_inactivity_review_days")
    if row is None:
        return SystemSettingsResponse(
            patient_inactivity_review_days=90,
            updated_at=datetime.now(timezone.utc),
        )
    return SystemSettingsResponse(
        patient_inactivity_review_days=int(row.value),
        updated_at=row.updated_at,
    )


def update_inactivity_policy(
    session: Session,
    *,
    inactivity_review_days: int,
    admin_user: User,
    audit_request_id: Optional[str] = None,
) -> SystemSettingsResponse:
    now = datetime.now(timezone.utc)
    row = session.get(SystemSetting, "patient_inactivity_review_days")
    if row is None:
        row = SystemSetting(
            key="patient_inactivity_review_days",
            value=str(inactivity_review_days),
            updated_by_user_id=admin_user.id,
            updated_at=now,
        )
        session.add(row)
    else:
        row.value = str(inactivity_review_days)
        row.updated_by_user_id = admin_user.id
        row.updated_at = now

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin_user.id,
            event_type="INACTIVITY_POLICY_UPDATED",
            entity_type="system_setting",
            entity_id="patient_inactivity_review_days",
            outcome="SUCCESS",
            request_id=audit_request_id,
            summary=f"Updated patient inactivity review period to {inactivity_review_days} days.",
        )
    )
    session.commit()
    session.refresh(row)
    return SystemSettingsResponse(
        patient_inactivity_review_days=int(row.value),
        updated_at=row.updated_at,
    )
