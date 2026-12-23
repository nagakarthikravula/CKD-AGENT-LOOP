from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.clinical_catalog import REGISTRATION_REQUIRED_PARAMETERS
from app.core.exceptions import ApiError
from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Patient,
    PatientSequence,
    SystemSetting,
    User,
    WorklistItem,
)
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.patient_repository import PatientRepository
from app.schemas.clinical import (
    PatientCompleteRegistrationRequest,
    PatientCreateRequest,
    PatientListResponse,
    PatientRecordResponse,
    PatientStatusActionRequest,
    PatientSummaryResponse,
    PatientUpdateRequest,
)
from app.schemas.persistence import AuditEventCreate, PatientCreate


INACTIVITY_SETTING_KEY = "patient_inactivity_review_days"
DEFAULT_INACTIVITY_REVIEW_DAYS = 90


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def get_inactivity_review_days(session: Session) -> int:
    setting = session.get(SystemSetting, INACTIVITY_SETTING_KEY)
    if setting is not None:
        try:
            val = int(setting.value)
            if val in (30, 60, 90, 180):
                return val
        except ValueError:
            pass
    return DEFAULT_INACTIVITY_REVIEW_DAYS


def touch_patient_meaningful_activity(patient: Patient, activity_at: datetime) -> None:
    """Advance last_meaningful_activity_at only if activity_at is newer than recorded activity."""
    candidate = _ensure_utc(activity_at)
    assert candidate is not None
    existing = _ensure_utc(patient.last_meaningful_activity_at)
    if existing is None or candidate > existing:
        patient.last_meaningful_activity_at = candidate


def _compute_missing_registration_fields(session: Session, patient: Patient) -> list[str]:
    if patient.registration_status == "COMPLETE":
        return []
    present = set(
        session.scalars(
            select(ClinicalObservation.observation_type)
            .where(
                ClinicalObservation.patient_id == patient.id,
                ClinicalObservation.is_missing.is_(False),
                ClinicalObservation.numeric_value.is_not(None),
                ClinicalObservation.observation_type.in_(REGISTRATION_REQUIRED_PARAMETERS),
            )
            .distinct()
        ).all()
    )
    missing = [p for p in REGISTRATION_REQUIRED_PARAMETERS if p not in present]
    if not patient.display_name or not patient.display_name.strip():
        missing.append("display_name")
    if patient.synthetic_age_years is None:
        missing.append("synthetic_age_years")
    if not patient.synthetic_sex:
        missing.append("synthetic_sex")
    return missing


def to_patient_response(
    session: Session,
    patient: Patient,
    *,
    review_days: Optional[int] = None,
) -> PatientRecordResponse:
    effective_days = review_days if review_days is not None else get_inactivity_review_days(session)
    now = datetime.now(timezone.utc)
    activity_ref = _ensure_utc(patient.last_meaningful_activity_at) or _ensure_utc(patient.created_at)
    days_since: Optional[int] = None
    review_required = False
    if activity_ref is not None:
        days_since = max(0, (now - activity_ref).days)
        if patient.operational_status == "ACTIVE" and days_since > effective_days:
            reviewed_at = _ensure_utc(patient.inactivity_reviewed_at)
            if reviewed_at is None or reviewed_at < activity_ref:
                review_required = True

    missing_fields = _compute_missing_registration_fields(session, patient)
    return PatientRecordResponse(
        id=patient.id,
        patient_code=patient.patient_code,
        display_name=patient.display_name,
        synthetic_age_years=patient.synthetic_age_years,
        synthetic_sex=patient.synthetic_sex,
        is_synthetic=patient.is_synthetic,
        is_active=patient.is_active,
        registration_status=patient.registration_status,
        diabetes_history=patient.diabetes_history,
        hypertension_history=patient.hypertension_history,
        operational_status=patient.operational_status,
        status_source=patient.status_source,
        status_reason=patient.status_reason,
        status_changed_at=patient.status_changed_at,
        last_meaningful_activity_at=activity_ref,
        inactivity_reviewed_at=patient.inactivity_reviewed_at,
        days_since_last_activity=days_since,
        inactivity_review_required=review_required,
        inactivity_review_days=effective_days,
        missing_registration_fields=missing_fields,
        archived_at=patient.archived_at,
        created_at=patient.created_at,
        updated_at=patient.updated_at,
    )


