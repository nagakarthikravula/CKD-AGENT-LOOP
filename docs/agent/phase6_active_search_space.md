# Phase 6 Active Search Space Specification (`agent/search_space.py`)

Derived directly from authoritative V4 `shared.hyperparameters.INITIAL_AGENT_SEARCH_SPACE` and `validate_initial_agent_search_parameters(..., require_complete=True)` (`ACTIVE_SEARCH_SPACE_VERSION = "1.0.0"`).

## 1. Model Partitioning
- **Baseline (outside Optuna study)**: `dummy_prior` (`{"strategy": "prior"}`).
- **Optimized Study Models (`model_type` categorical)**: `logistic_regression`, `random_forest`, `xgboost`.

## 2. Active Conditional Optuna Search Space

| Family | Optuna Parameter | Canonical Key | Distribution / Domain | Excluded Fixed / Trusted Settings |
| --- | --- | --- | --- | --- |
| `logistic_regression` | `lr_C` | `C` | float `[0.01, 10.0]`, `log=True` | `solver="liblinear"`, `max_iter=2000`, `random_state=42` |
| `logistic_regression` | `lr_penalty` | `penalty` | categorical `("l1", "l2")` | (`elasticnet` / `l1_ratio` excluded) |
| `logistic_regression` | `lr_class_weight` | `class_weight` | categorical `(None, "balanced")` | — |
| `random_forest` | `rf_n_estimators` | `n_estimators` | int `100..250`, `step=50` | `random_state=42`, `bootstrap=True`, `n_jobs=trusted` |
| `random_forest` | `rf_max_depth` | `max_depth` | categorical `(4, 8, 12, 16)` | — |
| `random_forest` | `rf_min_samples_split` | `min_samples_split` | int `2..12` | — |
| `random_forest` | `rf_min_samples_leaf` | `min_samples_leaf` | int `1..5` | — |
| `random_forest` | `rf_max_features` | `max_features` | categorical `("sqrt", 0.5)` | — |
| `random_forest` | `rf_class_weight` | `class_weight` | categorical `(None, "balanced", "balanced_subsample")` | — |
| `xgboost` | `xgb_n_estimators` | `n_estimators` | int `100..250`, `step=50` | `random_state=42`, `n_jobs=trusted`, `tree_method="hist"`, `eval_metric="logloss"`, `objective="binary:logistic"`, `device="cpu"`, `gamma=0`, `reg_alpha=0` |
| `xgboost` | `xgb_max_depth` | `max_depth` | int `2..5` | — |
| `xgboost` | `xgb_learning_rate` | `learning_rate` | float `[0.02, 0.2]`, `log=True` | — |
| `xgboost` | `xgb_subsample` | `subsample` | float `[0.7, 1.0]` | — |
| `xgboost` | `xgb_colsample_bytree` | `colsample_bytree` | float `[0.7, 1.0]` | — |
| `xgboost` | `xgb_min_child_weight` | `min_child_weight` | float `[1.0, 5.0]` (matches V4 `int_or_float` finite `[1.0, 5.0]`) | — |
| `xgboost` | `xgb_reg_lambda` | `reg_lambda` | float `[0.1, 5.0]`, `log=True` | — |
| `xgboost` | `xgb_scale_pos_weight` | `scale_pos_weight` | categorical `(1, 2, 3)` | — |

## 3. Startup Coverage Configurations (`STARTUP_TRIAL_CONFIGS`)
Enqueued once per campaign study in order:
1. `logistic_regression`: `{"C": 1.0, "penalty": "l2", "class_weight": None}`
2. `random_forest`: `{"n_estimators": 150, "max_depth": 8, "min_samples_split": 4, "min_samples_leaf": 2, "max_features": "sqrt", "class_weight": None}`
3. `xgboost`: `{"n_estimators": 150, "max_depth": 3, "learning_rate": 0.1, "subsample": 0.85, "colsample_bytree": 0.85, "min_child_weight": 1.0, "reg_lambda": 1.0, "scale_pos_weight": 1}`

Note: Fixed `gamma=0`, `reg_alpha=0`, `solver="liblinear"`, `max_iter=2000`, `random_state=42`, and `n_jobs` are **excluded** from `ExperimentRequest` by V4 `validate_agent_hyperparameters()` and resolved by the Trainer side only.
