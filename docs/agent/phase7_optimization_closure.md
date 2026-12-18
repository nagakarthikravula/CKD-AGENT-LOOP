# Phase 7 Permanent Optimization Closure Policy

Implemented in `agent/optimization/trial_registry.py::close_optimization()` and `agent/optimization/optimizer.py::MockOptimizationDriver`.

## Closure Triggers
- Optimized logical experiments exhausted (`optimized_remaining == 0`) with no retryable `RETRY_PENDING` capacity remaining.
- Total execution reservations exhausted (`total_reservations_remaining == 0`).
- Consecutive terminal failed logical experiments `>= 3` (`STOPPED_CONSECUTIVE_FAILURES`).
- Duplicate scientific proposals `>= 20` (`STOPPED_DUPLICATES`).
- Between-step elapsed time exceeding `provisional_campaign_duration_minutes` (between-step check only; does not interrupt synchronous calls mid-flight).
- Explicit operator closure (`MockOptimizationDriver.close_optimization_explicitly`).

## Effects Persisted in SQLite (`campaigns`)
- Sets `optimization_closed = 1`, `optimization_closed_at_utc`, `optimization_close_reason`, and appends `OPTIMIZATION_PERMANENTLY_CLOSED`.
- After closure:
  - `study.ask()` is strictly refused across restarts (`OPTIMIZATION_CLOSED`).
  - No new scientific proposals or new execution reservations are allocated.
  - All historical records and safe pending-tell synchronization for already-completed attempts remain intact.