def list_patients(
    session: Session,
    *,
    search: Optional[str] = None,
    status: str = "active",
    limit: int = 20,
    offset: int = 0,
) -> PatientListResponse:
    review_days = get_inactivity_review_days(session)
    stmt = select(Patient)

    filters = []
    if status == "active":
        filters.append(Patient.operational_status == "ACTIVE")
    elif status == "inactive":
        filters.append(Patient.operational_status == "INACTIVE")
    elif status == "archived":
        filters.append(Patient.operational_status == "ARCHIVED")
    elif status == "incomplete":
        filters.append(Patient.registration_status == "INCOMPLETE")
        filters.append(Patient.operational_status != "ARCHIVED")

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

    if status == "review_required":
        all_rows = list(
            session.scalars(
                stmt.where(Patient.operational_status == "ACTIVE").order_by(Patient.patient_code.asc())
            ).all()
        )
        responses = [to_patient_response(session, p, review_days=review_days) for p in all_rows]
        flagged = [r for r in responses if r.inactivity_review_required]
        total = len(flagged)
        return PatientListResponse(
            items=flagged[offset : offset + limit],
            total=total,
            limit=limit,
            offset=offset,
        )

    count_stmt = select(func.count()).select_from(Patient)
    if filters:
        count_stmt = count_stmt.where(*filters)
    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(Patient.patient_code.asc()).limit(limit).offset(offset)
    ).all()

    return PatientListResponse(
        items=[to_patient_response(session, p, review_days=review_days) for p in rows],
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

    now = datetime.now(timezone.utc)
    reg_status = payload.registration_mode or "COMPLETE"
    activity_at = now
    if payload.observed_at is not None and payload.observed_at <= now:
        activity_at = payload.observed_at

    patient = repo.create(
        PatientCreate(
            patient_code=assigned_code,
            display_name=payload.display_name,
            synthetic_age_years=payload.synthetic_age_years,
            synthetic_sex=payload.synthetic_sex,
            is_synthetic=True,
            is_active=True,
            registration_status=reg_status,
            diabetes_history=payload.diabetes_history,
            hypertension_history=payload.hypertension_history,
            operational_status="ACTIVE",
            status_source="SYSTEM",
            last_meaningful_activity_at=activity_at,
            created_by_user_id=staff_user.id,
        )
    )
    if payload.observations and payload.observed_at is not None:
        for entry in payload.observations:
            session.add(
                ClinicalObservation(
                    patient_id=patient.id,
                    observation_type=entry.observation_type,
                    observed_at=payload.observed_at,
                    numeric_value=entry.canonical_value,
                    is_missing=entry.is_missing,
                    unit=entry.canonical_unit,
                    original_value=entry.original_value,
                    original_unit=entry.original_unit,
                    conversion_rule_version=entry.conversion_rule_version,
                    source="clinical_staff_registration",
                    is_synthetic=True,
                    recorded_by_user_id=staff_user.id,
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
            summary=f"Registered synthetic patient {patient.patient_code} ({reg_status}).",
        )
    )
    session.commit()
    session.refresh(patient)
    return to_patient_response(session, patient)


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
    return to_patient_response(session, patient)


def complete_patient_registration(
    session: Session,
    *,
    patient_id: str,
    payload: PatientCompleteRegistrationRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    if patient.operational_status == "ARCHIVED" or not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Archived patients must be restored before completing registration.",
        )

    if payload.display_name is not None:
        patient.display_name = payload.display_name
    if payload.synthetic_age_years is not None:
        patient.synthetic_age_years = payload.synthetic_age_years
    if payload.synthetic_sex is not None:
        patient.synthetic_sex = payload.synthetic_sex
    if payload.diabetes_history is not None:
        patient.diabetes_history = payload.diabetes_history
    if payload.hypertension_history is not None:
        patient.hypertension_history = payload.hypertension_history

    if payload.observations:
        if payload.observed_at is None:
            raise ApiError(
                status_code=422,
                code="OBSERVED_AT_REQUIRED",
                message="Observation date and time is required when recording measurements.",
            )
        seen: set[str] = set()
        for entry in payload.observations:
            if entry.observation_type in seen:
                raise ApiError(
                    status_code=422,
                    code="DUPLICATE_OBSERVATION_TYPE",
                    message=f"Duplicate observation type '{entry.observation_type}' in submission.",
                )
            seen.add(entry.observation_type)
            session.add(
                ClinicalObservation(
                    patient_id=patient.id,
                    observation_type=entry.observation_type,
                    observed_at=payload.observed_at,
                    numeric_value=entry.canonical_value,
                    is_missing=entry.is_missing,
                    unit=entry.canonical_unit,
                    original_value=entry.original_value,
                    original_unit=entry.original_unit,
                    conversion_rule_version=entry.conversion_rule_version,
                    source="clinical_staff_registration_resume",
                    is_synthetic=True,
                    recorded_by_user_id=staff_user.id,
                )
            )
        touch_patient_meaningful_activity(patient, payload.observed_at)
        session.flush()

    patient.registration_status = "INCOMPLETE"
    missing_fields = _compute_missing_registration_fields(session, patient)
    if missing_fields:
        raise ApiError(
            status_code=422,
            code="REGISTRATION_INCOMPLETE",
            message=f"Missing required baseline clinical information: {', '.join(missing_fields)}.",
        )

    patient.registration_status = "COMPLETE"
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="PATIENT_REGISTRATION_COMPLETED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Completed registration for synthetic patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(patient)
    return to_patient_response(session, patient)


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
        patient=to_patient_response(session, patient),
        observation_count=obs_count,
        latest_observed_at=latest_observed_at,
        assessment_count=assess_count,
        draft_assessment_count=draft_count,
        submitted_assessment_count=submitted_count,
    )


