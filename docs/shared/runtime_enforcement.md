# Schema vs. Runtime Enforcement Matrix, Limitations, & Review Checklists

---

## 1. Schema vs. Runtime Enforcement Responsibility Matrix

| Concern | Shared Contract Layer (`shared/`) | Trusted Runtime Responsibility (Member 1 / Member 3) |
|---|---|---|
| Identifier syntax, length, trailing dot, Windows reserved names | **Enforced** (`validate_identifier`) | Agent must generate lowercase ASCII IDs and enforce `casefold()` uniqueness; runtime must scan for case-variant collision on Windows NTFS and use exclusive creation (`mkdir(..., exist_ok=False)` / `O_CREAT\|O_EXCL`) — never `os.replace()` alone, which overwrites existing targets |
| Hyperparameter types, domains, solver-penalty compatibility, 3 domains | **Enforced** (`validate_model_hyperparameters`, `validate_agent_hyperparameters`, `validate_resolved_hyperparameters`, `validate_production_resolved_hyperparameters`) | Actual scikit-learn / XGBoost estimator construction & convergence (`ModelFactory`); pinned production defaults (`bootstrap=True`, `gamma=0`, `reg_alpha=0`, etc.) |
| `n_jobs` ceiling & rejection in Agent requests | **Enforced** (rejected in `ExperimentRequest`; `1..32` schema cap; explicit `trusted_n_jobs` required in `validate_production_candidate_acceptance` — never implicitly `8`) | Enforces host CPU budget (`TrainingRuntimeContext`, initial allocation `2`) |
| Dataset SHA-256 format & V2 version pinning | **Enforced** (64-hex SHA-256 format, `"V2"`, `"2.0"`, `"full_v2"`) | Computes actual SHA-256 over dataset files and validates 42-column V2 schema |
| Patient-grouped CV separation (`patient_overlap_count == 0`, 5 folds) | **Structural check only** (5 folds `0..4`, `patient_overlap_count == 0`, fold partition & confusion matrix sums) | Generates `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` and verifies true `patient_id` disjointness on rows |
| Metric consistency & undefined metric rules | **Enforced** (`1e-6` consistency tolerance, `ECE <= MCE + 1e-6`, zero-denominator & single-class `None` + reasons, `ddof=0` summary) | Computes exact probabilities, ROC/PR curves, calibration diagnostics, and OOF predictions from fitted models |
| Undefined primary AUROC handling | **Enforced** (`has_usable_optimization_score=False`, `optimization_score=None`) | Agent/Optuna loop must treat `None` as pruned/unusable trial and never convert to numeric score |
| Artifact URI lexical safety (`<campaign_id>/<experiment_id>/attempt_NNN/...`) | **Enforced** (`validate_artifact_uri`) | Enforces `Path.resolve()` containment inside `artifacts_root`, symlink absence, atomic staging, immutability, actual byte SHA-256 verification, and trusted deserialization |
| `StructuredError` privacy (`safe_context` allowlist, per-key types, traceback/path/UNC/secret markers) | **Enforced** (`SAFE_ERROR_CONTEXT_KEYS` allowlist + per-key scalar types + marker checks) | Producer must sanitize arbitrary exception messages before constructing `StructuredError` |
| Complete lineage binding (`random_seed`, features, split) | **Enforced on complete boundary** (`validate_complete_candidate_lineage` requires `ArtifactProvenance` for `SUCCESS`) | Runtime/Orchestrator must persist and pass `ArtifactProvenance` at verification boundaries |
| In-process mutation & bypasses (`model_construct`, `model_copy`) | **Mitigated** (`frozen=True`, `MappingProxyType`, `tuple`, `revalidate_*`) | Cross-process boundaries must exchange JSON and invoke `revalidate_*` on receipt |
| Validation holdout (`validation.csv`) & restricted final evaluation isolation | **Enforced structurally** (`allow_validation_holdout_scoring=False` default in binding; `restricted_final_evaluation` rejected in `CandidateResult`) | Member 1 gates `validation.csv` scoring; Member 3 owns restricted final evaluation isolation |

---

## 2. Known Limitations & Unresolved Decisions

