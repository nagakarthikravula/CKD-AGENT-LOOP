# Testing Guide

## 1. Test Suite Classification (`74` Modules / `366` Functions)

The static Phase 12 inventory (`E:\CKD_Contract_Review\M1_Phase12_Testing_Documentation\reports\phase12_test_inventory.{json,csv}`) classifies all repository test modules before execution. **Do not run unrestricted `pytest`.**

| Classification | Modules | Test Functions | Executed in Phase 12? |
|---|---:|---:|---|
| `PERMITTED_NONFITTING` | `17` | `154` | Yes |
| `PERMITTED_EXISTING_ARTIFACT_ACCESS` | `1` | `6` | Yes (`test_m1_a23_phase11_integration.py`) |
| `PERMITTED_READONLY_TRACKING` | `1` | `5` | Yes (`test_m1_a22_phase10_controls.py`, 1 node deselected) |
| New Phase 12 E2E non-fitting module | `1` | — | Yes (`test_m1_a24_phase12_e2e_nonfitting.py`) |
| `PROHIBITED_ACTUAL_DATASET_ACCESS` | `14` | `79` | **No** |
| `PROHIBITED_GENUINE_STATE_MUTATION` | `9` | `29` | **No** (historical tests expecting earlier ceilings) |
| `PROHIBITED_PREDICTIVE_FITTING` | `5` | `18` | **No** |
| `PROHIBITED_PREPROCESSING_FITTING` | `3` | `11` | **No** |
| `UNCLASSIFIED_NOT_EXECUTED` | `24` | `64` | **No** (conservative Phase 4 exclusions) |

One test node inside `tests/test_m1_a22_phase10_controls.py` (`test_trusted_loader_denies_untrusted_traversal_checksum_size_and_deps`) fits a 3-row `StandardScaler` and is explicitly deselected to keep `preprocessing_fits == 0`.

## 2. Tripwire-Guarded Runner (`scripts/run_phase12_nonfitting_tests.py`)

Before importing or collecting pytest, the runner installs three independent guards:
1. **Predictive fit tripwire** (`ml.training_accounting.predictive_fit_tripwire`) — blocks underlying predictive `.fit()` calls and records positive-control interceptions.
2. **Preprocessing fit guard** — wraps `fit` and `fit_transform` on `StandardScaler`, `SimpleImputer`, `OneHotEncoder`, `VarianceThreshold`, and `ColumnTransformer`.
3. **Real-repo dataset access guard** — wraps `builtins.open` to block any path resolving under `E:\CKD_AGENT_LOOP\data\datasets\`. (Temp-dir synthetic `data/datasets/train.csv` fixtures created by legacy tests remain permitted.)

After pytest exits, the runner confirms `runtime/phase8/assignment_fit_ledger.json` is byte-identical (`40,413` B, `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`).

## 3. Phase 12 End-to-End Workflows (`tests/test_m1_a24_phase12_e2e_nonfitting.py`)

Covers non-fitting Workflows A–G:
- Unfitted preprocessing & model factory contracts (zero fitting).
- Synthetic inference compatibility across all 3 existing full-development `.joblib` artifacts (bounded-byte checksum-verified reload).
- Complete 21-code `IntegrationErrorCode` structured error taxonomy verification.
- `18/18` artifact ↔ MLflow ↔ closed-ledger correspondence check.
- Disposable simulation-only ledger reservation, finalization, and reconciliation (`tmp_path` only).
- Supervised non-fitting worker allowlist safety verification.
- Byte-level preservation of the genuine ledger.

## 4. Phase 12 Execution Summary

| Item | Value |
|---|---|
| Exit code | `0` |
| Allowlisted modules | `20` (`19` existing + `test_m1_a24_phase12_e2e_nonfitting.py`) |
| Passed / Failed / Skipped | `424` passed / `0` failed / `0` skipped |
| Deselected nodes | `1` (`test_m1_a22_phase10_controls.py::test_trusted_loader_denies_untrusted_traversal_checksum_size_and_deps`) |
| Warnings | `2` (upstream Pydantic v2 deprecation warnings inside MLflow `2.22.5`) |
| Duration | `173.36` s pytest (`175.61` s runner wall time) |
| Actual underlying predictive fits | `0` |
| Predictive tripwire interceptions | `0` |
| Preprocessing fit blocks | `0` (`[]`) |
| Real-repo dataset access blocks | `0` (`[]`) |
| Genuine ledger byte-identical | `true` (`a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`) |

See `E:\CKD_Contract_Review\M1_Phase12_Testing_Documentation\reports\phase12_regression_execution_summary.json` for exact run telemetry.
