# Phase 11 Security, Rollback & Boundary Limitations

## Mock Architectural Simulation Boundaries (Sections 10 & 18)

1. **No Authenticated Production Authority**: Local Python module separation (`MockIndependentOperator` vs `FinalApprovalService`), `operator_id` strings, `authorization_id` identifiers, and boolean flags simulate architectural role separation only. They do NOT establish cryptographic authentication or identity verification.
2. **Co-Located Local SQLite Storage**: Private (`synthetic_final_private_results`) and public (`synthetic_final_public_results`) tables reside in the same local SQLite database file; a process with filesystem/SQLite write access could inspect or mutate tables outside Agent APIs.
3. **Database Rollback / Restoration Risk**: Local SQLite provides atomic single-host locking (`BEGIN IMMEDIATE`), uniqueness constraints, and restart persistence against normal crashes, **but cannot prevent rollback via restoration of an older SQLite backup file**, manual DB tampering, or multiple independent ledger instances.
4. **Canonical Integrity Digests**: SHA-256 digests (`authorization_digest`, `request_digest`, `reservation_digest`, `claim_digest`, `registration_digest`, `private_result_digest`, `public_result_digest`, `approval_digest`, `decision_digest`) detect accidental corruption or unauthenticated post-hoc row edits, NOT cryptographic authenticity of an external operator or Judge.
5. **Mock-Only Operational & Execution Guarantees (`P11-V2-C01`, Probe B)**:
   - Allowance uniqueness is enforced strictly per registered `(canonical_holdout_id, synthetic_dataset_lineage)` rather than physically distinct external storage.
   - Physical-resource uniqueness is NOT independently verified, and `MockFinalEvaluator` does not model independently identifiable external protected resources (`P11-V2-C01`); an independent mock operator registering two distinct canonical IDs and lineage hashes against the same `dataset_fingerprint` is a documented mock trust limitation, whereas ordinary `FinalApprovalService` interfaces cannot register or reset protected holdouts.
   - `confirm_execution_inactivity(..., verified_worker_inactive=True)` is trusted operator attestation rather than independent OS process/PID liveness verification (`Probe B`); once fenced, stale worker writes fail closed, and lease expiry alone never authorizes re-evaluation or allowance refund.
   - Execution claim binding (`synthetic_final_execution_claims`) and migrated V1 (`1.5.0`) compatibility (`legacy_1_5_0_inventory`) enforce structural single-host SQLite invariants inside mock execution without external cryptographic keys.
6. **Portability Tracking (`M3-V4-006`)**: `tests/agent/test_optimization_recovery.py` retains historical hardcoded subprocess paths to `C:\Projects\CKD-AGENT-LOOP`, reserved separately for `M2_Recovery_Portability_Correction_V1.zip`.
7. **Production Requirements Deferred to Member 3**: Authenticated operator/Judge identity, OS/network enclave isolation, restricted holdout storage protection, production validation acceptance thresholds, and tamper-evident remote authorization ledgers remain out of scope for Member 2's mock Phase 11 foundation.

## Preserved Unresolved Cross-Team & Phase 10 Items (Sections 42–43)

- Preserved unchanged: `M3-V4-001`, `M3-V4-002`, `M3-V4-003`, `M3-V4-005`, `M3-V4-006`, `M3-V3-011`, `M3-V3-018`, `M2-V4-AUTH-001`, `M2-V4-AUTH-002`, `AUDIT-006` (`M3-V4-004` remains resolved as an environment issue).
- Preserved non-blocking Phase 10 observations:
  1. Direct repository feedback ingestion (`SelectionRepository.ingest_feedback_idempotently`) has fewer candidate-level checks than `SelectionService.ingest_synthetic_feedback`.
  2. `selection_decisions` composite `UNIQUE` constraint relies alongside `selection_evidence_sets(campaign_id PK)` and transactional guards.
