# Phase 7 Cross-DB Crash Recovery & Reconciliation Protocol

Implemented in `agent/optimization/reconciliation.py::reconcile_campaign_and_study()`.

| Crash / Anomaly Window | Local & Optuna Evidence | Action Taken | Retrains? |
| --- | --- | --- | --- |
| 1–2. After `study.ask()`, before binding | Optuna `RUNNING` trial missing from `optuna_trial_bindings`, zero unresolved/matching attempts in registry | Safely tell `TrialState.FAIL`; record `FAILED` binding (`ORPHANED_OPTUNA_TRIAL_FAILED`) | Never |
| 3–4. After `ASKED`/`PROPOSAL_VALIDATED`/`BOUND`, before `reserve_execution()` | Binding `last_reservation_id is None`, `bound_experiment_id is None`, no unresolved attempt | Safely tell `TrialState.FAIL`; update binding `FAILED` | Never |
| 5–6. After `RESERVED`/`RUNNING` claim, mid-execution crash | `execution_attempts` has unresolved `RESERVED`/`RUNNING` | Block optimization (`RECONCILIATION_REQUIRED`) until operator calls `reconcile_unresolved_attempt(..., confirm_prior_executor_inactive=True)`; slot NOT refunded | Never |
| 7. Post-Trainer outcome persistence error or `TRACKING_FAILED` | Attempt & campaign marked `RECONCILIATION_REQUIRED` / `BLOCKED_RECONCILIATION` | Block optimization until explicit operator reconciliation | Never |
| 8. After durable registry commit, before `study.tell()` | Binding in `TELL_PENDING` / `EXECUTION_COMPLETED` with saved `intended_optuna_state` & objective; Optuna trial still `RUNNING` | Reconstruct exact intended outcome from durable DB and call `study.tell()` -> mark `TOLD` | Never |
| 9. After `study.tell()`, before binding `TOLD` update | Binding in `TELL_PENDING`, Optuna already terminal with matching state & value (within `1e-12`) | Idempotently mark binding `TOLD` (`idempotent_tell_acknowledged_matching_optuna_state`) | Never |
| 9b. Conflicting Optuna terminal state/value | Optuna terminal differs from durable `intended_optuna_state` / `intended_objective_value` | Mark `RECONCILIATION_REQUIRED` and block further optimization | Never |
| 10. Missing / mismatched Optuna DB | `optuna_studies` row exists while study DB missing or user attrs differ | Fail closed (`PersistenceError` / `CampaignConfigurationMismatchError`); never reset registry or replace study | Never |
| Interrupted / terminalized `RETRY_PENDING` | Bound attempt became `INTERRUPTED` or logical experiment terminalized `FAILED` | Sync Optuna `RUNNING` trial -> `TrialState.FAIL` and binding -> `FAILED` | Never |
