# Preprocessing and Patient-Grouped Cross-Validation

## 1. Patient-Grouped Cross-Validation (`ml/cross_validation.py`)

- **Scheme identifier:** `v2-sgkf5-dev-1.0`
- **Historical verified split fingerprint:** `904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35`
- **Strategy:** 5-fold Stratified Group K-Fold grouped strictly on `patient_id` so all 3 landmark rows (`prediction_month` ∈ `{0, 6, 12}`) for any patient remain in the same fold.
- **Public API:**
  - `build_grouped_cv_splits(...)` -> `GroupedCVSplitCollection` containing 5 `GroupedFoldSplit` objects and `FoldDistributionDiagnostic` records.
  - `validate_grouped_cv_splits(...)` -> verifies zero patient overlap across train/validation, complete coverage of all rows, exact fold membership, and stratification balance.
  - `compute_split_fingerprint(...)` -> deterministic SHA-256 fingerprint of exact ordered fold memberships.
  - `verify_grouped_cv_reproducibility(...)` -> checks bitwise reproducibility across repeated split construction.

## 2. Model-Specific Preprocessing (`ml/preprocessing.py`)

Each fold fits its preprocessor **strictly on the training partition** and applies `.transform()` only to the held-out validation partition (`prepare_fold`).

- **Profiles (`PreprocessingProfile`):** Resolved per model family via `get_approved_preprocessing_profile` / `resolve_approved_preprocessing_profile`.
  - Linear profile (`logistic_regression`): numeric imputation + scaling (`StandardScaler`) + categorical encoding (`OneHotEncoder`) + constant-feature filtering (`VarianceThreshold`).
  - Tree profile (`random_forest`, `xgboost`): numeric imputation + categorical encoding + constant-feature filtering without unnecessary scaling.
- **Transformed Feature Count:** `42` features across both CV folds and full-development refits (historical Stage 8D/8E/10 verification: `cont__months_since_last_visit` is constant and removed by `VarianceThreshold`).
- **Leakage Controls:**
  - Zero access to held-out rows during imputer/scaler/encoder/selector fitting.
  - Metadata (`landmark_id`, `patient_id`, `prediction_month`, `split`) and target (`simulated_decline_5pct_12m`) are excluded prior to transformation.
  - Non-fitting construction uses `build_preprocessor(...)` without invoking `.fit()` or `.fit_transform()`.

## 3. Historical Stage 8D Preprocessing Verification (M1-A19)

In Phase 8D (`M1-A19`), preprocessing was verified on the actual V2 development dataset with zero predictive estimator fits (`D01`–`D12: 12/12 PASS`):
- `10` primary preprocessing fits (`5` folds × `2` distinct profiles), `10` fresh reproducibility fits, `2` diagnostic fits (`22` total).
- `0` predictive estimator fits; `4` positive-control tripwire interceptions.
- Phase 12 performs **zero** preprocessing fits (`fit` / `fit_transform` blocked by runner tripwire).
