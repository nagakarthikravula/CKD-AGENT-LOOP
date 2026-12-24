from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import APP_ROOT, Settings, load_settings
from app.database.seed import seed_synthetic_development_data
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import (
    Assessment,
    ClinicalObservation,
    Explanation,
    ModelMetadata,
    Patient,
    Prediction,
    UpstreamIntegrationRecord,
    User,
    WorklistItem,
)
from app.repositories import (
    AuditEventRepository,
    ObservationRepository,
    PatientRepository,
    UserRepository,
)
from app.schemas.persistence import (
    AuditEventCreate,
    ClinicalObservationCreate,
    PatientCreate,
    UserCreate,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def migrated_db(tmp_path: Path):
    db_file = tmp_path / "test_app.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    try:
        yield {
            "db_file": db_file,
            "db_url": db_url,
            "alembic_cfg": cfg,
            "engine": engine,
            "session_factory": session_factory,
        }
    finally:
        engine.dispose()


def test_sqlite_configuration_and_foreign_keys(tmp_path: Path, monkeypatch):
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://user:pass@localhost:5432/ckd")

    relative_settings = Settings(database_url="sqlite:///./data/custom_test.db")
    expected_path = (APP_ROOT / "data" / "custom_test.db").resolve().as_posix()
    assert relative_settings.database_url == f"sqlite:///{expected_path}"

    env_db = tmp_path / "env_override.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{env_db.as_posix()}")
    loaded = load_settings()
    assert loaded.database_url == f"sqlite:///{env_db.as_posix()}"

    engine = create_db_engine(f"sqlite:///{(tmp_path / 'fk_check.db').as_posix()}")
    try:
        with engine.connect() as conn:
            fk_status = conn.execute(text("PRAGMA foreign_keys")).scalar()
            assert fk_status == 1
    finally:
        engine.dispose()


def test_alembic_upgrade_revision_and_repeated_upgrade(migrated_db):
    cfg = migrated_db["alembic_cfg"]
    engine = migrated_db["engine"]

    script = ScriptDirectory.from_config(cfg)
    expected_head = script.get_current_head()

    with engine.connect() as conn:
        current_rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert current_rev == expected_head

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "users",
        "staff_access_requests",
        "patients",
        "clinical_observations",
        "assessments",
        "predictions",
        "explanations",
        "worklist_items",
        "audit_events",
        "model_metadata",
        "upstream_integration_records",
        "alembic_version",
    }.issubset(tables)

    # Repeated upgrade is a safe no-op.
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == expected_head


def test_alembic_disposable_downgrade_and_reupgrade(migrated_db):
    cfg = migrated_db["alembic_cfg"]
    engine = migrated_db["engine"]

    command.downgrade(cfg, "base")
    inspector = inspect(engine)
    tables_after_downgrade = set(inspector.get_table_names())
    assert "users" not in tables_after_downgrade
    assert "patients" not in tables_after_downgrade

    command.upgrade(cfg, "head")
    inspector_after = inspect(engine)
    assert "users" in set(inspector_after.get_table_names())
    assert "patients" in set(inspector_after.get_table_names())


def test_user_email_uniqueness(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        repo = UserRepository(session)
        repo.create(
            UserCreate(
                email="Staff.User@Example.org",
                display_name="Staff One",
                password_hash="pbkdf2:placeholder_hash_1",
                role="CLINICAL_STAFF",
                account_status="PENDING",
            )
        )

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            repo = UserRepository(session)
            repo.create(
                UserCreate(
                    email="staff.user@example.org",
                    display_name="Staff Duplicate",
                    password_hash="pbkdf2:placeholder_hash_2",
                    role="CLINICAL_STAFF",
                    account_status="PENDING",
                )
            )


def test_invalid_role_and_status_rejected(migrated_db):
    factory = migrated_db["session_factory"]

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                User(
                    email="badrole@example.org",
                    display_name="Bad Role",
                    password_hash="hash",
                    role="SUPERUSER",
                    account_status="PENDING",
                )
            )

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                User(
                    email="badstatus@example.org",
                    display_name="Bad Status",
                    password_hash="hash",
                    role="ADMIN",
                    account_status="ACTIVE_UNCHECKED",
                )
            )


