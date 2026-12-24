from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import hash_password
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import ClinicalObservation, Patient, User


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def ref_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "ref_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    storage_dir = tmp_path / "ref_reports"
    storage_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "report_storage_dir", str(storage_dir))

    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)

    with session_scope(factory) as session:
        staff = User(
            email="ref.staff@hospital.org",
            display_name="Dr. Ref Staff",
            password_hash=hash_password("StaffStrong!Password1"),
            role="CLINICAL_STAFF",
            account_status="APPROVED",
            approved_at=datetime.now(timezone.utc),
        )
        session.add(staff)

    def override_get_db():
        db = factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    auth_rate_limiter.reset()
    try:
        with TestClient(app) as client:
            yield {"client": client, "factory": factory}
    finally:
        auth_rate_limiter.reset()
        app.dependency_overrides.clear()
        engine.dispose()


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(settings.csrf_cookie_name)
    assert token
    return {settings.csrf_header_name: token}


def _login(client: TestClient) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "ref.staff@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert res.status_code == 200


def test_observation_catalog_and_unit_conversions(ref_env):
    client: TestClient = ref_env["client"]
    _login(client)

    cat = client.get("/api/v1/clinical/observation-catalog").json()
    assert len(cat) == 15
    by_type = {c["observation_type"]: c for c in cat}
    assert "urine_albumin" in by_type and "urine_creatinine" in by_type
    assert by_type["serum_creatinine"]["supported_units"] == ["mg/dL", "µmol/L"]
    assert by_type["serum_creatinine"]["prediction_requirement_status"] == "UNCONFIRMED_AWAITING_MODEL_CONTRACT"

    p = client.post(
        "/api/v1/patients",
        json={"display_name": "Conversion Patient", "synthetic_age_years": 58, "synthetic_sex": "FEMALE"},
        headers=_csrf(client),
    ).json()
    pid = p["id"]
    assert p["patient_code"] == "SYN-000021"

    # Verified conversion vectors (including abnormal CKD values)
    vectors = [
        ("serum_creatinine", 132.6, "µmol/L", 1.5, "mg/dL"),
        ("uacr", 10.0, "mg/mmol", 88.4, "mg/g"),
        ("blood_urea_nitrogen", 10.71, "mmol/L", 30.0, "mg/dL"),
        ("serum_albumin", 38.0, "g/L", 3.8, "g/dL"),
        ("hba1c", 48.0, "mmol/mol", 6.54304, "%"),
        ("blood_glucose", 7.0, "mmol/L", 126.126, "mg/dL"),
        ("potassium", 4.2, "mmol/L", 4.2, "mEq/L"),
        ("sodium", 138.0, "mmol/L", 138.0, "mEq/L"),
        ("uric_acid", 356.88, "µmol/L", 6.0, "mg/dL"),
    ]
    base_ts = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
    for idx, (obs_type, raw_val, raw_unit, exp_canon, exp_unit) in enumerate(vectors):
        res = client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": obs_type,
                "observed_at": (base_ts + timedelta(minutes=idx)).isoformat(),
                "numeric_value": raw_val,
                "is_missing": False,
                "unit": raw_unit,
            },
            headers=_csrf(client),
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["unit"] == exp_unit
        assert abs(body["numeric_value"] - exp_canon) < 0.01
        assert body["original_value"] == raw_val
        assert body["original_unit"] == raw_unit

    # Reject unsupported unit, out-of-range, and future timestamp
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "serum_creatinine",
                "observed_at": base_ts.isoformat(),
                "numeric_value": 1.2,
                "is_missing": False,
                "unit": "kg/L",
            },
            headers=_csrf(client),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "serum_creatinine",
                "observed_at": base_ts.isoformat(),
                "numeric_value": 50.0,
                "is_missing": False,
                "unit": "mg/dL",
            },
            headers=_csrf(client),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "serum_creatinine",
                "observed_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                "numeric_value": 1.2,
                "is_missing": False,
                "unit": "mg/dL",
            },
            headers=_csrf(client),
        ).status_code
        == 422
    )


