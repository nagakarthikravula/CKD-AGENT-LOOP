from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.cli.create_admin import provision_admin
from app.core.clinical_catalog import CLINICAL_PARAMETERS
from app.core.rate_limit import auth_rate_limiter
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import (
    Assessment,
    AssessmentReport,
    AuditEvent,
    ClinicalObservation,
    Patient,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("jatayuu_csrf_token")
    return {"X-CSRF-Token": token} if token else {}


@pytest.fixture()
def ref2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    auth_rate_limiter.reset()
    db_path = tmp_path / "ref2_test.db"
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
        provision_admin(
            session,
            email="admin-ref2@jatayuu.local",
            display_name="Ref2 Admin",
            password="Ref2AdminPassword!2026",
        )

    def _override_db():
        with session_scope(factory) as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            yield {"client": client, "factory": factory, "report_dir": report_dir}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _register_and_approve_staff(client: TestClient, email: str, name: str, password: str) -> str:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg.status_code == 201, reg.text
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin-ref2@jatayuu.local", "password": "Ref2AdminPassword!2026"},
    )
    reqs = client.get("/api/v1/admin/staff/requests?status=PENDING").json()["items"]
    req_id = next(r["id"] for r in reqs if r["email"] == email)
    user_id = next(r["requesting_user_id"] for r in reqs if r["email"] == email)
    app_res = client.post(
        f"/api/v1/admin/staff/requests/{req_id}/approve",
        headers=_csrf_headers(client),
    )
    assert app_res.status_code == 200
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    return user_id


def test_ref2_registration_completeness_incomplete_and_resume(ref2_env: dict[str, Any]) -> None:
    client: TestClient = ref2_env["client"]
    _register_and_approve_staff(client, "reg-staff@jatayuu.local", "Reg Staff", "RegStaffPass!2026")
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "reg-staff@jatayuu.local", "password": "RegStaffPass!2026"},
        ).status_code
        == 200
    )

    obs_ts = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()

    # Complete registration rejected if baseline measurements missing.
    bad = client.post(
        "/api/v1/patients",
        json={
            "display_name": "Incomplete Candidate",
            "synthetic_age_years": 55,
            "synthetic_sex": "FEMALE",
            "diabetes_history": "YES",
            "hypertension_history": "UNKNOWN",
            "registration_mode": "COMPLETE",
            "observed_at": obs_ts,
            "observations": [
                {"observation_type": "serum_creatinine", "numeric_value": 1.2, "unit": "mg/dL"}
            ],
        },
        headers=_csrf_headers(client),
    )
    assert bad.status_code == 422

    # Save incomplete registration safely with partial observations and UNKNOWN preserved.
    inc = client.post(
        "/api/v1/patients",
        json={
            "display_name": "Incomplete Patient",
            "synthetic_age_years": 55,
            "synthetic_sex": "FEMALE",
            "diabetes_history": "YES",
            "hypertension_history": "UNKNOWN",
            "registration_mode": "INCOMPLETE",
            "observed_at": obs_ts,
            "observations": [
                {"observation_type": "serum_creatinine", "numeric_value": 106.08, "unit": "µmol/L"}
            ],
        },
        headers=_csrf_headers(client),
    )
    assert inc.status_code == 201, inc.text
    p = inc.json()
    assert p["patient_code"].startswith("SYN-")
    assert p["registration_status"] == "INCOMPLETE"
    assert p["diabetes_history"] == "YES"
    assert p["hypertension_history"] == "UNKNOWN"
    assert set(p["missing_registration_fields"]) == {"systolic_bp", "diastolic_bp"}

    # Resume and complete without duplicating existing serum_creatinine.
    res = client.patch(
        f"/api/v1/patients/{p['id']}/complete-registration",
        json={
            "observed_at": obs_ts,
            "observations": [
                {"observation_type": "systolic_bp", "numeric_value": 134, "unit": "mmHg"},
                {"observation_type": "diastolic_bp", "numeric_value": 84, "unit": "mmHg"},
            ],
        },
        headers=_csrf_headers(client),
    )
    assert res.status_code == 200, res.text
    done = res.json()
    assert done["registration_status"] == "COMPLETE"
    assert done["missing_registration_fields"] == []

    obs_list = client.get(f"/api/v1/patients/{p['id']}/observations").json()["items"]
    assert len(obs_list) == 3


