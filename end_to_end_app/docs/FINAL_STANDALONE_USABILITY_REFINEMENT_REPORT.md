# Final Standalone Clinical Usability, Record Preservation & Patient Activity Refinement Report (`REF2-01` – `REF2-07`)

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Branch:** `feature/post-judge-app`
**Starting Baseline Commit:** `10694d1843365ee4eb08d429a4dcca67d8de4151`
**Alembic Revision:** `c3d4e5f6a7b8` (upgraded from `b2c3d4e5f6a7`)
**Disposition:** `FINAL_STANDALONE_USABILITY_REFINEMENT_COMPLETE_READY_FOR_ACCEPTANCE`

## 1. REF2-01 through REF2-07 Dispositions

| Requirement | Disposition | Summary of Changes |
|---|---|---|
| **REF2-01** | **PASS** | Replaced technical registration helper text (`SYN-000021` / database phrasing) with clear clinical guidance (`Create a patient profile to maintain clinical records, monitor kidney health and manage follow-up assessments.` and `Patient identifier assigned automatically.`). Preserved synthetic-only notices. |
| **REF2-02** | **PASS** | Implemented full-page 3-step `RegisterPatientPage` (`/staff/patients/new` & `?resume=<id>`): (1) Patient Details (`display_name`, `synthetic_age_years`, `synthetic_sex`, `diabetes_history`, `hypertension_history`), (2) Clinical Information (13 grouped parameters, unit selectors, `observed_at`), (3) Review & Register. Provisional baseline completeness requires `serum_creatinine`, `systolic_bp`, `diastolic_bp`; `Save Incomplete Registration` and `Resume & Complete Registration` preserve observations without duplication. |
| **REF2-03** | **PASS** | Added non-destructive `Clear / Change Patient` and `Cancel Draft` in `NewAssessmentPage`; added `POST /api/v1/assessments/{id}/archive` & `/restore`, `POST /api/v1/reports/{id}/archive` & `/restore`, and archive filters in `AssessmentHistoryPage` and `ReportsPage`. Finalized snapshots and PDF SHA-256 digests remain immutable. |
| **REF2-04** | **PASS** | Added `frontend/src/utils/clinicalText.ts` to map internal status/error terminology (`Awaiting results`, `Results unavailable`, `Assessment results are currently unavailable.`) while preserving backend enum contracts and synthetic-use warnings. |
| **REF2-05** | **PASS** | Refined `StaffAboutPage` with KDIGO 3-month CKD definition, risk factors, lab marker explanations, regular monitoring awareness, and KDIGO/NIDDK/NKF reference links; verified responsive layout across desktop (`1280x800`), tablet (`768x1024`), and mobile (`390x844`) with zero horizontal overflow. |
| **REF2-06** | **PASS** | Added `ARCHIVED` staff status (`POST /api/v1/admin/staff/{id}/archive`), incrementing `token_version` to revoke active sessions and blocking future login without deleting any user or clinical records. Verified all patients, observations, assessments, snapshots, reports, PDF bytes, and original staff attribution remain intact. |
| **REF2-07** | **PASS** | Implemented `ACTIVE`, `INACTIVE`, and `ARCHIVED` patient operational statuses, `last_meaningful_activity_at` tracking (historical observation entry does not falsely reset activity), configurable inactivity review period (`30`/`60`/`90`/`180` days, default `90`) via `system_settings` and `GET/PATCH /api/v1/admin/settings`, and manual status controls (`POST /api/v1/patients/{id}/status`). |

## 2. Outstanding Qualification Dispositions (`REF-Q01` – `REF-Q09`)

- **REF-Q01:** All 13 parameter bounds in `backend/app/core/clinical_catalog.py` are documented as provisional synthetic input guardrails (e.g., KDIGO / clinical chemistry plausibility bounds), distinct from healthy reference intervals.
- **REF-Q02:** All 9 unit-convertible parameters verified with bidirectional test vectors in `test_ref_q02_all_unit_conversion_test_vectors` (`backend/tests/test_ref2_usability_and_retention.py`); BUN `mmol/L` labeled as urea equivalent (`0.357` factor).
- **REF-Q03:** Assessment draft creation permits incomplete drafts; validation requires demographics + selected observations; standalone baseline registration completeness documented in `REGISTRATION_COMPLETENESS_POLICY.md`.
- **REF-Q04:** Migration `b2c3d4e5f6a7` -> `c3d4e5f6a7b8` verified with exact SHA-256 parity across users, access requests, 20 patients, 320 observations, assessments, `assessment_reports`, legacy PDF bytes, and `user_settings`.
- **REF-Q05 & REF-Q06:** Full backend (`65 passed`) and Playwright (`9 passed`) assertions plus desktop, tablet, and mobile screenshots captured and inspected.
- **REF-Q07:** Corrected PDF footer truncation in `pdf_report_service.py` (`Report: <8-char> | Assessment: <8-char> | Template: <ver>`) and included `patient.display_name` in finalized assessment snapshots; verified on 1-page and 2-page sample PDFs.
- **REF-Q08:** Package 5 concurrency/capacity tests (`test_package5_operational.py`) preserved and passing.
- **REF-Q09:** Clean-room runtime manifest and Git SHA synchronization recorded in evidence archive.

## 3. Verification Summary

- **Dependency Check:** `pip check` -> `No broken requirements found.`
- **Backend Pytest:** `65 passed, 1 warning in 24.23s`.
- **Frontend Checks:** `npm run lint`, `npx tsc -b`, `npm run build` passed (`0` errors).
- **Playwright Chromium Suite:** `9 passed` across `auth.spec.ts`, `clinical.spec.ts`, `operational.spec.ts`, `reports.spec.ts`, and `ref2.spec.ts`.
- **Safety Invariants:** `PREDICTION_ENABLED=false`, `GET /api/v1/models/approved` returns HTTP `503`, `0` prediction rows, `0` explanation rows.
