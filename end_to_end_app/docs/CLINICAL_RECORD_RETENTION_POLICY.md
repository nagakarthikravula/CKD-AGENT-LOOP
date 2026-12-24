# Clinical Record Retention Policy

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Authoritative Implementation:** `backend/app/services/admin_service.py`, `backend/app/services/assessment_service.py`, `backend/app/services/report_service.py`, `backend/app/services/patient_service.py`

## 1. Staff Deactivation and Archival

- Physical deletion of staff user accounts is prohibited. Administrators can `disable` (`DISABLED`) or `archive` (`ARCHIVED`) staff accounts (`POST /api/v1/admin/staff/{user_id}/disable` or `/archive`).
- Both actions immediately revoke all active JWT sessions by incrementing `users.token_version` and block future sign-ins.
- **Preserved data and attribution:** All `patients`, `clinical_observations`, `assessments` (including `input_snapshot_json`), `assessment_reports` (including PDF bytes and `content_sha256`), `worklist_items`, and `audit_events` remain intact with original `created_by_user_id`, `recorded_by_user_id`, `submitted_by_user_id`, and `generated_by_user_id` attribution.
- Re-enabling an account (`POST /api/v1/admin/staff/{user_id}/enable`) restores sign-in access without duplicating or modifying historical records.

## 2. Non-Destructive Patient, Assessment, and Report Archival

- **Patients:** Archival sets `is_active = False`, `operational_status = 'ARCHIVED'`, and deactivates active `worklist_items`, while preserving all observations, assessments, reports, and identifiers.
- **Assessments:** `POST /api/v1/assessments/{id}/archive` and `/restore` set/clear `archived_at` and `archived_by_user_id` separately from `input_snapshot_json`, leaving finalized snapshots immutable. Default listing (`GET /api/v1/assessments`) excludes archived assessments unless `archived=only` or `archived=all` is requested.
- **Reports:** `POST /api/v1/reports/{id}/archive` and `/restore` set/clear `archived_at` and `archived_by_user_id` while preserving the stored PDF file, metadata, and `content_sha256` digest.
- **Draft Cancellation:** Unfinished `DRAFT` or `VALIDATED` assessments can be cancelled via `POST /api/v1/assessments/{id}/cancel` (`CANCELLED` state); finalized records cannot be cancelled or deleted.
- **Auditability:** All archive, restore, and cancellation actions emit persistent `audit_events`.