def test_ref2_staff_archival_preserves_all_clinical_records_and_attribution(
    ref2_env: dict[str, Any],
) -> None:
    client: TestClient = ref2_env["client"]
    factory = ref2_env["factory"]
    staff1_id = _register_and_approve_staff(
        client, "staff1@jatayuu.local", "Primary Staff", "PrimaryPass!2026"
    )
    _register_and_approve_staff(
        client, "staff2@jatayuu.local", "Peer Staff", "PeerStaffPass!2026"
    )

    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "staff1@jatayuu.local", "password": "PrimaryPass!2026"},
        ).status_code
        == 200
    )

    obs_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    pat = client.post(
        "/api/v1/patients",
        json={
            "display_name": "Retention Patient",
            "synthetic_age_years": 61,
            "synthetic_sex": "MALE",
            "diabetes_history": "NO",
            "hypertension_history": "YES",
            "registration_mode": "COMPLETE",
            "observed_at": obs_ts,
            "observations": [
                {"observation_type": "serum_creatinine", "numeric_value": 1.6, "unit": "mg/dL"},
                {"observation_type": "systolic_bp", "numeric_value": 142, "unit": "mmHg"},
                {"observation_type": "diastolic_bp", "numeric_value": 88, "unit": "mmHg"},
            ],
        },
        headers=_csrf_headers(client),
    ).json()
    obs_ids = [o["id"] for o in client.get(f"/api/v1/patients/{pat['id']}/observations").json()["items"]]
    asmt = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": pat["id"],
            "assessment_cutoff_at": obs_ts,
            "clinical_notes": "Preservation test assessment",
            "selected_observation_ids": obs_ids,
        },
        headers=_csrf_headers(client),
    ).json()
    assert (
        client.post(f"/api/v1/assessments/{asmt['id']}/validate", headers=_csrf_headers(client)).status_code
        == 200
    )
    assert (
        client.post(f"/api/v1/assessments/{asmt['id']}/submit", headers=_csrf_headers(client)).status_code
        == 200
    )
    rep = client.post(
        f"/api/v1/assessments/{asmt['id']}/reports",
        json={"report_type": "SYNTHETIC_ASSESSMENT_SUMMARY"},
        headers=_csrf_headers(client),
    ).json()
    pdf_before = client.get(f"/api/v1/reports/{rep['id']}/download").content
    pdf_sha_before = hashlib.sha256(pdf_before).hexdigest()
    assert pdf_sha_before == rep["content_sha256"]

    with session_scope(factory) as session:
        p_row = session.get(Patient, pat["id"])
        a_row = session.get(Assessment, asmt["id"])
        r_row = session.get(AssessmentReport, rep["id"])
        assert p_row is not None and a_row is not None and r_row is not None
        snap_before = a_row.input_snapshot_json
        obs_count_before = session.query(ClinicalObservation).filter_by(patient_id=pat["id"]).count()
        audit_before = session.query(AuditEvent).count()

    # Keep staff1 cookies to verify session revocation after archival.
    staff1_cookies = dict(client.cookies)

    # Admin archives staff1.
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin-ref2@jatayuu.local", "password": "Ref2AdminPassword!2026"},
    )
    arch = client.post(
        f"/api/v1/admin/staff/{staff1_id}/archive",
        headers=_csrf_headers(client),
    )
    assert arch.status_code == 200
    assert arch.json()["account_status"] == "ARCHIVED"
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))

    # Archived staff cannot use old session or log in again.
    client.cookies.clear()
    for k, v in staff1_cookies.items():
        client.cookies.set(k, v)
    assert client.get("/api/v1/auth/me").status_code in (401, 403)
    client.cookies.clear()
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "staff1@jatayuu.local", "password": "PrimaryPass!2026"},
        ).status_code
        in (401, 403)
    )

    # Verify all clinical records & attribution preserved in DB.
    with session_scope(factory) as session:
        p_after = session.get(Patient, pat["id"])
        a_after = session.get(Assessment, asmt["id"])
        r_after = session.get(AssessmentReport, rep["id"])
        assert p_after is not None and p_after.created_by_user_id == staff1_id
        assert a_after is not None and a_after.created_by_user_id == staff1_id
        assert a_after.submitted_by_user_id == staff1_id
        assert a_after.input_snapshot_json == snap_before
        assert r_after is not None and r_after.generated_by_user_id == staff1_id
        assert session.query(ClinicalObservation).filter_by(patient_id=pat["id"]).count() == obs_count_before
        assert session.query(AuditEvent).count() >= audit_before + 1

    # Peer staff can still read patient & download identical PDF.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "staff2@jatayuu.local", "password": "PeerStaffPass!2026"},
        ).status_code
        == 200
    )
    assert client.get(f"/api/v1/patients/{pat['id']}").status_code == 200
    pdf_after = client.get(f"/api/v1/reports/{rep['id']}/download").content
    assert hashlib.sha256(pdf_after).hexdigest() == pdf_sha_before

    # Re-enabling staff1 does not duplicate or alter historical records.
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin-ref2@jatayuu.local", "password": "Ref2AdminPassword!2026"},
    )
    assert (
        client.post(f"/api/v1/admin/staff/{staff1_id}/enable", headers=_csrf_headers(client)).status_code
        == 200
    )
    with session_scope(factory) as session:
        assert session.query(ClinicalObservation).filter_by(patient_id=pat["id"]).count() == obs_count_before


