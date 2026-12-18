# Phase 5 Conservative Retry Policy

Defined in `agent/budget.py` (`RETRY_ELIGIBLE_ERROR_CODES`, `classify_prior_attempt_for_retry`) and enforced in `agent/registry.py`.

## 1. Strict Retry Eligibility Criteria (`attempt == 2`)

A second attempt (`attempt=2`) for an existing `(campaign_id, experiment_id)` is permitted **only if ALL** of the following hold:

1. `attempt=1` already exists and is in `AttemptState.FAILED`.
2. Prior `trainer_status == CandidateExecutionStatus.FAILED`.
3. Prior `error_details` exists, has `retryable is True`, and `error_details.error_code` is in `RETRY_ELIGIBLE_ERROR_CODES`:
   - `ErrorCode.TRAINING_FAILED`
   - `ErrorCode.TRACKING_FAILED`
4. Campaign retry budget remains (`retries_used < 2`) and total reservations remain (`total_reservations_used < 15`).
5. No attempt > 2 exists (`MAX_ACTIVE_CAMPAIGN_ATTEMPT == 2` at initial campaign policy).
6. Request's `model_type` and scientific signature (`experiment_signature`) match the recorded logical experiment.

## 2. Explicitly Non-Retryable Cases

- **Mock Judge `FAIL` or `INCONCLUSIVE`**: Candidate reached `AttemptState.COMPLETED`; evaluation verdicts are never infrastructure failures and never trigger retries (`RetryNotEligibleError`).
- **Invalid request / contract validation / identity mismatch / artifact / provenance errors**: Treated as deterministic failures and never retried automatically.
- **`AttemptState.RESERVED`, `AttemptState.RUNNING`, `AttemptState.RECONCILIATION_REQUIRED`**: Classified `RetryClassification.UNCERTAIN`; retries and new experiments remain blocked until reconciled.
- **`AttemptState.INTERRUPTED`**: Classified `RetryClassification.NOT_RETRYABLE` — conservative policy prevents guessing whether an interrupted run had side effects; operator must create a fresh `experiment_id` only if appropriate (without reusing an interrupted attempt slot).
- **Attempts > 2**: Rejected at both `reserve_execution()` and `PersistentAgentController` / production boundary (`attempt <= 2`).
