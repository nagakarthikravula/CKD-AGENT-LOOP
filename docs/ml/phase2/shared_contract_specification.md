# Phase 2 Shared Contract Specification (Pydantic v2 Proposal — Phase 2.1 Hardened)

- **Implementation File**: `ml/contracts_proposal.py` (**local working-tree proposal**, not yet committed/pushed)
- **Target Shared Location (Post-Approval)**: `shared/schemas.py`
- **Technology**: Pydantic v2 (`>=2.9,<3.0`; aligned with Member 2's locked `pydantic==2.14.4`)
- **Contract Schema Version**: `"2.0.0"` (`SUPPORTED_CONTRACT_SCHEMA_VERSIONS = ("2.0.0",)`)
- **Supported Evaluation Protocol Versions (Proposed)**: `("v2-sgkf5-dev-1.0",)`
- **Supported Training Protocol Versions (Proposed)**: `("v2-train-pipeline-1.0",)`
- **Status**: **PROPOSAL** — awaiting review and sign-off by Member 2 and Member 3.

---

## 1. Global Validation, Immutability, & Security Invariants

Every contract inherits from `_StrictContractModel` (`ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=False, frozen=True)`):
1. **No Unknown Fields**: Extra/unexpected JSON keys are rejected (`extra="forbid"`).
2. **No NaN / Infinity**: Non-finite floats (`NaN`, `Infinity`, `-Infinity`) are rejected everywhere (`allow_inf_nan=False` + explicit finite guards).
3. **No Silent Normalization**: `str_strip_whitespace=False` prevents Pydantic from silently stripping trailing `\n`, `\r`, `\t`, or spaces from invalid identifiers, SHA-256 digests, Git commits, or URIs.
4. **Immutability & Nested Collection Limitation**: `frozen=True` prevents post-construction attribute reassignment (`obj.field = bad` raises `ValidationError`). *Limitation*: Python `dict` and `list` fields inside frozen Pydantic models remain shallowly mutable in-process (e.g., `obj.hyperparameters["C"] = -1` does not re-trigger Pydantic validators). At cross-member or process boundaries, always exchange serialized JSON (`model_validate_json(obj.model_dump_json())`) or deep-copy + revalidate before consumption.
5. **No Bool-as-Int/Float Coercion**: `StrictInt`, `StrictFloat`, `StrictBool`, `StrictStr`, and explicit strict helpers reject `bool` disguised as `int`/`float`.
6. **Identifier Portability Policy**: `run_id`, `experiment_id`, and `artifact_id` must strictly satisfy `re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,127}", value)`, rejecting whitespace, `\n`, `\r`, `\t`, `\x00`, `/`, `\`, `..`, trailing `.` (illegal on Windows filesystems), and Windows reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`). `mlflow_run_id` enforces `re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value)`.
7. **Canonical Artifact URI & Containment Note**: `artifact_uri` must equal `artifacts/<run_id>/<experiment_id>/pipeline.joblib` and `provenance_uri` must equal `artifacts/<run_id>/<experiment_id>/provenance.json` (deferring `mlflow-artifacts:/` URIs until DEC-14 team approval, and rejecting `mlflow-artifacts://` authorities, drive letters, backslashes, URL `%`-encoding, and `..`). *Security Note*: Schema validation alone does **not** guarantee filesystem containment; Phase 8 runtime artifact resolution must independently verify `Path.resolve()`, symlink absence, and trusted root containment.

---

## 2. Contract A — `ExperimentRequest`

| Field | Type | Required / Default | Allowed Values & Constraints |
|---|---|---|---|
| `schema_version` | `str` | Default `"2.0.0"` | Must be in `SUPPORTED_CONTRACT_SCHEMA_VERSIONS` |
| `run_id` | `str` | Required | Portable safe identifier (`2..128` chars) |
| `experiment_id` | `str` | Required | Portable safe identifier (unique per attempt within `run_id`) |
| `model_type` | `ModelType` | Required | `dummy_prior`, `logistic_regression`, `random_forest`, `xgboost` |
| `hyperparameters` | `dict[str, ScalarParam]` | Default `{}` | Strict model-specific names (`[A-Za-z][A-Za-z0-9_]{0,63}`), types, solver-penalty compatibility (`elasticnet` requires non-null `l1_ratio`; `liblinear` rejects `penalty=None`), and `n_jobs in [1, 8]` |
| `dataset_version` | `Literal["V2"]` | Default `"V2"` | Must equal `"V2"` |
| `feature_schema_version` | `Literal["2.0"]` | Default `"2.0"` | Must equal `"2.0"` |
| `dataset_fingerprint` | `str` | Required | Exact 64-char lowercase hex SHA-256 (`re.fullmatch`) |
| `random_seed` | `int` | Default `42` | `0 <= random_seed <= 2147483647` (bool rejected) |
| `cv_folds` | `int` | Default `5` | `2 <= cv_folds <= 20` (bool rejected) |
| `preprocessing_profile` | `PreprocessingProfile` | Default `linear_scaled_median_onehot` | Enum of 4 approved leakage-safe profiles |
| `calibration_method` | `CalibrationMethod` | Default `none` | `none`, `sigmoid`, `isotonic` |
| `decision_threshold` | `float` | Default `0.5` | `0.0 < decision_threshold < 1.0`, finite |
| `evaluation_protocol_version` | `str` | Default `"v2-sgkf5-dev-1.0"` | Must be in `SUPPORTED_EVALUATION_PROTOCOL_VERSIONS` (proposed) |

---

