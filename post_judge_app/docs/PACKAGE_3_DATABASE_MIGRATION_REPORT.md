# Package 3 Database Migration Report (`05464d525cfc`)

- **Previous Revision**: `e10a1b8e3d44` (`add_user_token_version`)
- **Current Head Revision**: `05464d525cfc` (`package3_clinical_workflows`)
- **Migration File**: `backend/alembic/versions/05464d525cfc_package3_clinical_workflows.py`

## Schema Changes

1. `patients`: added `archived_at` (`DateTime(timezone=True)`, nullable) and `archived_by_user_id` (`String(36)`, FK -> `users.id`, `ON DELETE SET NULL`).
2. `clinical_observations`: added `recorded_by_user_id` (`String(36)`, FK -> `users.id`, `ON DELETE SET NULL`).
3. `assessments`:
   - Added `prediction_status` (`String(32)`, `server_default='UNAVAILABLE'`, check constraint `prediction_status IN ('UNAVAILABLE', 'NOT_EXECUTED')`).
   - Added `clinical_notes`, `selected_observation_ids_json`, `input_snapshot_json`, `submitted_at`, `submitted_by_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `cancelled_at`.
   - Expanded `ck_assessments_valid_assessment_status` to allow `DRAFT`, `VALIDATED`, `SUBMITTED_AWAITING_MODEL`, `CANCELLED`, `UNAVAILABLE`, `READY_FOR_MODEL`, `COMPLETED`.

## Migration Preservation & Foreign-Key Integrity Evidence

- **Historical V1 Verification**: Initial test inserted `20` synthetic patients and `80` observations (`4` per patient) at `e10a1b8e3d44` and upgraded to `05464d525cfc` (`INC_MIGRATION_OK rev=05464d525cfc patients=20 observations=80`).
- **Full-Baseline V2 Verification (`P3-Q01` & `P3-Q02`)**: Initialized disposable SQLite DB at `e10a1b8e3d44` with `users: 2`, `staff_access_requests: 1`, `patients: 20`, `clinical_observations: 320` (full 4-parameter × 4-timepoint synthetic baseline), `assessments: 1`, `audit_events: 1`. After upgrading to `05464d525cfc`:
  - All row counts and canonical SHA-256 digest (`6097cf741bf4d9a4ec563e1f14261b9a410fbc63bc7714da6c300523b138bb08`) matched 100% (`Exact Match: True`).
  - `PRAGMA foreign_keys = 1`, `PRAGMA foreign_key_check` = `0` violations, `PRAGMA integrity_check` = `ok`, invalid FK insert rejected with `IntegrityError`, and `alembic heads` reports a single head (`05464d525cfc`).
