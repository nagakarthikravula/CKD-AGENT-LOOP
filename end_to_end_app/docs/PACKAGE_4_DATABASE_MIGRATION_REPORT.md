# Package 4 Database Migration Report (`7ca67947a9bd`)

- **Previous Revision**: `05464d525cfc` (`package3_clinical_workflows`)
- **Current Head Revision**: `7ca67947a9bd` (`package4_assessment_reports`)
- **Migration File**: `backend/alembic/versions/7ca67947a9bd_package4_assessment_reports.py`

## Schema Additions (`assessment_reports`)
- `id` (`String(36)`, PK), `assessment_id` (FK -> `assessments.id`, `ON DELETE RESTRICT`, indexed), `generated_by_user_id` (FK -> `users.id`, `ON DELETE SET NULL`, indexed), `report_type`, `template_version`, `report_version` (unique `(assessment_id, report_version)`), `lifecycle_status` (`GENERATED` | `FAILED` | `UNAVAILABLE`), `content_sha256`, `assessment_snapshot_sha256`, `content_size_bytes` (`> 0`), `storage_key` (unique), `is_synthetic` (`= 1`), `created_at`.

## Preservation & Integrity Verification
- Incremental upgrade `05464d525cfc -> 7ca67947a9bd` verified on disposable SQLite with `users: 2`, `staff_access_requests: 1`, `patients: 20`, `clinical_observations: 320`, `assessments: 2`, `audit_events: 1`.
- Pre- and post-migration counts and canonical SHA-256 digests matched 100% (`Exact Match: True`), `PRAGMA foreign_keys = 1`, `PRAGMA foreign_key_check` = `0` violations, `PRAGMA integrity_check` = `ok`.
