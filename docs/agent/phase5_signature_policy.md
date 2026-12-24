# Phase 5 Deterministic Scientific Signature Policy

Defined in `agent/signatures.py`.

## 1. Purpose

`compute_experiment_signature()` produces a deterministic 64-character lowercase SHA-256 digest used for cross-session campaign duplicate detection (`logical_experiments.experiment_signature` and `duplicate_proposals.proposal_signature`).

## 2. Included & Excluded Fields

**Included in canonical payload:**
- `model_type`
- Canonicalized complete active search hyperparameters (`canonicalize_active_hyperparameters`)
- `dataset_version`
- `feature_schema_version`
- `dataset_fingerprint`
- `split_manifest_id`
- `feature_bundle`
- `preprocessing_profile`
- `calibration_method`
- `decision_threshold` (`float`)
- `random_seed`
- `cv_folds`
- `evaluation_protocol_version`
- `training_protocol_version`

**Explicitly excluded:**
- `campaign_id`
- `run_id`
- `experiment_id`
- `attempt`
- `optuna_trial_number`
- `parent_mlflow_run_id`
- Creation/execution timestamps
- Python `hash()` (never used; `json.dumps(..., sort_keys=True, separators=(",", ":"), allow_nan=False)` + `hashlib.sha256` guarantees cross-process determinism regardless of `PYTHONHASHSEED`)

## 3. Canonical Normalization Rules

- Validated first via `validate_initial_agent_search_parameters(model_type, hyperparameters, require_complete=True)`.
- `dummy_prior`: empty `{}` and `{"strategy": "prior"}` both canonicalize to `{"strategy": "prior"}`.
- Integer-domain dimensions (`n_estimators`, `max_depth`, `min_samples_split`, `min_samples_leaf`, `scale_pos_weight`): integral floats/ints normalize to strict `int`.
- Continuous float dimensions (`C`, `learning_rate`, `subsample`, `colsample_bytree`, `min_child_weight`, `reg_lambda`): normalize to full IEEE-754 `float` (including `-0.0 -> 0.0`) without rounding distinct floats such as `0.1` vs `0.100001`.
- `max_features`: `"sqrt"` preserved as `str`; `0.5` normalized to `float(0.5)`.
- Dict key insertion order has zero effect because keys are explicitly sorted.
