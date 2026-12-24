# Package 3 Final Evidence Qualification Closure (`P3-Q01` – `P3-Q06`)

## P3-Q01 — Migration Preservation Discrepancy (`PASS`)
- **Root Cause**: The historical V1 inline migration script inserted `20` patients × `4` observations = `80` rows at `e10a1b8e3d44` (because `app.database.seed` already referenced the new `patients.archived_at` column), while `PACKAGE_3_DATABASE_MIGRATION_REPORT.md` conflated the `320`-observation clean-room seed count with the `80`-observation migration test.
- **Resolution**: Executed a full-baseline incremental migration test (`e10a1b8e3d44` -> `05464d525cfc`) populated with `users: 2`, `staff_access_requests: 1`, `patients: 20`, `clinical_observations: 320`, `assessments: 1`, and `audit_events: 1`. Pre- and post-migration counts and canonical SHA-256 digest (`6097cf741bf4d9a4ec563e1f14261b9a410fbc63bc7714da6c300523b138bb08`) matched 100% (`Exact Match: True`).

## P3-Q02 — Foreign-Key Integrity & Migration Safety (`PASS`)
- Migration `05464d525cfc` wraps SQLite `batch_alter_table` DDL rebuilds in `try ... finally: op.execute("PRAGMA foreign_keys=ON")` so FK enforcement is always restored even on error.
- Verified on the upgraded database: `PRAGMA foreign_keys = 1`, `PRAGMA foreign_key_check` = `0` violations, `PRAGMA integrity_check` = `ok`, invalid FK inserts rejected (`IntegrityError`), and `alembic heads` = single head (`05464d525cfc`).

## P3-Q03 — Assessment Snapshot & State-Machine Safety (`PASS`)
- **Permitted Transitions**: `DRAFT -> VALIDATED` (`/validate`), `DRAFT|VALIDATED -> DRAFT` (`PATCH`, clears `input_snapshot_json`), `DRAFT|VALIDATED -> SUBMITTED_AWAITING_MODEL` (`/submit`, captures immutable snapshot & `prediction_status="NOT_EXECUTED"`), `DRAFT|VALIDATED -> CANCELLED` (`/cancel`). `SUBMITTED_AWAITING_MODEL` and `CANCELLED` are terminal & immutable (`409`).
- **Focused Remediation**: Added an explicit `patient.is_active` check inside `submit_assessment` (`assessment_service.py`) so archiving a patient between `/validate` and `/submit` rejects submission with `409 PATIENT_ARCHIVED`. Added `test_assessment_stale_snapshot_archived_submit_and_status_injection_guards` verifying stale-snapshot invalidation, archived-patient submit rejection, and client status injection rejection (`422`).

## P3-Q04 — Playwright Coverage Evidence (`PASS`)
- **Exact Tests (`5 passed, 11.9s`)**:
  1. `auth.spec.ts:12` — `login validation, registration, pending denial, admin approval, staff RBAC, logout, and responsive layout` (Workflows E, F)
  2. `auth.spec.ts:88` — `backend failure state displays unavailable notice` (Workflow E)
  3. `auth.spec.ts:94` — `administrator can reject a staff access request and rejected user is denied sign-in` (Workflow E)
  4. `clinical.spec.ts:9` — `clinical dashboard, patient CRUD, observations, trends, assessment wizard, and responsive layout` (Workflows A, B, C, D, F)
  5. `clinical.spec.ts:108` — `unauthenticated clinical route redirects and backend failure shows error` (Workflow E)
- **Isolation**: `global-setup.ts` creates `os.tmpdir()/jatayuu-pw-*/pw_test.db` and runs isolated servers on `127.0.0.1:5175` / `127.0.0.1:8015`, leaving `data/jatayuu_ckd.db` untouched.

## P3-Q05 — Authenticated Clean-Room Clinical Workflow (`PASS`)
- Verified on an isolated copy of the final Package 3 candidate tree (`p3_q05_clean_room_auth.txt`): fresh `.venv`, `pip install`, `pip check`, `alembic upgrade head`, `seed` (`20` patients, `320` observations), approved synthetic staff login (`200`), `GET /clinical/dashboard` (`200`), `GET /patients` (`200`), `POST /observations` (`201`), `POST /assessments` (`201`), `POST /validate` (`200`), `POST /submit` (`200`, `prediction_executed=False`, snapshot saved), `GET /models/approved` (`503`), `Settings(prediction_enabled=True)` (`ValidationError`).

## P3-Q06 — Requirements Traceability & Evidence Consistency (`PASS`)
- Expanded `PACKAGE_3_REQUIREMENTS_TRACEABILITY.md` to 16 granular requirement rows across `APP-A08`–`APP-A12`, `DB`, `SEC`, and `FE`.
- Reconciled historical `9.69s` vs `10.07s` (46 tests) vs final `9.74s` (47 tests), and historical `80`-observation migration test vs full `320`-observation preservation test.
