# Phase 2 Module Responsibilities & Dependency Specification

This document defines the planned modular structure for `CKD-AGENT-LOOP` across Phase 2/2.1 (contracts) and Phases 3–8 (implementation). **Only `ml/__init__.py`, `ml/contracts_proposal.py`, `scripts/inspect_data.py`, and tests exist on disk in Phase 2/2.1**; Phases 3–8 modules are documented as architectural blueprints and intentionally omitted from disk until their assigned roadmap phases.

---

## 1. Dependency Rules & Layering

1. **No Circular Dependencies**: Dependency flow is strictly acyclic:
   `shared/schemas` (or `ml/contracts_proposal` in Phase 2/2.1) <- `ml/data_loader`, `ml/data_validator`, `ml/split_manager`, `ml/preprocessing`, `ml/model_factory`, `ml/evaluator`, `ml/artifact_manager` <- `ml/trainer` <- `scripts/run_baselines.py` & Member 2 Agent.
2. **Shared Isolation**: `shared/` modules (`shared/schemas.py`, `shared/mlflow_logger.py`) **must never** import Member 1's private implementation modules (`ml/trainer.py`, `ml/preprocessing.py`, etc.).
3. **Orchestration Without Duplication**: `ml/trainer.py` orchestrates validation, splitting, preprocessing, model construction, evaluation, artifact writing, and tracking; it **must not** reimplement validation, metric formulas, or preprocessing transforms inline.

---

## 2. Module-by-Module Specification

### 2.1 `ml/contracts_proposal.py`
- **Purpose**: Proposed Pydantic v2 shared data contracts, cross-contract consistency validators (`validate_request_result_binding`, `validate_candidate_judge_binding`), and `train_candidate()` behavioral stub prior to team-wide `shared/schemas.py` approval.
- **Responsibilities**: Define Contracts A–F (`ExperimentRequest`, `MetricsReport`, `ArtifactManifest`, `CandidateResult`, `JudgeFeedback`, `StructuredError`), `ArtifactProvenance`, `FoldSummaryMetrics`, supporting sub-models, V2 predictor allowlist constants, supported protocol version registries, and `TrainingRuntimeContext`.
- **Public Interfaces**: Contracts A–F, `ArtifactProvenance`, `FoldSummaryMetrics`, `TrainingRuntimeContext`, `validate_request_result_binding()`, `validate_candidate_judge_binding()`, `train_candidate()`.
- **Input / Output Types**: JSON-serializable dicts/strings -> frozen validated Pydantic models; `train_candidate(ExperimentRequest, TrainingRuntimeContext | None) -> CandidateResult` (raises `NotImplementedError` in Phase 2/2.1).
- **Dependencies**: Python stdlib + `pydantic>=2.9,<3.0`.
- **Error Handling**: Raises `pydantic.ValidationError` on invalid schemas, NaN/Inf, whitespace/control chars in IDs/hashes, path traversal, mathematical metric inconsistencies, or scope violations; `ValueError` on binding mismatches; `train_candidate` raises `NotImplementedError`.
- **Testing Strategy**: `tests/test_phase2_contracts.py` covering positive, negative, adversarial, binding, and JSON round-trip scenarios.
- **Ownership**: Member 1 (local proposal until promoted to `shared/schemas.py` with Member 2 & 3 approval).
- **Implementation Phase**: **Phase 2 / 2.1 (Implemented locally as proposal)**.

### 2.2 `ml/data_loader.py`
- **Purpose**: Authorized loading of `CKD_ML_Handover_V2` datasets and schema files.
- **Responsibilities**: Read `train.csv`, `validation.csv`, `feature_schema.json`, `target_schema.json`, and `feature_dictionary.csv`; compute dataset package SHA-256 fingerprint; separate feature matrix `X` (exact 37 authorized predictors), `y` (`simulated_decline_5pct_12m`), and grouping metadata (`patient_id`, `landmark_id`, `prediction_month`, `split`).
- **Public Interfaces**: `load_authorized_dataset(data_dir: Path, expected_fingerprint: str | None = None) -> AuthorizedDatasetBundle`.
- **Input / Output Types**: `(Path, str | None)` -> `AuthorizedDatasetBundle` dataclass containing `X_train`, `y_train`, `meta_train`, `X_val`, `y_val`, `meta_val`, `dataset_fingerprint`, `schema_metadata`.
- **Dependencies**: `pathlib`, `pandas` (or `csv`), `ml/data_validator.py`, `shared/schemas.py`.
- **Error Handling**: Raises typed pipeline errors mapping to `DATASET_MISMATCH` or `DATA_VALIDATION_FAILED` without leaking patient rows.
- **Testing Strategy**: Unit tests with synthetic mini-datasets verifying strict 37-column projection, fingerprint verification, and rejection of optional target/metadata leakage into `X`.
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 4** (Data loader and validator).

