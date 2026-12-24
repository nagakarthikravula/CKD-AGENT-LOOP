# Clinical Parameter Validation Specification

**Application:** Jatayuu - CKD (Synthetic Research Prototype)
**Catalog Revision:** `ref-cat-v1`
**Authoritative Source:** `backend/app/core/clinical_catalog.py`
**Disclaimer:** All validation bounds define *input plausibility limits* for synthetic development workflows only. They do **not** represent clinical reference intervals, diagnostic thresholds, or an approved ML model feature contract.

## 1. Supported Parameters & Plausibility Bounds (Canonical Units)

| Parameter (`observation_type`) | Label | Category | Canonical Unit | Precision | Min (Inclusive) | Max (Inclusive) | Missing Policy |
|---|---|---|---|---:|---:|---:|---|
| `serum_creatinine` | Serum Creatinine | Kidney Function | `mg/dL` | 2 | 0.05 | 30.0 | Preserve missing; never impute 0 |
| `egfr` | eGFR | Kidney Function | `mL/min/1.73m2` | 1 | 1.0 | 200.0 | Preserve missing; never impute 0 |
| `blood_urea_nitrogen` | Blood Urea Nitrogen (BUN) | Kidney Function | `mg/dL` | 1 | 1.0 | 250.0 | Preserve missing; never impute 0 |
| `uric_acid` | Uric Acid | Kidney Function | `mg/dL` | 2 | 0.5 | 30.0 | Preserve missing; never impute 0 |
| `uacr` | Urine Albumin-to-Creatinine Ratio (UACR) | Urine Measurements | `mg/g` | 1 | 0.0 | 20000.0 | Preserve missing; never impute 0 |
| `serum_albumin` | Serum Albumin | Metabolic Measurements | `g/dL` | 2 | 0.5 | 8.0 | Preserve missing; never impute 0 |
| `blood_glucose` | Blood Glucose | Metabolic Measurements | `mg/dL` | 1 | 10.0 | 1500.0 | Preserve missing; never impute 0 |
| `hba1c` | HbA1c | Metabolic Measurements | `%` | 1 | 2.0 | 25.0 | Preserve missing; never impute 0 |
| `potassium` | Serum Potassium | Electrolytes | `mEq/L` | 2 | 1.0 | 12.0 | Preserve missing; never impute 0 |
| `sodium` | Serum Sodium | Electrolytes | `mEq/L` | 1 | 80.0 | 200.0 | Preserve missing; never impute 0 |
| `systolic_bp` | Systolic Blood Pressure | Blood Pressure | `mmHg` | 0 | 40.0 | 300.0 | Preserve missing; never impute 0 |
| `diastolic_bp` | Diastolic Blood Pressure | Blood Pressure | `mmHg` | 0 | 20.0 | 200.0 | Preserve missing; never impute 0 |
| `bmi` | Body Mass Index (BMI) | Other Clinical Parameters | `kg/m2` | 1 | 8.0 | 100.0 | Preserve missing; never impute 0 |

## 2. General Validation Rules

1. **Supported Parameter Enforcement:** Unknown `observation_type` values are rejected with HTTP 422.
2. **Finite Numeric Values:** `NaN`, `Infinity`, `-Infinity`, and non-numeric strings are rejected.
3. **Unit Validation & Normalization:** Submitted `unit` strings are normalized via `UNIT_ALIASES` (case-insensitive) and checked against `supported_units`. Unsupported units are rejected with HTTP 422.
4. **Canonical Bounds Check:** Values are first converted to the parameter's `canonical_unit`, then checked against `[min_value, max_value]` (inclusive). Out-of-range values are rejected with HTTP 422.
5. **Timestamp Policy:** `observed_at` is normalized to UTC; timestamps more than 10 minutes in the future (`> now_utc + 10m`) are rejected.
6. **Atomic Bulk Entry:** `POST /api/v1/patients/{patient_id}/observations/bulk` rejects duplicate `observation_type` items in a single batch and rolls back the entire transaction if any item fails validation.
7. **Blank Input Handling:** Blank fields in the UI are omitted from bulk submission and are never converted to `0`.
