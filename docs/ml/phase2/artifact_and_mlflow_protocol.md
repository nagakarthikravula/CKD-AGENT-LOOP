# Artifact Management & MLflow Tracking Protocol (Phase 2.1 Proposal)

> **Status**: Proposal only (local working tree). No model serialization, artifact generation, or MLflow server execution occurs in Phase 2/2.1.

---

## 1. Local Candidate Artifact Layout

```text
artifacts/
└── <run_id>/
    └── <experiment_id>/
        ├── pipeline.joblib
        ├── manifest.json
        ├── metrics.json
        └── provenance.json
```

*(Note: `artifacts/` and `*.joblib` are excluded from Git via `.gitignore` lines 36–38. Never commit generated model binaries.)*

### 1.1 Artifact Contents
- **`pipeline.joblib`**: Single `scikit-learn` `Pipeline` bundling the training-fitted `ColumnTransformer` (preprocessor) and fitted estimator (and fold-safe calibrator if enabled).
- **`manifest.json`**: Serialized `ArtifactManifest` containing `artifact_id`, `run_id`, `experiment_id`, canonical `artifact_uri`, `sha256` of `pipeline.joblib`, `artifact_size_bytes`, `provenance_uri`, `provenance_sha256`, `dataset_fingerprint`, `authorized_feature_names` (37), `transformed_feature_metadata`, `model_type`, `hyperparameters`, `random_seed`, `training_protocol_version`, `evaluation_protocol_version`, `git_commit`, `dependency_versions`, and `created_at_utc`.
- **`metrics.json`**: Contains pooled `development_cv_oof` `MetricsReport`, per-fold `development_cv_fold` reports (`0..4`), `FoldSummaryMetrics` (mean ± std), and optional `official_validation_holdout` report (if permitted by policy).
- **`provenance.json`**: Serialized `ArtifactProvenance` located via `manifest.provenance_uri` (`artifacts/<run_id>/<experiment_id>/provenance.json`) and integrity-verified via `manifest.provenance_sha256`. Exposes `fold_fingerprint`, `cv_folds`, `evaluation_protocol_version`, `training_protocol_version`, `preprocessing_profile`, `calibration_method`, `decision_threshold`, `dataset_fingerprint`, `random_seed`, `git_commit`, and `dependency_versions` (zero patient-level data).

---

## 2. Artifact Safety, Integrity, and Lifecycle Rules

1. **Identifier Portability & Traversal Prevention**:
   - `run_id`, `experiment_id`, and `artifact_id` must satisfy `re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,127}", value)`, rejecting whitespace, `\n`, `\r`, `\t`, `\x00`, `/`, `\`, `..`, trailing `.`, and Windows reserved names.
   - `artifact_uri` must strictly match `artifacts/<run_id>/<experiment_id>/pipeline.joblib`, and `provenance_uri` must strictly match `artifacts/<run_id>/<experiment_id>/provenance.json`. Any `mlflow-artifacts://` authority, scheme colon, backslash, percent-encoded separator (`%2e`, `%2f`), or cross-run/cross-experiment mismatch is rejected at schema validation.
   - **Containment Limitation**: Schema validation alone does **not** guarantee filesystem containment. Phase 8 runtime artifact loading/writing must independently resolve `(artifacts_root / run_id / experiment_id).resolve()`, verify absence of symlinks, and enforce strict containment inside `artifacts_root.resolve()`.
2. **Immutability (No Silent Overwrite)**:
   - If `artifacts/<run_id>/<experiment_id>/` already exists, fail closed with `ARTIFACT_FAILED` (`retryable=False`). Retry attempts must allocate a new `experiment_id`.
3. **Atomic Writing & Partial-Write Cleanup**:
   - Write into a temporary staging directory `artifacts/<run_id>/.tmp-<experiment_id>-<uuid>/`, compute `sha256` and `artifact_size_bytes` from finalized files, write `manifest.json`, and atomically promote via `os.replace()`. Clean up staging files on any failure.
