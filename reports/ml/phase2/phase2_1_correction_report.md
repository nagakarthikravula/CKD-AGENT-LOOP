# Phase 2.1 Contract Review Correction & Hardening Report

## 1. Executive Summary

Following independent technical review of `Phase2_Review.zip`, eight confirmed invalid-input scenarios (`A1`, `A2`, `B1`, `B2`, `C`, `D1`, `D2`, `E`), four targeted integration hardening checks, and three team-coordination/roadmap documentation corrections were implemented in `ml/contracts_proposal.py`, `tests/test_phase2_contracts.py`, `docs/ml/phase2/`, and `reports/ml/phase2/`.

- **Architecture Proposal**: **PASS** (existing Phase 2 architecture preserved without redesign).
- **Executable Contract Validation**: **PASS** (`45/45` Phase 1 tests in `.venv`; `120/120` Phase 2.1 contract & hardening test items in the authorized isolated temporary Python `3.11.9` environment with `pydantic==2.14.4` and `pytest==8.4.2`).
- **Team-Wide Contract Approval**: **PENDING** (`shared/schemas.py` remains uncreated; local proposals await Member 2 and Member 3 sign-off on the 16 blocking decisions).

---

## 2. Root Causes, Fixes, & Before-and-After Results (8 Independent Scenarios)

| ID | Defect Scenario | Root Cause in Phase 2 | Implementation Fix in Phase 2.1 | Before | After |
|---|---|---|---|---|---|
| **A1** | `logistic_regression` with `{"penalty": "elasticnet", "solver": "saga"}` (missing `l1_ratio`) | `l1_ratio` was only validated if present and non-null; `penalty=None` with `liblinear` was also unchecked. | Enforced exact scikit-learn solver-penalty matrix (`lbfgs`/`newton-cg` -> `{l2, None}`, `liblinear` -> `{l1, l2}`, `saga` -> `{l1, l2, elasticnet, None}`) and required non-null finite `l1_ratio in [0.0, 1.0]` whenever `penalty == "elasticnet"`. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **A2** | `random_forest` with `{"n_jobs": "bad"}` | `n_jobs` was included in allowed keys without type or range checks. | Added strict integer validation (`not bool/str/float/None`) and bounded request parallelism `1 <= n_jobs <= 8` (`DEFAULT_MAX_REQUEST_N_JOBS`) for both `random_forest` and `xgboost`, plus runtime ceiling `TrainingRuntimeContext.max_allowed_n_jobs`. Unbounded `-1`/`0` rejected. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **B1** | `experiment_id = "valid-id\n"` | `ConfigDict(str_strip_whitespace=True)` silently stripped `\n` before validators ran, and `re.match(...$)` matched trailing `\n`. | Set `str_strip_whitespace=False`, replaced `$` regex with `re.fullmatch`, and explicitly rejected `\n`, `\r`, `\t`, `\x00`, whitespace, `/`, `\`, `..`, trailing `.`, and Windows reserved names across IDs and hyperparameter keys. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **B2** | `dataset_fingerprint = "a"*64 + "\n"` | `str_strip_whitespace=True` + `$` regex anchor allowed trailing newline. | Disabled whitespace stripping and enforced `re.fullmatch(r"[0-9a-f]{64}", ...)` + control/whitespace guard on all SHA-256 digests and `git_commit`. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **C** | `evaluation_protocol_version = "unknown"` | Only string length `1..64` was checked without a supported-version policy. | Added proposed registries `SUPPORTED_EVALUATION_PROTOCOL_VERSIONS = ("v2-sgkf5-dev-1.0",)` and `SUPPORTED_TRAINING_PROTOCOL_VERSIONS = ("v2-train-pipeline-1.0",)` enforced across `ExperimentRequest`, `MetricsReport`, `ArtifactManifest`, `ArtifactProvenance`, `CandidateResult`, and `TrainingRuntimeContext`. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **D1** | `artifact_uri = "mlflow-artifacts://etc/exp-synthetic-logreg-0001/pipeline.joblib"` | `uri.startswith("mlflow-artifacts:/")` matched double-slash authority URIs `mlflow-artifacts://...`. | Enforced exact canonical local relative URI `artifacts/<run_id>/<experiment_id>/pipeline.joblib` (and `provenance.json`); explicitly deferred `mlflow-artifacts:/` URI acceptance until DEC-14 team approval; rejected `//`, `:`, `%`, `\`, `..`, and whitespace. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **D2** | `CandidateResult` referencing `artifacts/wrong-run/exp-synthetic-logreg-0001/pipeline.joblib` | `ArtifactManifest` lacked `run_id`, and URI check only confirmed `experiment_id` appeared somewhere in path parts. | Added `run_id` to `ArtifactManifest`, enforced `artifacts/<run_id>/<experiment_id>/pipeline.joblib`, and verified `ArtifactManifest.run_id == CandidateResult.run_id`. | ACCEPTED | **REJECTED** (`ValidationError`) |
| **E** | `MetricsReport` with `TN=11672, FP=4023, FN=1857, TP=3448, N=21000` and `accuracy=1.0` | Only `sample_count` sums and `[0, 1]` bounds were checked; derived formulas and zero denominators were unchecked. | Enforced confusion-matrix-derived consistency (`METRIC_CONSISTENCY_TOLERANCE = 1e-4`) for `accuracy`, `precision`, `recall`, `specificity`, and `f1`, zero-denominator `None` + reason enforcement, single-class `auroc`/`average_precision` `None` enforcement, and separated `FoldSummaryMetrics` from `MetricsReport`. Updated synthetic examples to exact values. | ACCEPTED | **REJECTED** (`ValidationError`) |

