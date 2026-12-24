from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.core.rate_limit import auth_rate_limiter
from app.core.security import hash_password
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import ClinicalObservation, Explanation, Patient, Prediction, User

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def pre6_003_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    auth_rate_limiter.reset()
    db_path = tmp_path / "pre6_003_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    report_dir = tmp_path / "reports"
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    monkeypatch.setattr("app.core.config.settings.database_url", db_url)
    monkeypatch.setattr("app.core.config.settings.prediction_enabled", False)
    monkeypatch.setattr("app.core.config.settings.report_storage_dir", str(report_dir))

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        session.add_all(
            [
                User(
                    email="pre6_staff@jatayuu.local",
                    display_name="Pre6 Clinical Staff",
                    password_hash=hash_password("StaffPass123!"),
                    role="CLINICAL_STAFF",
                    account_status="APPROVED",
                    token_version=1,
                ),
                User(
                    email="pre6_admin@jatayuu.local",
                    display_name="Pre6 Admin",
                    password_hash=hash_password("AdminPass123!"),
                    role="ADMIN",
                    account_status="APPROVED",
                    token_version=1,
                ),
            ]
        )

    def _override_db():
        with session_scope(factory) as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            yield {"client": client, "factory": factory}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    csrf = client.cookies.get("jatayuu_csrf_token")
    assert csrf
    return csrf


