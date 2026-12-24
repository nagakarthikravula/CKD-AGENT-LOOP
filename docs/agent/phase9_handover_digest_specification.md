# Phase 9 Handover Digest Specification (`M2-P9-004`)

Defined in `agent/orchestration/models.py` (`DevelopmentHandoverPackage`, `compute_handover_package_preimage`, `compute_handover_package_digest`) and `agent/orchestration/handover.py` (`verify_development_handover_integrity`).

## Specification

- **Schema Version**: `handover_schema_version = "1.1.0"` (incompatible upgrade from partial `"1.0.0"` digest; `"1.0.0"` is rejected by `verify_development_handover_integrity`).
- **Digest Algorithm**: `sha256` (`HEX` lowercase 64 chars).
- **Digest Scope**: `"complete_canonical_package_excluding_handover_digest"`.
- **Canonical Serialization**: `json.dumps(model_dump(mode="json") without "handover_digest", sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`.
- **Excluded Field**: Only `handover_digest` (prevents circular hashing). All identity, protocol, closure, candidate, trial binding, unused startup queue, feedback digest, budget/retry/duplicate count, synthetic/approval flags, and deterministic `package_id` (`handover-<closure_id>`) / `created_at_utc` (`closure.closed_at_utc`) fields are integrity-bound.
- **Collection Ordering**:
  - `succeeded_optimized_candidates` and `failed_candidates_summaries`: sorted lexicographically by `experiment_id`.
  - `trial_bindings_summary`: sorted ascending by `optuna_trial_number`.
  - `unused_waiting_startup_trials`: sorted ascending by trial number.
  - `feedback_decision_digests`: sorted lexicographically (`<evidence_key>:<evidence_digest>`).

## Verification Boundary & Security Distinction

`verify_development_handover_integrity(package, *, campaign_registry=None, trial_registry=None, study_manager=None)`:
1. Revalidates schema `1.1.0` strictly (`extra="forbid"`, `allow_inf_nan=False`, literal non-approval flags).
2. Recomputes SHA-256 preimage digest and compares using constant-time `hmac.compare_digest`.
3. Validates internal mathematical and relational consistency across `closure_record`, `baseline_summary`, `succeeded_optimized_candidates`, `failed_candidates_summaries`, `best_observed_*`, and `feedback_decision_digests`.
4. When `campaign_registry` is provided, re-runs `_inspect_handover_consistency(..., study_manager=study_manager)` against durable SQLite/Optuna state.

> **Authentication Disclaimer**: A canonical SHA-256 digest detects accidental or post-hoc corruption of package fields relative to its embedded digest, **not** cryptographic producer identity. An attacker able to rewrite both payload and `handover_digest` outside trusted storage requires independent Member 3 producer authentication at validation time.
