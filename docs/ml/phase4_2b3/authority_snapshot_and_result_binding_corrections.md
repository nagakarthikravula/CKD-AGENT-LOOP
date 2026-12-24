# Authority Snapshot Consistency and Result Identity Binding Corrections

## 1. M1-P4-024 — Authority Snapshot Consistency
- **Original V3 defect (CONFIRMED)**: `ml/runtime_boundary.py::load_and_verify_approved_execution_record` called `compute_file_sha256_bounded(...)` and subsequently reopened `approved_build_context_manifest.json` and `approved_synthetic_sources.json` via `.read_text(...)` for JSON parsing. Controlled substitution between verification and parsing allowed a swapped fingerprint (`ffff...ffff`) to be consumed.
- **Corrected implementation**:
  - Introduced `_read_and_hash_bounded_snapshot` and public `read_verified_file_snapshot_bounded` in `ml/runtime_boundary.py`.
  - Enforces pre-open `os.lstat` (regular file, no symlinks, no Windows reparse points, `st_nlink <= 1`, `0 < size <= 1048576`), single `os.open(O_RDONLY | O_BINARY | O_NOFOLLOW)`, pre-read and post-read `os.fstat` identity verification, SHA-256 over the exact read bytes, and strict checksum comparison *before* strict UTF-8 / duplicate-key / non-finite JSON parsing (`_parse_strict_json_snapshot`) of those identical in-memory bytes.
  - Added strict Pydantic v2 validation via `BuildContextManifestSchema` and complete aggregate invariants in `ApprovedSyntheticSourceInventory`.
  - Bumped active Stage 4.2.B.3 schema literals (`4.2.3`, `M1-A09-ADD-04`, `STAGE_4_2B3_SYNTHETIC_VERIFICATION`, `ckd-m1-dev-runtime:stage4_2b3`), rejecting superseded Stage 4.2.B.2 records.
- **Verification**: Probes `T01`–`T07` in `tests/test_phase4_2b3_remediation.py` and `reports/ml/phase4_2b3/authority_same_snapshot_verification.json`.

## 2. M1-P4-025 — Mandatory Fixture Result Identity Binding
- **Original V3 defect (CONFIRMED)**: `ml/runtime_boundary.py::parse_and_validate_collector_output` accepted a `PASS` payload containing `synthetic_canonical_fingerprint='2'*64` and `permitted_canary.raw_sha256='1'*64` whenever aggregate row/patient/class counts matched `(9, 3, 4, 5)`.
- **Corrected implementation**:
  - `ml/runtime_boundary.py::parse_and_validate_collector_output` now requires non-optional `expected_aggregates` (all 5 integer keys including `feature_count`), `expected_canonical_fingerprint`, `expected_raw_sha256`, and `expected_fingerprint_protocol` for any `status == "PASS"` result, raising `DATA_CONTEXT_INVALID` when omitted and `DATA_SOURCE_IDENTITY_MISMATCH` on fingerprint, raw SHA-256, or protocol mismatch.
  - `scripts/launch_development_verification.py::run_restricted_synthetic_verification` passes verified `source_inv.expected_aggregates`, `source_inv.expected_canonical_fingerprint`, verified `syn_sha`, and `"m1-dataset-fingerprint-v1"` directly into `parse_and_validate_collector_output`.
- **Verification**: Probes `T08`–`T16` across `tests/test_phase4_2b3_remediation.py`, `tests/test_phase4_2b3_launcher_remediation.py`, and live `stage4_2b3` execution (`reports/ml/phase4_2b3/synthetic_result_identity_verification.json`).
