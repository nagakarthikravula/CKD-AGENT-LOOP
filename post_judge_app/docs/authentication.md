# Authentication & Session Security (`APP-A06`)

## Overview

Jatayuu – CKD implements Argon2id password hashing, short-lived signed JWT session cookies (`HttpOnly`, `SameSite=Lax`), double-submit CSRF protection, and server-side role/status enforcement.

## Administrator Provisioning

Provision the initial administrator explicitly from `post_judge_app/backend` using a non-echoing password prompt (`getpass`):

```cmd
..\.venv\Scripts\python.exe -m app.cli.create_admin
```

No default administrator account or password is created on application startup.

## Registration & Login Workflow

1. Public registration (`POST /api/v1/auth/register`) always creates a `CLINICAL_STAFF` user with `account_status="PENDING"` and an associated `StaffAccessRequest` (`PENDING`). Self-selection of `ADMIN` is rejected (`422`).
2. Pending, rejected, or disabled accounts are denied sign-in (`403`).
3. Approved users receive a signed `HS256` JWT in `jatayuu_access_token` (`HttpOnly`, `SameSite=Lax`) and a CSRF token in `jatayuu_csrf_token`.
4. All state-changing authenticated requests (`POST`) require `X-CSRF-Token` matching `jatayuu_csrf_token`.
5. **Server-side session invalidation (`users.token_version`)**: Each JWT embeds `"tv": user.token_version`. Logout, password change, and account disablement increment `user.token_version`, immediately invalidating all previously issued tokens even before JWT `exp`.
6. **Abuse protection**: `POST /api/v1/auth/login` and `POST /api/v1/auth/register` are protected by a sliding-window rate limiter (`429 RATE_LIMIT_EXCEEDED`).

## Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/auth/register` | Public | Register clinical staff request |
| `POST` | `/api/v1/auth/login` | Public | Authenticate approved user |
| `POST` | `/api/v1/auth/logout` | Cookie + CSRF | Clear session & CSRF cookies |
| `GET` | `/api/v1/auth/me` | Cookie | Return current authorized user |
| `POST` | `/api/v1/auth/change-password` | Cookie + CSRF | Update password (Argon2id) |