---

## 3. Additional Targeted Integration Hardening Results

1. **Request-to-Result Binding (`validate_request_result_binding`)**: Enforces exact equality for `schema_version`, `run_id`, `experiment_id`, `model_type`, `dataset_fingerprint`, `random_seed`, `evaluation_protocol_version`, `decision_threshold`, `calibration_method`, `preprocessing_profile`, `cv_folds`, and canonical `artifact_uri`, while permitting resolved estimator defaults in `CandidateResult.hyperparameters == ArtifactManifest.hyperparameters` provided every requested key/value in `ExperimentRequest.hyperparameters` is preserved unchanged. Also validates `TrainingRuntimeContext` protocol registry, `max_allowed_n_jobs`, and `allow_validation_holdout_scoring`. (**PASS**)
2. **Candidate-to-Judge Binding (`validate_candidate_judge_binding`)**: Enforces `schema_version`, `run_id`, `experiment_id`, and `artifact_id` binding, rejects `PASS` or `eligible_for_champion_selection=True` on `FAILED` candidates, and explicitly rejects `eligible_for_champion_selection=True` on `dummy_prior` baselines. (**PASS**)
3. **Provenance Completeness (`ArtifactProvenance` + `ArtifactManifest` linkage)**: Added `ArtifactProvenance` schema (`provenance.json`) exposing `fold_fingerprint`, `cv_folds`, `evaluation_protocol_version`, `training_protocol_version`, `preprocessing_profile`, `calibration_method`, `decision_threshold`, `dataset_fingerprint`, and `dependency_versions`, located via `ArtifactManifest.provenance_uri` and integrity-verified via `ArtifactManifest.provenance_sha256`. (**PASS**)
4. **Immutability (`frozen=True`)**: Enabled `frozen=True` on `_StrictContractModel` so post-construction attribute mutation raises `ValidationError`. Documented the Python limitation that nested `dict`/`list` containers remain mutable in-process unless serialized/revalidated across boundaries (`model_validate_json(obj.model_dump_json())`). (**PASS**)

---

## 4. Contract Compatibility Changes & Fixture Updates

- **New Proposed Fields on `ArtifactManifest`** (require team agreement under `DEC-14` & `DEC-19`):
  - `run_id: str`
  - `provenance_uri: str` (`artifacts/<run_id>/<experiment_id>/provenance.json`)
  - `provenance_sha256: str`
  - `evaluation_protocol_version: str`
