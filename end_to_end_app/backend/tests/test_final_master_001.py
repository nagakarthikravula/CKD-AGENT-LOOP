from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.cli.create_admin import provision_admin
from app.cli.seed_research_demo import seed_demo_fixtures
from app.core.security import hash_password
from app.database.session import create_db_engine, create_session_factory, session_scope
from app.main import app
from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Patient,
    Prediction,
    ResearchPrediction,
    User,
)
from app.research_model.evaluator import (
    BundleIntegrityError,
    EXPECTED_PUBLISHED_BUNDLE_SHA256,
    evaluate_published_bundle,
    load_verified_published_bundle,
)
from app.research_model.risk_classification import (
    PRIMARY_RESEARCH_MODEL_IDENTITY,
    RISK_BAND_CONFIG_VERSION,
    classify_research_risk,
    validate_probability,
)


GOLDEN_EXPECTED: dict[str, tuple[float, float]] = {
    "SYN_003256": (0.06007854069757884, 0.06394809720213236),
    "SYN_007221": (0.46028416520229176, 0.4529352036151604),
    "SYN_006021": (0.6792710970620074, 0.5846250628336502),
    "SYN_002330": (0.8394720295671901, 0.8648221504962332),
}


def test_embedded_evaluator_golden_vectors_and_integrity(tmp_path: Path) -> None:
    bundle, sha = load_verified_published_bundle()
    assert sha == EXPECTED_PUBLISHED_BUNDLE_SHA256
    assert len(bundle["features"]) == 23

    presets = {p["patient_id"]: p for p in bundle["presets"]}
    for label, (exp_gb, exp_lr) in GOLDEN_EXPECTED.items():
        vec = dict(presets[label]["values"])
        vec["patient_id"] = label
        r1 = evaluate_published_bundle(vec)
        r2 = evaluate_published_bundle(vec)
        assert abs(r1["gradient_boosting_probability"] - exp_gb) < 1e-12, label
        assert abs(r1["logistic_regression_probability"] - exp_lr) < 1e-12, label
        assert r1["gradient_boosting_probability"] == r2["gradient_boosting_probability"]
        assert r1["logistic_regression_probability"] == r2["logistic_regression_probability"]

    # Missing & altered bundle fail closed
    with pytest.raises(BundleIntegrityError):
        load_verified_published_bundle(tmp_path / "missing.json")
    bad_bundle = tmp_path / "tampered.json"
    bad_bundle.write_text('{"tampered": true}', encoding="utf-8")
    with pytest.raises(BundleIntegrityError):
        load_verified_published_bundle(bad_bundle)