### 2.3 `ml/data_validator.py`
- **Purpose**: Runtime V2 schema, integrity, and structural leakage enforcement before training.
- **Responsibilities**: Enforce Phase 1 structural invariants (`37` predictors, `sex` categories, `int64` dtypes, finite numerical checks, zero patient/landmark overlap, exact `prediction_month` availability rules, target binary `{0, 1}` checks).
- **Public Interfaces**: `validate_loaded_bundle(bundle: AuthorizedDatasetBundle, request: ExperimentRequest) -> ValidationSummary`.
- **Input / Output Types**: `(AuthorizedDatasetBundle, ExperimentRequest)` -> `ValidationSummary` (aggregate counts & checks only).
- **Dependencies**: `scripts/inspect_data.py` shared invariants (or extracted constants), `shared/schemas.py`.
- **Error Handling**: Fail-closed mapping to `DATA_VALIDATION_FAILED` or `DATASET_MISMATCH` with aggregate `safe_context`.
- **Testing Strategy**: Adversarial fixture tests (corrupted column names, unexpected `sex` category, NaN/Inf, patient overlap across splits).
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 4** (Data loader and validator).

### 2.4 `ml/split_manager.py`
- **Purpose**: Deterministic patient-grouped cross-validation fold generation and verification.
- **Responsibilities**: Build `StratifiedGroupKFold(n_splits=cv_folds, shuffle=True, random_state=random_seed)` on `train.csv` grouped by `patient_id` and stratified by `simulated_decline_5pct_12m`; verify zero patient overlap across folds; verify every fold has both classes `{0, 1}`; compute deterministic fold-membership SHA-256 `fold_fingerprint`.
- **Public Interfaces**: `build_grouped_folds(y: Series, groups: Series, n_splits: int, random_seed: int) -> FoldPlan`.
- **Input / Output Types**: `(Series, Series, int, int)` -> `FoldPlan` (`folds: list[tuple[ndarray, ndarray]]`, `fold_fingerprint: str`, `fold_stats: list[dict]`).
- **Dependencies**: `scikit-learn` (`StratifiedGroupKFold`), `hashlib`, `shared/schemas.py`.
- **Error Handling**: Raises `SPLIT_VALIDATION_FAILED` on patient overlap, single-class fold, or infeasible `n_splits`.
- **Testing Strategy**: Unit tests verifying 0 patient overlap across all folds, identical `fold_fingerprint` across repeated calls with seed 42, and failure on single-class/small-group edge cases.
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 5** (Preprocessing and grouped CV).

### 2.5 `ml/preprocessing.py`
- **Purpose**: Leakage-safe scikit-learn preprocessing pipeline construction.
- **Responsibilities**: Build unfitted `ColumnTransformer` / `Pipeline` objects for each `PreprocessingProfile`: enforce 37-column ordering, handle constant-feature removal (`months_since_last_visit`) using training-fold-fitted variance/constant detector, median imputation + optional missingness indicators for numeric features, optional `StandardScaler`, and `OneHotEncoder(handle_unknown="ignore")` for `sex`. Extract `TransformedFeatureMetadata` from fitted transformer.
- **Public Interfaces**: `build_preprocessor(profile: PreprocessingProfile) -> Pipeline`, `extract_transformed_metadata(fitted_pipeline: Pipeline) -> TransformedFeatureMetadata`.
- **Input / Output Types**: `PreprocessingProfile` -> unfitted `sklearn.pipeline.Pipeline`; fitted `Pipeline` -> `TransformedFeatureMetadata`.
- **Dependencies**: `scikit-learn`, `shared/schemas.py`.
- **Error Handling**: Maps transformation errors or unknown training-data categories to `PREPROCESSING_FAILED`.
- **Testing Strategy**: Leakage tests proving imputer medians and scaler means/stds are computed exclusively on `train_idx` rows and never influenced by `val_idx` rows.
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 5** (Preprocessing and grouped CV).

