from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest
from sqlalchemy import func, select

from app.cli.create_admin import provision_admin
from app.core.config import settings
from app.core.exceptions import ApiError
from app.core.rate_limit import auth_rate_limiter
from app.core.security import hash_password
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import (
    AssessmentReport,
    AuditEvent,
    Explanation,
    Prediction,
    User,
)
from app.services.report_service import _resolve_safe_report_path


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def report_env(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "report_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    storage_dir = tmp_path / "reports_store"
    storage_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "report_storage_dir", str(storage_dir))

    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)

    with session_scope(factory) as session:
        provision_admin(
            session,
            email="rep.admin@jatayuu.org",
            display_name="Rep Admin",
            password="AdminStrong!Password1",
        )
        staff = User(
            email="rep.staff@hospital.org",
            display_name="Dr. Rep Staff",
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
                "storage_dir": storage_dir,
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
        json={"email": "rep.staff@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert res.status_code == 200


def _login_admin(client: TestClient) -> None:
    res = client.post(
        "/api/v1/auth/login",
        json={"email": "rep.admin@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    assert res.status_code == 200


def _create_submitted_assessment(
    client: TestClient,
    *,
    patient_code: str = "SYN-REP-0001",
    display_name: str = "Synthetic Report Patient",
    notes: str = "Standard synthetic assessment notes",
    obs_count: int = 2,
) -> tuple[str, str]:
    p = client.post(
        "/api/v1/patients",
        json={
            "patient_code": patient_code,
            "display_name": display_name,
            "synthetic_age_years": 57,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf_headers(client),
    ).json()
    pid = p["id"]

    obs_ids: list[str] = []
    base = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    for idx in range(obs_count):
        is_missing = idx == 1
        obs = client.post(
            f"/api/v1/patients/{pid}/observations",
            json={
                "observation_type": "serum_creatinine" if idx % 2 == 0 else "uacr",
                "observed_at": (base + timedelta(days=idx)).isoformat(),
                "numeric_value": None if is_missing else round(1.25 + idx * 0.05, 2),
                "is_missing": is_missing,
                "unit": "mg/dL" if idx % 2 == 0 else "mg/g",
            },
            headers=_csrf_headers(client),
        ).json()
        obs_ids.append(obs["id"])

    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": pid,
            "assessment_cutoff_at": "2026-12-10T10:00:00Z",
            "clinical_notes": notes,
            "selected_observation_ids": obs_ids,
        },
        headers=_csrf_headers(client),
    ).json()
    aid = draft["id"]
    assert (
        client.post(
            f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client)
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/assessments/{aid}/submit", headers=_csrf_headers(client)
        ).status_code
        == 200
    )
    return pid, aid


def test_assessment_results_snapshot_integrity_and_inactive_explanations(report_env):
    client: TestClient = report_env["client"]
    factory = report_env["factory"]
    _login_staff(client)

    pid, aid = _create_submitted_assessment(client)

    # Create an unsubmitted draft to verify draft result/explanation states.
    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": pid,
            "assessment_cutoff_at": "2026-12-11T10:00:00Z",
            "selected_observation_ids": [],
        },
        headers=_csrf_headers(client),
    ).json()

    draft_res = client.get(f"/api/v1/assessments/{draft['id']}/results")
    assert draft_res.status_code == 200
    assert draft_res.json()["snapshot_available"] is False
    assert draft_res.json()["report_eligible"] is False

    draft_exp = client.get(f"/api/v1/assessments/{draft['id']}/explanations")
    assert draft_exp.status_code == 200
    assert draft_exp.json()["reason_code"] == "ASSESSMENT_NOT_SUBMITTED"
    assert draft_exp.json()["explanation_available"] is False

    # Mutate patient age and add a new observation AFTER assessment submission.
    client.patch(
        f"/api/v1/patients/{pid}",
        json={"synthetic_age_years": 99, "display_name": "Updated Later"},
        headers=_csrf_headers(client),
    )
    client.post(
        f"/api/v1/patients/{pid}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-12-15T10:00:00Z",
            "numeric_value": 44.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    )

    # Results must preserve original snapshot (age=57, 2 observations) while current_patient shows age=99.
    res = client.get(f"/api/v1/assessments/{aid}/results")
    assert res.status_code == 200
    body = res.json()
    assert body["snapshot_available"] is True
    assert body["report_eligible"] is True
    assert body["snapshot_patient"]["synthetic_age_years"] == 57
    assert len(body["snapshot_observations"]) == 2
    assert body["current_patient"]["synthetic_age_years"] == 99
    assert body["model_available"] is False
    assert body["prediction_executed"] is False
    assert body["explanation_available"] is False

    # Even if unexpected unapproved Prediction/Explanation rows exist, fail-closed API hides them.
    with session_scope(factory) as session:
        pred = Prediction(
            assessment_id=aid,
            model_identity="unexpected-unapproved",
            model_version="0.0.1",
            probability=0.42,
            prediction_horizon="12m",
            prediction_cutoff_at=datetime.now(timezone.utc),
            run_provenance="unexpected_test_row",
        )
        session.add(pred)
        session.flush()
        session.add(
            Explanation(
                prediction_id=pred.id,
                explanation_method="SHAP",
                feature_name="serum_creatinine",
                signed_contribution=0.2,
                contribution_scale="log-odds",
                explanation_version="0",
            )
        )

    exp = client.get(f"/api/v1/assessments/{aid}/explanations")
    assert exp.status_code == 200
    exp_body = exp.json()
    assert exp_body["reason_code"] == "MODEL_UNAVAILABLE"
    assert exp_body["prediction_executed"] is False
    assert exp_body["explanation_available"] is False
    assert exp_body["predicted_outcome"] is None
    assert exp_body["feature_contributions"] is None


