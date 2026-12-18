# Adversarial Probe Coverage Audit (`R01`–`R64` & `B-C01`–`B-C42`)

Every one of `R01`–`R64` was individually audited against actual code paths, test setups, assertions, and execution results:
- **Gaps Remediated**: Added dedicated individually named tests `test_r36_nonzero_exit_with_valid_json_rejected_and_r39_cleaned`, `test_r37_incomplete_output_rejected_and_r39_cleaned`, and `test_r40_bounded_complete_execution_accepted` in [`tests/test_phase4_2b1_bounded_execution.py`](file:///E:/CKD_AGENT_LOOP/tests/test_phase4_2b1_bounded_execution.py) so `R36`, `R37`, `R39`, and `R40` each have standalone execution assertions.
- **Honest Evidence Typing**: Distinguished unit/mocked Docker policy verification (`R01`–`R48`), real NTFS filesystem tests (`R60`, `R63`, `R64`), Windows unprivileged reparse mocks (`R57`–`R59`), and live restricted-container verification (`R49`–`R56`). All `64 / 64` R-probes and `42 / 42` B-C probes + `25 / 25` S-probes executed cleanly (`PASS`).
