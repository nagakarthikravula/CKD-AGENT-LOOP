# Phase 1.1 Correction & Validation Hardening Report

## 1. Executive Summary

Following the independent technical review of Phase 1 (`CKD_ML_Handover_V2`), six confirmed adversarial test gaps and thirteen validation hardening items were addressed in `scripts/inspect_data.py` and `tests/test_phase1_inspection.py`. All 29 original unit tests remain intact and passing, 16 new regression and hardening tests were added (`45/45` tests passing), all 6 confirmed adversarial scenarios and 7 additional hardening scenarios now fail closed with exit code `1`, and the original `data/` handover continues to pass with identical SHA-256 checksums across all 11 source files.

*Roadmap Note*: Phase 2 is **Architecture and Shared Contracts** (not preprocessing or baseline modeling). Phase 2 has not started.

---

## 2. Root Causes & Implementation Fixes

### 2.1 Six Confirmed Adversarial Review Defects

| ID | Defect | Root Cause in Phase 1 | Fix Implemented in Phase 1.1 |
|---|---|---|---|
| **A** | Incorrect schema/dataset version passed | `inspect_schemas()` appended version mismatches only to `discrepancies`, not to `failures`. | Enforced `dataset_version == "V2"` and strict `isinstance(version, str) and version == "2.0"` inside `checks`, appending failures and returning exit code `1`. |
| **B** | Incorrect prediction task/horizon/classes passed | `inspect_schemas()` parsed `target_schema.json` metadata without enforcing `task`, `prediction_horizon_months`, `positive_class`, `negative_class`, `clinical_validation`, `definition`, or mandatory keys. | Enforced all 8 mandatory `target_schema.json` fields, exact V2 types/values (`binary_classification`, `12`, `1`, `0`, `False`, `simulated_decline_5pct_12m`, V2 5% 12m definition semantics, and exact 5 optional target identities). |
| **C** | Incorrect `feature_dictionary.csv` missing counts passed | `inspect_schemas()` checked only `int()` parsability (`dict_invalid_missing_counts`) and never checked negative counts, counts `> train_rows`, or equality against `train.csv` missing counts. | Added strict integer parsing (`_parse_strict_int`), non-negative and `<= train_rows` bounds, and `verify_feature_dictionary_missing_counts()` comparing documented vs. observed missing counts for all 37 predictors. |
| **D** | Unexpected handover files in `data/` passed | `build_inventory()` recorded `unexpected_files` in JSON without adding to `failures`. | Appended `failures` whenever `unexpected_files` is non-empty, failing with exit code `1` without opening or reading any unexpected file. |
| **E** | Inconsistent `dataset_summary.json` counts passed | `run_leakage_audit()` computed boolean match flags in `verified_against_csvs` without failing when `False` or missing. | Added `verify_dataset_summary_consistency()` enforcing exact integer type/presence/match for all 6 required counts (plus finite matching positive rates if present), while keeping `run_inspection()` compatible with small synthetic fixtures and adding `verify_v2_reference_counts()` (`--verify-v2-counts`). |
| **F** | Unexpected missing predictor at month 0 (or month 6) passed | `_check_month_availability()` checked that the 5 historical features were 100% missing at month 0 (and `egfr_change_12m` at month 6), but never verified that the remaining predictors had 0 missingness or that every month had `> 0` rows. | Replaced with `_evaluate_month_availability()` enforcing exact missing feature sets (`set(m0_missing) == 5 history cols`, `set(m6_missing) == {"egfr_change_12m"}`, `len(m12_missing) == 0`), 100% missingness on expected historical columns, and `row_count > 0` for months 0, 6, and 12 in both splits. |

### 2.2 Additional Hardening Implemented

1. **Exact V2 Schema Contract**: Enforced 37 unique predictors (36 numeric, 1 categorical `sex`), exact match against `EXPECTED_V2_PREDICTORS`, exact 4 `EXPECTED_V2_METADATA_COLUMNS`, exact `EXPECTED_V2_PRIMARY_TARGET` and `EXPECTED_V2_OPTIONAL_TARGETS`, and `len(predictor_set & excluded_set) == 0`.
2. **Duplicate & Type Checks on Schema Lists**: Rejected duplicate entries and non-string-list types across `predictor_columns`, `categorical_columns`, `numeric_columns`, `metadata_columns`, `excluded_from_model`, and `optional_targets`.
3. **Integer Dtype Enforcement (`int64`)**: Validated every `int64` predictor (`diabetes_history`, `hypertension_history`, `kidney_marker_abnormal`, `visit_count`) with `_parse_strict_int` in `inspect_primary_dataset()`, rejecting non-integer floats such as `"2.5"`.
4. **Strict CSV Quotation Syntax**: Enabled `csv.reader(..., strict=True)` in both `_inspect_single_file()` and `read_strict_csv()` so unclosed quotes and malformed trailing characters after quotes fail cleanly.
5. **Empty Dataset & Exception Guards**: Rejected 0-row primary and optional target CSVs and wrapped parsing/schema inspection in structured exception handling so malformed inputs produce clear failure diagnostics and exit code `1`.
6. **Unsafe Output Directory Guard**: Added `_is_unsafe_output_dir(data_dir, output_dir)` before creating directories or writing files, rejecting any `output_dir` equal to or inside `data_dir`.
7. **Stale PASS Prevention**: Updated `run_inspection()` to always write all 5 report artifacts with `overall_status: "FAIL"` and `critical_validation_failures` on failure (when `output_dir` is safe), preventing stale `PASS` files from surviving a failed run.
8. **Aggregate-Only Reporting**: Preserved strict exclusion of patient IDs, landmark IDs, and individual rows from all reports and error diagnostics.

---

## 3. Before-and-After Adversarial & Hardening Results

Full machine-readable evidence is recorded in `reports/ml/phase1/adversarial_test_results.json`.

- **6/6 Confirmed Adversarial Scenarios**: Previously exited `0` (`PASS`); all 6 now exit `1` with explicit critical failure messages (`A` through `F`).
- **7/7 Additional Hardening Scenarios**: All 7 (`H1` wrong dataset version, `H2` invalid target classes/clinical validation, `H3` duplicate schema list entries, `H4` float in `int64` column, `H5` malformed CSV quotes, `H6` empty dataset, `H7` unsafe `output_dir` inside `data_dir`) now exit `1` cleanly.

---

## 4. Verification Summary

- **Authorized V2 Dataset**: `scripts/inspect_data.py --data-dir data --output-dir reports/ml/phase1 --verify-v2-counts` -> Exit code `0` (`PASS`).
- **Automated Tests**: `unittest` (`tests/test_phase1_inspection.py`) -> **45/45 tests passed** (`0` failed, `0` errors, `0` skipped).
- **Source File Immutability**: All 11 files in `data/` matched identical SHA-256 digests before and after execution.
- **Deterministic Reproducibility**: All 4 JSON reports matched identically across two independent runs excluding `generated_at_utc`.
- **Inherited vs. Independent Scope**: Structural leakage checks verify the materialized V2 handover tables (`11/11` independent checks). Upstream temporal feature-generation claims in `data/reports/leakage_summary.json` (`9/9` dataset checks, `300/300` replay cases, `5/5` red-team attacks) remain inherited and cannot be reproduced without raw longitudinal visit histories and replay/red-team scripts.
