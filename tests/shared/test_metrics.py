"""Tests for MetricsReport, ConfusionMatrix, CalibrationSummary, and 1e-6 tolerance."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from shared.schemas import (
    CalibrationSummary,
    EvaluationScope,
    MetricsReport,
    revalidate_contract,
)
from tests.shared.conftest import make_metrics_payload


def test_valid_metrics_report_full_precision():
    payload = make_metrics_payload(tn=11672, fp=4023, fn=1857, tp=3448, include_calibration=True)
    report = MetricsReport.model_validate(payload)
    assert report.evaluation_scope == EvaluationScope.DEVELOPMENT_CV_OOF
    assert report.sample_count == 21000
    assert report.precision == pytest.approx(3448 / (3448 + 4023), abs=1e-12)


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("auroc", -0.01),
        ("auroc", 1.01),
        ("average_precision", 1.2),
        ("brier_score", -0.01),
        ("decision_threshold", 0.0),
        ("decision_threshold", 1.0),
        ("auroc", math.nan),
        ("brier_score", math.inf),
        ("brier_score", -math.inf),
        ("auroc", True),
        ("sample_count", True),
    ],
)
def test_metric_bounds_finiteness_and_strict_types(field, bad_value):
    payload = make_metrics_payload()
    payload[field] = bad_value
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(payload)


def test_confusion_matrix_counts_and_class_consistency():
    neg_cm = make_metrics_payload()
    neg_cm["confusion_matrix"]["fp"] = -1
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(neg_cm)

    bad_total = make_metrics_payload()
    bad_total["confusion_matrix"]["tp"] = 15
    with pytest.raises(ValidationError, match="sample_count"):
        MetricsReport.model_validate(bad_total)

    bad_pos = make_metrics_payload()
    bad_pos["confusion_matrix"] = {"tn": 64, "fp": 10, "fn": 11, "tp": 15}
    with pytest.raises(ValidationError, match="positive_count"):
        MetricsReport.model_validate(bad_pos)

    bad_sum = make_metrics_payload()
    bad_sum["positive_count"] = 26
    with pytest.raises(ValidationError, match="sample_count"):
        MetricsReport.model_validate(bad_sum)


def test_1e6_consistency_tolerance_enforced():
    payload = make_metrics_payload(tn=64, fp=11, fn=11, tp=14)
    # 5e-6 drift would pass old 1e-4 tolerance, but must fail 1e-6 tolerance
    payload["specificity"] = (64 / 75) + 5e-6
    with pytest.raises(ValidationError, match="specificity="):
        MetricsReport.model_validate(payload)

    # Small floating-point rounding inside 1e-6 remains valid
    ok_payload = make_metrics_payload(tn=64, fp=11, fn=11, tp=14)
    ok_payload["specificity"] = (64 / 75) + 5e-7
    assert MetricsReport.model_validate(ok_payload).specificity is not None


def test_zero_denominator_precision_undefined_handling():
    # Zero predicted positives (TP + FP = 0): precision must be None with reason
    payload = make_metrics_payload(tn=75, fp=0, fn=25, tp=0, auroc=0.5, average_precision=0.25)
    report = MetricsReport.model_validate(payload)
    assert report.precision is None
    assert "precision" in report.undefined_metric_reasons

    # Fabricating numeric precision when TP+FP=0 fails
    bad_fab = dict(payload)
    bad_fab["precision"] = 0.0
    bad_fab["undefined_metric_reasons"] = {}
    with pytest.raises(ValidationError, match="mathematically undefined"):
        MetricsReport.model_validate(bad_fab)

    # Missing reason when precision is None fails
    bad_missing = dict(payload)
    bad_missing["undefined_metric_reasons"] = {}
    with pytest.raises(ValidationError, match="undefined_metric_reasons"):
        MetricsReport.model_validate(bad_missing)


def test_single_class_auroc_and_no_positive_average_precision_rules():
    all_neg = make_metrics_payload(
        tn=50,
        fp=0,
        fn=0,
        tp=0,
        scope="development_cv_fold",
        fold_index=0,
        auroc=None,
        average_precision=None,
        brier_score=0.02,
    )
    report = MetricsReport.model_validate(all_neg)
    assert report.auroc is None
    assert report.average_precision is None

    # Fabricating AUROC on single-class slice fails
    bad_auroc = dict(all_neg)
    bad_auroc["auroc"] = 0.5
    bad_auroc["undefined_metric_reasons"] = {
        k: v for k, v in all_neg["undefined_metric_reasons"].items() if k != "auroc"
    }
    with pytest.raises(ValidationError, match="auroc"):
        MetricsReport.model_validate(bad_auroc)

    # Fabricating average_precision when positive_count == 0 fails
    bad_ap = dict(all_neg)
    bad_ap["average_precision"] = 0.0
    bad_ap["undefined_metric_reasons"] = {
        k: v
        for k, v in all_neg["undefined_metric_reasons"].items()
        if k != "average_precision"
    }
    with pytest.raises(ValidationError, match="average_precision"):
        MetricsReport.model_validate(bad_ap)

    # All-positive slice also makes AUROC undefined, while average_precision can be defined
    all_pos = make_metrics_payload(
        tn=0,
        fp=0,
        fn=0,
        tp=50,
        scope="development_cv_fold",
        fold_index=1,
        auroc=None,
        average_precision=1.0,
        brier_score=0.01,
    )
    pos_report = MetricsReport.model_validate(all_pos)
    assert pos_report.auroc is None
    assert pos_report.average_precision == 1.0


def test_no_undefined_reasons_for_defined_metrics_and_no_unknown_keys():
    bad_defined = make_metrics_payload()
    bad_defined["undefined_metric_reasons"] = {"precision": "Should not exist"}
    with pytest.raises(ValidationError, match="Defined metric"):
        MetricsReport.model_validate(bad_defined)

    bad_unknown = make_metrics_payload()
    bad_unknown["undefined_metric_reasons"] = {"custom_metric": "Unknown"}
    with pytest.raises(ValidationError, match="Unknown metric keys"):
        MetricsReport.model_validate(bad_unknown)


def test_fold_index_scope_binding():
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(
            make_metrics_payload(scope="development_cv_fold", fold_index=None)
        )
    with pytest.raises(ValidationError):
        MetricsReport.model_validate(
            make_metrics_payload(scope="development_cv_oof", fold_index=0)
        )


def test_metrics_report_round_trip_and_boundary_revalidation():
    report = MetricsReport.model_validate(make_metrics_payload(include_calibration=True))
    reloaded = MetricsReport.model_validate_json(report.model_dump_json())
    assert reloaded == report
    assert revalidate_contract(report, MetricsReport) == report


def test_calibration_summary_ece_le_mce_boundaries():
    # Equal ECE and MCE accepted, and nullable slope/intercept preserved
    eq_cs = CalibrationSummary(
        method="none",
        num_bins=10,
        expected_calibration_error=0.10,
        maximum_calibration_error=0.10,
        calibration_slope=None,
        calibration_intercept=None,
    )
    assert eq_cs.expected_calibration_error == 0.10

    # Within METRIC_ABS_TOLERANCE (1e-6) accepted
    tol_cs = CalibrationSummary(
        method="none",
        num_bins=10,
        expected_calibration_error=0.10 + 5e-7,
        maximum_calibration_error=0.10,
    )
    assert tol_cs.expected_calibration_error > tol_cs.maximum_calibration_error

    # Beyond METRIC_ABS_TOLERANCE rejected
    with pytest.raises(ValidationError, match="expected_calibration_error"):
        CalibrationSummary(
            method="none",
            num_bins=10,
            expected_calibration_error=0.10 + 2e-6,
            maximum_calibration_error=0.10,
        )
