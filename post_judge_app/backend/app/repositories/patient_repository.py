from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Patient
from app.schemas.persistence import PatientCreate


class PatientRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, payload: PatientCreate) -> Patient:
        patient = Patient(
            patient_code=payload.patient_code,
            display_name=payload.display_name,
            synthetic_age_years=payload.synthetic_age_years,
            synthetic_sex=payload.synthetic_sex,
            is_synthetic=payload.is_synthetic,
            is_active=payload.is_active,
            registration_status=payload.registration_status,
            diabetes_history=payload.diabetes_history,
            hypertension_history=payload.hypertension_history,
            operational_status=payload.operational_status,
            status_source=payload.status_source,
            last_meaningful_activity_at=payload.last_meaningful_activity_at,
            created_by_user_id=payload.created_by_user_id,
        )
        self.session.add(patient)
        self.session.flush()
        return patient

    def get_by_id(self, patient_id: str) -> Optional[Patient]:
        return self.session.get(Patient, patient_id)

    def get_by_code(self, patient_code: str) -> Optional[Patient]:
        stmt = select(Patient).where(Patient.patient_code == patient_code)
        return self.session.scalar(stmt)

    def list_all(self, *, limit: int = 100, offset: int = 0) -> list[Patient]:
        stmt = (
            select(Patient)
            .order_by(Patient.patient_code.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt).all())

    def count(self) -> int:
        stmt = select(func.count()).select_from(Patient)
        return int(self.session.scalar(stmt) or 0)
