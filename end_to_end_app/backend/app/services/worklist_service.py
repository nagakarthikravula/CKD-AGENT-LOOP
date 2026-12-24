from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import asc, desc, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models.entities import Assessment, Patient, User, UserSetting, WorklistItem
from app.repositories.audit_repository import AuditEventRepository
from app.schemas.persistence import AuditEventCreate
from app.schemas.worklist import (
    WorklistCapacityResponse,
    WorklistItemCreateRequest,
    WorklistItemResponse,
    WorklistItemUpdateRequest,
    WorklistListResponse,
    WorklistSummaryResponse,
)
from app.services.patient_service import get_patient_or_404


def ensure_user_setting(session: Session, user_id: str) -> UserSetting:
    setting = session.scalar(select(UserSetting).where(UserSetting.user_id == user_id))
    if setting is not None:
        return setting
    setting = UserSetting(user_id=user_id, worklist_capacity=100, default_page_size=20, compact_density=False)
    session.add(setting)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalar(select(UserSetting).where(UserSetting.user_id == user_id))
        if existing is None:
            raise
        return existing
    session.refresh(setting)
    return setting


def _count_active_occupancy(session: Session, owner_user_id: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(WorklistItem)
            .where(
                WorklistItem.assigned_to_user_id == owner_user_id,
                WorklistItem.is_active.is_(True),
            )
        )
        or 0
    )


def _build_capacity_response(capacity: int, occupied: int) -> WorklistCapacityResponse:
    remaining = max(0, capacity - occupied)
    utilization = round((occupied / capacity) * 100.0, 2) if capacity > 0 else 0.0
    return WorklistCapacityResponse(
        capacity=capacity,
        occupied=occupied,
        remaining=remaining,
        utilization_percent=utilization,
    )


def get_worklist_capacity(session: Session, staff_user: User) -> WorklistCapacityResponse:
    setting = ensure_user_setting(session, staff_user.id)
    occupied = _count_active_occupancy(session, staff_user.id)
    return _build_capacity_response(setting.worklist_capacity, occupied)


def update_worklist_capacity(
    session: Session,
    *,
    staff_user: User,
    new_capacity: int,
    request_id: Optional[str] = None,
) -> WorklistCapacityResponse:
    ensure_user_setting(session, staff_user.id)
    now = datetime.now(timezone.utc)

    occupied_subq = (
        select(func.count())
        .select_from(WorklistItem)
        .where(
            WorklistItem.assigned_to_user_id == staff_user.id,
            WorklistItem.is_active.is_(True),
        )
        .scalar_subquery()
    )
    res = session.execute(
        update(UserSetting)
        .where(
            UserSetting.user_id == staff_user.id,
            occupied_subq <= new_capacity,
        )
        .values(worklist_capacity=new_capacity, updated_at=now)
    )
    if res.rowcount != 1:
        session.rollback()
        occupied = _count_active_occupancy(session, staff_user.id)
        raise ApiError(
            status_code=409,
            code="CAPACITY_BELOW_OCCUPANCY",
            message=(
                f"Cannot reduce worklist capacity to {new_capacity} while {occupied} "
                "active items are queued. Remove items first."
            ),
        )

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="WORKLIST_CAPACITY_UPDATED",
            entity_type="user_setting",
            entity_id=staff_user.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Updated personal worklist capacity to {new_capacity}.",
        )
    )
    session.commit()
    occupied = _count_active_occupancy(session, staff_user.id)
    return _build_capacity_response(new_capacity, occupied)


def _latest_assessment_map(
    session: Session, patient_ids: list[str]
) -> dict[str, Assessment]:
    if not patient_ids:
        return {}
    rows = session.scalars(
        select(Assessment)
        .where(Assessment.patient_id.in_(patient_ids))
        .order_by(Assessment.created_at.desc(), Assessment.id.desc())
    ).all()
    mapping: dict[str, Assessment] = {}
    for row in rows:
        if row.patient_id not in mapping:
            mapping[row.patient_id] = row
    return mapping