def test_research_persistence_stale_check_pdf_and_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "final_master.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    report_dir = tmp_path / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SECRET_KEY", "final-master-test-secret-key-32-chars")
    monkeypatch.setenv("PREDICTION_ENABLED", "false")
    monkeypatch.setenv("REPORT_STORAGE_DIR", str(report_dir))
    monkeypatch.setattr("app.core.config.settings.database_url", db_url)
    monkeypatch.setattr("app.core.config.settings.prediction_enabled", False)
    monkeypatch.setattr("app.core.config.settings.research_inference_enabled", True)
    monkeypatch.setattr(
        "app.core.config.settings.research_inference_url", "embedded://published-bundle"
    )
    monkeypatch.setattr("app.core.config.settings.report_storage_dir", str(report_dir))

    # Verify incremental migration c3d4e5f6a7b8 -> head (d4e5f6a7b8c9)
    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "c3d4e5f6a7b8")
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    now = datetime.now(timezone.utc).replace(microsecond=0)

    with session_scope(factory) as db_session:
        provision_admin(
            db_session,
            email="fm_admin@jatayuu.local",
            display_name="FM Admin",
            password="AdminPassword123!",
        )
        db_session.add(
            User(
                email="fm_staff@jatayuu.local",
                display_name="FM Staff",
                password_hash=hash_password("StaffPassword123!"),
                role="CLINICAL_STAFF",
                account_status="APPROVED",
                approved_at=now,
            )
        )
        db_session.flush()

    with TestClient(app) as client:
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "fm_staff@jatayuu.local", "password": "StaffPassword123!"},
        )
        assert login_res.status_code == 200
        csrf = client.cookies.get("jatayuu_csrf_token") or ""
        assert csrf

        # Seed 20 demo fixtures cleanly
        seeded = seed_demo_fixtures()
        assert seeded["patients_created"] == 20

        # Pick SYN-DEMO-3256 patient & create an assessment through official API
        with session_scope(factory) as db_session:
            p = db_session.scalar(
                select(Patient).where(Patient.patient_code == "SYN-DEMO-3256")
            )
            assert p is not None
            pid = p.id
            obs_ids = list(
                db_session.scalars(
                    select(ClinicalObservation.id).where(
                        ClinicalObservation.patient_id == pid
                    )
                )
            )

        cutoff = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5)
        a_res = client.post(
            "/api/v1/assessments",
            headers={"X-CSRF-Token": csrf},
            json={
                "patient_id": pid,
                "assessment_cutoff_at": cutoff.isoformat(),
                "selected_observation_ids": obs_ids,
                "clinical_notes": "Final master persistence test",
            },
        )
        assert a_res.status_code == 201
        aid = a_res.json()["id"]
        v_res = client.post(
            f"/api/v1/assessments/{aid}/validate", headers={"X-CSRF-Token": csrf}
        )
        assert v_res.status_code == 200, v_res.text
        assert (
            client.post(
                f"/api/v1/assessments/{aid}/submit", headers={"X-CSRF-Token": csrf}
            ).status_code
            == 200
        )

        # Execute research prediction -> persisted in research_predictions, 0 in predictions
        p1 = client.post(
            f"/api/v1/assessments/{aid}/research-predict",
            headers={"X-CSRF-Token": csrf},
        )
        assert p1.status_code == 200
        body1 = p1.json()
        assert body1["reused_persisted"] is False
        assert body1["research_prediction_id"]

        # Duplicate request reuses persisted record
        p2 = client.post(
            f"/api/v1/assessments/{aid}/research-predict",
            headers={"X-CSRF-Token": csrf},
        )
        assert p2.status_code == 200
        assert p2.json()["reused_persisted"] is True
        assert p2.json()["research_prediction_id"] == body1["research_prediction_id"]

        # Retrieval endpoint returns persisted prediction
        g1 = client.get(f"/api/v1/assessments/{aid}/research-prediction")
        assert g1.status_code == 200
        assert g1.json()["research_prediction_id"] == body1["research_prediction_id"]

        with session_scope(factory) as db_session:
            assert db_session.scalar(select(func.count(ResearchPrediction.id))) == 1
            assert db_session.scalar(select(func.count(Prediction.id))) == 0

        # PDF report generation succeeds & includes research output section
        rep = client.post(
            f"/api/v1/assessments/{aid}/reports",
            headers={"X-CSRF-Token": csrf},
        )
        assert rep.status_code == 201
        rep_id = rep.json()["id"]
        dl = client.get(f"/api/v1/reports/{rep_id}/download")
        assert dl.status_code == 200
        assert dl.content[:4] == b"%PDF"

        # Localhost-only guard rejects non-localhost URL
        with monkeypatch.context() as mp:
            mp.setattr(
                "app.core.config.settings.research_inference_url",
                "https://evil.example.com",
            )
            bad = client.get("/api/v1/models/research")
            assert bad.status_code == 200
            assert bad.json()["available"] is False

        # Stale source detection when a new observation is added <= cutoff
        with session_scope(factory) as db_session:
            db_session.add(
                ClinicalObservation(
                    patient_id=pid,
                    observation_type="serum_creatinine",
                    numeric_value=1.55,
                    unit="mg/dL",
                    original_value=1.55,
                    original_unit="mg/dL",
                    observed_at=cutoff - timedelta(minutes=1),
                    is_synthetic=True,
                )
            )
        stale_rr = client.get(f"/api/v1/assessments/{aid}/research-readiness")
        assert stale_rr.status_code == 200
        assert stale_rr.json()["stale_source"] is True
        stale_exec = client.post(
            f"/api/v1/assessments/{aid}/research-predict",
            headers={"X-CSRF-Token": csrf},
        )
        assert stale_exec.status_code == 409

    engine.dispose()


