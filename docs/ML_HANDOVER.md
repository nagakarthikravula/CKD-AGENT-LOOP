# CKD Agentic AI — Machine Learning Handover

## 1. Handover Objective

The data engineering module provides validated real-reference and synthetic datasets for downstream machine learning experimentation.

Model training, hyperparameter optimization and predictive performance evaluation are responsibilities of the machine learning module.

## 2. Available Core Datasets

| Dataset | Records | Location |
|---|---:|---|
| Real kidney marker cohort | 8,038 | outputs/phase_02/nhanes_kidney_cohort.csv |
| Synthetic baseline | 10,000 | outputs/phase_06/synthetic_baseline.csv |
| Synthetic longitudinal | 50,000 | outputs/phase_07/synthetic_longitudinal.csv |
| Future outcome labels | 50,000 | outputs/phase_07/future_outcome_labels.csv |

Access to real participant-level datasets is subject to applicable data-sharing requirements.

## 3. Recommended Machine Learning Tasks

### Task 1: Baseline Kidney Marker Screening

Task type: Binary classification.

Target: kidney_marker_abnormal

Dataset locations:

- outputs/phase_09/real_baseline_screening/
- outputs/phase_09/synthetic_baseline_screening/

The target represents abnormal kidney screening markers, not confirmed CKD diagnosis.

### Task 2: Six-Month eGFR Prediction

Task type: Regression.

Target: next_visit_egfr

Dataset location:

outputs/phase_09/six_month_egfr_regression/

Total eligible observations: 40,000.

### Task 3: Six-Month Kidney Marker Prediction

Task type: Binary classification.

Target: next_visit_marker_abnormal

Dataset location:

outputs/phase_09/six_month_marker_classification/

Total eligible observations: 40,000.

### Task 4: Twelve-Month eGFR Prediction

Task type: Regression.

Target: egfr_12_months_ahead

Dataset location:

outputs/phase_09/twelve_month_egfr_regression/

Total eligible observations: 30,000.

### Task 5: Twelve-Month Kidney Marker Prediction

Task type: Binary classification.

Target: marker_12_months_ahead

Dataset location:

outputs/phase_09/twelve_month_marker_classification/

Total eligible observations: 30,000.

## 4. Alternative Progression Targets

| Target | Training positives | Validation positives | Testing positives | Readiness |
|---|---:|---:|---:|---|
| 5% decline in 12 months | 5,305 | 1,081 | 1,163 | POC candidate |
| 10% decline in 12 months | 1,327 | 261 | 286 | POC candidate |
| 15% decline in 12 months | 117 | 34 | 29 | Insufficient support |
| 20% decline in 12 months | 1 | 0 | 2 | Insufficient support |
| 20% decline in 24 months | 203 | 47 | 42 | POC candidate |

Recommended initial simulated decline classification target:

simulated_decline_5pct_12m

Dataset location:

outputs/phase_09b/simulated_decline_5pct_12m/

This recommendation is based on class support, not clinical significance.

## 5. Continuous Progression Regression

Target: future_egfr_change_12m

Dataset location:

outputs/phase_09b/future_egfr_change_12m/

This task predicts the difference between future and current eGFR.

## 6. Dataset Partitions

Every ML dataset folder contains:

- train.csv
- validation.csv
- test.csv

Synthetic patient partitions contain 7,000 training patients, 1,500 validation patients and 1,500 testing patients.

No patient overlaps were identified between partitions.

Do not randomly split individual longitudinal observations again, because this may place observations from the same patient into different partitions.

## 7. Baseline Screening Features

The baseline screening datasets contain 14 input features:

1. age_years
2. sex
3. bun_mg_dl
4. serum_albumin_g_dl
5. bmi_kg_m2
6. hba1c_pct
7. glucose_mg_dl
8. potassium_mmol_l
9. sodium_mmol_l
10. uric_acid_mg_dl
11. systolic_bp_mmhg
12. diastolic_bp_mmhg
13. hypertension_history
14. diabetes_history

The direct kidney marker definition inputs are excluded to reduce deterministic target leakage.

## 8. Longitudinal Prediction Features

The longitudinal datasets contain the 14 baseline screening features plus:

- serum_creatinine_mg_dl
- urine_albumin_ug_ml
- urine_creatinine_mg_dl
- egfr_ml_min_1_73m2
- uacr_mg_g
- kidney_marker_abnormal
- month
- egfr_change_from_baseline
- egfr_decline_pct

Current and historical kidney measurements may be used to predict future outcomes.

Future measurements must never be included as input features.

## 9. Preprocessing Guidelines

- Exclude patient_id and participant_id from model inputs.
- Fit missing-value imputation using training data only.
- Fit numerical scaling using training data only.
- Fit categorical encoding using training data only.
- Apply the fitted transformations to validation and testing datasets.
- Perform class balancing only on training data.
- Use validation data for hyperparameter selection.
- Reserve test data for final evaluation.

Real baseline datasets contain missing values that require appropriate preprocessing.

## 10. Suggested Models

Classification:

- Logistic Regression.
- Random Forest.
- Gradient Boosting.
- XGBoost, if supported by the environment.

Regression:

- Linear Regression.
- Random Forest Regressor.
- Gradient Boosting Regressor.

These are suggested models and have not been trained or evaluated by the data engineering module.

## 11. Evaluation Metrics

Classification:

- Precision.
- Recall.
- F1-score.
- ROC-AUC.
- PR-AUC.
- Confusion matrix.
- Calibration metrics.

Regression:

- Mean Absolute Error.
- Root Mean Squared Error.
- R-squared.

Accuracy alone should not be used for imbalanced classification tasks.

## 12. Synthetic Data Utility Experiments

For baseline screening, compare:

| Experiment | Training source | Evaluation source |
|---|---|---|
| Real-data benchmark | Real | Real |
| Synthetic utility | Synthetic | Real |
| Data augmentation | Real and synthetic | Real |
| Internal synthetic benchmark | Synthetic | Synthetic |

Use the same reserved real test partition for the final comparison.

Real validation data may be used for development and model selection.

Synthetic temporal prediction experiments cannot establish real-world predictive performance because real longitudinal outcome labels are unavailable.

## 13. Supporting Documentation

- docs/DATA_DICTIONARY.csv
- docs/DATASET_CATALOG.csv
- docs/FEATURE_GLOSSARY.csv
- outputs/phase_09/ml_feature_target_schema.json
- reports/09_ml_dataset_inventory.csv
- reports/09b_dataset_readiness.csv
- reports/09b_class_balance_analysis.csv

## 14. Handover Status

Data preparation, engineering validation and dataset export are completed.

The datasets are available for controlled POC experimentation. Clinical validity, downstream predictive utility and deployment readiness remain unverified.