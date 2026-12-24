# CKD Agent Loop — Phase 2 ML Pipeline Architecture

- **Project**: CKD Agent Loop — Virtusa Jatayuvu
- **Role**: Member 1 — ML Pipeline Engineer
- **Branch**: `feature/1-ml-pipeline` (Issue `#1`)
- **Latest GitHub Milestone Commit**: `47c005ff9de6c48952b02f59b0c77e4ea696398e` (Phase 1 & 1.1)
- **Local Working-Tree Status**: Phase 2 & 2.1 deliverables exist **locally only** (uncommitted and not yet pushed to GitHub).
- **Dataset Package**: `CKD_ML_Handover_V2` (`feature_schema.json` v2.0, `clinical_validation: false`)
- **Document Status**: **PROPOSAL** (pending Member 2 & Member 3 team alignment; no Phases 3–8 execution implemented).

> **Research Scope Disclaimer**: This project is a synthetic longitudinal research proof-of-concept (POC), not a clinically validated medical system (`clinical_validation: false`).

---

## 1. Existing Team Contract Inspection & Publication Status

Inspection of repository branches on GitHub confirmed:
- `feature/1-ml-pipeline` (remote commit `47c005ff9de6c48952b02f59b0c77e4ea696398e`): contains Phase 0, Phase 1, and Phase 1.1 deliverables (`scripts/inspect_data.py`, `tests/test_phase1_inspection.py`, `docs/ml/phase1_dataset_assessment.md`, `reports/ml/phase1/*`). No `shared/` directory existed.
- `origin/feature/2-agent-loop` (remote commit `910b0b9`): contains only `.gitignore`, `README.md`, `requirements-agent.txt`, and `requirements-agent-lock.txt` (locking `pydantic==2.14.4`, `mlflow==2.22.5`, `pytest==8.4.2`, `optuna`, `PyYAML`). No shared schemas or MLflow utilities exist yet on GitHub.
- `origin/main` (remote commit `14249b9`): contains only `.gitignore` and `README.md`.
- No Member 3 remote branch exists on GitHub yet.

**Limitation & Architectural Response**: Because no authoritative team-approved `shared/schemas.py` or `shared/mlflow_logger.py` exists yet on GitHub, Member 1 **did not** publish unilaterally into `shared/`. Proposed contracts are maintained **locally** under Member 1's owned namespace (`ml/contracts_proposal.py`) for team review and approval.

---

## 2. Project Ownership Boundaries

| Member | Role | Owns | Explicitly Prohibited |
|---|---|---|---|
| **Member 1** | ML Pipeline Engineer | Authorized data loading, dataset validation, leakage-safe preprocessing, patient-grouped CV, model construction (`ModelFactory`), candidate training, development evaluation metrics, probability calibration support, artifact serialization & SHA-256 manifests, MLflow candidate logging, reusable `train_candidate()` interface | Must **not** implement Optuna or autonomous experiment selection; must **not** implement Judge acceptance verdicts; must **not** access Member 3's restricted final evaluation dataset |
| **Member 2** | Autonomous Agent Engineer | Experiment planning, hyperparameter search, Optuna integration, experiment budget enforcement, search strategy, Judge feedback interpretation, retry decisions, eligible candidate selection, champion selection & freezing, agent execution state | Must **not** alter preprocessing/fold-leakage rules inside ML pipeline or access restricted final evaluation data |
| **Member 3** | Independent Judge Engineer | Independent artifact verification, independent metric recalculation, candidate acceptance gates, `PASS` / `FAIL` / `INCONCLUSIVE` verdicts, leakage & reproducibility checks, independent final evaluation, restricted evaluation dataset ownership | Must **not** expose restricted final evaluation data or feedback to Member 2's optimization loop |

---

## 3. End-to-End 18-Step System Lifecycle (Proposed)

