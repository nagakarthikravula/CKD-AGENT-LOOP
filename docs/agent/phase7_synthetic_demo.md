# Phase 7 Bounded Synthetic Optimization CLI Demonstration (`scripts/run_mock_optimization.py`)

Executed against `configs/agent_config.yaml` (`execution_mode: mock`) with isolated temporary SQLite databases (`campaigns.sqlite3` & `optuna_studies.sqlite3`).

## 1. Command Sequence
```powershell
python -B -m scripts.run_mock_optimization init --config configs/agent_config.yaml --campaign demo-optuna --registry-db <tmp>/campaigns.sqlite3 --study-db <tmp>/optuna_studies.sqlite3 --run-id run-demo-1
python -B -m scripts.run_mock_optimization step --config configs/agent_config.yaml --campaign demo-optuna --registry-db <tmp>/campaigns.sqlite3 --study-db <tmp>/optuna_studies.sqlite3 --run-id run-demo-1
python -B -m scripts.run_mock_optimization run --config configs/agent_config.yaml --campaign demo-optuna --registry-db <tmp>/campaigns.sqlite3 --study-db <tmp>/optuna_studies.sqlite3 --run-id run-demo-2 --max-steps 20
python -B -m scripts.run_mock_optimization status --config configs/agent_config.yaml --campaign demo-optuna --registry-db <tmp>/campaigns.sqlite3 --study-db <tmp>/optuna_studies.sqlite3 --run-id run-demo-3
python -B -m scripts.run_mock_optimization step --config configs/agent_config.yaml --campaign demo-optuna --registry-db <tmp>/campaigns.sqlite3 --study-db <tmp>/optuna_studies.sqlite3 --run-id run-demo-3
```

## 2. Observed Outcomes
- **`init`** (`run-demo-1`, exit `0`): Created campaign `demo-optuna` (`ACTIVE`) and study `ckd_v2_demo-optuna` (`MAXIMIZE`, `TPESampler`, `sampler_seed=42`, `startup_trials=5`, `startup_enqueued=true`, `search_space_digest=134992644b2abdc2e050742e6c4a0dfcc2d53878b3e026099fdc56066ab52d2a`).
- **`step`** (`run-demo-1`, exit `0`): Executed separate dummy baseline `exp-baseline-dummy-001` (`dummy_prior`, `optuna_trial_number=null`, `objective_value=0.5`, `judge_invocation_count=0`, `baseline_used=1`).
- **`run --max-steps 20`** (restarted session `run-demo-2`, exit `0`):
  - Executed `12` optimized trials (`t=0..11`):
    - `t=0` (`startup_coverage`, `logistic_regression`): `0.8797866666666667`
    - `t=1` (`startup_coverage`, `random_forest`): `0.8905813333333333`
    - `t=2` (`startup_coverage`, `xgboost`): `0.9018026666666666` (highest observed study statistic)
    - `t=3` (`optuna_tpe`, startup random draw #4, `random_forest`): `0.853504`
    - `t=4` (`optuna_tpe`, startup random draw #5, `logistic_regression`): `0.8584533333333333`
    - `t=5..9, 11` (`optuna_tpe` adaptive exploitation around `xgboost`): `0.8612693333333333`, `0.8676906666666667`, `0.8409173333333333`, `0.8964266666666667`, `0.895168`, `0.8859093333333333`
    - `t=10` (`optuna_tpe` exploration, `logistic_regression`): `0.775616`
  - Permanently closed optimization cleanly (`optimization_closed=true`, `close_reason="Optimized logical experiment budget (12) exhausted with no remaining retryable work"`, `total_reservations_used=13`).
- **`step` after closure** (`run-demo-3`, exit `0`): Returned `status="OPTIMIZATION_CLOSED"`, `trainer_invocation_count=0`, `judge_invocation_count=0` without calling `study.ask()`.

Restart/retry, pending-tell recovery without retraining, duplicate FAIL without slot consumption, and explicit reconciliation are additionally demonstrated end-to-end in `tests/agent/test_phase6_7_integration.py` and `tests/agent/test_optimization_recovery.py`.

> Note: `best_observed_auroc = 0.9018026666666666` (`exp-opt-xgb-t0002`) is a synthetic Optuna study statistic only — not an approved champion and not clinical evidence.
