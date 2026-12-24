from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.cli.create_admin import provision_admin
from app.core.config import load_settings, settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.database.session import (
    create_db_engine,
    create_session_factory,
    get_db,
    session_scope,
)
from app.main import app
from app.models.entities import AuditEvent, StaffAccessRequest, User


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def auth_env(tmp_path: Path):
    db_file = tmp_path / "auth_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)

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
                "db_file": db_file,
            }
    finally:
        auth_rate_limiter.reset()
        app.dependency_overrides.clear()
        engine.dispose()


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(settings.csrf_cookie_name)
    assert token
    return {settings.csrf_header_name: token}


def test_argon2id_password_hashing_and_bounds():
    hashed = hash_password("StrongPass!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "StrongPass!2026") is True
    assert verify_password(hashed, "WrongPass!2026") is False

    with pytest.raises(ValueError):
        hash_password("short")
    with pytest.raises(ValueError):
        hash_password("x" * 129)


def test_staff_registration_and_security_constraints(auth_env):
    client: TestClient = auth_env["client"]
    factory = auth_env["factory"]

    # Reject ADMIN self-registration (extra field forbidden).
    bad = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Malicious Admin",
            "email": "attacker@hospital.org",
            "password": "Password!123",
            "confirm_password": "Password!123",
            "role": "ADMIN",
        },
    )
    assert bad.status_code == 422

    # Valid registration creates CLINICAL_STAFF + PENDING + StaffAccessRequest.
    res = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Priya Nair",
            "email": "Priya.Nair@Hospital.ORG",
            "password": "Password!123",
            "confirm_password": "Password!123",
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "priya.nair@hospital.org"
    assert body["role"] == "CLINICAL_STAFF"
    assert body["account_status"] == "PENDING"
    assert "password_hash" not in res.text

    # Duplicate registration rejected.
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Priya Duplicate",
            "email": "priya.nair@hospital.org",
            "password": "Password!123",
            "confirm_password": "Password!123",
        },
    )
    assert dup.status_code == 409

    with session_scope(factory) as session:
        user = session.scalar(select(User).where(User.email == "priya.nair@hospital.org"))
        assert user is not None
        req = session.scalar(
            select(StaffAccessRequest).where(StaffAccessRequest.requesting_user_id == user.id)
        )
        assert req is not None
        assert req.request_status == "PENDING"


