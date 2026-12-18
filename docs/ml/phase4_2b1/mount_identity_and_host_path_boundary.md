# Mount Identity and Host Path Boundary (`M1-P4-012`, `M1-P4-018`)

- [`validate_host_mount_source`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py) rejects non-absolute paths, `..` traversal, NTFS ADS (`:`), UNC/device prefixes, and prohibited tokens BEFORE calling `resolve()`.
- Walks original ancestors pre-resolution AND resolved ancestors post-resolution (`_check_reparse_or_symlink`), enforces explicit `approved_root` containment, allowlisted per-destination basename, `st_nlink == 1` (blocking NTFS hard-link aliases), canonical identity parity, and SHA-256 verification.
- [`verify_inspected_container_against_policy`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py) matches `Mounts[].Source` against exact canonical Windows + documented WSL Desktop paths (zero basename matching), enforces cardinality, zero duplicate sources/destinations, `RW=False`, and `rprivate`/`private` propagation, with pre-create and pre-start TOCTOU identity revalidation.
