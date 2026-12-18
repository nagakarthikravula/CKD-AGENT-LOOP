# Synthetic Isolation Verification Evidence

Live execution via `scripts/launch_development_verification.py` against `ckd-m1-dev-runtime:stage4_2b` (`sha256:437e508585c02a3dc080085b36794a5b408098786abc38651eb4791ed7ef2c68`):

- **Container ID**: `207b62dfaf5d71bd990d71a76be143c89039563a76cedd6f95299a2971d0c860` (stopped and removed cleanly after collection)
- **Effective Process Identity (`in-container /proc/self/status`)**:
  - `uid`: `10001` | `gid`: `10001`
  - `CapEff`: `0000000000000000`
  - `NoNewPrivs`: `1`
  - `Seccomp`: `2` (strict mode active)
- **Effective Boundary Probes**:
  - Rootfs write probe (`/app/.write_probe`): `root_write_denied = True`
  - Synthetic bind write probe (`/workspace/input/synthetic_train.csv`): `input_write_denied = True`
  - Ephemeral `/tmp` noexec/nosuid write: `tmp_writable = True`
  - Network socket egress (`1.1.1.1:80`): `network_isolated = True`
  - Docker socket absence (`/var/run/docker.sock`): `docker_socket_absent = True`
- **Sibling Forbidden Canary (`validation.csv` co-located beside `synthetic_train.csv` on host)**: Inaccessible (`checked_paths_count = 7`, `forbidden_canary.passed = True`).
- **Blocked Mode Inside Container (`CKD_RUNTIME_MODE=actual_v2`)**: Exited `1` with `DATA_ACCESS_DENIED`.
