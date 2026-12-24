# Phase 1 Dataset Assessment & ML Engineering Implications

- **Dataset Package**: `CKD_ML_Handover_V2` (`data/README.md`: `# CKD ML Handover V2`)
- **Feature Schema Version**: `2.0` (`data/schema/feature_schema.json`)
- **Primary Target**: `simulated_decline_5pct_12m` (`data/schema/target_schema.json`)
- **Scope**: Research proof-of-concept (POC) using synthetic longitudinal patient data. **Not clinically validated (`clinical_validation: false`).**

---

## 1. Documented Dataset Limitations (`LIMITATIONS.md`, `README.md`, `target_schema.json`, `leakage_summary.json`)

The following limitations are explicitly documented in the authorized handover files:

1. **Synthetic Patient Records**: All patient records are synthetic (`LIMITATIONS.md`: "All patient records are synthetic.").
2. **Assumption-Based Progression**: Longitudinal progression is assumption-based rather than derived from prospective clinical follow-up (`LIMITATIONS.md`: "Longitudinal progression is assumption-based.").
3. **Simulated Availability Month**: Feature availability months are simulated and assumed (`LIMITATIONS.md`: "Availability month is simulated."; `leakage_summary.json`: `"availability_assumed": true`).
4. **Provisional Primary Target**: The primary target (`simulated_decline_5pct_12m`) is provisional and defined as a simulated eGFR decline of at least 5% at **exactly** 12 months (`target_schema.json`, `LIMITATIONS.md`). It is **not** a clinically confirmed CKD progression outcome and does **not** represent an event occurring at an arbitrary point within the 12-month window.
5. **Patient-Disjoint, Non-Chronological Splits**: `train.csv` and `validation.csv` are patient-disjoint, not strictly chronological (`LIMITATIONS.md`: "Existing splits are patient-disjoint, not strictly chronological.").
6. **Follow-Up Horizon Cap**: Longitudinal follow-up ends at month 24 (`LIMITATIONS.md`: "Follow-up ends at month 24.").
7. **No Clinical Deployment Support**: No clinical validity is established and clinical deployment is unsupported (`LIMITATIONS.md`, `README.md`, `target_schema.json`: `"clinical_validation": false`).
8. **Bounded Leakage Verification**: Sampled truncation replay does not prove the absence of every possible leakage mechanism (`LIMITATIONS.md`). In addition, raw longitudinal timelines, truncation replay scripts, and red-team test code are not part of `CKD_ML_Handover_V2`, making those inherited data-engineering claims (`300/300` replay cases, `5/5` red-team attacks, `9/9` dataset checks) non-reproducible within Phase 1.
9. **Locked Test Data Excluded**: Final evaluation data is locked and excluded from the ML handover (`README.md`).

---

## 2. Independently Observed Dataset Properties (Phase 1 Inspection)

From `scripts/inspect_data.py` execution against `data/`:

- **Dimensions & Partitions**:
  - `train.csv`: 21,000 rows, 42 columns, 7,000 unique patients, 21,000 unique landmarks.
  - `validation.csv`: 4,500 rows, 42 columns, 1,500 unique patients, 4,500 unique landmarks.
  - Zero patient overlap and zero landmark overlap between training and validation.
  - Every patient in both splits has exactly three landmarks at `prediction_month` in `{0, 6, 12}`.
- **Target & Class Balance**:
  - Primary target (`simulated_decline_5pct_12m`): 5,305 positives (25.26%) in training; 1,081 positives (24.02%) in validation.
  - Optional binary targets show steep rarity at stricter thresholds: `10pct` (6.32% train / 5.80% val), `15pct` (0.56% train / 0.76% val), `20pct` (0.0048% [1 row] train / 0.00% [0 rows] val).
