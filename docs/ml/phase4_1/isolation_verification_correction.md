# Isolation Verification Correction (`M1-P4-002`)

## Root Cause in V1

`verify_development_os_isolation(project_root)` classified `isolated=True` with `isolation_mechanism="ISOLATED_DEVELOPMENT_MOUNT_NO_PROHIBITED_SIBLINGS"` whenever `validation.csv`, `validation_optional_targets.csv`, and `train_optional_targets.csv` were absent from `project_root/data/datasets/`. Empty directories, nonexistent directories, and arbitrary temporary directories therefore passed as "OS-isolated".

## Corrected Phase 4.1 Design (`ml/data_access.py`)

- Replaced binary sibling-absence inference with `OSIsolationVerificationState`:
  - `NOT_CONFIGURED`
  - `UNVERIFIED`
  - `VERIFIED_ISOLATED`
  - `VERIFICATION_FAILED`
  - `UNSUPPORTED`
- `OSIsolationStatus` separates:
  - `layout_prohibited_siblings_absent` (pure layout check)
  - `runtime_capabilities` (read-only platform/ACL observations)
  - `verification_state` (`VERIFICATION_FAILED` if siblings present, else `UNVERIFIED` in Phase 4.1)
  - `verified_evidence_present` (`False` in Phase 4.1)
  - `actual_data_authorized` (`False` in Phase 4.1)
  - `isolated` (`False` unless `VERIFIED_ISOLATED` with verified evidence)
- `OSIsolationStatus.__post_init__` rejects forged `isolated=True` invariants when evidence or state is unverified.
- Environment variables (`CONTAINER`, `CKD_OS_ISOLATED`, etc.) are strictly ignored.
