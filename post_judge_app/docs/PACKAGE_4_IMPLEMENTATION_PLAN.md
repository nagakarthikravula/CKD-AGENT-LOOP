# Package 4 Implementation Plan (`APP-A13` – `APP-A17`)

## Baseline

- Branch: `feature/post-judge-app`
- Accepted Starting Commit: `6631da1f84770175706188f47a2ff863cdf86865` (preserving user's `RegisterPage.tsx` changes)
- Alembic Head: `05464d525cfc`

## Scope & Sequencing

1. **Dependencies & Storage Config**:
   - Install `reportlab` (PDF generation) and `pypdf` (PDF content/page verification in tests).
   - Add `report_storage_dir` (default `APP_ROOT/data/reports`, ignored by Git) and `max_report_bytes` (`5 MiB`) to `Settings`.
2. **Database Schema & Migration**:
   - Add `AssessmentReport` (`assessment_reports`) via incremental Alembic migration on `05464d525cfc`.
3. **APP-A13 (Assessment Results & Detailed Review)**:
   - `GET /api/v1/assessments/{assessment_id}/results` backed by immutable snapshot + `AssessmentDetailPage.tsx` (`/staff/assessments/:assessmentId` and `/staff/assessments/:assessmentId/results`).
4. **APP-A14 (Inactive Explainability Interface)**:
   - `GET /api/v1/assessments/{assessment_id}/explanations` returning fail-closed unavailable states (`MODEL_UNAVAILABLE` / `ASSESSMENT_NOT_SUBMITTED`) + `ExplainabilityPanel.tsx`.
5. **APP-A15 & APP-A16 (Secure PDF Generation & Report Management)**:
   - `POST /api/v1/assessments/{assessment_id}/reports`, `GET /api/v1/reports`, `GET /api/v1/reports/{report_id}`, `GET /api/v1/reports/{report_id}/download`, `GET /api/v1/reports/{report_id}/preview`.
   - `ReportsPage.tsx` (`/staff/reports`) and `ReportPreviewPage.tsx` (`/staff/reports/:reportId`) using authenticated `Blob` object URLs.
6. **APP-A17 (Verification, Visual PDF Inspection, Docs, Evidence ZIP & Git Closure)**:
   - Backend Pytest expansion, Playwright Workflows A–F, visual PDF inspection, authenticated clean-room workflow, 10 mandatory Package 4 docs, `PACKAGE_4_FINAL_CLOSURE_EVIDENCE.zip`, and Git push to `origin feature/post-judge-app`.
