# Member 1 Final Installation and Execution Guide

> **Safety Notice:** Do **not** run unrestricted `pytest`, predictive training, preprocessing fitting, or actual dataset loading without explicit authorization. The genuine ledger is **`106 / 106 CLOSED`**.

## 1. Environment Requirements
Use the existing locked Python virtual environment (do **not** install/upgrade packages):
- **Repository:** `<repository-root>` (`feature/1-ml-pipeline` @ `81ed3f36323f16fd289d957620b606ab0d6308ab`)
- **Python executable:** `python`
- **Core versions:** Python `3.11.9`, NumPy `2.4.6`, Pandas `2.3.3`, SciPy `1.17.1`, scikit-learn `1.9.1`, XGBoost `3.2.0`, Joblib `1.6.0`, MLflow `2.22.5`, pytest `8.4.2`, Pydantic `2.14.4`, PyYAML `6.0.5`, Matplotlib `3.11.2`.

For a fresh source-only checkout (without runtime artifacts), recreate a venv from the tracked lockfiles (`requirements-lock.txt` / `requirements-dev-lock.txt`). Actual datasets, `.joblib` artifacts, `mlruns/`, and `runtime/phase8/assignment_fit_ledger.json` are **not** included in Git and must be supplied separately under applicable authorization.

## 2. Permitted Safe Non-Fitting Verification Commands
```powershell
# Focused Phase 13 runner controls, 10/10 positive controls & 8/8 fail-closed exit checks
python -B <repository-root>\scripts\run_phase12_nonfitting_tests.py --phase13-focused

# Full allowlisted non-fitting suite (20 modules, 1 deselected fit node, tripwire-guarded)
python -B <repository-root>\scripts\run_phase12_nonfitting_tests.py
```

## 3. Protected Operational Rules
- Genuine ledger (`runtime/phase8/assignment_fit_ledger.json`): `40,413` B, `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`, **`106 / 106 CLOSED`**.
- `submit_training_request(...)` fails closed with `AUTHORIZATION_CLOSED` / `PREDICTIVE_BUDGET_EXHAUSTED` and `auto_retry_allowed = False`.
- Use disposable `tmp_path` simulation ledgers for accounting tests.
- Never place nested double quotes inside PowerShell `python -c` f-strings; pipe `@' ... '@ | python.exe -B -`.
