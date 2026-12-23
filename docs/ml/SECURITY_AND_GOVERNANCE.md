# Security and Governance

## 1. Trust Model
Member 1 operates under a **supervised local research trust model**. The controls prevent accidental unauthorized fitting, accidental dataset access, silent configuration drift, path traversal, corrupted artifact reload, and caller-fabricated genuine prediction provenance. Arbitrary malicious same-process introspection, monkeypatching trusted internals, and privileged host compromise remain outside scope (enterprise isolation was explicitly deferred).

## 2. Dataset Access Boundaries
- Actual datasets (`data/datasets/train.csv`, `validation.csv`, `train_optional_targets.csv`, restricted final evaluation) are **excluded** from Phase 12 access and Git tracking.
- Access requires explicit scoped authorization, fixed expected SHA-256 identity, and canonical path containment.

## 3. Predictive-Fit Accounting & Signing Authority
- Genuine ledger (`runtime/phase8/assignment_fit_ledger.json`) is closed at `106 / 106` (`40,413` B, `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`).
- Simulation ledgers are strictly isolated in disposable temp directories.
- Genuine prediction records are issued only inside controlled execution and HMAC-bound to execution context, fold identity, config fingerprints, reservation ID, and prediction values.

## 4. Structured Error Privacy
- `ml/integration/errors.py::IntegrationError` exposes only fixed public messages mapped from `IntegrationErrorCode` and allowlisted `safe_context` keys (`_SAFE_CONTEXT_KEYS`).
- Strings containing `\n`, `\r`, `\x00`, `\`, or `..` are stripped from safe context. Internal diagnostics and stack traces are never emitted publicly.

## 5. Publication Hygiene & `.gitignore` Audit Finding
- `.gitignore` excludes `.venv/`, `data/`, `datasets/`, `*.csv`, `*.parquet`, `*.zip`, `artifacts/`, `models/`, `*.joblib`, `*.pkl`, `*.pickle`, `*.ubj`, `mlruns/`, `mlartifacts/`, `mlflow.db`, `*.sqlite*`, `.env`, `*.pem`, `*.key`, `logs/`, `outputs/`, `*.log`.
- `git ls-files` audit (`341` tracked files) confirmed **zero** prohibited tracked datasets, artifacts, MLflow stores, credentials, or virtualenvs (only `7` intended config/manifest files under `runtime/development/`).
- **Important finding for Phase 13:** `runtime/phase8/` (containing `assignment_fit_ledger.json`) and untracked root `development.yaml` are **not** matched by `.gitignore`. They must be explicitly excluded before any future Git staging/publication (`PHASE13_GITHUB_PUBLICATION_NOT_AUTHORIZED_NOT_EXECUTED`).
