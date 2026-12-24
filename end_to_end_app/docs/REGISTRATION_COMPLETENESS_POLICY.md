# Registration Completeness Policy

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Authoritative Implementation:** `backend/app/core/clinical_catalog.py`, `backend/app/schemas/clinical.py`, `backend/app/services/patient_service.py`, `frontend/src/pages/RegisterPatientPage.tsx`

## 1. Mandatory Demographic and History Fields

- `display_name` (non-empty string, 2-120 chars)
- `synthetic_age_years` (integer, 0-120)
- `synthetic_sex` (`FEMALE`, `MALE`, `OTHER`, `UNKNOWN`)
- `diabetes_history` (`YES`, `NO`, `UNKNOWN`)
- `hypertension_history` (`YES`, `NO`, `UNKNOWN`)
- `patient_code` is assigned automatically (`SYN-XXXXXX`) on the backend using concurrency-safe `patient_sequences`; manual entry is not required.

Note: `UNKNOWN` is preserved explicitly and is never silently converted to `NO`.

## 2. Provisional Baseline Clinical Parameters (`COMPLETE` Registration)

To save a **complete** registration (`registration_mode = "COMPLETE"`), the following baseline measurements and an `observed_at` timestamp are required:
- `serum_creatinine` (Serum Creatinine)
- `systolic_bp` (Systolic Blood Pressure)
- `diastolic_bp` (Diastolic Blood Pressure)

All other 10 parameters in the 13-parameter clinical catalogue (`egfr`, `uacr`, `blood_urea_nitrogen`, `uric_acid`, `serum_albumin`, `blood_glucose`, `hba1c`, `potassium`, `sodium`, `bmi`) are optional during registration.

*Disclaimer:* These are provisional standalone application completeness rules only, not universal clinical requirements or an approved ML model feature contract (`prediction_requirement_status = UNCONFIRMED_AWAITING_MODEL_CONTRACT`).

## 3. Incomplete Registration & Resume Workflow

- When baseline measurements are unavailable, staff may save an **incomplete** registration (`registration_mode = "INCOMPLETE"`), preserving the generated `patient_code`, demographics, history responses, and any partial measurements entered.
- Incomplete patients carry `registration_status = "INCOMPLETE"` and `missing_registration_fields` listing the missing baseline parameters.
- Staff can filter by `status=incomplete` and click **Resume** (`/staff/patients/new?resume=<patient_id>`) to supply only the missing measurements via `PATCH /api/v1/patients/{id}/complete-registration` without duplicating previously recorded observations.
- Legacy patient records created prior to Alembic revision `c3d4e5f6a7b8` default to `registration_status = 'COMPLETE'` and `diabetes_history = 'UNKNOWN'`, `hypertension_history = 'UNKNOWN'` without invalidation or alteration.