def test_pending_and_invalid_login_rejected(auth_env):
    client: TestClient = auth_env["client"]

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Arjun Rao",
            "email": "arjun@hospital.org",
            "password": "Password!123",
            "confirm_password": "Password!123",
        },
    )

    # Pending staff cannot sign in.
    pending_login = client.post(
        "/api/v1/auth/login",
        json={"email": "arjun@hospital.org", "password": "Password!123"},
    )
    assert pending_login.status_code == 403
    assert pending_login.json()["error"]["code"] == "ACCOUNT_PENDING"

    # Wrong password or unknown user returns generic 401.
    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "arjun@hospital.org", "password": "WrongPassword!"},
    )
    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@hospital.org", "password": "WrongPassword!"},
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401
    assert wrong_pw.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_full_admin_approval_staff_rbac_csrf_and_audit_flow(auth_env):
    client: TestClient = auth_env["client"]
    factory = auth_env["factory"]

    # 1. Unauthenticated /auth/me fails.
    assert client.get("/api/v1/auth/me").status_code == 401

    # 2. Provision admin securely via helper.
    with session_scope(factory) as session:
        provision_admin(
            session,
            email="admin@jatayuu.org",
            display_name="System Admin",
            password="AdminStrong!Password1",
        )

    # 3. Register two staff accounts.
    r1 = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Staff Approved",
            "email": "staff1@hospital.org",
            "password": "StaffStrong!Password1",
            "confirm_password": "StaffStrong!Password1",
        },
    )
    r2 = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Staff Rejected",
            "email": "staff2@hospital.org",
            "password": "StaffStrong!Password2",
            "confirm_password": "StaffStrong!Password2",
        },
    )
    assert r1.status_code == 201 and r2.status_code == 201

    # 4. Admin login sets HttpOnly auth cookie & CSRF cookie.
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    assert admin_login.status_code == 200
    assert admin_login.json()["role"] == "ADMIN"
    assert "password_hash" not in admin_login.text
    assert settings.auth_cookie_name in client.cookies
    assert settings.csrf_cookie_name in client.cookies

    # 5. Admin dashboard reflects live counts and model unavailability.
    dash = client.get("/api/v1/admin/dashboard")
    assert dash.status_code == 200
    dash_data = dash.json()
    assert dash_data["total_staff"] == 2
    assert dash_data["pending_requests"] == 2
    assert dash_data["approved_model_available"] is False
    assert dash_data["prediction_enabled"] is False

    # 6. List pending requests.
    reqs = client.get("/api/v1/admin/staff/requests?status=PENDING").json()["items"]
    assert len(reqs) == 2
    req1_id = next(r["id"] for r in reqs if r["email"] == "staff1@hospital.org")
    req2_id = next(r["id"] for r in reqs if r["email"] == "staff2@hospital.org")

    # 7. CSRF protection blocks state-changing POST without X-CSRF-Token.
    no_csrf = client.post(f"/api/v1/admin/staff/requests/{req1_id}/approve")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

    # 8. Approve staff1 and reject staff2.
    approve_res = client.post(
        f"/api/v1/admin/staff/requests/{req1_id}/approve",
        headers=_csrf_headers(client),
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["request_status"] == "APPROVED"
    assert approve_res.json()["account_status"] == "APPROVED"

    # Repeated approval fails cleanly.
    repeat_res = client.post(
        f"/api/v1/admin/staff/requests/{req1_id}/approve",
        headers=_csrf_headers(client),
    )
    assert repeat_res.status_code == 409

    reject_res = client.post(
        f"/api/v1/admin/staff/requests/{req2_id}/reject",
        json={"reason": "Unverified institutional affiliation"},
        headers=_csrf_headers(client),
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["request_status"] == "REJECTED"
    assert reject_res.json()["account_status"] == "REJECTED"

    # 9. Admin safety: cannot disable self / last active admin.
    admin_id = admin_login.json()["id"]
    self_disable = client.post(
        f"/api/v1/admin/staff/{admin_id}/disable",
        headers=_csrf_headers(client),
    )
    assert self_disable.status_code == 409

    # 10. Admin logs out -> protected route fails.
    logout_res = client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    assert logout_res.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    # 11. Rejected staff cannot sign in.
    rej_login = client.post(
        "/api/v1/auth/login",
        json={"email": "staff2@hospital.org", "password": "StaffStrong!Password2"},
    )
    assert rej_login.status_code == 403
    assert rej_login.json()["error"]["code"] == "ACCOUNT_REJECTED"

    # 12. Approved staff signs in -> accesses /auth/me, forbidden from /admin/*.
    staff_login = client.post(
        "/api/v1/auth/login",
        json={"email": "staff1@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert staff_login.status_code == 200
    assert staff_login.json()["role"] == "CLINICAL_STAFF"
    assert client.get("/api/v1/admin/dashboard").status_code == 403
    assert client.get("/api/v1/admin/staff").status_code == 403
    assert client.get("/api/v1/admin/audit").status_code == 403

    # 13. Staff changes password; old password rejected afterwards.
    cp_bad = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "WrongOldPassword!",
            "new_password": "StaffNew!Password1",
            "confirm_password": "StaffNew!Password1",
        },
        headers=_csrf_headers(client),
    )
    assert cp_bad.status_code == 400

    cp_ok = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "StaffStrong!Password1",
            "new_password": "StaffNew!Password1",
            "confirm_password": "StaffNew!Password1",
        },
        headers=_csrf_headers(client),
    )
    assert cp_ok.status_code == 200
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))

    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "staff1@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert old_login.status_code == 401

    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "staff1@hospital.org", "password": "StaffNew!Password1"},
    )
    assert new_login.status_code == 200

    # 14. Admin disables staff1 while staff1 holds a valid token -> staff1 loses access immediately!
    staff_cookie = client.cookies.get(settings.auth_cookie_name)
    client.cookies.clear()
    client.post(
        "/api/v1/auth/login",
        json={"email": "admin@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    staff1_id = staff_login.json()["id"]
    disable_res = client.post(
        f"/api/v1/admin/staff/{staff1_id}/disable",
        headers=_csrf_headers(client),
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["account_status"] == "DISABLED"

    # Check audit log includes expected events without sensitive data.
    audit_res = client.get("/api/v1/admin/audit?limit=50")
    assert audit_res.status_code == 200
    event_types = {e["event_type"] for e in audit_res.json()["items"]}
    assert {
        "ADMIN_PROVISIONED",
        "STAFF_REGISTERED",
        "AUTH_LOGIN_SUCCESS",
        "AUTH_LOGIN_DENIED",
        "AUTH_LOGIN_FAILED",
        "STAFF_REQUEST_APPROVED",
        "STAFF_REQUEST_REJECTED",
        "PASSWORD_CHANGED",
        "STAFF_DISABLED",
        "AUTH_LOGOUT",
    }.issubset(event_types)

    # Re-test disabled staff's previously issued token.
    client.cookies.clear()
    client.cookies.set(settings.auth_cookie_name, staff_cookie)
    assert client.get("/api/v1/auth/me").status_code == 403

    # 15. Expired and tampered tokens rejected.
    expired_token = create_access_token(
        user_id=admin_id,
        role="ADMIN",
        expires_delta=timedelta(seconds=-10),
    )
    client.cookies.set(settings.auth_cookie_name, expired_token)
    expired_res = client.get("/api/v1/auth/me")
    assert expired_res.status_code == 401
    assert expired_res.json()["error"]["code"] == "SESSION_EXPIRED"

    client.cookies.set(settings.auth_cookie_name, "tampered.jwt.token")
    tampered_res = client.get("/api/v1/auth/me")
    assert tampered_res.status_code == 401
    assert tampered_res.json()["error"]["code"] == "INVALID_TOKEN"

    # 16. Existing model-unavailable restriction preserved.
    assert client.get("/api/v1/models/approved").status_code == 503


def test_server_side_session_invalidation_on_logout_password_change_and_disable(auth_env):
    client: TestClient = auth_env["client"]
    factory = auth_env["factory"]

    with session_scope(factory) as session:
        provision_admin(
            session,
            email="sec.admin@jatayuu.org",
            display_name="Sec Admin",
            password="AdminStrong!Password1",
        )

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Sec Staff",
            "email": "sec.staff@hospital.org",
            "password": "StaffStrong!Password1",
            "confirm_password": "StaffStrong!Password1",
        },
    )
    client.post(
        "/api/v1/auth/login",
        json={"email": "sec.admin@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    reqs = client.get("/api/v1/admin/staff/requests?status=PENDING").json()["items"]
    client.post(
        f"/api/v1/admin/staff/requests/{reqs[0]['id']}/approve",
        headers=_csrf_headers(client),
    )
    client.post("/api/v1/auth/logout", headers=_csrf_headers(client))

    # Staff logs in; capture cookie #1.
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "sec.staff@hospital.org", "password": "StaffStrong!Password1"},
    )
    assert login_res.status_code == 200
    token_before_logout = client.cookies.get(settings.auth_cookie_name)
    assert token_before_logout

    # Invalid/mismatched CSRF token rejected.
    bad_csrf = client.post(
        "/api/v1/auth/logout",
        headers={settings.csrf_header_name: "wrong-csrf-token"},
    )
    assert bad_csrf.status_code == 403
    assert bad_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

    # Logout invalidates token server-side; replaying captured cookie returns 401.
    assert client.post("/api/v1/auth/logout", headers=_csrf_headers(client)).status_code == 200
    client.cookies.set(settings.auth_cookie_name, token_before_logout)
    replay_logout = client.get("/api/v1/auth/me")
    assert replay_logout.status_code == 401
    assert replay_logout.json()["error"]["code"] == "SESSION_INVALIDATED"

    # Sign in again, capture token #2, change password -> token #2 invalidated!
    client.cookies.clear()
    client.post(
        "/api/v1/auth/login",
        json={"email": "sec.staff@hospital.org", "password": "StaffStrong!Password1"},
    )
    token_before_pw_change = client.cookies.get(settings.auth_cookie_name)
    assert (
        client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": "StaffStrong!Password1",
                "new_password": "StaffStrong!Password2",
                "confirm_password": "StaffStrong!Password2",
            },
            headers=_csrf_headers(client),
        ).status_code
        == 200
    )
    client.cookies.clear()
    client.cookies.set(settings.auth_cookie_name, token_before_pw_change)
    replay_pw = client.get("/api/v1/auth/me")
    assert replay_pw.status_code == 401
    assert replay_pw.json()["error"]["code"] == "SESSION_INVALIDATED"