def test_ref2_patient_activity_thresholds_and_manual_controls(ref2_env: dict[str, Any]) -> None:
    client: TestClient = ref2_env["client"]
    factory = ref2_env["factory"]
    _register_and_approve_staff(client, "act-staff@jatayuu.local", "Act Staff", "ActStaffPass!2026")
    client.post(
        "/api/v1/auth/login",
        json={"email": "act-staff@jatayuu.local", "password": "ActStaffPass!2026"},
    )

    pat = client.post(
        "/api/v1/patients",
        json={
            "display_name": "Activity Patient",
            "synthetic_age_years": 50,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf_headers(client),
    ).json()
    assert pat["operational_status"] == "ACTIVE"
    assert pat["inactivity_review_required"] is False

    # Boundary checks: 89d, 90d, 91d.
    now = datetime.now(timezone.utc)
    for delta_days, expected_flag in [(89, False), (90, False), (91, True)]:
        with session_scope(factory) as session:
            row = session.get(Patient, pat["id"])
            assert row is not None
            row.last_meaningful_activity_at = now - timedelta(days=delta_days)
        fetched = client.get(f"/api/v1/patients/{pat['id']}").json()
        assert fetched["inactivity_review_required"] is expected_flag

    # Entering an old historical observation (120 days ago) must NOT reset activity to today.
    old_obs = client.post(
        f"/api/v1/patients/{pat['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": (now - timedelta(days=120)).isoformat(),
            "numeric_value": 55.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    )
    assert old_obs.status_code == 201
    assert client.get(f"/api/v1/patients/{pat['id']}").json()["inactivity_review_required"] is True

    # Confirm continued monitoring clears review flag.
    conf = client.post(
        f"/api/v1/patients/{pat['id']}/status",
        json={"action": "confirm_monitoring", "reason": "Follow-up scheduled"},
        headers=_csrf_headers(client),
    )
    assert conf.status_code == 200
    assert conf.json()["inactivity_review_required"] is False

    # Manual mark_inactive -> reactivate -> archive -> restore.
    inact = client.post(
        f"/api/v1/patients/{pat['id']}/status",
        json={"action": "mark_inactive", "reason": "Transferred temporarily"},
        headers=_csrf_headers(client),
    )
    assert inact.status_code == 200
    assert inact.json()["operational_status"] == "INACTIVE"
    assert inact.json()["status_source"] == "MANUAL"

    react = client.post(
        f"/api/v1/patients/{pat['id']}/status",
        json={"action": "reactivate", "reason": "Returned for follow-up"},
        headers=_csrf_headers(client),
    )
    assert react.status_code == 200
    assert react.json()["operational_status"] == "ACTIVE"

    # Admin updates inactivity review period to 30 days.
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin-ref2@jatayuu.local", "password": "Ref2AdminPassword!2026"},
    )
    pol = client.patch(
        "/api/v1/admin/settings",
        json={"inactivity_review_days": 30},
        headers=_csrf_headers(client),
    )
    assert pol.status_code == 200
    assert pol.json()["patient_inactivity_review_days"] == 30


