# Phase 11 Architecture — Independent Final Approval Foundation

**Execution Mode**: Strictly `MOCK` (`execution_mode = "mock"`, `synthetic = True`).  
**Provisional Status**: Agent-owned synthetic architecture under `agent/final_approval/`, `agent/mocks/`, and `scripts/run_mock_final_approval.py`. Authoritative Member 3 production Judge contracts and `shared/schemas.py` (`V4`, schema `1.0.0`) remain untouched.

## Separation of Responsibilities (Section 6)

1. **Frozen Champion Verification** (`agent/selection/verification.py::verify_freeze_integrity`, `FinalApprovalService.verify_frozen_campaign`): Independently verifies canonical `freeze_intent_digest`, `freeze_digest`, permanent optimization closure, and Phase 10 lineage prior to authorization.
2. **Synthetic Independent Operator** (`agent/mocks/final_operator.py::MockIndependentOperator` implementing `SyntheticFinalOperatorPort`): Separate operator role owning `register_synthetic_holdout`, `register_holdout_alias`, `issue_authorization`, `revoke_authorization`, and `confirm_execution_inactivity`. Never exposed on Agent-facing `FinalApprovalService`.
3. **Authorization Policy & Trusted Holdout Resolution** (`agent/final_approval/holdout_registry.py`, `agent/final_approval/authorization.py::verify_authorization_preconditions_in_tx`): Enforces all preconditions inside SQLite `BEGIN IMMEDIATE`, resolving caller labels strictly against operator-registered holdouts (`synthetic_holdout_registry` / `synthetic_holdout_aliases`) or the built-in default catalog.
4. **One-Time Protected Holdout Allowance & Atomic Reservation** (`agent/final_approval/reservation.py`, `FinalApprovalRepository.reserve_evaluation_atomically`): Derives `allowance_key` from canonical holdout identity & synthetic dataset lineage independently of `campaign_id`, `split_manifest_id`, protocol naming, or policy naming.
5. **Isolated Synthetic Final Evaluator & Durable Ownership Fencing** (`agent/mocks/final_evaluator.py::MockFinalEvaluator`, `FinalApprovalRepository.claim_evaluation_running_atomically`): Binds monotonic `fencing_token`, unique `owner_token`, and lease timestamps in `synthetic_final_execution_claims` before invoking `evaluate_reserved`; requires active ownership on authoritative result commit and explicit operator inactivity confirmation before reconciliation.
6. **Private Storage, Quarantine & Public Projection** (`agent/final_approval/projection.py`, `FinalApprovalRepository`): Separates `MockPrivateFinalEvaluationRecord` (`synthetic_final_private_results`) and non-operational incident quarantine (`synthetic_final_quarantined_evidence`) from Agent-safe `MockPublicFinalEvaluationResult` and verified `MockApprovedReference`.
7. **Agent Terminal Lifecycle, Operational Usability & Recovery** (`agent/final_approval/lifecycle.py`, `agent/final_approval/recovery.py`, `agent/final_approval/service.py::FinalApprovalService`): Enforces monotonic state transitions (`FROZEN_AWAITING_AUTHORIZATION` .. `MOCK_FINAL_INTEGRITY_INVALIDATED`), separates historical evidence from `MockApprovalUsabilityAssessment`, and enforces conservative recovery without automatic retry, refund, or optimization reopening.

## Exact Source & CLI Inventory

- `agent/final_approval/models.py`
- `agent/final_approval/interfaces.py`
- `agent/final_approval/holdout_registry.py`
- `agent/final_approval/authorization.py`
- `agent/final_approval/reservation.py`
- `agent/final_approval/verification.py`
- `agent/final_approval/projection.py`
- `agent/final_approval/lifecycle.py`
- `agent/final_approval/repository.py`
- `agent/final_approval/recovery.py`
- `agent/final_approval/service.py`
- `agent/mocks/final_operator.py`
- `agent/mocks/final_evaluator.py`
- `scripts/run_mock_final_approval.py`
