from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.cli.create_admin import provision_admin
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
from app.models.entities import (
    AuditEvent,
    Explanation,
    Patient,
    Prediction,
    User,
    WorklistItem,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def p5_env(tmp_path: Path):
    db_file = tmp_path / "p5_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)

    with session_scope(factory) as session:
        provision_admin(
            session,
            email="p5.admin@jatayuu.org",
            display_name="P5 Admin",
            password="AdminStrong!Password1",
        )
        staff1 = User(
            email="p5.staff1@hospital.org",
            display_name="Dr. Staff One",
            password_hash=hash_password("StaffStrong!Password1"),
            role="CLINICAL_STAFF",
            account_status="APPROVED",
            approved_at=datetime.now(timezone.utc),
        )
        staff2 = User(
            email="p5.staff2@hospital.org",
            display_name="Dr. Staff Two",
            password_hash=hash_password("StaffStrong!Password2"),
            role="CLINICAL_STAFF",
            account_status="APPROVED",
            approved_at=datetime.now(timezone.utc),
        )
        session.add_all([staff1, staff2])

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


def _login(client: TestClient, email: str, password: str) -> None:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200


def test_worklist_lifecycle_ownership_search_and_patient_archival(p5_env):
    client: TestClient = p5_env["client"]
    factory = p5_env["factory"]

    # Anonymous rejected
    assert client.get("/api/v1/worklists/current/items").status_code == 401
    assert client.get("/api/v1/worklists/current/capacity").status_code == 401

    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")

    # Create two synthetic patients
    p1 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-WL-0001",
            "display_name": "Worklist Patient One",
            "synthetic_age_years": 54,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf(client),
    ).json()
    p2 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-WL-0002",
            "display_name": "Worklist Patient Two",
            "synthetic_age_years": 63,
            "synthetic_sex": "MALE",
        },
        headers=_csrf(client),
    ).json()

    # CSRF enforced on add
    assert (
        client.post(
            "/api/v1/worklists/current/items", json={"patient_id": p1["id"]}
        ).status_code
        == 403
    )

    # Add eligible patient
    add1 = client.post(
        "/api/v1/worklists/current/items",
        json={"patient_id": p1["id"], "notes": "Follow-up lab check"},
        headers=_csrf(client),
    )
    assert add1.status_code == 201
    item1 = add1.json()
    assert item1["review_status"] == "QUEUED"
    assert item1["prediction_executed"] is False

    # Duplicate membership rejected
    dup = client.post(
        "/api/v1/worklists/current/items",
        json={"patient_id": p1["id"]},
        headers=_csrf(client),
    )
    assert dup.status_code == 409

    # Missing patient rejected
    assert (
        client.post(
            "/api/v1/worklists/current/items",
            json={"patient_id": "nonexistent-id"},
            headers=_csrf(client),
        ).status_code
        == 404
    )

    # Add p2, search, filter, sort, update status & notes
    add2 = client.post(
        "/api/v1/worklists/current/items",
        json={"patient_id": p2["id"]},
        headers=_csrf(client),
    )
    assert add2.status_code == 201
    item2_id = add2.json()["id"]

    upd = client.patch(
        f"/api/v1/worklists/current/items/{item1['id']}",
        json={"review_status": "IN_REVIEW", "notes": "Updated operational note"},
        headers=_csrf(client),
    )
    assert upd.status_code == 200
    assert upd.json()["review_status"] == "IN_REVIEW"

    filtered = client.get(
        "/api/v1/worklists/current/items?status=IN_REVIEW&search=SYN-WL-0001"
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == item1["id"]

    # Archiving p2 deactivates worklist item; restoration does NOT silently re-add
    assert client.post(f"/api/v1/patients/{p2['id']}/archive", headers=_csrf(client)).status_code == 200
    cap_after_arch = client.get("/api/v1/worklists/current/capacity").json()
    assert cap_after_arch["occupied"] == 1
    assert (
        client.post(
            "/api/v1/worklists/current/items",
            json={"patient_id": p2["id"]},
            headers=_csrf(client),
        ).status_code
        == 409
    )
    assert client.post(f"/api/v1/patients/{p2['id']}/restore", headers=_csrf(client)).status_code == 200
    assert client.get("/api/v1/worklists/current/capacity").json()["occupied"] == 1

    # Cross-user worklist isolation: staff2 cannot modify or remove staff1's item
    client.post("/api/v1/auth/logout", headers=_csrf(client))
    _login(client, "p5.staff2@hospital.org", "StaffStrong!Password2")
    assert client.get("/api/v1/worklists/current/items").json()["total"] == 0
    assert (
        client.patch(
            f"/api/v1/worklists/current/items/{item1['id']}",
            json={"review_status": "REVIEWED"},
            headers=_csrf(client),
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/worklists/current/items/{item1['id']}",
            headers=_csrf(client),
        ).status_code
        == 403
    )

    # Admin cannot access or mutate clinical worklist
    client.post("/api/v1/auth/logout", headers=_csrf(client))
    _login(client, "p5.admin@jatayuu.org", "AdminStrong!Password1")
    assert client.get("/api/v1/worklists/current/items").status_code == 403

    # Staff1 removes item1; underlying patient remains intact
    client.post("/api/v1/auth/logout", headers=_csrf(client))
    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")
    assert (
        client.delete(
            f"/api/v1/worklists/current/items/{item1['id']}",
            headers=_csrf(client),
        ).status_code
        == 204
    )
    assert client.get(f"/api/v1/patients/{p1['id']}").status_code == 200
    assert item2_id  # referenced

    with session_scope(factory) as session:
        events = set(session.scalars(select(AuditEvent.event_type)).all())
        assert {
            "WORKLIST_ITEM_ADDED",
            "WORKLIST_ITEM_UPDATED",
            "WORKLIST_ITEM_REMOVED",
            "WORKLIST_ACCESS_DENIED",
        }.issubset(events)


def test_worklist_capacity_boundaries_100_200_300_and_concurrency(p5_env):
    client: TestClient = p5_env["client"]
    factory = p5_env["factory"]

    # Seed 302 synthetic patients directly in isolated test DB
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        patient_ids = []
        for idx in range(302):
            p = Patient(
                patient_code=f"SYN-CAP-{idx+1:04d}",
                display_name=f"Cap Patient {idx+1}",
                synthetic_age_years=40 + (idx % 40),
                synthetic_sex="FEMALE" if idx % 2 == 0 else "MALE",
                created_by_user_id=staff1.id,
                is_active=True,
                is_synthetic=True,
            )
            session.add(p)
            session.flush()
            patient_ids.append(p.id)

    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")

    # Invalid capacities rejected
    for bad in [-1, 0, 99, 101, 250, 301, None, "200", True]:
        assert (
            client.patch(
                "/api/v1/worklists/current/capacity",
                json={"capacity": bad},
                headers=_csrf(client),
            ).status_code
            == 422
        )

    # Pre-populate 99 active worklist items for staff1
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        for pid in patient_ids[:99]:
            session.add(
                WorklistItem(
                    patient_id=pid,
                    assigned_to_user_id=staff1.id,
                    queue_capacity=100,
                    review_status="QUEUED",
                    is_active=True,
                )
            )

    # Concurrent capacity boundary at 99/100: two simultaneous additions -> [201, 409]
    cookies = dict(client.cookies)
    headers = _csrf(client)

    def add_pid(pid: str) -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.post(
                "/api/v1/worklists/current/items",
                json={"patient_id": pid},
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        res_100 = list(pool.map(add_pid, [patient_ids[99], patient_ids[100]]))
    assert sorted(res_100) == [201, 409]
    assert client.get("/api/v1/worklists/current/capacity").json()["occupied"] == 100

    # Increase capacity 100 -> 200; fill to 199 -> 200th accepted -> 201st rejected
    assert (
        client.patch(
            "/api/v1/worklists/current/capacity",
            json={"capacity": 200},
            headers=_csrf(client),
        ).status_code
        == 200
    )
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        already = set(
            session.scalars(
                select(WorklistItem.patient_id).where(
                    WorklistItem.assigned_to_user_id == staff1.id,
                    WorklistItem.is_active.is_(True),
                )
            ).all()
        )
        remaining_pids = [pid for pid in patient_ids if pid not in already]
        for pid in remaining_pids[:99]:
            session.add(
                WorklistItem(
                    patient_id=pid,
                    assigned_to_user_id=staff1.id,
                    queue_capacity=200,
                    review_status="QUEUED",
                    is_active=True,
                )
            )
    assert client.get("/api/v1/worklists/current/capacity").json()["occupied"] == 199
    assert add_pid(remaining_pids[99]) == 201
    assert add_pid(remaining_pids[100]) == 409

    # Capacity decrease 200 -> 100 rejected at 200 occupied
    dec_fail = client.patch(
        "/api/v1/worklists/current/capacity",
        json={"capacity": 100},
        headers=_csrf(client),
    )
    assert dec_fail.status_code == 409
    assert client.get("/api/v1/worklists/current/capacity").json()["occupied"] == 200

    # Increase capacity 200 -> 300; fill to 299 -> 300th accepted -> 301st rejected
    assert (
        client.patch(
            "/api/v1/worklists/current/capacity",
            json={"capacity": 300},
            headers=_csrf(client),
        ).status_code
        == 200
    )
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        already = set(
            session.scalars(
                select(WorklistItem.patient_id).where(
                    WorklistItem.assigned_to_user_id == staff1.id,
                    WorklistItem.is_active.is_(True),
                )
            ).all()
        )
        rem2 = [pid for pid in patient_ids if pid not in already]
        for pid in rem2[:99]:
            session.add(
                WorklistItem(
                    patient_id=pid,
                    assigned_to_user_id=staff1.id,
                    queue_capacity=300,
                    review_status="QUEUED",
                    is_active=True,
                )
            )
    assert client.get("/api/v1/worklists/current/capacity").json()["occupied"] == 299
    assert add_pid(rem2[99]) == 201
    assert add_pid(rem2[100]) == 409

    # Concurrent duplicate patient add for staff2 -> [201, 409]
    client.post("/api/v1/auth/logout", headers=_csrf(client))
    _login(client, "p5.staff2@hospital.org", "StaffStrong!Password2")
    cookies2 = dict(client.cookies)
    headers2 = _csrf(client)

    def add_same(_i: int) -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies2)
            return c.post(
                "/api/v1/worklists/current/items",
                json={"patient_id": patient_ids[0]},
                headers=headers2,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        dup_conc = list(pool.map(add_same, range(2)))
    assert sorted(dup_conc) == [201, 409]


def test_operational_analytics_aggregates_and_filters(p5_env):
    client: TestClient = p5_env["client"]
    factory = p5_env["factory"]

    assert client.get("/api/v1/analytics/overview").status_code == 401
    _login(client, "p5.admin@jatayuu.org", "AdminStrong!Password1")
    assert client.get("/api/v1/analytics/overview").status_code == 403
    client.post("/api/v1/auth/logout", headers=_csrf(client))

    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")

    # Empty DB analytics
    empty = client.get("/api/v1/analytics/overview?range=all").json()
    assert empty["patients"]["total"] == 0
    assert empty["observations"]["total"] == 0
    assert empty["assessments"]["total"] == 0
    assert empty["reports"]["total_report_versions"] == 0
    assert empty["model_analytics_available"] is False
    assert empty["prediction_executed"] is False

    # Populate known deterministic records
    p1 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-ANA-0001",
            "display_name": "Analytics One",
            "synthetic_age_years": 50,
            "synthetic_sex": "FEMALE",
        },
        headers=_csrf(client),
    ).json()
    p2 = client.post(
        "/api/v1/patients",
        json={
            "patient_code": "SYN-ANA-0002",
            "display_name": "Analytics Two",
            "synthetic_age_years": 60,
            "synthetic_sex": "MALE",
        },
        headers=_csrf(client),
    ).json()
    client.post(f"/api/v1/patients/{p2['id']}/archive", headers=_csrf(client))

    obs_ts = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    o1 = client.post(
        f"/api/v1/patients/{p1['id']}/observations",
        json={
            "observation_type": "egfr",
            "observed_at": obs_ts,
            "numeric_value": 58.0,
            "is_missing": False,
            "unit": "mL/min/1.73m2",
        },
        headers=_csrf(client),
    ).json()
    client.post(
        f"/api/v1/patients/{p1['id']}/observations",
        json={
            "observation_type": "uacr",
            "observed_at": obs_ts,
            "numeric_value": None,
            "is_missing": True,
            "unit": "mg/g",
        },
        headers=_csrf(client),
    )

    draft = client.post(
        "/api/v1/assessments",
        json={
            "patient_id": p1["id"],
            "assessment_cutoff_at": datetime.now(timezone.utc).isoformat(),
            "selected_observation_ids": [o1["id"]],
        },
        headers=_csrf(client),
    ).json()
    client.post(f"/api/v1/assessments/{draft['id']}/validate", headers=_csrf(client))
    client.post(f"/api/v1/assessments/{draft['id']}/submit", headers=_csrf(client))

    # Generate 2 report versions for 1 distinct assessment
    assert client.post(f"/api/v1/assessments/{draft['id']}/reports", headers=_csrf(client)).status_code == 201
    assert client.post(f"/api/v1/assessments/{draft['id']}/reports", headers=_csrf(client)).status_code == 201

    client.post(
        "/api/v1/worklists/current/items",
        json={"patient_id": p1["id"]},
        headers=_csrf(client),
    )

    ana = client.get("/api/v1/analytics/overview?range=7d").json()
    assert ana["patients"]["total"] == 2
    assert ana["patients"]["active"] == 1
    assert ana["patients"]["archived"] == 1
    assert ana["observations"]["total"] == 2
    assert ana["observations"]["recorded_count"] == 1
    assert ana["observations"]["missing_count"] == 1
    assert ana["assessments"]["submitted_awaiting_model"] == 1
    assert ana["reports"]["total_report_versions"] == 2
    assert ana["reports"]["distinct_assessments_reported"] == 1
    assert ana["worklist"]["occupied"] == 1
    assert ana["worklist"]["capacity"] == 100

    # Invalid range filters rejected
    assert (
        client.get(
            "/api/v1/analytics/overview?date_from=2026-12-10T00:00:00Z&date_to=2026-12-01T00:00:00Z"
        ).status_code
        == 400
    )
    assert (
        client.get("/api/v1/analytics/overview?date_from=2026-12-01T00:00:00Z").status_code
        == 400
    )

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Prediction)) == 0
        assert session.scalar(select(func.count()).select_from(Explanation)) == 0


