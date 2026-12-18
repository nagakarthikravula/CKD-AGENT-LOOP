# Phase 3 Verification Report (Member 1 ML Pipeline)

- **Repository**: `E:\CKD_AGENT_LOOP` (`feature/1-ml-pipeline`, HEAD `47c005ff9de6c48952b02f59b0c77e4ea696398e`)
- **Python Environment**: `E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe` (`Python 3.11.9`, Windows x86_64)
- **Clean Reproduction Environment**: `%TEMP%\ckd_phase3_clean_venv\Scripts\python.exe` (`Python 3.11.9`)
- **Verification Scope**: Dependencies, lockfiles, configuration schema/loader, development path policy, environment verification CLI, and permitted regressions (no model training, no dataset parsing, no MLflow runs, no Git mutations).

---

## 1. Dependency Installation & Clean Environment Verification

- Installed `requirements-dev-lock.txt` (81 binary wheels: 10 direct + 71 transitive, all SHA-256 hash-verified) into `.venv` and independently into `%TEMP%\ckd_phase3_clean_venv`.
- `pip check` exited `0` (`No broken requirements found.`) in both `.venv` and the clean venv.
- Exact lockfile parity in clean venv: `81/81` packages matched (`0` mismatches).
- All 10 required direct dependencies verified importable and API-checked without fitting:
  - `numpy==2.4.6`, `pandas==2.3.3`, `scipy==1.17.1`, `scikit-learn==1.9.1`, `xgboost==3.2.0`, `joblib==1.6.0`, `pydantic==2.14.4`, `PyYAML==6.0.5`, `mlflow==2.22.5`, `pytest==8.4.2`.
- `scripts/verify_ml_environment.py --verify-dataset-exists --json` returned exit code `0` (`status: "PASS"`) in both `.venv` and the clean venv.

---

## 2. Test Execution Summary

| Suite | `.venv` Result | Clean Venv Result | Scope Notes |
|---|---|---|---|
| `tests/test_phase1_inspection.py` | **45 passed** (`8.91s`, rc=0) | **45 passed** (`8.00s`, rc=0) | Synthetic fixtures only; `scripts/inspect_data.py --data-dir data` not executed (`validation.csv` restriction) |
| `tests/test_phase2_contracts.py` | **120 passed** (`1.16s`, rc=0) | **120 passed** (`0.55s`, rc=0) | Protected Phase 2.1 contracts unmodified |
| `tests/test_phase3_*.py` (62 collected) | **61 passed, 1 skipped** (`25.72s`, rc=0) | **61 passed, 1 skipped** (`20.62s`, rc=0) | `test_symlink_escape_rejected_where_supported` transparently skipped on unprivileged Windows account; NTFS junction escape test PASSED |
| Adversarial Verification Probes | **14 / 14 passed** | Executed against `.venv` | Verified duplicate YAML keys, forged auth, nested mutation block, traversal/junction, env override, credential redaction, zero side effects |

---

## 3. Protected Source & Dataset Access Compliance

- All 37 pre-existing protected files from Phase 2.D remained byte-identical (verified in `protected_source_comparison.json`).
- `validation.csv`, `train_optional_targets.csv`, and `validation_optional_targets.csv` were **never opened, parsed, or hashed**.
- `train.csv` was **never parsed** (`test_resource_limits_and_no_dataset_file_reads_on_repo_config` verified `load_development_config()` never calls `Path.open()` on `.csv` files).
- Zero MLflow runs, `mlruns/`, `artifacts/`, or trained model binaries were created.
- Zero Git commits, branch switches, staging, or pushes were executed.
