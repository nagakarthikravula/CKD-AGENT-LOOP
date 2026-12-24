# MASTER TUNING REQUIREMENTS TRACEABILITY (`TUNE-001` – `TUNE-130`)

| Phase / Range | Scope | Disposition | Verification Evidence |
|---|---|---|---|
| Phase 01 (`TUNE-001`–`TUNE-005`) | Source, runtime, DB backup, bundle SHA-256, baseline | `IMPLEMENTED_AND_VERIFIED` (`TUNE-002` partial on pre-existing global-Python PID `28292`) | `data_backup_20261224_182000`, `alembic current = e5f6a7b8c9d0` |
| Phase 02 (`TUNE-006`–`TUNE-012`) | Design system, header cleanup, accessibility, responsive | `IMPLEMENTED_AND_VERIFIED` | `AppShellLayout.tsx`, `12/12` Playwright tests |
| Phase 03 (`TUNE-013`–`TUNE-020`) | Admin welcome, compact System Summary, audit, isolation | `IMPLEMENTED_AND_VERIFIED` | `AdminDashboardPage.tsx`, `pre6_005.spec.ts` |
| Phase 04 (`TUNE-021`–`TUNE-026`) | System Status 4 cards + expandable Admin technical details | `IMPLEMENTED_AND_VERIFIED` | `SystemStatusPage.tsx`, `pre6_005.spec.ts` |
| Phase 05 (`TUNE-027`–`TUNE-032`) | Staff greeting, clean dashboard, clinical terminology | `IMPLEMENTED_AND_VERIFIED` | `StaffDashboardPage.tsx`, `clinical.spec.ts` |
| Phase 06 (`TUNE-033`–`TUNE-039`) | Server-side search, `default_page_size` pagination, patient CRUD | `IMPLEMENTED_AND_VERIFIED` | `PatientsPage.tsx`, `patient_service.py` |
| Phase 07 (`TUNE-040`–`TUNE-046`) | Readable measurement labels, unit conversions, cutoff integrity | `ALREADY_SATISFIED_AND_VERIFIED` | `clinical_catalog.py`, `test_refinement_clinical_workflows.py` |
| Phase 08 (`TUNE-047`–`TUNE-055`) | 4-step Assessment workflow, auto-retrieval, readiness, auto-predict | `IMPLEMENTED_AND_VERIFIED` | `NewAssessmentPage.tsx`, `pre6_005.spec.ts` |
| Phase 09 (`TUNE-056`–`TUNE-062`) | Single primary score, `PredictionScoreCard`, compact summary | `IMPLEMENTED_AND_VERIFIED` | `PredictionScoreCard.tsx`, `AssessmentDetailPage.tsx` |
| Phase 10 (`TUNE-063`–`TUNE-067`) | Assessment History table, readable statuses, persisted scores | `IMPLEMENTED_AND_VERIFIED` | `AssessmentHistoryPage.tsx`, `assessment_service.py` |
| Phase 11 (`TUNE-068`–`TUNE-074`) | Health Trends, Worklist, Analytics consistency | `IMPLEMENTED_AND_VERIFIED` | `AnalyticsPage.tsx`, `operational.spec.ts` |
| Phase 12 (`TUNE-075`–`TUNE-083`) | Patient-oriented PDF report, clutter removal, 3-band PDF checks | `IMPLEMENTED_AND_VERIFIED` | `pdf_report_service.py`, `test_reports_and_results.py`, `pypdf` |
| Phase 13 (`TUNE-084`–`TUNE-089`) | Profile & Settings (`FINAL-27`), About, Footer | `ALREADY_SATISFIED_AND_VERIFIED` | `ProfileSettingsPage.tsx`, `pre6_003.spec.ts` |
| Phase 14 (`TUNE-090`–`TUNE-098`) | Primary GBDT model, golden vectors, boundaries, persistence | `IMPLEMENTED_AND_VERIFIED` | `risk_classification.py`, `test_final_master_001.py` |
| Phase 15 (`TUNE-099`–`TUNE-106`) | Performance baseline & post-tuning benchmark | `IMPLEMENTED_AND_VERIFIED` | `FINAL_PERFORMANCE_BENCHMARK.md` |
| Phase 16 (`TUNE-107`–`TUNE-115`) | Auth, RBAC, CSRF, synthetic guard, approved 503 boundary | `ALREADY_SATISFIED_AND_VERIFIED` | `test_auth_and_admin.py`, `test_pre6_002_integration_boundary.py` |
| Phase 17 (`TUNE-116`–`TUNE-123`) | Isolated tests, 86 pytest, 12 Playwright, 3-band live checks | `IMPLEMENTED_AND_VERIFIED` | `86 passed`, `12 passed`, 3-band cloned DB check |
| Phase 18 (`TUNE-124`–`TUNE-130`) | Source hygiene, startup scripts, 15 docs, ZIP, Git parity | `IMPLEMENTED_AND_VERIFIED` | `START_JATAYUU.ps1`, `JATAYUU_CKD_FINAL_DELIVERABLE.zip` |
| `TUNE-131` | Browser branding (`Jatayuu-CKD` title + dual-kidney SVG favicon) | `IMPLEMENTED_AND_VERIFIED` | `frontend/index.html`, `frontend/public/favicon.svg`, `pre6_005.spec.ts` |

