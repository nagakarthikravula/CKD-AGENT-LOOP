# Dataset, Feature Schema, Preprocessing, and Evaluation Protocol

- **Authorized Dataset Package**: `CKD_ML_Handover_V2` (`data/`)
- **Dataset Version**: `V2` | **Feature Schema Version**: `2.0` | **Clinical Validation**: `false`
- **Primary Target**: `simulated_decline_5pct_12m` (Binary classification: `1` = simulated eGFR decline >= 5% at **exactly** 12 months; `0` = otherwise)

---

## 1. Authorized V2 Dataset Contract (Verified in Phase 1)

| Property | Training (`train.csv`) | Validation (`validation.csv`) |
|---|---:|---:|
| Records | 21,000 | 4,500 |
| Unique patients | 7,000 | 1,500 |
| Positive targets (`= 1`) | 5,305 (25.2619%) | 1,081 (24.0222%) |
| Negative targets (`= 0`) | 15,695 (74.7381%) | 3,419 (75.9778%) |
| Total columns | 42 | 42 |
| Authorized predictors | 37 | 37 |
| Landmarks per patient | 3 (`prediction_month` in `{0, 6, 12}`) | 3 (`prediction_month` in `{0, 6, 12}`) |
| Patient / landmark overlap across splits | 0 / 0 | 0 / 0 |

### 1.1 Five-Way Column Classification (Strict Boundary)

1. **Authorized Input Feature Schema (37 Predictors)**: Exact 37-column allowlist from `reports/ml/phase1/feature_manifest.json` / `data/schema/feature_schema.json` (36 numeric + 1 categorical `sex`). Predictor eligibility is **never** inferred from numeric datatype alone.
2. **Transformed Model Feature Schema**: Output columns produced inside a training-fitted `ColumnTransformer` (e.g., after one-hot encoding `sex`, appending missingness indicators, and optionally dropping constant features). Tracked explicitly in `ArtifactManifest.transformed_feature_metadata`.
3. **Metadata Used for Grouping & Integrity Only (4 Columns)**:
   - `landmark_id`, `patient_id`, `prediction_month`, `split`.
   - All 4 **must be excluded** from model feature matrices (`X`). `patient_id` is used internally only for grouped splitting and overlap verification.
4. **Primary Target Column (1 Column)**: `simulated_decline_5pct_12m`.
5. **Prohibited Future-Outcome Columns (4 Optional Columns in `*_optional_targets.csv`)**:
   - `simulated_decline_10pct_12m`, `simulated_decline_15pct_12m`, `simulated_decline_20pct_12m`, `future_egfr_change_12m`.
   - Must **never** enter `X` or training-time preprocessing.

---

## 2. Leakage-Safe Preprocessing Strategy (Phase 5 Blueprint)

All preprocessing steps must reside inside a single serializable `scikit-learn` `Pipeline` / `ColumnTransformer` fitted exclusively on the current training fold.

### 2.1 Numeric Predictors (36 Columns)
- **Imputation**: Median imputation (`SimpleImputer(strategy="median")`) fitted exclusively on training-fold rows.
- **Missingness Indicators**: Optional explicit binary missingness indicators (`add_indicator=True` or `MissingIndicator`) evaluated via `PreprocessingProfile` for the 5 structurally missing historical features.
- **Scaling**: `StandardScaler()` applied in linear profiles (`linear_scaled_median_onehot`, `linear_scaled_median_indicator_onehot`); omitted or optional for tree ensembles (`random_forest`, `xgboost`).

### 2.2 Categorical Predictor (`sex`)
- **Encoding**: `OneHotEncoder(categories=[["female", "male"]], handle_unknown="ignore", sparse_output=False)`.
- **Training Validation vs. Inference Policy**:
  - *Training-Data Validation*: `data_validator.py` rejects any training/validation dataset containing `sex` values outside `{"female", "male"}` or missing `sex` (fail-closed `DATA_VALIDATION_FAILED`).
  - *Inference Policy*: `handle_unknown="ignore"` produces an all-zero encoding vector if an unforeseen category ever appears at inference time without crashing, while remaining logged/auditable.

### 2.3 Binary Indicators (3 Integer Predictors)
- `diabetes_history`, `hypertension_history`, `kidney_marker_abnormal` (observed `{0, 1}`, `int64`, 0 missing in V2).
- Treated as numeric binary `{0, 1}` columns (imputed with training-fold median/most-frequent for pipeline resilience; not one-hot expanded redundantly; optionally unscaled or standardized consistently with linear regularization).

