"""Phase 7 AUROC, step-function Average Precision vs trapezoidal PR-AUC, Brier & ECE/MCE tests."""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from sklearn.metrics import auc, average_precision_score, precision_recall_curve, roc_auc_score

from ml.metrics import (
    compute_brier_score,
    compute_calibration_diagnostics,
    compute_discrimination_metrics,
    evaluate_binary_predictions,
)


def test_auroc_exact_reference_ranking_and_ties() -> None:
    y = np.array([0, 0, 1, 1], dtype=np.int64)
    # Perfect
    d_perf, _ = compute_discrimination_metrics(y, [0.1, 0.2, 0.8, 0.9])
    assert d_perf["auroc"] == pytest.approx(1.0, abs=1e-12)
    # Reversed
    d_rev, _ = compute_discrimination_metrics(y, [0.9, 0.8, 0.2, 0.1])
    assert d_rev["auroc"] == pytest.approx(0.0, abs=1e-12)
    # Identical scores
    d_const, _ = compute_discrimination_metrics(y, [0.4, 0.4, 0.4, 0.4])
    assert d_const["auroc"] == pytest.approx(0.5, abs=1e-12)
    # Tied scores mixed: y=[0, 1, 0, 1], scores=[0.2, 0.5, 0.5, 0.9]
    # Positives: p1=0.5, p3=0.9; Negatives: n0=0.2, n2=0.5
    # Pairs: (p1>n0: 1.0), (p1==n2: 0.5), (p3>n0: 1.0), (p3>n2: 1.0) -> (1 + 0.5 + 1 + 1)/4 = 0.875
    d_tie, _ = compute_discrimination_metrics(np.array([0, 1, 0, 1]), [0.2, 0.5, 0.5, 0.9])
    assert d_tie["auroc"] == pytest.approx(0.875, abs=1e-12)


def test_average_precision_step_function_vs_trapezoidal_pr_auc() -> None:
    y = np.array([0, 1, 0, 1, 1], dtype=np.int64)
    scores = np.array([0.1, 0.4, 0.4, 0.8, 0.9], dtype=np.float64)

    with warnings.catch_warnings(record=True) as wlog:
        warnings.simplefilter("always")
        disc, reasons = compute_discrimination_metrics(y, scores)
        all_pos_disc, all_pos_reasons = compute_discrimination_metrics(np.array([1, 1, 1]), np.array([0.6, 0.7, 0.8]))
        no_pos_disc, no_pos_reasons = compute_discrimination_metrics(np.array([0, 0, 0]), np.array([0.1, 0.2, 0.3]))
    assert wlog == []

    # Exact sklearn average_precision_score differs cleanly from trapezoidal auc(recall, precision)
    expected_ap = float(average_precision_score(y, scores))
    prec_curve, rec_curve, _ = precision_recall_curve(y, scores)
    trap_prauc = float(auc(rec_curve, prec_curve))
    assert abs(expected_ap - trap_prauc) > 1e-3
    assert disc["average_precision"] == pytest.approx(expected_ap, abs=1e-12)
    assert reasons == {}

    # Config rule: all_positive_average_precision == 1.0, AUROC undefined
    assert all_pos_disc["average_precision"] == pytest.approx(1.0)
    assert all_pos_disc["auroc"] is None
    assert "auroc" in all_pos_reasons

    # No-positive rule: both AUROC and AP undefined (None + reason), never 0.0
    assert no_pos_disc["auroc"] is None
    assert no_pos_disc["average_precision"] is None
    assert "average_precision" in no_pos_reasons


def test_brier_score_and_diagnostic_10bin_ece_mce_hand_calculated() -> None:
    y = np.array([0, 1, 0, 1], dtype=np.int64)
    assert compute_brier_score(y, [0.0, 1.0, 0.0, 1.0]) == pytest.approx(0.0, abs=1e-12)
    assert compute_brier_score(y, [1.0, 0.0, 1.0, 0.0]) == pytest.approx(1.0, abs=1e-12)
    assert compute_brier_score(y, [0.5, 0.5, 0.5, 0.5]) == pytest.approx(0.25, abs=1e-12)

    # Hand-calculated mixed: ((0.2-0)^2 + (0.7-1)^2 + (0.4-0)^2 + (1.0-1)^2) / 4 = (0.04 + 0.09 + 0.16 + 0.0) / 4 = 0.0725
    p_mix = np.array([0.2, 0.7, 0.4, 1.0], dtype=np.float64)
    assert compute_brier_score(y, p_mix) == pytest.approx(0.0725, abs=1e-12)

    # Hand-calculated 10-bin ECE & MCE on p_mix:
    # Bin [0.2, 0.3): p=0.2, y=0 -> n=1, |0-0.2|=0.2
    # Bin [0.4, 0.5): p=0.4, y=0 -> n=1, |0-0.4|=0.4
    # Bin [0.7, 0.8): p=0.7, y=1 -> n=1, |1-0.7|=0.3
    # Bin [0.9, 1.0]: p=1.0, y=1 -> n=1, |1-1.0|=0.0
    # ECE = (0.2 + 0.4 + 0.3 + 0.0) / 4 = 0.225; MCE = 0.4
    cal = compute_calibration_diagnostics(y, p_mix, num_bins=10)
    assert cal["method"] == "none"
    assert cal["num_bins"] == 10
    assert cal["non_empty_bins"] == 4
    assert cal["expected_calibration_error"] == pytest.approx(0.225, abs=1e-12)
    assert cal["maximum_calibration_error"] == pytest.approx(0.4, abs=1e-12)
    assert cal["calibration_slope"] is None
    assert cal["calibration_intercept"] is None

    ev = evaluate_binary_predictions(
        y_true=y,
        y_proba=np.column_stack([1.0 - p_mix, p_mix]),
        classes=[0, 1],
        derive_predictions_from_probabilities=True,
        evaluation_scope="development_cv_oof",
    )
    assert ev.metrics["auroc"] == pytest.approx(float(roc_auc_score(y, p_mix)), abs=1e-12)
    assert ev.metrics["brier_score"] == pytest.approx(0.0725, abs=1e-12)