1. **Objective Input**: Human supplies experiment objectives, primary metric preferences, and constraints.
2. **Request Construction**: Member 2 (Agent) constructs a validated `ExperimentRequest`.
3. **Request Handoff**: Member 1 (ML Pipeline) receives `ExperimentRequest` via `train_candidate()`.
4. **Dataset & Schema Verification**: Authorized `CKD_ML_Handover_V2` identity, dataset fingerprint, feature schema (`2.0`), and structural integrity are verified (reusing Phase 1 fail-closed invariants).
5. **Grouped Fold Establishment**: Patient-grouped development folds (`StratifiedGroupKFold`, proposed 5 folds, `random_state=42`, grouped by `patient_id`) are generated/verified on `train.csv` only.
6. **Fold-Isolated Preprocessing**: Preprocessing (imputation, optional missingness indicators, encoding, scaling, zero-variance handling) is fitted **exclusively** inside each training fold.
7. **Model Construction**: Requested model (`dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`) is constructed via `ModelFactory` with validated hyperparameters and `random_seed`.
8. **Training & Development Evaluation**: Cross-validation OOF predictions and development metrics are computed; final development pipeline is fitted on the training partition per approved protocol (and optional holdout validation scoring only under approved access policy).
9. **Artifact & Provenance Generation**: Combined preprocessing + estimator pipeline is serialized atomically with `manifest.json`, `metrics.json`, and `provenance.json`, including SHA-256 checksums.
10. **Experiment Tracking**: Candidate parameters, dataset/schema provenance, development metrics, and artifact references are logged to MLflow.
11. **Result Return**: `CandidateResult` (`SUCCESS` or `FAILED` with `StructuredError`) is returned to Agent/orchestrator.
12. **Independent Judge Verification**: Member 3 verifies artifact integrity, provenance, leakage/reproducibility checks, and independently recalculates metrics.
13. **Judge Feedback**: `JudgeFeedback` (`PASS`, `FAIL`, or `INCONCLUSIVE`) is returned to Member 2.
14. **Agent Next Action**: Member 2 interprets `JudgeFeedback` and decides the next experiment within its search budget.
15. **Candidate Comparison**: Only candidates with `JudgeFeedback.verdict == "PASS"` and `eligible_for_champion_selection == True` enter the eligible pool (`dummy_prior` is always ineligible).
16. **Champion Freeze**: Member 2 selects and freezes the final champion candidate.
17. **Restricted Final Evaluation**: Member 3 evaluates the frozen champion on the locked, Member 3-owned final evaluation dataset.
18. **Final Verdict**: Member 3 issues final approval or rejection.

### Development Evaluation vs. Restricted Final Evaluation Isolation

- **Development Evaluation**: Executed on `train.csv` via patient-grouped cross-validation (and `validation.csv` only under team-approved holdout access rules). Feeds candidate ranking and Agent iteration.
- **Restricted Final Evaluation**: Owned exclusively by Member 3 on locked data unseen by Members 1 and 2. **Never** influences hyperparameter search, feature selection, decision threshold selection, probability calibration, or champion selection.

---

## 4. Approved Implementation Roadmap & Target Module Layout

### 4.1 Approved Phase Roadmap (Member 1)
- **Phase 0–1.1**: Repository safety, V2 dataset inspection, and validation hardening (Complete, pushed to GitHub).
- **Phase 2 / 2.1**: Architecture design, shared-contract proposals, and contract hardening (**Current phase — local review package**).
- **Phase 3**: Dependencies and configuration.
- **Phase 4**: Data loader and validator (`ml/data_loader.py`, `ml/data_validator.py`).
- **Phase 5**: Preprocessing and grouped CV (`ml/preprocessing.py`, `ml/split_manager.py`).
- **Phase 6**: Model factory (`ml/model_factory.py`).
- **Phase 7**: Evaluation metrics (`ml/evaluator.py`).
- **Phase 8**: Reusable candidate trainer (`ml/artifact_manager.py`, `ml/trainer.py`, `scripts/run_baselines.py`).

### 4.2 Target Module Directory Structure

```text
CKD-AGENT-LOOP/
├── ml/
│   ├── __init__.py                  # Phase 2/2.1: exports proposed contracts & stub
│   ├── contracts_proposal.py        # Phase 2/2.1: hardened Pydantic v2 schemas (local proposal)
│   ├── data_loader.py               # Phase 4: authorized handover loading
│   ├── data_validator.py            # Phase 4: V2 schema & structural guards
│   ├── preprocessing.py             # Phase 5: leakage-safe ColumnTransformer builders
│   ├── split_manager.py             # Phase 5: StratifiedGroupKFold + fold fingerprinting
│   ├── model_factory.py             # Phase 6: model construction & param mapping
│   ├── evaluator.py                 # Phase 7: metrics, confusion matrix, calibration
│   ├── artifact_manager.py          # Phase 8: atomic Joblib + SHA-256 manifests
│   └── trainer.py                   # Phase 8: orchestration of candidate training
├── shared/                          # Deferred until team approval of contracts
│   ├── schemas.py                   # Approved shared Pydantic contracts
│   └── mlflow_logger.py             # Approved shared MLflow helper
├── configs/                         # Phase 3: approved YAML configurations
├── scripts/
│   ├── inspect_data.py              # Phase 1 (complete, preserved on GitHub)
│   └── run_baselines.py             # Phase 8: baseline runner CLI
├── tests/
│   ├── test_phase1_inspection.py    # Phase 1 (45 passing tests on GitHub)
│   └── test_phase2_contracts.py     # Phase 2/2.1 (local contract validation tests)
├── docs/ml/
│   ├── phase1_dataset_assessment.md
│   └── phase2/                      # Phase 2/2.1 architecture & coordination docs (local)
└── reports/ml/
    ├── phase1/
    └── phase2/
```

