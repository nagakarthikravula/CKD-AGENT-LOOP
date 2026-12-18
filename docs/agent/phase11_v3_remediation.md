# Phase 11 V3 Targeted Remediation & Compatibility Architecture

**Milestone**: Phase 11 V3 Targeted Remediation (`M2-P11V2-001`, `M2-P11V2-002`; linked `M2-P11-003`, `M3-A06-F01`)  
**Registry Schema Version**: `1.6.0` (retained without DDL bump; atomic `legacy_1_5_0_inventory` recorded in `schema_metadata`)  
**Execution Mode**: Strictly `MOCK` (`execution_mode = "mock"`, `synthetic = True`, `shared/schemas.py` V4 `1.0.0` unchanged)

---

## 1. M2-P11V2-001 — Authoritative Execution Claim Integrity & Lifecycle Binding

- **V2 Defect**: `_verify_authoritative_chain_in_tx`, `assess_approved_reference_usability`, and `verify_operational_approval_lineage` omitted `synthetic_final_execution_claims`, and `persist_public_projection_atomically` / `persist_terminal_decision_atomically` checked only shallow SQL columns on `synthetic_final_operations`. Post-approval claim deletion or corruption left `get_approved_reference` and `inspect_status` reporting `MOCK_FINAL_APPROVED` / `USABLE_MOCK_APPROVED`.
- **V3 Resolution**:
  - Added [`verify_authoritative_execution_claim_binding`](../../agent/final_approval/verification.py) validating claim existence, `claim_intent_digest`, `claim_digest`, `claim_state`, `operator_inactivity_confirmed`, `owner_token`, `fencing_token`, `invocation_count`, `execution_status`, and cross-record correspondence with `operation`, `authorization`, `private_result`, `public_result`, `decision`, and `approved_reference`.
  - Enforced lifecycle-aware state requirements per boundary:
    - `ACTIVE`: active worker private write (`allow_from_reserved=False`).
    - `COMPLETED` (`operator_inactivity_confirmed=False`): `COMPLETED` public projection, terminal decision, and operational `MockApprovedReference` approval/usability.
    - `FENCED_OUT` / `INTERRUPTED`: confirmed-inactive or interrupted reconciliation (`invocation_count == 1`), NEVER `MOCK_FINAL_APPROVED`.
    - `claim is None` (`invocation_count == 0`): valid solely for unstarted `RESERVED` unknown reconciliation (`INTERRUPTED_OR_UNKNOWN`), NEVER usable approval.
  - Hardened `FinalApprovalRepository._row_to_operation_and_claim_in_tx` and `_verify_and_extract_claim_row` to reject SQLite column vs `record_json` split-brain inside `BEGIN IMMEDIATE` across `persist_private_result_atomically`, `persist_public_projection_atomically`, `persist_terminal_decision_atomically`, and `assess_approved_reference_usability`.
  - Updated `FinalApprovalService.inspect_status` so claim/operation tampering post-approval degrades deterministically to `MOCK_FINAL_INTEGRITY_INVALIDATED` (`current_approval_usable = False`, `approval_id = None`) without leaking private metrics or crashing status read surfaces.

## 2. M2-P11V2-002 — Authentic Phase 11 V1 (`1.5.0`) Compatibility Boundary

- **V2 Defect**: V2 added mandatory `canonical_holdout_id` and `synthetic_dataset_lineage` fields to `MockFinalAuthorization`, `MockFinalEvaluationRequest`, `MockFinalEvaluationReservation`, and `MockApprovedReference` without a legacy deserialization boundary for pre-`1.6.0` SQLite JSON records. Authentic V1 (`1.5.0`) migrated campaigns crashed with `pydantic.ValidationError` during `inspect_status` / `assess_recovery` / `reconcile`.
- **V3 Resolution**:
  - Added [`agent/final_approval/legacy_v1.py`](../../agent/final_approval/legacy_v1.py) defining strict V1 compatibility models (`LegacyMockFinalAuthorization`, `LegacyMockFinalEvaluationRequest`, `LegacyMockFinalEvaluationReservation`, `LegacyMockFinalOperationRecord`, `LegacyMockApprovedReference`) that verify original V1 canonical SHA-256 digests verbatim without fabricating `canonical_holdout_id`, `synthetic_dataset_lineage`, or execution claims.
  - Updated `_migrate_to_v1_6_in_tx` (`agent/storage/sqlite_registry.py`, retaining `REGISTRY_SCHEMA_VERSION = "1.6.0"`) to snapshot pre-migration V1 record IDs and raw JSON SHA-256 hashes atomically into `schema_metadata['legacy_1_5_0_inventory']`.
  - `has_trusted_legacy_1_5_0_migration_evidence` authorizes legacy parsing strictly from trusted persisted migration evidence matching original JSON digests; fresh `1.6.0` records and post-migration malformed rows NEVER enter legacy mode and remain strictly validated.
  - Added `ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED`: migrated V1 `COMPLETED + PASS` approvals remain historically inspectable (`historical_terminal_outcome = MOCK_FINAL_APPROVED`, `historical_approval_id` preserved) while operational usability (`get_approved_reference`, `inspect_status.approval_id`, `export_permitted_terminal_evidence.approved_reference`, replay) fails closed (`current_approval_usable = False`). Legacy V1 `RUNNING` operations without durable claims inspect cleanly and fail closed on `reconcile` / `confirm_execution_inactivity` with `FinalExecutionOwnershipError`.
