# Phase 11 V2 Targeted Remediation & Security Architecture

**Milestone**: Phase 11 V2 Remediation (`M2-P11-001`, `M2-P11-002`, `M2-P11-003`)  
**Registry Schema Version**: `1.6.0` (atomic migration from `1.0.0`..`1.5.0`)  
**Execution Mode**: Strictly `MOCK` (`execution_mode = "mock"`, `synthetic = True`, `shared/schemas.py` V4 `1.0.0` unchanged)

---

## 1. M2-P11-001 — Trusted Synthetic Holdout Identity & Canonical Allowance Binding

- **V1 Defect**: Caller-supplied `synthetic_holdout_id` strings were accepted without trusted registration, allowing unregistered alias strings (e.g. `unregistered-holdout-alias-v2`) to allocate a fresh one-time allowance on identical `dataset_fingerprint` and `split_manifest_id`.
- **V2 Resolution**:
  - Added [`agent/final_approval/holdout_registry.py`](../../agent/final_approval/holdout_registry.py) (`SyntheticHoldoutSpec`, `resolve_trusted_holdout_in_tx`, `register_synthetic_holdout_in_tx`, `register_holdout_alias_in_tx`).
  - `MockIndependentOperator.issue_authorization`, `verify_authorization_preconditions_in_tx`, and `FinalApprovalRepository.reserve_evaluation_atomically` resolve requested holdout labels inside SQLite `BEGIN IMMEDIATE` against operator-registered rows (`synthetic_holdout_registry`, `synthetic_holdout_aliases`) or the built-in immutable catalog (`SYNTHETIC_HOLDOUT_ID_DEFAULT` bound to `SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT` and `SYNTHETIC_DATASET_SHA256`).
  - Unregistered labels, caller aliases, case variations, dataset mismatches, and conflicting lineage registrations fail closed (`FinalHoldoutRegistryError`, subclass of `FinalAuthorizationError`).
  - `compute_holdout_allowance_key(canonical_holdout_id, synthetic_dataset_lineage=...)` binds the one-time allowance to the trusted canonical holdout & dataset lineage; registered aliases share the exact canonical `allowance_key`, and changing `campaign_id`, `split_manifest_id`, `freeze_id`, protocol, or policy cannot reset the allowance.
  - Ordinary Agent service `FinalApprovalService` exposes zero holdout-registration or allowance-reset methods.
  - Historical `1.5.0 -> 1.6.0` migration preserves existing `synthetic_holdout_allowances` rows untouched, sets `historical_unverified = 1`, fabricates zero lineage/registry entries, and fails closed on ambiguous unverified historical allowances.

## 2. M2-P11-002 — Durable Execution Ownership, Conservative Activity Verification & Fencing

- **V1 Defect**: `reconcile_final_approval_operation` could transition an active `RUNNING` operation into `INTERRUPTED_OR_UNKNOWN` without verifying worker inactivity or fencing.
- **V2 Resolution**:
  - Added durable `MockFinalExecutionClaim` persisted atomically in `synthetic_final_execution_claims` (with mirrored operational columns `active_owner_token`, `fencing_token`, `claim_state`, `heartbeat_at_utc`, `lease_expires_at_utc` on `synthetic_final_operations`) by `FinalApprovalRepository.claim_evaluation_running_atomically`.
  - Active workers renew leases only with matching `(owner_token, fencing_token)` via `heartbeat_execution_claim_atomically` under monotonic UTC checks (`_check_and_advance_clock_in_tx`, failing closed with `ClockAnomalyError` on backwards clock skew).
  - `reconcile_final_approval_operation` denies reconciliation of any `RUNNING` operation unless `MockIndependentOperator.confirm_execution_inactivity` has explicitly recorded operator inactivity confirmation (`operator_inactivity_confirmed = 1`, incrementing `fencing_token` and setting `claim_state = 'FENCED_OUT'`). Lease expiration alone does NOT prove worker stop and never authorizes re-evaluation.
  - `persist_private_result_atomically` verifies authoritative persisted claim state, `owner_token`, and `fencing_token` inside `BEGIN IMMEDIATE` BEFORE any persistence or replay, rejecting fabricated, unclaimed, or stale/fenced workers (`FinalExecutionOwnershipError`).
  - Missing historical claim evidence (`1.5.0` `RUNNING` row without claim) fails closed without fabricating ownership.

