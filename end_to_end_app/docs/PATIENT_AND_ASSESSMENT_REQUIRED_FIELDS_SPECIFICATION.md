# Patient and Assessment Required Fields Specification

**Application:** Jatayuu - CKD (Synthetic Research Prototype)

## 1. Patient Registration (`POST /api/v1/patients`)

| Field | Requirement | Details |
|---|---|---|
| `display_name` | **Required** | Non-empty synthetic display name (trimmed, max length enforced by schema). |
| `synthetic_age_years` | **Required** | Integer age in years (`0`–`120`). |
| `synthetic_sex` | **Required** | Enumerated synthetic sex (`FEMALE`, `MALE`, `OTHER`, `UNKNOWN`). |
| `patient_code` | **Optional / Auto-generated** | Omitted in UI registration form. When omitted, backend atomically allocates `SYN-XXXXXX` (e.g., `SYN-000021`) using `patient_sequences` under `BEGIN IMMEDIATE` SQLite transaction isolation. Existing/seed codes are preserved and never reused after archival. |

## 2. Clinical Observations (`POST /api/v1/patients/{id}/observations` and `/observations/bulk`)

- **Individual parameters are optional:** Staff record only the clinical parameters actually available at the encounter.
- **No zero imputation:** Blank fields are omitted (or explicitly flagged `is_missing=true` with `numeric_value=null`).
- **Timestamps:**
  - `observed_at`: Defaults to current local time in UI; normalized and stored as UTC; displayed in `Asia/Kolkata` (`IST`). Future timestamps `> now + 10m` are rejected.
  - `created_at`: Server-assigned UTC recording timestamp.

## 3. CKD Assessments (`POST /api/v1/patients/{id}/assessments`, `/validate`, `/submit`)

- **Workflow fields:** `assessment_cutoff_at` (required, UTC-normalized), optional `clinical_notes`, and optional `selected_observation_ids`.
- **Snapshot & Immutability:** Validation constructs a deterministic canonical snapshot (`input_snapshot_json`). Submission freezes the snapshot and transitions `assessment_status` to `SUBMITTED_AWAITING_MODEL` with `prediction_status = NOT_EXECUTED`.
- **Model contract status:** `prediction_requirement_status` remains `UNCONFIRMED_AWAITING_MODEL_CONTRACT`; `PREDICTION_ENABLED=false` is strictly enforced and `/api/v1/models/approved` returns HTTP `503`.
