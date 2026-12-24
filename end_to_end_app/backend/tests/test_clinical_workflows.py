from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cli.create_admin import provision_admin
from app.core.config import settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import hash_password
from app.database.seed import seed_synthetic_development_data
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import (
    AuditEvent,
    Explanation,
    Prediction,
    User,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def clinical_env(tmp_path: Path):
    db_file = tmp_path / "clinical_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)

    with session_scope(factory) as session:
        provision_admin(
            session,
            email="clin.admin@jatayuu.org",
            display_name="Clin Admin",
            password="AdminStrong!Password1",
        )
        staff = User(
            email="clin.staff@hospital.org",
            display_name="Clin Staff",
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
            yield {
                "client": client,
                "factory": factory,
            }
    finally:
        auth_rate_limiter.reset()
        app.dependency_overrides.clear()
        engine.dispose()


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(settings.csrf_cookie_name)
    assert token
    return {settings.csrf_header_name: token}


def _login_staff(client: TestClient) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "clin.staff@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert res.status_code == 200


def _login_admin(client: TestClient) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "clin.admin@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    assert res.status_code == 200


def test_clinical_dashboard_auth_empty_and_seeded_counts(clinical_env):
    client: TestClient = clinical_env["client"]
    factory = clinical_env["factory"]

    # Anonymous rejected.
    assert client.get("/api/v1/clinical/dashboard").status_code == 401

    # Admin forbidden from clinical dashboard.
    _login_admin(client)
    assert client.get("/api/v1/clinical/dashboard").status_code == 403
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))

    # Approved staff sees empty DB counts cleanly.
    _login_staff(client)
    empty_res = client.get("/api/v1/clinical/dashboard")
    assert empty_res.status_code == 200
    empty_body = empty_res.json()
    assert empty_body["total_patients"] == 0
    assert empty_body["total_observations"] == 0
    assert empty_body["model_available"] is False
    assert empty_body["prediction_enabled"] is False
    assert empty_body["synthetic_only"] is True

    # Seed 20 synthetic patients + 320 observations -> dashboard reflects live counts.
    seed_synthetic_development_data(factory)
    seeded_res = client.get("/api/v1/clinical/dashboard")
    assert seeded_res.status_code == 200
    seeded_body = seeded_res.json()
    assert seeded_body["total_patients"] == 20
    assert seeded_body["active_patients"] == 20
    assert seeded_body["total_observations"] == 320
    assert seeded_body["model_available"] is False
    assert seeded_body["prediction_enabled"] is False


