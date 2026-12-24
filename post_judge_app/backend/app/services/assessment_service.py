from datetime import datetime, timezone
import json
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Patient,
    ResearchPrediction,
    User,
)
from app.repositories.audit_repository import AuditEventRepository
from app.schemas.clinical import (
    AssessmentCreateRequest,
    AssessmentListResponse,
    AssessmentRecordResponse,
    AssessmentUpdateRequest,
)
from app.schemas.persistence import AuditEventCreate
from app.services.patient_service import get_patient_or_404, touch_patient_meaningful_activity


MUTABLE_STATUSES = ("DRAFT", "VALIDATED")
PREDICTION_NOTICE = (
    "Prediction not executed — no approved model is available. "
    "Synthetic development prototype — not for clinical use."
)


def _load_json_list(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    return list(json.loads(raw))


def _load_json_dict(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    return dict(json.loads(raw))


def _to_response(
    assessment: Assessment,
    research_pred: Optional[ResearchPrediction] = None,
    patient: Optional[Patient] = None,
) -> AssessmentRecordResponse:
    return AssessmentRecordResponse(
        id=assessment.id,
        patient_id=assessment.patient_id,
        patient_code=patient.patient_code if patient else None,
        patient_name=patient.display_name if patient else None,
        created_by_user_id=assessment.created_by_user_id,
        assessment_cutoff_at=assessment.assessment_cutoff_at,
        assessment_status=assessment.assessment_status,  # type: ignore[arg-type]
        prediction_status=assessment.prediction_status,  # type: ignore[arg-type]
        input_schema_version=assessment.input_schema_version,
        synthetic_provenance=assessment.synthetic_provenance,
        clinical_notes=assessment.clinical_notes,
        selected_observation_ids=_load_json_list(assessment.selected_observation_ids_json),
        input_snapshot=_load_json_dict(assessment.input_snapshot_json),
        submitted_at=assessment.submitted_at,
        submitted_by_user_id=assessment.submitted_by_user_id,
        cancelled_at=assessment.cancelled_at,
        archived_at=assessment.archived_at,
        is_synthetic=assessment.is_synthetic,
        created_at=assessment.created_at,
        updated_at=assessment.updated_at,
        prediction_executed=False,
        model_available=False,
        status_notice=PREDICTION_NOTICE,
        has_research_prediction=research_pred is not None,
        research_gradient_boosting_probability=(
            research_pred.gradient_boosting_probability if research_pred else None
        ),
        research_logistic_regression_probability=(
            research_pred.logistic_regression_probability if research_pred else None
        ),
        research_prediction_score_percent=(
            research_pred.prediction_score_percent if research_pred else None
        ),
        research_risk_category=(research_pred.risk_category if research_pred else None),
        research_risk_band_version=(
            research_pred.risk_band_version if research_pred else None
        ),
        research_executed_at=research_pred.executed_at if research_pred else None,
    )


def _validate_selected_observations(
    session: Session,
    *,
    patient_id: str,
    observation_ids: list[str],
) -> list[ClinicalObservation]:
    if not observation_ids:
        return []
    deduped = list(dict.fromkeys(observation_ids))
    rows = session.scalars(
        select(ClinicalObservation).where(ClinicalObservation.id.in_(deduped))
    ).all()
    by_id = {row.id: row for row in rows}

    ordered: list[ClinicalObservation] = []
    for obs_id in deduped:
        obs = by_id.get(obs_id)
        if obs is None:
            raise ApiError(
                status_code=422,
                code="OBSERVATION_NOT_FOUND",
                message=f"Selected observation '{obs_id}' does not exist.",
            )
        if obs.patient_id != patient_id:
            raise ApiError(
                status_code=422,
                code="CROSS_PATIENT_OBSERVATION",
                message="Selected observations must belong to the target patient.",
            )
        ordered.append(obs)
    return ordered


def _build_snapshot(
    patient: Patient,
    assessment: Assessment,
    observations: list[ClinicalObservation],
) -> dict[str, Any]:
    return {
        "snapshot_type": "application_assessment_snapshot",
        "authoritative_ml_feature_vector": False,
        "input_schema_version": assessment.input_schema_version,
        "assessment_cutoff_at": assessment.assessment_cutoff_at.isoformat(),
        "patient": {
            "id": patient.id,
            "patient_code": patient.patient_code,
            "display_name": patient.display_name,
            "synthetic_age_years": patient.synthetic_age_years,
            "synthetic_sex": patient.synthetic_sex,
            "is_synthetic": patient.is_synthetic,
        },
        "observations": [
            {
                "id": obs.id,
                "observation_type": obs.observation_type,
                "observed_at": (
                    obs.observed_at.replace(tzinfo=timezone.utc).isoformat()
                    if obs.observed_at.tzinfo is None
                    else obs.observed_at.astimezone(timezone.utc).isoformat()
                ),
                "numeric_value": None if obs.is_missing else obs.numeric_value,
                "is_missing": obs.is_missing,
                "unit": obs.unit,
                "original_value": obs.original_value,
                "original_unit": obs.original_unit,
                "conversion_rule_version": obs.conversion_rule_version,
            }
            for obs in observations
        ],
        "clinical_notes": assessment.clinical_notes,
    }


def create_assessment_draft(
    session: Session,
    payload: AssessmentCreateRequest,
    *,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    patient = get_patient_or_404(session, payload.patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Cannot create an assessment for an archived patient.",
        )

    observations = _validate_selected_observations(
        session,
        patient_id=patient.id,
        observation_ids=payload.selected_observation_ids,
    )

    if payload.expected_source_digest:
        from app.services.record_quality_service import prepare_patient_assessment

        prep = prepare_patient_assessment(
            session,
            patient_id=patient.id,
            cutoff_at=payload.assessment_cutoff_at,
        )
        if prep.source_digest != payload.expected_source_digest:
            raise ApiError(
                status_code=409,
                code="ASSESSMENT_SOURCE_STALE",
                message="Patient clinical records changed since assessment preparation. Refresh patient records before proceeding.",
            )

    assessment = Assessment(
        patient_id=patient.id,
        created_by_user_id=staff_user.id,
        assessment_cutoff_at=payload.assessment_cutoff_at,
        assessment_status="DRAFT",
        prediction_status="UNAVAILABLE",
        input_schema_version="provisional-v0",
        synthetic_provenance="synthetic_clinical_workflow",
        clinical_notes=payload.clinical_notes.strip() if payload.clinical_notes else None,
        selected_observation_ids_json=json.dumps([o.id for o in observations]),
        is_synthetic=True,
    )
    session.add(assessment)
    session.flush()

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_CREATED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Created draft assessment for synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def list_assessments(
    session: Session,
    *,
    patient_id: Optional[str] = None,
    status: Optional[str] = None,
    archived: str = "exclude",
    limit: int = 20,
    offset: int = 0,
) -> AssessmentListResponse:
    stmt = select(Assessment)
    count_stmt = select(func.count()).select_from(Assessment)

    filters = []
    if patient_id:
        filters.append(Assessment.patient_id == patient_id)
    if status:
        filters.append(Assessment.assessment_status == status)
    if archived == "exclude":
        filters.append(Assessment.archived_at.is_(None))
    elif archived == "only":
        filters.append(Assessment.archived_at.is_not(None))

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(Assessment.updated_at.desc()).limit(limit).offset(offset)
    ).all()

    rp_by_aid: dict[str, ResearchPrediction] = {}
    patients_by_id: dict[str, Patient] = {}
    if rows:
        aids = [a.id for a in rows]
        pids = list({a.patient_id for a in rows})
        rp_rows = session.scalars(
            select(ResearchPrediction)
            .where(ResearchPrediction.assessment_id.in_(aids))
            .order_by(ResearchPrediction.executed_at.asc())
        ).all()
        for rp in rp_rows:
            rp_by_aid[rp.assessment_id] = rp
        for pat in session.scalars(select(Patient).where(Patient.id.in_(pids))).all():
            patients_by_id[pat.id] = pat

    return AssessmentListResponse(
        items=[
            _to_response(a, rp_by_aid.get(a.id), patients_by_id.get(a.patient_id))
            for a in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_assessment_or_404(session: Session, assessment_id: str) -> Assessment:
    assessment = session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError(
            status_code=404,
            code="ASSESSMENT_NOT_FOUND",
            message="Assessment record not found.",
        )
    return assessment


def get_assessment(session: Session, assessment_id: str) -> AssessmentRecordResponse:
    return _to_response(get_assessment_or_404(session, assessment_id))


def update_assessment_draft(
    session: Session,
    *,
    assessment_id: str,
    payload: AssessmentUpdateRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.assessment_status not in MUTABLE_STATUSES:
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_IMMUTABLE",
            message="Finalized or cancelled assessments cannot be modified.",
        )

    if payload.expected_source_digest:
        from app.services.record_quality_service import prepare_patient_assessment

        effective_cutoff = payload.assessment_cutoff_at or assessment.assessment_cutoff_at
        prep = prepare_patient_assessment(
            session,
            patient_id=assessment.patient_id,
            cutoff_at=effective_cutoff,
        )
        if prep.source_digest != payload.expected_source_digest:
            raise ApiError(
                status_code=409,
                code="ASSESSMENT_SOURCE_STALE",
                message="Patient clinical records changed since assessment preparation. Refresh patient records before proceeding.",
            )

    if payload.assessment_cutoff_at is not None:
        assessment.assessment_cutoff_at = payload.assessment_cutoff_at
    if payload.clinical_notes is not None:
        assessment.clinical_notes = payload.clinical_notes.strip() or None
    if payload.selected_observation_ids is not None:
        observations = _validate_selected_observations(
            session,
            patient_id=assessment.patient_id,
            observation_ids=payload.selected_observation_ids,
        )
        assessment.selected_observation_ids_json = json.dumps(
            [o.id for o in observations]
        )

    # Editing a validated draft returns it to DRAFT until re-validated.
    assessment.assessment_status = "DRAFT"
    assessment.input_snapshot_json = None

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_UPDATED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Updated draft assessment.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def validate_assessment(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.assessment_status not in MUTABLE_STATUSES:
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only draft or validated assessments can be validated.",
        )

    patient = get_patient_or_404(session, assessment.patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Cannot validate an assessment for an archived patient.",
        )

    if patient.synthetic_age_years is None or patient.synthetic_sex is None:
        raise ApiError(
            status_code=422,
            code="INCOMPLETE_PATIENT_DEMOGRAPHICS",
            message="Patient age and sex are required before assessment validation.",
        )

    obs_ids = _load_json_list(assessment.selected_observation_ids_json)
    if not obs_ids:
        raise ApiError(
            status_code=422,
            code="MISSING_OBSERVATIONS",
            message="Select at least one clinical observation before validating.",
        )

    observations = _validate_selected_observations(
        session,
        patient_id=patient.id,
        observation_ids=obs_ids,
    )
    snapshot = _build_snapshot(patient, assessment, observations)

    assessment.assessment_status = "VALIDATED"
    assessment.input_snapshot_json = json.dumps(snapshot)

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_VALIDATED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Validated assessment snapshot for patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def submit_assessment(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.assessment_status == "SUBMITTED_AWAITING_MODEL":
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_ALREADY_SUBMITTED",
            message="Assessment has already been submitted.",
        )
    if assessment.assessment_status == "CANCELLED":
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Cancelled assessments cannot be submitted.",
        )

    patient = get_patient_or_404(session, assessment.patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Cannot submit an assessment for an archived patient.",
        )

    if assessment.assessment_status == "DRAFT":
        validate_assessment(
            session,
            assessment_id=assessment.id,
            staff_user=staff_user,
            request_id=request_id,
        )
        session.refresh(assessment)

    now = datetime.now(timezone.utc)
    update_result = session.execute(
        update(Assessment)
        .where(
            Assessment.id == assessment.id,
            Assessment.assessment_status == "VALIDATED",
        )
        .values(
            assessment_status="SUBMITTED_AWAITING_MODEL",
            prediction_status="NOT_EXECUTED",
            submitted_at=now,
            submitted_by_user_id=staff_user.id,
            updated_at=now,
        )
    )
    if update_result.rowcount != 1:
        session.rollback()
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_ALREADY_SUBMITTED",
            message="Assessment has already been submitted.",
        )

    touch_patient_meaningful_activity(patient, now)
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_SUBMITTED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Submitted assessment record (prediction not executed; model unavailable).",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def cancel_assessment(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.assessment_status not in MUTABLE_STATUSES:
        raise ApiError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message="Only draft or validated assessments can be cancelled.",
        )

    assessment.assessment_status = "CANCELLED"
    assessment.cancelled_at = datetime.now(timezone.utc)

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_CANCELLED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary="Cancelled draft assessment.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def archive_assessment(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.archived_at is not None:
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_ALREADY_ARCHIVED",
            message="Assessment is already archived.",
        )
    now = datetime.now(timezone.utc)
    assessment.archived_at = now
    assessment.archived_by_user_id = staff_user.id
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_ARCHIVED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Archived assessment {assessment.id} from active history listing.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)


def restore_assessment(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> AssessmentRecordResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    if assessment.archived_at is None:
        raise ApiError(
            status_code=409,
            code="ASSESSMENT_NOT_ARCHIVED",
            message="Assessment is not archived.",
        )
    assessment.archived_at = None
    assessment.archived_by_user_id = None
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="ASSESSMENT_RESTORED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Restored assessment {assessment.id} to active history listing.",
        )
    )
    session.commit()
    session.refresh(assessment)
    return _to_response(assessment)
