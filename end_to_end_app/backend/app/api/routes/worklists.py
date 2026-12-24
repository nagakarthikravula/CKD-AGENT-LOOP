from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.worklist import (
    WorklistCapacityResponse,
    WorklistCapacityUpdateRequest,
    WorklistItemCreateRequest,
    WorklistItemResponse,
    WorklistItemUpdateRequest,
    WorklistListResponse,
    WorklistReviewStatus,
    WorklistSummaryResponse,
)
from app.services.worklist_service import (
    add_worklist_item,
    get_worklist_capacity,
    get_worklist_summary,
    list_worklist_items,
    remove_worklist_item,
    update_worklist_capacity,
    update_worklist_item,
)


router = APIRouter(prefix="/worklists", tags=["Worklists"])


@router.get("/current/items", response_model=WorklistListResponse)
def list_current_worklist_items_route(
    search: Optional[str] = Query(default=None, max_length=120),
    status_filter: Optional[WorklistReviewStatus] = Query(default=None, alias="status"),
    sort_by: Literal["created_at", "updated_at", "patient_code", "review_status"] = Query(
        default="created_at"
    ),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistListResponse:
    return list_worklist_items(
        db,
        staff_user=staff_user,
        search=search,
        status_filter=status_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/current/items",
    response_model=WorklistItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def add_current_worklist_item_route(
    payload: WorklistItemCreateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistItemResponse:
    return add_worklist_item(
        db,
        staff_user=staff_user,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.patch(
    "/current/items/{item_id}",
    response_model=WorklistItemResponse,
    dependencies=[Depends(require_csrf)],
)
def update_current_worklist_item_route(
    item_id: str,
    payload: WorklistItemUpdateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistItemResponse:
    return update_worklist_item(
        db,
        staff_user=staff_user,
        item_id=item_id,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.delete(
    "/current/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
def remove_current_worklist_item_route(
    item_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> Response:
    remove_worklist_item(
        db,
        staff_user=staff_user,
        item_id=item_id,
        request_id=getattr(request.state, "request_id", None),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/current/capacity", response_model=WorklistCapacityResponse)
def get_current_worklist_capacity_route(
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistCapacityResponse:
    return get_worklist_capacity(db, staff_user)


@router.patch(
    "/current/capacity",
    response_model=WorklistCapacityResponse,
    dependencies=[Depends(require_csrf)],
)
def update_current_worklist_capacity_route(
    payload: WorklistCapacityUpdateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistCapacityResponse:
    return update_worklist_capacity(
        db,
        staff_user=staff_user,
        new_capacity=payload.capacity,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/current/summary", response_model=WorklistSummaryResponse)
def get_current_worklist_summary_route(
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> WorklistSummaryResponse:
    return get_worklist_summary(db, staff_user)