def test_profile_preferences_and_password_session_invalidation(p5_env):
    client: TestClient = p5_env["client"]
    factory = p5_env["factory"]

    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")

    # Profile update & self-escalation rejection
    assert (
        client.patch(
            "/api/v1/users/me",
            json={"display_name": "Dr. Updated", "role": "ADMIN"},
            headers=_csrf(client),
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/v1/users/me",
            json={"display_name": "A"},
            headers=_csrf(client),
        ).status_code
        == 422
    )
    prof = client.patch(
        "/api/v1/users/me",
        json={"display_name": "Dr. Staff Updated"},
        headers=_csrf(client),
    )
    assert prof.status_code == 200
    assert prof.json()["display_name"] == "Dr. Staff Updated"

    # Preferences update & persistence across logout/login
    assert (
        client.patch(
            "/api/v1/users/me/settings",
            json={"default_page_size": 99},
            headers=_csrf(client),
        ).status_code
        == 422
    )
    pref = client.patch(
        "/api/v1/users/me/settings",
        json={"worklist_capacity": 200, "default_page_size": 50, "compact_density": True},
        headers=_csrf(client),
    )
    assert pref.status_code == 200
    assert pref.json()["worklist_capacity"] == 200
    assert pref.json()["default_page_size"] == 50
    assert pref.json()["compact_density"] is True

    # Password change revokes session; old password rejected; new password works
    chg = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "StaffStrong!Password1",
            "new_password": "NewStrong!Password9",
            "confirm_password": "NewStrong!Password9",
        },
        headers=_csrf(client),
    )
    assert chg.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "p5.staff1@hospital.org", "password": "StaffStrong!Password1"},
        ).status_code
        == 401
    )

    _login(client, "p5.staff1@hospital.org", "NewStrong!Password9")
    persisted = client.get("/api/v1/users/me/settings").json()
    assert persisted["worklist_capacity"] == 200
    assert persisted["default_page_size"] == 50
    assert persisted["compact_density"] is True

    with session_scope(factory) as session:
        events = set(session.scalars(select(AuditEvent.event_type)).all())
        assert {"PROFILE_UPDATED", "PREFERENCES_UPDATED", "PASSWORD_CHANGED"}.issubset(events)


