"""Tests for FoldMetrics and CVSummary contracts."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from shared.schemas import (
    CVSummary,
    FoldMetrics,
    build_cv_summary,
    compute_population_mean_std,
)
from tests.shared.conftest import make_five_fold_and_pooled_payloads, make_metrics_payload


def test_valid_five_folds_and_population_std_ddof0():
    pooled, folds, summary_payload = make_five_fold_and_pooled_payloads()
    fold_models = [FoldMetrics.model_validate(f) for f in folds]
    summary = CVSummary.model_validate(summary_payload)

    assert len(fold_models) == 5
    assert summary.fold_count == 5
    assert summary.auroc_defined_folds == 5

    expected_mean, expected_std = compute_population_mean_std(
        [0.79, 0.77, 0.81, 0.76, 0.80]
    )
    assert summary.auroc_mean == pytest.approx(expected_mean)
    assert summary.auroc_std == pytest.approx(expected_std)
    # Pooled AUROC is NOT equal to fold-averaged AUROC
    assert pooled["auroc"] != pytest.approx(expected_mean)


def test_fold_patient_overlap_rejected():
    _, folds, _ = make_five_fold_and_pooled_payloads()
    bad = dict(folds[0])
    bad["patient_overlap_count"] = 1
    with pytest.raises(ValidationError):
        FoldMetrics.model_validate(bad)


def test_fold_patient_count_exceeding_sample_count_rejected():
    _, folds, _ = make_five_fold_and_pooled_payloads()
    bad = dict(folds[0])
    bad["eval_patient_count"] = bad["eval_sample_count"] + 1
    with pytest.raises(ValidationError, match="eval_patient_count"):
        FoldMetrics.model_validate(bad)


def test_fold_metrics_scope_index_and_count_consistency():
    _, folds, _ = make_five_fold_and_pooled_payloads()

    wrong_scope = dict(folds[0])
    wrong_scope["metrics"] = make_metrics_payload(scope="development_cv_oof", fold_index=None)
    with pytest.raises(ValidationError, match="development_cv_fold"):
        FoldMetrics.model_validate(wrong_scope)

    wrong_idx = dict(folds[0])
    wrong_idx["metrics"] = make_metrics_payload(scope="development_cv_fold", fold_index=1)
    with pytest.raises(ValidationError, match="fold_index"):
        FoldMetrics.model_validate(wrong_idx)

    wrong_count = dict(folds[0])
    wrong_count["eval_sample_count"] = 999
    with pytest.raises(ValidationError, match="eval_sample_count"):
        FoldMetrics.model_validate(wrong_count)


def test_cv_summary_when_no_fold_defines_metric():
    # Simulate dummy_prior predicting zero positives across all 5 folds -> precision=None everywhere
    cms = [(75, 0, 25, 0) for _ in range(5)]
    _, folds, summary_payload = make_five_fold_and_pooled_payloads(
        fold_cms=cms,
        fold_aurocs=[0.5] * 5,
        fold_aps=[0.25] * 5,
        fold_briers=[0.1875] * 5,
        pooled_auroc=0.5,
        pooled_ap=0.25,
        pooled_brier=0.1875,
    )
    summary = CVSummary.model_validate(summary_payload)
    assert summary.precision_defined_folds == 0
    assert summary.precision_mean is None
    assert summary.precision_std is None
    assert "precision" in summary.undefined_metric_reasons

    # Fabricating numeric mean when defined_folds == 0 must fail
    bad_summary = dict(summary_payload)
    bad_summary["precision_mean"] = 0.0
    bad_summary["precision_std"] = 0.0
    with pytest.raises(ValidationError, match="0 defined folds"):
        CVSummary.model_validate(bad_summary)


def test_cv_summary_single_defined_fold_must_have_zero_std():
    # 4 single-class folds + 1 two-class fold -> auroc_defined_folds == 1
    cms = [
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (40, 5, 5, 10),
    ]
    _, folds, summary_payload = make_five_fold_and_pooled_payloads(
        fold_cms=cms,
        fold_aurocs=[None, None, None, None, 0.82],
        fold_aps=[None, None, None, None, 0.65],
        fold_briers=[0.02, 0.02, 0.02, 0.02, 0.14],
    )
    summary = CVSummary.model_validate(summary_payload)
    assert summary.auroc_defined_folds == 1
    assert summary.auroc_mean == pytest.approx(0.82)
    assert summary.auroc_std == 0.0

    bad = dict(summary_payload)
    bad["auroc_std"] = 0.05
    with pytest.raises(ValidationError, match="population std 0.0"):
        CVSummary.model_validate(bad)


def test_compute_population_std_is_ddof_zero():
    vals = [0.70, 0.80, 0.90, 0.75, 0.85]
    mean, std = compute_population_mean_std(vals)
    ddof0 = math.sqrt(sum((x - mean) ** 2 for x in vals) / 5)
    ddof1 = math.sqrt(sum((x - mean) ** 2 for x in vals) / 4)
    assert std == pytest.approx(ddof0)
    assert std != pytest.approx(ddof1)


def test_build_cv_summary_requires_five_folds():
    _, folds, _ = make_five_fold_and_pooled_payloads()
    fold_models = [FoldMetrics.model_validate(f) for f in folds[:4]]
    with pytest.raises(ValueError, match="5"):
        build_cv_summary(fold_models)