def change_patient_status(
    session: Session,
    *,
    patient_id: str,
    payload: PatientStatusActionRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> PatientRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    now = datetime.now(timezone.utc)
    prev_status = patient.operational_status

    if payload.action == "archive":
        if patient.operational_status == "ARCHIVED" or not patient.is_active:
            raise ApiError(status_code=409, code="PATIENT_ALREADY_ARCHIVED", message="Patient is already archived.")
        patient.is_active = False
        patient.operational_status = "ARCHIVED"
        patient.status_source = "MANUAL"
        patient.status_reason = payload.reason
        patient.status_changed_by_user_id = staff_user.id
        patient.status_changed_at = now
        patient.archived_at = now
        patient.archived_by_user_id = staff_user.id
        session.execute(
            update(WorklistItem)
            .where(WorklistItem.patient_id == patient.id, WorklistItem.is_active.is_(True))
            .values(is_active=False, updated_at=now)
        )
        event_type = "PATIENT_ARCHIVED"
    elif payload.action == "restore":
        if patient.operational_status != "ARCHIVED" and patient.is_active:
            raise ApiError(status_code=409, code="PATIENT_NOT_ARCHIVED", message="Only archived patients can be restored.")
        patient.is_active = True
        patient.operational_status = "ACTIVE"
        patient.status_source = "MANUAL"
        patient.status_reason = payload.reason
        patient.status_changed_by_user_id = staff_user.id
        patient.status_changed_at = now
        patient.archived_at = None
        patient.archived_by_user_id = None
        event_type = "PATIENT_RESTORED"
    elif payload.action == "mark_inactive":
        if patient.operational_status == "ARCHIVED" or not patient.is_active:
            raise ApiError(status_code=409, code="PATIENT_ARCHIVED", message="Restore archived patient before changing monitoring status.")
        if patient.operational_status == "INACTIVE":
            raise ApiError(status_code=409, code="PATIENT_ALREADY_INACTIVE", message="Patient is already marked inactive.")
        patient.operational_status = "INACTIVE"
        patient.status_source = "MANUAL"
        patient.status_reason = payload.reason
        patient.status_changed_by_user_id = staff_user.id
        patient.status_changed_at = now
        event_type = "PATIENT_MARKED_INACTIVE"
    elif payload.action == "reactivate":
        if patient.operational_status == "ARCHIVED" or not patient.is_active:
            raise ApiError(status_code=409, code="PATIENT_ARCHIVED", message="Use restore to bring back an archived patient.")
        if patient.operational_status == "ACTIVE":
            raise ApiError(status_code=409, code="PATIENT_ALREADY_ACTIVE", message="Patient is already active.")
        patient.operational_status = "ACTIVE"
        patient.status_source = "MANUAL"
        patient.status_reason = payload.reason
        patient.status_changed_by_user_id = staff_user.id
        patient.status_changed_at = now
        patient.inactivity_reviewed_at = now
        patient.inactivity_reviewed_by_user_id = staff_user.id
        event_type = "PATIENT_REACTIVATED"
    else:  # confirm_monitoring
        if patient.operational_status != "ACTIVE" or not patient.is_active:
            raise ApiError(status_code=409, code="PATIENT_NOT_ACTIVE", message="Only active patients can confirm continued monitoring.")
        patient.inactivity_reviewed_at = now
        patient.inactivity_reviewed_by_user_id = staff_user.id
        patient.status_reason = payload.reason or patient.status_reason
        event_type = "PATIENT_MONITORING_CONFIRMED"

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type=event_type,
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Patient {patient.patient_code} status {prev_status} -> {patient.operational_status} ({payload.action}).",
        )
    )
    session.commit()
    session.refresh(patient)
    return to_patient_response(session, patient)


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
    patient.operational_status = "ARCHIVED"
    patient.status_source = "MANUAL"
    patient.status_changed_by_user_id = staff_user.id
    patient.status_changed_at = now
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
    return to_patient_response(session, patient)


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

    now = datetime.now(timezone.utc)
    patient.is_active = True
    patient.operational_status = "ACTIVE"
    patient.status_source = "MANUAL"
    patient.status_changed_by_user_id = staff_user.id
    patient.status_changed_at = now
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
    return to_patient_response(session, patient)