def test_bulk_observation_persistence_and_atomic_rollback(ref_env):
    client: TestClient = ref_env["client"]
    factory = ref_env["factory"]
    _login(client)

    p = client.post(
        "/api/v1/patients",
        json={"display_name": "Bulk Patient", "synthetic_age_years": 60, "synthetic_sex": "MALE"},
        headers=_csrf(client),
    ).json()
    pid = p["id"]

    # IST (+05:30) timestamp round-trip -> stored in UTC
    ist_ts = "2026-12-15T14:30:00+05:30"
    bulk_ok = client.post(
        f"/api/v1/patients/{pid}/observations/bulk",
        json={
            "observed_at": ist_ts,
            "entries": [
                {"observation_type": "serum_creatinine", "numeric_value": 132.6, "is_missing": False, "unit": "µmol/L"},
                {"observation_type": "egfr", "numeric_value": 48.5, "is_missing": False, "unit": "mL/min/1.73m2"},
                {"observation_type": "systolic_bp", "numeric_value": 138, "is_missing": False, "unit": "mmHg"},
            ],
        },
        headers=_csrf(client),
    )
    assert bulk_ok.status_code == 201
    saved = bulk_ok.json()
    assert len(saved) == 3
    assert saved[0]["observed_at"].startswith("2026-12-15T09:00:00")

    # Duplicate type in same batch rejected (422)
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations/bulk",
            json={
                "observed_at": "2026-12-16T09:00:00Z",
                "entries": [
                    {"observation_type": "egfr", "numeric_value": 50.0, "is_missing": False, "unit": "mL/min/1.73m2"},
                    {"observation_type": "egfr", "numeric_value": 51.0, "is_missing": False, "unit": "mL/min/1.73m2"},
                ],
            },
            headers=_csrf(client),
        ).status_code
        == 422
    )

    # Collision on second entry rolls back entire batch (atomic)
    conflict = client.post(
        f"/api/v1/patients/{pid}/observations/bulk",
        json={
            "observed_at": ist_ts,
            "entries": [
                {"observation_type": "bmi", "numeric_value": 24.5, "is_missing": False, "unit": "kg/m2"},
                {"observation_type": "egfr", "numeric_value": 49.0, "is_missing": False, "unit": "mL/min/1.73m2"},
            ],
        },
        headers=_csrf(client),
    )
    assert conflict.status_code == 409
    with session_scope(factory) as session:
        cnt = session.scalar(
            select(func.count())
            .select_from(ClinicalObservation)
            .where(ClinicalObservation.patient_id == pid)
        )
        assert cnt == 3


def test_auto_patient_code_concurrent_registration_and_mandatory_fields(ref_env):
    client: TestClient = ref_env["client"]
    factory = ref_env["factory"]
    _login(client)

    # Mandatory field rejections
    for bad in [
        {"display_name": "   ", "synthetic_age_years": 40, "synthetic_sex": "FEMALE"},
        {"display_name": "Valid Name", "synthetic_sex": "FEMALE"},
        {"display_name": "Valid Name", "synthetic_age_years": 40},
    ]:
        assert client.post("/api/v1/patients", json=bad, headers=_csrf(client)).status_code == 422

    # Concurrent automatic code generation with identical names allowed
    cookies = dict(client.cookies)
    headers = _csrf(client)

    def reg_once(_i: int) -> tuple[int, str]:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            r = c.post(
                "/api/v1/patients",
                json={"display_name": "Same Synthetic Name", "synthetic_age_years": 52, "synthetic_sex": "OTHER"},
                headers=headers,
            )
            return r.status_code, r.json().get("patient_code", "")

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(reg_once, range(4)))

    assert [s for s, _ in results] == [201, 201, 201, 201]
    codes = {c for _, c in results}
    assert len(codes) == 4
    assert all(c.startswith("SYN-") for c in codes)
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Patient)) == 4


def test_refinement_pdf_redesign_with_converted_units(ref_env):
    client: TestClient = ref_env["client"]
    _login(client)

    p = client.post(
        "/api/v1/patients",
        json={"display_name": "PDF Redesign Patient", "synthetic_age_years": 64, "synthetic_sex": "MALE"},
        headers=_csrf(client),
    ).json()
    obs = client.post(
        f"/api/v1/patients/{p['id']}/observations/bulk",
        json={
            "observed_at": "2026-12-10T09:00:00Z",
            "entries": [
                {"observation_type": "serum_creatinine", "numeric_value": 132.6, "is_missing": False, "unit": "µmol/L"},
                {"observation_type": "uacr", "numeric_value": None, "is_missing": True, "unit": "mg/g"},
            ],
        },
        headers=_csrf(client),
    ).json()

    aid = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": p["id"],
            "assessment_cutoff_at": "2026-12-10T10:00:00Z",
            "selected_observation_ids": [o["id"] for o in obs],
        },
        headers=_csrf(client),
    ).json()["id"]
    assert client.post(f"/api/v1/assessments/{aid}/validate", headers=_csrf(client)).status_code == 200
    assert client.post(f"/api/v1/assessments/{aid}/submit", headers=_csrf(client)).status_code == 200

    rep = client.post(f"/api/v1/assessments/{aid}/reports", headers=_csrf(client)).json()
    dl = client.get(f"/api/v1/reports/{rep['id']}/download")
    assert dl.status_code == 200
    reader = PdfReader(BytesIO(dl.content))
    txt = " ".join(" ".join((pg.extract_text() or "").split()) for pg in reader.pages)
    assert "Jatayuu-CKD" in txt
    assert "CKD Assessment Report" in txt
    assert "1.50 (entered: 132.6 µmol/L)" in txt
    assert "Not recorded" in txt
    assert "Awaiting model" not in txt
    assert "IST" in txt
    assert "synthetic research records" in txt
