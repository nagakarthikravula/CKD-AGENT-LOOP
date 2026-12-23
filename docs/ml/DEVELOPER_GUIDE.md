# Developer Guide

## 1. Environment Baseline

Use the existing repository virtual environment; do **not** install or upgrade packages during verification or integration work.

- **Repository root:** `E:\CKD_AGENT_LOOP`
- **Branch:** `feature/1-ml-pipeline`
- **Python executable:** `E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe`

Verified installed versions (Phase 12):

| Package | Version |
|---|---|
| Python | `3.11.9` |
| NumPy | `2.4.6` |
| Pandas | `2.3.3` |
| SciPy | `1.17.1` |
| scikit-learn | `1.9.1` |
| XGBoost | `3.2.0` |
| Joblib | `1.6.0` |
| MLflow | `2.22.5` |
| pytest | `8.4.2` |
| Pydantic | `2.14.4` |
| PyYAML | `6.0.5` |
| Matplotlib | `3.11.2` |

## 2. Safe Non-Fitting Workflows

Always pass `-B` (no `.pyc` clutter) when running verification commands:

```powershell
# Run the allowlisted, tripwire-guarded Phase 12 non-fitting suite
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B E:\CKD_AGENT_LOOP\scripts\run_phase12_nonfitting_tests.py

# Run only the Phase 12 end-to-end non-fitting module (still safe under closed ledger)
E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -m pytest tests/test_m1_a24_phase12_e2e_nonfitting.py -q
```

**Do NOT run unrestricted `pytest` or `pytest tests/`.** The repository contains 74 test modules, many of which are historical suites that intentionally touch `data/datasets/train.csv`, fit estimators/preprocessors, or mutate historical ledger copies expecting earlier ceilings. See [TESTING_GUIDE.md](TESTING_GUIDE.md) for the complete classification.

## 3. Coding and Governance Conventions

1. **Fail closed:** Authorization, checksum, path-traversal, and schema checks must raise structured errors rather than fall back silently.
2. **Never bypass `ml/training_accounting.py`:** Predictive fit attempts are tracked in `runtime/phase8/assignment_fit_ledger.json` (currently `106 / 106 CLOSED`). Tests must use disposable `tmp_path` simulation ledgers only.
3. **Never write to `data/datasets/` or open actual datasets without explicit authorization.**
4. **Never commit runtime artifacts:** Do not stage `*.csv`, `*.joblib`, `mlruns/`, `artifacts/`, `runtime/phase8/`, `.env`, or `.venv/`.
5. **Preserve public error sanitization:** Never place raw host paths, tracebacks, or dataset rows in `IntegrationError.public_message` or `safe_context`.
6. **Keep PowerShell invocations clean:** When running multi-line Python snippets from PowerShell, prefer a single-quoted here-string piped to `python.exe -B -` (`@' ... '@ | E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -`) rather than nested escaped double quotes.

## 4. Key Entry Points

| Purpose | Module / Function |
|---|---|
| Load & validate config | `ml/config/loader.py` (`configs/ml/development.yaml`) |
| Build unfitted preprocessor | `ml/preprocessing.py::build_preprocessor` |
| Build grouped CV splits | `ml/cross_validation.py::build_grouped_cv_splits` |
| Build unfitted model pipeline | `ml/model_factory.py::build_model_pipeline` |
| Verify weighting policy | `ml/model_weighting.py::resolve_model_weighting` |
| Orchestrate training (gated) | `ml/training_pipeline.py::run_research_training` |
| Agent request adapter | `ml/integration/training_adapter.py::prepare_training_request`, `submit_training_request` |
| Artifact & MLflow inspection | `ml/integration/artifact_adapter.py`, `ml/integration/tracking_adapter.py` |
| Judge handover builder | `ml/integration/judge_adapter.py::build_judge_handover_package` |