def test_assessment_preparation_retrieval_and_quality_categories(
    pre6_003_env: dict[str, Any],
) -> None:
    client: TestClient = pre6_003_env["client"]
    factory = pre6_003_env["factory"]
    csrf = _login(client, "pre6_staff@jatayuu.local", "StaffPass123!")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    t_old = now - timedelta(days=30)
    t_latest = now - timedelta(days=2)
    t_recent = now - timedelta(minutes=5)

    with session_scope(factory) as db_session:
        p_empty = Patient(
            patient_code="SYN-900001",
            display_name="Empty Records Patient",
            synthetic_age_years=45,
            synthetic_sex="FEMALE",
            registration_status="INCOMPLETE",
            is_synthetic=True,
        )
        p_incomplete = Patient(
            patient_code="SYN-900002",
            display_name="Incomplete Core Patient",
            synthetic_age_years=55,
            synthetic_sex="MALE",
            registration_status="INCOMPLETE",
            is_synthetic=True,
        )
        p_complete = Patient(
            patient_code="SYN-900003",
            display_name="Complete Longitudinal Patient",
            synthetic_age_years=61,
            synthetic_sex="MALE",
            diabetes_history="YES",
            hypertension_history="UNKNOWN",
            registration_status="COMPLETE",
            is_synthetic=True,
        )
        db_session.add_all([p_empty, p_incomplete, p_complete])
        db_session.flush()

        p_empty_id = p_empty.id
        p_incomplete_id = p_incomplete.id
        p_complete_id = p_complete.id

        db_session.add(
            ClinicalObservation(
                patient_id=p_incomplete_id,
                observation_type="serum_creatinine",
                observed_at=t_latest,
                numeric_value=1.2,
                is_missing=False,
                unit="mg/dL",
                source="MANUAL_ENTRY",
                is_synthetic=True,
            )
        )
        db_session.add(
            ClinicalObservation(
                patient_id=p_complete_id,
                observation_type="serum_creatinine",
                observed_at=t_old,
                numeric_value=1.1,
                is_missing=False,
                unit="mg/dL",
                source="MANUAL_ENTRY",
                is_synthetic=True,
            )
        )
        core_vals = {
            "serum_creatinine": (1.4, "mg/dL"),
            "systolic_bp": (132.0, "mmHg"),
            "diastolic_bp": (82.0, "mmHg"),
            "uacr": (45.0, "mg/g"),
        }
        for p_type, (val, unit) in core_vals.items():
            db_session.add(
                ClinicalObservation(
                    patient_id=p_complete_id,
                    observation_type=p_type,
                    observed_at=t_latest,
                    numeric_value=val,
                    is_missing=False,
                    unit=unit,
                    source="MANUAL_ENTRY",
                    is_synthetic=True,
                )
            )
        db_session.add(
            ClinicalObservation(
                patient_id=p_complete_id,
                observation_type="egfr",
                observed_at=t_recent,
                numeric_value=49.0,
                is_missing=False,
                unit="mL/min/1.73m2",
                source="MANUAL_ENTRY",
                is_synthetic=True,
            )
        )

    res_empty = client.get(f"/api/v1/patients/{p_empty_id}/assessment-preparation")
    assert res_empty.status_code == 200
    assert res_empty.json()["record_quality"]["category"] == "NO_CLINICAL_RECORDS"
    assert res_empty.json()["prepared_observation_ids"] == []

    res_inc = client.get(f"/api/v1/patients/{p_incomplete_id}/assessment-preparation")
    assert res_inc.status_code == 200
    assert res_inc.json()["record_quality"]["category"] == "CLINICAL_INFORMATION_INCOMPLETE"
    assert res_inc.json()["record_quality"]["model_eligibility_status"] == "UNDETERMINED_AWAITING_CONTRACT"

    cutoff_mid = (now - timedelta(days=1)).isoformat()
    res_ok = client.get(
        f"/api/v1/patients/{p_complete_id}/assessment-preparation",
        params={"cutoff_at": cutoff_mid},
    )
    assert res_ok.status_code == 200
    body_ok = res_ok.json()
    assert body_ok["record_quality"]["category"] == "RECORDS_AVAILABLE"
    assert body_ok["medical_history"]["diabetes_status"] == "YES"
    assert body_ok["medical_history"]["hypertension_status"] == "UNKNOWN"
    assert body_ok["historical_summary"]["has_longitudinal_records"] is True
    assert body_ok["historical_summary"]["excluded_future_observations"] == 1
    assert len(body_ok["prepared_observation_ids"]) == 4

    with session_scope(factory) as db_session:
        db_session.add(
            ClinicalObservation(
                patient_id=p_complete_id,
                observation_type="serum_creatinine",
                observed_at=t_latest,
                numeric_value=1.9,
                is_missing=False,
                unit="mg/dL",
                source="MANUAL_ENTRY",
                is_synthetic=True,
            )
        )

    res_conflict = client.get(
        f"/api/v1/patients/{p_complete_id}/assessment-preparation",
        params={"cutoff_at": cutoff_mid},
    )
    assert res_conflict.status_code == 200
    body_conflict = res_conflict.json()
    assert body_conflict["record_quality"]["category"] == "RECORDS_REQUIRE_REVIEW"
    assert any(i["code"] == "SAME_TIMESTAMP_CONFLICT" for i in body_conflict["record_quality"]["issues"])

    stale_create = client.post(
        "/api/v1/assessments",
        headers={"X-CSRF-Token": csrf},
        json={
            "patient_id": p_complete_id,
            "assessment_cutoff_at": cutoff_mid,
            "selected_observation_ids": body_ok["prepared_observation_ids"],
            "expected_source_digest": body_ok["source_digest"],
        },
    )
    assert stale_create.status_code == 409
    assert stale_create.json()["error"]["code"] == "ASSESSMENT_SOURCE_STALE"

    fresh_create = client.post(
        "/api/v1/assessments",
        headers={"X-CSRF-Token": csrf},
        json={
            "patient_id": p_complete_id,
            "assessment_cutoff_at": cutoff_mid,
            "selected_observation_ids": body_conflict["prepared_observation_ids"],
            "expected_source_digest": body_conflict["source_digest"],
        },
    )
    assert fresh_create.status_code == 201
    draft_id = fresh_create.json()["id"]
    assert client.post(f"/api/v1/assessments/{draft_id}/validate", headers={"X-CSRF-Token": csrf}).status_code == 200
    sub_res = client.post(f"/api/v1/assessments/{draft_id}/submit", headers={"X-CSRF-Token": csrf})
    assert sub_res.status_code == 200
    assert sub_res.json()["assessment_status"] == "SUBMITTED_AWAITING_MODEL"
    assert sub_res.json()["prediction_executed"] is False

    assert client.get("/api/v1/models/approved").status_code == 503
    with session_scope(factory) as db_session:
        assert db_session.scalar(select(func.count(Prediction.id))) == 0
        assert db_session.scalar(select(func.count(Explanation.id))) == 0


def test_assessment_preparation_auth_and_archived_patient(
    pre6_003_env: dict[str, Any],
) -> None:
    client: TestClient = pre6_003_env["client"]
    factory = pre6_003_env["factory"]
    with session_scope(factory) as db_session:
        patient = Patient(
            patient_code="SYN-900009",
            display_name="Archived Prep Patient",
            synthetic_age_years=66,
            synthetic_sex="FEMALE",
            registration_status="COMPLETE",
            archived_at=datetime.now(timezone.utc),
            is_synthetic=True,
        )
        db_session.add(patient)
        db_session.flush()
        patient_id = patient.id

    assert client.get(f"/api/v1/patients/{patient_id}/assessment-preparation").status_code == 401

    _login(client, "pre6_admin@jatayuu.local", "AdminPass123!")
    assert client.get(f"/api/v1/patients/{patient_id}/assessment-preparation").status_code == 403

    _login(client, "pre6_staff@jatayuu.local", "StaffPass123!")
    res = client.get(f"/api/v1/patients/{patient_id}/assessment-preparation")
    assert res.status_code == 200
    assert res.json()["is_archived_patient"] is True
    assert any(i["code"] == "ARCHIVED_PATIENT" for i in res.json()["record_quality"]["issues"])
