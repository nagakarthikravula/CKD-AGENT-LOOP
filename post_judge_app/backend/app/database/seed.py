from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session, sessionmaker

from app.database.session import get_session_factory, session_scope
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.observation_repository import ObservationRepository
from app.repositories.patient_repository import PatientRepository
from app.schemas.persistence import (
    AuditEventCreate,
    ClinicalObservationCreate,
    PatientCreate,
)


SEED_ANCHOR_UTC = datetime(2026, 10, 1, 8, 0, 0, tzinfo=timezone.utc)
SEED_PATIENT_COUNT = 20
SEED_SOURCE = "synthetic_development_seed"

OBSERVATION_FIXTURES = (
    ("serum_creatinine", "mg/dL", 1.15, 0.08),
    ("egfr", "mL/min/1.73m2", 62.0, -1.8),
    ("uacr", "mg/g", 45.0, 6.5),
    ("systolic_bp", "mmHg", 128.0, 1.5),
)

SEX_CYCLE = ("FEMALE", "MALE", "FEMALE", "MALE", "OTHER")
TIMEPOINT_OFFSETS_DAYS = (-90, -60, -30, 0)


@dataclass(frozen=True)
class SeedResult:
    patients_created: int
    patients_existing: int
    observations_created: int
    observations_existing: int
    total_patients: int
    total_observations: int


def seed_synthetic_development_data(
    session_factory: Optional[sessionmaker[Session]] = None,
) -> SeedResult:
    """Populate deterministic, idempotent synthetic patients and observations."""
    patients_created = 0
    patients_existing = 0
    observations_created = 0
    observations_existing = 0

    with session_scope(session_factory or get_session_factory()) as session:
        patient_repo = PatientRepository(session)
        obs_repo = ObservationRepository(session)
        audit_repo = AuditEventRepository(session)

        for idx in range(1, SEED_PATIENT_COUNT + 1):
            patient_code = f"SYN-CKD-{idx:04d}"
            patient = patient_repo.get_by_code(patient_code)
            if patient is None:
                patient = patient_repo.create(
                    PatientCreate(
                        patient_code=patient_code,
                        display_name=f"Synthetic Patient {idx:02d}",
                        synthetic_age_years=38 + ((idx * 3) % 45),
                        synthetic_sex=SEX_CYCLE[(idx - 1) % len(SEX_CYCLE)],
                        is_synthetic=True,
                        is_active=True,
                    )
                )
                patients_created += 1
            else:
                patients_existing += 1

            for tp_index, day_offset in enumerate(TIMEPOINT_OFFSETS_DAYS):
                observed_at = SEED_ANCHOR_UTC + timedelta(days=day_offset)
                for obs_type, unit, base_val, step_delta in OBSERVATION_FIXTURES:
                    existing_obs = obs_repo.get_by_patient_type_time(
                        patient_id=patient.id,
                        observation_type=obs_type,
                        observed_at=observed_at,
                    )
                    if existing_obs is not None:
                        observations_existing += 1
                        continue

                    # Represent missingness explicitly without inventing values.
                    is_missing = (idx % 5 == 0) and (tp_index == 1) and (obs_type == "uacr")
                    numeric_value = (
                        None
                        if is_missing
                        else round(
                            base_val + (idx % 7) * (step_delta * 0.5) + tp_index * step_delta,
                            2,
                        )
                    )

                    obs_repo.create(
                        ClinicalObservationCreate(
                            patient_id=patient.id,
                            observation_type=obs_type,
                            observed_at=observed_at,
                            numeric_value=numeric_value,
                            is_missing=is_missing,
                            unit=unit,
                            source=SEED_SOURCE,
                            is_synthetic=True,
                        )
                    )
                    observations_created += 1

        if patients_created > 0 or observations_created > 0:
            audit_repo.create(
                AuditEventCreate(
                    actor_user_id=None,
                    event_type="SYNTHETIC_SEED_EXECUTED",
                    entity_type="patient_cohort",
                    entity_id="synthetic_dev_v1",
                    outcome="SUCCESS",
                    request_id=None,
                    summary=(
                        f"Seeded {patients_created} synthetic patients and "
                        f"{observations_created} synthetic observations."
                    ),
                )
            )

        total_patients = patient_repo.count()
        total_observations = obs_repo.count()

    return SeedResult(
        patients_created=patients_created,
        patients_existing=patients_existing,
        observations_created=observations_created,
        observations_existing=observations_existing,
        total_patients=total_patients,
        total_observations=total_observations,
    )


def main() -> None:
    result = seed_synthetic_development_data()
    print(
        f"Synthetic seed complete: "
        f"patients_created={result.patients_created}, "
        f"patients_existing={result.patients_existing}, "
        f"observations_created={result.observations_created}, "
        f"observations_existing={result.observations_existing}, "
        f"total_patients={result.total_patients}, "
        f"total_observations={result.total_observations}"
    )


if __name__ == "__main__":
    main()
