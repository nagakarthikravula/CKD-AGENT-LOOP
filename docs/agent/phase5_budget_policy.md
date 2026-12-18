# Phase 5 Durable Budget Policy

## 1. Fixed Initial Campaign Caps (`BudgetPolicy`)

Defined in `agent/registry_models.py` (`BudgetPolicy`, validated non-relaxably against `AgentConfig.execution_budget`):

| Resource / Limit | Field | Fixed Limit | Notes |
| --- | --- | --- | --- |
| Dummy baselines (`dummy_prior`) | `max_dummy_baselines` | `1` | Fixed baseline slot; duplicate baselines blocked once reserved/completed |
| Optimized logical experiments | `max_optimized_experiments` | `12` | Distinct logical `(campaign_id, experiment_id)` for non-dummy models |
| Additional retry reservations | `max_retry_reservations` | `2` | Total `attempt >= 2` slots across the entire campaign |
| Total trainer reservations | `max_total_reservations` | `15` | Must equal `1 + 12 + 2` |
| Max attempts per logical experiment | `max_attempts_per_experiment` | `2` | Matches `MAX_ACTIVE_CAMPAIGN_ATTEMPT` |
| Consecutive failed logical experiments | `max_consecutive_failed_experiments` | `3` | Resets to `0` upon a `SUCCEEDED` logical experiment |
| Duplicate proposal detections | `max_duplicate_proposals` | `20` | 20th detected duplicate durably transitions campaign to `STOPPED_DUPLICATES` |
| Concurrent active reservations | `max_active_reservations` | `1` | Enforced both in policy logic and via SQLite partial unique index |

## 2. Accounting Semantics (`agent/budget.py`)

- `derive_budget_snapshot()` calculates all usage strictly from committed SQLite tables (`logical_experiments`, `execution_attempts`, `duplicate_proposals`).
- **Reservations consume slots upfront**: Total reservation count (`len(attempts)`) counts all reserved/running/terminal/interrupted/reconciliation attempts so a crash or interruption never leaks free budget.
- **Consecutive failures**: `compute_consecutive_failed_streak()` walks terminal logical experiments ordered by `terminal_order`:
  - `SUCCEEDED` resets the streak to `0`.
  - `FAILED` increments the streak by `1`.
  - Mock Judge `FAIL` on a successfully trained candidate (`COMPLETED` attempt) makes the logical experiment `SUCCEEDED` at the Trainer-execution level; it does **not** trigger `TRAINING_FAILED` retry eligibility and does not break/stop via consecutive infrastructure failures.
- **Duplicate proposals**: Every duplicate `attempt == 1` proposal increments `duplicate_proposals` even when `DuplicateProposalError` is raised to the caller (committed inside an isolated write before raising). Reaching the 20th duplicate transitions the campaign to `STOPPED_DUPLICATES` atomically.
- **Consecutive failure / total budget stop transitions**: After recording a terminal attempt outcome, `CampaignRegistry` checks consecutive failure streak (`>= 3 -> STOPPED_CONSECUTIVE_FAILURES`) and remaining total/baseline+optimized+retry capacity (`-> STOPPED_BUDGET`) so subsequent attempts fail immediately against durable campaign state.
