from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Patient,
    ResearchPrediction,
)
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
    completed_assessments = int(
        session.scalar(
            select(func.count(func.distinct(ResearchPrediction.assessment_id)))
            .select_from(ResearchPrediction)
        )
        or 0
    )
    saved_without_prediction = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(
                Assessment.assessment_status == "SUBMITTED_AWAITING_MODEL",
                Assessment.id.notin_(select(ResearchPrediction.assessment_id)),
            )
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

    assessment_ids = [a.id for a in recent_assessments]
    patient_ids = list({a.patient_id for a in recent_assessments})
    patients_by_id: dict[str, Patient] = {}
    if patient_ids:
        for pat in session.scalars(select(Patient).where(Patient.id.in_(patient_ids))).all():
            patients_by_id[pat.id] = pat

    preds_by_assessment: dict[str, ResearchPrediction] = {}
    if assessment_ids:
        for rp in session.scalars(
            select(ResearchPrediction)
            .where(ResearchPrediction.assessment_id.in_(assessment_ids))
            .order_by(ResearchPrediction.executed_at.desc())
        ).all():
            if rp.assessment_id not in preds_by_assessment:
                preds_by_assessment[rp.assessment_id] = rp

    recent_assessment_summaries: list[DashboardAssessmentSummary] = []
    for a in recent_assessments:
        pat = patients_by_id.get(a.patient_id)
        rp = preds_by_assessment.get(a.id)
        recent_assessment_summaries.append(
            DashboardAssessmentSummary(
                id=a.id,
                patient_id=a.patient_id,
                patient_code=pat.patient_code if pat else None,
                patient_name=pat.display_name if pat else None,
                assessment_status=a.assessment_status,
                prediction_status=a.prediction_status,
                has_research_prediction=rp is not None,
                research_prediction_score_percent=(
                    rp.prediction_score_percent if rp is not None else None
                ),
                research_risk_category=(rp.risk_category if rp is not None else None),
                research_executed_at=(rp.executed_at if rp is not None else None),
                assessment_cutoff_at=a.assessment_cutoff_at,
                updated_at=a.updated_at,
            )
        )

    return ClinicalDashboardResponse(
        total_patients=total_patients,
        active_patients=active_patients,
        archived_patients=archived_patients,
        total_observations=total_observations,
        total_assessments=total_assessments,
        draft_assessments=draft_assessments,
        submitted_assessments=submitted_assessments,
        completed_assessments=completed_assessments,
        saved_without_prediction=saved_without_prediction,
        recent_patients=[
            DashboardPatientSummary.model_validate(p) for p in recent_patients
        ],
        recent_observations=[
            DashboardObservationSummary.model_validate(o) for o in recent_observations
        ],
        recent_assessments=recent_assessment_summaries,
        model_available=False,
        prediction_enabled=False,
        synthetic_only=True,
    )
