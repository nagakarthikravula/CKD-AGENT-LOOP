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
from app.schemas.reports import (
    AssessmentReportResponse,
    AssessmentResultResponse,
    ExplanationAvailabilityResponse,
    ReportGenerateRequest,
)
from app.services.assessment_result_service import get_assessment_results
from app.services.assessment_service import (
    archive_assessment,
    cancel_assessment,
    create_assessment_draft,
    get_assessment,
    list_assessments,
    restore_assessment,
    submit_assessment,
    update_assessment_draft,
    validate_assessment,
)
from app.services.explanation_availability_service import (
    get_explanation_availability,
)
from app.services.report_service import generate_assessment_report
from app.services.research_inference_service import (
    ResearchPredictionResultResponse,
    ResearchPredictRequest,
    ResearchReadinessResponse,
    execute_research_prediction,
    get_persisted_research_prediction,
    prepare_published_model_inputs,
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
    archived: Literal["exclude", "only", "all"] = Query(default="exclude"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentListResponse:
    return list_assessments(
        db,
        patient_id=patient_id,
        status=status_filter,
        archived=archived,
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


@router.post(
    "/{assessment_id}/archive",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def archive_assessment_route(
    assessment_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return archive_assessment(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{assessment_id}/restore",
    response_model=AssessmentRecordResponse,
    dependencies=[Depends(require_csrf)],
)
def restore_assessment_route(
    assessment_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentRecordResponse:
    return restore_assessment(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/{assessment_id}/results", response_model=AssessmentResultResponse)
def get_assessment_results_route(
    assessment_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentResultResponse:
    return get_assessment_results(db, assessment_id)


@router.get(
    "/{assessment_id}/explanations",
    response_model=ExplanationAvailabilityResponse,
)
def get_assessment_explanations_route(
    assessment_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ExplanationAvailabilityResponse:
    return get_explanation_availability(db, assessment_id)


@router.post(
    "/{assessment_id}/reports",
    response_model=AssessmentReportResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def generate_report_route(
    assessment_id: str,
    request: Request,
    payload: Optional[ReportGenerateRequest] = None,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentReportResponse:
    report_type = payload.report_type if payload else "SYNTHETIC_ASSESSMENT_SUMMARY"
    return generate_assessment_report(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        report_type=report_type,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get(
    "/{assessment_id}/research-readiness",
    response_model=ResearchReadinessResponse,
)
def get_research_readiness_route(
    assessment_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ResearchReadinessResponse:
    return prepare_published_model_inputs(db, assessment_id=assessment_id)


@router.get(
    "/{assessment_id}/research-prediction",
    response_model=Optional[ResearchPredictionResultResponse],
)
def get_research_prediction_route(
    assessment_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> Optional[ResearchPredictionResultResponse]:
    return get_persisted_research_prediction(db, assessment_id=assessment_id)


@router.post(
    "/{assessment_id}/research-predict",
    response_model=ResearchPredictionResultResponse,
    dependencies=[Depends(require_csrf)],
)
def execute_research_prediction_route(
    assessment_id: str,
    request: Request,
    payload: Optional[ResearchPredictRequest] = None,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> ResearchPredictionResultResponse:
    return execute_research_prediction(
        db,
        assessment_id=assessment_id,
        staff_user=staff_user,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
