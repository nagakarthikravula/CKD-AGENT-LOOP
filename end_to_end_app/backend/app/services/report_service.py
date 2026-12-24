from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Optional
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.models.entities import AssessmentReport, Patient, ResearchPrediction, User
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.report_repository import ReportRepository
from app.schemas.persistence import AuditEventCreate
from app.schemas.reports import AssessmentReportListResponse, AssessmentReportResponse
from app.services.assessment_result_service import _parse_snapshot
from app.services.assessment_service import get_assessment_or_404
from app.services.patient_service import get_patient_or_404
from app.services.pdf_report_service import build_assessment_pdf


REPORT_TEMPLATE_VERSION = "p4-v1"


def _canonical_snapshot_sha256(snapshot: dict) -> str:
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _resolve_storage_dir(storage_dir: Optional[Path] = None) -> Path:
    base = (storage_dir or Path(settings.report_storage_dir)).resolve()
    base.mkdir(parents=True, exist_ok=True)
    return base


def _resolve_safe_report_path(base_dir: Path, storage_key: str) -> Path:
    if not storage_key or "/" in storage_key or "\\" in storage_key or ".." in storage_key:
        raise ApiError(
            status_code=400,
            code="INVALID_STORAGE_KEY",
            message="Invalid report storage reference.",
        )
    candidate = (base_dir / storage_key).resolve()
    if not candidate.is_relative_to(base_dir.resolve()):
        raise ApiError(
            status_code=400,
            code="INVALID_STORAGE_KEY",
            message="Invalid report storage reference.",
        )
    return candidate


def _to_report_response(
    report: AssessmentReport,
    patient: Patient,
) -> AssessmentReportResponse:
    return AssessmentReportResponse(
        id=report.id,
        assessment_id=report.assessment_id,
        patient_id=patient.id,
        patient_code=patient.patient_code,
        generated_by_user_id=report.generated_by_user_id,
        report_type=report.report_type,
        template_version=report.template_version,
        report_version=report.report_version,
        lifecycle_status=report.lifecycle_status,  # type: ignore[arg-type]
        content_sha256=report.content_sha256,
        assessment_snapshot_sha256=report.assessment_snapshot_sha256,
        content_size_bytes=report.content_size_bytes,
        is_synthetic=report.is_synthetic,
        archived_at=report.archived_at,
        created_at=report.created_at,
    )


