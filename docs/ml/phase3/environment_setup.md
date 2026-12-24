# Phase 3 Environment Setup Guide (Development-Only)

> **Scope Notice**: This document describes Member 1's isolated, development-only Python 3.11.9 environment setup for Phase 3 (`CKD_AGENT_LOOP`). It is **not** a production deployment guide and does **not** grant authorization for model training, official validation, or restricted evaluation.

---

## 1. Verified Interpreter and Environment

- **Repository Root**: `E:\CKD_AGENT_LOOP`
- **Branch**: `feature/1-ml-pipeline` (HEAD `47c005ff9de6c48952b02f59b0c77e4ea696398e`)
- **Python Interpreter**: `E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe`
- **Python Version**: `3.11.9` (`64bit WindowsPE`, `MSC v.1938 64 bit (AMD64)`)
- **Base Python**: `C:\Users\nagak\AppData\Local\Programs\Python\Python311\python.exe` (`include-system-site-packages = false`)
- **Package Manager**: `pip 24.0`

The existing `.venv` created in Phase 1 was preserved and populated using the hash-verified development lockfile rather than deleted or recreated, because it already used the exact required CPython 3.11.9 interpreter with `include-system-site-packages = false`.

---

## 2. Exact Setup Commands (From Repository Root)

### 2.1 Install Locked Development Dependencies into `.venv`

```powershell
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements-dev-lock.txt
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -m pip check
```

### 2.2 Install Runtime-Only Locked Dependencies (Optional Minimal Environment)

```powershell
python -m pip install --require-hashes --only-binary=:all: -r requirements-lock.txt
python -m pip check
```

### 2.3 Verify Environment and Development Configuration

```powershell
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe scripts/verify_ml_environment.py
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe scripts/verify_ml_environment.py --verify-dataset-exists --json
```

### 2.4 Execute Permitted Regression and Phase 3 Tests

```powershell
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -m pytest tests/test_phase1_inspection.py -v -p no:cacheprovider
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -m pytest tests/test_phase2_contracts.py -v -p no:cacheprovider
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -m pytest tests/test_phase3_config.py tests/test_phase3_path_policy.py tests/test_phase3_environment.py -v -p no:cacheprovider
```

---

## 3. Clean Secondary Environment Reproduction

To prove reproducibility independently of `.venv`, a clean virtual environment (`%TEMP%\ckd_phase3_clean_venv`) was provisioned directly from `C:\Users\nagak\AppData\Local\Programs\Python\Python311\python.exe -m venv` and populated exclusively from `requirements-dev-lock.txt` with `--require-hashes --only-binary=:all:`.

```powershell
& "C:\Users\nagak\AppData\Local\Programs\Python\Python311\python.exe" -m venv "$env:TEMP\ckd_phase3_clean_venv"
& "$env:TEMP\ckd_phase3_clean_venv\Scripts\python.exe" -m pip install --require-hashes --only-binary=:all: -r E:\CKD_AGENT_LOOP\requirements-dev-lock.txt
& "$env:TEMP\ckd_phase3_clean_venv\Scripts\python.exe" -m pip check
```

---

## 4. Non-Execution Boundaries

- Do **not** execute `scripts/inspect_data.py --data-dir data` during Phase 3 because it accesses `data/datasets/validation.csv`.
- Do **not** start MLflow tracking servers, create `mlruns/`, serialize models, or fit estimators in Phase 3.
