# Artifact Management Guide

## 1. Local Phase 10 Artifact Inventory (`artifacts/run_m1a22_phase10/`)

Produced under `M1-A22-PHASE10-OPTIONC-18FIT-ARTIFACT-MLFLOW-01` (`ml/phase10_artifacts.py`). All artifacts are stored locally and excluded from Git publication (`.gitignore` excludes `artifacts/` and `*.joblib`).

- **Total fitted pipeline artifacts:** `18`
  - `15` canonical CV fold pipelines (`3` primary models × `5` folds)
  - `3` full-development refit pipelines (`1` per primary model family)
- **Production eligibility:** All `18/18` artifacts carry **`production_lineage_eligible: false`** (research development artifacts only).
- **Reload verification (Phase 10):** `18/18` trusted bounded-byte reloads passed with `max_abs_probability_diff = 0.0` and `0` label mismatches.

### Full-Development Refit Summary

| Model | Artifact Size | Refit Duration | Transformed Features |
|---|---:|---:|---:|
| `logistic_regression` | `4,042` B | `1.612` s | `42` |
| `random_forest` | `125,992` B | `2.923` s | `42` |
| `xgboost` | `15,362` B | `1.567` s | `42` |

## 2. Trusted Loading Controls (`ml/integration/artifact_adapter.py`)

Before unpickling or running `.predict_proba()` on any local artifact:
1. Resolve the requested `artifact_id` exclusively through `load_trusted_phase10_artifact_index()` (no arbitrary caller file paths).
2. Enforce canonical root containment — reject `..`, backslashes, symlinks escaping `artifacts/run_m1a22_phase10/`, or untrusted sources (`UNTRUSTED_ARTIFACT_SOURCE`).
3. Verify exact file byte size against the manifest within bounded-byte limits.
4. Verify SHA-256 checksum against the manifest (`ARTIFACT_INTEGRITY_MISMATCH`).
5. Verify artifact role matches the requested operation (`ARTIFACT_ROLE_MISMATCH`).
6. Verify dependency compatibility metadata before returning the loaded pipeline.

## 3. Non-Fitting Inference Boundary

`load_verified_artifact_for_nonfitting_inference()` allows reading an existing verified local pipeline and running synthetic inference (`.predict()` / `.predict_proba()`) **without** invoking `.fit()`, modifying artifacts, reserializing, or touching actual datasets.
