# Phase 4 Leakage Prevention & Scientific Limitations

---

## 1. Structural Leakage Controls Implemented

1. **Strict Metadata & Target Exclusion**: `landmark_id`, `patient_id`, `prediction_month`, `split`, `simulated_decline_5pct_12m`, `simulated_decline_10pct_12m`, `simulated_decline_15pct_12m`, `simulated_decline_20pct_12m`, and `future_egfr_change_12m` are excluded from `X` via explicit allowlist projection (`ORDERED_V2_PREDICTORS`).
2. **Schema Disjointness**: `validate_source_schemas_against_config()` and `validate_parsed_dataset()` fail closed (`DATA_LEAKAGE_DETECTED`) if any unexpected future-derived or target column appears in the CSV or overlaps predictors.
3. **Partition Isolation**: Every row must carry `split == "train"` (`DATA_PARTITION_INVALID` on mixed or `validation` splits).
4. **No Phase 5 Leakage**: Phase 4 performs zero imputation, zero scaling, zero category encoding, zero constant-feature dropping (`months_since_last_visit` preserved), and zero CV fold construction.

---

## 2. Explicit Scientific & Provenance Limitations

- **Static CSV Verification Limit**: Phase 4 verifies structural invariants, landmark-level missingness, and feature allowlists on the CSV snapshot, but **cannot** independently prove upstream longitudinal timeline truncation (`data/reports/leakage_summary.json` claims remain inherited and non-reproducible without raw timelines).
- **Synthetic POC Dataset (`clinical_validation=False`)**: All records are synthetic, progression is assumption-based, and `simulated_decline_5pct_12m` is not a clinically validated CKD endpoint (`data/LIMITATIONS.md`).
- **Cross-Partition Overlap**: `train.csv` vs `validation.csv` patient disjointness was **not** re-checked in Phase 4 because reading `validation.csv` is prohibited.
- **Real V2 Execution Withheld (`M1-P4-001`)**: Real `data/datasets/train.csv` ingestion was not executed due to absence of an OS-enforced isolation boundary separating `train.csv` from `validation.csv`.
