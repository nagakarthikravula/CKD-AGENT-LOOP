from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.clinical import (
    AssessmentListResponse,
    AssessmentPreparationResponse,
    ObservationBulkCreateRequest,
    ObservationCreateRequest,
    ObservationListResponse,
    ObservationRecordResponse,
    PatientCompleteRegistrationRequest,
    PatientCreateRequest,
    PatientListResponse,
    PatientRecordResponse,
    PatientStatusActionRequest,
    PatientSummaryResponse,
    PatientTrendsResponse,
    PatientUpdateRequest,
    PreviousObservationsResponse,
)
from app.services.assessment_service import list_assessments
from app.services.observation_service import (
    create_patient_observation,
    create_patient_observations_bulk,
    get_patient_observation,
    get_patient_trends,
    get_previous_observations,
    list_patient_observations,
)
from app.services.record_quality_service import prepare_patient_assessment
from app.services.patient_service import (
    archive_patient,
    change_patient_status,
    complete_patient_registration,
    create_patient,
    get_patient_or_404,
    get_patient_summary,
    list_patients,
    restore_patient,
    to_patient_response,
    update_patient,
)


router = APIRouter(prefix="/patients", tags=["Patients & Observations"])


@router.get("", response_model=PatientListResponse)
def get_patients(
    search: Optional[str] = Query(default=None, max_length=120),
    status_filter: Literal[
        "active", "inactive", "review_required", "archived", "incomplete", "all"
    ] = Query(default="active", alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientListResponse:
    return list_patients(
        db,
        search=search,
        status=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=PatientRecordResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def register_patient(
    payload: PatientCreateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return create_patient(
        db,
        payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/{patient_id}", response_model=PatientRecordResponse)
def get_patient(
    patient_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return to_patient_response(db, get_patient_or_404(db, patient_id))


@router.patch(
    "/{patient_id}/complete-registration",
    response_model=PatientRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def complete_registration_route(
    patient_id: str,
    payload: PatientCompleteRegistrationRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return complete_patient_registration(
        db,
        patient_id=patient_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{patient_id}/status",
    response_model=PatientRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def update_patient_status_route(
    patient_id: str,
    payload: PatientStatusActionRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return change_patient_status(
        db,
        patient_id=patient_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.patch(
    "/{patient_id}",
    response_model=PatientRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def patch_patient(
    patient_id: str,
    payload: PatientUpdateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return update_patient(
        db,
        patient_id=patient_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/{patient_id}/summary", response_model=PatientSummaryResponse)
def patient_summary(
    patient_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientSummaryResponse:
    return get_patient_summary(db, patient_id)


@router.post(
    "/{patient_id}/archive",
    response_model=PatientRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def archive_patient_route(
    patient_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return archive_patient(
        db,
        patient_id=patient_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{patient_id}/restore",
    response_model=PatientRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def restore_patient_route(
    patient_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientRecordResponse:
    return restore_patient(
        db,
        patient_id=patient_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/{patient_id}/observations", response_model=ObservationListResponse)
def get_observations(
    patient_id: str,
    observation_type: Optional[str] = Query(default=None, max_length=64),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ObservationListResponse:
    return list_patient_observations(
        db,
        patient_id=patient_id,
        observation_type=observation_type,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{patient_id}/observations",
    response_model=ObservationRecordResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_observation(
    patient_id: str,
    payload: ObservationCreateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ObservationRecordResponse:
    return create_patient_observation(
        db,
        patient_id=patient_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{patient_id}/observations/bulk",
    response_model=list[ObservationRecordResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def post_patient_observations_bulk(
    patient_id: str,
    payload: ObservationBulkCreateRequest,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> list[ObservationRecordResponse]:
    return create_patient_observations_bulk(
        db,
        patient_id=patient_id,
        payload=payload,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get(
    "/{patient_id}/observations/{observation_id}",
    response_model=ObservationRecordResponse,
)
def get_observation_detail(
    patient_id: str,
    observation_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ObservationRecordResponse:
    return get_patient_observation(
        db,
        patient_id=patient_id,
        observation_id=observation_id,
    )


@router.get("/{patient_id}/trends", response_model=PatientTrendsResponse)
def patient_trends(
    patient_id: str,
    observation_type: Optional[str] = Query(default=None, max_length=64),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PatientTrendsResponse:
    return get_patient_trends(
        db,
        patient_id=patient_id,
        observation_type=observation_type,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/{patient_id}/assessments", response_model=AssessmentListResponse)
def patient_assessments(
    patient_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentListResponse:
    get_patient_or_404(db, patient_id)
    return list_assessments(db, patient_id=patient_id, limit=limit, offset=offset)


@router.get("/{patient_id}/previous-observations", response_model=PreviousObservationsResponse)
def patient_previous_observations(
    patient_id: str,
    as_of: Optional[datetime] = Query(default=None),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> PreviousObservationsResponse:
    return get_previous_observations(db, patient_id=patient_id, as_of=as_of)


@router.get("/{patient_id}/assessment-preparation", response_model=AssessmentPreparationResponse)
def patient_assessment_preparation(
    patient_id: str,
    cutoff_at: Optional[datetime] = Query(default=None),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentPreparationResponse:
    return prepare_patient_assessment(db, patient_id=patient_id, cutoff_at=cutoff_at)
