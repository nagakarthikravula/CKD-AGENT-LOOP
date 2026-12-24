# Phase 11 Protected Holdout Allowance, Atomic Reservation & Idempotency

## Durable Protected Holdout Allowance (`synthetic_holdout_allowances`)

- Key: `allowance_key = "allow-" + sha256({"synthetic_holdout_id": synthetic_holdout_id.casefold()})[:24]`.
- Uniqueness constraints:
  - `allowance_key TEXT PRIMARY KEY`
  - `synthetic_holdout_id TEXT NOT NULL UNIQUE`
  - `authorization_id TEXT NOT NULL UNIQUE`
  - `evaluation_op_id TEXT NOT NULL UNIQUE`
- A new `campaign_id`, new `run_id`, new `authorization_id`, new `evaluation_op_id`, or renamed `synthetic_final_protocol_version` / `synthetic_final_policy_version` targeting the same `synthetic_holdout_id` is rejected fail-closed (`FinalAuthorizationError` / `FinalReservationError`).

## Atomic Reservation & Execution Protocol

1. `reserve_evaluation_atomically` runs inside `BEGIN IMMEDIATE`, re-verifies campaign closure, zero integrity blocks, `verify_freeze_integrity`, active `ISSUED` authorization, request & reservation digests, and unused `synthetic_holdout_allowances`.
2. Inserts `synthetic_holdout_allowances` (`RESERVED`), `synthetic_final_operations` (`RESERVED`, `invocation_count = 0`), updates authorization to `RESERVED`, and commits.
3. `claim_evaluation_running_atomically` transitions `RESERVED -> RUNNING`, `invocation_count = 1`, `authorization_state = CONSUMED`, and `allowance_status = CONSUMED` inside `BEGIN IMMEDIATE` **and commits before calling `MockFinalEvaluator.evaluate_reserved`**.
4. SQLite write locks are never held across external evaluator execution.
5. Identical replay of a completed operation returns `(public_result, approved_reference, decision, False)` without incrementing `evaluator.invocation_count`. Conflicting replay preserves original records, records an integrity incident (`CONFLICTING_FINAL_RESERVATION_ATTEMPTED`), and raises `FinalReservationError`.
