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

## Verification

- Verified incremental upgrade from `e10a1b8e3d44` (with `20` seeded synthetic patients and `320` synthetic observations) to `05464d525cfc` on a disposable SQLite database (`INC_MIGRATION_OK rev=05464d525cfc patients=20 observations=320`).
- SQLite `batch_alter_table` wraps DDL rebuilds with `PRAGMA foreign_keys=OFF` / `ON` so parent-table rebuilds preserve child foreign-key rows cleanly.
