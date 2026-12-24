# Authoritative Shared Contract Verification Report (Phase 2.6 Remediated)

## 1. Environment & Dependency Versions

- **Operating System**: Windows
- **Repository**: `C:\Projects\CKD-AGENT-LOOP`
- **Branch / HEAD**: `feature/2-agent-loop` @ `910b0b9`
- **Python Interpreter**: `C:\Projects\CKD-AGENT-LOOP\.venv\Scripts\python.exe` (`Python 3.11.9`)
- **`pip check`**: `No broken requirements found.` (exit code `0`)
- **Verified Dependencies**: `pydantic==2.14.4`, `pytest==8.4.2`, `optuna==4.9.0`, `mlflow==2.22.5`, `PyYAML==6.0.5`

---

## 2. Preserved Baselines & Pre-Remediation Reproduction

- **Original Member 1 Baseline** (`C:\Projects\CKD_CONTRACT_REVIEW\M1_Contract_Handover_V1`):
  - `120 collected`, `120 passed`, `0 failed`, `0 skipped` in `1.19s` (`exit code 0`)
- **Member 2 V1 Baseline** (`C:\Projects\CKD_CONTRACT_REVIEW\M2_Independent_Review_V1`):
  - `444 collected`, `444 passed`, `0 failed`, `0 skipped` in `2.23s` (`exit code 0`)
- **Verbatim Log**: `docs/shared/baseline_test_results.txt`

---

## 3. Post-Remediation Member 2 Suite (`tests/shared/`)

- **Command**: `C:\Projects\CKD-AGENT-LOOP\.venv\Scripts\python.exe -B -m pytest tests/shared -p no:cacheprovider -v --tb=short`
- **Collected**: `477` (`444` existing + `33` new remediation & coverage-gap tests)
- **Passed**: `477`
- **Failed**: `0`
- **Skipped**: `0`
- **Duration**: `2.50s`
- **Exit Code**: `0`
- **Verbatim Log**: `docs/shared/remediation_test_results.txt`

---

## 4. Original 83-Test Adversarial Retest (Unmodified `M2_Independent_Audit_V1/audit_tests/`)

- **Command**: `C:\Projects\CKD-AGENT-LOOP\.venv\Scripts\python.exe -B -m pytest audit_tests --noconftest -p no:cacheprovider -v --tb=short`
- **`PYTHONPATH`**: `C:\Projects\CKD-AGENT-LOOP;C:\Projects\CKD_CONTRACT_REVIEW\M2_Independent_Audit_V1`
- **Collected**: `83`
- **Passed**: `79` (all 8 remediated defect checks now pass)
- **Failed**: `4` (exclusively the 4 unapproved policy-assumption tests: `AUDIT-006`, `AUDIT-008` bounds x2, `AUDIT-010`)
- **Skipped**: `0`
- **Duration**: `1.42s`
- **Exit Code**: `1`
- **Verbatim Log**: `docs/shared/original_adversarial_retest_results.txt`

---

## 5. Reference Source Integrity Verification

- `C:\Projects\CKD_CONTRACT_REVIEW\M1_Contract_Handover_V1` (`29` files / `28` manifest hashes): `0` mismatches.
- `C:\Projects\CKD_CONTRACT_REVIEW\M2_Independent_Review_V1` (`29` files / `28` manifest hashes): `0` mismatches.
- `C:\Projects\CKD_CONTRACT_REVIEW\M2_Independent_Audit_V1` (`15` files / `14` manifest hashes): `0` mismatches.
- Details in `docs/shared/source_integrity_verification.json`.
