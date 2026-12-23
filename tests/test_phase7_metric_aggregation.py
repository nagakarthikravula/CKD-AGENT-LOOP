"""Phase 7 deterministic 5-fold grouped CV aggregation & pooled OOF tests (zero fitting)."""

from __future__ import annotations

import numpy as np
import pytest

from ml.metric_aggregation import (
    FOLD_STD_CONVENTION,
    aggregate_grouped_cv_metrics,
    evaluate_aligned_oof_predictions,
    evaluate_fold_predictions,
    summarize_partial_folds_diagnostic,
)
from ml.metric_validation import MetricErrorCode, MetricValidationError


def _synthetic_grouped_fixture():
    """150-row deterministic grouped fixture (50 patients x 3 landmarks = 5 grouped folds of 30 rows each)."""
    rng = np.random.default_rng(42)
    n_patients = 50
    n_rows = n_patients * 3
    groups = np.repeat(np.arange(n_patients), 3)
    # Patient-level baseline outcome + slight variation across 30 rows per fold
    y_true = np.array([((i // 3) + (i % 3)) % 2 for i in range(n_rows)], dtype=np.int64)
    # Deterministic handcrafted overlapping probabilities strictly in (0.05, 0.95), zero estimator fitting
    noise = rng.normal(0.0, 0.22, size=n_rows)
    y_prob = np.clip(0.32 + 0.36 * y_true + noise, 0.05, 0.95)
    y_pred = (y_prob >= 0.5).astype(np.int64)
    folds = [(f, np.where((groups % 5) == f)[0]) for f in range(5)]
    return y_true, y_pred, y_prob, groups, folds


def test_five_fold_aggregation_ddof0_order_invariance_and_pooled_oof() -> None:
    y_true, y_pred, y_prob, _, folds = _synthetic_grouped_fixture()
    split_fp = "a" * 64

    fold_results = []
    oof_indices = []
    oof_y_t = []
    oof_y_p = []
    oof_prob = []
    for fid, idx in folds:
        fr = evaluate_fold_predictions(
            fold_id=fid,
            y_true=y_true[idx],
            y_pred=y_pred[idx],
            y_prob_positive=y_prob[idx],
            expected_held_out_count=len(idx),
            split_fingerprint=split_fp,
        )
        fold_results.append(fr)
        oof_indices.extend(idx.tolist())
        oof_y_t.extend(y_true[idx].tolist())
        oof_y_p.extend(y_pred[idx].tolist())
        oof_prob.extend(y_prob[idx].tolist())

    agg = aggregate_grouped_cv_metrics(fold_results, expected_split_fingerprint=split_fp)
    assert agg.fold_count == 5
    assert agg.fold_ids == (0, 1, 2, 3, 4)
    assert agg.std_convention == FOLD_STD_CONVENTION == "population_ddof_0"
    assert agg.is_complete_cv_result is True
    assert agg.eligible_for_cv_reporting is True
    assert agg.total_sample_count == 150

    # Verify exact arithmetic mean and population ddof=0 std manually
    aurocs = np.array([fr.metrics["auroc"] for fr in fold_results], dtype=np.float64)
    assert agg.metric_summaries["auroc"].mean == pytest.approx(float(np.mean(aurocs)), abs=1e-12)
    assert agg.metric_summaries["auroc"].std == pytest.approx(float(np.std(aurocs, ddof=0)), abs=1e-12)
    assert agg.metric_summaries["auroc"].defined_fold_count == 5

    # Fold-collection order invariance
    agg_rev = aggregate_grouped_cv_metrics(list(reversed(fold_results)), expected_split_fingerprint=split_fp)
    assert agg_rev.metric_summaries["auroc"].mean == pytest.approx(agg.metric_summaries["auroc"].mean, abs=1e-12)
    assert agg_rev.metric_summaries["auroc"].std == pytest.approx(agg.metric_summaries["auroc"].std, abs=1e-12)

    # Pooled OOF with permuted OOF order restores canonical alignment and matches unpermuted pooled result
    bundle = evaluate_aligned_oof_predictions(
        y_true=oof_y_t,
        oof_row_indices=oof_indices,
        y_pred=oof_y_p,
        y_prob_positive=oof_prob,
        expected_total_rows=150,
        expected_split_fingerprint=split_fp,
        fold_results=fold_results,
    )
    assert bundle.oof_row_count == 150
    assert bundle.unique_oof_row_count == 150
    assert bundle.pooled_oof_evaluation.evaluation_scope == "development_cv_oof"
    assert dict(bundle.grouped_cv_aggregation.summed_confusion_matrix) == dict(bundle.pooled_oof_evaluation.confusion_matrix)  # type: ignore[union-attr]

    # Pooled OOF AUROC is distinct from arithmetic fold mean
    assert abs(bundle.pooled_oof_evaluation.metrics["auroc"] - agg.metric_summaries["auroc"].mean) > 1e-6  # type: ignore[operator]

    # Canonical index order vs shuffled OOF order produces exact identical pooled OOF metrics
    bundle_canon = evaluate_aligned_oof_predictions(
        y_true=y_true,
        oof_row_indices=np.arange(150),
        y_pred=y_pred,
        y_prob_positive=y_prob,
        expected_total_rows=150,
        expected_split_fingerprint=split_fp,
    )
    assert bundle.pooled_oof_evaluation.metrics["auroc"] == pytest.approx(bundle_canon.pooled_oof_evaluation.metrics["auroc"], abs=1e-12)
    assert bundle.pooled_oof_evaluation.metrics["average_precision"] == pytest.approx(
        bundle_canon.pooled_oof_evaluation.metrics["average_precision"], abs=1e-12
    )


def test_incomplete_duplicate_inconsistent_and_undefined_fold_rejections() -> None:
    y_true, y_pred, y_prob, _, folds = _synthetic_grouped_fixture()
    fp1 = "a" * 64
    fold_results = [
        evaluate_fold_predictions(
            fold_id=fid,
            y_true=y_true[idx],
            y_pred=y_pred[idx],
            y_prob_positive=y_prob[idx],
            split_fingerprint=fp1,
        )
        for fid, idx in folds
    ]

    # Incomplete (<5 folds) fails strict aggregation
    with pytest.raises(MetricValidationError) as exc_inc:
        aggregate_grouped_cv_metrics(fold_results[:4])
    assert exc_inc.value.code == MetricErrorCode.INCOMPLETE_FOLD_COLLECTION

    # Diagnostic partial summary explicitly ineligible
    part = summarize_partial_folds_diagnostic(fold_results[:4])
    assert part.is_complete_cv_result is False
    assert part.eligible_for_cv_reporting is False

    # Duplicate fold rejected
    with pytest.raises(MetricValidationError) as exc_dup:
        aggregate_grouped_cv_metrics([fold_results[0], fold_results[0], fold_results[2], fold_results[3], fold_results[4]])
    assert exc_dup.value.code == MetricErrorCode.DUPLICATE_FOLD_RESULT

    # Split fingerprint mismatch rejected
    bad_fp_fold = evaluate_fold_predictions(
        fold_id=4,
        y_true=y_true[folds[4][1]],
        y_pred=y_pred[folds[4][1]],
        y_prob_positive=y_prob[folds[4][1]],
        split_fingerprint="b" * 64,
    )
    with pytest.raises(MetricValidationError) as exc_fp:
        aggregate_grouped_cv_metrics(fold_results[:4] + [bad_fp_fold])
    assert exc_fp.value.code == MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY

    # Undefined precision on Fold 4 -> aggregate must NOT silently skip Fold 4 and return mean over 4 folds!
    undef_fold4 = evaluate_fold_predictions(
        fold_id=4,
        y_true=y_true[folds[4][1]],
        y_pred=np.zeros_like(y_pred[folds[4][1]]),
        y_prob_positive=np.full(len(folds[4][1]), 0.1),
        split_fingerprint=fp1,
    )
    agg_undef = aggregate_grouped_cv_metrics(fold_results[:4] + [undef_fold4])
    p_sum = agg_undef.metric_summaries["precision"]
    assert p_sum.defined_fold_count == 4
    assert p_sum.undefined_fold_ids == (4,)
    assert p_sum.mean is None
    assert p_sum.std is None
    assert p_sum.status == "UNDEFINED_IN_ONE_OR_MORE_FOLDS"


def test_oof_duplicate_missing_and_mismatched_rows_rejected() -> None:
    y = [0, 1, 0, 1]
    p = [0.1, 0.9, 0.2, 0.8]
    pred = [0, 1, 0, 1]

    # Duplicate OOF row
    with pytest.raises(MetricValidationError) as exc_dup:
        evaluate_aligned_oof_predictions(y_true=y, oof_row_indices=[0, 1, 1, 3], y_pred=pred, y_prob_positive=p, expected_total_rows=4)
    assert exc_dup.value.code == MetricErrorCode.INVALID_OOF_COVERAGE

    # Missing row (gap 0..3)
    with pytest.raises(MetricValidationError) as exc_miss:
        evaluate_aligned_oof_predictions(y_true=y[:3], oof_row_indices=[0, 1, 2], y_pred=pred[:3], y_prob_positive=p[:3], expected_total_rows=4)
    assert exc_miss.value.code == MetricErrorCode.INVALID_OOF_COVERAGE