## Outstanding Traceability Notes
- **`TUNE-019` (`PW Synthetic Staff` contamination):** Existing `pw.staff.*` rows in `data/jatayuu_ckd.db` are preserved intact (not silently deleted); all current Pytest (`tmp_path`) and Playwright (`os.tmpdir()`) suites execute exclusively against isolated disposable databases and report directories.
- **`TUNE-002` / `AUDIT-001` (Runtime):** `START_JATAYUU.ps1` verified launching `.venv\Scripts\python.exe` (`reportlab 4.5.1`) on `127.0.0.1:8000` and Vite on `127.0.0.1:5173` (`LIVE_TITLE=Jatayuu-CKD`, `FAVICON_STATUS=200`).


## TUNE-132 through TUNE-146 — Final UI Cleanup, Analytics Accuracy & PDF Redesign
- **`TUNE-132` & `TUNE-133` & `TUNE-142`–`TUNE-145` (`backend/app/services/pdf_report_service.py`):** Redesigned A4 portrait PDF (`38pt` L/R, `36pt` top, `44pt` bottom margins) with ReportLab dual-kidney vector logo, `Jatayuu-CKD` (`20pt`) header, `Patient Information`, `Prediction Summary` (`28pt` score, risk category tint, `12 months` horizon, understandable target), `Recorded Clinical Measurements` (`repeatRows=1`, right-aligned values, `82pt` unit column), `Report Reference Information`, `KeepWithNext` section headings, and clean footer (`Jatayuu-CKD · Report <id> · Page X of Y`). Removed `Workflow Status: Awaiting model`, `SYNTHETIC DEVELOPMENT DATA — NOT FOR CLINICAL USE`, repeated `SYNTHETIC DATA — NOT FOR CLINICAL USE` footer, `Template Version`, `Snapshot SHA-256`, and `Model explanation unavailable`.
- **`TUNE-134` (`frontend/src/components/PredictionScoreCard.tsx`, `AssessmentDetailPage.tsx`):** Replaced oversized yellow warning banners with concise single-line research disclosure.
- **`TUNE-135` (`frontend/src/pages/AssessmentDetailPage.tsx`):** Removed legacy `ExplainabilityPanel` and `getAssessmentExplanations` fetch.
- **`TUNE-136` & `TUNE-140` (`frontend/src/pages/AnalyticsPage.tsx`, `backend/app/services/analytics_service.py`, `backend/app/schemas/analytics.py`):** Removed intro engineering text and bottom `Research Scope & Operational Notes` panel; added `completed_with_prediction` and `saved_without_prediction` computed from persisted `ResearchPrediction` rows (verified by `test_tune_140_analytics_persisted_prediction_counts`).
- **`TUNE-137`–`TUNE-139` (`frontend/src/pages/StaffAboutPage.tsx`, `AppShellLayout.tsx`, `SystemStatusPage.tsx`):** Cleaned staff footer (`Jatayuu-CKD · Patient Records & Assessment Management`), concise About research disclosure, and simplified Admin System Status (`Clinical deployment: Not authorized`).
- **`TUNE-146` (Visual & Regression Verification):** `87 passed, 1 warning` (Backend Pytest), `12 passed` (Playwright Chromium), ESLint / `tsc -b` / `vite build` passed; multi-band PDFs (`81.34%` High Risk for `7756341a-1322-4559-bc2d-7980cdc01a2b`, `46.03%` Moderate Risk, `6.01%` Low Risk, and No Prediction) rendered via Edge Chromium and visually inspected.

## TUNE-147 — Staff Dashboard Assessment Status Correction
- **Root Cause:** `backend/app/services/clinical_dashboard_service.py` serialized raw `Assessment` rows without joining `Patient` (`patient_code`, `display_name`) or persisted `ResearchPrediction` rows (`has_research_prediction`, `research_prediction_score_percent`, `research_risk_category`), and `frontend/src/pages/StaffDashboardPage.tsx` rendered raw internal enums (`SUBMITTED_AWAITING_MODEL`, `NOT_EXECUTED`, `VALIDATED`).
- **Fixes:** Enriched `DashboardAssessmentSummary` and `ClinicalDashboardResponse` (`completed_assessments`, `saved_without_prediction`) from `ResearchPrediction`, added `getDashboardAssessmentDisplay` in `frontend/src/utils/clinicalText.ts`, and updated `StaffDashboardPage.tsx` (`Patient`, `Status`, `Prediction`, `Risk`, `Updated`) + `Saved Assessments` summary card sub-line.
- **Verification:** `88 passed, 1 warning` (Backend Pytest including `test_tune_147_staff_dashboard_assessment_statuses`), `12 passed` (Playwright Chromium including `tune147_staff_dashboard.png`), ESLint / `tsc -b` / `vite build` passed. Preserved `7756341a-1322-4559-bc2d-7980cdc01a2b` (`81.34%`, `High Risk`).
