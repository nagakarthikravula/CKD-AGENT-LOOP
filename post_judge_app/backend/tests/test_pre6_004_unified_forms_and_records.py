from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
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
def pre6_004_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    auth_rate_limiter.reset()
    db_path = tmp_path / "pre6_004_test.db"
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
                    email="pre604_staff@jatayuu.local",
                    display_name="Pre604 Clinical Staff",
                    password_hash=hash_password("StaffPass123!"),
                    role="CLINICAL_STAFF",
                    account_status="APPROVED",
                    token_version=1,
                ),
                User(
                    email="pre604_admin@jatayuu.local",
                    display_name="Pre604 Admin",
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


@pytest.mark.parametrize(
    "bad_name",
    ["", "   ", "A", " a ", "12345", "9", "---", "John\x00Doe", "X" * 121],
)
def test_patient_name_validation_rejections(
    pre6_004_env: dict[str, Any], bad_name: str
) -> None:
    client: TestClient = pre6_004_env["client"]
    csrf = _login(client, "pre604_staff@jatayuu.local", "StaffPass123!")

    res = client.post(
        "/api/v1/patients",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": bad_name,
            "synthetic_age_years": 40,
            "synthetic_sex": "FEMALE",
            "diabetes_history": "UNKNOWN",
            "hypertension_history": "UNKNOWN",
            "registration_mode": "INCOMPLETE",
        },
    )
    assert res.status_code == 422


@pytest.mark.parametrize(
    ("raw_name", "expected_name"),
    [
        ("  Ravi   Kumar  ", "Ravi Kumar"),
        ("आदित्य शर्मा", "आदित्य शर्मा"),
        ("M. O'Connor-Ali", "M. O'Connor-Ali"),
    ],
)
def test_patient_name_normalization_and_unicode_acceptance(
    pre6_004_env: dict[str, Any], raw_name: str, expected_name: str
) -> None:
    client: TestClient = pre6_004_env["client"]
    csrf = _login(client, "pre604_staff@jatayuu.local", "StaffPass123!")

    res = client.post(
        "/api/v1/patients",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": raw_name,
            "synthetic_age_years": 0,  # Genuine zero age preserved
            "synthetic_sex": "UNKNOWN",
            "diabetes_history": "UNKNOWN",
            "hypertension_history": "UNKNOWN",
            "registration_mode": "INCOMPLETE",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["display_name"] == expected_name
    assert body["synthetic_age_years"] == 0

    # Edit validation parity
    bad_edit = client.patch(
        f"/api/v1/patients/{body['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"display_name": "7"},
    )
    assert bad_edit.status_code == 422


def test_previous_observations_cutoff_isolation_and_trends_original_units(
    pre6_004_env: dict[str, Any],
) -> None:
    client: TestClient = pre6_004_env["client"]
    factory = pre6_004_env["factory"]
    csrf = _login(client, "pre604_staff@jatayuu.local", "StaffPass123!")

    p1 = client.post(
        "/api/v1/patients",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "Previous Ref Patient One",
            "synthetic_age_years": 52,
            "synthetic_sex": "MALE",
            "registration_mode": "INCOMPLETE",
        },
    ).json()
    p2 = client.post(
        "/api/v1/patients",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "Previous Ref Patient Two",
            "synthetic_age_years": 48,
            "synthetic_sex": "FEMALE",
            "registration_mode": "INCOMPLETE",
        },
    ).json()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    t1 = (now - timedelta(days=20)).isoformat()
    t2 = (now - timedelta(days=10)).isoformat()
    t3 = (now - timedelta(days=2)).isoformat()

    # Record backdated observations in mixed units for p1
    assert (
        client.post(
            f"/api/v1/patients/{p1['id']}/observations/bulk",
            headers={"X-CSRF-Token": csrf},
            json={
                "observed_at": t1,
                "entries": [
                    {"observation_type": "serum_creatinine", "numeric_value": 88.4, "unit": "umol/L"},
                ],
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/patients/{p1['id']}/observations/bulk",
            headers={"X-CSRF-Token": csrf},
            json={
                "observed_at": t3,
                "entries": [
                    {"observation_type": "serum_creatinine", "numeric_value": 1.6, "unit": "mg/dL"},
                ],
            },
        ).status_code
        == 201
    )
    # Record observation for p2 only to ensure cross-patient isolation
    assert (
        client.post(
            f"/api/v1/patients/{p2['id']}/observations/bulk",
            headers={"X-CSRF-Token": csrf},
            json={
                "observed_at": t2,
                "entries": [
                    {"observation_type": "egfr", "numeric_value": 72.0, "unit": "mL/min/1.73m2"},
                ],
            },
        ).status_code
        == 201
    )

    # Historical as_of = t2 must return t1 (1.0 mg/dL, orig 88.4 umol/L) and EXCLUDE t3 and p2's egfr!
    prev_mid = client.get(
        f"/api/v1/patients/{p1['id']}/previous-observations",
        params={"as_of": t2},
    )
    assert prev_mid.status_code == 200
    items_mid = prev_mid.json()["items"]
    assert "egfr" not in items_mid
    assert items_mid["serum_creatinine"]["original_value"] == 88.4
    assert items_mid["serum_creatinine"]["original_unit"] in ("umol/L", "µmol/L")
    assert abs(items_mid["serum_creatinine"]["numeric_value"] - 1.0) < 0.02

    # Trends preserves chronological order & original unit provenance
    trends_res = client.get(
        f"/api/v1/patients/{p1['id']}/trends",
        params={"observation_type": "serum_creatinine"},
    )
    assert trends_res.status_code == 200
    pts = trends_res.json()["series"][0]["points"]
    assert len(pts) == 2
    assert pts[0]["original_value"] == 88.4
    assert pts[0]["original_unit"] in ("umol/L", "µmol/L")
    assert pts[1]["numeric_value"] == 1.6

    # Performance measurement on 200 synthetic observations
    with session_scope(factory) as db_session:
        for idx in range(200):
            db_session.add(
                ClinicalObservation(
                    patient_id=p1["id"],
                    observation_type="egfr" if idx % 2 == 0 else "systolic_bp",
                    observed_at=now - timedelta(days=idx + 1),
                    numeric_value=60.0 if idx % 2 == 0 else 125.0,
                    is_missing=False,
                    unit="mL/min/1.73m2" if idx % 2 == 0 else "mmHg",
                    source="MANUAL_ENTRY",
                    is_synthetic=True,
                )
            )
    t_start = time.perf_counter()
    prep_res = client.get(f"/api/v1/patients/{p1['id']}/assessment-preparation")
    elapsed_ms = (time.perf_counter() - t_start) * 1000.0
    assert prep_res.status_code == 200
    assert prep_res.json()["historical_summary"]["total_observations_as_of_cutoff"] >= 202
    assert elapsed_ms < 2000.0

    # Governance checks
    assert client.get("/api/v1/models/approved").status_code == 503
    with session_scope(factory) as db_session:
        assert db_session.scalar(select(func.count(Prediction.id))) == 0
        assert db_session.scalar(select(func.count(Explanation.id))) == 0
