# Phase 11 Crash & Interruption Recovery Policy

Implemented in `agent/final_approval/recovery.py` and `agent/final_approval/repository.py`.

## Conservative Rules

1. **Before Reservation Commit (Boundaries 1–3)**: Authorization remains `ISSUED` (or absent before auth commit); allowance is unconsumed; safe to authorize/reserve normally.
2. **After Reservation or `RUNNING` Commit Without Private Evidence (Boundaries 4–7)**:
   - Allowance is NEVER automatically refunded (`RESERVED` / `CONSUMED` -> `UNCERTAIN_LOCKED`).
   - Protected evaluator is NEVER automatically re-invoked.
   - `assess_final_approval_recovery` reports `requires_explicit_reconciliation = True`.
   - `reconcile_final_approval_operation` persists an `INTERRUPTED_OR_UNKNOWN` private record (zero metrics, `verdict = None`), projects `MOCK_FINAL_UNKNOWN`, locks allowance `UNCERTAIN_LOCKED`, and writes `MockFinalApprovalDecision(terminal_state=MOCK_FINAL_UNKNOWN)`.
3. **After Private Persistence Without Public Projection (Boundary 8)**:
   - `reconcile_final_approval_operation` verifies stored private evidence and projects `MockPublicFinalEvaluationResult`, creates `MockApprovedReference` (only if `PASS`), and records terminal decision **without invoking the evaluator again**.
4. **After Public Projection Without Terminal Decision (Boundary 9)**:
   - `reconcile_final_approval_operation` verifies stored private & public records and commits terminal `MockFinalApprovalDecision` + `MockApprovedReference` (only if `PASS`) without re-evaluation.
5. **No New Authority During Recovery**: Recovery never grants new authorizations or resets consumed allowances.
