# Phase 8 Concurrent Feedback Conflict Integrity (`M2-P9-003`)

Implemented in `agent/feedback/processor.py` (`FeedbackProcessor.process`, `_build_conflict_decision`, `_record_conflict_block_in_tx`).

## Equivalent Handling Across Initial and Concurrent Conflict Paths

1. **Initial Read Lookup Conflict**:
   - Triggered when `feedback_decisions` already contains `(campaign_id, evidence_key)` with a differing `evidence_digest` before entering `write_transaction()`.
   - Opens `BEGIN IMMEDIATE` write transaction, sets `campaigns.blocked_integrity = 1`, sets `orchestration_state = 'BLOCKED_INTEGRITY'`, logs `FEEDBACK_CONFLICT_INTEGRITY_BLOCK` (`detection_path="initial_lookup"`) in `events`, preserves the original `feedback_decisions` row and budgets untouched, commits, and returns `FeedbackDecision(feedback_category=INTEGRITY_INCIDENT, action=BLOCK_INTEGRITY_FAILURE, reason_code="CONFLICTING_EVIDENCE_DIGEST_FOR_KEY")`.
2. **Concurrent Transactional Recheck Conflict**:
   - Triggered when two concurrent callers submit different payloads for the same `(campaign_id, evidence_key)`, both pass initial read lookup, Caller A commits first, and Caller B observes `row_again["evidence_digest"] != digest` inside `write_transaction()`.
   - Previously raised `PersistenceError`, rolling back SQLite without persisting `blocked_integrity=1`.
   - Now invokes `_record_conflict_block_in_tx(..., detection_path="transactional_recheck")` inside `write_transaction()`, commits cleanly **before** returning the identical `BLOCK_INTEGRITY_FAILURE` `FeedbackDecision`, and preserves Caller A's accepted decision & budgets untouched.
3. **Database Persistence Failure Safety**:
   - If SQLite fails while writing the conflict integrity block, `FeedbackProcessor.process` raises `PersistenceError` explicitly without falsely claiming durable integrity protection succeeded.