- **Structural Missingness (Historical Features)**:
  - Exactly 5 of the 37 authorized predictors contain missing values, and missingness is 100% deterministic by `prediction_month`:
    - `prediction_month = 0`: `egfr_change_12m`, `egfr_change_6m`, `egfr_slope_per_year`, `egfr_std`, `uacr_slope_per_year` are 100% missing (7,000/7,000 train; 1,500/1,500 val).
    - `prediction_month = 6`: `egfr_change_12m` is 100% missing (7,000/7,000 train; 1,500/1,500 val); the four 6-month / slope / std features have 0% missingness.
    - `prediction_month = 12`: 0% missingness across all 37 predictors.
  - Overall missing rates: `egfr_change_12m` is 66.67% missing (14,000 train / 3,000 val); the other four historical features are 33.33% missing (7,000 train / 1,500 val).
- **Zero-Variance Predictor Observed**:
  - `months_since_last_visit` is identically `0.0` (`min=0.0`, `max=0.0`, `std=0.0`) across all 21,000 training rows and all 4,500 validation rows.
- **Schema & Dictionary Documentation Gaps**:
  - `schema/feature_dictionary.csv` provides `column`, `role`, `dtype`, and `train_missing_count`, but does not include prose definitions or explicit unit fields (units are only implied in column names such as `_mg_dl`, `_mmhg`, `_pct`).
  - `schema/target_schema.json` does not document an algebraic formula or unit specification linking `future_egfr_change_12m` to the binary decline threshold columns.

---

## 3. ML Engineering Recommendations (Downstream ML Pipeline Phases)

The following are Phase 1 engineering recommendations for downstream ML pipeline development (not executed in Phase 1). *Roadmap note: Phase 2 covers Architecture and Shared Contracts; preprocessing and baseline modeling are deferred to later ML pipeline phases.*

1. **Strict Allowlist Enforcement**: Select predictors exclusively from `predictor_columns` (37 features) in `feature_schema.json`. Never pass `landmark_id`, `patient_id`, `prediction_month`, `split`, `simulated_decline_5pct_12m`, or any optional target column (`simulated_decline_10pct_12m`, `simulated_decline_15pct_12m`, `simulated_decline_20pct_12m`, `future_egfr_change_12m`) into model feature matrices.
2. **Leakage-Safe Preprocessing**:
   - Missing historical values are structurally informative (`prediction_month = 0` or `6`), not random noise. Do **not** delete rows with missing values and do **not** replace missing values with `0` globally before model pipelines.
   - Fit all imputers (and optional missingness indicators, scalers, or encoders) strictly on training fold data (`feature_schema.json`: `"Fit imputation using training data only."`) bundled inside a single serializable pipeline (`scikit-learn` `Pipeline` / `ColumnTransformer`).
   - Account for `months_since_last_visit` having zero variance in both training and validation when selecting scalers or linear model regularization.
3. **Patient-Grouped Cross-Validation**:
   - Because each patient contributes three correlated landmarks (months 0, 6, 12), ordinary row-level random splitting or standard `StratifiedKFold` would place the same patient in both training and validation folds, causing severe patient-level leakage and optimistic metric inflation.
   - All cross-validation during downstream ML modeling phases must group by `patient_id` (e.g., `StratifiedGroupKFold` or `GroupKFold`).
4. **Class Imbalance & Calibration**:
   - With ~25.26% positive prevalence in training, evaluate probability calibration (Brier score, calibration curves) and ranking/threshold metrics (AUROC, AUPRC, precision, recall, F1) as specified in `data/README.md`, rather than accuracy alone.
5. **Chronological & External Generalization Caution**:
   - Because train/validation splits are patient-disjoint rather than chronological, cross-validation and validation metrics measure generalization across synthetic patients under a shared timeline assumption—not prospective temporal drift or real-world clinical generalization.
6. **Independent Final Evaluation**:
   - Keep `validation.csv` strictly for tuning/model selection and rely on the Independent Judge (Member 3) for locked final test evaluation without inspecting or tuning on final test data.
