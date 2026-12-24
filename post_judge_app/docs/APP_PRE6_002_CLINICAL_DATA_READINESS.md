# APP-PRE6-002 Clinical Data & Encounter Readiness

## 1. Timestamp & Historical Retrieval Semantics

- `observed_at` (measurement timestamp) is stored in UTC and displayed in `Asia/Kolkata` (`IST`), distinct from server recording timestamp `created_at`.
- Backdated observations are accepted and do **not** falsely advance `last_meaningful_activity_at` beyond newer activity.
- `backend/app/services/observation_service.py::list_patient_observations_as_of` retrieves observations with `observed_at <= cutoff_utc` in ascending chronological order, excluding future measurements and supporting authorized historical reconstruction for archived patients (`include_archived_patient=True`).

## 2. Clinical Encounter Identity Analysis (`PRE6-02.04`)

- **Current Schema:** `clinical_observations` does not have an `encounter_id` column; bulk entry assigns a shared `observed_at` timestamp to measurements recorded together.
- **Finding:** Grouping by `(patient_id, observed_at)` or calendar date can approximate visits for single-visit-per-day synthetic records, **but cannot distinguish two separate clinical encounters on the exact same date** if `observed_at` is normalized to date-only.
- **Recommendation (Deferred Schema):** Do **not** add an `encounters` table during APP-PRE6-002. If Member 1's `visit_count` definition requires encounter-level grouping distinct from `observed_at` timestamps, introduce an optional `clinical_encounters` table and nullable `encounter_id` FK on `clinical_observations` in Package 6.

## 3. Additional Clinical Parameters Readiness (`PRE6-02.03`)

- **Urine Albumin (`urine_albumin_ug_ml`) & Urine Creatinine (`urine_creatinine_mg_dl`):** Present in Member 1's 37 predictors, absent from `clinical_catalog.py`. Must remain distinct from `uacr` (`mg/g`), `serum_albumin` (`g/dL`), and `serum_creatinine` (`mg/dL`). Deferred to Package 6 catalog extension.
- **Hemoglobin:** Requested by owner for clinical utility; **not** among the 37 ML predictors and distinct from `hba1c` (`%`). Deferred until Package 6/post-integration.
