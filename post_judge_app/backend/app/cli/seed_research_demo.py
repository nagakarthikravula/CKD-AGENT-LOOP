"""Repeatable synthetic demonstration fixture initializer for a dedicated demo database.

Usage (from post_judge_app/backend):
    set DATABASE_URL=sqlite:///./data/jatayuu_demo.db
    alembic upgrade head
    python -m app.cli.seed_research_demo
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.core.clinical_catalog import CLINICAL_PARAMETERS
from app.database.session import create_db_engine, create_session_factory, session_scope
from app.models.entities import ClinicalObservation, Patient


DEMO_PATIENTS: list[dict[str, Any]] = [
    {
        "code": "SYN-DEMO-3256",
        "name": "Demo Low-Risk Baseline (SYN_003256)",
        "age": 48,
        "sex": "FEMALE",
        "htn": "NO",
        "dm": "NO",
        "status": "COMPLETE",
        "active": True,
        "months": 0,
        "obs": {
            "serum_creatinine": 0.78,
            "blood_urea_nitrogen": 12.4,
            "serum_albumin": 4.3,
            "bmi": 23.4,
            "hba1c": 5.4,
            "blood_glucose": 92.0,
            "potassium": 4.1,
            "sodium": 140.0,
            "uric_acid": 4.5,
            "systolic_bp": 116.0,
            "diastolic_bp": 74.0,
            "urine_albumin": 10.0,
            "urine_creatinine": 110.0,
        },
    },
    {
        "code": "SYN-DEMO-7221",
        "name": "Demo Moderate-Risk Month 6 (SYN_007221)",
        "age": 63,
        "sex": "MALE",
        "htn": "YES",
        "dm": "NO",
        "status": "COMPLETE",
        "active": True,
        "months": 6,
        "baseline_scr": 1.15,
        "obs": {
            "serum_creatinine": 1.24,
            "blood_urea_nitrogen": 20.5,
            "serum_albumin": 3.8,
            "bmi": 27.9,
            "hba1c": 6.1,
            "blood_glucose": 114.0,
            "potassium": 4.4,
            "sodium": 139.0,
            "uric_acid": 6.4,
            "systolic_bp": 138.0,
            "diastolic_bp": 84.0,
            "urine_albumin": 65.0,
            "urine_creatinine": 100.0,
        },
    },
    {
        "code": "SYN-DEMO-6021",
        "name": "Demo Elevated-Risk Month 6 (SYN_006021)",
        "age": 69,
        "sex": "MALE",
        "htn": "YES",
        "dm": "YES",
        "status": "COMPLETE",
        "active": True,
        "months": 6,
        "baseline_scr": 1.32,
        "obs": {
            "serum_creatinine": 1.50,
            "blood_urea_nitrogen": 25.0,
            "serum_albumin": 3.5,
            "bmi": 30.1,
            "hba1c": 7.8,
            "blood_glucose": 168.0,
            "potassium": 4.8,
            "sodium": 138.0,
            "uric_acid": 7.2,
            "systolic_bp": 148.0,
            "diastolic_bp": 88.0,
            "urine_albumin": 180.0,
            "urine_creatinine": 100.0,
        },
    },
    {
        "code": "SYN-DEMO-2330",
        "name": "Demo High-Probability Month 12 (SYN_002330)",
        "age": 76,
        "sex": "FEMALE",
        "htn": "YES",
        "dm": "YES",
        "status": "COMPLETE",
        "active": True,
        "months": 12,
        "baseline_scr": 1.05,
        "obs": {
            "serum_creatinine": 1.38,
            "blood_urea_nitrogen": 28.0,
            "serum_albumin": 3.2,
            "bmi": 28.5,
            "hba1c": 8.2,
            "blood_glucose": 175.0,
            "potassium": 5.0,
            "sodium": 137.0,
            "uric_acid": 7.5,
            "systolic_bp": 152.0,
            "diastolic_bp": 90.0,
            "urine_albumin": 240.0,
            "urine_creatinine": 100.0,
        },
    },
    {
        "code": "SYN-DEMO-MISS01",
        "name": "Demo Missing Urine Inputs",
        "age": 55,
        "sex": "MALE",
        "htn": "YES",
        "dm": "NO",
        "status": "COMPLETE",
        "active": True,
        "months": 0,
        "obs": {"serum_creatinine": 1.1, "systolic_bp": 130.0, "diastolic_bp": 80.0},
    },
    {
        "code": "SYN-DEMO-ARCH01",
        "name": "Demo Archived Patient",
        "age": 61,
        "sex": "FEMALE",
        "htn": "NO",
        "dm": "NO",
        "status": "COMPLETE",
        "active": False,
        "months": 0,
        "obs": {"serum_creatinine": 0.9, "systolic_bp": 122.0, "diastolic_bp": 76.0},
    },
    {
        "code": "SYN-DEMO-INC01",
        "name": "Demo Incomplete Registration",
        "age": 42,
        "sex": "UNKNOWN",
        "htn": "UNKNOWN",
        "dm": "UNKNOWN",
        "status": "INCOMPLETE",
        "active": True,
        "months": 0,
        "obs": {"serum_creatinine": 0.85},
    },
]

# Add 13 additional diverse longitudinal synthetic fixtures to reach 20 total cases
for idx in range(8, 21):
    is_declining = idx % 3 == 0
    months = 12 if idx % 2 == 0 else (6 if idx % 3 == 1 else 0)
    scr = round(0.85 + (idx * 0.04), 2)
    DEMO_PATIENTS.append(
        {
            "code": f"SYN-DEMO-{idx:04d}",
            "name": f"Demo Synthetic Case {idx:02d}",
            "age": 40 + (idx * 2),
            "sex": "FEMALE" if idx % 2 == 0 else "MALE",
            "htn": "YES" if idx >= 11 else "NO",
            "dm": "YES" if idx >= 14 else "NO",
            "status": "COMPLETE",
            "active": True,
            "months": months,
            "baseline_scr": round(max(0.7, scr - (0.22 if is_declining else 0.02)), 2),
            "obs": {
                "serum_creatinine": scr,
                "blood_urea_nitrogen": round(13.0 + idx * 0.6, 1),
                "serum_albumin": round(4.2 - idx * 0.04, 2),
                "bmi": round(24.0 + idx * 0.3, 1),
                "hba1c": round(5.5 + (0.12 * idx if idx >= 14 else 0.02 * idx), 1),
                "blood_glucose": round(95.0 + idx * 3.2, 1),
                "potassium": round(4.0 + idx * 0.04, 2),
                "sodium": 139.0,
                "uric_acid": round(4.8 + idx * 0.12, 1),
                "systolic_bp": float(118 + idx),
                "diastolic_bp": float(74 + (idx % 12)),
                "urine_albumin": float(15 + idx * 8),
                "urine_creatinine": 100.0,
            },
        }
    )


def seed_demo_fixtures() -> dict[str, int]:
    engine = create_db_engine()
    factory = create_session_factory(engine)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    patients_created = 0
    observations_created = 0

    try:
        with session_scope(factory) as session:
            for item in DEMO_PATIENTS:
                existing = session.scalar(
                    select(Patient).where(Patient.patient_code == item["code"])
                )
                if existing is not None:
                    continue

                patient = Patient(
                    patient_code=item["code"],
                    display_name=item["name"],
                    synthetic_age_years=item["age"],
                    synthetic_sex=item["sex"],
                    diabetes_history=item["dm"],
                    hypertension_history=item["htn"],
                    registration_status=item["status"],
                    is_active=item["active"],
                    is_synthetic=True,
                )
                session.add(patient)
                session.flush()
                patients_created += 1

                months = int(item["months"])
                if months > 0 and "baseline_scr" in item:
                    base_dt = now - timedelta(days=months * 30)
                    session.add(
                        ClinicalObservation(
                            patient_id=patient.id,
                            observation_type="serum_creatinine",
                            numeric_value=float(item["baseline_scr"]),
                            unit=CLINICAL_PARAMETERS["serum_creatinine"].canonical_unit,
                            original_value=float(item["baseline_scr"]),
                            original_unit=CLINICAL_PARAMETERS["serum_creatinine"].canonical_unit,
                            observed_at=base_dt,
                            is_synthetic=True,
                        )
                    )
                    observations_created += 1

                for obs_type, val in item["obs"].items():
                    spec = CLINICAL_PARAMETERS[obs_type]
                    session.add(
                        ClinicalObservation(
                            patient_id=patient.id,
                            observation_type=obs_type,
                            numeric_value=float(val),
                            unit=spec.canonical_unit,
                            original_value=float(val),
                            original_unit=spec.canonical_unit,
                            observed_at=now,
                            is_synthetic=True,
                        )
                    )
                    observations_created += 1
        return {
            "patients_created": patients_created,
            "observations_created": observations_created,
        }
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Seed 20 synthetic research demonstration patients into DATABASE_URL."
    )
    parser.parse_args()
    result = seed_demo_fixtures()
    print(result)