def test_pdf_generation_content_multipage_escaping_and_lifecycle(report_env):
    client: TestClient = report_env["client"]
    factory = report_env["factory"]
    storage_dir: Path = report_env["storage_dir"]
    _login_staff(client)

    # 1. Draft assessment cannot generate PDF report.
    pid, aid = _create_submitted_assessment(
        client,
        patient_code="SYN-PDF-0001",
        display_name="Synthetic <Unsafe & Name>",
        notes="Notes with <script>alert(1)</script> & special chars",
        obs_count=26,  # triggers multi-page PDF table
    )
    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": pid,
            "assessment_cutoff_at": "2026-12-12T10:00:00Z",
            "selected_observation_ids": [],
        },
        headers=_csrf_headers(client),
    ).json()
    assert (
        client.post(
            f"/api/v1/assessments/{draft['id']}/reports",
            headers=_csrf_headers(client),
        ).status_code
        == 409
    )

    # 2. Missing CSRF rejected.
    assert (
        client.post(f"/api/v1/assessments/{aid}/reports").status_code == 403
    )

    # 3. Generate valid multi-page PDF report.
    gen1 = client.post(
        f"/api/v1/assessments/{aid}/reports",
        headers=_csrf_headers(client),
    )
    assert gen1.status_code == 201
    rep1 = gen1.json()
    assert rep1["report_version"] == 1
    assert rep1["lifecycle_status"] == "GENERATED"
    assert rep1["content_size_bytes"] > 0
    rid = rep1["id"]

    # 4. Download & Preview headers, bytes, and pypdf text extraction.
    dl = client.get(f"/api/v1/reports/{rid}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/pdf"
    assert "attachment;" in dl.headers["content-disposition"]
    assert dl.headers["cache-control"] == "private, no-store"
    assert hashlib.sha256(dl.content).hexdigest() == rep1["content_sha256"]

    pv = client.get(f"/api/v1/reports/{rid}/preview")
    assert pv.status_code == 200
    assert "inline;" in pv.headers["content-disposition"]

    reader = PdfReader(BytesIO(dl.content))
    assert len(reader.pages) >= 2
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Jatayuu - CKD" in full_text
    assert "Synthetic Assessment Summary Report" in full_text
    assert rid in full_text
    assert aid in full_text
    assert "SYN-PDF-0001" in full_text
    assert "Not recorded" in full_text
    assert "Prediction not executed" in full_text
    assert "Model explanation unavailable" in full_text
    assert "SYNTHETIC DEVELOPMENT DATA" in full_text
    assert "NOT FOR CLINICAL USE" in full_text
    assert "Page 1 of" in full_text

    # 5. Regenerating creates immutable v2 without overwriting v1.
    gen2 = client.post(
        f"/api/v1/assessments/{aid}/reports",
        headers=_csrf_headers(client),
    )
    assert gen2.status_code == 201
    assert gen2.json()["report_version"] == 2

    # 6. Listing & filtering.
    listing = client.get(f"/api/v1/reports?search={rid[:8]}").json()
    assert listing["total"] == 1

    # 7. Corrupted file returns 409; missing file returns 404.
    pdf_path = storage_dir / f"{rid}.pdf"
    pdf_path.write_bytes(b"corrupted-bytes")
    assert client.get(f"/api/v1/reports/{rid}/download").status_code == 409

    pdf_path.unlink()
    assert client.get(f"/api/v1/reports/{rid}/download").status_code == 404

    # 8. Path traversal rejected in storage helper.
    with pytest.raises(ApiError):
        _resolve_safe_report_path(storage_dir, "../escape.pdf")

    # 9. Admin forbidden from clinical reports; disabled staff loses access.
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    _login_admin(client)
    assert client.get("/api/v1/reports").status_code == 403
    assert client.get(f"/api/v1/reports/{rep1['id']}").status_code == 403
    assert client.get(f"/api/v1/assessments/{aid}/results").status_code == 403

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Prediction)) == 0
        assert session.scalar(select(func.count()).select_from(Explanation)) == 0
        audit_types = set(session.scalars(select(AuditEvent.event_type)).all())
        assert {
            "REPORT_GENERATED",
            "REPORT_DOWNLOADED",
            "REPORT_PREVIEWED",
            "REPORT_INTEGRITY_MISMATCH",
            "REPORT_ACCESS_FAILED",
        }.issubset(audit_types)


