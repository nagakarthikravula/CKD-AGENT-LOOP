# Security Limitations and Residual Risks

1. **Docker Desktop Shared-Kernel Boundary**: Under WSL 2, `desktop-linux` isolates containers via Linux namespaces, capabilities, read-only rootfs, and single-file bind mounts, rather than separate physical hardware.
2. **Host-Side Same-User Access**: Because host workspace files remain under the workstation user until independent OS ACL separation, running arbitrary Python outside the container on the host is guarded by Phase 4.1.1 fail-closed software checks (`ml/data_access.py`) rather than kernel ACLs on the host itself.
3. **Covert Timing/Aggregate Channel**: Container stdout JSON permits aggregate counts (bounded at `64 KiB`), though patient/landmark keys and raw rows are banned.
4. **Pending Cross-Phase Gates**: Actual V2 training authority (`M1-P2D-005`) and Phase 8 runtime verification require subsequent phase controls; `M1-P4-001` remains **OPEN** until Stage 4.2.C independent acceptance and authorized Stage 4.2.D execution.
