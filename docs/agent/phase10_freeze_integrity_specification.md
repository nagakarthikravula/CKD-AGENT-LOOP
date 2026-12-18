# Phase 10 Freeze Integrity Specification

- **Record model**: `FrozenChampionRecord` (`agent/selection/models.py`)
- **Freeze schema version**: `FREEZE_SCHEMA_VERSION = "1.0.0"`
- **Digest algorithm**: `FREEZE_DIGEST_ALGORITHM = "sha256"`
- **Digest scope**: `FREEZE_DIGEST_SCOPE = "complete_canonical_freeze_excluding_freeze_digest"`
- **Verifier**: `verify_freeze_integrity(freeze_record, *, campaign_registry=None)` (`agent/selection/verification.py`)

## 1. Mandatory Non-Approval Invariants

Every `FrozenChampionRecord` enforces compile-time and runtime validation of:

- `synthetic == True`
- `execution_mode == "mock"`
- `production_approved == False`
- `clinical_approved == False`
- `final_evaluation_performed == False`
- `final_evaluation_authorized == False`
- `decision_threshold == 0.5` (`DECISION_THRESHOLD`)
- `selected_experiment_id != baseline_experiment_id`

## 2. Canonical Digest Computation

`compute_freeze_digest(payload)` serializes **all** fields of `FrozenChampionRecord` except `freeze_digest` using compact sorted-key UTF-8 JSON (`allow_nan=False`, `separators=(",", ":")`) and computes lowercase 64-hex SHA-256. Mutating any metadata, metric/rationale digest, baseline reference, protocol version, timestamp, or identifier invalidates `freeze_digest`.

> **Limitation**: Canonical digest checking ensures internal consistency and corruption/tampering detection, **not** cryptographic non-repudiation or hardware-backed signing.

## 3. Atomic Single-Freeze Database Enforcement

1. `frozen_champions` enforces `PRIMARY KEY (freeze_id)` and `UNIQUE (campaign_id)`.
2. `SelectionRepository.persist_freeze_atomically` executes inside a single SQLite `BEGIN IMMEDIATE` transaction (`write_transaction`):
   - Re-reads `campaigns.blocked_integrity` and `campaigns.optimization_closed`.
   - Re-reads `selection_evidence_sets` (`is_closed == 1` and exact `handover_digest`).
   - Re-reads `selection_decisions` for `(campaign_id, evidence_set_id, handover_digest, selection_policy_version)`.
   - Re-reads `synthetic_validation_feedback` for `(selected_experiment_id, selected_attempt, handover_digest)`.
   - Re-runs `evaluate_candidate_eligibility(...)` inside the lock.
   - Checks `frozen_champions WHERE campaign_id = ?`:
     - If identical immutable core exists: returns `(prior, False)` idempotently.
     - If conflicting candidate/selection/artifact exists: appends `CONFLICTING_FREEZE_ATTEMPTED` event, preserves the existing freeze row untouched, and raises `ChampionFreezeConflictError`.
     - If none exists: inserts row + appends `SYNTHETIC_CHAMPION_FROZEN` event and returns `(freeze_candidate, True)`.

## 4. Verification against Durable Registry

When `campaign_registry` is supplied to `verify_freeze_integrity`, verification additionally confirms:

- `campaign.blocked_integrity is False`
- `campaign.optimization_closed is True`
- Persisted `OptimizationClosureRecord` agrees with `dataset_fingerprint` and `split_manifest_id`
- Persisted `frozen_champions` row exists and equals the verified `FrozenChampionRecord` field-for-field
