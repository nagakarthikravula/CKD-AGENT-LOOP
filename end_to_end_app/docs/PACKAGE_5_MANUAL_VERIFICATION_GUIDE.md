# Package 5 — Manual Verification Guide

1. **Backend Startup (`post_judge_app/backend/`):**
   - Run `..\.venv\Scripts\alembic.exe upgrade head`
   - Run `..\.venv\Scripts\python.exe -m app.database.seed`
   - Run `..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
2. **Frontend Startup (`post_judge_app/frontend/`):**
   - Run `npm run dev` (opens `http://127.0.0.1:5173`)
3. **Database & Preference Storage:**
   - SQLite DB: `post_judge_app/data/jatayuu_ckd.db`
   - Worklists table: `worklist_items` (scoped by `assigned_to_user_id`, `is_active = 1`)
   - Preferences & capacity table: `user_settings` (`worklist_capacity`, `default_page_size`, `compact_density`)
   - Safe inspection: `sqlite3 data/jatayuu_ckd.db "SELECT worklist_capacity, default_page_size FROM user_settings;"`
4. **Admin Provisioning & Staff Approval:**
   - Run `..\.venv\Scripts\python.exe -m app.cli.create_admin` (prompts securely via `getpass`; no embedded passwords).
   - Register staff at `/register`, approve at `/admin/staff/requests`.
5. **Operational Workflows:**
   - `/staff/worklist`: Add synthetic patient, switch capacity `100`/`200`/`300`, search/filter/sort, update manual status, remove item (patient remains intact).
   - `/staff/analytics`: Inspect synthetic aggregates and charts across `7d`/`30d`/`90d`/`all` and verify `Model & Risk Analytics: Unavailable`.
   - `/staff/profile`: Update display name, save preferences, change password (redirects to `/login` after session invalidation).
   - `/staff/reports`: Generate, preview, and download synthetic PDF reports.
