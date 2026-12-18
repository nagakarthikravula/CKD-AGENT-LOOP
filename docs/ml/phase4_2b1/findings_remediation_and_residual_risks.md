# Findings Remediation & Residual Risks

- `M1-P4-011`..`M1-P4-018`: **CORRECTED_PENDING_INDEPENDENT_REVIEW** (all 8 reproduced on V1 and verified fixed across 64 probes `R01`..`R64`).
- `M1-P4-001`: **OPEN** (pending Stage 4.2.C acceptance & Stage 4.2.D actual V2 run).
- `M1-P4-002`..`M1-P4-010`: Preserved untouched and re-verified (`404 passed, 1 skipped`).
- **Residual Limitations**: Docker Desktop WSL 2 shares one VM kernel; an unrestricted host administrator or actor controlling Docker can bypass launcher checks; low-rate timing/aggregate covert channels in bounded JSON stdout cannot be eliminated by schemas alone; small TOCTOU race remains between host pre-start check and kernel bind establishment.