def _to_item_response(
    item: WorklistItem,
    patient: Patient,
    latest_assessment: Optional[Assessment],
) -> WorklistItemResponse:
    return WorklistItemResponse(
        id=item.id,
        owner_user_id=item.assigned_to_user_id or "",
        patient_id=patient.id,
        patient_code=patient.patient_code,
        patient_display_name=patient.display_name,
        synthetic_age_years=patient.synthetic_age_years,
        synthetic_sex=patient.synthetic_sex,
        patient_is_active=patient.is_active,
        review_status=item.review_status,  # type: ignore[arg-type]
        notes=item.notes,
        latest_assessment_id=latest_assessment.id if latest_assessment else None,
        latest_assessment_status=(
            latest_assessment.assessment_status if latest_assessment else None
        ),
        latest_assessment_at=(
            latest_assessment.created_at if latest_assessment else None
        ),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def add_worklist_item(
    session: Session,
    *,
    staff_user: User,
    payload: WorklistItemCreateRequest,
    request_id: Optional[str] = None,
) -> WorklistItemResponse:
    patient = get_patient_or_404(session, payload.patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Archived patients cannot be added to an active worklist.",
        )

    ensure_user_setting(session, staff_user.id)
    now = datetime.now(timezone.utc)

    # Acquire SQLite write lock before reading occupancy or re-checking patient active state.
    session.execute(
        update(UserSetting)
        .where(UserSetting.user_id == staff_user.id)
        .values(updated_at=now)
    )
    session.refresh(patient)
    if not patient.is_active:
        session.rollback()
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Archived patients cannot be added to an active worklist.",
        )
    setting = session.scalar(
        select(UserSetting).where(UserSetting.user_id == staff_user.id)
    )
    assert setting is not None

    existing = session.scalar(
        select(WorklistItem).where(
            WorklistItem.assigned_to_user_id == staff_user.id,
            WorklistItem.patient_id == patient.id,
            WorklistItem.is_active.is_(True),
        )
    )
    if existing is not None:
        session.rollback()
        raise ApiError(
            status_code=409,
            code="WORKLIST_DUPLICATE_PATIENT",
            message="Patient is already active on your worklist.",
        )

    occupied = _count_active_occupancy(session, staff_user.id)
    if occupied >= setting.worklist_capacity:
        session.rollback()
        raise ApiError(
            status_code=409,
            code="WORKLIST_CAPACITY_REACHED",
            message=(
                f"Worklist capacity of {setting.worklist_capacity} reached. "
                "Remove an item or increase capacity."
            ),
        )

    item = WorklistItem(
        patient_id=patient.id,
        assigned_to_user_id=staff_user.id,
        queue_capacity=setting.worklist_capacity,
        review_status="QUEUED",
        notes=payload.notes,
        is_active=True,
    )
    session.add(item)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise ApiError(
            status_code=409,
            code="WORKLIST_DUPLICATE_PATIENT",
            message="Patient is already active on your worklist.",
        )

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="WORKLIST_ITEM_ADDED",
            entity_type="worklist_item",
            entity_id=item.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Added patient {patient.patient_code} to personal worklist.",
        )
    )
    session.commit()
    session.refresh(item)
    latest_map = _latest_assessment_map(session, [patient.id])
    return _to_item_response(item, patient, latest_map.get(patient.id))