- **New Proposed Models / Helpers**: `ArtifactProvenance`, `FoldSummaryMetrics`, `validate_request_result_binding()`, `validate_candidate_judge_binding()`.
- **Updated Phase 2 Test Fixture (`test_16_undefined_metric_with_and_without_reason`)**: Previous fixture set `precision=None` on a confusion matrix with `TP + FP = 25 > 0`, which is mathematically invalid once formula consistency is enforced. Updated `test_16` to a zero-predicted-positive confusion matrix (`tn=75, fp=0, fn=25, tp=0`) where `precision` is genuinely undefined (`0/0`), preserving and strengthening the assertion.
- **Updated Synthetic Example Payloads**:
  - `docs/ml/phase2/examples/candidate_success.json`: updated `precision` (`0.461518`), `recall` (`0.649953`), `f1` (`0.539762`), `specificity` (`0.743676`), and added `run_id`, `provenance_uri`, `provenance_sha256`, `evaluation_protocol_version` to `artifact_manifest`.
  - `docs/ml/phase2/examples/judge_feedback.json`: updated `precision` (`0.428389`), `recall` (`0.619796`), `f1` (`0.506616`), `specificity` (`0.738520`) to match `tn=2525, fp=894, fn=411, tp=670`.
- **Team Coordination & Roadmap Fixes**:
  - Added Member 2 identifier hierarchy compatibility mapping (`campaign_id`, `trial_number`, retry attempt -> `run_id`, `experiment_id`, `mlflow_run_id`) as `DEC-20`.
  - Synchronized decision matrix counts across `decision_matrix.json` and `team_coordination.md` (`20` total, `1` APPROVED, `19` PROPOSED, **`16` blocking**, `4` non-blocking) with automated test enforcement.
  - Corrected roadmap phase references across all docs to match the approved 8-phase schedule (Phase 3: Dependencies/config, Phase 4: Data loader/validator, Phase 5: Preprocessing/CV, Phase 6: Model factory, Phase 7: Evaluator, Phase 8: Reusable trainer).
  - Explicitly distinguished local uncommitted Phase 2/2.1 proposals from Phase 1.1 commit `47c005ff9de6c48952b02f59b0c77e4ea696398e` on GitHub.

---

## 5. Verification Evidence

- **Phase 1 Regression Suite (`.venv` Python 3.11.9)**:
  `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_phase1_inspection.py" -v`
  -> `Ran 45 tests in 1.982s` (`45` passed, `0` failed, `0` skipped; exit code `0`).
- **Phase 2.1 Contract & Hardening Suite (isolated temp venv Python 3.11.9, `pydantic==2.14.4`, `pytest==8.4.2`)**:
  `<TEMP>\ckd_phase2_isolated_venv\Scripts\python.exe -m pytest tests/test_phase2_contracts.py -v`
  -> `120 passed in 0.32s` (`120` collected, `120` passed, `0` failed, `0` skipped; exit code `0`).
- **Synthetic Example Payloads**: All 4 JSON files validated cleanly in `test_34_synthetic_example_payload_validation`, including `validate_request_result_binding` and `validate_candidate_judge_binding`.
- **Authorized V2 Dataset Inspection**: `.venv\Scripts\python.exe scripts\inspect_data.py --data-dir data --output-dir <temp> --verify-v2-counts` -> Exit code `0` (`Phase 1 inspection PASSED`).
- **Dataset Immutability**: `11/11` files in `data/` matched Phase 1 SHA-256 checksums (`0` mismatches).
- **Repository Safety**: `.venv` untouched (`pip==24.0`, `setuptools==65.5.0` only); `git diff --stat` and `git diff --cached --stat` empty; `git diff --check` exit code `0`; `shared/` not created; no commits, pushes, or Phase 3+ implementations performed.

---

## 6. Final Verdict

- **Architecture proposal**: **PASS**
- **Executable contract validation**: **PASS**
- **Team-wide contract approval**: **PENDING** (awaiting Member 2 and Member 3 sign-off on `DEC-01`..`DEC-11`, `DEC-14`, `DEC-15`, `DEC-17`, `DEC-19`, `DEC-20`)
