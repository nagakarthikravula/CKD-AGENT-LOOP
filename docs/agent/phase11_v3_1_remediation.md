# Phase 11 V3.1 Focused Remediation Notes (`M2-A13`)

**Milestone**: Phase 11 V3.1 Focused Remediation (`M2-P11V3-001`, `M2-P11V3-002`, `M2-P11V3-003`)  
**Registry Schema Version**: `1.6.0` (retained without DDL or version bump)  
**Shared Contract Version**: Schema `1.0.0` / Provisional V4 (`shared/*` byte-identical)  
**Execution Mode**: Strictly `MOCK` (`execution_mode = "mock"`, `synthetic = True`)  

## 1. `M2-P11V3-001` — Previously V2-Migrated Historical Databases

- **Root Cause**: Phase 11 V2 migrated `1.5.0` databases to `1.6.0` with `migrated_from_version="1.5.0"`, `migration_mode="explicit_1.5.0_to_1.6.0_preserve_rows"`, and `synthetic_holdout_allowances.historical_unverified=1`, prior to the introduction of `legacy_1_5_0_inventory` in V3. When V3 opened those DBs, `has_trusted_legacy_1_5_0_migration_evidence` returned `False`, causing unhandled `ValidationError` across `inspect_status`, `assess_recovery`, `reconcile`, and `export_permitted_terminal_evidence`, and misclassifying unmodified V1-origin `PASS` rows as `INVALIDATED_TAMPERED_LINEAGE` while setting `campaigns.blocked_integrity=1`.
- **Correction**: Added `classify_legacy_v1_record_origin` (`agent/final_approval/legacy_v1.py`) distinguishing:
  - Category A: Current `1.6.0` records (strict validation, no fallback).
  - Category B: Direct V1 -> V3/V3.1 records verified against migration-time `legacy_1_5_0_inventory` (`LEGACY_V1_1_5_0_UNVERIFIED`).
  - Category C: Prior V2-migrated records lacking `legacy_1_5_0_inventory` key **entirely** (a present malformed/empty key still fails closed!), matching V1 JSON shape without `canonical_holdout_id`/`synthetic_dataset_lineage`, matching `historical_unverified=1` allowance constraints (or unreserved `ISSUED`/`REVOKED` with zero ops), and passing full V1 SHA-256 digest validation (`LEGACY_V1_1_5_0_V2_MIGRATED_NO_INVENTORY`).
  - Category D: Contradictory/corrupted digests or columns (still raise `FinalProjectionError` -> `INVALIDATED_TAMPERED_LINEAGE` + integrity block).
- **No Fabrication**: Does **not** write a retroactive `legacy_1_5_0_inventory`, rewrite historical JSON/digests, fabricate holdout lineage/claims, or promote historical `PASS` to usable approval (`HISTORICAL_UNVERIFIED_DENIED`, `blocked_integrity` unchanged).

## 2. `M2-P11V3-002` — Non-Approval Terminal Cached Replay Integrity

- **Root Cause**: `FinalApprovalService.execute_reserved_evaluation` (`agent/final_approval/service.py`) checked `get_approved_reference(cid)` during cached replay, which returned `None` without validating execution claim binding for non-approval terminal states (`FAIL`, `INCONCLUSIVE`).
- **Correction**: Added lifecycle-aware replay verification reusing `verify_authoritative_execution_claim_binding`:
  - `COMPLETED` (`PASS`, `FAIL`, `INCONCLUSIVE`): requires authoritative `COMPLETED` execution claim, exact owner/fencing/invocation/digest bindings, and public/decision/private correspondence.
  - `FAILED` (controlled execution failure) & `INTERRUPTED_OR_UNKNOWN`: verifies exact lifecycle-appropriate claim states without forcing claims where legitimately absent (`invocation_count=0`).
  - Historical `LegacyMockFinalOperationRecord`: never fabricates claims; `PASS` still fails closed via `get_approved_reference`.

## 3. `M2-P11V3-003` — Historical Recovery Advisory Consistency

- **Root Cause**: `assess_final_approval_recovery` (`agent/final_approval/recovery.py`) computed `safe_to_reserve_new_evaluation=True` for legacy V1 `ISSUED` authorizations lacking 1.6.0 holdout lineage even though actual reservation fails closed with `FinalHoldoutRegistryError`.
- **Correction**: Extracted non-authoritative advisory predicate `is_authorization_eligible_for_new_reservation` requiring non-legacy `1.6.0` `ISSUED` authorization with registered matching `(canonical_holdout_id, synthetic_dataset_lineage)`. Transactional checks in `reserve_evaluation_atomically` remain authoritative and unchanged.