*Note*: Empty Phases 3–8 module files are **intentionally not created** in Phase 2/2.1 so the repository never implies unimplemented phases are complete.

---

## 5. Proposed Reusable Training Interface

```python
def train_candidate(
    request: ExperimentRequest,
    runtime_context: TrainingRuntimeContext | None = None,
) -> CandidateResult:
    ...
```

### Design Decision on `TrainingRuntimeContext`

`TrainingRuntimeContext` provides trusted host/environment dependency injection (`data_dir`, `artifacts_root`, `mlflow_tracking_uri`, `mlflow_experiment_name`, `allow_validation_holdout_scoring`, `max_allowed_n_jobs`, `supported_evaluation_protocol_versions`, `supported_training_protocol_versions`, and active protocol versions) without embedding filesystem paths, credentials, or Judge-restricted paths inside `ExperimentRequest`.

### Behavioral Contract

- **Must**: Validate `request` and `runtime_context`; enforce registered `evaluation_protocol_version` and `max_allowed_n_jobs`; verify authorized V2 dataset identity and fingerprint; construct requested model; fit preprocessing strictly inside training folds; run patient-grouped CV; compute development `MetricsReport`; train final development candidate per approved protocol; write atomic candidate artifact + manifest + provenance; log MLflow provenance; enforce `validate_request_result_binding()` before returning `CandidateResult`.
- **Must Not**: Select the next experiment; call Optuna; emit Judge acceptance decisions; access restricted final evaluation data; automatically promote a candidate to champion; execute arbitrary code or expressions supplied in `request`.
- **Phase 2 / 2.1 Behavior**: `train_candidate()` explicitly raises `NotImplementedError`.

---

## 6. Model Factory Architecture (Planned for Phase 6)

| Model Identifier | Expected Estimator Class | Key Hyperparameters (Typed) | Invalid Combinations / Constraints | Preprocessing Needs | Parallelism & Imbalance Notes |
|---|---|---|---|---|---|
| `dummy_prior` | `sklearn.dummy.DummyClassifier` | `strategy`: `"prior"` (default), `"most_frequent"`, `"stratified"` | Any param outside `{"strategy"}` rejected. **Ineligible as champion.** | Standard column selection + minimal imputer/encoder for pipeline uniformity | `n_jobs` N/A; deterministic prior probability baseline |
| `logistic_regression` | `sklearn.linear_model.LogisticRegression` | `C` (`float > 0`), `penalty` (`"l1"`, `"l2"`, `"elasticnet"`, `None`), `solver` (`"lbfgs"`, `"liblinear"`, `"saga"`, `"newton-cg"`), `max_iter` (`50..100000`), `class_weight` (`None` / `"balanced"`), `l1_ratio` (`[0, 1]`) | `lbfgs`/`newton-cg` allow `{"l2", None}`; `liblinear` allows `{"l1", "l2"}` (rejects `None`); `saga` allows `{"l1", "l2", "elasticnet", None}`. **`elasticnet` requires non-null `l1_ratio` in `[0, 1]`; `l1_ratio` forbidden otherwise.** | Requires numeric scaling (`StandardScaler`) + missingness indicators + one-hot `sex` | Single-threaded deterministic per `random_state`; supports `class_weight="balanced"` |
| `random_forest` | `sklearn.ensemble.RandomForestClassifier` | `n_estimators` (`1..2000`), `max_depth` (`None` or `1..128`), `min_samples_split` (`>=2`), `min_samples_leaf` (`>=1`), `max_features` (`"sqrt"`, `"log2"`, `(0,1]`, `int>=1`, `None`), `class_weight` (`None`, `"balanced"`, `"balanced_subsample"`), `n_jobs` (`int in [1, 8]`) | Strings/bools/floats/`<=0`/`-1` for `n_jobs` rejected; invalid `max_features` rejected | Median imputation + one-hot `sex` (scaling optional); missingness indicators recommended | **Proposed parallelism policy**: request `n_jobs` bounded to `[1, 8]` (runtime ceiling enforced by `TrainingRuntimeContext.max_allowed_n_jobs`); unbounded `-1` prohibited without trusted runtime authorization |
| `xgboost` | `xgboost.XGBClassifier` | `n_estimators` (`1..5000`), `max_depth` (`1..16`), `learning_rate` (`(0, 1]`), `subsample` (`(0, 1]`), `colsample_bytree` (`(0, 1]`), `min_child_weight` (`>=0`), `reg_alpha` (`>=0`), `reg_lambda` (`>=0`), `scale_pos_weight` (`>0`), `n_jobs` (`int in [1, 8]`) | Non-positive `learning_rate`/`scale_pos_weight`, out-of-range fractions, unbounded `n_jobs` (`-1`/`0`/str/bool) rejected | Numeric float casting + one-hot `sex` (tree-native NaN handling or median imputation per profile) | Pin `random_state`, `tree_method="hist"`, `eval_metric="logloss"`, bounded `n_jobs`; `scale_pos_weight` handles ~25.3% positive prevalence |

