# Metrics Reference and Historical Results

## 1. Metrics Engine

- `ml/metrics.py` — strict binary classification, probability, and calibration metrics (AUROC, AUPRC, Accuracy, Precision, Recall, F1, Balanced Accuracy, Brier score, Brier Skill Score, ECE, MCE, confusion matrix).
- `ml/metric_validation.py` — strict input checks for finite probabilities in `[0, 1]`, aligned lengths, binary labels `{0, 1}`, and `decision_threshold=` validation.
- `ml/metric_aggregation.py` — fold-level aggregation and pooled exact out-of-fold (OOF) metric computation.
- Undefined metrics (e.g., `dummy_prior` precision when zero positive predictions are emitted) are explicitly returned as `None`, never coerced to `0.0`.

## 2. Historical 5-Model Full-Precision Pooled OOF Results

Preserved read-only from accepted Phase 9 (`M1-A21-R01`) and Phase 10 (`M1-A22`) evidence. **No predictive fitting or metric recomputation on actual data occurred in Phase 12.**

| Model | Phase | AUROC | AUPRC | Accuracy | F1 | Balanced Acc | Brier | ECE | MCE | BSS |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dummy_prior` (baseline) | P9 | `0.4997982272219701` | `0.25253575916700327` | — | — | — | `0.18880267715419502` | `0.0` | — | `0.0` |
| `egfr_only_logistic_regression` (baseline) | P9 | `0.7520820698764352` | `0.47664743887831595` | — | — | — | `0.20368836768311563` | `0.20037803066332804` | — | `-0.078843` |
| `logistic_regression` | P10 repro | `0.7912530900209851` | `0.5503122064328347` | `0.7206190476190476` | `0.5565046488774662` | `0.7117664155816625` | `0.18654068743293506` | `0.18378632989212673` | `0.2584427748428321` | `+0.011981` |
| `random_forest` | P10 repro | `0.7998273581667982` | `0.5580110739460835` | `0.6595238095238095` | `0.5455123315535215` | `0.7089535168965185` | `0.18812617824609137` | `0.18913336266926153` | `0.28790648264368274` | `+0.003583` |
| `xgboost` | P10 repro | `0.8216255919944249` | `0.5828022921571407` | `0.7644761904761905` | `0.5781303309450699` | `0.7228880890706713` | `0.155572092749183` | `0.10557737494066602` | `0.16281851765951272` | `+0.176007` |

## 3. Landmark-Specific AUROC Breakdown (Phase 10)

| Model | Month 0 | Month 6 | Month 12 |
|---|---:|---:|---:|
| `logistic_regression` | `0.773373` | `0.797992` | `0.801869` |
| `random_forest` | `0.789464` | `0.804216` | `0.806062` |
| `xgboost` | `0.814246` | `0.822945` | `0.826539` |

## 4. M8-64 Deterministic Repeat Qualification

Phase 10 (`M1-A22`) reproduced all 3 primary models across 5 canonical folds with **`max_abs_diff = 0.000e+00`** across all 11 pooled metrics, exact confusion matrices, and config/effective/fold fingerprints relative to M1-A20. Because historical M1-A20 raw prediction arrays were not persisted, the formal disposition remains:

> `M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE`

Do **not** claim exact historical prediction-level reproduction, and do **not** run extra training to close M8-64.
