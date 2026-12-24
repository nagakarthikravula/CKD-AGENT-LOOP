# Phase 5 Hardening & Phase 6–7 Verification Report

## 1. Environment & Integrity
- **Repository**: `C:\Projects\CKD-AGENT-LOOP` (`feature/2-agent-loop` @ `910b0b9`, all Member 2 changes uncommitted)
- **Interpreter**: `C:\Projects\CKD-AGENT-LOOP\.venv\Scripts\python.exe` (`Python 3.11.9`)
- **Packages**: `optuna 4.9.0`, `mlflow 2.22.5`, `pydantic 2.14.4`, `pyyaml 6.0.5`, `pytest 8.4.2`, built-in `sqlite3 3.45.1`
- **`pip check`**: `No broken requirements found.` (`exit 0`)

## 2. Verification Suite Matrix (No Double-Counting)
Executed with `PYTHONDONTWRITEBYTECODE=1`, `python -B`, and `pytest -p no:cacheprovider`:

| Suite / Subset | Collected | Passed | Failed | Skipped | Duration | Exit Code | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Original Member 1 Baseline (`M1_Contract_Handover_V1`) | 120 | 120 | 0 | 0 | 1.34s | 0 | Preserved unmodified (`--noconftest`) |
| V4 Shared Contracts (`tests/shared`) | 619 | 619 | 0 | 0 | 4.23s | 0 | Shared ML-facing contracts intact |
| Phase 3–5 Agent + Hardening (`tests/agent`, 17 files) | 88 | 88 | 0 | 0 | 64.21s | 0 | Includes `M2-P5-001..003` hardening (`+12` tests) |
| Phase 6 Planner & Tools (`test_search_space`, `test_planner`, `test_planner_tools`) | 8 | 8 | 0 | 0 | 2.25s | 0 | Active domain parity & internal tools |
| Phase 7 Optuna & Recovery (`test_study_manager`, `test_trial_binding`, `test_optimizer`, `test_optimization_recovery`, `test_optimization_isolation`, `test_phase6_7_integration`) | 16 | 16 | 0 | 0 | 95.88s | 0 | Study storage, recovery, TPE, CLI, isolation |
| **Complete Agent Suite (`tests/agent`)** | **112** | **112** | **0** | **0** | **176.48s** | **0** | `88 + 8 + 16 = 112` distinct Agent tests |
| **Combined Repository Suite (`tests/shared tests/agent`)** | **731** | **731** | **0** | **0** | **181.02s** | **0** | Saved to `docs/agent/phase6_7_test_results.txt` |
| Original Immutable Independent Audit (`M2_Independent_Audit_V1`, `--noconftest`) | 83 | 71 | 12 | 0 | 1.65s | 1 | `11` obsolete `'audit-split-sgkf5'` fixtures + `1` schema-only `AUDIT-006` |
| Fixture-Migrated Independent Audit (`M2_Independent_Audit_Migrated_V4`, `--noconftest`) | 83 | 82 | 1 | 0 | 1.35s | 1 | Preserved schema-only `test_stage_c_case_insensitive_identifier_collision_risk_windows` |

Note: Agent registry tests (`tests/agent/test_registry.py`, `test_reservations.py`, `test_concurrent_reservations.py`) verify runtime `casefold()` collision detection in `CampaignRegistry` only; actual Member 1 filesystem/artifact storage collision enforcement remains a Member 1 runtime responsibility.

## 3. Remaining Production & Cross-Member Dependencies
- **Member 1**: Production `TrainerPort` (`TrainingRuntimeContext`), real V2 data/split manifest SHA-256 digests, leakage-safe preprocessing/estimators, runtime resource/collision enforcement, and trusted proof if `TRACKING_FAILED` pre-training exceptions are ever proposed.
- **Member 3**: Authoritative Judge contracts (`M3-M2-006` / `M2-M3-F001..F008` reconciliation), validation schedule decision, acceptance gates, and restricted final evaluation authorization.