def test_patient_lifecycle_validation_pagination_and_rbac(clinical_env):
    client: TestClient = clinical_env["client"]
    factory = clinical_env["factory"]
    seed_synthetic_development_data(factory)

    # Admin cannot mutate patients.
    _login_admin(client)
    adm_create = client.post(
        "/api/v1/patients",
        json={"patient_code": "SYN-ADM-0001", "display_name": "Blocked Admin"},
        headers=_csrf_headers(client),
    )
    assert adm_create.status_code == 403
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))

    _login_staff(client)

    # Missing CSRF rejected.
    assert (
        client.post(
            "/api/v1/patients",
            json={"patient_code": "SYN-NEW-0001", "display_name": "No CSRF"},
        ).status_code
        == 403
    )

    # Invalid input / extra field / duplicate rejected.
    assert (
        client.post(
            "/api/v1/patients",
            json={"patient_code": "SYN-NEW-0001", "display_name": "A", "extra": 1},
            headers=_csrf_headers(client),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/patients",
            json={
                "patient_code": "SYN-CKD-0001",
                "display_name": "Duplicate Seed",
                "synthetic_age_years": 50,
                "synthetic_sex": "MALE",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )

    # Valid registration.
    created = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "syn-new-0001",
            "display_name": "Synthetic New Patient",
            "synthetic_age_years": 54,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf_headers(client),
    )
    assert created.status_code == 201
    patient = created.json()
    assert patient["patient_code"] == "SYN-NEW-0001"
    assert patient["is_synthetic"] is True
    assert patient["is_active"] is True
    pid = patient["id"]

    # Pagination & search.
    page1 = client.get("/api/v1/patients?limit=5&offset=0").json()
    assert page1["total"] == 21
    assert len(page1["items"]) == 5

    search = client.get("/api/v1/patients?search=SYN-NEW-0001").json()
    assert search["total"] == 1
    assert search["items"][0]["id"] == pid

    # Update demographics.
    updated = client.patch(
        f"/api/v1/patients/{pid}",
        json={"synthetic_age_years": 55},
        headers=_csrf_headers(client),
    )
    assert updated.status_code == 200
    assert updated.json()["synthetic_age_years"] == 55

    # Summary & missing patient 404.
    assert client.get(f"/api/v1/patients/{pid}/summary").status_code == 200
    assert client.get("/api/v1/patients/non-existent-id").status_code == 404

    # Archive, verify archived restrictions, and restore.
    archived = client.post(
        f"/api/v1/patients/{pid}/archive",
        headers=_csrf_headers(client),
    )
    assert archived.status_code == 200
    assert archived.json()["is_active"] is False

    # Repeated archive & edit while archived rejected.
    assert (
        client.post(
            f"/api/v1/patients/{pid}/archive", headers=_csrf_headers(client)
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/patients/{pid}",
            json={"display_name": "Blocked Edit"},
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )

    restored = client.post(
        f"/api/v1/patients/{pid}/restore",
        headers=_csrf_headers(client),
    )
    assert restored.status_code == 200
    assert restored.json()["is_active"] is True


def test_observations_validation_trends_and_archived_guard(clinical_env):
    client: TestClient = clinical_env["client"]
    _login_staff(client)

    p_res = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-OBS-1001",
            "display_name": "Observation Test Patient",
            "synthetic_age_years": 61,
            "synthetic_sex": "MALE",
        },
        headers=_csrf_headers(client),
    )
    pid = p_res.json()["id"]

    # Reject negative, wrong unit, unsupported type, empty non-missing.
    for bad_payload in [
        {
            "observation_type": "serum_creatinine",
            "observed_at": "2026-11-01T09:00:00Z",
            "numeric_value": -1.2,
            "is_missing": False,
            "unit": "mg/dL",
        },
        {
            "observation_type": "serum_creatinine",
            "observed_at": "2026-11-01T09:00:00Z",
            "numeric_value": 1.2,
            "is_missing": False,
            "unit": "mmol/L",
        },
        {
            "observation_type": "unknown_biomarker",
            "observed_at": "2026-11-01T09:00:00Z",
            "numeric_value": 1.2,
            "is_missing": False,
            "unit": "mg/dL",
        },
        {
            "observation_type": "serum_creatinine",
            "observed_at": "2026-11-01T09:00:00Z",
            "numeric_value": None,
            "is_missing": False,
            "unit": "mg/dL",
        },
    ]:
        assert (
            client.post(
                f"/api/v1/patients/{pid}/observations",
                json=bad_payload,
                headers=_csrf_headers(client),
            ).status_code
            == 422
        )

    # Create 2 valid observations + 1 explicit missing observation.
    o1 = client.post(
        f"/api/v1/patients/{pid}/observations",
        json={
            "observation_type": "serum_creatinine",
            "observed_at": "2026-10-01T09:00:00Z",
            "numeric_value": 1.35,
            "is_missing": False,
            "unit": "mg/dL",
        },
        headers=_csrf_headers(client),
    )
    assert o1.status_code == 201

    # Duplicate timestamp rejected.
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "serum_creatinine",
                "observed_at": "2026-10-01T09:00:00Z",
                "numeric_value": 1.4,
                "is_missing": False,
                "unit": "mg/dL",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )

    o2 = client.post(
        f"/api/v1/patients/{pid}/observations",
        json={
            "observation_type": "serum_creatinine",
            "observed_at": "2026-11-01T09:00:00Z",
            "numeric_value": None,
            "is_missing": True,
            "unit": "mg/dL",
        },
        headers=_csrf_headers(client),
    )
    assert o2.status_code == 201

    # Trends preserve chronological order and keep missing value as None (not 0).
    trends = client.get(
        f"/api/v1/patients/{pid}/trends?observation_type=serum_creatinine"
    )
    assert trends.status_code == 200
    series = trends.json()["series"][0]
    assert len(series["points"]) == 2
    assert series["points"][0]["numeric_value"] == 1.35
    assert series["points"][1]["is_missing"] is True
    assert series["points"][1]["numeric_value"] is None
    assert series["latest_value"] == 1.35

    # Archived patient rejects new observations while preserving historical records.
    client.post(f"/api/v1/patients/{pid}/archive", headers=_csrf_headers(client))
    assert (
        client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "egfr",
                "observed_at": "2026-12-01T09:00:00Z",
                "numeric_value": 55.0,
                "is_missing": False,
                "unit": "mL/min/1.73m2",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )
    assert client.get(f"/api/v1/patients/{pid}/observations").json()["total"] == 2


