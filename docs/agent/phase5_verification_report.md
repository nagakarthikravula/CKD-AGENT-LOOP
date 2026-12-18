# Phase 5 Verification Report

## 1. Environment & Integrity

- **Repository**: `C:\Projects\CKD-AGENT-LOOP`
- **Git Branch / HEAD**: `feature/2-agent-loop` @ `910b0b9` (all changes kept uncommitted)
- **Python Interpreter**: `C:\Projects\CKD-AGENT-LOOP\.venv\Scripts\python.exe` (`Python 3.11.9`)
- **Dependency Check (`pip check`)**: `No broken requirements found.` (exit `0`)
- **Workspace SQLite/Cache Hygiene**: Zero leftover `.sqlite3`, `-wal`, `-shm`, `.pyc`, `__pycache__`, or `.pytest_cache` files inside `C:\Projects\CKD-AGENT-LOOP` (excluding `.venv`/`.git`).

## 2. Final Regression & Audit Execution Matrix

All test suites ran with `PYTHONDONTWRITEBYTECODE=1`, `python -B`, and `pytest -p no:cacheprovider`:

| Suite | Directory / Scope | Collected | Passed | Failed | Skipped | Duration | Exit Code | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Original Member 1 Baseline | `M1_Contract_Handover_V1/tests/test_phase2_contracts.py` (`--noconftest`) | 120 | 120 | 0 | 0 | 1.06s | 0 | Preserved unmodified |
| Authoritative Shared Contracts (V4) | `tests/shared` | 619 | 619 | 0 | 0 | 2.51s | 0 | Full V4 contract guarantees intact |
| Phase 3–5 Agent Suite | `tests/agent` | 76 | 76 | 0 | 0 | 42.62s | 0 | Covers `M2-FND-001..003` + Stages B–I persistence, signatures, budget, retries, recovery, multiprocess contention, and full CLI lifecycle |
| Combined Repository Suite | `tests/shared tests/agent` | 695 | 695 | 0 | 0 | 43.31s | 0 | Full log saved to `docs/agent/phase5_test_results.txt` |
| Original Independent Audit | `M2_Independent_Audit_V1` (`--noconftest`) | 83 | 71 | 12 | 0 | 0.99s | 1 | 11 obsolete `'audit-split-sgkf5'` fixtures + 1 schema-only `test_stage_c_case_insensitive_identifier_collision_risk_windows` |
| Migrated Independent Audit | `M2_Independent_Audit_Migrated_V4` (`--noconftest`) | 83 | 82 | 1 | 0 | 0.91s | 1 | Expected schema-only `test_stage_c_case_insensitive_identifier_collision_risk_windows` (`AUDIT-006`); runtime enforcement tested under `tests/agent` |

## 3. Immutable Reference Checksum Verification

| Archive | Size (bytes) | SHA-256 | Status |
| --- | --- | --- | --- |
| `M2_Agent_Foundation_V1.zip` | 231,111 | `15e2e0c493ce6ce7677c7e065ca9e37594ea616277e8f35da9b9896f1111fe50` | Unchanged |
| `M2_Shared_Contract_Review_V4.zip` | 175,815 | `d50b28f6959755a89e7c922c55905434855c7b855090ef06b840025cb79d9706` | Unchanged |
| `M2_Independent_Audit_V1.zip` | 37,397 | `b3533906be4817aa170da5fd3ac08a06e6d9230ece233fe36b78a470484c5427` | Unchanged |
| `M2_Pre_Phase5_Backup_V1.zip` | 225,893 | `b2010acc12298d3334a37727646105213a9c18af5469e830be1326c9710d2e97` | Verified backup |
| `M2_Shared_Contract_Review_V1..V3.zip` | 68,065 / 102,928 / 145,351 | Verified match | Unchanged |
