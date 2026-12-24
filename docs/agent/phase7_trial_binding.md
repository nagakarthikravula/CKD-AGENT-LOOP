# Phase 7 Trial Binding & Ask-and-Tell Lifecycle (`optuna_trial_bindings`)

## 1. 1-to-1 Binding Uniqueness Rules
Persisted in `optuna_trial_bindings` (`campaigns.sqlite3` schema `v1.1.0`):
- `UNIQUE(campaign_id, study_name, optuna_trial_number)`: at most one binding record per Optuna trial number.
- `UNIQUE(campaign_id, bound_experiment_id)` + `FOREIGN KEY(campaign_id, bound_experiment_id) REFERENCES logical_experiments(campaign_id, experiment_id)`: at most one Optuna trial may bind to any allocated logical experiment (`bound_experiment_id` stays `NULL` for `DUPLICATE_REJECTED`, `INVALID_PROPOSAL`, and pre-reservation `FAILED` rows).
- **Retry Reuse**: When `attempt=1` enters `RETRY_PENDING`, the binding stays in `TrialLifecycleState.RETRY_PENDING` and Optuna trial remains `RUNNING`. Executing `attempt=2` reuses the existing `optuna_trial_number` and `bound_experiment_id` without calling `study.ask()`.

## 2. Trial Synchronization Lifecycle (`TrialLifecycleState`)
```text
ASKED -> PROPOSAL_VALIDATED -> [BOUND / EXECUTION_RESERVED]
  ├── Duplicate rejected      -> DUPLICATE_REJECTED (Optuna FAIL, no slot consumed)
  ├── Validation error        -> INVALID_PROPOSAL   (Optuna FAIL)
  ├── Retryable Trainer fail  -> RETRY_PENDING      (Optuna stays RUNNING)
  ├── Execution uncertainty   -> RECONCILIATION_REQUIRED (Optuna stays RUNNING, optimization blocked)
  └── Terminal result         -> TELL_PENDING (intended state + objective saved)
                                    └── study.tell() -> TOLD
```
