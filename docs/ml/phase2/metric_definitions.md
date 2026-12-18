# Standardized Metric Definitions & Calibration Protocol (Phase 2)

All metrics are defined for binary classification of `simulated_decline_5pct_12m` with **positive class = `1`** and **negative class = `0`**.

- **Primary Candidate Ranking Metric (Proposed)**: **AUROC** (subject to team approval and Member 3's Judge eligibility gates; Member 1 does **not** define Judge acceptance thresholds).
- **Default Decision Threshold**: **`0.5`** (proposed default; threshold selection must never use Member 3's restricted final evaluation dataset).
- **Undefined Metric Policy**: Undefined metrics (e.g., AUROC on a single-class slice, Precision when `TP + FP = 0`) **must** be emitted as `null` (`None`) with a non-empty entry in `MetricsReport.undefined_metric_reasons`. They **must never** silently become `0.0`, `NaN`, or `Infinity`.

---

## 1. Metric Dictionary

### 1.1 Probability Ranking & Calibration Metrics (Inputs: `y_true`, `y_prob = P(y=1 | x)`)

| Metric | Definition & Formula | Expected Range | Optimization Direction | Undefined Cases | Cross-Fold Aggregation |
|---|---|---|---|---|---|
| **AUROC** (`auroc`) | Area under the Receiver Operating Characteristic curve (`TPR` vs. `FPR` across thresholds); probability a random positive ranks above a random negative | `[0.0, 1.0]` (0.5 = random) | Maximize | Fewer than 2 distinct classes in `y_true` (all `0` or all `1`) | Primary: **Pooled OOF** across all 21,000 training rows; Secondary: fold mean ± std |
| **Average Precision** (`average_precision`) | Weighted mean of precisions at each threshold, weighted by recall increase: $\sum_n (R_n - R_{n-1}) P_n$ (`sklearn.metrics.average_precision_score`) | `[0.0, 1.0]` (baseline $\approx$ prevalence `0.2526`) | Maximize | Zero positive samples in `y_true` (`TP + FN = 0`) | Primary: **Pooled OOF**; Secondary: fold mean ± std |
| **Brier Score** (`brier_score`) | Mean squared error of predicted probabilities: $\frac{1}{N}\sum_{i=1}^N (p_i - y_i)^2$ | `[0.0, 1.0]` (0.0 = perfect) | Minimize | Empty evaluation slice (`N = 0`) | Primary: **Pooled OOF**; Secondary: fold mean ± std |

#### Important Semantic Distinction: `average_precision` vs. Trapezoidal `AUPRC`
- `data/README.md` mentions `AUPRC`, while `MetricsReport` uses `average_precision` (`sklearn.metrics.average_precision_score`, step-function precision-recall integration without linear interpolation).
- Trapezoidal `auc(recall, precision)` can differ noticeably from `average_precision_score` when recall ties exist.
- **Team Agreement Item**: Confirm whether `average_precision` is the canonical implementation for all 3 members (recommended) and rename/alias consistently if `auprc` is used by Members 2 or 3.

### 1.2 Thresholded Classification Metrics (Inputs: `y_true`, $\hat{y}_i = \mathbb{I}[p_i \ge \tau]$, default $\tau = 0.5$)

| Metric | Definition & Formula | Expected Range | Optimization Direction | Undefined Cases | Cross-Fold Aggregation |
|---|---|---|---|---|---|
| **Confusion Matrix** (`confusion_matrix`) | Counts `{tn, fp, fn, tp}` where `tp + fn = positive_count`, `tn + fp = negative_count`, total `= sample_count` | Non-negative ints | Maximize `tp, tn`; minimize `fp, fn` | Empty slice (`N = 0`) | Pooled OOF sum of fold confusion matrices equals OOF confusion matrix |
| **Accuracy** (`accuracy`) | $\frac{TP + TN}{TP + TN + FP + FN}$ | `[0.0, 1.0]` | Maximize | `N = 0` | Pooled OOF (plus fold mean ± std) |
| **Precision** (`precision`) | $\frac{TP}{TP + FP}$ (Positive Predictive Value) | `[0.0, 1.0]` | Maximize | Zero predicted positives (`TP + FP = 0`, e.g., `DummyClassifier(strategy="prior")` at threshold `0.5`!) | Pooled OOF; note `DummyClassifier` at $\tau=0.5$ yields `TP+FP=0` -> `precision=None` (`undefined_metric_reasons["precision"]`) |
| **Recall** (`recall`) | $\frac{TP}{TP + FN}$ (Sensitivity / TPR) | `[0.0, 1.0]` | Maximize | Zero actual positives (`TP + FN = 0`) | Pooled OOF (plus fold mean ± std) |
| **F1 Score** (`f1`) | $\frac{2 \cdot \text{Precision} \cdot \text{Recall}}{\text{Precision} + \text{Recall}} = \frac{2TP}{2TP + FP + FN}$ | `[0.0, 1.0]` | Maximize | Zero denominator (`2TP + FP + FN = 0`) | Pooled OOF (plus fold mean ± std) |
| **Specificity** (`specificity`) | $\frac{TN}{TN + FP}$ (True Negative Rate) | `[0.0, 1.0]` | Maximize | Zero actual negatives (`TN + FP = 0`) | Pooled OOF (plus fold mean ± std) |

### 1.3 Calibration Diagnostics (`calibration_summary`)
- **Metrics**:
  - **Expected Calibration Error (ECE)**: Weighted average across $B$ equal-width probability bins (proposed $B=10$) of $|\text{acc}(B_b) - \text{conf}(B_b)|$, range `[0.0, 1.0]`, minimize.
  - **Maximum Calibration Error (MCE)**: $\max_b |\text{acc}(B_b) - \text{conf}(B_b)|$ over non-empty bins, range `[0.0, 1.0]`, minimize.
  - **Calibration Slope & Intercept**: Logistic recalibration fit $\text{logit}(P(y=1)) = a + b \cdot \text{logit}(\hat{p})$ (clipped away from `{0, 1}`), ideal slope $b = 1.0$, intercept $a = 0.0$; `None` if all predictions are constant (e.g., `DummyClassifier`) or single-class.

---

## 2. Pooled OOF vs. Fold-Averaged vs. Holdout Metrics

These evaluation scopes are tracked separately and **must never be interchanged**:
1. **`development_cv_oof` (`MetricsReport`)**: Pooled out-of-fold predictions across all $K=5$ patient-disjoint training folds (`sample_count = 21,000`). Supports exact confusion-matrix-derived consistency invariants (`accuracy`, `precision`, `recall`, `specificity`, `f1`).
2. **`development_cv_fold` (`MetricsReport`)**: Individual fold metrics (`fold_index` $0..4$) stored in `metrics.json` for dispersion inspection. Each fold has its own exact confusion matrix.
3. **`FoldSummaryMetrics` (mean ± std across folds)**: Fold-averaged summary ratios (`auroc_mean`, `auroc_std`, etc.) stored separately from `MetricsReport`. Pooled confusion-matrix invariants **must not** be applied to fold-averaged ratios.
4. **`official_validation_holdout` (`MetricsReport`)**: Predictions from the final development pipeline (fitted on `train.csv`) scored on `validation.csv` (`sample_count = 4,500`), only when authorized by team validation-access policy.

---

## 3. Leakage-Free Calibration Methodology

1. **Candidate Calibration (`calibration_method` in `ExperimentRequest`)**:
   - `none`: Raw estimator probabilities (`predict_proba`).
   - `sigmoid` (Platt scaling) or `isotonic`: When requested, calibration **must** be fitted strictly inside each outer training fold (e.g., `CalibratedClassifierCV` using internal `StratifiedGroupKFold` grouped by `patient_id` on the outer training fold only) — **never** on outer validation fold predictions, `validation.csv`, or Member 3's restricted test data.
2. **OOF Calibration Diagnostics**: Calibration diagnostics (`ECE`, `MCE`, `Brier score`, slope/intercept) are computed on pooled OOF probabilities (`development_cv_oof`) so calibration quality is evaluated out-of-sample without leakage.