### 2.6 `ml/model_factory.py`
- **Purpose**: Safe construction of approved estimator families and optional fold-safe calibration wrappers.
- **Responsibilities**: Map `ModelType`, validated `hyperparameters`, and `random_seed` to concrete estimator instances (`DummyClassifier`, `LogisticRegression`, `RandomForestClassifier`, `XGBClassifier`); optionally wrap in leakage-safe calibration (`CalibratedClassifierCV`) inside training folds; enforce `max_allowed_n_jobs` caps.
- **Public Interfaces**: `build_estimator(model_type: ModelType, hyperparameters: dict, random_seed: int, calibration_method: CalibrationMethod, max_n_jobs: int) -> BaseEstimator`.
- **Input / Output Types**: Validated config primitives -> unfitted scikit-learn compatible estimator supporting `predict_proba`.
- **Dependencies**: `scikit-learn`, `xgboost`, `shared/schemas.py`.
- **Error Handling**: Rejects invalid parameter combinations (`INVALID_HYPERPARAMETERS`) or estimator construction issues (`TRAINING_FAILED`).
- **Testing Strategy**: Unit tests per model family verifying deterministic predictions for fixed `random_seed`, `predict_proba` output shape `(n, 2)`, and rejection of invalid param combinations.
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 6** (Model factory).

### 2.7 `ml/evaluator.py`
- **Purpose**: Standardized calculation of classification metrics, confusion matrices, fold summaries, and calibration diagnostics.
- **Responsibilities**: Compute AUROC, Average Precision, Accuracy, Precision, Recall, F1, Specificity, Brier Score, `ConfusionMatrix`, `CalibrationSummary`, `FoldSummaryMetrics`, and explicit `undefined_metric_reasons` (never coercing undefined metrics to `0.0` or emitting `NaN`/`Inf`). Support fold-level, pooled OOF, and holdout scopes.
- **Public Interfaces**: `evaluate_predictions(y_true, y_prob, decision_threshold: float, evaluation_scope: EvaluationScope, evaluation_protocol_version: str, calibration_method: CalibrationMethod, fold_index: int | None = None) -> MetricsReport`.
- **Input / Output Types**: Array-like ground truth + positive-class probabilities + protocol metadata -> `MetricsReport`.
- **Dependencies**: `scikit-learn.metrics`, `numpy`, `shared/schemas.py`.
- **Error Handling**: Maps single-class/zero-denominator cases to `None` + documented reason; maps corrupt probability arrays (NaN, out of `[0,1]`) to `EVALUATION_FAILED`.
- **Testing Strategy**: Unit tests with known analytical confusion matrices, single-class inputs (verifying `auroc=None` with reason), and NaN rejection.
- **Ownership**: Member 1 (shared metric definitions aligned with Member 3).
- **Implementation Phase**: **Phase 7** (Evaluation metrics).

### 2.8 `ml/artifact_manager.py`
- **Purpose**: Atomic serialization, SHA-256 hashing, path/symlink containment checks, and manifest/provenance generation for candidate pipelines.
- **Responsibilities**: Resolve paths under `artifacts_root/<run_id>/<experiment_id>/`, verify resolved paths stay strictly inside `artifacts_root.resolve()` with zero symlinks, enforce immutability (no overwrite of existing `experiment_id`), write `pipeline.joblib`, `manifest.json`, `metrics.json`, and `provenance.json` (`ArtifactProvenance`) atomically via temp files + `os.replace`, compute SHA-256 and byte sizes, and clean up staging temps on partial-write failure.
- **Public Interfaces**: `save_candidate_artifact(...) -> tuple[ArtifactManifest, ArtifactProvenance]`, `verify_and_load_trusted_artifact(manifest: ArtifactManifest, artifacts_root: Path) -> Pipeline`.
- **Input / Output Types**: Fitted `Pipeline` + provenance metadata -> `(ArtifactManifest, ArtifactProvenance)`.
- **Dependencies**: `joblib`, `hashlib`, `json`, `os`, `pathlib`, `shared/schemas.py`.
- **Error Handling**: Raises `ARTIFACT_FAILED` on path traversal, symlink escape, duplicate `experiment_id`, disk/serialization error, or checksum mismatch.
- **Testing Strategy**: Round-trip save/SHA-256-verify/load tests, duplicate-ID immutability test, partial-write cleanup simulation, and path traversal/symlink rejection.
- **Ownership**: Member 1 (read/verify contract shared with Member 3).
- **Implementation Phase**: **Phase 8** (Reusable candidate trainer & artifact persistence).

