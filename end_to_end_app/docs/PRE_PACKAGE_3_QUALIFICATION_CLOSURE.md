# Pre-Package 3 Final Evidence Qualification Closure (`Q01` – `Q05`)

## Q01 — Playwright Coverage (`PASS`)

All 3 Playwright tests in `frontend/tests/auth.spec.ts` passed (`3 passed, 9.5s`) in Chromium against an isolated disposable SQLite database (`pw_test.db`) and isolated test servers (`127.0.0.1:5175` / `127.0.0.1:8015`):

1. **`login validation, registration, pending denial, admin approval, staff RBAC, logout, and responsive layout`** (`auth.spec.ts:12`):
   - Asserts unauthenticated `/` redirects to `/login` and empty submission triggers validation alert (`"valid email address"`).
   - Registers a generated synthetic staff account on `/register`, asserts redirect to `/registration-status` and `"Pending Administrator Approval"`.
   - Attempts login as pending staff and asserts `"pending administrator approval"` alert.
   - Signs in as generated test admin, asserts `/admin/dashboard` and `"Pending Requests"`.
   - Navigates to `/admin/staff/requests`, approves the pending staff request via confirmation dialog, and asserts `"Approved"`.
   - Signs out admin, signs in as approved clinical staff, asserts `/staff/dashboard` and welcome banner, navigates to `/admin/dashboard` and asserts redirect back to `/staff/dashboard`.
   - Checks desktop (`1280x800`) zero horizontal overflow and mobile (`390x844`) navigation drawer (`Open navigation`), signs out, and confirms `/staff/dashboard` redirects to `/login`.
2. **`backend failure state displays unavailable notice`** (`auth.spec.ts:88`):
   - Aborts `**/api/v1/auth/me` and asserts `"Backend service unavailable"` is rendered.
3. **`administrator can reject a staff access request and rejected user is denied sign-in`** (`auth.spec.ts:94`):
   - Registers a second generated synthetic staff account, signs in as admin, navigates to `/admin/staff/requests`, rejects the request with a reason via confirmation dialog, signs out, and asserts rejected user sign-in fails with `"not approved"`.

## Q02 — Clean-Room Reproduction (`PASS`)

The three initial failures during clean-room reproduction were **test-script invocation errors** in `git archive` path/directory handling—**not** application defects:

1. `git archive --format=zip HEAD:post_judge_app` unpacked files when `work_dir` / path resolution mismatched, causing `FileNotFoundError` on `shutil.copy2`.
2. `git archive --format=zip HEAD -o ... post_judge_app` with CWD already inside `post_judge_app/` failed (`pathspec 'post_judge_app' did not match any files`).
3. `git archive --format=zip HEAD:.` failed (`not a valid object name: HEAD:.`).

**Correction**: Running `git archive --format=zip HEAD -o <zip> post_judge_app` with `cwd=".."` (repository root) exported the committed `post_judge_app/` tree cleanly. The clean-room run then passed end-to-end: fresh `.venv`, `pip install -r backend/requirements.txt`, `alembic upgrade head`, `python -m app.database.seed` (`20` patients, `320` observations), `pytest -q` (`42 passed, 1 warning in 5.77s`), `npm ci`, `npm run build`, and live endpoints (`/api/health=200`, `/api/v1/health=200`, `/api/v1/health/db=200`, `/api/v1/models/approved=503`).

## Q03 — Virtual Environment Consistency (`PASS`)

- **Primary backend regression Python**: `C:\Users\ASUS\OneDrive\Documents\VSCode,Note\project\CKD-AGENT-LOOP\post_judge_app\.venv\Scripts\python.exe` (Python `3.12.0`).
- **Clean-room regression Python**: `<temp_dir>\post_judge_app\.venv\Scripts\python.exe` (Python `3.12.0`).
- **Resolution**: `backend/.venv` does not exist; the single project virtual environment lives at `post_judge_app/.venv`, consistent with `readme.md` and `COMBINED_VERIFICATION_REPORT.md`.

## Q04 — Dependency Warning (`PASS`)

- **Observed warning**: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` emitted once during pytest collection from `.venv\Lib\site-packages\fastapi\testclient.py:1` (`fastapi==0.168.1`, `starlette==1.11.2`, `httpx==0.29.0`).
- **Impact**: Zero functional impact on runtime behavior or test assertions.
- **Remediation recommendation**: Defer `httpx2` / FastAPI-Starlette alignment to a dedicated dependency-upgrade window rather than altering pinned dependencies unnecessarily.

## Q05 — Evidence Packaging (`PASS`)

`PRE_PACKAGE_3_FINAL_CLOSURE_EVIDENCE.zip` is generated outside the tracked repository with all 6 markdown/JSON reports, sanitized test/migration/clean-room/Git-sync evidence logs, and a `SHA256SUMS.txt` manifest, containing zero credentials, databases, virtual environments, or real patient data.
