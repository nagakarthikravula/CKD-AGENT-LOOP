# Original-to-Authoritative Field & Behavior Migration Mapping (`ml/contracts_proposal.py` `2.0.0` -> `shared/schemas.py` `1.0.0`)

This document details every schema, field, domain, and architectural change between Member 1's Phase 2.1 provisional source (`ml/contracts_proposal.py`, schema `"2.0.0"`) and Member 2's authoritative shared contract layer (`shared/`, schema `"1.0.0"`), governed by `M1-M2-007` through `M1-M2-012`.

---

## 1. Global Constants & Protocol Defaults

| Concept | Provisional (`2.0.0`) | Authoritative (`1.0.0`) | Migration Note |
|---|---|---|---|
| `schema_version` | `"2.0.0"` | `"1.0.0"` | Reset to canonical `1.0.0` for shared release (`shared.constants.SCHEMA_VERSION`) |
| `dataset_version` | `"V2"` | `"V2"` | Unchanged |
| `feature_schema_version` | `"2.0"` | `"2.0"` | Unchanged |
| `feature_bundle` | Not present | `"full_v2"` | Added as fixed canonical field (`FEATURE_BUNDLE`) |
| `preprocessing_profile` | Enum of 4 profiles (default `linear_scaled_median_onehot`) | Fixed `"default_v2"` (`PREPROCESSING_PROFILE`) | Unified to agreed V2 profile |
| `evaluation_protocol_version` | `"v2-sgkf5-dev-1.0"` | `"v2-sgkf5-dev-1.0"` | Unchanged |
| `training_protocol_version` | `"v2-train-pipeline-1.0"` | `"v2-train-pipeline-1.0"` | Unchanged |
| `random_seed` | `0..2147483647` (default `42`) | Fixed `42` (`RANDOM_SEED`) | Enforced fixed campaign setting |
| `cv_folds` | `2..20` (default `5`) | Fixed `5` (`CV_FOLDS`) | Enforced fixed campaign setting |
| `calibration_method` | `none`, `sigmoid`, `isotonic` (default `none`) | Fixed `"none"` on requests/results (`CALIBRATION_METHOD`) | `CalibrationMethod` enum retained for future calibration support |
| `decision_threshold` | `(0.0, 1.0)` (default `0.5`) | Fixed `0.5` on requests/results (`DECISION_THRESHOLD`) | `MetricsReport.decision_threshold` still validates `(0.0, 1.0)` and binds to request |
| `METRIC_ABS_TOLERANCE` | `1e-4` (`METRIC_CONSISTENCY_TOLERANCE`) | `1e-6` (`METRIC_ABS_TOLERANCE`) | Tightened per `M1-M2-007` with full-precision metrics |
| Optimization objective | Not codified as constant | `"cv_metrics.auroc"`, direction `"maximize"` | Explicitly points to pooled OOF AUROC |

---

## 2. Hyperparameter Validation Architecture (`shared/hyperparameters.py`)

Validation is cleanly separated into four functions across three domains:
1. **General estimator validation (`validate_model_hyperparameters`)**: Preserves all provisional estimator domains (`dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`), solver-penalty matrix, `elasticnet` + non-null `l1_ratio` rule, expression-text guard, strict type checks, and `MappingProxyType` interoperability.
   - **Proposed Migration Extension Requiring Member 1 Review**: `xgboost.gamma` (validated as a finite nonnegative number `>= 0`) was absent from `ml/contracts_proposal.py` but appeared in bilateral search-space discussions. It is included in `validate_model_hyperparameters` and `validate_agent_hyperparameters` and flagged for explicit Member 1 review.
2. **Initial Agent campaign request policy (`validate_agent_hyperparameters`)**:
   - Rejects `PROTECTED_HYPERPARAMETERS` (`n_jobs`, `nthread`, `num_threads`, `random_state`, `random_seed`, `seed`, `device`, `gpu_id`, `tree_method`, `objective`, `eval_metric`, `verbosity`, `verbose`, `max_iter`, `solver`).
   - Restricts `dummy_prior` to `strategy="prior"`.
   - Restricts `logistic_regression` to `penalty` in `{"l1", "l2"}` (excluding `elasticnet` and `l1_ratio`) and validates against fixed `solver="liblinear"` and `max_iter=2000` without mutating or expanding the caller's requested dictionary.
   - Agent requests reject `n_jobs` even if its integer value (`1..8`) would otherwise be valid in general estimator validation.
