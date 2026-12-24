# CKD Agentic AI — Data Engineering POC

## Project Overview

A statistically grounded synthetic healthcare data
generation framework for kidney health screening
and simulated progression modelling.

## Objectives

- Integrate real healthcare reference datasets.
- Generate statistically similar synthetic patients.
- Simulate longitudinal patient observations.
- Validate synthetic data quality.
- Prepare machine-learning-ready datasets.

## Technology Stack

- Python
- Pandas
- NumPy
- SciPy
- Scikit-learn
- Matplotlib
- Pytest
- Gaussian Copula
- Monte Carlo Simulation
- CSV and JSON
- SHA-256

## Project Results

| Metric | Result |
|---|---:|
| Integrated NHANES participants | 15,560 |
| Real kidney marker cohort | 8,038 |
| Cleaned UCI records | 400 |
| Synthetic patients | 10,000 |
| Longitudinal records | 50,000 |
| Follow-up duration | 24 months |
| KS-based similarity | 98.21% |
| Quality gates passed | 9/9 |
| Automated tests passed | 35/35 |
| ML dataset CSV files | 39 |
| Documented columns | 41 |
| Patient split overlap | 0 |

## Project Structure

- data/ - Source healthcare datasets
- scripts/ - Data engineering implementation
- outputs/ - Generated datasets
- reports/ - Validation and evaluation reports
- tests/ - Automated tests
- docs/ - Technical documentation

## Environment Setup

Reference environment: Windows, Python 3.14.6.

Create a virtual environment:

    python -m venv .venv

Install dependencies:

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

## Data Sources

- NHANES
- UCI Chronic Kidney Disease Dataset

Extract the required source datasets into the
appropriate data/extracted subdirectories.

## Execution Order

Run the following scripts sequentially using
the configured Python environment:

1. phase_01_inspection.py
2. phase_01b_uci_inspection.py
3. phase_02a_uci_cleaning.py
4. phase_02b_nhanes_cleaning.py
5. phase_03_validation_splitting.py
6. phase_04_eda.py
7. phase_05_gaussian_copula.py
8. phase_06_synthetic_generation.py
9. phase_07_longitudinal_simulation.py
10. phase_08_quality_evaluation.py
11. phase_09_ml_preparation.py
12. phase_09b_target_refinement.py
13. phase_10b_metadata.py

All scripts are located inside the scripts directory.

Existing outputs may be overwritten during execution.
Back up completed datasets before regenerating them.

## Automated Testing

    .\.venv\Scripts\python.exe -m pytest tests -v

Recorded POC result: 35 tests passed.

## Documentation

- [Methodology](docs/METHODOLOGY.md)
- [ML Handover](docs/ML_HANDOVER.md)
- [Limitations](docs/LIMITATIONS.md)
- [Data Dictionary](docs/DATA_DICTIONARY.csv)
- [Dataset Catalog](docs/DATASET_CATALOG.csv)
- [Feature Glossary](docs/FEATURE_GLOSSARY.csv)

## Project Status

Core data engineering POC completed.

Machine learning training, clinical validation,
real longitudinal calibration and formal privacy
validation remain pending.

## Disclaimer

This project is intended for research and educational
POC experimentation.

It must not be used for clinical diagnosis or
medical treatment decisions.


## Environment Reproducibility

The project dependencies were successfully installed
in a fresh Python virtual environment.

- Operating system: Windows
- Python version: 3.14.6
- Pinned dependencies: 24
- Dependency conflicts: None
- Library import checks: Passed
- Automated tests: 35/35 passed
- Execution time: 4.20 seconds

Evidence:
reports/10d_reproducibility_test_results.xml

This verification establishes dependency installation
and existing dataset validation reproducibility.
Full data regeneration was not tested.