def test_concurrent_submission_and_report_generation_safety(report_env):
    client: TestClient = report_env["client"]
    factory = report_env["factory"]
    _login_staff(client)

    p = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-CONC-0001",
            "display_name": "Concurrency Patient",
            "synthetic_age_years": 49,
            "synthetic_sex": "MALE",
        },
        headers=_csrf_headers(client),
    ).json()
    obs = client.post(
        f"/api/v1/patients/{p['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": "2026-12-01T09:00:00Z",
            "numeric_value": 55.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf_headers(client),
    ).json()
    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": p["id"],
            "assessment_cutoff_at": "2026-12-05T10:00:00Z",
            "selected_observation_ids": [obs["id"]],
        },
        headers=_csrf_headers(client),
    ).json()
    aid = draft["id"]
    client.post(f"/api/v1/assessments/{aid}/validate", headers=_csrf_headers(client))

    cookies = dict(client.cookies)
    headers = _csrf_headers(client)

    def submit_once() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.post(f"/api/v1/assessments/{aid}/submit", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: submit_once(), range(2)))

    assert sorted(statuses) == [200, 409]
    with session_scope(factory) as session:
        sub_events = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.entity_id == aid,
                AuditEvent.event_type == "ASSESSMENT_SUBMITTED",
            )
        )
        assert sub_events == 1

    # Sequential repeated report generation creates distinct immutable versions (1, 2).
    r1 = client.post(f"/api/v1/assessments/{aid}/reports", headers=headers)
    r2 = client.post(f"/api/v1/assessments/{aid}/reports", headers=headers)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["report_version"] == 1
    assert r2.json()["report_version"] == 2
    with session_scope(factory) as session:
        rep_count = session.scalar(
            select(func.count())
            .select_from(AssessmentReport)
            .where(AssessmentReport.assessment_id == aid)
        )
        assert rep_count == 2