def generate_assessment_report(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    report_type: str = "SYNTHETIC_ASSESSMENT_SUMMARY",
    request_id: Optional[str] = None,
    storage_dir: Optional[Path] = None,
) -> AssessmentReportResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.assessment_status != "SUBMITTED_AWAITING_MODEL":
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_NOT_FINALIZED",
            message="Reports can only be generated for submitted finalized assessments.",
        )

    snapshot = _parse_snapshot(assessment.input_snapshot_json)
    if snapshot is None:
        raise ApiError(
            status_code=409,
            code="SNAPSHOT_UNAVAILABLE",
            message="Finalized assessment snapshot is missing or invalid.",
        )

    patient = get_patient_or_404(session, assessment.patient_id)
    responsible_id = assessment.submitted_by_user_id or assessment.created_by_user_id
    responsible_user = session.get(User, responsible_id) if responsible_id else None

    report_id = str(uuid4())
    generated_at = datetime.now(timezone.utc)
    snapshot_sha256 = _canonical_snapshot_sha256(snapshot)
    latest_rp = session.scalar(
        select(ResearchPrediction)
        .where(ResearchPrediction.assessment_id == assessment.id)
        .order_by(ResearchPrediction.executed_at.desc())
        .limit(1)
    )
    rp_dict = (
        {
            "model_family": latest_rp.model_family,
            "classification": latest_rp.classification,
            "prediction_target": latest_rp.prediction_target,
            "prediction_horizon_months": latest_rp.prediction_horizon_months,
            "executed_at": latest_rp.executed_at.isoformat(),
            "gradient_boosting_probability": latest_rp.gradient_boosting_probability,
            "gradient_boosting_class": latest_rp.gradient_boosting_class,
            "logistic_regression_probability": latest_rp.logistic_regression_probability,
            "logistic_regression_class": latest_rp.logistic_regression_class,
            "primary_model_identity": latest_rp.primary_model_identity,
            "primary_model_probability": latest_rp.primary_model_probability,
            "prediction_score_percent": latest_rp.prediction_score_percent,
            "risk_category": latest_rp.risk_category,
            "risk_band_version": latest_rp.risk_band_version,
            "model_bundle_identity": latest_rp.model_bundle_identity,
            "model_bundle_sha256": latest_rp.model_bundle_sha256,
            "limitations": latest_rp.limitations,
        }
        if latest_rp is not None
        else None
    )

    pdf_bytes = build_assessment_pdf(
        report_id=report_id,
        generated_at=generated_at,
        template_version=REPORT_TEMPLATE_VERSION,
        assessment_id=assessment.id,
        assessment_status=assessment.assessment_status,
        input_schema_version=assessment.input_schema_version,
        assessment_cutoff_at=assessment.assessment_cutoff_at,
        created_at=assessment.created_at,
        submitted_at=assessment.submitted_at,
        responsible_staff_name=(
            responsible_user.display_name if responsible_user else None
        ),
        snapshot=snapshot,
        snapshot_sha256=snapshot_sha256,
        research_prediction=rp_dict,
    )

    if len(pdf_bytes) == 0 or len(pdf_bytes) > settings.max_report_bytes:
        raise ApiError(
            status_code=413,
            code="REPORT_SIZE_EXCEEDED",
            message="Generated PDF report exceeds allowed size limits.",
        )

    content_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    storage_key = f"{report_id}.pdf"
    base_dir = _resolve_storage_dir(storage_dir)
    target_path = _resolve_safe_report_path(base_dir, storage_key)

    # Atomic write via temporary file in the same directory.
    fd, tmp_name = tempfile.mkstemp(prefix="tmp_rep_", suffix=".pdf", dir=base_dir)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(pdf_bytes)
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    repo = ReportRepository(session)
    report: Optional[AssessmentReport] = None
    max_attempts = 6
    try:
        for attempt in range(max_attempts):
            try:
                report_version = repo.get_next_version(assessment.id)
                candidate = AssessmentReport(
                    id=report_id,
                    assessment_id=assessment.id,
                    generated_by_user_id=staff_user.id,
                    report_type=report_type,
                    template_version=REPORT_TEMPLATE_VERSION,
                    report_version=report_version,
                    lifecycle_status="GENERATED",
                    content_sha256=content_sha256,
                    assessment_snapshot_sha256=snapshot_sha256,
                    content_size_bytes=len(pdf_bytes),
                    storage_key=storage_key,
                    pdf_content=(
                        pdf_bytes
                        if session.get_bind().dialect.name != "sqlite"
                        else None
                    ),
                    is_synthetic=True,
                    created_at=generated_at,
                )
                repo.create(candidate)
                AuditEventRepository(session).create(
                    AuditEventCreate(
                        actor_user_id=staff_user.id,
                        event_type="REPORT_GENERATED",
                        entity_type="assessment_report",
                        entity_id=candidate.id,
                        outcome="SUCCESS",
                        request_id=request_id,
                        summary=(
                            f"Generated synthetic PDF report v{report_version} "
                            f"for assessment {assessment.id}."
                        ),
                    )
                )
                session.commit()
                report = candidate
                break
            except IntegrityError:
                session.rollback()
                if attempt == max_attempts - 1:
                    raise ApiError(
                        status_code=409,
                        code="REPORT_VERSION_CONFLICT",
                        message="Concurrent report generation conflict; please retry.",
                    )
    except Exception:
        session.rollback()
        target_path.unlink(missing_ok=True)
        raise

    assert report is not None
    session.refresh(report)
    return _to_report_response(report, patient)


