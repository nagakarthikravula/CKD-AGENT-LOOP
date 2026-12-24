# Authoritative ML-Facing Production Binding Specification (`V3`)

---

## 1. Boundary Separation

`shared/` separates generic schema/cross-contract validation from **initial production acceptance**:

1. **`ExperimentRequest` / `CandidateResult` / `ArtifactProvenance` / `validate_complete_candidate_lineage(...)`**:
   - Enforces schema version `1.0.0`, fixed protocols/profiles/bundle/seed/threshold, general numerical bounds, general Domain 3 resolved parameter types, mathematical metric consistency, and lineage binding.
2. **`validate_production_candidate_acceptance(...)`**:
   - Enforces the agreed M1-M2-015 / M1-M2-016 initial production campaign policy without mutating or weakening generic schemas.

---

## 2. Production Acceptance Signature

```python
from shared.schemas import validate_production_candidate_acceptance

def validate_production_candidate_acceptance(
    request: ExperimentRequest,
    result: CandidateResult,
    *,
    provenance: ArtifactProvenance | None,
    trusted_n_jobs: int | None = None,
    trusted_development_patient_count: int | None = None,
    runtime_context: Any | None = None,
    allow_validation_holdout_scoring: bool | None = None,
    max_active_attempt: int = 2,
) -> None: ...
```

### Usage Example

```python
from shared import (
    ArtifactProvenance,
    CandidateResult,
    ExperimentRequest,
    validate_production_candidate_acceptance,
)

# Request from Agent (fixed/runtime parameters forbidden)
request = ExperimentRequest.model_validate({
    "schema_version": "1.0.0",
    "campaign_id": "campaign-ckd-001",
    "run_id": "run-session-001",
    "experiment_id": "exp-xgb-0001",
    "attempt": 1,
    "model_type": "logistic_regression",
    "hyperparameters": {
        "C": 1.0,
        "penalty": "l2",
        "class_weight": None,
    },
    "hyperparameters": {
        "C": 1.0,
        "penalty": "l2",
        "class_weight": None,
    },
    "dataset_version": "V2",
    "feature_schema_version": "2.0",
    "dataset_fingerprint": "a" * 64,
    "split_manifest_id": "89946b0ea515060848a5ffd277f874a260c1b021715562b21e0c27b45858c59c",
    "feature_bundle": "full_v2",
    "random_seed": 42,
    "cv_folds": 5,
    "preprocessing_profile": "default_v2",
    "calibration_method": "none",
    "decision_threshold": 0.5,
    "evaluation_protocol_version": "v2-sgkf5-dev-1.0",
})

# Trusted production acceptance (explicit trusted_n_jobs=2 and patient count=250)
validate_production_candidate_acceptance(
    request,
    candidate_result,
    provenance=provenance,
    trusted_n_jobs=2,
    trusted_development_patient_count=250,
)
```

---

## 3. Exact Production-Resolved Keysets & Fixed Values (`Stage C`)

| Model | Agent-Tunable Keys (Initial Search Policy) | Runtime-Supplied / Fixed Production Keys (Complete Set Required) |
|---|---|---|
| `dummy_prior` | Optional `strategy="prior"` (default `{}`) | `strategy="prior"` |
| `logistic_regression` | `C` (`(0, 1e6]`, Optuna `0.01..10` log), `penalty` (`"l1"` or `"l2"`), `class_weight` (`None` or `"balanced"`) | All 6 keys explicitly present: `C`, `penalty`, `class_weight`, plus fixed `solver="liblinear"`, `max_iter=2000`, `random_state=42` (`elasticnet`/`l1_ratio` forbidden) |
| `random_forest` | `n_estimators` (`1..2000`), `max_depth` (`None` or `1..128`), `min_samples_split` (`2..21_000`), `min_samples_leaf` (`1..10_500`), `max_features`, `class_weight` | All 9 keys explicitly present: `n_estimators`, `max_depth`, `min_samples_split`, `min_samples_leaf`, `max_features`, `class_weight`, plus fixed `random_state=42`, `bootstrap=True`, `n_jobs=trusted_n_jobs` |
| `xgboost` | `n_estimators` (`1..5000`), `max_depth` (`1..16`), `learning_rate`, `subsample`, `colsample_bytree`, `min_child_weight`, `reg_lambda`, `scale_pos_weight` | All 16 keys explicitly present: all 8 tunable keys plus fixed `random_state=42`, `n_jobs=trusted_n_jobs`, `tree_method="hist"`, `eval_metric="logloss"`, `objective="binary:logistic"`, `device="cpu"`, `gamma=0`, `reg_alpha=0` |

Missing keys are never silently filled in at acceptance; all keys must match `request.hyperparameters` via strict type-aware equality (`strict_scalar_equal`).

---

## 4. Phase 3 Agent Optimizer Handoff (`Stage G`)

`shared.hyperparameters.INITIAL_AGENT_SEARCH_SPACE` exports the agreed Optuna sampling grid metadata for Phase 3 (`Optuna` is not implemented in Phase 2):
- `logistic_regression`: `C` (`0.01..10.0`, log), `penalty` (`"l1"`, `"l2"`), `class_weight` (`None`, `"balanced"`).
- `random_forest`: `n_estimators` (`100..250`, step `50`), `max_depth` (`4, 8, 12, 16`), `min_samples_split` (`2..12`), `min_samples_leaf` (`1..5`), `max_features` (`"sqrt", 0.5`), `class_weight` (`None, "balanced", "balanced_subsample"`).
- `xgboost`: `n_estimators` (`100..250`, step `50`), `max_depth` (`2..5`), `learning_rate` (`0.02..0.2`, log), `subsample` (`0.7..1.0`), `colsample_bytree` (`0.7..1.0`), `min_child_weight` (`1..5`), `reg_lambda` (`0.1..5.0`, log), `scale_pos_weight` (`1, 2, 3`).

Fixed/runtime keys (`strategy`, `solver`, `max_iter`, `random_state`, `bootstrap`, `n_jobs`, `tree_method`, `eval_metric`, `objective`, `device`, `gamma`, `reg_alpha`) are **never** sampled or submitted by the optimizer.
