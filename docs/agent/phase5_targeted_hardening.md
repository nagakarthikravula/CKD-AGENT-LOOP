# Phase 5 Targeted Hardening (`M2-P5-001` through `M2-P5-003`)

## 1. `M2-P5-001` — Tracking Failure Correction
- **Change**: Removed `ErrorCode.TRACKING_FAILED` from `RETRY_ELIGIBLE_ERROR_CODES` in `agent/budget.py` (now strictly `{ErrorCode.TRAINING_FAILED}`).
- **Runtime Behavior** (`agent/registry.py::record_execution_outcome`):
  - A tracking failure may happen after training has finished; automatically re-running training risks silent double-execution and lost provenance.
  - Preserves the consumed execution reservation and stores any available candidate evidence / artifact references in `execution_attempts`.
  - Transitions the attempt from `RUNNING -> AttemptState.RECONCILIATION_REQUIRED` (`retry_classification = RetryClassification.UNCERTAIN`), sets `logical_experiments.logical_state = RECONCILIATION_REQUIRED`, sets `campaigns.campaign_state = BLOCKED_RECONCILIATION`, and appends event `TRACKING_UNCERTAINTY_RECORDED`.
  - Neither automatically retrains nor automatically re-evaluates; operator reconciliation (`reconcile_unresolved_attempt(..., confirm_prior_executor_inactive=True)`) moves the attempt to `INTERRUPTED` without refunding its reservation or allowing an ordinary retry.
- **Future Production Dependency**: Any future rule allowing training retry after `TRACKING_FAILED` requires trusted Member 1 proof that training never started (out of scope for Phases 5–7).

## 2. `M2-P5-002` — Conservative Transient Training Failure Classification
- **Change**: Added `APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES = frozenset({"MOCK_TRANSIENT_TRAINING_FAILURE", "MOCK_TRAINING_FAILURE"})` and `is_approved_transient_training_error()` in `agent/budget.py`.
- **Requirements Enforced by `classify_prior_attempt_for_retry()`**:
  - Prior attempt in terminal `AttemptState.FAILED` with `attempt == 1` and `trainer_status == CandidateExecutionStatus.FAILED`.
  - `error_details.error_code in RETRY_ELIGIBLE_ERROR_CODES` (`TRAINING_FAILED`).
  - `error_details.stage == ErrorStage.TRAINING` and `error_details.retryable is True`.
  - `error_details.safe_context.get("error_detail_code")` in `APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES`.
  - Unknown errors, deterministic estimator/config errors, `DATA_VALIDATION_FAILED`, `ARTIFACT_FAILED`, and `INTERNAL_ERROR` are classified `RetryClassification.NOT_RETRYABLE`.

## 3. `M2-P5-003` — Deterministic `RETRY_PENDING` Terminalization & Adversarial Coverage
- **Change**: `_terminalize_unretryable_experiments_in_tx()` and `_update_campaign_stop_state_after_terminal()` in `agent/registry.py` ensure no logical experiment stays permanently in `RETRY_PENDING` when `retries_remaining == 0`, `total_reservations_remaining == 0`, or the campaign reaches a terminal stop state (`STOPPED_BUDGET`, `STOPPED_CONSECUTIVE_FAILURES`, `STOPPED_DUPLICATES`). Unretryable pending experiments transition deterministically to `LogicalExperimentState.FAILED` with `terminal_order` assigned and `EXPERIMENT_RETRY_TERMINALIZED` emitted.
- **Verification**: `tests/agent/test_retry_policy.py` and `tests/agent/test_phase5_hardening_adversarial.py`.
