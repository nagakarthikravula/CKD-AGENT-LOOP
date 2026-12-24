# Phase 5 Conservative Recovery & Reconciliation Protocol

Defined in `agent/recovery.py` (`assess_recovery_state`), `agent/registry.py` (`reconcile_unresolved_attempt`), and `scripts/run_persistent_mock_agent.py reconcile`.

## 1. Core Conservative Design Principle

A restarted process (`run_id_2 != run_id_1`) must **not** assume that an unresolved `RESERVED`, `RUNNING`, or `RECONCILIATION_REQUIRED` attempt from `run_id_1` belonged to a dead process, because another worker process may still be executing externally or an external write may have succeeded right before termination.

Therefore:
- `assess_recovery_state()` detects every attempt in `UNRESOLVED_ATTEMPT_STATES` (`RESERVED`, `RUNNING`, `RECONCILIATION_REQUIRED`) and distinguishes `same_session_unresolved` vs `other_session_unresolved`.
- While any unresolved attempt exists, `safe_to_execute_new_work = False`, `requires_explicit_operator_recovery = True`, and all calls to `reserve_execution()` raise `ReconciliationRequiredError` (or `SequentialExecutionError`).
- Opening a new session (`open_campaign_session`) **never** auto-marks unresolved rows as interrupted.

## 2. Crash / Partial-Write Scenarios

1. **Pre-Trainer crash (`AttemptState.RESERVED`)**: Budget slot already allocated; attempt never claimed `RUNNING`.
2. **Mid-execution kill (`AttemptState.RUNNING`, `confirmed_invoked = 1`)**: Worker died or stalled while external Trainer/Judge ran outside DB locks.
3. **Post-execution persistence failure (`AttemptState.RECONCILIATION_REQUIRED`, `CampaignState.BLOCKED_RECONCILIATION`)**: `PersistentAgentController` caught a `PersistenceError` while committing `record_execution_outcome()`, leaving outcome durability uncertain.

## 3. Explicit Operator Reconciliation

To unblock a campaign:
1. Inspect unresolved reservations with `registry.list_unresolved_attempts(campaign_id)` or CLI `status`.
2. Independently confirm the prior executor process is no longer running.
3. Call `registry.reconcile_unresolved_attempt(campaign_id, reservation_id, reason=..., confirm_prior_executor_inactive=True)` (or CLI `reconcile ... --confirm-inactive`).
   - Calling with `confirm_prior_executor_inactive=False` or empty reason fails closed (`ReconciliationRequiredError` / `ValueError`).
   - Transitions the attempt to `AttemptState.INTERRUPTED` (preserving its consumed reservation slot — retries are **not** granted on `INTERRUPTED`).
   - Transitions the logical experiment to `LogicalExperimentState.FAILED` (updating consecutive failure streak).
   - Recalculates `CampaignState` (`ACTIVE`, or `STOPPED_CONSECUTIVE_FAILURES` / `STOPPED_BUDGET` if limits are now hit).
   - Appends an `ATTEMPT_RECONCILED_INTERRUPTED` audit event.