def list_reports(
    session: Session,
    *,
    search: Optional[str] = None,
    patient_id: Optional[str] = None,
    assessment_id: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    archived: str = "exclude",
    limit: int = 20,
    offset: int = 0,
) -> AssessmentReportListResponse:
    rows, total = ReportRepository(session).list_reports(
        search=search,
        patient_id=patient_id,
        assessment_id=assessment_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
        archived=archived,
        limit=limit,
        offset=offset,
    )
    return AssessmentReportListResponse(
        items=[_to_report_response(r, p) for r, _a, p in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_report_metadata(
    session: Session,
    report_id: str,
) -> AssessmentReportResponse:
    report = ReportRepository(session).get_by_id(report_id)
    if report is None:
        raise ApiError(
            status_code=404,
            code="REPORT_NOT_FOUND",
            message="Assessment report not found.",
        )
    assessment = get_assessment_or_404(session, report.assessment_id)
    patient = get_patient_or_404(session, assessment.patient_id)
    return _to_report_response(report, patient)


def retrieve_report_pdf_bytes(
    session: Session,
    *,
    report_id: str,
    staff_user: User,
    disposition: str,
    request_id: Optional[str] = None,
    storage_dir: Optional[Path] = None,
) -> tuple[bytes, str]:
    report = ReportRepository(session).get_by_id(report_id)
    if report is None:
        raise ApiError(
            status_code=404,
            code="REPORT_NOT_FOUND",
            message="Assessment report not found.",
        )

    if report.lifecycle_status != "GENERATED":
        raise ApiError(
            status_code=409,
            code="REPORT_CONTENT_UNAVAILABLE",
            message="Report content is unavailable.",
        )

    base_dir = _resolve_storage_dir(storage_dir)
    file_path = _resolve_safe_report_path(base_dir, report.storage_key)

    if file_path.is_file():
        pdf_bytes = file_path.read_bytes()
    elif report.pdf_content is not None:
        pdf_bytes = bytes(report.pdf_content)
        try:
            file_path.write_bytes(pdf_bytes)
        except OSError:
            pass
    else:
        AuditEventRepository(session).create(
            AuditEventCreate(
                actor_user_id=staff_user.id,
                event_type="REPORT_ACCESS_FAILED",
                entity_type="assessment_report",
                entity_id=report.id,
                outcome="FAILURE",
                request_id=request_id,
                summary="Stored PDF report file is missing.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=404,
            code="REPORT_CONTENT_UNAVAILABLE",
            message="Stored report content is unavailable.",
        )

    actual_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    if actual_sha256 != report.content_sha256:
        AuditEventRepository(session).create(
            AuditEventCreate(
                actor_user_id=staff_user.id,
                event_type="REPORT_INTEGRITY_MISMATCH",
                entity_type="assessment_report",
                entity_id=report.id,
                outcome="FAILURE",
                request_id=request_id,
                summary="Stored PDF report digest mismatch.",
            )
        )
        session.commit()
        raise ApiError(
            status_code=409,
            code="REPORT_CONTENT_CORRUPTED",
            message="Stored report failed integrity verification.",
        )

    event_type = "REPORT_PREVIEWED" if disposition == "inline" else "REPORT_DOWNLOADED"
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type=event_type,
            entity_type="assessment_report",
            entity_id=report.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"{event_type.replace('_', ' ').title()} for assessment {report.assessment_id}.",
        )
    )
    session.commit()

    safe_filename = f"jatayuu-assessment-report-{report.id[:8]}.pdf"
    return pdf_bytes, safe_filename


def archive_report(
    session: Session,
    *,
    report_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentReportResponse:
    report = ReportRepository(session).get_by_id(report_id)
    if report is None:
        raise ApiError(status_code=404, code="REPORT_NOT_FOUND", message="Assessment report not found.")
    if report.archived_at is not None:
        raise ApiError(status_code=409, code="REPORT_ALREADY_ARCHIVED", message="Report is already archived.")
    now = datetime.now(timezone.utc)
    report.archived_at = now
    report.archived_by_user_id = staff_user.id
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="REPORT_ARCHIVED",
            entity_type="assessment_report",
            entity_id=report.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Archived report {report.id} while preserving PDF content and SHA-256.",
        )
    )
    session.commit()
    session.refresh(report)
    assessment = get_assessment_or_404(session, report.assessment_id)
    patient = get_patient_or_404(session, assessment.patient_id)
    return _to_report_response(report, patient)


def restore_report(
    session: Session,
    *,
    report_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentReportResponse:
    report = ReportRepository(session).get_by_id(report_id)
    if report is None:
        raise ApiError(status_code=404, code="REPORT_NOT_FOUND", message="Assessment report not found.")
    if report.archived_at is None:
        raise ApiError(status_code=409, code="REPORT_NOT_ARCHIVED", message="Report is not archived.")
    report.archived_at = None
    report.archived_by_user_id = None
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="REPORT_RESTORED",
            entity_type="assessment_report",
            entity_id=report.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Restored report {report.id} to active report listing.",
        )
    )
    session.commit()
    session.refresh(report)
    assessment = get_assessment_or_404(session, report.assessment_id)
    patient = get_patient_or_404(session, assessment.patient_id)
    return _to_report_response(report, patient)