4. **SHA-256 Verification vs. Deserialization Security**:
   - Member 3 (Judge) verifies `sha256(pipeline.joblib) == manifest.sha256`, `size == manifest.artifact_size_bytes`, and `sha256(provenance.json) == manifest.provenance_sha256` before loading.
   - **Critical Security Rule**: SHA-256 verifies **integrity relative to a trusted manifest**, **not** the safety or authenticity of arbitrary serialized Python objects. Only trusted `joblib` artifacts created by the authorized pipeline and verified against a trusted manifest may be deserialized.
5. **Versioning & Dependency Compatibility**:
   - `manifest.json` and `provenance.json` pin `git_commit` and `dependency_versions` (`python`, `scikit_learn`, `xgboost`, `joblib`, `pydantic`).

### 2.1 Cross-Member Artifact URI & Transfer Mechanism (**TEAM APPROVAL REQUIRED — DEC-14**)
- Member 1 **must not** assume a local Windows path (`E:\CKD_AGENT_LOOP\artifacts\...`) is readable by Member 2 or Member 3 on another machine/container.
- **Phase 2.1 Decision**: Acceptance of `mlflow-artifacts:/...` URIs is **explicitly deferred** until the team approves the cross-member artifact storage/transfer mechanism (shared MLflow artifact store vs. shared mounted root vs. artifact bundle export). Meanwhile, canonical local URIs `artifacts/<run_id>/<experiment_id>/pipeline.joblib` are enforced.

---

## 3. MLflow Experiment Tracking Conventions (Proposed)

> No MLflow tracking server is started and no MLflow logging utility is implemented in Phase 2/2.1.

### 3.1 Run Hierarchy & Ownership (**TEAM APPROVAL REQUIRED — DEC-15**)
- **Experiment Naming**: `ckd-agent-loop-v2-dev` (shared team configuration).
- **Proposed Parent-Child Structure**:
  - **Parent Agent Run** (`run_id` / `campaign_id`): Created and closed by **Member 2 (Autonomous Agent)** to group an optimization session under budget.
  - **Child Candidate Run** (`experiment_id` -> `mlflow_run_id`): Created and closed by **Member 1 (`ml/trainer.py` / `shared/mlflow_logger.py`)** for each `train_candidate()` invocation.
  - **Cross-Process Warning**: MLflow nested runs (`nested=True`) do **not** automatically link across separate processes without explicit `mlflow_parent_run_id` / `mlflow.parentRunId` coordination. Runs must always be tagged with `ckd.run_id` and `ckd.experiment_id`.

### 3.2 Mandatory Logged Fields per Candidate Run
- **Tags**: `ckd.run_id`, `ckd.experiment_id`, `ckd.model_type`, `ckd.dataset_version="V2"`, `ckd.feature_schema_version="2.0"`, `ckd.dataset_fingerprint`, `ckd.evaluation_protocol_version`, `ckd.git_commit`, `ckd.execution_status`, `ckd.error_code` (if failed), `ckd.fold_fingerprint`.
- **Parameters**: `model_type`, `random_seed`, `cv_folds`, `preprocessing_profile`, `calibration_method`, `decision_threshold`, and flattened `hp.<name>` hyperparameters.
- **Metrics** (Development only; `SUCCESS` runs only): `cv_oof_auroc`, `cv_oof_average_precision`, `cv_oof_brier_score`, `cv_oof_accuracy`, `cv_oof_precision`, `cv_oof_recall`, `cv_oof_f1`, `cv_oof_specificity`, `cv_oof_ece`, plus `duration_seconds` (omit `None` metrics).
- **Artifacts**: `manifest.json`, `metrics.json`, `provenance.json`, and `pipeline.joblib`.
- **Strict Prohibitions**: Never log patient-level predictions, patient IDs, landmark IDs, raw CSV slices, or restricted final evaluation records to MLflow. Never create competing shared MLflow loggers prior to team approval of `shared/mlflow_logger.py`.
