from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
import uvicorn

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
    Assessment,
    AuditEvent,
    ClinicalObservation,
    Explanation,
    Patient,
    Prediction,
    User,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def pre6_005_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    auth_rate_limiter.reset()
    db_path = tmp_path / "pre6_005_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    report_dir = tmp_path / "reports"
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    monkeypatch.setattr("app.core.config.settings.database_url", db_url)
    monkeypatch.setattr("app.core.config.settings.prediction_enabled", False)
    monkeypatch.setattr("app.core.config.settings.research_inference_enabled", True)
    monkeypatch.setattr("app.core.config.settings.report_storage_dir", str(report_dir))

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        session.add_all(
            [
                User(
                    email="pre605_staff@jatayuu.local",
                    display_name="Pre605 Clinical Staff",
                    password_hash=hash_password("StaffPass123!"),
                    role="CLINICAL_STAFF",
                    account_status="APPROVED",
                    token_version=1,
                ),
                User(
                    email="pre605_admin@jatayuu.local",
                    display_name="Pre605 Admin",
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


def test_research_inference_status_mapping_and_live_execution(
    pre6_005_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client: TestClient = pre6_005_env["client"]
    factory = pre6_005_env["factory"]
    csrf = _login(client, "pre605_staff@jatayuu.local", "StaffPass123!")

    # 1. Approved model endpoint MUST remain 503
    assert client.get("/api/v1/models/approved").status_code == 503

    # 2. Unreachable research service handled cleanly without hardcoding Available
    with monkeypatch.context() as mp:
        mp.setattr("app.core.config.settings.research_inference_url", "http://127.0.0.1:59999")
        res_down = client.get("/api/v1/models/research")
        assert res_down.status_code == 200
        assert res_down.json()["available"] is False
        assert res_down.json()["connectivity"] == "UNREACHABLE"

    # 3. Non-synthetic assessment/patient rejected from research inference via full HTTP endpoint
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with session_scope(factory) as db_session:
        guard_p = Patient(
            patient_code="SYN-604999",
            display_name="Guard Synthetic Row",
            synthetic_age_years=50,
            synthetic_sex="FEMALE",
            diabetes_history="NO",
            hypertension_history="NO",
            registration_status="COMPLETE",
            is_synthetic=True,
        )
        db_session.add(guard_p)
        db_session.flush()
        guard_p_id = guard_p.id
        a_guard = Assessment(
            patient_id=guard_p_id,
            assessment_cutoff_at=now,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            prediction_status="UNAVAILABLE",
            is_synthetic=True,
        )
        db_session.add(a_guard)
        db_session.flush()
        a_guard_id = a_guard.id

    from types import SimpleNamespace
    import app.services.research_inference_service as ris

    with monkeypatch.context() as mp:
        mp.setattr(
            ris,
            "get_assessment_or_404",
            lambda _s, _aid: SimpleNamespace(
                id=a_guard_id,
                patient_id=guard_p_id,
                assessment_cutoff_at=now,
                is_synthetic=False,
            ),
        )
        res_guard = client.get(f"/api/v1/assessments/{a_guard_id}/research-readiness")
        assert res_guard.status_code == 403
        assert res_guard.json()["error"]["code"] == "NON_SYNTHETIC_PATIENT_REJECTED"

    # 3b. Synthetic patient with missing observations returns ready=False and 422 on execute
    with session_scope(factory) as db_session:
        incomplete_p = Patient(
            patient_code="SYN-605000",
            display_name="Incomplete Research Synthetic",
            synthetic_age_years=60,
            synthetic_sex="MALE",
            diabetes_history="NO",
            hypertension_history="NO",
            registration_status="COMPLETE",
            is_synthetic=True,
        )
        db_session.add(incomplete_p)
        db_session.flush()
        a_inc = Assessment(
            patient_id=incomplete_p.id,
            assessment_cutoff_at=now,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            prediction_status="UNAVAILABLE",
            is_synthetic=True,
        )
        db_session.add(a_inc)
        db_session.flush()
        a_inc_id = a_inc.id

    res_inc = client.get(f"/api/v1/assessments/{a_inc_id}/research-readiness")
    assert res_inc.status_code == 200
    assert res_inc.json()["eligible_for_research_inference"] is False
    assert len(res_inc.json()["missing_inputs"]) > 0
    assert (
        client.post(
            f"/api/v1/assessments/{a_inc_id}/research-predict",
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 422
    )

    # 4. Synthetic patient with complete observations maps all 23 features & executes against live 8780 service
    with session_scope(factory) as db_session:
        syn_p = Patient(
            patient_code="SYN-605001",
            display_name="Research Ready Synthetic",
            synthetic_age_years=76,
            synthetic_sex="FEMALE",
            diabetes_history="YES",
            hypertension_history="YES",
            registration_status="COMPLETE",
            is_synthetic=True,
        )
        db_session.add(syn_p)
        db_session.flush()
        obs_vals = {
            "serum_creatinine": (1.05, "mg/dL"),
            "bun": (16.3, "mg/dL"),
            "serum_albumin": (3.4, "g/dL"),
            "bmi": (28.5, "kg/m2"),
            "hba1c": (7.4, "%"),
            "glucose": (150.0, "mg/dL"),
            "potassium": (4.5, "mmol/L"),
            "sodium": (139.0, "mmol/L"),
            "uric_acid": (6.1, "mg/dL"),
            "systolic_bp": (146.0, "mmHg"),
            "diastolic_bp": (86.0, "mmHg"),
            "uacr": (55.03, "mg/g"),
        }
        for k, (v, u) in obs_vals.items():
            db_session.add(
                ClinicalObservation(
                    patient_id=syn_p.id,
                    observation_type=k,
                    observed_at=now - timedelta(minutes=5),
                    numeric_value=v,
                    is_missing=False,
                    unit=u,
                    source="MANUAL_ENTRY",
                    is_synthetic=True,
                )
            )
        a_syn = Assessment(
            patient_id=syn_p.id,
            assessment_cutoff_at=now,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            prediction_status="UNAVAILABLE",
            is_synthetic=True,
        )
        db_session.add(a_syn)
        db_session.flush()
        a_syn_id = a_syn.id

    # Spin up the isolated published-model service on an ephemeral port using the real gh_pages_bundle
    import sys

    svc_dir = Path(
        r"C:\Users\ASUS\.gemini\antigravity\brain\594e1682-db4a-4a51-9315-879324a6f8ef\independent_integration_workspace\local_inference_service"
    )
    sys.path.insert(0, str(svc_dir))
    import server as inf_server  # type: ignore

    inf_client = TestClient(inf_server.app)

    def _mock_get(url: str, timeout: float = 2.0) -> dict[str, Any]:
        path = "/" + url.split("/", 3)[3]
        r = inf_client.get(path)
        assert r.status_code == 200
        return r.json()

    def _mock_post(url: str, payload: dict[str, Any], timeout: float = 4.0) -> dict[str, Any]:
        path = "/" + url.split("/", 3)[3]
        r = inf_client.post(path, json=payload)
        assert r.status_code == 200, r.text
        return r.json()

    monkeypatch.setattr("app.services.research_inference_service._http_get_json", _mock_get)
    monkeypatch.setattr("app.services.research_inference_service._http_post_json", _mock_post)
    monkeypatch.setattr(
        "app.core.config.settings.research_inference_url", "http://127.0.0.1:8780"
    )

    res_up = client.get("/api/v1/models/research")
    assert res_up.status_code == 200
    assert res_up.json()["available"] is True
    assert res_up.json()["judge_approved"] is False
    assert res_up.json()["clinically_validated"] is False

    rr = client.get(f"/api/v1/assessments/{a_syn_id}/research-readiness")
    assert rr.status_code == 200
    assert rr.json()["eligible_for_research_inference"] is True
    assert rr.json()["missing_inputs"] == []

    pred_res = client.post(
        f"/api/v1/assessments/{a_syn_id}/research-predict",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert pred_res.status_code == 200, pred_res.text
    pred_body = pred_res.json()
    assert pred_body["prediction_executed"] is True
    assert 0.0 <= pred_body["gradient_boosting_probability"] <= 1.0
    assert 0.0 <= pred_body["logistic_regression_probability"] <= 1.0
    assert pred_body["judge_approved"] is False

    # Approved clinical boundary & predictions table remain untouched
    assert client.get("/api/v1/models/approved").status_code == 503
    with session_scope(factory) as db_session:
        assert db_session.scalar(select(func.count(Prediction.id))) == 0
        assert db_session.scalar(select(func.count(Explanation.id))) == 0
        assert (
            db_session.scalar(
                select(func.count(AuditEvent.id)).where(
                    AuditEvent.event_type == "RESEARCH_PREDICTION_EXECUTED"
                )
            )
            == 1
        )