def list_worklist_items(
    session: Session,
    *,
    staff_user: User,
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 20,
    offset: int = 0,
) -> WorklistListResponse:
    setting = ensure_user_setting(session, staff_user.id)
    base_stmt = (
        select(WorklistItem, Patient)
        .join(Patient, WorklistItem.patient_id == Patient.id)
        .where(
            WorklistItem.assigned_to_user_id == staff_user.id,
            WorklistItem.is_active.is_(True),
        )
    )

    if status_filter:
        base_stmt = base_stmt.where(WorklistItem.review_status == status_filter)
    if search and search.strip():
        term = f"%{search.strip()}%"
        base_stmt = base_stmt.where(
            or_(
                Patient.patient_code.ilike(term),
                Patient.display_name.ilike(term),
                WorklistItem.notes.ilike(term),
            )
        )

    total = int(
        session.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0
    )

    sort_col = {
        "created_at": WorklistItem.created_at,
        "updated_at": WorklistItem.updated_at,
        "patient_code": Patient.patient_code,
        "review_status": WorklistItem.review_status,
    }.get(sort_by, WorklistItem.created_at)
    order_fn = asc if sort_dir == "asc" else desc

    rows = session.execute(
        base_stmt.order_by(order_fn(sort_col), desc(WorklistItem.id))
        .offset(offset)
        .limit(limit)
    ).all()

    latest_map = _latest_assessment_map(session, [p.id for _w, p in rows])
    items = [_to_item_response(w, p, latest_map.get(p.id)) for w, p in rows]
    occupied = _count_active_occupancy(session, staff_user.id)
    return WorklistListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        capacity=_build_capacity_response(setting.worklist_capacity, occupied),
    )


def _get_owned_active_item(
    session: Session,
    *,
    item_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> WorklistItem:
    item = session.get(WorklistItem, item_id)
    if item is None:
        raise ApiError(
            status_code=404,
            code="WORKLIST_ITEM_NOT_FOUND",
            message="Worklist item not found.",
        )
    if item.assigned_to_user_id != staff_user.id:
        AuditEventRepository(session).create(
            AuditEventCreate(
                actor_user_id=staff_user.id,
                event_type="WORKLIST_ACCESS_DENIED",
                entity_type="worklist_item",
                entity_id=item.id,
                outcome="DENIED",
                request_id=request_id,
                summary="Rejected cross-user worklist mutation attempt.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=403,
            code="WORKLIST_FORBIDDEN",
            message="You are not authorized to access this worklist item.",
        )
    if not item.is_active:
        raise ApiError(
            status_code=409,
            code="WORKLIST_ITEM_INACTIVE",
            message="Worklist item is no longer active.",
        )
    return item


def update_worklist_item(
    session: Session,
    *,
    staff_user: User,
    item_id: str,
    payload: WorklistItemUpdateRequest,
    request_id: Optional[str] = None,
) -> WorklistItemResponse:
    item = _get_owned_active_item(
        session, item_id=item_id, staff_user=staff_user, request_id=request_id
    )
    if payload.review_status is not None:
        item.review_status = payload.review_status
    if "notes" in payload.model_fields_set:
        item.notes = payload.notes

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="WORKLIST_ITEM_UPDATED",
            entity_type="worklist_item",
            entity_id=item.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Updated worklist item status to {item.review_status}.",
        )
    )
    session.commit()
    session.refresh(item)
    patient = get_patient_or_404(session, item.patient_id)
    latest_map = _latest_assessment_map(session, [patient.id])
    return _to_item_response(item, patient, latest_map.get(patient.id))


def remove_worklist_item(
    session: Session,
    *,
    staff_user: User,
    item_id: str,
    request_id: Optional[str] = None,
) -> None:
    item = _get_owned_active_item(
        session, item_id=item_id, staff_user=staff_user, request_id=request_id
    )
    item.is_active = False
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="WORKLIST_ITEM_REMOVED",
            entity_type="worklist_item",
            entity_id=item.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Removed item from personal worklist (patient data preserved).",
        )
    )
    session.commit()


def get_worklist_summary(
    session: Session, staff_user: User
) -> WorklistSummaryResponse:
    setting = ensure_user_setting(session, staff_user.id)
    rows = session.execute(
        select(WorklistItem.review_status, func.count())
        .where(
            WorklistItem.assigned_to_user_id == staff_user.id,
            WorklistItem.is_active.is_(True),
        )
        .group_by(WorklistItem.review_status)
    ).all()
    counts = {"QUEUED": 0, "IN_REVIEW": 0, "REVIEWED": 0, "DEFERRED": 0}
    occupied = 0
    for status_val, cnt in rows:
        counts[status_val] = int(cnt)
        occupied += int(cnt)
    return WorklistSummaryResponse(
        capacity=_build_capacity_response(setting.worklist_capacity, occupied),
        status_counts=counts,
    )
