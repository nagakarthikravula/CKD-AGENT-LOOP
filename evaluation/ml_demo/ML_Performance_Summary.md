# ML Performance Summary (Evaluation-Ready)

> **Source:** Authoritative Phase 9 (`five_model_comparison.json`) & Phase 10 (`M1_Phase10_Completion_Summary.json`, reproduced M1-A20 with `max_abs_diff = 0.000e+00`). **Historical development results only — NOT live inference or official validation.**
> **Note:** **AUROC is a ranking/discrimination metric across all thresholds — NOT classification accuracy.**

## 1. Pooled Out-of-Fold Development Metrics (`21,000` rows, `7,000` patients, threshold = `0.50`)

| Model | Role | AUROC | Avg. Prec. (AUPRC) | Precision | Recall | F1-Score | Specificity | Balanced Acc. | Accuracy | Brier Score | ECE |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Dummy Prior** | Baseline (excl.) | `0.4998` | `0.2525` | *Undefined* (`0/0`) | `0.0000` | `0.0000` | `1.0000` | `0.5000` | `0.7474` | `0.1888` | `0.0000` |
| **eGFR-only LR** | Baseline (excl.) | `0.7521` | `0.4766` | `0.4281` | `0.6833` | `0.5264` | `0.6915` | `0.6874` | `0.6894` | `0.2037` | `0.2004` |
| **Logistic Reg.** | Primary | `0.7913` | `0.5503` | `0.4645` | `0.6939` | `0.5565` | `0.7297` | `0.7118` | `0.7206` | `0.1865` | `0.1838` |
| **Random Forest** | Primary | `0.7998` | `0.5580` | `0.4115` | `0.8089` | `0.5455` | `0.6090` | `0.7090` | `0.6595` | `0.1881` | `0.1891` |
| **XGBoost** | Primary | **`0.8216`** | **`0.5828`** | **`0.5280`** | `0.6388` | **`0.5781`** | **`0.8069`** | **`0.7229`** | **`0.7645`** | **`0.1556`** | **`0.1056`** |

## 2. Pooled Confusion Matrices (`n = 21,000`: `5,305` pos / `15,695` neg)

| Model | TN | FP | FN | TP | Δ AUROC vs. eGFR-only LR | Δ AUPRC vs. eGFR-only LR | BSS vs. Dummy |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Dummy Prior** | `15,695` | `0` | `5,305` | `0` | `-0.2523` | `-0.2241` | `0.0000` |
| **eGFR-only LR** | `10,853` | `4,842` | `1,680` | `3,625` | `0.0000` | `0.0000` | `-0.0788` |
| **Logistic Reg.** | `11,452` | `4,243` | `1,624` | `3,681` | `+0.0392` | `+0.0737` | `+0.0120` |
| **Random Forest** | `9,559` | `6,136` | `1,014` | `4,291` | `+0.0477` | `+0.0814` | `+0.0036` |
| **XGBoost** | `12,665` | `3,030` | `1,916` | `3,389` | **`+0.0695`** | **`+0.1062`** | **`+0.1760`** |

## 3. Landmark AUROC Breakdown (Months `0`, `6`, `12`)
| Model | Month 0 | Month 6 | Month 12 |
|---|---:|---:|---:|
| **Logistic Regression** | `0.7734` | `0.7980` | `0.8019` |
| **Random Forest** | `0.7895` | `0.8042` | `0.8061` |
| **XGBoost** | `0.8142` | `0.8229` | `0.8265` |

## 4. Key Takeaways for Evaluators
- **Dummy Prior achieves `74.7%` accuracy** solely by predicting negative for everyone — proving why accuracy alone misleads on imbalanced data (`25.26%` positive prevalence) and why `AUROC` / `AUPRC` / `Balanced Accuracy` / `Brier` matter.
- **All 3 primary models beat both baselines**; **Random Forest** achieves the highest recall (`0.8089`, fewest FN = `1,014`), while **XGBoost** leads ranking (`0.8216` AUROC), precision (`0.5280`), F1 (`0.5781`), specificity (`0.8069`), and probability error (`0.1556` Brier).
- **No champion selected** — selection, official validation, and calibration fitting remain separate governed stages.
