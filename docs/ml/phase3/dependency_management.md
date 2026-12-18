# Phase 3 Dependency Management & Cross-Member Compatibility

> **Status**: Development-only dependency lock established for Windows Python 3.11.9 (`win_amd64`). Authoritative shared migration (`shared/`) remains unapproved (`DEC-01`..`DEC-20` pending).

---

## 1. Dependency Specification and Lockfiles

| File | Role | Package Count | Hash-Verified |
|---|---|---:|---|
| `requirements.in` | Direct runtime ML dependencies | 9 | N/A (input spec) |
| `requirements-dev.in` | Direct runtime + verification dependencies | 10 (`-r requirements.in` + `pytest`) | N/A (input spec) |
| `requirements-lock.txt` | Pinned runtime binary wheel lockfile | 76 (9 direct + 67 transitive) | Yes (`--hash=sha256:...`) |
| `requirements-dev-lock.txt` | Pinned dev/test binary wheel lockfile | 81 (10 direct + 71 transitive) | Yes (`--hash=sha256:...`) |

### 1.1 Lockfile Generation Procedure

1. Resolve compatible Windows `win_amd64` / `py3-none-any` wheels on Python 3.11.9 using `pip install --dry-run --only-binary=:all: --ignore-installed --report <report.json> -r <in_file>`.
2. Extract exact resolved package names, versions, wheel filenames, and SHA-256 digests from `download_info.archive_info.hashes.sha256`.
3. Emit deterministic lockfiles separating direct dependencies from transitive dependencies, without machine-specific paths, editable installs, or credentials.

**Platform Scope Note**: The SHA-256 hashes in `requirements-lock.txt` and `requirements-dev-lock.txt` correspond to Windows `win_amd64` and universal `py3-none-any` wheels on CPython 3.11.9. Cross-platform Linux/macOS lock compatibility is **not** claimed unless separately resolved and tested on those platforms.

---

## 2. Direct Dependency Inventory & Cross-Member Version Matrix

| Package | Purpose | Member 2 Historical Lock | Member 1 Selected | Alignment Status |
|---|---|---|---|---|
| `numpy` | Numerical operations | `2.4.6` | `2.4.6` | Exact match |
| `pandas` | Dataset loading & manipulation | `2.3.3` | `2.3.3` | Exact match |
| `scipy` | Scientific computation | `1.17.1` | `1.17.1` | Exact match |
| `scikit-learn` | Preprocessing, grouped CV, models, metrics | `1.9.1` | `1.9.1` | Exact match |
| `xgboost` | Gradient-boosted candidate models (CPU) | *Omitted* | `3.2.0` | Added by M1 (`REQ-MODEL-ALLOWLIST`) |
| `joblib` | Future pipeline serialization | `1.6.0` | `1.6.0` | Exact match |
| `pydantic` | Typed config & provisional contracts | `2.14.4` | `2.14.4` | Exact match |
| `PyYAML` | Safe YAML configuration parsing | `6.0.5` | `6.0.5` | Exact match |
| `mlflow` | Future experiment tracking | `2.22.5` | `2.22.5` | Exact match |
| `pytest` | Development verification | `8.4.2` | `8.4.2` | Exact match |

Key transitive dependencies also align cleanly with Member 2's lockfile: `pyarrow==19.0.1`, `SQLAlchemy==2.1.10`, `packaging==24.2`, `pydantic_core==2.50.5`. Unnecessary frameworks (`optuna`, `fastapi`, `streamlit`, `langchain`, `llamaindex`) were **not** added to Member 1 direct or transitive dependencies (`optuna` is absent from `.venv`).

---

## 3. Compatibility Findings Requiring Future Coordination

1. **`xgboost==3.2.0` Addition (`REQ-MODEL-ALLOWLIST`)**: Member 2's historical `requirements-agent-lock.txt` omitted `xgboost`. Member 1 verified `xgboost==3.2.0` Windows `win_amd64` wheel installation, `XGBClassifier` API availability, and CPU configuration (`device="cpu"`, `tree_method="hist"`). Member 2 does not directly instantiate `XGBClassifier` (Agent dispatches requests to M1), but cross-member runtime containers for Phase 11 integration must include `xgboost==3.2.0`.
2. **`scikit-learn==1.9.1` `LogisticRegression(penalty=...)` Deprecation (`M1-P3-001`)**: Inspection of `sklearn.linear_model.LogisticRegression.__init__` in `1.9.1` confirms `penalty` was deprecated in `1.8` (scheduled for removal in `1.10`) in favor of `l1_ratio` (`0.0` for L2, `1.0` for L1). While `penalty="l1"` / `"l2"` remain functional in `1.9.1`, `ml/contracts_proposal.py` currently forbids `l1_ratio` unless `penalty == "elasticnet"`. Phase 6 (`ModelFactory`) and Shared V5 reconciliation must handle this cleanly before upgrading past `scikit-learn 1.9.x`.
3. **`mlflow==2.22.5` + `pydantic==2.14.4` Deprecation Warnings**: Importing `mlflow` emits two upstream Pydantic V2 deprecation warnings (`mlflow/utils/pydantic_utils.py:33` and `mlflow/gateway/config.py:454`). These do not break current behavior under Pydantic 2.14.4, but block uncoordinated upgrades to Pydantic 3.x.
4. **Provisional Model & Protocol Alignment (`M1-P2D-003`, `M1-P2D-006`)**: Active search domains (`bootstrap` for RF; `gamma`, `tree_method`, `eval_metric`, `objective`, `device` for XGBoost) and MLflow experiment naming (`CKD_AGENT_LOOP_V2` vs `ckd-agent-loop-v2-dev` vs `ckd_agent_loop_v2_dev`) remain provisional until Phase 6/8/10 and Shared V5 sign-off.