def test_concurrent_capacity_reduction_archival_and_active_patient_search(p5_env):
    client: TestClient = p5_env["client"]
    factory = p5_env["factory"]

    # Seed 150 active synthetic patients to verify search beyond 100-item page & concurrency.
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        pids: list[str] = []
        for idx in range(150):
            p = Patient(
                patient_code=f"SYN-SRCH-{idx+1:04d}",
                display_name=f"Searchable Patient {idx+1:04d}",
                synthetic_age_years=45 + (idx % 30),
                synthetic_sex="FEMALE" if idx % 2 == 0 else "MALE",
                created_by_user_id=staff1.id,
                is_active=True,
                is_synthetic=True,
            )
            session.add(p)
            session.flush()
            pids.append(p.id)

    _login(client, "p5.staff1@hospital.org", "StaffStrong!Password1")

    # POLISH-01: Active patient search works beyond first 100 items, case-insensitively & trimmed.
    srch_beyond = client.get("/api/v1/patients?status=active&search=%20syn-srch-0145%20").json()
    assert srch_beyond["total"] == 1
    assert srch_beyond["items"][0]["patient_code"] == "SYN-SRCH-0145"
    srch_name = client.get("/api/v1/patients?status=active&search=Patient%200148").json()
    assert srch_name["total"] == 1
    assert srch_name["items"][0]["patient_code"] == "SYN-SRCH-0148"

    # P5-Q01: Set capacity 200, fill 100 items, then race capacity reduction (200->100) vs add (101st).
    assert (
        client.patch(
            "/api/v1/worklists/current/capacity",
            json={"capacity": 200},
            headers=_csrf(client),
        ).status_code
        == 200
    )
    with session_scope(factory) as session:
        staff1 = session.scalar(select(User).where(User.email == "p5.staff1@hospital.org"))
        assert staff1 is not None
        for pid in pids[:100]:
            session.add(
                WorklistItem(
                    patient_id=pid,
                    assigned_to_user_id=staff1.id,
                    queue_capacity=200,
                    review_status="QUEUED",
                    is_active=True,
                )
            )

    cookies = dict(client.cookies)
    headers = _csrf(client)

    def reduce_cap() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.patch(
                "/api/v1/worklists/current/capacity",
                json={"capacity": 100},
                headers=headers,
            ).status_code

    def add_extra() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.post(
                "/api/v1/worklists/current/items",
                json={"patient_id": pids[100]},
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_red = pool.submit(reduce_cap)
        f_add = pool.submit(add_extra)
        red_status, add_status = f_red.result(), f_add.result()

    assert sorted([red_status, add_status]) == [200, 409] or sorted([red_status, add_status]) == [201, 409]
    cap_state = client.get("/api/v1/worklists/current/capacity").json()
    assert cap_state["occupied"] <= cap_state["capacity"]

    # Also verify PATCH /api/v1/users/me/settings cannot bypass capacity enforcement when occupancy > 100.
    if cap_state["occupied"] > 100:
        assert (
            client.patch(
                "/api/v1/users/me/settings",
                json={"worklist_capacity": 100},
                headers=_csrf(client),
            ).status_code
            == 409
        )

    # P5-Q02: Concurrent patient archival and worklist addition for the same patient.
    target_pid = pids[120]

    def add_target() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.post(
                "/api/v1/worklists/current/items",
                json={"patient_id": target_pid},
                headers=headers,
            ).status_code

    def archive_target() -> int:
        with TestClient(app) as c:
            c.cookies.update(cookies)
            return c.post(
                f"/api/v1/patients/{target_pid}/archive",
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(add_target)
        f2 = pool.submit(archive_target)
        s_add, s_arch = f1.result(), f2.result()

    assert s_arch == 200
    assert s_add in (201, 409)
    with session_scope(factory) as session:
        active_for_target = session.scalar(
            select(func.count())
            .select_from(WorklistItem)
            .where(
                WorklistItem.patient_id == target_pid,
                WorklistItem.is_active.is_(True),
            )
        )
        assert active_for_target == 0
        pat_row = session.get(Patient, target_pid)
        assert pat_row is not None and pat_row.is_active is False

    # Restoration must not silently reactivate the worklist item.
    assert client.post(f"/api/v1/patients/{target_pid}/restore", headers=_csrf(client)).status_code == 200
    with session_scope(factory) as session:
        active_after_restore = session.scalar(
            select(func.count())
            .select_from(WorklistItem)
            .where(
                WorklistItem.patient_id == target_pid,
                WorklistItem.is_active.is_(True),
            )
        )
        assert active_after_restore == 0
