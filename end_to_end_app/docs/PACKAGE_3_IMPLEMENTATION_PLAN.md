# Package 3 Implementation Plan (`APP-A08` – `APP-A12`)

## Baseline

- Branch: `feature/post-judge-app`
- Accepted Baseline Commit: `a843204f8a20fc473ffbf3113356b1c4c225c746`
- Alembic Head: `e10a1b8e3d44`

## Scope & Sequencing

1. **Schema & Auth Boundary**:
   - Incremental Alembic migration adding `patients.archived_at`, `patients.archived_by_user_id`, `clinical_observations.recorded_by_user_id`, and `assessments` snapshot/workflow fields (`prediction_status`, `clinical_notes`, `selected_observation_ids_json`, `input_snapshot_json`, `submitted_at`, `submitted_by_user_id`, `cancelled_at`) plus expanded `assessment_status` check constraint (`DRAFT`, `VALIDATED`, `SUBMITTED_AWAITING_MODEL`, `CANCELLED`, `UNAVAILABLE`, `READY_FOR_MODEL`, `COMPLETED`).
   - Add `require_clinical_staff` dependency (`role == "CLINICAL_STAFF"`, `account_status == "APPROVED"`) and allow `PATCH` in CORS.
2. **APP-A08 (Clinical Dashboard)**: `GET /api/v1/clinical/dashboard` + `StaffDashboardPage.tsx`.
3. **APP-A09 (Patient Management)**: `GET/POST /api/v1/patients`, `GET/PATCH /api/v1/patients/{id}`, `GET /summary`, `POST /archive`, `POST /restore` + `PatientsPage.tsx`, `PatientDetailPage.tsx`.
4. **APP-A10 (Observations & Trends)**: `GET/POST /api/v1/patients/{id}/observations`, `GET /{obs_id}`, `GET /trends` + `ObservationFormModal` / `HealthTrendsPage.tsx` (Recharts + tabular view).
5. **APP-A11 (CKD Assessment Workflow)**: `POST/GET /api/v1/assessments`, `GET/PATCH /{id}`, `POST /validate`, `POST /submit`, `POST /cancel`, `GET /patients/{id}/assessments` + 5-step `NewAssessmentPage.tsx` & `AssessmentHistoryPage.tsx` & `AssessmentDetailPage.tsx`.
6. **APP-A12 (Verification & Closure)**: Backend pytest expansion, Playwright Workflows A–F, clean-room reproduction, 8 Package 3 docs, `PACKAGE_3_FINAL_CLOSURE_EVIDENCE.zip`, Git commit & push.
