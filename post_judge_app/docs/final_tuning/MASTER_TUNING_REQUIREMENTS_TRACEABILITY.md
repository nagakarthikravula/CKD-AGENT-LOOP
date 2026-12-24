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
