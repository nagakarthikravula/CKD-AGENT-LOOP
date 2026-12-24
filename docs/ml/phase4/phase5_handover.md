# Phase 5 Handover Specification (Preprocessing & Grouped CV)

> **Authorization Notice**: Phase 4 completion does **not** authorize Phase 5. Phase 5 requires explicit Member 1 authorization **and** resolution of the OS-level development access boundary (`M1-P4-001`) before any real V2 data execution.

---

## 1. Consumed Phase 4 Interfaces

- **Container**: `ml.data_context.DatasetContext`, `ml.data_context.DatasetValidationReport`
- **Actual Loader**: `ml.data_loader.load_development_data(config: DevelopmentConfig, *, access_context: DevelopmentAccessContext, verify_source_schemas: bool = True, require_3_landmarks_per_patient: bool = True) -> DatasetContext` (fail-closed until Phase 4.2)
- **Synthetic Loader**: `ml.data_loader.load_synthetic_development_data(raw_bytes: bytes, *, config: DevelopmentConfig, ...)` (in-memory fixtures only)
- **Validator**: `ml.data_validator.validate_development_data(dataset_context: DatasetContext) -> DatasetValidationReport`
- **Fingerprint**: `ml.dataset_fingerprint.compute_dataset_fingerprint(dataset_context: DatasetContext) -> str`

---

## 2. Validated Inputs Provided to Phase 5

- **Ordered Predictors (`ORDERED_V2_PREDICTORS`)**: 37 predictors (`age_years` .. `visit_count`), preserving `mean_hba1c` and zero-variance `months_since_last_visit`.
- **Feature Types**: 27 non-nullable `float64`, 5 landmark-nullable historical `float64` (`egfr_change_12m`, `egfr_change_6m`, `egfr_slope_per_year`, `egfr_std`, `uacr_slope_per_year`), 3 binary `int64` (`diabetes_history`, `hypertension_history`, `kidney_marker_abnormal`), 1 integer count `int64` (`visit_count`), 1 categorical `str` (`sex` in `{"female", "male"}`).
- **Target (`y`)**: `simulated_decline_5pct_12m` (`int64` `{0, 1}`).
- **Grouping (`groups`)**: Opaque `patient_id` strings; **Metadata**: `landmark_id`, `patient_id`, `prediction_month` (`{0, 6, 12}`), `split` (`"train"`).
- **Canonical Row Ordering**: Sorted canonically by `landmark_id` ascending (`ROW_ORDERING_POLICY = "canonical_landmark_id_asc"`).
- **Actual V2 Canonical Fingerprint**: `NOT_EXECUTED_OS_ISOLATION_UNAVAILABLE` (`M1-P4-001`).

---

## 3. Phase 5 Responsibilities & Explicit Prohibitions

- **Expected Phase 5 Responsibilities**:
  1. `ml/split_manager.py`: `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` grouped by `patient_id`, verifying 0 patient overlap, verifying both classes in every fold, and generating a split manifest SHA-256 (`fold_fingerprint`).
  2. `ml/preprocessing.py`: Fold-local `SimpleImputer(strategy="median")`, optional missingness indicators, `StandardScaler()` for linear profiles, `OneHotEncoder(categories=[["female", "male"]], handle_unknown="ignore", sparse_output=False)` for `sex`, and fold-local `VarianceThreshold(0.0)` for `months_since_last_visit` (`M1-P2D-007`).
- **Explicit Prohibitions** (and NOT implemented in Phase 4):
  - Never fit preprocessing on the full dataset before CV splitting.
  - Never use row-level random splitting.
  - Never allow patient overlap between training and validation folds.
  - Never perform pre-split oversampling.
  - Never remove features globally using held-out fold statistics.
  - Never access `validation.csv` during development CV.
- **Pending Provisional Decisions**: `DEC-07` (canonical dataset fingerprint), `DEC-08` (5-fold grouped CV + shuffle), `DEC-18` (feature ordering), and `PreprocessingProfile` indicator selection.
