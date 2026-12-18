# Phase 4 Handover & Entry Prerequisites

> **Important**: A passing Phase 3 recommendation does **not** authorize Phase 4 execution. Phase 4 (Dataset Loader and Validator) requires separate explicit authorization after independent Member 1 review of Phase 3 evidence.

---

## 1. What Phase 3 Delivers to Phase 4

1. **Reproducible Python 3.11.9 Environment**:
   - `.venv` populated via `requirements-dev-lock.txt` (`numpy==2.4.6`, `pandas==2.3.3`, `scipy==1.17.1`, `scikit-learn==1.9.1`, `xgboost==3.2.0`, `joblib==1.6.0`, `pydantic==2.14.4`, `PyYAML==6.0.5`, `mlflow==2.22.5`, `pytest==8.4.2`).
   - Verified clean secondary environment reproduction (`pip check` exit `0`).
2. **Typed Development Configuration (`ml/config/` + `configs/ml/development.yaml`)**:
   - Verified `mean_hba1c` predictor inventory (37 predictors, rejecting `mean_hba1c_pct`).
   - Explicit metadata exclusions (`landmark_id`, `patient_id`, `prediction_month`, `split`) and target/future exclusions (`simulated_decline_*`, `future_egfr_change_12m`).
   - Development path policy (`resolve_development_dataset_path`) enforcing `data/datasets/train.csv` containment.

---

## 2. Mandatory Phase 4 Entry Prerequisites

Before implementing `ml/data_loader.py` and `ml/data_validator.py` in Phase 4:

1. **Explicit Member 1 Authorization**: Independent review and sign-off of `M1_Phase3_Acceptance_Report.md` and `M1_Phase3_Review_V1.zip`.
2. **Dataset Access Boundary (`M1-P2D-005`)**:
   - Phase 4 loader must enforce allowlisted `DEVELOPMENT_TRAINING` dataset reads (`train.csv` only) and never open `validation.csv` or `*_optional_targets.csv` without separate holdout authorization.
   - Address TOCTOU/hard-link checks at actual `open()` / read time (`O_NOFOLLOW` where supported, canonical SHA-256 verification before parsing).
3. **Canonical Dataset Fingerprint (`DEC-07`, `M1-P2D-005`)**:
   - Compute and bind the deterministic canonical dataset fingerprint for `train.csv` / V2 handover manifest (replacing Phase 3 `PENDING_PHASE4` marker).
4. **Source-Defined Feature Ordering (`M1-P2D-002`)**:
   - Phase 4 must extract `df[list(AUTHORIZED_V2_PREDICTORS)]` explicitly in source-verified order (`age_years` .. `visit_count`), preserving `mean_hba1c` and retaining `months_since_last_visit` in the 37-column input matrix.
5. **Strict Schema & Dtype Validation**:
   - Enforce exact 42-column schema, `int64` / `float64` / `sex in {"female", "male"}` domain checks, finite non-NaN non-missing invariants on required fields, and deterministic landmark structure (`{0, 6, 12}`).

---

## 3. Downstream Phases Remaining Gated

- **Phase 5 (`ml/preprocessing.py`, `ml/split_manager.py`)**: Fold-local `VarianceThreshold(0.0)` for constant `months_since_last_visit` (`M1-P2D-007`), `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` feasibility & `fold_fingerprint`, and shuffle policy sign-off.
- **Phase 6 (`ml/model_factory.py`)**: Reconcile `M1-P2D-003` (`bootstrap` RF, XGBoost fixed keys) and `M1-P3-001` (`scikit-learn==1.9.1` `LogisticRegression(penalty=...)` deprecation vs `l1_ratio`).
- **Phase 7 (`ml/evaluator.py`)**: Reconcile `M1-P2D-004` (`1e-6` tolerance, defined-fold counts, `ddof=0`, all-positive AP `1.0`).
- **Phase 8 / 10 (`ml/trainer.py`, `ml/artifacts.py`)**: Trusted `TrainingRuntimeContext`, atomic `attempt_NNN` vs `run_id/experiment_id` layout & MLflow experiment naming (`M1-P2D-006`).
- **Phase 9 / 11 / Gate A / Gate B**: Actual training, Shared V5 (`DEC-01`..`DEC-20`), `GOV-01..10` (`GOV-06` thresholds, `GOV-09` authority), `M2-A07`, `M3-A06`.
