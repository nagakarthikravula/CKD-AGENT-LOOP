from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clinical_catalog import CLINICAL_PARAMETERS
from app.core.exceptions import ApiError
from app.models.entities import ClinicalObservation, User
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.observation_repository import ObservationRepository
from app.schemas.clinical import (
    OBSERVATION_CATALOG,
    ObservationBulkCreateRequest,
    ObservationCatalogItem,
    ObservationCreateRequest,
    ObservationListResponse,
    ObservationRecordResponse,
    ObservationTrendSeries,
    PatientTrendsResponse,
    PreviousObservationItem,
    PreviousObservationsResponse,
    TrendPoint,
)
from app.schemas.persistence import AuditEventCreate
from app.services.patient_service import get_patient_or_404, touch_patient_meaningful_activity


def list_observation_catalog() -> list[ObservationCatalogItem]:
    return [
        ObservationCatalogItem(
            observation_type=spec.observation_type,
            label=spec.label,
            unit=spec.canonical_unit,
            description=spec.description,
            category=spec.category,
            data_type=spec.data_type,
            canonical_unit=spec.canonical_unit,
            supported_units=list(spec.supported_units),
            conversion_notes={
                u: conv.factor_note for u, conv in spec.conversions.items()
            },
            display_precision=spec.display_precision,
            min_value=spec.min_value,
            max_value=spec.max_value,
            bounds_inclusive=spec.bounds_inclusive,
            missing_policy=spec.missing_policy,
            observation_required=spec.observation_required,
            assessment_required=spec.assessment_required,
            prediction_requirement_status=spec.prediction_requirement_status,
            rule_source=spec.rule_source,
            rule_revision=spec.rule_revision,
            limitations=spec.limitations,
        )
        for spec in CLINICAL_PARAMETERS.values()
    ]


