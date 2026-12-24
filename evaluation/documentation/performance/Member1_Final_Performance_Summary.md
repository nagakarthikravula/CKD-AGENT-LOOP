# Member 1 Final Performance Summary

> **Evidence Status:** Preserved historical reported development results (Phases 9 & 10). **Zero** new training or metric recomputation executed here.
> **Dispositions:** `DEVELOPMENT_RESEARCH_FEASIBILITY_SUPPORTED_WITH_QUALIFICATIONS` | `M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE`

## 1. Five-Model Pooled Out-of-Fold Development Comparison (`V2 Dev`, `21,000` rows, `7,000` patients)

| Model | Phase | Role | AUROC | AUPRC (AP) | Accuracy | F1 | Balanced Acc | Brier | ECE | MCE | BSS |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dummy_prior` | P9 | Baseline (excluded) | `0.4997982272219701` | `0.25253575916700327` | — | — | — | `0.18880267715419502` | `0.0` | — | `0.0` |
| `egfr_only_logistic_regression` | P9 | Baseline (excluded) | `0.7520820698764352` | `0.47664743887831595` | — | — | — | `0.20368836768311563` | `0.20037803066332804` | — | `-0.078843` |
| `logistic_regression` | P10 repro | Primary | `0.7912530900209851` | `0.5503122064328347` | `0.7206190476190476` | `0.5565046488774662` | `0.7117664155816625` | `0.18654068743293506` | `0.18378632989212673` | `0.2584427748428321` | `+0.011981` |
| `random_forest` | P10 repro | Primary | `0.7998273581667982` | `0.5580110739460835` | `0.6595238095238095` | `0.5455123315535215` | `0.7089535168965185` | `0.18812617824609137` | `0.18913336266926153` | `0.28790648264368274` | `+0.003583` |
| `xgboost` | P10 repro | Primary | `0.8216255919944249` | `0.5828022921571407` | `0.7644761904761905` | `0.5781303309450699` | `0.7228880890706713` | `0.155572092749183` | `0.10557737494066602` | `0.16281851765951272` | `+0.176007` |

## 2. Landmark-Specific AUROC Breakdown (`Phase 10`)

| Model | Month 0 | Month 6 | Month 12 |
|---|---:|---:|---:|
| `logistic_regression` | `0.773373` | `0.797992` | `0.801869` |
| `random_forest` | `0.789464` | `0.804216` | `0.806062` |
| `xgboost` | `0.814246` | `0.822945` | `0.826539` |

## 3. Full-Development Refit Artifacts (`Phase 10` — Independently Unevaluated)
| Model | Size (B) | Refit Duration | Transformed Features | Production Eligible |
|---|---:|---:|---:|---|
| `logistic_regression` | `4,042` | `1.612` s | `42` | `false` |
| `random_forest` | `125,992` | `2.923` s | `42` | `false` |
| `xgboost` | `15,362` | `1.567` s | `42` | `false` |

## 4. Key Qualifications
- Simulated outcome target (`simulated_decline_5pct_12m`); **not** clinically validated patient outcomes.
- Patient-disjoint, non-chronological 5-fold CV; single fixed split and seed.
- Phase 10 reproduced M1-A20 aggregate metrics/CMs/fingerprints with `max_abs_diff = 0.000e+00`, but raw historical M1-A20 prediction arrays were unavailable (`M8-64`).
- No calibration fitting, no threshold tuning, no hyperparameter optimization, **no approved champion**.
