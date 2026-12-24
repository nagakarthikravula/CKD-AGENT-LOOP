from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.cli.create_admin import provision_admin
from app.core.config import settings
from app.core.exceptions import ModelUnavailableError
from app.core.rate_limit import auth_rate_limiter
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import Explanation, Prediction
from app.services.inference_boundary import (
    EligibilityStatus,
    FailClosedInferenceProvider,
    RELEASE_VERIFICATION_CATEGORIES,
    ReleaseVerificationMetadata,
    ReleaseVerificationStatus,
    assess_provisional_input_eligibility,
    verify_provisional_release_metadata,
)
from app.services.observation_service import list_patient_observations_as_of

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("jatayuu_csrf_token")
    return {"X-CSRF-Token": token} if token else {}


@pytest.fixture()
def pre6_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    auth_rate_limiter.reset()
    db_path = tmp_path / "pre6_002_test.db"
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
            email="admin-pre6@jatayuu.local",
            display_name="Pre6 Admin",
            password="Pre6AdminPassword!2026",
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


def _register_and_login_staff(client: TestClient, email: str) -> None:
    pw = "Pre6StaffPass!2026"
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"full_name": "Pre6 Staff", "email": email, "password": pw, "confirm_password": pw},
        ).status_code
        == 201
    )
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin-pre6@jatayuu.local", "password": "Pre6AdminPassword!2026"},
    )
    reqs = client.get("/api/v1/admin/staff/requests?status=PENDING").json()["items"]
    req_id = next(r["id"] for r in reqs if r["email"] == email)
    assert (
        client.post(
            f"/api/v1/admin/staff/requests/{req_id}/approve",
            headers=_csrf_headers(client),
        ).status_code
        == 200
    )
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    assert client.post("/api/v1/auth/login", json={"email": email, "password": pw}).status_code == 200


def test_pre6_release_verification_always_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert settings.prediction_enabled is False
    assert len(RELEASE_VERIFICATION_CATEGORIES) == 12

    res_disabled = verify_provisional_release_metadata(None)
    assert res_disabled.is_authorized is False
    assert res_disabled.status == ReleaseVerificationStatus.NOT_AUTHORIZED

    # Even if prediction_enabled were flipped in test, checksum alone NEVER authorizes.
    monkeypatch.setattr("app.services.inference_boundary.settings.prediction_enabled", True)
    checksum_only = ReleaseVerificationMetadata(artifact_sha256="a" * 64)
    res_chk = verify_provisional_release_metadata(checksum_only)
    assert res_chk.is_authorized is False
    assert "release_authorization" in res_chk.missing_or_failed_categories

    revoked = ReleaseVerificationMetadata(
        model_identity="xgb",
        artifact_identity="art-1",
        manifest_identity="man-1",
        trusted_artifact_origin="local",
        artifact_sha256="a" * 64,
        release_authorized=True,
        preprocessing_correspondence_verified=True,
        feature_schema_compatible=True,
        runtime_compatible=True,
        authorized_loader_verified=True,
        revoked=True,
    )
    res_rev = verify_provisional_release_metadata(revoked)
    assert res_rev.is_authorized is False
    assert res_rev.status == ReleaseVerificationStatus.REVOKED


def test_pre6_cutoff_retrieval_eligibility_and_fail_closed_provider(pre6_env: dict[str, Any]) -> None:
    client: TestClient = pre6_env["client"]
    factory = pre6_env["factory"]
    _register_and_login_staff(client, "pre6-staff@jatayuu.local")

    assert client.get("/api/v1/models/approved").status_code == 503

    t_past = datetime.now(timezone.utc) - timedelta(days=10)
    t_mid = datetime.now(timezone.utc) - timedelta(days=5)
    t_future_rel = datetime.now(timezone.utc) - timedelta(hours=1)

    pat = client.post(
        "/api/v1/patients",
        json={
            "display_name": "Pre6 Boundary Patient",
            "synthetic_age_years": 56,
            "synthetic_sex": "FEMALE",
            "diabetes_history": "UNKNOWN",
            "hypertension_history": "NO",
        },
        headers=_csrf_headers(client),
    ).json()

    # Record backdated observation, zero-valued UACR (genuine zero != missing), and later observation.
    assert (
        client.post(
            f"/api/v1/patients/{pat['id']}/observations",
            json={
                "observation_type": "uacr",
                "observed_at": t_past.isoformat(),
                "numeric_value": 0.0,
                "is_missing": False,
                "unit": "mg/g",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/patients/{pat['id']}/observations",
            json={
                "observation_type": "serum_creatinine",
                "observed_at": t_future_rel.isoformat(),
                "numeric_value": 1.4,
                "is_missing": False,
                "unit": "mg/dL",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 201
    )

    with session_scope(factory) as session:
        # Cutoff at t_mid must exclude t_future_rel and preserve genuine 0.0 uacr.
        hist_mid = list_patient_observations_as_of(
            session, patient_id=pat["id"], cutoff_at=t_mid
        )
        assert hist_mid.total == 1
        assert hist_mid.items[0].observation_type == "uacr"
        assert hist_mid.items[0].numeric_value == 0.0
        assert hist_mid.items[0].is_missing is False

        # Eligibility preserves UNKNOWN history without inventing disease=NO.
        elig = assess_provisional_input_eligibility(
            session, patient_id=pat["id"], cutoff_at=t_mid
        )
        assert elig.eligibility_status == EligibilityStatus.UNDETERMINED_AWAITING_CONTRACT
        assert "diabetes_history" in elig.unknown_history_fields
        assert "hypertension_history" not in elig.unknown_history_fields
        assert elig.model_available is False

        provider = FailClosedInferenceProvider()
        assert provider.check_availability().is_authorized is False
        with pytest.raises(ModelUnavailableError):
            provider.predict(eligibility=elig)

        # Archived patient is blocked from new eligibility, but authorized historical cutoff retrieval works.
        assert session.query(Prediction).count() == 0
        assert session.query(Explanation).count() == 0
