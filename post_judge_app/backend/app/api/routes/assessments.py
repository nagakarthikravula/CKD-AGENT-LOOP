from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.clinical import (
    AssessmentCreateRequest,
    AssessmentListResponse,
    AssessmentRecordResponse,
    AssessmentUpdateRequest,
)
from app.services.assessment_service import (
    cancel_assessment,
    create_assessment_draft,
    get_assessment,
    list_assessments,
    submit_assessment,
    update_assessment_draft,
    validate_assessment,
)


router = APIRouter(prefix="/assessments", tags=["Assessments"])


@router.post(
    "",
    response_model=AssessmentRecordResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_assessment_route(
    payload: AssessmentCreateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return create_assessment_draft(
        db,
        payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("", response_model=AssessmentListResponse)
def list_assessments_route(
    patient_id: Optional[str] = Query(default=None),
    status_filter: Optional[
        Literal["DRAFT", "VALIDATED", "SUBMITTED_AWAITING_MODEL", "CANCELLED"]
    ] = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentListResponse:
    return list_assessments(
        db,
        patient_id=patient_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/{assessment_id}", response_model=AssessmentRecordResponse)
def get_assessment_route(
    assessment_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return get_assessment(db, assessment_id)


@router.patch(
    "/{assessment_id}",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def patch_assessment_route(
    assessment_id: str,
    payload: AssessmentUpdateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return update_assessment_draft(
        db,
        assessment_id=assessment_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{assessment_id}/validate",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def validate_assessment_route(
    assessment_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return validate_assessment(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{assessment_id}/submit",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def submit_assessment_route(
    assessment_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return submit_assessment(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{assessment_id}/cancel",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def cancel_assessment_route(
    assessment_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return cancel_assessment(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )
