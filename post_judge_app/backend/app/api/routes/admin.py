from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import require_admin, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.admin import (
    AdminAuditListResponse,
    AdminDashboardResponse,
    AdminStaffItem,
    AdminStaffListResponse,
    RejectStaffRequest,
    StaffAccessRequestItem,
    StaffAccessRequestListResponse,
)
from app.services.admin_service import (
    approve_staff_request,
    disable_staff_user,
    enable_staff_user,
    get_admin_dashboard,
    list_audit_events,
    list_staff_access_requests,
    list_staff_users,
    reject_staff_request,
)


router = APIRouter(prefix="/admin", tags=["Administrator"])


@router.get(
    "/dashboard",
    response_model=AdminDashboardResponse,
)
def admin_dashboard(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminDashboardResponse:
    return get_admin_dashboard(db)


@router.get(
    "/staff",
    response_model=AdminStaffListResponse,
)
def admin_list_staff(
    search: Optional[str] = Query(default=None, max_length=120),
    status: Optional[Literal["PENDING", "APPROVED", "REJECTED", "DISABLED"]] = Query(default=None),
    role: Optional[Literal["ADMIN", "CLINICAL_STAFF"]] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStaffListResponse:
    return list_staff_users(
        db,
        search=search,
        status=status,
        role=role,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/staff/requests",
    response_model=StaffAccessRequestListResponse,
)
def admin_list_requests(
    status: Optional[Literal["PENDING", "APPROVED", "REJECTED", "CANCELLED"]] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StaffAccessRequestListResponse:
    return list_staff_access_requests(
        db,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/staff/requests/{request_id}/approve",
    response_model=StaffAccessRequestItem,
    dependencies=[Depends(require_csrf)],
)
def admin_approve_request(
    request_id: str,
    request: Request,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StaffAccessRequestItem:
    return approve_staff_request(
        db,
        request_id_param=request_id,
        admin_user=admin_user,
        audit_request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/staff/requests/{request_id}/reject",
    response_model=StaffAccessRequestItem,
    dependencies=[Depends(require_csrf)],
)
def admin_reject_request(
    request_id: str,
    payload: RejectStaffRequest,
    request: Request,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StaffAccessRequestItem:
    return reject_staff_request(
        db,
        request_id_param=request_id,
        admin_user=admin_user,
        reason=payload.reason,
        audit_request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/staff/{user_id}/disable",
    response_model=AdminStaffItem,
    dependencies=[Depends(require_csrf)],
)
def admin_disable_staff(
    user_id: str,
    request: Request,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStaffItem:
    return disable_staff_user(
        db,
        target_user_id=user_id,
        admin_user=admin_user,
        audit_request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/staff/{user_id}/enable",
    response_model=AdminStaffItem,
    dependencies=[Depends(require_csrf)],
)
def admin_enable_staff(
    user_id: str,
    request: Request,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStaffItem:
    return enable_staff_user(
        db,
        target_user_id=user_id,
        admin_user=admin_user,
        audit_request_id=getattr(request.state, "request_id", None),
    )


@router.get(
    "/audit",
    response_model=AdminAuditListResponse,
)
def admin_list_audit(
    event_type: Optional[str] = Query(default=None, max_length=64),
    outcome: Optional[Literal["SUCCESS", "FAILURE", "DENIED"]] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminAuditListResponse:
    return list_audit_events(
        db,
        event_type=event_type,
        outcome=outcome,
        limit=limit,
        offset=offset,
    )