3. **Trainer-resolved estimator validation (`validate_resolved_hyperparameters`)**:
   - Validates tunable keys via `validate_model_hyperparameters` (supporting `n_jobs` up to `ABSOLUTE_MAX_N_JOBS = 32` at schema construction, bounded by active `runtime_context.max_allowed_n_jobs` at binding) plus documented runtime-pinned estimator keys (`random_state` for LR/RF/XGBoost; `tree_method` in `{"hist", "approx", "exact"}` and `eval_metric` in `{"logloss", "auc", "aucpr"}` for XGBoost). **Pending Member 1 approval**; never exposed to Agent search.
4. **Trusted runtime resource validation (`validate_runtime_n_jobs`)**: Enforces strict `int` (`not bool/float/str/None`), default max `8`, absolute max `32`, and supports stricter runtime ceilings.

---

## 3. Identifier Compatibility

- `validate_identifier` preserves safe internal periods (e.g., `campaign.v2`, `run.001`), requires alphanumeric start, length `2..128`, `[A-Za-z0-9._-]`, and rejects `..`, trailing `.`, whitespace/control characters, and Windows reserved device names including reserved stems with extensions (`CON`, `CON.txt`, `LPT1.model`).
- `validate_mlflow_run_id` preserves separate `[A-Za-z0-9_-]{1,128}` validation for `mlflow_run_id` and `parent_mlflow_run_id`.

---

## 4. Field-by-Field Contract Migration

### 4.1 `ExperimentRequest`

| Provisional Field | Authoritative Field | Change / Note |
|---|---|---|
| `schema_version` | `schema_version` | `"2.0.0"` -> `"1.0.0"` |
| *(via DEC-20)* | `campaign_id` | New required top-level campaign identifier |
| `run_id` | `run_id` | Execution session identifier (may change on resume) |
| `experiment_id` | `experiment_id` | Logical experiment identifier within campaign |
| *(encoded in ID)* | `attempt` | New required strict positive integer (`>= 1`) |
| `model_type` | `model_type` | Unchanged (`dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`) |
| `hyperparameters` | `hyperparameters` | Enforces `validate_agent_hyperparameters` (requested only; never expanded) |
| `dataset_version` | `dataset_version` | Unchanged (`"V2"`) |
| `feature_schema_version` | `feature_schema_version` | Unchanged (`"2.0"`) |
| `dataset_fingerprint` | `dataset_fingerprint` | Unchanged (64-hex SHA-256) |
| *(not present)* | `split_manifest_id` | New required portable identifier |
| *(not present)* | `feature_bundle` | New fixed `"full_v2"` |
| `random_seed` | `random_seed` | Fixed `42` |
| `cv_folds` | `cv_folds` | Fixed `5` |
| `preprocessing_profile` | `preprocessing_profile` | Fixed `"default_v2"` |
| `calibration_method` | `calibration_method` | Fixed `"none"` |
| `decision_threshold` | `decision_threshold` | Fixed `0.5` |
| `evaluation_protocol_version` | `evaluation_protocol_version` | Unchanged (`"v2-sgkf5-dev-1.0"`) |
| *(via DEC-20)* | `optuna_trial_number` | New optional strict int `>= 0` |
| *(via DEC-15)* | `parent_mlflow_run_id` | New optional MLflow run ID |

Prohibited aliases (rejected): `trial_id`, arbitrary dataset paths, artifact roots, resource settings (`n_jobs`, etc.).

### 4.2 `MetricsReport`, `FoldMetrics`, & `CVSummary`
- `MetricsReport` preserves all sample-level fields, `EvaluationScope`, confusion-matrix derivations, zero-denominator rules, single-class `auroc`/`average_precision` rules, and `undefined_metric_reasons`, tightening consistency tolerance from `1e-4` to `1e-6`.
- `FoldMetrics` adds explicit per-fold sample counts (`train_sample_count`, `eval_sample_count`), patient counts (`train_patient_count`, `eval_patient_count`), and `patient_overlap_count == 0` wrapping `MetricsReport(evaluation_scope="development_cv_fold")`.
- `FoldSummaryMetrics` -> `CVSummary`: Enforces `fold_count == 5`, population std (`ddof=0`), `*_defined_folds` for all 8 metrics, and explicit `undefined_metric_reasons` when `defined_folds == 0`.

