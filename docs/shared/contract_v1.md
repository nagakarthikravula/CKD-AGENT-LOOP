# Authoritative Shared Contract Specification (`shared/schemas.py` v1.0.0)

- **Milestone**: `M1-M2-012` (Implementing `M1-M2-007` / `M1-M2-008` / `M1-M2-011`)
- **Owner**: Member 2 (Autonomous Agent Engineer)
- **Authoritative Public Import**: `from shared.schemas import ...`
- **Schema Version**: `"1.0.0"` (`SUPPORTED_CONTRACT_SCHEMA_VERSIONS = ("1.0.0",)`)
- **Python / Dependency Baseline**: Python `3.11.9`, Pydantic `2.14.4`

---

## 1. Canonical Contract Configuration

| Setting | Authoritative Value |
|---|---|
| `schema_version` | `"1.0.0"` |
| `dataset_version` | `"V2"` |
| `feature_schema_version` | `"2.0"` |
| `feature_bundle` | `"full_v2"` |
| `preprocessing_profile` | `"default_v2"` |
| `evaluation_protocol_version` | `"v2-sgkf5-dev-1.0"` |
| `training_protocol_version` | `"v2-train-pipeline-1.0"` |
| `random_seed` | `42` |
| `cv_folds` | `5` (patient-grouped `StratifiedGroupKFold`, shuffle enabled, seed `42`) |
| `calibration_method` | `"none"` |
| `decision_threshold` | `0.5` |
| `optimization_objective` | `"cv_metrics.auroc"` (pooled OOF AUROC, never mean fold AUROC) |
| `optimization_direction` | `"maximize"` |
| `metric_absolute_tolerance` | `1e-6` (provisional mathematical consistency tolerance, **not** champion-ranking tolerance) |
| Canonical `model_type` values | `"dummy_prior"`, `"logistic_regression"`, `"random_forest"`, `"xgboost"` |

`dummy_prior` is a baseline reference only and is never eligible for champion selection.

---

## 2. Global Validation, Immutability, & Boundary Revalidation

Every contract inherits from `_StrictContractModel`:
- `extra="forbid"` (rejects unknown fields, prohibited `trial_id`, host paths, and resource overrides)
- `allow_inf_nan=False` (rejects `NaN`, `Infinity`, `-Infinity`)
- `str_strip_whitespace=False` (prevents silent stripping of whitespace/newlines)
- `frozen=True` (rejects post-construction attribute reassignment)

### Nested Mutation & Boundary Revalidation Strategy
Because Pydantic `frozen=True` alone does not protect nested mutable dictionaries or bypasses like `model_construct` and `model_copy(update=...)`:
1. **Defensive copying + read-only runtime views**: Dict fields are copied on input and wrapped in sorted `MappingProxyType` views (`PlainSerializer` restores `dict` on dump/JSON). Sequence fields (`fold_metrics`, `authorized_feature_names`, `warnings`, `pipeline_steps`, etc.) are stored as immutable `tuple`s.
2. **Deterministic serialization**: Dictionary keys in frozen mappings are sorted deterministically, and `serialize_canonical_json(model)` emits sorted-key JSON with `allow_nan=False`.
3. **Explicit boundary revalidation**: `revalidate_contract`, `revalidate_experiment_request`, `revalidate_candidate_result`, `revalidate_artifact_manifest`, and `revalidate_artifact_provenance` extract actual current raw values recursively from `__dict__` / `__pydantic_extra__` and run `model_validate`, catching nested mutations, `model_construct`, `model_copy(update=...)`, and `object.__setattr__`.
4. **Honest scope limit**: Pydantic and Python-level wrappers do **not** prevent malicious code executing inside the same Python process from mutating memory or internals; trusted cross-process boundaries should exchange serialized JSON and run boundary revalidation.

---

## 3. Contract Summary

