# Phase 5 Execution Attempt & Campaign State Machines

## 1. Execution Attempt State Machine (`AttemptState`)

Defined in `agent/registry_models.py`:

```text
RESERVED
  ├──> RUNNING ──> COMPLETED (terminal)
  │       ├──> FAILED (terminal)
  │       ├──> RECONCILIATION_REQUIRED (unresolved, blocks campaign)
  │       └──> INTERRUPTED (terminal via explicit operator reconciliation)
  ├──> RECONCILIATION_REQUIRED (unresolved, blocks campaign)
  └──> INTERRUPTED (terminal via explicit operator reconciliation)

RECONCILIATION_REQUIRED
  └──> INTERRUPTED (terminal via explicit operator reconciliation)
```

- `TERMINAL_ATTEMPT_STATES = {COMPLETED, FAILED, INTERRUPTED}`
- `UNRESOLVED_ATTEMPT_STATES = {RESERVED, RUNNING, RECONCILIATION_REQUIRED}`
- Single active-slot partial unique SQLite index `idx_one_active_attempt_per_campaign` prevents more than one row per campaign from occupying `UNRESOLVED_ATTEMPT_STATES`.
- `claim_and_mark_running()` requires `attempt_state == RESERVED` and transitions atomically to `RUNNING` with `confirmed_invoked = 1`. A duplicate claim raises `PersistenceError` / state mismatch cleanly.

## 2. Logical Experiment States (`LogicalExperimentState`)

- `PENDING`: Initial attempt reserved (`attempt=1`).
- `ACTIVE`: Attempt running or active retry reserved.
- `RETRY_PENDING`: `attempt=1` reached `FAILED` with retryable `TRAINING_FAILED` or `TRACKING_FAILED` and retries remain.
- `SUCCEEDED`: Execution completed (`COMPLETED`, regardless of Mock Judge `PASS`/`FAIL`/`INCONCLUSIVE`).
- `FAILED`: Non-retryable execution failure, or `attempt=2` failed, or `INTERRUPTED` (via reconciliation — consumes logical experiment without automatic retry).
- `RECONCILIATION_REQUIRED`: Post-execution persistence failed cleanly or operator recovery required; resolves to `FAILED` once reconciled to `INTERRUPTED`.

## 3. Campaign States (`CampaignState`)

- `ACTIVE`: Ready for new or retryable reservations (when no unresolved attempt exists).
- `STOPPED_BUDGET`: `total_reservations_used >= 15` (or no further baseline/optimized/retry capacity can be used).
- `STOPPED_CONSECUTIVE_FAILURES`: Consecutive terminal `FAILED` logical experiments reached `3`.
- `STOPPED_DUPLICATES`: Recorded duplicate proposal count reached `20`.
- `BLOCKED_RECONCILIATION`: Unresolved state escalated by `mark_uncertain_persistence_failure()`. Cleared back to `ACTIVE` (or recalculated stopped state) only via explicit operator `reconcile_unresolved_attempt(..., confirm_prior_executor_inactive=True)`.
