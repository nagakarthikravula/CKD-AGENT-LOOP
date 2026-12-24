# Phase 8 Operational Feedback Processing Architecture

Module package: `agent/feedback/` (`models.py`, `classifier.py`, `policy.py`, `processor.py`, `__init__.py`).

## Design Principles

1. **Zero Trainer/Judge Coupling**: `FeedbackProcessor` accepts `CampaignRegistry`, `OptunaTrialRegistry`, and `BudgetPolicy` only. It never holds a `TrainerPort` or `MockJudgePort` and cannot execute training or validation.
2. **Typed Controlled Vocabulary (`FEEDBACK_POLICY_VERSION = "phase8-feedback-policy-1.0"`)**:
   - **12 Categories (`FeedbackCategory`)**: `TERMINAL_VALID_DEVELOPMENT_RESULT`, `RETRYABLE_TRANSIENT_FAILURE`, `NON_RETRYABLE_TRAINING_FAILURE`, `CONFIGURATION_OR_CONTRACT_FAILURE`, `TRACKING_UNCERTAINTY`, `UNRESOLVED_EXECUTION_UNCERTAINTY`, `PENDING_OPTUNA_TELL_SYNC`, `BUDGET_OR_POLICY_EXHAUSTION`, `TIMING_OR_CLOCK_INCIDENT`, `INTEGRITY_INCIDENT`, `OPERATOR_PAUSE_OR_STOP`, `UNAUTHORIZED_EVALUATION_FEEDBACK`.
   - **9 Deterministic Actions (`OrchestrationAction`)**: `CONTINUE_OPTIMIZATION`, `SCHEDULE_AUTHORIZED_RETRY`, `SYNC_PENDING_OPTUNA_TELL`, `HALT_FOR_RECONCILIATION`, `PAUSE_CAMPAIGN`, `CLOSE_OPTIMIZATION_BUDGET`, `CLOSE_OPTIMIZATION_FAILURE_POLICY`, `BLOCK_INTEGRITY_FAILURE`, `NO_ACTION_ALREADY_PROCESSED`.
3. **10-Level Conservative Precedence Matrix (`evaluate_feedback_policy`)**:
   1. Unauthorized empirical/Judge/restricted feedback (`BLOCK_INTEGRITY_FAILURE`)
   2. Integrity violations, tampered contracts, backwards clock, prior integrity block (`BLOCK_INTEGRITY_FAILURE`)
   3. Tracking uncertainty or unresolved execution attempts (`HALT_FOR_RECONCILIATION`)
   4. Pending Optuna tell synchronization (`SYNC_PENDING_OPTUNA_TELL`)
   5. Permanent closure, operator stop, deadline expiration, consecutive failure limit, terminal baseline failure (`CLOSE_OPTIMIZATION_FAILURE_POLICY` / `CLOSE_OPTIMIZATION_BUDGET`)
   6. Operator pause or active paused state (`PAUSE_CAMPAIGN`)
   7. Approved synthetic transient training failure on attempt 1 with remaining retry & total budget (`SCHEDULE_AUTHORIZED_RETRY`, else non-retryable or budget closure)
   8. Budget or duplicate proposal exhaustion (`CLOSE_OPTIMIZATION_BUDGET` or `CONTINUE_OPTIMIZATION` for counted non-terminal duplicate)
   9. Non-retryable training/config failure within budget (`CONTINUE_OPTIMIZATION`)
   10. Valid terminal development result (`CONTINUE_OPTIMIZATION` if optimized budget remains else `CLOSE_OPTIMIZATION_BUDGET`)
4. **Idempotent Persistence & Conflict Detection**:
   - Persists every decision atomically into `feedback_decisions` keyed by `UNIQUE(campaign_id, evidence_key)` alongside `FEEDBACK_PROCESSED` in `events`.
   - Identical `(campaign_id, evidence_key, evidence_digest)` replay returns `NO_ACTION_ALREADY_PROCESSED` (`replayed=True`).
   - Conflicting `evidence_digest` under an existing `(campaign_id, evidence_key)` fails closed, persists `blocked_integrity = 1`, records `FEEDBACK_CONFLICT_INTEGRITY_BLOCK`, and returns `BLOCK_INTEGRITY_FAILURE`.