## 3. M2-P11-003 — Transactional Integrity & Historical vs. Operational Approval Usability

- **V1 Defect**: `persist_private_result_atomically` and `persist_public_projection_atomically` omitted `blocked_integrity` rechecks, and post-approval integrity blocks left `get_approved_reference`, `inspect_status`, and `export_permitted_terminal_evidence` presenting the historical `MockApprovedReference` as `MOCK_FINAL_APPROVED` and operationally usable.
- **V2 Resolution**:
  - Added `_verify_authoritative_chain_in_tx` executing 10 transactional integrity checks (campaign existence/ID, `blocked_integrity == 0`, permanent optimization closure & `closure_records`, `FrozenChampionRecord` integrity, `ExpectedEvaluationPlan` match, `SelectionDecisionRecord` match, `MockFinalAuthorization` + allowance match, claim ownership, canonical digests, no contradictory decision) inside `persist_private_result_atomically`, `persist_public_projection_atomically`, and `persist_terminal_decision_atomically`.
  - If `blocked_integrity == 1` when `persist_private_result_atomically` is called by an active worker, diagnostic evidence is stored privately and non-operationally in `synthetic_final_quarantined_evidence`, allowance is locked `UNCERTAIN_LOCKED`, and `IntegrityIncidentError` is raised without creating `synthetic_final_private_results`, `synthetic_final_public_results`, or `mock_approved_references`.
  - Added `ApprovalUsabilityStatus` and `MockApprovalUsabilityAssessment`, plus `FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED`.
  - `FinalApprovalService.get_approved_reference` runs `verify_operational_approval_lineage` against current campaign integrity, freeze, plan, selection, authorization, private/public binding, and decision; any integrity block or tampering records an integrity incident (without exposing private diagnostics) and denies operational approval (`IntegrityIncidentError`), while preserving historical DB evidence untouched.
  - `FinalApprovalService.inspect_status` and `export_permitted_terminal_evidence` separate `historical_terminal_outcome` / `historical_approval_id` from `current_approval_usable` / `approval_id = None` and forbid combining `blocked_integrity = True` with `MOCK_FINAL_APPROVED` or a usable `approved_reference`.

## 4. Registry Schema `1.6.0` Summary

- Added tables: `synthetic_holdout_registry`, `synthetic_holdout_aliases`, `synthetic_final_execution_claims`, `synthetic_final_quarantined_evidence`.
- Altered `synthetic_holdout_allowances`: added `canonical_holdout_id`, `synthetic_dataset_lineage`, `historical_unverified` (`1` for preserved legacy `1.5.0` rows without fabricated lineage).
- Altered `synthetic_final_operations`: added `active_owner_token`, `fencing_token`, `claim_state`, `heartbeat_at_utc`, `lease_expires_at_utc` (`NULL` / `0` for legacy `1.5.0` rows without fabricated ownership).

## 5. Verification Node Mapping (`tests/agent/`)

- `test_phase11_remediation_m2p11_001.py` — 16 M2-P11-001 invariants.
- `test_phase11_remediation_m2p11_002.py` — 17 M2-P11-002 ownership, fencing, lease & clock-anomaly invariants.
- `test_phase11_remediation_m2p11_003.py` — 20 M2-P11-003 transactional integrity & usability invariants.
- `test_phase11_remediation_adversarial.py` — 1-to-1 corrected adversarial tests mapped to V1 `P11-C01..P11-C06` plus `1.6.0` migration rollback & future-version checks.