def test_assessment_workflow_immutability_and_no_prediction_created(clinical_env):
    client: TestClient = clinical_env["client"]
    factory = clinical_env["factory"]
    _login_staff(client)

    p1 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-ASM-0001",
            "display_name": "Assessment Patient 1",
            "synthetic_age_years": 58,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf_headers(client),
    ).json()
    p2 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-ASM-0002",
            "display_name": "Assessment Patient 2",
            "synthetic_age_years": 62,
            "synthetic_sex": "MALE",
        },
        headers=_csrf_headers(client),
    ).json()

    obs_p1 = client.post(
        f"/api/v1/patients/{p1['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-11-15T10:00:00Z",
            "numeric_value": 52.4,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    ).json()
    obs_p2 = client.post(
        f"/api/v1/patients/{p2['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-11-15T10:00:00Z",
            "numeric_value": 64.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    ).json()

    # Cross-patient observation rejected.
    assert (
        client.post(
            "/api/v1/assessments",
            json={
                "patient_id": p1["id"],
                "assessment_cutoff_at": "2026-11-20T12:00:00Z",
                "selected_observation_ids": [obs_p2["id"]],
            },
            headers=_csrf_headers(client),
        ).status_code
        == 422
    )

    # Create draft without observations -> validation fails until observation selected.
    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": p1["id"],
            "assessment_cutoff_at": "2026-11-20T12:00:00Z",
            "clinical_notes": "Initial intake note",
            "selected_observation_ids": [],
        },
        headers=_csrf_headers(client),
    )
    assert draft.status_code == 201
    aid = draft.json()["id"]
    assert draft.json()["assessment_status"] == "DRAFT"

    assert (
        client.post(
            f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client)
        ).status_code
        == 422
    )

    # Incomplete demographics on p2 fail validation too.
    with session_scope(factory) as session:
        from app.models.entities import Patient as PatientEntity
        p2_row = session.get(PatientEntity, p2["id"])
        assert p2_row is not None
        p2_row.synthetic_age_years = None
    draft_p2 = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": p2["id"],
            "assessment_cutoff_at": "2026-11-20T12:00:00Z",
            "selected_observation_ids": [obs_p2["id"]],
        },
        headers=_csrf_headers(client),
    ).json()
    assert (
        client.post(
            f"/api/v1/assessments/{draft_p2['id']}/validate",
            headers=_csrf_headers(client),
        ).status_code
        == 422
    )
    # Cancel draft_p2 and confirm cancelled draft cannot be submitted.
    assert (
        client.post(
            f"/api/v1/assessments/{draft_p2['id']}/cancel",
            headers=_csrf_headers(client),
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/assessments/{draft_p2['id']}/submit",
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )

    # Update p1 draft with observation, validate, and submit.
    patched = client.patch(
        f"/api/v1/assessments/{aid}",
        json={"selected_observation_ids": [obs_p1["id"]]},
        headers=_csrf_headers(client),
    )
    assert patched.status_code == 200

    validated = client.post(
        f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client)
    )
    assert validated.status_code == 200
    assert validated.json()["assessment_status"] == "VALIDATED"
    assert validated.json()["input_snapshot"]["observations"][0]["id"] == obs_p1["id"]

    submitted = client.post(
        f"/api/v1/assessments/{aid}/submit", headers=_csrf_headers(client)
    )
    assert submitted.status_code == 200
    sub_body = submitted.json()
    assert sub_body["assessment_status"] == "SUBMITTED_AWAITING_MODEL"
    assert sub_body["prediction_status"] == "NOT_EXECUTED"
    assert sub_body["prediction_executed"] is False
    assert sub_body["model_available"] is False

    # Finalized assessment is immutable and cannot be re-submitted.
    assert (
        client.patch(
            f"/api/v1/assessments/{aid}",
            json={"clinical_notes": "Tamper"},
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/assessments/{aid}/submit", headers=_csrf_headers(client)
        ).status_code
        == 409
    )

    # Zero predictions or explanations created; model remains 503.
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Prediction)) == 0
        assert session.scalar(select(func.count()).select_from(Explanation)) == 0
        audit_types = set(session.scalars(select(AuditEvent.event_type)).all())
        assert {
            "PATIENT_CREATED",
            "OBSERVATION_CREATED",
            "ASSESSMENT_CREATED",
            "ASSESSMENT_UPDATED",
            "ASSESSMENT_VALIDATED",
            "ASSESSMENT_SUBMITTED",
            "ASSESSMENT_CANCELLED",
        }.issubset(audit_types)

    assert client.get("/api/v1/models/approved").status_code == 503


