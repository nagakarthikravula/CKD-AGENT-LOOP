# Finding `M2-P10-004` — Durable Conflicting Selection Handling

## 1. Original Finding
- **Severity**: MEDIUM
- **Description**: In V1 `persist_selection_decision_idempotently()`, encountering a conflicting `selection_digest` raised `IntegrityIncidentError` inside the transaction without updating `campaigns.blocked_integrity = 1` or committing an audit incident event, leaving the campaign unblocked on disk after an observed selection conflict.

## 2. Reproduction Evidence (Against V1 Baseline)
Against V1 `persist_selection_decision_idempotently()`, submitting a conflicting `selection_digest` for an already-selected campaign:
- Raised `IntegrityIncidentError` (`raised_IntegrityIncidentError = true`).
- Left `campaigns.blocked_integrity == False` (`campaign_blocked_integrity_persisted = false`) with zero conflict events in `events`.

## 3. Root Cause & Source Locations
- `agent/selection/repository.py` (`persist_selection_decision_idempotently`)

## 4. Implemented Correction
1. Inside the SQLite `BEGIN IMMEDIATE` transaction in `persist_selection_decision_idempotently`:
   - Preserves the existing `selection_decisions` row untouched (no overwrite, no duplicate decision).
   - Calls `_record_integrity_block_in_tx()` to set `campaigns.blocked_integrity = 1`, `orchestration_state = 'BLOCKED_INTEGRITY'`, `integrity_block_reason`, and append `SELECTION_CONFLICT_INTEGRITY_BLOCK` event.
   - Allows the `with self.backend.write_transaction()` context to **commit** cleanly BEFORE raising `IntegrityIncidentError` outside the transaction block.
2. Compatible outcome-state transition (`CHAMPION_SELECTED` <-> `CHAMPION_ALREADY_FROZEN` with identical `selection_digest`, `plan_digest`, `evidence_set_digest`, and `selected_experiment_id`) continues to replay idempotently without false-positive conflicts.
3. Any `PersistenceError` or `sqlite3.Error` during conflict persistence raises `PersistenceError("... explicit reconciliation required")` cleanly without claiming conflict resolution or permitting continuation.

## 5. Tests Added
- `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_004_conflicting_selection_commits_integrity_block_and_preserves_original_decision` (verifies original decision preserved, `blocked_integrity=True`, `SELECTION_CONFLICT_INTEGRITY_BLOCK` event, restart persistence across new registry/service instances, freeze rejection, and zero additional Trainer reservations)
- `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_004_persistence_uncertainty_fails_closed_without_clearing_or_continuing`

## 6. Remaining Limitations
- Manual operator inspection/reconciliation is required whenever `PersistenceError` occurs during conflict recording, by fail-closed design.

## 7. Final Disposition
**RESOLVED AND VERIFIED**