def test_patient_identifier_uniqueness(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        repo = PatientRepository(session)
        repo.create(
            PatientCreate(
                patient_code="SYN-TEST-0001",
                display_name="Synthetic Test One",
                synthetic_age_years=55,
                synthetic_sex="FEMALE",
            )
        )

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            repo = PatientRepository(session)
            repo.create(
                PatientCreate(
                    patient_code="SYN-TEST-0001",
                    display_name="Synthetic Test Duplicate",
                    synthetic_age_years=60,
                    synthetic_sex="MALE",
                )
            )


def test_observation_persistence_and_missingness(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        p_repo = PatientRepository(session)
        obs_repo = ObservationRepository(session)
        patient = p_repo.create(
            PatientCreate(
                patient_code="SYN-OBS-0001",
                display_name="Synthetic Obs Patient",
            )
        )
        obs_repo.create(
            ClinicalObservationCreate(
                patient_id=patient.id,
                observation_type="serum_creatinine",
                observed_at=datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc),
                numeric_value=1.24,
                is_missing=False,
                unit="mg/dL",
            )
        )
        obs_repo.create(
            ClinicalObservationCreate(
                patient_id=patient.id,
                observation_type="uacr",
                observed_at=datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc),
                numeric_value=None,
                is_missing=True,
                unit="mg/g",
            )
        )

    with session_scope(factory) as session:
        p_repo = PatientRepository(session)
        obs_repo = ObservationRepository(session)
        patient = p_repo.get_by_code("SYN-OBS-0001")
        assert patient is not None
        observations = obs_repo.list_for_patient(patient.id)
        assert len(observations) == 2
        missing_obs = [o for o in observations if o.is_missing]
        assert len(missing_obs) == 1
        assert missing_obs[0].numeric_value is None


def test_invalid_foreign_key_rejected(migrated_db):
    factory = migrated_db["session_factory"]

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                ClinicalObservation(
                    patient_id="00000000-0000-0000-0000-000000000000",
                    observation_type="egfr",
                    observed_at=datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc),
                    numeric_value=58.0,
                    is_missing=False,
                    unit="mL/min/1.73m2",
                )
            )


def test_assessment_persistence_without_prediction(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        p_repo = PatientRepository(session)
        patient = p_repo.create(
            PatientCreate(
                patient_code="SYN-ASSESS-0001",
                display_name="Synthetic Assessment Patient",
            )
        )
        assessment = Assessment(
            patient_id=patient.id,
            assessment_cutoff_at=datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc),
            assessment_status="DRAFT",
        )
        session.add(assessment)
        session.flush()
        assessment_id = assessment.id

    with session_scope(factory) as session:
        stored = session.get(Assessment, assessment_id)
        assert stored is not None
        assert stored.assessment_status == "DRAFT"
        assert stored.prediction is None


def test_probability_constraint_enforcement(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        patient = PatientRepository(session).create(
            PatientCreate(
                patient_code="SYN-PROB-0001",
                display_name="Synthetic Probability Fixture",
            )
        )
        assessment_ok = Assessment(
            patient_id=patient.id,
            assessment_cutoff_at=datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc),
            assessment_status="UNAVAILABLE",
        )
        assessment_high = Assessment(
            patient_id=patient.id,
            assessment_cutoff_at=datetime(2026, 10, 2, 8, 0, tzinfo=timezone.utc),
            assessment_status="UNAVAILABLE",
        )
        assessment_low = Assessment(
            patient_id=patient.id,
            assessment_cutoff_at=datetime(2026, 10, 3, 8, 0, tzinfo=timezone.utc),
            assessment_status="UNAVAILABLE",
        )
        session.add_all([assessment_ok, assessment_high, assessment_low])
        session.flush()

        session.add(
            Prediction(
                assessment_id=assessment_ok.id,
                model_identity="fixture-only",
                model_version="0.0.0",
                probability=0.5,
                prediction_horizon="12m",
                prediction_cutoff_at=datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc),
                run_provenance="isolated_test_fixture",
            )
        )
        ok_id = assessment_ok.id
        high_id = assessment_high.id
        low_id = assessment_low.id

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                Prediction(
                    assessment_id=high_id,
                    model_identity="fixture-only",
                    model_version="0.0.0",
                    probability=1.25,
                    prediction_horizon="12m",
                    prediction_cutoff_at=datetime(2026, 10, 2, 8, 0, tzinfo=timezone.utc),
                    run_provenance="isolated_test_fixture",
                )
            )

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                Prediction(
                    assessment_id=low_id,
                    model_identity="fixture-only",
                    model_version="0.0.0",
                    probability=-0.01,
                    prediction_horizon="12m",
                    prediction_cutoff_at=datetime(2026, 10, 3, 8, 0, tzinfo=timezone.utc),
                    run_provenance="isolated_test_fixture",
                )
            )

    with session_scope(factory) as session:
        assert session.scalar(select(Prediction).where(Prediction.assessment_id == ok_id)) is not None


