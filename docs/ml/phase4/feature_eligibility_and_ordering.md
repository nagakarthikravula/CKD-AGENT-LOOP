# Phase 4 Feature Eligibility and Deterministic Ordering

---

## 1. Source-Backed Predictor Inventory (`M1-P2D-002` Resolved)

Source truth verified from `data/schema/feature_schema.json` (`version: "2.0"`, `feature_count: 37`), `data/schema/feature_dictionary.csv`, and `ml/contracts_proposal.py` (`AUTHORIZED_V2_PREDICTORS`):

- **Identifier Resolution**: Uses **`mean_hba1c`**; explicitly rejects `mean_hba1c_pct`.
- **Ordered Feature Sequence (`ORDERED_V2_PREDICTORS`)**: Preserves the exact 37-element ordered `predictor_columns` sequence declared in `data/schema/feature_schema.json` (`age_years` .. `visit_count`), projecting `X` deterministically regardless of input CSV column permutation.
- **Cross-Member Provisional Note**: While `feature_schema.json` defines this exact sequence, formal shared freeze across Members 1–3 awaits Shared V5 approval (`DEC-01`, `DEC-18`).

---

## 2. Semantic Type Inventory

| Category | Columns | Count | Dtype / Allowed Values | Nullable? |
|---|---|---:|---|---|
| Continuous (`F`) | 27 non-nullable floats (`age_years`, `bmi_kg_m2`, `bun_mg_dl`, `diastolic_bp_mmhg`, `egfr_max`, `egfr_mean`, `egfr_min`, `glucose_mg_dl`, `hba1c_pct`, `history_duration_months`, `latest_egfr`, `latest_uacr`, `mean_diastolic_bp`, `mean_glucose`, `mean_hba1c`, `mean_systolic_bp`, `months_since_last_visit`, `potassium_mmol_l`, `serum_albumin_g_dl`, `serum_creatinine_mg_dl`, `sodium_mmol_l`, `systolic_bp_mmhg`, `uacr_max`, `uacr_mean`, `uric_acid_mg_dl`, `urine_albumin_ug_ml`, `urine_creatinine_mg_dl`) | 27 | Finite `float64` | No |
| Structurally Nullable Historical (`F` / `N`) | `egfr_change_12m`, `egfr_change_6m`, `egfr_slope_per_year`, `egfr_std`, `uacr_slope_per_year` | 5 | Finite `float64` or empty `""` | Yes (landmark-deterministic) |
| Binary Indicators (`B`) | `diabetes_history`, `hypertension_history`, `kidney_marker_abnormal` | 3 | `int64` in `{0, 1}` | No |
| Integer Count (`I`) | `visit_count` | 1 | `int64` `>= 0` | No |
| Categorical (`S`) | `sex` | 1 | `str` in `{"female", "male"}` | No |
| **Total Eligible Predictors** | `ORDERED_V2_PREDICTORS` | **37** | — | — |
