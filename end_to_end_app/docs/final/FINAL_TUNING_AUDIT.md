# FINAL TUNING AUDIT — Jatayuu CKD (TUNE-01 Baseline)

- **Baseline Commit:** `a5824a805bab37073a406e6ca9b6265d42520732` (`feature/post-judge-app`)
- **Database & Migration:** `post_judge_app/data/jatayuu_ckd.db` @ Alembic `e5f6a7b8c9d0` (`48` patients)
- **Automated Regression Baseline:** `86 passed` (Backend Pytest), `12 passed` (Playwright Chromium), ESLint / `tsc -b` / `vite build` passed.

## Performance Baseline (Cloned Active DB, `SYN-DEMO-2330`)
| Operation | Measured Time (ms) |
|---|---|
| Authentication (bcrypt hash + verify) | 46.90 ms |
| Staff Dashboard (`get_clinical_dashboard`) | 8.16 ms |
| Patient Search (`SYN-DEMO-2330`) | 2.81 ms |
| Patient Profile (`to_patient_response`) | 0.80 ms |
| Assessment Preparation (`prepare_patient_assessment`) | 4.35 ms |
| Feature Derivation (`prepare_published_model_inputs`) | 1.70 ms |
| Embedded Inference + Persistence (`execute_research_prediction`) | 7.49 ms |
| Assessment History (`list_assessments`) | 3.71 ms |
| PDF Generation (ReportLab) | 28.23 ms |

## Prioritized Tuning Issue Inventory

### TUNE-001 — Live Port 8000 Backend Running Global Python Without ReportLab
- **Affected Module:** Live Windows runtime process (`PID 28292` on `127.0.0.1:8000`)
- **Observed Behavior:** Port `8000` is running `C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe -m uvicorn app.main:app --reload`, which lacks `reportlab` (`ModuleNotFoundError: No module named 'reportlab'`).
- **Expected Behavior:** Backend on port `8000` runs from `post_judge_app\.venv\Scripts\python.exe` (via `START_JATAYUU.ps1`), where `reportlab 4.5.1` is installed.
- **Reproduction:** Run `C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe -c "import reportlab"` or trigger `POST /api/v1/assessments/{id}/reports` against `PID 28292`.
- **Severity:** **HIGH**
- **Proposed Correction:** Stop the global-Python uvicorn process in an elevated/owner terminal and start via `.\START_JATAYUU.ps1`.
- **Regression Risk:** Low (uses verified `.venv`).

### TUNE-002 — `PatientsPage` Fixed `PAGE_SIZE = 10` Ignores User Preferences & Hides Later Demo Patients
- **Affected Module:** `frontend/src/pages/PatientsPage.tsx` (`PAGE_SIZE = 10`)
- **Observed Behavior:** `PatientsPage` hardcodes `PAGE_SIZE = 10` and ignores `user_settings.default_page_size` (10/20/50), placing `SYN-DEMO-2330` on Page 5 unless searched.
- **Expected Behavior:** Respect `default_page_size` from `getMySettings()` (or default to `20`) and provide clear search/page-size controls.
- **Severity:** **MEDIUM**
- **Proposed Correction:** Load `default_page_size` from `getMySettings()` in `PatientsPage.tsx` (and `AssessmentHistoryPage.tsx` / `ReportsPage.tsx`) with safe fallback `20`.
- **Regression Risk:** Low.

### TUNE-003 — `NewAssessmentPage` Fixed `limit: 100` Dropdown Fetch Without Server-Side Debounced Query Alignment
- **Affected Module:** `frontend/src/pages/NewAssessmentPage.tsx`
- **Observed Behavior:** Initial dropdown fetch uses `limit: 100`; if total active patients exceeds 100, patients beyond 100 will not appear until typed in search.
- **Expected Behavior:** Keep server-side search primary and show total count / prompt when `total > items.length`.
- **Severity:** **LOW**
- **Proposed Correction:** Display a subtle `"Showing X of Y active patients — use search to filter"` hint when `total > items.length`.
- **Regression Risk:** Very low.

### TUNE-004 — `AnalyticsPage` Displays Static `"Unavailable"` Badge on Model & Risk Analytics Card
- **Affected Module:** `frontend/src/pages/AnalyticsPage.tsx` (line 241)
- **Observed Behavior:** Card shows a static `Unavailable` badge without distinguishing research prediction statistics vs disabled approved clinical model.
- **Expected Behavior:** Align with staff-portal rules (remove confusing generic `"Unavailable"` badge or display actual persisted research prediction counts).
- **Severity:** **LOW**
- **Proposed Correction:** Update the card in `AnalyticsPage.tsx` to accurately reflect persisted research vs approved clinical boundaries.
- **Regression Risk:** Low.

### TUNE-005 — Decorative `Bell` Icon in `AppShellLayout` Top Bar Has No Interaction
- **Affected Module:** `frontend/src/layouts/AppShellLayout.tsx` (line 169)
- **Observed Behavior:** Top-right notification bell icon renders statically with `aria-hidden="true"` and no tooltip or action.
- **Expected Behavior:** Either remove decorative icon or wire a lightweight status/notification popover (e.g., pending staff requests count for Admin).
- **Severity:** **COSMETIC**
- **Proposed Correction:** Remove decorative `Bell` or add lightweight accessible status indicator.
- **Regression Risk:** Very low.

### TUNE-006 — Starlette `httpx` Deprecation Warning in Pytest
- **Affected Module:** `backend` test suite (`fastapi.testclient`)
- **Observed Behavior:** `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
- **Expected Behavior:** Documented benign dependency warning (no runtime impact).
- **Severity:** **COSMETIC**
- **Proposed Correction:** Defer until Starlette/FastAPI major upgrade.
- **Regression Risk:** None.
