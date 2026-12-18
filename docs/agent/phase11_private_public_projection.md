# Phase 11 Private/Public Result Separation and Projection

## Private Evidence (`MockPrivateFinalEvaluationRecord`)

Persisted exclusively in `synthetic_final_private_results`:
- Stores synthetic diagnostic metrics (`synthetic_diagnostic_metrics`), controlled `error_code` / `error_summary`, and `private_result_digest`.
- Separated from `MockPublicFinalEvaluationResult`, `MockFinalStatusSummary`, `MockFinalApprovalDecision`, and `export_permitted_terminal_evidence`.
- Never fabricates verdicts (`verdict is None` enforced whenever `execution_status` is `FAILED` or `INTERRUPTED_OR_UNKNOWN`) or diagnostic metrics (`synthetic_diagnostic_metrics == {}` for non-`COMPLETED` runs).

## Public Projection (`MockPublicFinalEvaluationResult`)

Projected deterministically inside `persist_public_projection_atomically` only after verifying persisted private evidence (`verify_private_result_integrity`):
- Excludes all `synthetic_diagnostic_metrics`, raw exceptions, host paths, dataset locations, and authorization secrets.
- Enforces strict correspondence (`_check_outcome_mapping` + `verify_public_result_integrity`):

| Execution Status | Verdict | Public `terminal_outcome` | `synthetic_final_execution_completed` | `MockApprovedReference` Created? |
|---|---|---|---:|---:|
| `COMPLETED` | `PASS` | `MOCK_FINAL_APPROVED` | `True` | Yes |
| `COMPLETED` | `FAIL` | `MOCK_FINAL_REJECTED` | `True` | No |
| `COMPLETED` | `INCONCLUSIVE` | `MOCK_FINAL_INCONCLUSIVE` | `True` | No |
| `FAILED` | `None` | `MOCK_FINAL_FAILED` | `False` | No |
| `INTERRUPTED_OR_UNKNOWN` | `None` | `MOCK_FINAL_UNKNOWN` | `False` | No |

All public records preserve `synthetic = True`, `execution_mode = "mock"`, `production_approved = False`, `clinical_approved = False`, `final_evaluation_authorized = False`, and `final_evaluation_performed = False`.
