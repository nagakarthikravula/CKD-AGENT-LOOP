# Phase 11 Terminal Lifecycle State Machine

Implemented in `agent/final_approval/lifecycle.py`.

## States (`FinalApprovalLifecycleState`)

- `FROZEN_AWAITING_AUTHORIZATION`
- `MOCK_AUTHORIZED`
- `MOCK_FINAL_RESERVED`
- `MOCK_FINAL_RUNNING`
- `MOCK_FINAL_APPROVED` *(terminal)*
- `MOCK_FINAL_REJECTED` *(terminal)*
- `MOCK_FINAL_INCONCLUSIVE` *(terminal)*
- `MOCK_FINAL_FAILED` *(terminal)*
- `MOCK_FINAL_UNKNOWN` *(terminal)*

## Allowed Transitions (`ALLOWED_FINAL_APPROVAL_TRANSITIONS`)

- `FROZEN_AWAITING_AUTHORIZATION` -> `FROZEN_AWAITING_AUTHORIZATION`, `MOCK_AUTHORIZED`
- `MOCK_AUTHORIZED` -> `MOCK_AUTHORIZED`, `FROZEN_AWAITING_AUTHORIZATION` *(unused pre-reservation revocation only)*, `MOCK_FINAL_RESERVED`
- `MOCK_FINAL_RESERVED` -> `MOCK_FINAL_RESERVED`, `MOCK_FINAL_RUNNING`, `MOCK_FINAL_UNKNOWN` *(explicit conservative reconciliation)*
- `MOCK_FINAL_RUNNING` -> `MOCK_FINAL_RUNNING`, `MOCK_FINAL_APPROVED`, `MOCK_FINAL_REJECTED`, `MOCK_FINAL_INCONCLUSIVE`, `MOCK_FINAL_FAILED`, `MOCK_FINAL_UNKNOWN`
- All `MOCK_FINAL_*` terminal states allow self-replay ONLY and reject any reopening of optimization (`optimization_closed` remains `True`), freeze replacement (`ChampionFreezeConflictError`), or repeated evaluator execution.
- Campaigns without an eligible champion (`NO_ELIGIBLE_CHAMPION`, `dummy_prior` baseline only) have no `FrozenChampionRecord` and are rejected from Phase 11 authorization and evaluation.
