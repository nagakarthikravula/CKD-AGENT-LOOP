# Finding `M2-P10-002` — Transactional Selection Persistence Guarantees

## 1. Original Finding
- **Severity**: HIGH
- **Description**: In V1, `SelectionService.select_champion()` computed `SelectionDecisionRecord` in Python and then called `persist_selection_decision_idempotently()`, which did not re-verify campaign integrity block state, unresolved execution attempts, plan identity/digest, closed evidence set digest, or fresh candidate eligibility inside the same SQLite `BEGIN IMMEDIATE` write transaction.

## 2. Reproduction Evidence (Against V1 Baseline)
Using a barrier between `select_champion()` computation and `persist_selection_decision_idempotently()`:
- Worker A read valid closed evidence and calculated `CHAMPION_SELECTED`.
- Worker B called `record_integrity_incident()`, committing `campaigns.blocked_integrity = 1`.
- Worker A resumed into `persist_selection_decision_idempotently()` and committed `CHAMPION_SELECTED` into `selection_decisions` (`stale_selection_committed_anyway = true`) despite the campaign already being integrity-blocked.

## 3. Root Cause & Source Locations
- `agent/selection/repository.py` (`persist_selection_decision_idempotently`)
- `agent/selection/service.py` (`select_champion`)

## 4. Implemented Correction
1. Moved authoritative verification inside the single SQLite `BEGIN IMMEDIATE` transaction (`write_transaction`) in `SelectionRepository.persist_selection_decision_idempotently`:
   - Re-checks campaign existence, `optimization_closed == 1`, and `blocked_integrity == 0`.
   - Re-checks zero unresolved execution attempts (`RESERVED`, `RUNNING`, `RECONCILIATION_REQUIRED`).
   - Re-reads `expected_evaluation_plans` and verifies `plan_id` and `plan_digest` match.
   - Re-reads `selection_evidence_sets` and verifies `is_closed == 1`, `evidence_set_id`, `evidence_set_digest`, and `plan_digest`.
   - Invokes `in_tx_verify_fn(conn, plan, es)` inside the lock to re-read `synthetic_validation_feedback` and `frozen_champions` and recompute `SelectionDecisionRecord`.
2. Any newly discovered integrity conflict inside the transaction persists `blocked_integrity = 1` + `SELECTION_TX_RECHECK_INTEGRITY_BLOCK`, commits, and raises `IntegrityIncidentError`. Any stale divergence between pre-computed and in-transaction `selection_digest` aborts persistence fail-closed.
3. Reverse ordering (`select_champion` commits BEFORE a subsequent integrity incident) preserves the historical `selection_decisions` record untouched for diagnostics while subsequent `select_champion` / `freeze_champion` calls fail closed.

## 5. Tests Added
Implemented in `tests/agent/test_phase10_remediation_selection_freeze.py`:
- `test_p10_002_campaign_blocked_before_selection_and_after_calculation_in_race` (deterministic `threading.Event` Worker A/Worker B race)
- `test_p10_002_changed_plan_or_evidence_digest_before_persistence_rejected`
- `test_p10_002_reverse_ordering_preserves_valid_history_but_blocks_freeze`
- `test_p10_002_concurrent_identical_selection_idempotent` (`threading.Barrier(2)`)

## 6. Remaining Limitations
- Concurrency guarantees cover local single-host SQLite threads/processes using `BEGIN IMMEDIATE` + WAL locking semantics; distributed multi-node concurrency is out of scope for SQLite.

## 7. Final Disposition
**RESOLVED AND VERIFIED**