## 3. Contract B — `MetricsReport` (and `FoldSummaryMetrics`)

`MetricsReport` represents a concrete sample-level evaluation slice (`development_cv_oof`, `development_cv_fold`, `official_validation_holdout`, `restricted_final_evaluation`):
- **Counts & Bounds**: `positive_count + negative_count == sample_count`, `cm.tn + cm.fp + cm.fn + cm.tp == sample_count`, `cm.tp + cm.fn == positive_count`, `cm.tn + cm.fp == negative_count`.
- **Confusion-Matrix Derived Consistency (`METRIC_CONSISTENCY_TOLERANCE = 1e-4`)**:
  - `accuracy == (tp + tn) / N`
  - `precision == tp / (tp + fp)` if `tp + fp > 0`, else `None` (must have reason in `undefined_metric_reasons`)
  - `recall == tp / (tp + fn)` if `tp + fn > 0`, else `None`
  - `specificity == tn / (tn + fp)` if `tn + fp > 0`, else `None`
  - `f1 == 2*tp / (2*tp + fp + fn)` if `2*tp + fp + fn > 0`, else `None`
- **Probability Metrics**: `auroc` must be `None` (with reason) if `positive_count == 0` or `negative_count == 0`; `average_precision` must be `None` (with reason) if `positive_count == 0`. `auroc`, `average_precision`, and `brier_score` are never derived from the confusion matrix alone.
- **Fold-Averaged Summaries**: Represented separately by `FoldSummaryMetrics` (`fold_count`, `*_mean`, `*_std`) so pooled confusion-matrix invariants are never misapplied to fold-averaged ratios.

---

## 4. Contract C — `ArtifactManifest` & `ArtifactProvenance`

### 4.1 `ArtifactManifest` (`manifest.json`)
Phase 2.1 additions marked **(Proposal Addition)**:
- `schema_version`, `artifact_id`, **`run_id` (Proposal Addition)**, `experiment_id`, `artifact_uri` (`artifacts/<run_id>/<experiment_id>/pipeline.joblib`), `serialization_format` (`"joblib"`), `sha256`, `artifact_size_bytes`, **`provenance_uri` (Proposal Addition: `artifacts/<run_id>/<experiment_id>/provenance.json`)**, **`provenance_sha256` (Proposal Addition)**, `dataset_fingerprint`, `feature_schema_version` (`"2.0"`), `authorized_feature_names` (37 ordered V2 predictors), `transformed_feature_metadata`, `model_type`, `hyperparameters`, `random_seed`, `training_protocol_version`, **`evaluation_protocol_version` (Proposal Addition)**, `git_commit`, `dependency_versions` (`python`, `scikit_learn`, etc.), `created_at_utc`.

### 4.2 `ArtifactProvenance` (`provenance.json`)
Located via `ArtifactManifest.provenance_uri` and integrity-verified via `ArtifactManifest.provenance_sha256`. Exposes: `schema_version`, `run_id`, `experiment_id`, `artifact_id`, `dataset_fingerprint`, `fold_fingerprint`, `cv_folds`, `evaluation_protocol_version`, `training_protocol_version`, `preprocessing_profile`, `calibration_method`, `decision_threshold`, `random_seed`, `git_commit`, `dependency_versions`, `created_at_utc`.

---

## 5. Contract D — `CandidateResult` & Request-to-Result Binding

- **`SUCCESS`**: requires `development_cv_metrics` (`evaluation_scope == "development_cv_oof"`), `artifact_manifest` (matching `run_id`, `experiment_id`, `model_type`, `hyperparameters`, and `evaluation_protocol_version`), `mlflow_run_id`, and `error_details=None`.
- **`FAILED`**: requires `error_details` (`StructuredError`) and `None` for `development_cv_metrics`, `validation_metrics`, and `artifact_manifest`.
- **Request-to-Result Binding (`validate_request_result_binding`)**:
  - **Exact equality required**: `schema_version`, `run_id`, `experiment_id`, `model_type`, `dataset_fingerprint`, `random_seed`, `evaluation_protocol_version`, `decision_threshold`, `calibration_method`, `preprocessing_profile`, `cv_folds`, and canonical `artifact_uri`.
  - **Subset + resolved-defaults mapping**: Every requested hyperparameter in `ExperimentRequest.hyperparameters` must remain unchanged in `CandidateResult.hyperparameters`, while `CandidateResult.hyperparameters` may include resolved estimator defaults as long as `CandidateResult.hyperparameters == ArtifactManifest.hyperparameters`.

---

## 6. Contract E — `JudgeFeedback` & Candidate-to-Judge Binding

- `FAIL` and `INCONCLUSIVE` verdicts must set `eligible_for_champion_selection = False`.
- `PASS` requires `artifact_id`, empty `failed_gates`, and `independently_verified_metrics` (never `restricted_final_evaluation`).
- **Candidate-to-Judge Binding (`validate_candidate_judge_binding`)**: verifies matching `schema_version`, `run_id`, `experiment_id`, `artifact_id`, forbids `PASS` or `eligible_for_champion_selection=True` for `FAILED` candidates, and forbids `eligible_for_champion_selection=True` for `dummy_prior` baselines.

---

## 7. Contract F — `StructuredError`

- Enforces 12 `ErrorCode` values, `ErrorStage`, non-blank `message` (no raw Python tracebacks), `retryable: bool`, and `safe_context` key filtering (`patient_id`, `landmark_id`, `raw_records`, `traceback`, `stack_trace`, `password`, `secret`, `token`, `api_key`, `credential`, `restricted_data` rejected).