### 4.3 `ArtifactManifest` & `ArtifactProvenance`
- Canonical URIs migrated from `artifacts/<run_id>/<experiment_id>/...` to `<campaign_id>/<experiment_id>/attempt_NNN/...` (`attempt_{attempt:03d}`, minimum width 3, no `artifacts/` root prefix).
- Added `manifest_uri` alongside `artifact_uri` and `provenance_uri`.
- `ArtifactManifest.sha256` renamed `artifact_sha256` for clarity alongside `provenance_sha256`.
- `ArtifactManifest` carries identity, canonical URIs, byte integrity metadata (`artifact_sha256`, `artifact_size_bytes`, `provenance_sha256`), and binding fields; `ArtifactProvenance` carries scientific/dataset/split/feature/hyperparameter/protocol/environment lineage (including `requested_hyperparameters` vs `resolved_hyperparameters`, `split_manifest_id`, `feature_bundle`, `dataset_version`).

### 4.4 `CandidateResult` & `StructuredError`
- `CandidateResult`:
  - Added `campaign_id`, `attempt`, `resolved_hyperparameters`, `dataset_version`, `feature_schema_version`, `dataset_fingerprint`, `split_manifest_id`, `feature_bundle`, `preprocessing_profile`, `calibration_method`, `decision_threshold`, `evaluation_protocol_version`, `optuna_trial_number`, `parent_mlflow_run_id`.
  - Renamed `development_cv_metrics` -> `cv_metrics`; added `fold_metrics` (5 unique folds `0..4`) and `cv_summary` (`ddof=0`).
  - Fold count (`5`) is structurally enforced via `fold_metrics` and `cv_summary.fold_count`, and both `cv_folds` and `random_seed` (`42`) are bound across `ExperimentRequest` and `ArtifactProvenance` via `validate_request_result_binding`.
  - `validation_metrics` remains optional and unauthorized unless trusted runtime grants `allow_validation_holdout_scoring=True`.
  - Restricted final evaluation scope is rejected everywhere.
- `StructuredError`: Replaced denylist-only `safe_context` check with explicit `SAFE_ERROR_CONTEXT_KEYS` allowlist + bounded scalar validation + host path/traceback/secret message guards.

### 4.5 V3/V4 ML-Facing Production & Safety Updates (`M1-M2-015` / `M1-M2-016` / `M1-V3-001`–`004`)
- **Hyperparameter 5-Layer Separation**:
  - `validate_model_hyperparameters` (Domain 1): preserves `elasticnet`, `l1_ratio`, `dummy_prior` alternatives, and XGB `gamma`/`reg_alpha` with approved project safety ceilings (`C <= 1_000_000`, `min_samples_split <= 21_000`, `min_samples_leaf <= 10_500`, int `max_features <= 1_024`, XGB weights `<= 1_000_000`).
  - `validate_agent_hyperparameters` (Domain 2): rejects `gamma`, `reg_alpha`, `bootstrap`, `solver`, `max_iter`, `l1_ratio`, and `PROTECTED_HYPERPARAMETERS` while preserving partial dicts / wider manual configs for generic schema compatibility.
  - `validate_initial_agent_search_parameters` (Domain 3 Active Policy): enforces exact M1-M2-015 initial campaign tunable spaces (rejecting e.g. `random_forest` with `n_estimators=1000`), requiring complete tunable keys when `require_complete=True` and invoked at `validate_production_candidate_acceptance`.
  - `validate_resolved_hyperparameters` (Domain 4) and `validate_production_resolved_hyperparameters` (Domain 5): enforce resolved parameter types/models and require complete fixed+tunable keys at `validate_production_candidate_acceptance`.
- **Canonical `split_manifest_id` (`M1-V3-004`)**: Restored strict 64-char lowercase hex SHA-256 validation (`validate_sha256`) across `ExperimentRequest`, `CandidateResult`, `ArtifactManifest`, `ArtifactProvenance`, and `StructuredError.safe_context`.
- **Trusted Runtime Consistency & Attempt Policy (`M1-V3-001`, `M1-V3-002`)**: `validate_production_candidate_acceptance` treats `runtime_context` as the single authoritative policy source when provided (rejecting conflicting overrides and avoiding `bool()` coercion), enforces `MAX_ACTIVE_CAMPAIGN_ATTEMPT = 2` (cannot be relaxed via `max_active_attempt`), and retains general schema `attempt` bounds `1..10_000`.
- **`MetricsReport.brier_score`**: Required finite float in `[0.0, 1.0]` for all non-empty (`sample_count > 0`) probability evaluations, including single-class slices.

### 4.6 Deferred Member 3 & Member 1 Scope
- `JudgePort`, mock-only adapter isolation, `JudgeFeedback`, `JudgeVerdict`, and `validate_candidate_judge_binding` remain deferred to Member 3 approval (`docs/shared/member3_pending_requirements.md`).
- `TrainingRuntimeContext`, actual estimator tests (`ModelFactory`), and `train_candidate()` remain owned by Member 1 (`ml.runtime`, `ml.trainer`).
