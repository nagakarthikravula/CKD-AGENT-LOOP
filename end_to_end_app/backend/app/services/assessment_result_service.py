import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.entities import Patient, User
from app.schemas.reports import (
    AssessmentResultResponse,
    CurrentPatientSummary,
    SnapshotObservationItem,
    SnapshotPatientInfo,
)
from app.services.assessment_service import (
    PREDICTION_NOTICE,
    get_assessment_or_404,
)
from app.services.patient_service import get_patient_or_404


def _parse_snapshot(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def get_assessment_results(
    session: Session,
    assessment_id: str,
) -> AssessmentResultResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    patient: Patient = get_patient_or_404(session, assessment.patient_id)

    staff_user_id = assessment.submitted_by_user_id or assessment.created_by_user_id
    staff_user = session.get(User, staff_user_id) if staff_user_id else None

    snapshot = _parse_snapshot(assessment.input_snapshot_json)
    snapshot_patient: Optional[SnapshotPatientInfo] = None
    snapshot_observations: list[SnapshotObservationItem] = []

    if snapshot is not None:
        raw_p = snapshot.get("patient")
        if isinstance(raw_p, dict) and raw_p.get("id") and raw_p.get("patient_code"):
            snapshot_patient = SnapshotPatientInfo(
                id=str(raw_p["id"]),
                patient_code=str(raw_p["patient_code"]),
                synthetic_age_years=raw_p.get("synthetic_age_years"),
                synthetic_sex=raw_p.get("synthetic_sex"),
                is_synthetic=bool(raw_p.get("is_synthetic", True)),
            )
        raw_obs = snapshot.get("observations")
        if isinstance(raw_obs, list):
            for item in raw_obs:
                if isinstance(item, dict) and item.get("id") and item.get("observation_type"):
                    snapshot_observations.append(
                        SnapshotObservationItem(
                            id=str(item["id"]),
                            observation_type=str(item["observation_type"]),
                            observed_at=item["observed_at"],
                            numeric_value=item.get("numeric_value"),
                            is_missing=bool(item.get("is_missing", False)),
                            unit=item.get("unit"),
                        )
                    )

    snapshot_available = snapshot is not None and snapshot_patient is not None
    report_eligible = (
        assessment.assessment_status == "SUBMITTED_AWAITING_MODEL"
        and snapshot_available
    )

    return AssessmentResultResponse(
        assessment_id=assessment.id,
        patient_id=assessment.patient_id,
        assessment_status=assessment.assessment_status,
        prediction_status=assessment.prediction_status,
        input_schema_version=assessment.input_schema_version,
        synthetic_provenance=assessment.synthetic_provenance,
        assessment_cutoff_at=assessment.assessment_cutoff_at,
        created_at=assessment.created_at,
        submitted_at=assessment.submitted_at,
        cancelled_at=assessment.cancelled_at,
        responsible_staff_name=staff_user.display_name if staff_user else None,
        clinical_notes=(
            snapshot.get("clinical_notes")
            if snapshot is not None
            else assessment.clinical_notes
        ),
        snapshot_available=snapshot_available,
        snapshot_patient=snapshot_patient,
        snapshot_observations=snapshot_observations,
        current_patient=CurrentPatientSummary(
            id=patient.id,
            patient_code=patient.patient_code,
            display_name=patient.display_name,
            synthetic_age_years=patient.synthetic_age_years,
            synthetic_sex=patient.synthetic_sex,
            is_active=patient.is_active,
        ),
        report_eligible=report_eligible,
        model_available=False,
        prediction_executed=False,
        explanation_available=False,
        status_notice=PREDICTION_NOTICE,
    )
