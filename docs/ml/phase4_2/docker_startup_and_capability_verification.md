# Docker Startup and Capability Verification

- **Engine Status**: Operational via local Docker Desktop (`npipe:////./pipe/dockerDesktopLinuxEngine`)
- **Active Context**: `desktop-linux` (`DOCKER_HOST` unset, `DOCKER_CONTEXT` unset)
- **Client / Server Engine**: Docker `29.9.2` / `29.9.2` (API `1.56`)
- **Target Architecture & OS**: `linux` / `x86_64` on WSL 2 kernel `6.18.58.1-microsoft-standard-WSL2` (cgroup v2)
- **Security Profile Support**: `seccomp` (`name=seccomp,profile=builtin`), `cgroupns`
- **WSL 2 Distributions**:
```text
NAME              STATE           VERSION
* Ubuntu            Running         2
  docker-desktop    Running         2
```
- **Prohibited Actions Preserved**: No Docker Desktop reinstallation, no new WSL distribution installation, no `docker system prune`, no remote context use.
