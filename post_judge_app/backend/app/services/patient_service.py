from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Patient,
    PatientSequence,
    User,
    WorklistItem,
)
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.patient_repository import PatientRepository
from app.schemas.clinical import (
    PatientCreateRequest,
    PatientListResponse,
    PatientRecordResponse,
    PatientSummaryResponse,
    PatientUpdateRequest,
)
from app.schemas.persistence import AuditEventCreate, PatientCreate


def list_patients(
    session: Session,
    *,
    search: Optional[str] = None,
    status: str = "active",
    limit: int = 20,
    offset: int = 0,
) -> PatientListResponse:
    stmt = select(Patient)
    count_stmt = select(func.count()).select_from(Patient)

    filters = []
    if status == "active":
        filters.append(Patient.is_active.is_(True))
    elif status == "archived":
        filters.append(Patient.is_active.is_(False))

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Patient.patient_code).like(term),
                func.lower(Patient.display_name).like(term),
            )
        )

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(Patient.patient_code.asc()).limit(limit).offset(offset)
    ).all()

    return PatientListResponse(
        items=[PatientRecordResponse.model_validate(p) for p in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def _allocate_patient_code(session: Session, repo: PatientRepository) -> str:
    """Allocate a concurrency-safe unique synthetic patient code (e.g. SYN-000021)."""
    seq = session.get(PatientSequence, "synthetic_patient")
    if seq is None:
        session.add(PatientSequence(name="synthetic_patient", next_number=21))
        try:
            session.flush()
        except Exception:
            session.rollback()

    # Acquire SQLite write lock before incrementing sequence
    session.execute(
        update(PatientSequence)
        .where(PatientSequence.name == "synthetic_patient")
        .values(next_number=PatientSequence.next_number + 1)
    )
    seq = session.get(PatientSequence, "synthetic_patient")
    assert seq is not None
    candidate_num = seq.next_number - 1
    while True:
        candidate = f"SYN-{candidate_num:06d}"
        if repo.get_by_code(candidate) is None:
            if candidate_num >= seq.next_number:
                seq.next_number = candidate_num + 1
            return candidate
        candidate_num += 1


def create_patient(
    session: Session,
    payload: PatientCreateRequest,
    *,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    repo = PatientRepository(session)
    if payload.patient_code is not None:
        if repo.get_by_code(payload.patient_code) is not None:
            raise ApiError(
                status_code=409,
                code="DUPLICATE_PATIENT_CODE",
                message=f"Patient code '{payload.patient_code}' already exists.",
            )
        assigned_code = payload.patient_code
    else:
        assigned_code = _allocate_patient_code(session, repo)

    patient = repo.create(
        PatientCreate(
            patient_code=assigned_code,
            display_name=payload.display_name,
            synthetic_age_years=payload.synthetic_age_years,
            synthetic_sex=payload.synthetic_sex,
            is_synthetic=True,
            is_active=True,
            created_by_user_id=staff_user.id,
        )
    )
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="PATIENT_CREATED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Registered synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(patient)
    return PatientRecordResponse.model_validate(patient)


def get_patient_or_404(session: Session, patient_id: str) -> Patient:
    patient = PatientRepository(session).get_by_id(patient_id)
    if patient is None:
        raise ApiError(
            status_code=404,
            code="PATIENT_NOT_FOUND",
            message="Synthetic patient record not found.",
        )
    return patient


def update_patient(
    session: Session,
    *,
    patient_id: str,
    payload: PatientUpdateRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Archived patients must be restored before editing demographics.",
        )

    if payload.display_name is not None:
        patient.display_name = payload.display_name
    if payload.synthetic_age_years is not None:
        patient.synthetic_age_years = payload.synthetic_age_years
    if payload.synthetic_sex is not None:
        patient.synthetic_sex = payload.synthetic_sex

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="PATIENT_UPDATED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Updated demographics for synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(patient)
    return PatientRecordResponse.model_validate(patient)


def get_patient_summary(session: Session, patient_id: str) -> PatientSummaryResponse:
    patient = get_patient_or_404(session, patient_id)
    obs_count = int(
        session.scalar(
            select(func.count())
            .select_from(ClinicalObservation)
            .where(ClinicalObservation.patient_id == patient.id)
        )
        or 0
    )
    latest_observed_at = session.scalar(
        select(func.max(ClinicalObservation.observed_at)).where(
            ClinicalObservation.patient_id == patient.id
        )
    )
    assess_count = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(Assessment.patient_id == patient.id)
        )
        or 0
    )
    draft_count = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(
                Assessment.patient_id == patient.id,
                Assessment.assessment_status.in_(("DRAFT", "VALIDATED")),
            )
        )
        or 0
    )
    submitted_count = int(
        session.scalar(
            select(func.count())
            .select_from(Assessment)
            .where(
                Assessment.patient_id == patient.id,
                Assessment.assessment_status == "SUBMITTED_AWAITING_MODEL",
            )
        )
        or 0
    )

    return PatientSummaryResponse(
        patient=PatientRecordResponse.model_validate(patient),
        observation_count=obs_count,
        latest_observed_at=latest_observed_at,
        assessment_count=assess_count,
        draft_assessment_count=draft_count,
        submitted_assessment_count=submitted_count,
    )


def archive_patient(
    session: Session,
    *,
    patient_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ALREADY_ARCHIVED",
            message="Patient is already archived.",
        )

    now = datetime.now(timezone.utc)
    patient.is_active = False
    patient.archived_at = now
    patient.archived_by_user_id = staff_user.id

    # Deactivate active worklist memberships while preserving historical rows.
    session.execute(
        update(WorklistItem)
        .where(WorklistItem.patient_id == patient.id, WorklistItem.is_active.is_(True))
        .values(is_active=False, updated_at=now)
    )

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="PATIENT_ARCHIVED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Archived synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(patient)
    return PatientRecordResponse.model_validate(patient)


def restore_patient(
    session: Session,
    *,
    patient_id: str,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    if patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ALREADY_ACTIVE",
            message="Patient is already active.",
        )

    patient.is_active = True
    patient.archived_at = None
    patient.archived_by_user_id = None

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="PATIENT_RESTORED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Restored synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(patient)
    return PatientRecordResponse.model_validate(patient)
