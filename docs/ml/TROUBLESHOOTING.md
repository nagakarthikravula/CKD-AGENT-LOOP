# Troubleshooting Guide

Actual issues diagnosed and resolved across Phases 9–12, plus common operational pitfalls.

## 1. `RuntimeError: Could not determine home directory` (MLflow 2.22.5)
- **Cause:** Hardened subprocess environments on Windows strip `USERPROFILE` and `HOME`, causing `Path.home()` inside MLflow `2.22.5` to fail.
- **Fix (Phase 10):** Point controlled MLflow subprocesses to the isolated local directory `runtime/mlflow_local_home` inside `ml/phase10_mlflow.py` / `ml/phase10_worker.py`. Zero predictive fits were wasted on this preflight failure.

## 2. `derive_binary_predictions_from_probabilities` keyword mismatch
- **Cause (Phase 9 `dummy_prior` fold 0):** Called with `threshold=` instead of `decision_threshold=` after the estimator fit succeeded, leaving a consumed post-fit reservation (`cmp_m1a21_p9__trial_p9_dummy_prior__principal__fold0`).
- **Fix:** Always pass `decision_threshold=`. The original reservation and failure JSON remain preserved; the replacement ran under explicit `M1-A21-R01-DUMMY-FOLD0-REPLACEMENT-01` (`87 -> 88`).

## 3. `resolve_model_weighting` requires keyword-only arguments
- **Cause (Phase 10 preflight):** Passing positional arguments fails signature validation.
- **Fix:** Always call `resolve_model_weighting(..., policy=..., scale_pos_weight_choice=...)`. Caught by zero-fit preflight (0 fits wasted).

## 4. Phase 10 worker result dict keys
- **Cause:** `ml/phase10_worker.py` initially accessed `oof_evaluation` / `cv_aggregation` instead of `pooled_oof_evaluation` / `grouped_cv_aggregation` after Logistic Regression folds `0..4` had completed.
- **Fix:** Corrected keys and reloaded LR folds `0..4` zero-fit (`max_abs_diff = 0.0`) before executing the remaining 13 fits.

## 5. `AUTHORIZATION_CLOSED` / `PREDICTIVE_BUDGET_EXHAUSTED` from `ml/integration/`
- **Cause:** Expected fail-closed behavior because `runtime/phase8/assignment_fit_ledger.json` is closed at `106 / 106` (`0` remaining).
- **Action:** Do **not** modify or reset the genuine ledger. Use isolated disposable simulation ledgers under `tmp_path` for testing accounting logic.

## 6. `BASELINE_CANDIDATE_PROHIBITED`
- **Cause:** `dummy_prior` or `egfr_only_logistic_regression` was submitted as an optimization candidate.
- **Action:** Only `logistic_regression`, `random_forest`, and `xgboost` are valid primary candidates.

## 7. PowerShell quoting errors with `python -c`
- **Cause:** Nested double quotes inside PowerShell f-strings passed to `python -c` break parsing.
- **Fix:** Pipe a single-quoted here-string directly:
  ```powershell
  @'
  import json
  print(json.dumps({"ok": True}))
  '@ | E:\CKD_AGENT_LOOP\.venv\Scripts\python.exe -B -
  ```

## 8. `StandardScaler.fit` blocked by Phase 12 runner
- **Cause:** `tests/test_m1_a22_phase10_controls.py::test_trusted_loader_denies_untrusted_traversal_checksum_size_and_deps` fits a 3-row `StandardScaler`.
- **Fix:** The allowlisted runner explicitly deselects this node to guarantee `preprocessing_fits == 0`.