def test_ref2_assessment_and_report_non_destructive_archive(ref2_env: dict[str, Any]) -> None:
    client: TestClient = ref2_env["client"]
    _register_and_approve_staff(client, "arch-staff@jatayuu.local", "Arch Staff", "ArchStaffPass!2026")
    client.post(
        "/api/v1/auth/login",
        json={"email": "arch-staff@jatayuu.local", "password": "ArchStaffPass!2026"},
    )
    pat = client.post(
        "/api/v1/patients",
        json={"display_name": "Archive Flow Patient", "synthetic_age_years": 48, "synthetic_sex": "FEMALE"},
        headers=_csrf_headers(client),
    ).json()
    obs = client.post(
        f"/api/v1/patients/{pat['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-12-20T06:00:00Z",
            "numeric_value": 49.0,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    ).json()
    asmt = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": pat["id"],
            "assessment_cutoff_at": "2026-12-20T06:00:00Z",
            "selected_observation_ids": [obs["id"]],
        },
        headers=_csrf_headers(client),
    ).json()
    client.post(f"/api/v1/assessments/{asmt['id']}/validate", headers=_csrf_headers(client))
    sub = client.post(f"/api/v1/assessments/{asmt['id']}/submit", headers=_csrf_headers(client)).json()
    rep = client.post(
        f"/api/v1/assessments/{asmt['id']}/reports",
        json={"report_type": "SYNTHETIC_ASSESSMENT_SUMMARY"},
        headers=_csrf_headers(client),
    ).json()

    # Archive assessment & report non-destructively.
    assert client.post(f"/api/v1/assessments/{asmt['id']}/archive", headers=_csrf_headers(client)).status_code == 200
    assert client.get("/api/v1/assessments").json()["total"] == 0
    only_arch = client.get("/api/v1/assessments?archived=only").json()
    assert only_arch["total"] == 1 and only_arch["items"][0]["input_snapshot"] == sub["input_snapshot"]
    assert client.post(f"/api/v1/assessments/{asmt['id']}/restore", headers=_csrf_headers(client)).status_code == 200
    assert client.get("/api/v1/assessments").json()["total"] == 1

    assert client.post(f"/api/v1/reports/{rep['id']}/archive", headers=_csrf_headers(client)).status_code == 200
    assert client.get("/api/v1/reports").json()["total"] == 0
    arch_reps = client.get("/api/v1/reports?archived=only").json()
    assert arch_reps["total"] == 1 and arch_reps["items"][0]["content_sha256"] == rep["content_sha256"]
    assert client.post(f"/api/v1/reports/{rep['id']}/restore", headers=_csrf_headers(client)).status_code == 200
    assert client.get("/api/v1/reports").json()["total"] == 1


def test_ref_q02_all_unit_conversion_test_vectors() -> None:
    vectors = [
        ("serum_creatinine", "µmol/L", 132.6, 1.50),
        ("blood_urea_nitrogen", "mmol/L", 7.14, 20.0),
        ("uric_acid", "µmol/L", 356.88, 6.0),
        ("uacr", "mg/mmol", 10.0, 88.4),
        ("serum_albumin", "g/L", 38.0, 3.8),
        ("blood_glucose", "mmol/L", 6.0, 108.11),
        ("hba1c", "mmol/mol", 53.0, 7.0),
        ("potassium", "mmol/L", 4.5, 4.5),
        ("sodium", "mmol/L", 140.0, 140.0),
    ]
    for param, alt_unit, alt_val, expected_canon in vectors:
        spec = CLINICAL_PARAMETERS[param]
        conv = spec.conversions[alt_unit]
        canon = conv.to_canonical(alt_val)
        assert abs(canon - expected_canon) < 0.05, (param, canon, expected_canon)
        back = conv.from_canonical(canon)
        assert abs(back - alt_val) < 0.05, (param, back, alt_val)