1. **In-Process Python Mutation**: Pydantic `frozen=True` and `MappingProxyType` cannot block deliberate in-process code from mutating private state via `object.__setattr__`, `model_construct`, or `model_copy(update=...)`. Cross-boundary callers must run `revalidate_contract` / `revalidate_*` (automatically invoked inside `validate_request_result_binding` and `validate_manifest_provenance_binding`).
2. **Production Estimator Compatibility Not Verified Here**: No real ML models are trained in Phase 2. Actual compatibility of `logistic_regression` (`liblinear`, `max_iter=2000`), `random_forest`, and `xgboost` with installed library versions requires Member 1 Phase 6/8 integration tests.
3. **Free-Text Error Sanitization**: Schema regex/marker checks cannot guarantee PII-free free-text `StructuredError.message` strings; runtime exception handlers must sanitize messages before emission.
4. **Provisional Consistency Tolerance (`1e-6`)**: Subject to regression validation against real full-precision scikit-learn metrics in Phase 7/8.
5. **Unresolved Architectural Items**:
   - Proposed `xgboost.gamma` extension (`>= 0`).
   - Exact `ArtifactManifest` vs `ArtifactProvenance` field split.
   - `sha256` -> `artifact_sha256` naming and addition of `manifest_uri`.
   - `split_manifest_id` generation scheme and `fold_fingerprint` computation.
   - Cross-member artifact transport (`mlflow-artifacts:/` vs shared artifact root).
   - MLflow parent-child run lifecycle (`shared/mlflow_logger.py`).
   - `validation.csv` holdout scoring frequency policy.
   - Member 3 `JudgeFeedback` schema, gate codes, and restricted final evaluation protocol.

---

## 3. Member 1 Review Checklist (ML Pipeline Engineer)

- [ ] Confirm `schema_version = "1.0.0"` and canonical fixed defaults (`full_v2`, `default_v2`, `random_seed=42`, `cv_folds=5`, `calibration_method="none"`, `decision_threshold=0.5`, `METRIC_ABS_TOLERANCE=1e-6`).
- [ ] Review proposed `xgboost.gamma` (>= 0) addition in `shared/hyperparameters.py`.
- [ ] Confirm initial Agent campaign restriction on `logistic_regression` (`solver="liblinear"`, `max_iter=2000`, `elasticnet`/`l1_ratio` excluded) while general estimator validator preserves `elasticnet` + `A1`/`A2`.
- [ ] Review `ArtifactManifest` vs `ArtifactProvenance` field allocation, `artifact_sha256` naming, `manifest_uri` inclusion, and `<campaign_id>/<experiment_id>/attempt_NNN/` path layout (no `artifacts/` prefix).
- [ ] Confirm `CandidateResult` field structure (`cv_metrics`, `fold_metrics`, `cv_summary`, `resolved_hyperparameters`, `split_manifest_id`, `optuna_trial_number`, `parent_mlflow_run_id`) and placement of `random_seed`/`cv_folds`.
- [ ] Confirm `SAFE_ERROR_CONTEXT_KEYS` allowlist covers all Phase 4–8 ML pipeline error diagnostics.
- [ ] Verify production `ml.runtime.TrainingRuntimeContext` exposes `allow_validation_holdout_scoring`, `max_allowed_n_jobs`, `supported_evaluation_protocol_versions`, and `supported_training_protocol_versions` compatible with `validate_request_result_binding`.

---

## 4. Member 3 Deferred Coordination Checklist (Independent Judge Engineer)

- [ ] Define future replaceable `JudgePort` boundary and explicit mock-only development adapter (isolated from production; never allow silent production fallback to mock approval).
- [ ] Confirm authoritative `JudgeFeedback` and `JudgeVerdict` (`PASS`, `FAIL`, `INCONCLUSIVE`) contracts in coordination with Members 1 & 2.
- [ ] Confirm `dummy_prior` permanent exclusion from champion eligibility and `FAILED` candidate rejection rules.
- [ ] Confirm `validate_candidate_judge_binding` over `(campaign_id, experiment_id, attempt)` and `artifact_id`.
- [ ] Confirm Brier calibration gate / threshold policies, validation checkpoint limits, and champion-ranking tie-breakers (distinct from `METRIC_ABS_TOLERANCE = 1e-6`).
- [ ] Confirm `validation.csv` holdout scoring authorization protocol (`allow_validation_holdout_scoring`) vs Judge independent verification.
- [ ] Confirm physical/permission isolation of the restricted final evaluation dataset and verification of `pipeline.joblib` + `provenance.json` SHA-256 integrity prior to trusted deserialization (matching SHA-256 alone never establishes pickle safety).
