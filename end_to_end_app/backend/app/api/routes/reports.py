from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import require_clinical_staff, require_csrf
from app.database.session import get_db
from app.models.entities import User
from app.schemas.reports import AssessmentReportListResponse, AssessmentReportResponse
from app.services.report_service import (
    archive_report,
    get_report_metadata,
    list_reports,
    restore_report,
    retrieve_report_pdf_bytes,
)


router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("", response_model=AssessmentReportListResponse)
def list_reports_route(
    search: Optional[str] = Query(default=None, max_length=120),
    patient_id: Optional[str] = Query(default=None),
    assessment_id: Optional[str] = Query(default=None),
    status_filter: Optional[Literal["GENERATED", "FAILED", "UNAVAILABLE"]] = Query(
        default=None, alias="status"
    ),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    archived: Literal["exclude", "only", "all"] = Query(default="exclude"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentReportListResponse:
    return list_reports(
        db,
        search=search,
        patient_id=patient_id,
        assessment_id=assessment_id,
        status=status_filter,
        date_from=date_from,
        date_to=date_to,
        archived=archived,
        limit=limit,
        offset=offset,
    )


@router.get("/{report_id}", response_model=AssessmentReportResponse)
def get_report_route(
    report_id: str,
    _staff: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentReportResponse:
    return get_report_metadata(db, report_id)


@router.get("/{report_id}/download")
def download_report_route(
    report_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> Response:
    pdf_bytes, filename = retrieve_report_pdf_bytes(
        db,
        report_id=report_id,
        staff_user=staff_user,
        disposition="attachment",
        request_id=getattr(request.state, "request_id", None),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{report_id}/preview")
def preview_report_route(
    report_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> Response:
    pdf_bytes, filename = retrieve_report_pdf_bytes(
        db,
        report_id=report_id,
        staff_user=staff_user,
        disposition="inline",
        request_id=getattr(request.state, "request_id", None),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post(
    "/{report_id}/archive",
    response_model=AssessmentReportResponse,
    dependencies=[Depends(require_csrf)],
)
def archive_report_route(
    report_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentReportResponse:
    return archive_report(
        db,
        report_id=report_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post(
    "/{report_id}/restore",
    response_model=AssessmentReportResponse,
    dependencies=[Depends(require_csrf)],
)
def restore_report_route(
    report_id: str,
    request: Request,
    staff_user: User = Depends(require_clinical_staff),
    db: Session = Depends(get_db),
) -> AssessmentReportResponse:
    return restore_report(
        db,
        report_id=report_id,
        staff_user=staff_user,
        request_id=getattr(request.state, "request_id", None),
    )
