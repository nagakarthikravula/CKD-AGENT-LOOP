from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Assessment, ClinicalObservation, Patient
from app.schemas.clinical import (
    ClinicalDashboardResponse,
    DashboardAssessmentSummary,
    DashboardObservationSummary,
    DashboardPatientSummary,
)


def get_clinical_dashboard(session: Session) -> ClinicalDashboardResponse:
    total_patients = int(
        session.scalar(select(func.count()).select_from(Patient)) or 0
    )
    active_patients = int(
        session.scalar(
            select(func.count()).select_from(Patient).where(Patient.is_active.is_(True))
        )
        or 0
    )
    archived_patients = total_patients - active_patients

    total_observations = int(
        session.scalar(select(func.count()).select_from(ClinicalObservation)) or 0
    )
    total_assessments = int(
        session.scalar(select(func.count()).select_from(Assessment)) or 0
    )
    draft_assessments = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(Assessment.assessment_status.in_(("DRAFT", "VALIDATED")))
        )
        or 0
    )
    submitted_assessments = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(Assessment.assessment_status == "SUBMITTED_AWAITING_MODEL")
        )
        or 0
    )

    recent_patients = session.scalars(
        select(Patient).order_by(Patient.created_at.desc()).limit(5)
    ).all()
    recent_observations = session.scalars(
        select(ClinicalObservation)
        .order_by(ClinicalObservation.observed_at.desc(), ClinicalObservation.created_at.desc())
        .limit(5)
    ).all()
    recent_assessments = session.scalars(
        select(Assessment).order_by(Assessment.updated_at.desc()).limit(5)
    ).all()

    return ClinicalDashboardResponse(
        total_patients=total_patients,
        active_patients=active_patients,
        archived_patients=archived_patients,
        total_observations=total_observations,
        total_assessments=total_assessments,
        draft_assessments=draft_assessments,
        submitted_assessments=submitted_assessments,
        recent_patients=[
            DashboardPatientSummary.model_validate(p) for p in recent_patients
        ],
        recent_observations=[
            DashboardObservationSummary.model_validate(o) for o in recent_observations
        ],
        recent_assessments=[
            DashboardAssessmentSummary.model_validate(a) for a in recent_assessments
        ],
        model_available=False,
        prediction_enabled=False,
        synthetic_only=True,
    )
