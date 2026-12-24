from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models.entities import (
    Assessment,
    AssessmentReport,
    ClinicalObservation,
    Patient,
    ResearchPrediction,
    User,
)
from app.schemas.analytics import (
    AssessmentAnalyticsSummary,
    DateCountPoint,
    ObservationAnalyticsSummary,
    OperationalAnalyticsResponse,
    PatientAnalyticsSummary,
    ReportAnalyticsSummary,
    WorklistAnalyticsSummary,
)
from app.services.worklist_service import get_worklist_summary


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_date_bounds(
    range_preset: str,
    date_from: Optional[datetime],
    date_to: Optional[datetime],
) -> tuple[str, Optional[datetime], Optional[datetime]]:
    if (date_from is None) ^ (date_to is None):
        raise ApiError(
            status_code=400,
            code="INCOMPLETE_DATE_RANGE",
            message="Both date_from and date_to are required for a custom range.",
        )
    if date_from is not None and date_to is not None:
        start = _normalize_utc(date_from)
        end = _normalize_utc(date_to)
        if start > end:
            raise ApiError(
                status_code=400,
                code="INVALID_DATE_RANGE",
                message="date_from must not be after date_to.",
            )
        if (end - start).days > 366:
            raise ApiError(
                status_code=400,
                code="DATE_RANGE_TOO_LARGE",
                message="Custom analytics range cannot exceed 366 days.",
            )
        return "custom", start, end

    now = datetime.now(timezone.utc)
    if range_preset == "all":
        return "all", None, None
    days = {"7d": 7, "30d": 30, "90d": 90}[range_preset]
    return range_preset, now - timedelta(days=days), now


def _build_trend(timestamps: list[datetime]) -> list[DateCountPoint]:
    counts = Counter(_normalize_utc(ts).date().isoformat() for ts in timestamps)
    return [DateCountPoint(date=d, count=counts[d]) for d in sorted(counts)]


def get_operational_analytics(
    session: Session,
    *,
    staff_user: User,
    range_preset: str = "30d",
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> OperationalAnalyticsResponse:
    label, start, end = _resolve_date_bounds(range_preset, date_from, date_to)

    # 1. Patients (bounded by created_at when range is set)
    p_stmt = select(Patient)
    if start is not None and end is not None:
        p_stmt = p_stmt.where(Patient.created_at >= start, Patient.created_at <= end)
    patients = session.scalars(p_stmt).all()
    active_patients = sum(1 for p in patients if p.is_active)
    archived_patients = sum(1 for p in patients if not p.is_active)
    sex_counts = Counter((p.synthetic_sex or "UNSPECIFIED") for p in patients)

    # 2. Clinical observations (bounded by observed_at)
    o_stmt = select(ClinicalObservation)
    if start is not None and end is not None:
        o_stmt = o_stmt.where(
            ClinicalObservation.observed_at >= start,
            ClinicalObservation.observed_at <= end,
        )
    observations = session.scalars(o_stmt).all()
    recorded_obs = sum(1 for o in observations if not o.is_missing)
    missing_obs = sum(1 for o in observations if o.is_missing)
    distinct_obs_patients = len({o.patient_id for o in observations})

    # 3. Assessments (bounded by created_at)
    a_stmt = select(Assessment)
    if start is not None and end is not None:
        a_stmt = a_stmt.where(
            Assessment.created_at >= start, Assessment.created_at <= end
        )
    assessments = session.scalars(a_stmt).all()
    assess_status = Counter(a.assessment_status for a in assessments)
    submitted_ids = [
        a.id for a in assessments if a.assessment_status == "SUBMITTED_AWAITING_MODEL"
    ]
    predicted_ids: set[str] = set()
    if submitted_ids:
        predicted_ids = set(
            session.scalars(
                select(ResearchPrediction.assessment_id).where(
                    ResearchPrediction.assessment_id.in_(submitted_ids)
                )
            ).all()
        )
    completed_with_pred = sum(1 for aid in submitted_ids if aid in predicted_ids)
    saved_without_pred = len(submitted_ids) - completed_with_pred

    # 4. Reports (bounded by created_at)
    r_stmt = select(AssessmentReport)
    if start is not None and end is not None:
        r_stmt = r_stmt.where(
            AssessmentReport.created_at >= start,
            AssessmentReport.created_at <= end,
        )
    reports = session.scalars(r_stmt).all()
    distinct_reported = len({r.assessment_id for r in reports})

    # 5. Owner-scoped Worklist summary
    wl = get_worklist_summary(session, staff_user)

    return OperationalAnalyticsResponse(
        range_label=label,
        date_from=start,
        date_to=end,
        patients=PatientAnalyticsSummary(
            total=len(patients),
            active=active_patients,
            archived=archived_patients,
            by_sex=dict(sorted(sex_counts.items())),
            registrations_trend=_build_trend([p.created_at for p in patients]),
        ),
        observations=ObservationAnalyticsSummary(
            total=len(observations),
            recorded_count=recorded_obs,
            missing_count=missing_obs,
            patients_with_observations=distinct_obs_patients,
            trend=_build_trend([o.observed_at for o in observations]),
        ),
        assessments=AssessmentAnalyticsSummary(
            total=len(assessments),
            draft=assess_status.get("DRAFT", 0),
            validated=assess_status.get("VALIDATED", 0),
            submitted_awaiting_model=assess_status.get("SUBMITTED_AWAITING_MODEL", 0),
            completed_with_prediction=completed_with_pred,
            saved_without_prediction=saved_without_pred,
            cancelled=assess_status.get("CANCELLED", 0),
            trend=_build_trend([a.created_at for a in assessments]),
        ),
        reports=ReportAnalyticsSummary(
            total_report_versions=len(reports),
            distinct_assessments_reported=distinct_reported,
            trend=_build_trend([r.created_at for r in reports]),
        ),
        worklist=WorklistAnalyticsSummary(
            capacity=wl.capacity.capacity,
            occupied=wl.capacity.occupied,
            remaining=wl.capacity.remaining,
            utilization_percent=wl.capacity.utilization_percent,
            status_counts=wl.status_counts,
        ),
        notice=(
            "Operational analytics are derived from synthetic application records only. "
            "Model performance and CKD risk analytics are unavailable because no approved model is active."
        ),
    )
