# Runtime Security Policy (`M1-A09-B05`)

Policy file: [`runtime/development/runtime_policy.json`](file:///E:/CKD_AGENT_LOOP/runtime/development/runtime_policy.json) validated by [`ml/runtime_boundary.py`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py).

- **Actual Execution Switch**: `actual_data_execution_enabled = false` (enforced fail-closed during Stage 4.2.B).
- **Container Hardening Controls**:
  - Non-root UID/GID: `10001:10001` (`ckd_worker`)
  - Read-only rootfs: `--read-only` (`ReadonlyRootfs=True`)
  - Network isolation: `--network none` (`NetworkMode=none`)
  - Capabilities: `--cap-drop ALL`, `CapAdd=[]`
  - Privilege escalation guard: `--security-opt no-new-privileges:true`
  - Resource limits: `--pids-limit 128`, `--memory 2g` (`2147483648` B), `--cpus 2.0` (`NanoCpus=2000000000`)
  - Ephemeral writable `/tmp`: `rw,noexec,nosuid,nodev,size=256m`
- **Single-File Bind Mount Allowlist (`B05`)**: Only 5 individual regular files may bind read-only (`/workspace/input/synthetic_train.csv`, `/workspace/data/schema/feature_schema.json`, `/workspace/data/schema/feature_dictionary.csv`, `/workspace/data/schema/target_schema.json`, `/workspace/configs/ml/development.yaml`). Directories, drive roots, symlinks, Windows reparse points, writable mounts, `train.csv`, `validation.csv`, optional targets, and `docker.sock` are rejected pre-`create`.