All 4 model families must expose `predict_proba(X)[:, 1]` for positive class `1` probabilities.

---

## 7. Configuration Architecture (Planned for Phase 3)

Configurations are strictly separated by ownership boundary (no credentials in YAML, no machine-specific Windows paths, no Judge restricted dataset paths in Member 1 configs):

1. **Team-Approved Shared Configuration (Proposed `configs/shared_protocol.yaml` post-approval)**:
   - `dataset_version: "V2"`, `feature_schema_version: "2.0"`, `primary_target: "simulated_decline_5pct_12m"`
   - `cv_folds: 5`, `cv_seed: 42`, `default_decision_threshold: 0.5`, `primary_ranking_metric: "auroc"`
   - `supported_evaluation_protocol_versions: ["v2-sgkf5-dev-1.0"]`
   - `mlflow_experiment_name` and relative `artifacts_root: "artifacts"`
2. **Member 1 Implementation Configuration (Proposed `configs/ml_pipeline.yaml`)**:
   - `data_dir: "data"`, preprocessing profile defaults, allowed `ModelType` mappings, resource limits (`max_allowed_n_jobs: 8`), calibration defaults.
3. **Member 2 Optimization Configuration (Owned by Member 2)**:
   - Optuna search spaces, study storage, trial budget, retry limits.
4. **Member 3 Judge Configuration (Owned by Member 3)**:
   - Acceptance gate thresholds, restricted final evaluation dataset path (isolated from Member 1 & 2).

---

## 8. Failure Handling & Reproducibility Protocol

- **Fail-Closed Validation**: Any request violation, schema version mismatch, unknown evaluation protocol version, dataset fingerprint mismatch, split overlap, or invalid hyperparameter returns `CandidateResult(status="FAILED", error_details=StructuredError(...))` with `development_cv_metrics=None`, `validation_metrics=None`, and `artifact_manifest=None`.
- **Missing Mandatory Evidence**: A candidate missing `pipeline.joblib`, `manifest.json`, `metrics.json`, `provenance.json`, or valid `mlflow_run_id` is `FAILED` and **must never** enter Judge eligibility.
- **Immutability & Idempotency**: Duplicate `experiment_id` under the same `run_id` must fail with `ARTIFACT_FAILED` (never silently overwrite completed candidate artifacts). Deterministic invalid-input errors set `retryable=False`; transient tracking/I/O failures set `retryable=True` while preserving partial-write cleanup.
- **Reproducibility Scope**: Reproducibility is defined through explicit tracking of dataset SHA-256 fingerprint, schema versions, `random_seed`, deterministic fold-membership hash (`fold_fingerprint`), model hyperparameters, preprocessing profile, dependency versions, Git commit SHA, and runtime metadata. Exact bit-for-bit numerical identity across distinct OS/CPU architectures or multi-threaded BLAS backends is explicitly **not** promised.