### 3.1 `ExperimentRequest`
- **Identity fields**: `campaign_id`, `run_id`, `experiment_id`, `attempt` (strict int `1..10_000` general schema bound; non-relaxable `1..2` active initial campaign bound enforced at `validate_production_candidate_acceptance`), plus optional `optuna_trial_number` (strict int `>= 0`) and `parent_mlflow_run_id`.
  - Logical identity: `(campaign_id, experiment_id)`.
  - Execution identity: `(campaign_id, experiment_id, attempt)`.
  - `run_id` represents an execution session and may change on resume.
  - **Lowercase Policy**: New Agent campaign/experiment IDs must use lowercase ASCII at generation time alongside Agent-registry & storage `casefold()` uniqueness enforcement; schema-level `validate_identifier` preserves mixed-case compatibility (`[A-Za-z0-9][A-Za-z0-9._-]*`).
- **`split_manifest_id` (M1-M2-007 / M1-V3-004)**: Strict lowercase 64-character hexadecimal SHA-256 digest (`validate_sha256`) enforced consistently across `ExperimentRequest`, `CandidateResult`, `ArtifactManifest`, `ArtifactProvenance`, and `StructuredError.safe_context["split_manifest_id"]` (never a portable string identifier; distinct from `fold_fingerprint`).
- **MLflow run ID**: `validate_mlflow_run_id` enforces `[A-Za-z0-9_-]{1,128}` (`fullmatch`).
- **Fixed protocol settings**: Enforces `schema_version="1.0.0"`, `dataset_version="V2"`, `feature_schema_version="2.0"`, `feature_bundle="full_v2"`, `random_seed=42`, `cv_folds=5`, `preprocessing_profile="default_v2"`, `calibration_method="none"`, `decision_threshold=0.5`, `evaluation_protocol_version="v2-sgkf5-dev-1.0"`.
- **Hyperparameters**: Validated via `validate_agent_hyperparameters` (Domain 2 general Agent request safety; retains wide project bounds and partial mapping compatibility) and `validate_initial_agent_search_parameters` (Domain 3 active Optuna campaign search policy enforced at `validate_production_candidate_acceptance`, rejecting wider manual experiments such as `random_forest` with `n_estimators=1000` and requiring complete tunable parameters when `require_complete=True`). Domain 1 (`validate_model_hyperparameters`) preserves `elasticnet`, `l1_ratio`, `gamma`, and `reg_alpha` migration support under the Stage F safety bounds.

### 3.2 `MetricsReport`, `FoldMetrics`, & `CVSummary`
- **`EvaluationScope`**: `development_cv_oof`, `development_cv_fold`, `official_validation_holdout`, `restricted_final_evaluation`.
- **`MetricsReport`**: Validates counts (`positive_count + negative_count == sample_count`, confusion matrix totals/classes), metric bounds `[0.0, 1.0]`, finiteness, **required non-null finite `brier_score` in `[0.0, 1.0]` for all non-empty (`sample_count > 0`) probability evaluations** (including single-class slices), confusion-matrix-derived consistency for `accuracy`, `precision`, `recall`, `specificity`, and `f1` within `METRIC_ABS_TOLERANCE = 1e-6` (full precision preserved), zero-denominator `None`, single-class `auroc=None`, zero-positive `average_precision=None`, `CalibrationSummary` consistency (`expected_calibration_error <= maximum_calibration_error + METRIC_ABS_TOLERANCE`), and exact `undefined_metric_reasons` consistency.
- **`FoldMetrics`**: Holds `fold_index` (`0..4`), `train_sample_count`, `eval_sample_count`, `train_patient_count`, `eval_patient_count`, `patient_overlap_count == 0`, and `metrics: MetricsReport` (`evaluation_scope="development_cv_fold"`). `CandidateResult` additionally verifies `fold.train_sample_count + fold.eval_sample_count == cv_metrics.sample_count` and uniform `train_patient_count + eval_patient_count` across all 5 folds. At the production acceptance boundary, `validate_production_candidate_acceptance` binds every fold's `train_patient_count + eval_patient_count == trusted_development_patient_count`. *Note*: These structural checks do **not** prove actual row-level patient-disjoint splitting; true patient separation remains a trusted Member 1 runtime responsibility.
- **`CVSummary`**: Enforces `fold_count == 5`, population standard deviation (`ddof=0`), `*_defined_folds` for metrics, and explicit `undefined_metric_reasons` when `defined_folds == 0`.