### 2.4 Structural Missingness & Timing Leakage Caution
- Five predictors have deterministic history-dependent missingness:
  - `egfr_change_12m`: 100% missing at `prediction_month` 0 and 6 (14,000/21,000 train; 3,000/4,500 val).
  - `egfr_change_6m`, `egfr_slope_per_year`, `egfr_std`, `uacr_slope_per_year`: 100% missing at `prediction_month` 0 (7,000/21,000 train; 1,500/4,500 val).
- **Policy**: Records **must not** be discarded when historical measurements are missing.
- **Landmark Timing Note**: Because missingness indicators and `history_duration_months` directly reflect `prediction_month` (0, 6, or 12), Phase 8 baseline comparisons should evaluate profiles both with and without explicit missingness indicators and inspect whether models exploit landmark timing artifacts.

### 2.5 Zero-Variance Feature (`months_since_last_visit`)
- Phase 1 observed `months_since_last_visit == 0.0` identically across all 21,000 training rows and 4,500 validation rows.
- **Policy**: Retain `months_since_last_visit` in the 37-feature **authorized input contract** (`authorized_feature_names`). Any constant-feature removal (`VarianceThreshold(threshold=0.0)`) **must** occur inside a training-fold-fitted pipeline step and be recorded in `transformed_feature_metadata.dropped_constant_features`.

### 2.6 Strict Leakage Prohibitions
Never:
1. Fit preprocessing on combined `train.csv + validation.csv`.
2. Fit preprocessing before cross-validation fold splitting.
3. Include `patient_id`, `landmark_id`, `prediction_month`, or `split` as predictors.
4. Include any `*_optional_targets.csv` future-outcome columns.
5. Perform resampling/oversampling before fold separation.
6. Use validation or restricted final test statistics to fit any transformation.

---

## 3. Data Splitting & Evaluation Protocol (Proposed)

### 3.1 Proposed Cross-Validation Configuration
- **Splitter**: `sklearn.model_selection.StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` (pending team approval and fold feasibility check).
- **Grouping**: `groups = train["patient_id"]` (ensures all 3 landmarks of a patient stay in the same fold).
- **Stratification**: `y = train["simulated_decline_5pct_12m"]`.

### 3.2 Fold Generation, Fingerprinting, Reuse, and Integrity Checks
1. **Deterministic Generation & Reuse**: Sort training rows canonically by `(patient_id, prediction_month, landmark_id)` before generating folds so identical `(dataset_fingerprint, n_splits, random_seed)` produces identical fold assignments across every comparable experiment (`dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`, and Optuna trials).
2. **Fold Identity Fingerprinting**: Serialize sorted `(fold_index, sorted_val_landmark_ids)` and compute a SHA-256 `fold_fingerprint` logged to `provenance.json` and MLflow tags.
3. **Patient Overlap Verification**: Assert `set(patient_id[train_idx]).isdisjoint(set(patient_id[val_idx]))` for every fold; fail closed with `SPLIT_VALIDATION_FAILED` on any overlap.
4. **Single-Class Fold Handling**: Assert every fold's training and validation splits contain both positive (`1`) and negative (`0`) targets (expected ~1,061 positives per validation fold on 7,000 patients / 5 folds). If a custom/smaller test fixture yields a single-class fold, fail closed with `SPLIT_VALIDATION_FAILED` during split validation (and in `evaluator.py`, mark undefined rank metrics as `None` with `undefined_metric_reasons`).

### 3.3 Partition Access & Generalization Scope Policy
- **`train.csv` (21,000 rows / 7,000 patients)**: Primary development partition used for 5-fold patient-grouped CV during hyperparameter optimization and candidate comparison.
- **`validation.csv` (4,500 rows / 1,500 patients)**: Official holdout validation partition. **Proposed Policy (Team Approval Required)**: Repeated hyperparameter optimization (Optuna) **must** optimize training CV (`development_cv_oof`) rather than repeatedly scoring `validation.csv`. Scoring `validation.csv` should be gated (`allow_validation_holdout_scoring`) for candidate/shortlist verification or Judge verification to prevent adaptive overfitting on `validation.csv`.
- **Restricted Final Evaluation Dataset**: Owned exclusively by Member 3; never readable by Member 1 or Member 2.
- **Generalization Limitation**: Patient-disjoint cross-validation and validation splits measure generalization across synthetic patients under a shared 0/6/12-month design — **not** prospective chronological generalization or clinical deployment validity.
