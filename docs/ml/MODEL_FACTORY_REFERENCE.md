# Model Factory and Weighting Reference

## 1. Approved Primary Model Families (`ml/model_factory.py`)

Only three primary model families are approved for development training and integration candidate references:

| Model Family | Estimator | Weighting Strategy | Full-Dev Artifact Size (Phase 10) | Full-Dev Refit Time (Phase 10) |
|---|---|---|---:|---:|
| `logistic_regression` | scikit-learn `LogisticRegression` | `class_weight="balanced"` (active dev policy) | `4,042` B | `1.612` s |
| `random_forest` | scikit-learn `RandomForestClassifier` | `class_weight="balanced"` (active dev policy) | `125,992` B | `2.923` s |
| `xgboost` | XGBoost `XGBClassifier` | Fold-computed `scale_pos_weight` | `15,362` B | `1.567` s |

### Public Factory API
- `build_estimator(...)` — constructs an unfitted estimator validated against `ml/model_configuration.py`.
- `build_model_pipeline(...)` — returns a `ModelPipelineBundle` pairing the approved unfitted preprocessor and estimator.
- `assert_estimator_unfitted(...)` — verifies no fitted attributes exist prior to authorized execution.
- `compute_independent_fold_resolved_fingerprint(...)` — independently recomputes fold-resolved configuration fingerprint including fold-specific imbalance weights.
- `verify_estimator_interface_compatibility(...)` — verifies `predict` / `predict_proba` interface contracts without fitting.
- `verify_effective_pipeline_configuration(...)` — verifies live estimator and preprocessor hyperparameters match the resolved configuration.

## 2. Class Imbalance Weighting (`ml/model_weighting.py`)

- `resolve_model_weighting(...)` enforces keyword-only arguments `policy=` and `scale_pos_weight_choice=` and validates compatibility via `get_weighting_compatibility_table()`.
- `compute_training_fold_scale_pos_weight(...)` computes imbalance weighting **strictly on the training fold labels** after `validate_binary_training_labels_for_weighting(...)`.
- See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for the historical Phase 10 preflight catch regarding keyword-only arguments.

## 3. Excluded Scientific Baselines (`ml/phase9_baselines.py`)

Two scientific baselines were executed once during Phase 9 (`M1-A21` / `M1-A21-R01`):
- `dummy_prior` (`DummyClassifier(strategy="prior")`)
- `egfr_only_logistic_regression` (single-feature `latest_egfr` `LogisticRegression`)

Both are **permanently excluded** from primary optimization candidate selection and integration submission (`EXCLUDED_BASELINE_MODELS` in `ml/integration/schemas.py`). Submitting either raises `IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED`.
