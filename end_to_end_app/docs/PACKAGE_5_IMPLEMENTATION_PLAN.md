# Package 5 — Implementation Plan

- **Starting Baseline:** `d045fbc4d49ffa567d2810c44ab076fbd4531a97` (`APP: complete Package 4 final qualification closure`)
- **Alembic Starting Head:** `7ca67947a9bd`
- **Baseline Regression:** 51 backend tests passed (`14.46s`), 7 Playwright tests passed (`14.8s`), Vite main JS bundle `780.02 kB` (`222.48 kB` gzip).

## Workstreams

1. **Database & Alembic (`a1b2c3d4e5f6` -> `7ca67947a9bd`):**
   - Extend `worklist_items` with `notes` (`Text`, nullable) and `is_active` (`Boolean`, default `True`), plus partial unique index `uq_worklist_active_owner_patient` on `(assigned_to_user_id, patient_id) WHERE is_active = 1`.
   - Add `user_settings` table (`user_id` unique FK, `worklist_capacity IN (100, 200, 300)`, `default_page_size IN (10, 20, 50)`, `compact_density` boolean).
   - Enable `PRAGMA busy_timeout = 5000` on SQLite connections for clean concurrent write serialization.
2. **APP-A18 & APP-A19 (Worklist & Capacity Management):**
   - Owner-scoped personal worklist endpoints under `/api/v1/worklists/current*` and `/api/v1/worklists/current/capacity`.
   - Atomic capacity locking via `user_settings` row update before occupancy count + insert, and atomic conditional `UPDATE` for capacity reduction.
   - Patient archival deactivates active worklist memberships without deleting patient/clinical records; restoration does not silently reactivate worklist items.
3. **APP-A20 (Operational Analytics):**
   - Consolidated bounded analytics endpoint `GET /api/v1/analytics/overview` (with `range` filter `7d|30d|90d|all` or custom `date_from`/`date_to`), plus summary counts matching list endpoints with zero fabricated ML/CKD risk metrics.
4. **APP-A21 (Profile, Account Management & Settings):**
   - `PATCH /api/v1/users/me`, `GET /api/v1/users/me/settings`, `PATCH /api/v1/users/me/settings` reusing `GET /api/v1/auth/me` and `POST /api/v1/auth/change-password`.
5. **APP-A22 (Frontend Pages, Navigation & Bundle Optimization):**
   - Implement `WorklistPage.tsx`, `AnalyticsPage.tsx`, enhance `ProfileSettingsPage.tsx`, `StaffAboutPage.tsx`, add `/staff/system-status` using `SystemStatusPage.tsx`, remove `Pending` badges on Worklist/Analytics, and apply route-level `React.lazy` + `Suspense` code splitting to reduce initial JS bundle size.
6. **APP-A23 (Verification, Audit, Git Closure & Evidence Archive):**
   - Pytest (including 100/200/300 boundaries and real `ThreadPoolExecutor` concurrency), ESLint, `tsc -b`, Vite build comparison, Playwright `P5-W01`–`P5-W08`, migration preservation (`20` patients / `320` observations), clean-room reproduction, internal audit Gates A–N, Git commit/push, and `PACKAGE_5_FINAL_CLOSURE_EVIDENCE.zip`.