def test_audit_event_persistence(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        repo = AuditEventRepository(session)
        repo.create(
            AuditEventCreate(
                event_type="TEST_AUDIT_EVENT",
                entity_type="patient",
                entity_id="SYN-0001",
                outcome="SUCCESS",
                request_id="req-123",
                summary="Recorded non-sensitive audit entry.",
            )
        )

    with session_scope(factory) as session:
        events = AuditEventRepository(session).list_recent(limit=10)
        assert len(events) == 1
        assert events[0].event_type == "TEST_AUDIT_EVENT"
        assert events[0].outcome == "SUCCESS"


def test_transaction_rollback_and_session_cleanup(migrated_db):
    factory = migrated_db["session_factory"]

    with pytest.raises(RuntimeError):
        with session_scope(factory) as session:
            PatientRepository(session).create(
                PatientCreate(
                    patient_code="SYN-ROLLBACK-0001",
                    display_name="Should Roll Back",
                )
            )
            raise RuntimeError("Simulated failure")

    with session_scope(factory) as session:
        assert PatientRepository(session).get_by_code("SYN-ROLLBACK-0001") is None

    # Verify get_db closes and rolls back cleanly on exception.
    gen = get_db()
    session = next(gen)
    assert session.is_active
    with pytest.raises(ValueError):
        gen.throw(ValueError("Simulated endpoint failure"))


def test_deterministic_idempotent_seed_and_no_predictions_or_models(migrated_db):
    factory = migrated_db["session_factory"]

    first = seed_synthetic_development_data(factory)
    assert first.patients_created == 20
    assert first.observations_created == 320
    assert first.total_patients == 20
    assert first.total_observations == 320

    second = seed_synthetic_development_data(factory)
    assert second.patients_created == 0
    assert second.patients_existing == 20
    assert second.observations_created == 0
    assert second.observations_existing == 320
    assert second.total_patients == 20
    assert second.total_observations == 320

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Prediction)) == 0
        assert session.scalar(select(func.count()).select_from(Explanation)) == 0
        assert session.scalar(select(func.count()).select_from(ModelMetadata)) == 0
        assert session.scalar(select(func.count()).select_from(UpstreamIntegrationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(User)) == 0
        synthetic_patients = session.scalars(select(Patient)).all()
        assert all(p.is_synthetic for p in synthetic_patients)


def test_database_readiness_success(migrated_db):
    factory = migrated_db["session_factory"]

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/health/db")
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "ready"
            assert body["database"] == "connected"
            assert body["schema_ready"] is True
            assert "sqlite" not in response.text.lower()
            assert str(migrated_db["db_file"]) not in response.text
    finally:
        app.dependency_overrides.clear()


def test_database_readiness_unavailable_when_uninitialized_or_unreachable(tmp_path: Path):
    empty_db_url = f"sqlite:///{(tmp_path / 'uninitialized.db').as_posix()}"
    empty_engine = create_db_engine(empty_db_url)
    empty_factory = create_session_factory(empty_engine)

    def override_empty_db():
        db = empty_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_empty_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/health/db")
            assert response.status_code == 503
            body = response.json()
            assert body["status"] == "unavailable"
            assert body["schema_ready"] is False
            assert "uninitialized.db" not in response.text
    finally:
        app.dependency_overrides.clear()
        empty_engine.dispose()

    class FailingSession:
        def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("simulated connection failure")

    def override_failing_db():
        yield FailingSession()

    app.dependency_overrides[get_db] = override_failing_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/health/db")
            assert response.status_code == 503
            body = response.json()
            assert body["status"] == "unavailable"
            assert body["database"] == "unavailable"
            assert body["schema_ready"] is False
            assert "simulated connection failure" not in response.text
    finally:
        app.dependency_overrides.clear()


def test_worklist_capacity_persistence_and_constraint(migrated_db):
    factory = migrated_db["session_factory"]

    with session_scope(factory) as session:
        patient = PatientRepository(session).create(
            PatientCreate(
                patient_code="SYN-WL-0001",
                display_name="Synthetic Worklist Patient",
            )
        )
        for cap in (100, 200, 300):
            session.add(
                WorklistItem(
                    patient_id=patient.id,
                    queue_capacity=cap,
                    review_status="QUEUED",
                )
            )
        patient_id = patient.id

    with pytest.raises(IntegrityError):
        with session_scope(factory) as session:
            session.add(
                WorklistItem(
                    patient_id=patient_id,
                    queue_capacity=150,
                    review_status="QUEUED",
                )
            )