def list_patient_observations(
    session: Session,
    *,
    patient_id: str,
    observation_type: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    limit: int = 100,
    offset: int = 0,
) -> ObservationListResponse:
    get_patient_or_404(session, patient_id)

    stmt = select(ClinicalObservation).where(
        ClinicalObservation.patient_id == patient_id
    )
    count_stmt = (
        select(func.count())
        .select_from(ClinicalObservation)
        .where(ClinicalObservation.patient_id == patient_id)
    )

    if observation_type:
        obs_t = observation_type.strip().lower()
        stmt = stmt.where(ClinicalObservation.observation_type == obs_t)
        count_stmt = count_stmt.where(ClinicalObservation.observation_type == obs_t)
    if date_from:
        stmt = stmt.where(ClinicalObservation.observed_at >= date_from)
        count_stmt = count_stmt.where(ClinicalObservation.observed_at >= date_from)
    if date_to:
        stmt = stmt.where(ClinicalObservation.observed_at <= date_to)
        count_stmt = count_stmt.where(ClinicalObservation.observed_at <= date_to)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(ClinicalObservation.observed_at.desc(), ClinicalObservation.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return ObservationListResponse(
        items=[ObservationRecordResponse.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_patient_observation(
    session: Session,
    *,
    patient_id: str,
    payload: ObservationCreateRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> ObservationRecordResponse:
    patient = get_patient_or_404(session, patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Cannot record observations for an archived patient.",
        )

    obs_repo = ObservationRepository(session)
    existing = obs_repo.get_by_patient_type_time(
        patient_id=patient.id,
        observation_type=payload.observation_type,
        observed_at=payload.observed_at,
    )
    if existing is not None:
        raise ApiError(
            status_code=409,
            code="DUPLICATE_OBSERVATION",
            message="An observation of this type already exists at the specified timestamp.",
        )

    obs = ClinicalObservation(
        patient_id=patient.id,
        observation_type=payload.observation_type,
        observed_at=payload.observed_at,
        numeric_value=payload.canonical_value,
        is_missing=payload.is_missing,
        unit=payload.canonical_unit or payload.unit.strip(),
        original_value=payload.original_value,
        original_unit=payload.original_unit,
        conversion_rule_version=payload.conversion_rule_version,
        source="clinical_staff_entry",
        is_synthetic=True,
        recorded_by_user_id=staff_user.id,
    )
    session.add(obs)
    touch_patient_meaningful_activity(patient, payload.observed_at)
    session.flush()

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="OBSERVATION_CREATED",
            entity_type="clinical_observation",
            entity_id=obs.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=f"Recorded {obs.observation_type} for patient {patient.patient_code}.",
        )
    )
    session.commit()
    session.refresh(obs)
    return ObservationRecordResponse.model_validate(obs)


def create_patient_observations_bulk(
    session: Session,
    *,
    patient_id: str,
    payload: ObservationBulkCreateRequest,
    staff_user: User,
    request_id: Optional[str] = None,
) -> list[ObservationRecordResponse]:
    patient = get_patient_or_404(session, patient_id)
    if not patient.is_active:
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Cannot record observations for an archived patient.",
        )

    obs_repo = ObservationRepository(session)
    created_rows: list[ClinicalObservation] = []
    for entry in payload.entries:
        existing = obs_repo.get_by_patient_type_time(
            patient_id=patient.id,
            observation_type=entry.observation_type,
            observed_at=payload.observed_at,
        )
        if existing is not None:
            session.rollback()
            raise ApiError(
                status_code=409,
                code="DUPLICATE_OBSERVATION",
                message=(
                    f"An observation for '{entry.observation_type}' already exists "
                    "at the specified timestamp."
                ),
            )
        obs = ClinicalObservation(
            patient_id=patient.id,
            observation_type=entry.observation_type,
            observed_at=payload.observed_at,
            numeric_value=entry.canonical_value,
            is_missing=entry.is_missing,
            unit=entry.canonical_unit or entry.unit.strip(),
            original_value=entry.original_value,
            original_unit=entry.original_unit,
            conversion_rule_version=entry.conversion_rule_version,
            source="clinical_staff_bulk_entry",
            is_synthetic=True,
            recorded_by_user_id=staff_user.id,
        )
        session.add(obs)
        created_rows.append(obs)

    touch_patient_meaningful_activity(patient, payload.observed_at)
    session.flush()
    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="OBSERVATION_BULK_CREATED",
            entity_type="patient",
            entity_id=patient.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=(
                f"Recorded {len(created_rows)} clinical observations for "
                f"patient {patient.patient_code}."
            ),
        )
    )
    session.commit()
    for row in created_rows:
        session.refresh(row)
    return [ObservationRecordResponse.model_validate(r) for r in created_rows]


def get_patient_observation(
    session: Session,
    *,
    patient_id: str,
    observation_id: str,
) -> ObservationRecordResponse:
    get_patient_or_404(session, patient_id)
    obs = session.get(ClinicalObservation, observation_id)
    if obs is None or obs.patient_id != patient_id:
        raise ApiError(
            status_code=404,
            code="OBSERVATION_NOT_FOUND",
            message="Clinical observation not found for this patient.",
        )
    return ObservationRecordResponse.model_validate(obs)


