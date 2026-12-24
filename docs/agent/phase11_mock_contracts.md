# Phase 11 Synthetic Contracts and Canonical Digests

All Phase 11 contracts reside strictly in `agent/final_approval/models.py` with `extra="forbid"`, `allow_inf_nan=False`, `frozen=True`, and mandatory synthetic non-approval invariants:

- `synthetic = True`
- `execution_mode = "mock"`
- `production_approved = False`
- `clinical_approved = False`
- `final_evaluation_authorized = False`
- `final_evaluation_performed = False`
- Separate mock fields: `synthetic_final_authorized` and `synthetic_final_execution_completed`

## Contract Inventory

| Model | Schema Version | Canonical Digest Function | Purpose |
|---|---:|---|---|
| `MockFinalAuthorization` | `1.0.0` | `compute_authorization_intent_digest`, `compute_authorization_digest` | Operator-issued authorization bound to freeze, baseline, lineage & allowance |
| `MockHoldoutAllowanceRecord` | `—` | `compute_holdout_allowance_key`, `compute_allowance_namespace_digest` | Global protected holdout allowance ledger view |
| `MockFinalEvaluationRequest` | `1.0.0` | `compute_final_request_digest` | Narrow authorized request with zero filesystem/resource overrides |
| `MockFinalEvaluationReservation` | `1.0.0` | `compute_final_reservation_digest` | Atomic one-time allowance reservation bound to `request_digest` |
| `MockPrivateFinalEvaluationRecord` | `1.0.0` | `compute_private_result_digest` | Isolated private evidence with synthetic diagnostic metrics |
| `MockPublicFinalEvaluationResult` | `1.0.0` | `compute_public_result_digest` | Minimal Agent-safe public projection without private metrics |
| `MockApprovedReference` | `1.0.0` | `compute_approved_reference_digest` | Immutable mock-approved reference (created ONLY on `COMPLETED + PASS`) |
| `MockFinalApprovalDecision` | `1.0.0` | `compute_final_decision_digest` | Agent durable terminal decision & reconciliation status |
| `MockFinalOperationRecord` | `—` | Uses stored `request` + `reservation` | Operation tracking (`RESERVED`, `RUNNING`, `COMPLETED`, `FAILED`, `INTERRUPTED_OR_UNKNOWN`) |
| `MockFinalRecoveryReport` | `—` | `—` | Conservative interruption assessment and reconciliation output |
| `MockFinalStatusSummary` | `—` | `—` | Read-only Agent status excluding all private evidence |

`MockFinalAuthorization.authorization_digest` excludes mutable lifecycle transition fields (`authorization_state`, `revoked_at_utc`, `revocation_reason`) while `FinalApprovalRepository` cross-checks column `authorization_state` against `record_json` on every read/write.
