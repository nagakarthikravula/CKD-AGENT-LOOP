# Research Limitations and Qualifications

This pipeline is a **research development system**, not a clinically validated medical device or production deployment.

## 1. Simulated Outcome Semantics
- The target `simulated_decline_5pct_12m` represents a **simulated** eGFR decline of ≥5% over a 12-month horizon from each landmark (`prediction_month` ∈ `{0, 6, 12}`).
- The approved V2 development dataset (`data/datasets/train.csv`, `21,000` rows, `7,000` patients) is a project research dataset; results must **not** be presented as independently validated real-world clinical patient outcomes.

## 2. M8-64 Deterministic Repeat Qualification
- Phase 10 reproduced all 3 primary models across 5 canonical folds with **`max_abs_diff = 0.000e+00`** across all 11 pooled metrics, exact confusion matrices, and config/effective/fold fingerprints relative to M1-A20.
- Historical M1-A20 raw prediction arrays were not persisted, so the formal disposition remains:
  `M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE`.

## 3. Uncalibrated Probabilities & Fixed Thresholds
- No probability calibration fitting (Platt/isotonic) has been performed. Notice XGBoost has lower ECE (`0.105577`) than Logistic Regression (`0.183786`) and Random Forest (`0.189133`), which reflects class-weighting effects (`class_weight="balanced"` / `scale_pos_weight`).
- No threshold optimization or hyperparameter tuning has been performed.

## 4. Production Ineligibility & External Dependencies
- All `18/18` Phase 10 fitted pipeline artifacts carry `production_lineage_eligible: false`.
- Scientific baselines (`dummy_prior`, `egfr_only_logistic_regression`) are permanently excluded from optimization candidate selection.
- Official `validation.csv`, optional-target datasets, and restricted final evaluation datasets remain untouched and unauthorized.
- Live cross-member integration with Member 2 (Agent) and Member 3 (Judge) has **not** been executed; fixture compatibility tests do not substitute for live cross-member verification.
- Single fixed CV split (`v2-sgkf5-dev-1.0`) and single development configuration seed limit variance estimation across repeated random seeds.