### 3.3 `ArtifactManifest` & `ArtifactProvenance`
- Canonical URIs relative to trusted artifact root (no `artifacts/` prefix):
  - `<campaign_id>/<experiment_id>/attempt_NNN/pipeline.joblib`
  - `<campaign_id>/<experiment_id>/attempt_NNN/manifest.json`
  - `<campaign_id>/<experiment_id>/attempt_NNN/provenance.json`
  - (`attempt` formatted with minimum 3 digits `attempt_{attempt:03d}`).
- Rejects absolute paths, drive letters, backslashes, URL schemes/authorities, `%`-encoding, `..`, noncanonical filenames, and cross-campaign/experiment/attempt references.
- `ArtifactProvenance` enforces all 37 ordered V2 predictors from `feature_manifest.json` and rejects metadata, target, and prohibited future-outcome columns.

### 3.4 `CandidateResult` & `StructuredError`
- `CandidateResult` statuses: `SUCCESS` and `FAILED`.
- `SUCCESS` requires `resolved_hyperparameters` (validated via `validate_resolved_hyperparameters` up to `ABSOLUTE_MAX_N_JOBS=32`), `cv_metrics` (`development_cv_oof`), 5 unique `fold_metrics` (`0..4`) whose counts, fold partitions, and confusion matrix sum consistently to `cv_metrics`, matching `cv_summary` (`ddof=0` within `1e-6`), `artifact_manifest`, and `mlflow_run_id`, with `error_details=None`, plus `calibration_summary.method == calibration_method` across `cv_metrics`, `fold_metrics`, and optional `validation_metrics`.
- `FAILED` requires `error_details: StructuredError` and `None` for `cv_metrics`, `fold_metrics`, `cv_summary`, `validation_metrics`, and `artifact_manifest`.
- **Undefined primary AUROC**: Exposed via `has_usable_optimization_score` (`False` when `auroc is None`) and `optimization_score` (`None`, never `0.0` or `cv_summary.auroc_mean`).
- **`StructuredError`**: Uses an explicit `SAFE_ERROR_CONTEXT_KEYS` allowlist with per-key scalar type enforcement, semantic format/enum/identifier/protocol checks per context key, and bounded scalars; rejects raw tracebacks, credential/ID markers (`password:`, `patient_id=`, etc.), drive paths, UNC paths (`\\\\server\\share`, `//server/share`), and POSIX root prefixes. Pattern filtering is defense in depth and does not guarantee privacy on arbitrary free text; trusted producer-side sanitization remains mandatory.

### 3.5 Cross-Contract Binding, Complete Lineage, & Production Acceptance
- **`validate_request_result_binding`**: Performs boundary revalidation and verifies identity, protocol, fixed settings, type-aware hyperparameter equality (`strict_scalar_equal` / `strict_mapping_equal`), resolved `random_state == request.random_seed`, `n_jobs <= max_allowed_n_jobs`, `validation_metrics.calibration_summary.method`, and `allow_validation_holdout_scoring` for both `SUCCESS` and `FAILED` results. When `provenance=None` (default), this is a **partial** request-result check only (cannot verify `random_seed`, `authorized_feature_names`, or `fold_fingerprint`).
- **`validate_complete_candidate_lineage`**: Explicit complete-verification boundary (equivalent to `require_provenance=True`) requiring valid `ArtifactProvenance` for `SUCCESS` results while preserving legitimate `FAILED` results with `provenance=None`.
- **`validate_production_candidate_acceptance`**: Authoritative V4 ML-facing initial production acceptance boundary (`M1-M2-015` / `M1-M2-016` / `M1-V3-001`–`004`). Treats `runtime_context` as the single authoritative policy source when supplied (rejecting conflicting explicit `trusted_n_jobs`, `trusted_development_patient_count`, or `allow_validation_holdout_scoring`, and avoiding `bool()` coercion), preserves scalar-only testing when `runtime_context=None` (scalar args alone do not prove trusted runtime origin), enforces non-relaxable active `attempt <= 2`, enforces `validate_initial_agent_search_parameters` (`require_complete=True`), enforces complete `validate_production_resolved_hyperparameters`, binds canonical SHA-256 `split_manifest_id` and fold patient totals, and verifies non-null finite `brier_score`. See `production_binding_spec.md`.
