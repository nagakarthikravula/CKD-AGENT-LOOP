from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import ClinicalObservation
from app.schemas.persistence import ClinicalObservationCreate


class ObservationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, payload: ClinicalObservationCreate) -> ClinicalObservation:
        observation = ClinicalObservation(
            patient_id=payload.patient_id,
            observation_type=payload.observation_type,
            observed_at=payload.observed_at,
            numeric_value=payload.numeric_value,
            is_missing=payload.is_missing,
            unit=payload.unit,
            source=payload.source,
            is_synthetic=payload.is_synthetic,
        )
        self.session.add(observation)
        self.session.flush()
        return observation

    def get_by_patient_type_time(
        self,
        *,
        patient_id: str,
        observation_type: str,
        observed_at: datetime,
    ) -> Optional[ClinicalObservation]:
        stmt = select(ClinicalObservation).where(
            ClinicalObservation.patient_id == patient_id,
            ClinicalObservation.observation_type == observation_type,
            ClinicalObservation.observed_at == observed_at,
        )
        return self.session.scalar(stmt)

    def list_for_patient(
        self,
        patient_id: str,
        *,
        observation_type: Optional[str] = None,
    ) -> list[ClinicalObservation]:
        stmt = select(ClinicalObservation).where(
            ClinicalObservation.patient_id == patient_id
        )
        if observation_type is not None:
            stmt = stmt.where(
                ClinicalObservation.observation_type == observation_type
            )
        stmt = stmt.order_by(ClinicalObservation.observed_at.asc())
        return list(self.session.scalars(stmt).all())

    def count(self) -> int:
        stmt = select(func.count()).select_from(ClinicalObservation)
        return int(self.session.scalar(stmt) or 0)
