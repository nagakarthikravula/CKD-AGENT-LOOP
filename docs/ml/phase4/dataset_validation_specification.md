# Phase 4 Dataset Validation & CSV Parsing Specification

---

## 1. Strict CSV Parsing Specification (`ml/data_loader.py`)

- **Encoding**: Explicit strict UTF-8 (`raw_bytes.decode("utf-8", errors="strict")`); UTF-8 BOM (`\ufeff`) rejected (`DATA_ENCODING_INVALID`).
- **CSV Dialect**: `csv.reader(io.StringIO(text, newline=""), strict=True)`.
- **Headers**: Exact 42 expected V2 columns (`4` metadata + `37` ordered predictors + `1` primary target); blank/whitespace-padded headers (`DATA_CSV_INVALID`), duplicate headers (`DATA_DUPLICATE_COLUMNS`), missing columns (`DATA_SCHEMA_MISMATCH`), unexpected columns (`DATA_SCHEMA_MISMATCH` or `DATA_LEAKAGE_DETECTED`) rejected before DataFrame construction.
- **Row Integrity**: Empty datasets, blank lines, inconsistent field counts, and exact duplicate rows rejected (`DATA_CSV_INVALID`); zero silent bad-line skipping, zero silent deduplication, zero whitespace normalization of IDs or categories.
- **Missing & Null Policy**: Only exact empty string `""` is accepted as structural missingness in the 5 nullable historical float predictors. Unsupported null tokens (`NA`, `N/A`, `null`, `None`, `NaN`, `nil`, `?`, `-`, `.`) and non-finite tokens (`inf`, `-inf`, `Infinity`) are rejected (`DATA_TYPE_INVALID` / `DATA_NONFINITE_VALUE`).

---

## 2. Semantic Validation Rules (`ml/data_validator.py`)

1. **Target (`simulated_decline_5pct_12m`)**: Exact lexical `"0"` or `"1"` only (`DATA_TARGET_INVALID`). Horizon = 12 months, `clinical_validation = False`.
2. **Metadata & Grouping**:
   - `patient_id` & `landmark_id`: opaque non-empty strings (no int coercion or trimming); `landmark_id` unique (`DATA_DUPLICATE_LANDMARK`).
   - `(patient_id, prediction_month)` unique (`DATA_PATIENT_GROUP_INVALID`); `prediction_month` in `{0, 6, 12}`.
   - `split` must equal `"train"` on every row (`DATA_PARTITION_INVALID`).
   - When `require_3_landmarks_per_patient=True`, every patient must possess all three landmarks `{0, 6, 12}`.
3. **Predictor Types**:
   - `sex`: exact `"female"` or `"male"` (`DATA_TYPE_INVALID` / `DATA_MISSINGNESS_INVALID`).
   - `diabetes_history`, `hypertension_history`, `kidney_marker_abnormal`: strict integer `0` or `1`.
   - `visit_count`: strict integer `>= 0`.
   - Remaining 32 predictors: finite IEEE-754 `float64` when present.
4. **Landmark-Level Structural Missingness**:
   - `prediction_month = 0`: all 5 historical predictors (`egfr_change_12m`, `egfr_change_6m`, `egfr_slope_per_year`, `egfr_std`, `uacr_slope_per_year`) must be missing (`NaN`); other 32 must be non-missing.
   - `prediction_month = 6`: `egfr_change_12m` must be missing; other 36 predictors must be non-missing.
   - `prediction_month = 12`: all 37 predictors must be non-missing.
5. **Release-Specific V2 Counts (`enforce_v2_release_counts=True`)**: `21,000` rows, `7,000` patients (`7,000` per month), `5,305` positives, `15,695` negatives, `14,000` missing `egfr_change_12m`, `7,000` missing each for the other 4 historical features.
6. **Zero-Variance Predictor (`M1-P2D-007`)**: `months_since_last_visit` (or any observed constant predictor) is recorded in `DatasetValidationReport.constant_predictors_observed` and preserved in `X` (never globally dropped in Phase 4).
