# Phase 1 Automated Inspection Summary

- **Status**: PASS
- **Dataset Version**: V2
- **Feature Schema Version**: 2.0
- **Authorized Predictors**: 37
- **Handover Files Present/Valid**: 11/11 present, 11/11 valid

## Primary Datasets

| Metric | Training | Validation |
|---|---:|---:|
| Rows | 21000 | 4500 |
| Columns | 42 | 42 |
| Unique Patients | 7000 | 1500 |
| Unique Landmarks | 21000 | 4500 |
| Duplicate Landmarks | 0 | 0 |
| Positive Target Count | 5305 | 1081 |
| Positive Target (%) | 25.261905% | 24.022222% |

## Leakage Audit (Independent Structural Checks)

- `zero_patient_overlap`: PASS
- `zero_landmark_overlap`: PASS
- `zero_duplicate_landmarks`: PASS
- `zero_duplicate_patient_month_pairs`: PASS
- `no_target_columns_in_predictors`: PASS
- `no_future_outcome_columns_in_predictors`: PASS
- `no_metadata_or_id_columns_in_predictors`: PASS
- `no_unauthorized_columns_in_primary_datasets`: PASS
- `historical_missingness_consistent_with_prediction_month`: PASS
- `no_target_equivalent_predictor_columns`: PASS
- `optional_targets_separate_and_aligned`: PASS
