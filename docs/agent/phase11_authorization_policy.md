# Phase 11 Independent Authorization Policy

## Role Boundary

- Only `MockIndependentOperator` (`agent/mocks/final_operator.py`) exposes `issue_authorization` and `revoke_authorization`.
- `FinalApprovalService` (`agent/final_approval/service.py`) exposes neither method and provides `reject_self_authorization()` failing closed with `FinalAuthorizationError`.

## Twelve Mandatory Preconditions (`verify_authorization_preconditions_in_tx`)

1. Campaign exists in `campaigns`.
2. `campaigns.optimization_closed == True`.
3. Zero unresolved Trainer attempts (`RESERVED`, `RUNNING`, `RECONCILIATION_REQUIRED`).
4. `campaigns.blocked_integrity == False`.
5. Verified `DevelopmentHandoverPackage` (when supplied) or verified handover readiness matching `freeze.handover_digest`.
6. Persisted `ExpectedEvaluationPlan` exists.
7. Persisted `SyntheticEvidenceSetRecord` is closed (`is_closed == True`) matching `plan.plan_digest`.
8. Persisted `SelectionDecisionRecord` has eligible champion (`CHAMPION_SELECTED` / `CHAMPION_ALREADY_FROZEN`).
9. Immutable `FrozenChampionRecord` exists (`dummy_prior` rejected; `selected_experiment_id != baseline_experiment_id`).
10. Complete `verify_freeze_integrity(freeze, campaign_registry=...)` passes.
11. `config.project.execution_mode == ExecutionMode.MOCK`.
12. `synthetic_holdout_allowances` has no existing `RESERVED`, `CONSUMED`, or `UNCERTAIN_LOCKED` entry for `synthetic_holdout_id`.

## Lifecycle (`FinalAuthorizationState`)

- `ISSUED` -> `RESERVED` (atomic reservation) -> `CONSUMED` (atomic claim to `RUNNING`)
- `ISSUED` -> `REVOKED` (only strictly prior to reservation; historical row preserved in `synthetic_final_authorizations` and never deleted; one active non-revoked authorization enforced per campaign via `idx_unique_active_final_auth_campaign`)
- Identical replay returns `(prior, False)` after verifying digests; conflicting replay records a durable integrity block and raises `FinalAuthorizationError`.