def test_final_42_risk_boundaries_and_invalid_probabilities() -> None:
    expected_bands = [
        (0.00, "LOW", "Low Risk", 0.0),
        (0.299999, "LOW", "Low Risk", 29.9999),
        (0.30, "MODERATE", "Moderate Risk", 30.0),
        (0.699999, "MODERATE", "Moderate Risk", 69.9999),
        (0.70, "HIGH", "High Risk", 70.0),
        (1.00, "HIGH", "High Risk", 100.0),
    ]
    for prob, exp_code, exp_label, exp_pct in expected_bands:
        code, label, pct = classify_research_risk(prob)
        assert code == exp_code
        assert label == exp_label
        assert abs(pct - exp_pct) < 1e-6

    for bad in (-0.01, 1.01, float("nan"), float("inf"), float("-inf"), None, True):
        with pytest.raises(ValueError):
            validate_probability(bad)

    # Verify all 3 risk bands across genuine golden synthetic vectors
    bundle, _ = load_verified_published_bundle()
    presets = {p["patient_id"]: p["values"] for p in bundle["presets"]}
    assert classify_research_risk(evaluate_published_bundle(presets["SYN_003256"])["gradient_boosting_probability"])[1] == "Low Risk"
    assert classify_research_risk(evaluate_published_bundle(presets["SYN_007221"])["gradient_boosting_probability"])[1] == "Moderate Risk"
    assert classify_research_risk(evaluate_published_bundle(presets["SYN_002330"])["gradient_boosting_probability"])[1] == "High Risk"
    assert PRIMARY_RESEARCH_MODEL_IDENTITY.startswith("GradientBoostingClassifier")
    assert RISK_BAND_CONFIG_VERSION == "demo-bands-v1"


