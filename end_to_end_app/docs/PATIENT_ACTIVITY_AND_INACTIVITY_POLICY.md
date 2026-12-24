# Patient Activity and Inactivity Review Policy

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Alembic Revision:** `c3d4e5f6a7b8`
**Authoritative Implementation:** `backend/app/services/patient_service.py`, `backend/app/services/admin_service.py`

## 1. Operational Activity States

Operational statuses are administrative monitoring states only and **do not** represent clinical diagnoses or CKD severity classifications.

| Operational Status | Meaning | Searchable | New Observations / Assessments |
|---|---|---|---|
| `ACTIVE` | Currently participating in routine monitoring. | Yes | Eligible |
| `INACTIVE` | Not currently participating in routine monitoring or awaiting follow-up. | Yes | Preserved; reactivate for routine workflows |
| `ARCHIVED` | Excluded from ordinary operational workflows; historical records preserved. | In Archived filter | Blocked until explicit restoration |

## 2. Meaningful Clinical Activity (`last_meaningful_activity_at`)

**Qualifying events:**
- Patient registration (`created_at` or `observed_at` when <= `now`).
- Successfully recorded clinical observations (`touch_patient_meaningful_activity(patient, observed_at)`).
- Submitted assessments (`touch_patient_meaningful_activity(patient, submitted_at)`).

**Non-qualifying events:**
- Viewing a patient profile, searching, downloading an existing report, refreshing the browser, or changing unrelated account settings.

**Historical observation rule:** `touch_patient_meaningful_activity` advances `last_meaningful_activity_at` **only** when `observed_at > last_meaningful_activity_at`. Entering a historical observation dated 120 days ago does not falsely reset inactivity to today. All timestamps are stored in UTC and displayed in `Asia/Kolkata` (`IST`).

## 3. Configurable Inactivity Review Period

- **Supported values:** `30`, `60`, `90` (provisional default), `180` days.
- **Persistence:** Stored in `system_settings` under key `patient_inactivity_review_days`.
- **Administrator endpoint:** `GET /api/v1/admin/settings` and `PATCH /api/v1/admin/settings` (Admin-only, CSRF-protected, audited via `INACTIVITY_POLICY_UPDATED`).
- **Evaluation:** Evaluated dynamically on patient retrieval and listing (`days_since_last_activity > inactivity_review_days`, provided `inactivity_reviewed_at` is null or older than `last_meaningful_activity_at`). Time elapsed never auto-archives or deletes a patient.

## 4. Manual Status Controls & Precedence

Endpoint: `POST /api/v1/patients/{patient_id}/status` (CSRF-protected, audited):
- `mark_inactive` (requires reason >= 3 chars) -> sets `operational_status = INACTIVE`, `status_source = MANUAL`.
- `reactivate` -> sets `operational_status = ACTIVE`, `status_source = MANUAL`, stamps `inactivity_reviewed_at`.
- `confirm_monitoring` -> stamps `inactivity_reviewed_at` without changing `ACTIVE` status.
- `archive` (requires reason >= 3 chars) -> sets `operational_status = ARCHIVED`, `is_active = False`, deactivates active worklist items.
- `restore` -> sets `operational_status = ACTIVE`, `is_active = True`.
