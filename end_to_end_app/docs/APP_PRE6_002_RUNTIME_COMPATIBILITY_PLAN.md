# APP-PRE6-002 Runtime Compatibility Plan

## 1. Environment Comparison

- **Application (`post_judge_app`):** Python `3.12.0`, FastAPI `0.168.1`, Pydantic `2.14.4`, SQLAlchemy `2.1.10`.
- **ML Pipeline (`feature/1-ml-pipeline`):** Python `3.11.9`, `numpy>=2.4.6`, `pandas>=2.3.3`, `scipy>=1.17.1`, `scikit-learn>=1.9.1`, `xgboost>=3.2.0`, `joblib>=1.6.0`, `mlflow>=2.22.5`.

## 2. Deployment Alternatives

| Option | Isolation & Reproducibility | Risk | Recommendation |
|---|---|---|---|
| **A. Direct in-process inference** | Shares Python 3.12 process with FastAPI | Python `3.11` -> `3.12` pickle/joblib skew; ML deps inside web container | Fallback only if golden vectors pass on 3.12 |
| **B. Isolated Python 3.11.9 inference service (Recommended)** | Exact `3.11.9` + `requirements-lock.txt` in separate process; no MLflow/Optuna/Agent/Judge | Slight local IPC overhead | **Recommended** for clean separation & exact reproducibility |
| **C. Subprocess CLI runner** | High process startup latency per assessment | Slow cold-start on `xgboost`/`sklearn` import | Not recommended for interactive UI |

*Note:* Upstream ML dependencies are **not** installed into `post_judge_app/.venv` during APP-PRE6-002.