def test_assessment_stale_snapshot_archived_submit_and_status_injection_guards(clinical_env):
    client: TestClient = clinical_env["client"]
    _login_staff(client)

    patient = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-SM-0001",
            "display_name": "State Machine Patient",
            "synthetic_age_years": 62,
            "synthetic_sex": "MALE",
        },
        headers=_csrf_headers(client),
    ).json()

    obs1 = client.post(
        f"/api/v1/patients/{patient['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-11-10T09:00:00Z",
            "numeric_value": 48.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    ).json()

    # Client cannot inject assessment_status or prediction_status.
    bad_create = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": patient["id"],
            "assessment_cutoff_at": "2026-11-15T10:00:00Z",
            "selected_observation_ids": [obs1["id"]],
            "assessment_status": "READY_FOR_MODEL",
        },
        headers=_csrf_headers(client),
    )
    assert bad_create.status_code == 422

    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": patient["id"],
            "assessment_cutoff_at": "2026-11-15T10:00:00Z",
            "clinical_notes": "Initial",
            "selected_observation_ids": [obs1["id"]],
        },
        headers=_csrf_headers(client),
    ).json()
    aid = draft["id"]

    # Validate -> VALIDATED with snapshot; editing resets to DRAFT and clears stale snapshot.
    val1 = client.post(f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client)).json()
    assert val1["assessment_status"] == "VALIDATED"
    assert val1["input_snapshot"] is not None

    edited = client.patch(
        f"/api/v1/assessments/{aid}",
        json={"clinical_notes": "Updated after validation"},
        headers=_csrf_headers(client),
    ).json()
    assert edited["assessment_status"] == "DRAFT"
    assert edited["input_snapshot"] is None

    # Re-validate, then archive patient before submit -> submit must be rejected (409).
    val2 = client.post(f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client)).json()
    assert val2["assessment_status"] == "VALIDATED"
    assert val2["input_snapshot"]["clinical_notes"] == "Updated after validation"

    client.post(f"/api/v1/patients/{patient['id']}/archive", headers=_csrf_headers(client))
    blocked_sub = client.post(
        f"/api/v1/assessments/{aid}/submit", headers=_csrf_headers(client)
    )
    assert blocked_sub.status_code == 409
    assert blocked_sub.json()["error"]["code"] == "PATIENT_ARCHIVED"
