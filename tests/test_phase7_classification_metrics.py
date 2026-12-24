"""Phase 7 independent mathematical reference & classification metric tests (Section 15-16, 29)."""

from __future__ import annotations

import math

import pytest

from ml.metrics import (
    compute_binary_classification_metrics,
    compute_binary_confusion_matrix,
    evaluate_binary_predictions,
)


def test_section_29_independent_mathematical_reference_confusion_matrix() -> None:
    """Exact Section 29 reference: TP=32, FP=8, TN=48, FN=12, Total=100."""
    y_true = ([1] * 32) + ([0] * 8) + ([0] * 48) + ([1] * 12)
    y_pred = ([1] * 32) + ([1] * 8) + ([0] * 48) + ([0] * 12)
    y_prob = ([0.85] * 32) + ([0.65] * 8) + ([0.15] * 48) + ([0.35] * 12)

    cm = compute_binary_confusion_matrix(y_true, y_pred)
    assert cm == {"tn": 48, "fp": 8, "fn": 12, "tp": 32}

    metrics, reasons = compute_binary_classification_metrics(cm)
    assert reasons == {}
    assert metrics["accuracy"] == pytest.approx(0.80, abs=1e-12)
    assert metrics["precision"] == pytest.approx(0.80, abs=1e-12)
    assert metrics["recall"] == pytest.approx(32.0 / 44.0, abs=1e-12)
    assert metrics["specificity"] == pytest.approx(48.0 / 56.0, abs=1e-12)
    assert metrics["f1"] == pytest.approx(64.0 / 84.0, abs=1e-12)
    assert metrics["balanced_accuracy"] == pytest.approx(0.5 * ((32.0 / 44.0) + (48.0 / 56.0)), abs=1e-12)

    ev = evaluate_binary_predictions(
        y_true=y_true,
        y_pred=y_pred,
        y_prob_positive=y_prob,
        evaluation_scope="development_cv_fold",
        fold_index=0,
    )
    assert ev.sample_count == 100
    assert ev.positive_count == 44
    assert ev.negative_count == 56
    assert ev.metrics["accuracy"] == pytest.approx(0.80, abs=1e-12)
    assert ev.metrics["f1"] == pytest.approx(64.0 / 84.0, abs=1e-12)


def test_degenerate_and_single_class_classification_metrics_undefined_policy() -> None:
    # All-negative predictions when positives exist: precision undefined (None + reason), never 0.0
    y_true = [0, 0, 1, 1]
    y_pred_all0 = [0, 0, 0, 0]
    ev0 = evaluate_binary_predictions(
        y_true=y_true,
        y_pred=y_pred_all0,
        y_prob_positive=[0.1, 0.2, 0.3, 0.4],
        evaluation_scope="development_cv_fold",
        fold_index=1,
    )
    assert dict(ev0.confusion_matrix) == {"tn": 2, "fp": 0, "fn": 2, "tp": 0}
    assert ev0.metrics["accuracy"] == pytest.approx(0.5)
    assert ev0.metrics["recall"] == pytest.approx(0.0)
    assert ev0.metrics["specificity"] == pytest.approx(1.0)
    assert ev0.metrics["f1"] == pytest.approx(0.0)
    assert ev0.metrics["precision"] is None
    assert "precision" in ev0.undefined_metric_reasons
    assert len(ev0.undefined_metric_reasons["precision"].strip()) > 0

    # All-negative target AND all-negative prediction: TP+FP=0 and TP+FN=0 -> precision, recall, f1, balanced_accuracy, auroc, ap undefined
    ev_single_neg = evaluate_binary_predictions(
        y_true=[0, 0, 0],
        y_pred=[0, 0, 0],
        y_prob_positive=[0.1, 0.2, 0.3],
        evaluation_scope="development_cv_fold",
        fold_index=2,
    )
    assert dict(ev_single_neg.confusion_matrix) == {"tn": 3, "fp": 0, "fn": 0, "tp": 0}
    assert ev_single_neg.metrics["accuracy"] == pytest.approx(1.0)
    assert ev_single_neg.metrics["specificity"] == pytest.approx(1.0)
    for m_undef in ("precision", "recall", "f1", "balanced_accuracy", "auroc", "average_precision"):
        assert ev_single_neg.metrics[m_undef] is None
        assert ev_single_neg.undefined_metric_reasons[m_undef].strip()
    assert not any(v is not None and (math.isnan(v) or math.isinf(v)) for v in ev_single_neg.metrics.values())