def test_last_admin_protection_two_admins(auth_env):
    client: TestClient = auth_env["client"]
    factory = auth_env["factory"]

    with session_scope(factory) as session:
        a1 = provision_admin(
            session,
            email="admin1@jatayuu.org",
            display_name="Admin One",
            password="AdminStrong!Password1",
        )
        a2 = provision_admin(
            session,
            email="admin2@jatayuu.org",
            display_name="Admin Two",
            password="AdminStrong!Password2",
        )
        a1_id, a2_id = a1.id, a2.id

    client.post(
        "/api/v1/auth/login",
        json={"email": "admin1@jatayuu.org", "password": "AdminStrong!Password1"},
    )
    # Disabling second admin succeeds when another active admin exists.
    res = client.post(
        f"/api/v1/admin/staff/{a2_id}/disable",
        headers=_csrf_headers(client),
    )
    assert res.status_code == 200
    assert res.json()["account_status"] == "DISABLED"

    # Disabling the remaining last active admin (self) is blocked.
    res_last = client.post(
        f"/api/v1/admin/staff/{a1_id}/disable",
        headers=_csrf_headers(client),
    )
    assert res_last.status_code == 409


def test_cookie_attributes_cors_secret_and_rate_limit(auth_env, monkeypatch):
    client: TestClient = auth_env["client"]
    factory = auth_env["factory"]

    # Secret config respects environment override without hardcoding.
    monkeypatch.setenv("SECRET_KEY", "test-only-env-secret-override-123456")
    loaded = load_settings()
    assert loaded.secret_key == "test-only-env-secret-override-123456"

    with session_scope(factory) as session:
        provision_admin(
            session,
            email="cors.admin@jatayuu.org",
            display_name="CORS Admin",
            password="AdminStrong!Password1",
        )

    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "cors.admin@jatayuu.org", "password": "AdminStrong!Password1"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login_res.status_code == 200
    set_cookies = login_res.headers.get_list("set-cookie")
    auth_cookie_hdr = next(c for c in set_cookies if settings.auth_cookie_name in c)
    assert "HttpOnly" in auth_cookie_hdr
    assert "SameSite=lax" in auth_cookie_hdr
    assert "Path=/" in auth_cookie_hdr
    assert login_res.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert login_res.headers.get("access-control-allow-credentials") == "true"

    # Narrow CORS rejects unapproved origins.
    evil_preflight = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in evil_preflight.headers

    # Rate limit protects login endpoint from brute-force bursts.
    monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 3)
    auth_rate_limiter.reset()
    for _ in range(3):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "cors.admin@jatayuu.org", "password": "WrongPassword!"},
        )
        assert r.status_code == 401
    throttled = client.post(
        "/api/v1/auth/login",
        json={"email": "cors.admin@jatayuu.org", "password": "WrongPassword!"},
    )
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"

