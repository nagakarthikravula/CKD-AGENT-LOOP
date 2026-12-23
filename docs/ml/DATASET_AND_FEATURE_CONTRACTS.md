# Dataset and Feature Contracts

> **Phase 12 Access Note:** Actual dataset access is **NOT AUTHORIZED** during Phase 12. All actual V2 development dataset figures below are preserved historical verified records from Phases 1, 4, 8D, 8E, 9, and 10. `data/datasets/train.csv` was **not** opened, stated, or hashed in Phase 12.

## 1. Approved Development Dataset (`RESEARCH_V2_TRAINING_ONLY`)

| Property | Recorded Value |
|---|---|
| Path | `data/datasets/train.csv` |
| Scope | `RESEARCH_V2_TRAINING_ONLY` |
| Raw file size | `8,887,715` bytes |
| Raw SHA-256 | `f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b` |
| Canonical dataset fingerprint | `5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2` |
| Total rows | `21,000` |
| Unique patient groups | `7,000` |
| Landmarks per patient | `3` (`prediction_month` ∈ `{0, 6, 12}`) |
| Total columns | `42` (`37` predictors + `4` metadata + `1` target) |
| Target positive rows (`1`) | `5,305` |
| Target negative rows (`0`) | `15,695` |
| Positive prevalence | `0.25261904761904763` |

## 2. Target & Metadata Columns

- **Target:** `simulated_decline_5pct_12m` (`0` = negative, `1` = positive; represents a **simulated** eGFR decline of ≥5% over the 12-month horizon from the landmark).
- **Metadata (excluded from model features):** `landmark_id`, `patient_id`, `prediction_month`, `split`.

## 3. Feature Ordering & Eligibility

The authoritative ordered list of 37 approved predictors is defined in `ml/dataset_fingerprint.py::ORDERED_V2_PREDICTORS`. Columns are checked for:
- Exact set and ordering match against the contract.
- Prohibition of target or metadata leakage into feature matrices.
- Strict numeric/categorical type validation (`ml/data_validator.py`).

## 4. Prohibited Datasets

The following scopes remain strictly prohibited from Member 1 development access:
- Official `validation.csv`
- Optional-target datasets (`train_optional_targets.csv`)
- Restricted final evaluation datasets and Judge handover archives

## 5. Provenance Boundary

Dataset ingestion is routed through `ml/research_dataset.py` and `ml/data_context.py`, producing an authenticated `ResearchDatasetContext` bound to the dataset fingerprint and scope. Synthetic fixtures (e.g., `_generate_synthetic_v2_like_csv_bytes(num_patients=80)` in `scripts/verify_development_dataset.py`) carry distinct synthetic provenance and **cannot** be promoted to actual development dataset results.

See also: [phase4/dataset_fingerprint_protocol.md](phase4/dataset_fingerprint_protocol.md), [phase4/dataset_context_interface.md](phase4/dataset_context_interface.md), [phase4/feature_eligibility_and_ordering.md](phase4/feature_eligibility_and_ordering.md).
