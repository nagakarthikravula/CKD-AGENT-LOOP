# Effective Runtime Isolation Verification (`M1-P4-017`)

Live container `ckd-m1-dev-runtime:stage4_2b1` (`sha256:ea1de01dc53db6c8097ed85da1579229096713bd4e8a197689714491f944f817`):
- **Network Isolation (Local-Only)**: `network_isolated_local=True`, `local_net_interfaces=['lo']`, `non_loopback_interfaces_absent=True`, `docker_socket_absent=True` (zero external network packets/probes).
- **Mount & Tmpfs Kernel Controls (`/proc/self/mountinfo` + functional probe)**: `root_mount_readonly=True`, `input_mount_readonly=True`, `tmpfs_mounted=True`, `tmpfs_noexec_verified=True` (including `PermissionError` on `/tmp` exec), `tmpfs_nosuid_verified=True`, `tmpfs_nodev_verified=True`.
- **Cgroup v2 & Process Identity**: `uid=10001`, `gid=10001`, `cap_eff=0000000000000000`, `no_new_privs=1`, `seccomp=2`, `cgroup_version=v2`, `pids_limit_observed=128`, `memory_limit_observed_bytes=2147483648`, `cpu_quota_observed='200000 100000'`.
