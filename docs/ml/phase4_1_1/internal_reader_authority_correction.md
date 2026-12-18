# Internal Reader & Authority Correction (`M1-P4-008`)

## Original V2 Behavior

In `M1_Phase4_Review_V2.zip`, `ml/data_access.py::_read_regular_file_snapshot_checked()` executed `os.open()` whenever a caller supplied an `OSIsolationStatus` instance constructed with `isolated=True`, `verification_state=OSIsolationVerificationState.VERIFIED_ISOLATED`, `verified_evidence_present=True`, and `actual_data_authorized=True`.

## Corrected V3 Behavior

1. `OSIsolationStatus.__post_init__` unconditionally rejects `isolated=True`, `verified_evidence_present=True`, `actual_data_authorized=True`, and `VERIFIED_ISOLATED` in Phase 4.1.1.
2. `_read_regular_file_snapshot_checked()` has no executable `os.open()` code path in Phase 4.1.1 and fails closed immediately with `DATA_ACCESS_DENIED`.
3. `resolve_and_verify_source_snapshot()`, `issue_authorized_v2_access_context()`, `parse_verified_csv_snapshot()`, and `load_development_data()` all fail closed before resolving filesystem paths or calling `os.open()`.
4. Threat model disclosure: Application-level interfaces cannot block arbitrary Python code running under an unrestricted OS account (`bimmer\nagak`) from invoking OS file APIs directly; true OS isolation belongs to Phase 4.2.
