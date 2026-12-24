# CKD Agentic AI — Data Engineering Methodology

## 1. Project Objective

The objective of this Proof of Concept (POC) is to develop a statistically grounded synthetic healthcare dataset to support kidney health screening and simulated disease progression modelling.

The data engineering module prepares structured, validated and machine-learning-ready datasets for downstream model development.

## 2. Data Sources

| Source | Purpose |
|---|---|
| NHANES | Primary reference for demographic and clinical distributions |
| UCI Chronic Kidney Disease Dataset | Secondary independent reference dataset |
| CRIC Research | Planned reference for future longitudinal calibration |

NHANES and UCI records are maintained separately because they represent different populations and data collection methodologies.

## 3. Data Collection and Integration

Eight NHANES datasets were integrated using the participant identifier SEQN.

The integrated datasets contain demographic information, laboratory measurements, blood pressure, body measurements and medical history.

Results:

- Integrated participants: 15,560
- Adult participants: 9,693
- Eligible kidney marker cohort: 8,038
- Cleaned UCI CKD records: 400

## 4. Data Cleaning and Feature Engineering

The preprocessing stage included:

- Duplicate detection.
- Missing value analysis.
- Numerical and categorical validation.
- Adult cohort selection.
- Blood pressure aggregation.
- Clinical measurement consistency checks.
- Standardized feature names and units.

Estimated glomerular filtration rate (eGFR) was calculated using the CKD-EPI 2021 creatinine equation.

The kidney marker abnormality indicator was defined as:

- Positive: eGFR below 60 or UACR greater than or equal to 30.
- Negative: Neither condition is satisfied.

This indicator represents abnormal kidney screening markers and does not establish a confirmed CKD diagnosis.

## 5. Patient-Level Data Splitting

The real NHANES cohort was divided into stratified training, validation and testing datasets.

| Split | Participants |
|---|---:|
| Training | 5,626 |
| Validation | 1,206 |
| Testing | 1,206 |

Patient-level isolation was maintained to prevent overlap between partitions.

The synthetic generator was fitted using training data only.

## 6. Exploratory Data Analysis

Exploratory analysis included:

- Missingness analysis.
- Descriptive statistics.
- Feature distributions.
- Pearson correlation.
- Spearman correlation.
- Outlier analysis.
- Complete-case selection analysis.

A total of 4,905 complete training records were used for Gaussian Copula fitting.

Complete-case selection introduced measurable selection bias, which is documented as a limitation.

## 7. Gaussian Copula Modelling

A custom Gaussian Copula model was implemented using NumPy and SciPy.

The model captures statistical dependencies between 17 demographic and clinical features.

The methodology includes:

1. Estimating empirical marginal distributions.
2. Applying rank-based transformations.
3. Mapping observations into latent Gaussian space.
4. Estimating the correlation matrix.
5. Validating positive definiteness.
6. Sampling correlated latent variables.
7. Applying inverse marginal transformations.
8. Validating generated clinical measurements.

The resulting model generated 10,000 synthetic baseline patients.

Derived kidney markers were recalculated from the generated measurements rather than independently sampled.

## 8. Monte Carlo Longitudinal Simulation

Monte Carlo simulation was implemented to generate repeated patient observations over 24 months.

The simulation incorporates patient-specific risk factors, stochastic variation and assumed progression coefficients.

Follow-up schedule:

| Visit | Month |
|---|---:|
| Baseline | 0 |
| Follow-up 1 | 6 |
| Follow-up 2 | 12 |
| Follow-up 3 | 18 |
| Follow-up 4 | 24 |

A total of 50,000 longitudinal observations were generated from 10,000 synthetic patients.

These trajectories represent assumption-based simulations and have not been calibrated against real longitudinal CKD observations.

## 9. Synthetic Data Quality Evaluation

The generated data was evaluated using:

- Kolmogorov–Smirnov statistics.
- Wasserstein distance.
- Pearson correlation differences.
- Spearman correlation differences.
- Total variation distance.
- Nearest-neighbor distance screening.
- Exact profile matching.
- Clinical formula consistency.
- Temporal integrity checks.

Observed results:

| Metric | Result |
|---|---:|
| Mean KS statistic | 0.01787 |
| Mean KS-based similarity | 98.21% |
| Mean Spearman correlation error | 0.01853 |
| Exact matches against complete fitting profiles | 0 |
| POC quality gates passed | 9/9 |

The KS-based similarity measures marginal distribution similarity and must not be interpreted as model prediction accuracy.

## 10. Machine Learning Dataset Preparation

Separate datasets were prepared for baseline screening, future eGFR regression and simulated kidney marker classification.

Synthetic patient partitions:

| Split | Patients |
|---|---:|
| Training | 7,000 |
| Validation | 1,500 |
| Testing | 1,500 |

Baseline screening uses 14 input features.

Longitudinal prediction uses 23 input features.

Direct target-definition inputs were excluded from baseline screening features, and future outcome columns were excluded from longitudinal prediction features.

## 11. Target Refinement

Extreme class imbalance was identified in the original twelve-month 20% eGFR decline classification task.

Alternative experimental targets were evaluated without modifying the underlying simulated measurements.

The following targets satisfied preliminary class-support requirements:

- 5% decline over twelve months.
- 10% decline over twelve months.
- 20% decline over twenty-four months.

Continuous twelve-month eGFR change was also exported as a regression target.

These targets are intended for simulated POC experiments.

## 12. Automated Testing

Pytest was used to validate dataset integrity, clinical formulas, patient isolation, future label alignment, feature selection and file checksums.

Results:

- Total tests: 35
- Passed: 35
- Failed: 0
- Recorded execution time: 2.63 seconds

## 13. Metadata Management

The project includes:

- 17 documented datasets.
- 388 dataset-level dictionary entries.
- 41 unique column definitions.
- Dataset catalog.
- Feature glossary.
- SHA-256 file fingerprints.

## 14. Conclusion

The data engineering POC demonstrates the feasibility of generating statistically grounded synthetic baseline data and assumption-based longitudinal healthcare datasets.

The generated datasets support downstream machine learning experimentation, subject to the documented clinical, statistical and privacy limitations.