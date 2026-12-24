# Trusted Operator and Authority Model (`M1-A09-B04`)

- **Architectural Boundary**: Host control lives in [`scripts/launch_development_verification.py`](file:///E:/CKD_AGENT_LOOP/scripts/launch_development_verification.py) and [`ml/runtime_boundary.py`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py); the container workload (`/app/scripts/verify_development_runtime.py`) holds zero Docker CLI, zero Docker socket, and zero host mount privileges.
- **Create -> Inspect -> Policy Match -> Start Flow**:
  1. `verify_approved_local_docker_engine` verifies local `desktop-linux` context and rejects `DOCKER_HOST` / `DOCKER_CONTEXT` environment overrides.
  2. `validate_host_mount_source` validates every single-file bind path against symlink, reparse point, directory, drive-root, and prohibited-token checks.
  3. `docker create` creates the restricted stopped container pinned by full image ID (`sha256:...`).
  4. `docker inspect` retrieves live daemon config and `verify_inspected_container_against_policy` matches Image ID, UID, Entrypoint, Env allowlist, `NetworkMode`, `ReadonlyRootfs`, `CapDrop`, `CapAdd`, `SecurityOpt`, `PidMode`, `IpcMode`, `PidsLimit`, `Memory`, `NanoCpus`, and `Mounts`.
  5. Only after exact verification passes does `docker start -a` execute; container is removed in `finally`.
- **Stage 4.2.B Threat-Model Disclosure**: Application Python checks on an unrestricted same-user host cannot stop arbitrary code run directly outside the launcher; effective filesystem isolation in production-like workflows depends on the Docker Linux namespace/mount boundary created by the trusted launcher and OS host controls. Phase 4.1.1's `FailClosedPhase41AuthorityVerifier` remains active and untouched on host.