### 2.9 `ml/trainer.py`
- **Purpose**: Top-level pipeline orchestration implementing `train_candidate()`.
- **Responsibilities**: Coordinate `ExperimentRequest` validation, `TrainingRuntimeContext` protocol/parallelism validation, data loading/validation, `SplitManager`, per-fold `Pipeline` (`preprocessing` + `model_factory`) fitting and OOF prediction collection, final development pipeline fit on `train.csv`, optional approved holdout validation scoring, `evaluator`, `artifact_manager`, MLflow logging, and `validate_request_result_binding()`; convert exceptions into safe `StructuredError` inside `CandidateResult`.
- **Public Interfaces**: `train_candidate(request: ExperimentRequest, runtime_context: TrainingRuntimeContext | None = None) -> CandidateResult`.
- **Input / Output Types**: `(ExperimentRequest, TrainingRuntimeContext | None)` -> `CandidateResult`.
- **Dependencies**: `ml/data_loader`, `ml/data_validator`, `ml/split_manager`, `ml/preprocessing`, `ml/model_factory`, `ml/evaluator`, `ml/artifact_manager`, `shared/schemas`, `shared/mlflow_logger`.
- **Error Handling**: Catches stage-specific exceptions and returns `CandidateResult(status="FAILED", error_details=StructuredError(...))` with zero fabricated metrics.
- **Testing Strategy**: End-to-end synthetic pipeline tests verifying fold isolation, failure handling, MLflow logging mocks/local store, and artifact completeness.
- **Ownership**: Member 1.
- **Implementation Phase**: **Phase 8** (Reusable candidate trainer).

### 2.10 `shared/schemas.py` & `shared/mlflow_logger.py`
- **Purpose**: Team-approved canonical Pydantic v2 contracts (`shared/schemas.py`) and cross-member MLflow logging utilities (`shared/mlflow_logger.py`).
- **Responsibilities**: Single source of truth imported by Member 1, Member 2, and Member 3; safe MLflow run creation/tagging/metric/artifact logging without patient-level data or cross-process nested-run assumptions.
- **Public Interfaces**: Contracts A–F + `ArtifactProvenance` + `FoldSummaryMetrics` + binding helpers + `log_candidate_run(...)`.
- **Input / Output Types**: Contract models -> MLflow run ID & logged metadata.
- **Dependencies**: `pydantic>=2.9,<3.0`, `mlflow>=2.17,<3.0` (must NOT depend on `ml/`).
- **Error Handling**: Maps tracking failures to `TRACKING_FAILED` (`retryable=True` when transient).
- **Testing Strategy**: Contract round-trip suite + MLflow local file-store logging tests.
- **Ownership**: Joint (Member 1, Member 2, Member 3 — requires explicit team approval before creation).
- **Implementation Phase**: Post-Phase 2 approval / **Phase 3** (Dependencies and configuration).

### 2.11 `scripts/inspect_data.py` & `scripts/run_baselines.py`
- **`scripts/inspect_data.py`**: Phase 1 CLI (complete and preserved on GitHub). Audits `CKD_ML_Handover_V2` and emits aggregate reports. Ownership: Member 1 (Phase 1).
- **`scripts/run_baselines.py`**: Phase 8 CLI entry point executing the 4 required baseline families (`dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`) through `train_candidate()`. Ownership: Member 1 (**Phase 8**).

### 2.12 Supporting Directories (`configs/`, `tests/`, `docs/ml/`, `reports/ml/`)
- `configs/`: Team-separated YAML configurations (**Phase 3**, post-approval; no secrets or Judge restricted paths).
- `tests/`: Automated regression, contract, unit, and leakage-guard suites (`unittest` / `pytest`).
- `docs/ml/` & `reports/ml/`: Architecture docs, ADRs, verification reports, and aggregate inspection/validation evidence.
