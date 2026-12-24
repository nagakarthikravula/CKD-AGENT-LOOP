# Original Stage B V1 Defect Reproduction (`M1-P4-011`..`M1-P4-018`)

All 8 findings were executed cleanly against freshly extracted unmodified `M1_Phase4_2B_Isolation_Review_V1.zip` (`E:\CKD_Contract_Review\_disposable_v1_extract`):

- `M1-P4-011`: **CONFIRMED** — Caller `image_ref="caller-selected:B"` self-derived expected `sha256:bbbb...` via `docker inspect` and ran despite `sha256:aaaa...` expectation.
- `M1-P4-012`: **CONFIRMED** — Basename-only comparison accepted `dir_b/synthetic_train.csv` for expected `dir_a/synthetic_train.csv`.
- `M1-P4-013`: **CONFIRMED** — `execute_restricted_synthetic_snapshot_ingestion` opened arbitrary unapproved path `arbitrary_canary.csv` via `os.open()`.
- `M1-P4-014`: **CONFIRMED** — Shallow collector accepted unexpected nested fields, `row_count=True` boolean, and `feature_count=999`.
- `M1-P4-015`: **CONFIRMED** — Original launcher used `capture_output=True` without timeout and returned `PASS` JSON when container exited `2`.
- `M1-P4-016`: **CONFIRMED** — Original inspector accepted unexpected `Cmd`, `WorkingDir`, altered `Env` values, `rw,exec,suid,dev` tmpfs, `seccomp=unconfined`, `DeviceRequests`, `LogConfig`.
- `M1-P4-017`: **CONFIRMED** — Original `_verify_effective_runtime()` attempted external socket connect to `("1.1.1.1", 80)` and checked neither `/proc/self/mountinfo` nor `cgroup`.
- `M1-P4-018`: **CONFIRMED** — Original validator resolved paths before ancestor inspection, accepted NTFS hard-link alias (`st_nlink=2`), and did not block ADS `:stream`.