def get_patient_trends(
    session: Session,
    *,
    patient_id: str,
    observation_type: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> PatientTrendsResponse:
    patient = get_patient_or_404(session, patient_id)

    stmt = select(ClinicalObservation).where(
        ClinicalObservation.patient_id == patient.id
    )
    if observation_type:
        obs_t = observation_type.strip().lower()
        if obs_t not in OBSERVATION_CATALOG:
            raise ApiError(
                status_code=422,
                code="UNSUPPORTED_OBSERVATION_TYPE",
                message=f"Unsupported observation type '{observation_type}'.",
            )
        stmt = stmt.where(ClinicalObservation.observation_type == obs_t)
    if date_from:
        stmt = stmt.where(ClinicalObservation.observed_at >= date_from)
    if date_to:
        stmt = stmt.where(ClinicalObservation.observed_at <= date_to)

    rows = session.scalars(
        stmt.order_by(ClinicalObservation.observed_at.asc())
    ).all()

    grouped: dict[str, list[ClinicalObservation]] = defaultdict(list)
    for row in rows:
        grouped[row.observation_type].append(row)

    series: list[ObservationTrendSeries] = []
    for obs_t in sorted(grouped.keys()):
        items = grouped[obs_t]
        meta = OBSERVATION_CATALOG.get(
            obs_t, {"label": obs_t, "unit": items[0].unit or ""}
        )
        points = [
            TrendPoint(
                observation_id=item.id,
                observed_at=item.observed_at,
                numeric_value=None if item.is_missing else item.numeric_value,
                is_missing=item.is_missing,
                original_value=item.original_value,
                original_unit=item.original_unit,
            )
            for item in items
        ]
        non_missing = [item for item in items if not item.is_missing and item.numeric_value is not None]
        latest = non_missing[-1] if non_missing else None
        series.append(
            ObservationTrendSeries(
                observation_type=obs_t,
                label=meta["label"],
                unit=items[0].unit or meta["unit"],
                points=points,
                latest_value=latest.numeric_value if latest else None,
                latest_observed_at=latest.observed_at if latest else None,
            )
        )

    return PatientTrendsResponse(patient_id=patient.id, series=series)


def list_patient_observations_as_of(
    session: Session,
    *,
    patient_id: str,
    cutoff_at: datetime,
    include_archived_patient: bool = False,
    limit: int = 500,
) -> ObservationListResponse:
    """Read-only historical observation retrieval up to a defined UTC cutoff.

    Excludes future observations (`observed_at > cutoff_at`), preserves original
    measurements, units, backdated timestamps, and missingness without inventing
    derived longitudinal values.
    """
    patient = get_patient_or_404(session, patient_id)
    if not include_archived_patient and (
        patient.operational_status == "ARCHIVED" or not patient.is_active
    ):
        raise ApiError(
            status_code=409,
            code="PATIENT_ARCHIVED",
            message="Patient is archived; set include_archived_patient=True for authorized historical review.",
        )

    cutoff_utc = (
        cutoff_at.replace(tzinfo=timezone.utc)
        if cutoff_at.tzinfo is None
        else cutoff_at.astimezone(timezone.utc)
    )
    stmt = (
        select(ClinicalObservation)
        .where(
            ClinicalObservation.patient_id == patient.id,
            ClinicalObservation.observed_at <= cutoff_utc,
        )
        .order_by(ClinicalObservation.observed_at.asc(), ClinicalObservation.created_at.asc())
        .limit(limit)
    )
    rows = list(session.scalars(stmt).all())
    return ObservationListResponse(
        items=[ObservationRecordResponse.model_validate(r) for r in rows],
        total=len(rows),
        limit=limit,
        offset=0,
    )


def get_previous_observations(
    session: Session,
    *,
    patient_id: str,
    as_of: Optional[datetime] = None,
) -> PreviousObservationsResponse:
    """Retrieve the latest non-missing observation per type recorded on or before `as_of`."""
    patient = get_patient_or_404(session, patient_id)
    as_of_utc = (
        datetime.now(timezone.utc)
        if as_of is None
        else (
            as_of.replace(tzinfo=timezone.utc)
            if as_of.tzinfo is None
            else as_of.astimezone(timezone.utc)
        )
    )
    rows = list(
        session.scalars(
            select(ClinicalObservation)
            .where(
                ClinicalObservation.patient_id == patient.id,
                ClinicalObservation.observed_at <= as_of_utc,
                ClinicalObservation.is_missing.is_(False),
                ClinicalObservation.numeric_value.is_not(None),
            )
            .order_by(
                ClinicalObservation.observed_at.desc(),
                ClinicalObservation.created_at.desc(),
                ClinicalObservation.id.desc(),
            )
        ).all()
    )
    latest_by_type: dict[str, PreviousObservationItem] = {}
    for row in rows:
        if row.observation_type in latest_by_type:
            continue
        latest_by_type[row.observation_type] = PreviousObservationItem(
            observation_id=row.id,
            observation_type=row.observation_type,
            numeric_value=row.numeric_value,
            unit=row.unit,
            original_value=row.original_value,
            original_unit=row.original_unit,
            observed_at=row.observed_at,
        )
    return PreviousObservationsResponse(
        patient_id=patient.id,
        as_of=as_of_utc,
        items=latest_by_type,
    )
