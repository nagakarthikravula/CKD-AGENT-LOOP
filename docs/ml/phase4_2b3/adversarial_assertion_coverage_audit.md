# Adversarial Assertion Coverage Audit (R01–R64, B-C01–B-C42, S01–S25) and Environment Assessment

## 1. M1-P4-026 Audit Summary (`R01`–`R64`)
- Recovered all `64` exact original probe requirements `R01`–`R64` from `M1-A09-ADD-02` and mapped each individually to exact source references, pytest node IDs, line-level assertions, execution environments, and evidence types (`reports/ml/phase4_2b3/r01_r64_assertion_coverage_audit.{json,csv}`).
- **Dispositions**: `62 FULLY_COVERED`, `2 PARTIALLY_COVERED` (`R52` `nosuid` and `R53` `nodev`), `0 NOT_COVERED`.
- **Honest distinction on `R50`–`R56`**:
  - `R50`: `tests/test_phase4_2b1_effective_isolation.py` now directly invokes `scripts.verify_development_runtime._verify_local_network_isolation()` across clean `lo`, `eth0` interface, non-`lo` route, and active TCP socket cases; live Linux `/sys/class/net` and `/proc/net/*` (`local_net_interfaces=['lo']`, `NetworkMode='none'`) verified inside `stage4_2b3`.
  - `R51` (`noexec`): verified by `/proc/self/mountinfo` `noexec` flag plus genuine `PermissionError` execution probe on `/tmp` in `stage4_2b3` (`tmpfs_noexec_verified=true`).
  - `R52` (`nosuid`) & `R53` (`nodev`): verified via live kernel `/proc/self/mountinfo` flags (`nosuid`, `nodev`), `HostConfig.Tmpfs`, `no-new-privileges:true`, `uid=10001`, and `CapEff=0000000000000000`; classified `PARTIALLY_COVERED` because unsafe setuid binary execution and `mknod` device creation are intentionally disallowed per Section 17.
  - `R54`: verified live Linux cgroup v2 `pids.max=128`, `memory.max=2147483648`, and `cpu.max="200000 100000"`, backed by explicit negative unit assertions in `tests/test_phase4_2b1_effective_isolation.py` and `scripts/verify_development_runtime.py`.
  - `R55`: verified `/app/.write_probe` and `/workspace/input/synthetic_train.csv` append denial plus unchanged input bytes/SHA-256.
  - `R56`: verified per-path `not exists()` and `OSError` on `open()` across all 7 forbidden candidate paths inside the restricted container suite (`94 passed`) plus live container run (`checked_paths_count=7`, `passed=true`).

## 2. Preserved Adversarial & Remediation Suites
- `B-C01`–`B-C42`: `42 / 42 PASS` (`tests/test_phase4_2_adversarial.py`, `reports/ml/phase4_2b3/bc01_bc42_regression_traceability.json`).
- `S01`–`S25`: `25 / 25 PASS` (`tests/test_phase4_2b2_residual_remediation.py`, `reports/ml/phase4_2b3/s01_s25_regression_traceability.json`).
- `R36`, `R37`, `R39`, `R40`: `PASS` (`tests/test_phase4_2b1_bounded_execution.py`).

## 3. Section 22 External Environment Failure Assessment
- Independent review previously observed `15 passed, 1 failure` due to unexpected subprocess stderr under Python `3.13.5`.
- Likely site: `tests/test_phase4_2b1_bounded_execution.py::test_r33_to_r40_bounded_subprocess_and_cleanup` (`R38`), which spawned `[sys.executable, "-c", ...]` inheriting host environment variables (`PYTHONWARNINGS` / user site startup hooks).
- Local probe with `PYTHONWARNINGS=always::DeprecationWarning` confirmed inherited startup stderr without `-I`, while `[sys.executable, "-I", "-c", ...]` keeps startup clean without suppressing explicit child stderr (`parse_and_validate_collector_output` still unconditionally rejects non-empty stderr).
- Limitation: Exact external Python `3.13.5` workstation configuration was not locally replicated (`reports/ml/phase4_2b3/independent_environment_failure_assessment.json`).