def test_tune_140_analytics_persisted_prediction_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify /api/v1/analytics/overview counts persisted ResearchPrediction rows accurately."""
    db_file = tmp_path / "tune140_analytics.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SECRET_KEY", "tune140-test-secret-key-32-characters")
    monkeypatch.setattr("app.core.config.settings.database_url", db_url)

    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with session_scope(factory) as db_session:
        staff = User(
            email="tune140_staff@jatayuu.local",
            display_name="Clinical Staff",
            password_hash=hash_password("StaffPass123!"),
            role="CLINICAL_STAFF",
            account_status="APPROVED",
            approved_at=now,
        )
        db_session.add(staff)
        db_session.flush()

        p = Patient(
            patient_code="SYN-AN-001",
            display_name="Analytics Synthetic Patient",
            synthetic_age_years=61,
            synthetic_sex="FEMALE",
            is_synthetic=True,
            created_by_user_id=staff.id,
        )
        db_session.add(p)
        db_session.flush()

        a_with = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            submitted_by_user_id=staff.id,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            assessment_cutoff_at=now - timedelta(days=1),
            submitted_at=now - timedelta(days=1),
            input_snapshot_json='{"patient":{"patient_code":"SYN-AN-001"},"observations":[]}',
        )
        a_without = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            submitted_by_user_id=staff.id,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            assessment_cutoff_at=now,
            submitted_at=now,
            input_snapshot_json='{"patient":{"patient_code":"SYN-AN-001"},"observations":[]}',
        )
        db_session.add_all([a_with, a_without])
        db_session.flush()

        rp = ResearchPrediction(
            assessment_id=a_with.id,
            patient_id=p.id,
            executed_by_user_id=staff.id,
            model_bundle_identity="published-gh-pages-4b6c2c9",
            model_bundle_sha256="c" * 64,
            model_family="GradientBoostingClassifier",
            feature_contract_version="v1",
            feature_snapshot_json="{}",
            derived_features_json="{}",
            source_observation_ids_json="[]",
            source_digest="a" * 64,
            gradient_boosting_probability=0.8134,
            gradient_boosting_class=1,
            logistic_regression_probability=0.72,
            logistic_regression_class=1,
            primary_model_identity="GradientBoostingClassifier",
            primary_model_probability=0.8134,
            prediction_score_percent=81.34,
            risk_category="High Risk",
            risk_band_version="demo-bands-v1",
            prediction_target="simulated_decline_5pct_12m",
            prediction_horizon_months=12,
            classification="SYNTHETIC_RESEARCH_INFERENCE_ONLY",
            limitations="Synthetic research only",
            assessment_cutoff_at=now - timedelta(days=1),
            executed_at=now,
        )
        db_session.add(rp)

    with TestClient(app) as client:
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "tune140_staff@jatayuu.local", "password": "StaffPass123!"},
        )
        assert login_res.status_code == 200
        res = client.get("/api/v1/analytics/overview?period=all")
        assert res.status_code == 200
        data = res.json()
        assert data["assessments"]["total"] == 2
        assert data["assessments"]["completed_with_prediction"] == 1
        assert data["assessments"]["saved_without_prediction"] == 1

    engine.dispose()


def test_tune_147_staff_dashboard_assessment_statuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify /api/v1/clinical/dashboard returns persisted prediction state and patient details."""
    db_file = tmp_path / "tune147_dashboard.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SECRET_KEY", "tune147-test-secret-key-32-characters")
    monkeypatch.setattr("app.core.config.settings.database_url", db_url)

    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with session_scope(factory) as db_session:
        staff = User(
            email="tune147_staff@jatayuu.local",
            display_name="Clinical Staff",
            password_hash=hash_password("StaffPass123!"),
            role="CLINICAL_STAFF",
            account_status="APPROVED",
            approved_at=now,
        )
        db_session.add(staff)
        db_session.flush()

        p = Patient(
            patient_code="SYN-DASH-018",
            display_name="Demo Synthetic Case 18",
            synthetic_age_years=76,
            synthetic_sex="FEMALE",
            is_synthetic=True,
            created_by_user_id=staff.id,
        )
        db_session.add(p)
        db_session.flush()

        a_pred = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            submitted_by_user_id=staff.id,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            assessment_cutoff_at=now,
            submitted_at=now,
            updated_at=now,
            input_snapshot_json='{"patient":{"patient_code":"SYN-DASH-018"},"observations":[]}',
        )
        a_nopred = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            submitted_by_user_id=staff.id,
            assessment_status="SUBMITTED_AWAITING_MODEL",
            assessment_cutoff_at=now - timedelta(hours=1),
            submitted_at=now - timedelta(hours=1),
            updated_at=now - timedelta(hours=1),
            input_snapshot_json='{"patient":{"patient_code":"SYN-DASH-018"},"observations":[]}',
        )
        a_draft = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            assessment_status="DRAFT",
            assessment_cutoff_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=2),
        )
        a_val = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            assessment_status="VALIDATED",
            assessment_cutoff_at=now - timedelta(hours=3),
            updated_at=now - timedelta(hours=3),
        )
        a_cancel = Assessment(
            patient_id=p.id,
            created_by_user_id=staff.id,
            assessment_status="CANCELLED",
            assessment_cutoff_at=now - timedelta(hours=4),
            updated_at=now - timedelta(hours=4),
        )
        db_session.add_all([a_pred, a_nopred, a_draft, a_val, a_cancel])
        db_session.flush()

        rp = ResearchPrediction(
            assessment_id=a_pred.id,
            patient_id=p.id,
            executed_by_user_id=staff.id,
            model_bundle_identity="published-gh-pages-4b6c2c9",
            model_bundle_sha256="c" * 64,
            model_family="GradientBoostingClassifier",
            feature_contract_version="v1",
            feature_snapshot_json="{}",
            derived_features_json="{}",
            source_observation_ids_json="[]",
            source_digest="a" * 64,
            gradient_boosting_probability=0.8134,
            gradient_boosting_class=1,
            logistic_regression_probability=0.72,
            logistic_regression_class=1,
            primary_model_identity="GradientBoostingClassifier",
            primary_model_probability=0.8134,
            prediction_score_percent=81.34,
            risk_category="High Risk",
            risk_band_version="demo-bands-v1",
            prediction_target="simulated_decline_5pct_12m",
            prediction_horizon_months=12,
            classification="SYNTHETIC_RESEARCH_INFERENCE_ONLY",
            limitations="Synthetic research only",
            assessment_cutoff_at=now,
            executed_at=now,
        )
        db_session.add(rp)

    with TestClient(app) as client:
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "tune147_staff@jatayuu.local", "password": "StaffPass123!"},
        )
        assert login_res.status_code == 200
        res = client.get("/api/v1/clinical/dashboard")
        assert res.status_code == 200
        data = res.json()
        assert data["total_assessments"] == 5
        assert data["completed_assessments"] == 1
        assert data["saved_without_prediction"] == 1
        assert data["draft_assessments"] == 2
        recent = {item["id"]: item for item in data["recent_assessments"]}
        assert recent[a_pred.id]["patient_code"] == "SYN-DASH-018"
        assert recent[a_pred.id]["patient_name"] == "Demo Synthetic Case 18"
        assert recent[a_pred.id]["has_research_prediction"] is True
        assert recent[a_pred.id]["research_prediction_score_percent"] == 81.34
        assert recent[a_pred.id]["research_risk_category"] == "High Risk"
        assert recent[a_nopred.id]["has_research_prediction"] is False
        assert recent[a_nopred.id]["research_prediction_score_percent"] is None

    engine.dispose()
