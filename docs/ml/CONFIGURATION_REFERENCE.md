# Configuration Reference

## 1. Authoritative Configuration File

| File | Size | SHA-256 | Status |
|---|---:|---|---|
| `configs/ml/development.yaml` | `10,472` B | `612d9f33dda28fe98e46508a67cdffa584f2696fa401e4723e494dc44493eed2` | **Authoritative active development config** |
| `development.yaml` (repo root) | `10,863` B | `6f28c4a672d3f3599f26e851d2ce18b9780b71e7c7903344246a319786f51809` | Untracked root copy (not authoritative; do not substitute for `configs/ml/development.yaml`) |

See historical design context in [phase3/configuration_architecture.md](phase3/configuration_architecture.md).

## 2. Configuration Subsystem (`ml/config/`)

| Module | Responsibility |
|---|---|
| `ml/config/schemas.py` | Strict Pydantic configuration schemas (no extra unknown fields) |
| `ml/config/loader.py` | Safe YAML loader, validation, and canonical config fingerprinting |
| `ml/config/path_policy.py` | Path allowlist enforcement preventing traversal outside approved roots |
| `ml/config/errors.py` | Sanitized configuration exception hierarchy |
| `ml/config/__init__.py` | Public package re-exports |

## 3. Effective Configuration Verification

Member 1 distinguishes three configuration layers during execution (remediated in M1-A15 / M1-A16 and verified in Phase 10):

1. **Requested configuration:** Hyperparameters and policy settings requested for the run (validated against `ml/model_configuration.py` active domains).
2. **Fold-resolved configuration:** Configuration resolved with fold-specific training-partition quantities (notably XGBoost `scale_pos_weight = n_neg / n_pos` computed strictly on the training fold). Recomputed independently via `ml/model_factory.py::compute_independent_fold_resolved_fingerprint`.
3. **Effective live configuration:** Live parameters inspected from the constructed scikit-learn/XGBoost pipeline and preprocessor via `ml/model_factory.py::verify_effective_pipeline_configuration` before and after fitting.

## 4. Source Contract Identities (Historical Phase 5 Baseline)

| Contract | Expected SHA-256 |
|---|---|
| Development configuration (`configs/ml/development.yaml`) | `612d9f33dda28fe98e46508a67cdffa584f2696fa401e4723e494dc44493eed2` |
| Data dictionary | `0ca04b1b95d957d113ed516325aaa1cbf9e28229f4825b12bd82fb43065127d4` |
| Feature schema | `6e94d7224a434ef8e10ff0f6058842e1788f0a197d83481c5e346b3df0c3b179` |
| Target specification | `168ebcac8b0d6da9d7e0238b2ed23486074faa106e28bb8b8596f8d08c43f5a6` |

## 5. Active vs. Deferred Controls

- **Active & enforced:** 3 approved model families (`logistic_regression`, `random_forest`, `xgboost`), `v2-sgkf5-dev-1.0` grouped CV, CPU-only sequential execution, zero automatic retries, closed genuine fit budget (`106 / 106`).
- **Deferred / inactive:** Hyperparameter optimization, threshold tuning, probability calibration fitting, early stopping experiments, champion selection, production deployment, remote MLflow server, and live Member 2/Member 3 orchestration.
