"""Unit tests for metric consistency engine and isolated internal error taxonomy (Phase 3)."""

from __future__ import annotations

import math

from judge_foundation.errors import (
    INACTIVE_ADAPTER_MAPPING_INVENTORY,
    FoundationConfigError,
    FoundationErrorCode,
    FoundationIntegrityError,
    FoundationPathError,
    FoundationPrivacyError,
)
from judge_foundation.metric_consistency import verify_metric_consistency
from judge_foundation.metrics import compute_binary_metrics


def test_consistency_passes_for_exact_summary() -> None:
    y = [0, 1, 0, 1, 1]
    p = [0.1, 0.9, 0.6, 0.4, 0.8]
    summary = compute_binary_metrics(y, p, threshold=0.5).to_dict()
    rep = verify_metric_consistency(summary, y_true=y, y_prob=p, threshold=0.5)
    assert rep.passed is True
    assert rep.findings == ()


def test_consistency_detects_missing_unexpected_nonfinite_and_orientation() -> None:
    # Use asymmetric outcome counts (TN=2, FP=1, FN=0, TP=2) so swapped matrix differs
    y = [0, 0, 0, 1, 1]
    p = [0.1, 0.2, 0.8, 0.9, 0.7]
    base = compute_binary_metrics(y, p, threshold=0.5).to_dict()

    # Missing required metric + unexpected key
    bad1 = dict(base)
    bad1.pop("brier_score")
    bad1["unexpected_extra"] = 1.0
    rep1 = verify_metric_consistency(bad1, y_true=y, y_prob=p, strict_unexpected=True)
    assert rep1.passed is False
    disps1 = {f.disposition for f in rep1.findings}
    assert "MISSING_METRIC" in disps1
    assert "UNEXPECTED_METRIC" in disps1

    # Swapped confusion matrix orientation [[TP, FN], [FP, TN]]
    bad_cm = dict(base)
    tn, fp = base["confusion_matrix"][0]
    fn, tp = base["confusion_matrix"][1]
    bad_cm["confusion_matrix"] = [[tp, fn], [fp, tn]]
    rep_cm = verify_metric_consistency(bad_cm, y_true=y, y_prob=p)
    assert rep_cm.passed is False
    assert any("orientation" in f.message.lower() for f in rep_cm.findings)

    # Nonfinite, out-of-range, count mismatch, threshold mismatch, tolerance discrepancy
    bad_vals = dict(base)
    bad_vals["auroc"] = math.nan
    bad_vals["accuracy"] = 1.5
    bad_vals["observation_count"] = 999
    bad_vals["threshold"] = 0.6
    bad_vals["brier_score"] = base["brier_score"] + 0.01
    rep_vals = verify_metric_consistency(bad_vals, y_true=y, y_prob=p)
    assert rep_vals.passed is False
    disps_vals = {f.disposition for f in rep_vals.findings}
    assert {"NONFINITE_VALUE", "OUT_OF_RANGE", "COUNT_MISMATCH", "THRESHOLD_MISMATCH", "VALUE_DISCREPANCY"} <= disps_vals


def test_consistency_detects_defined_vs_undefined_mismatch() -> None:
    y = [0, 0, 0]
    p = [0.1, 0.2, 0.8]
    summary = compute_binary_metrics(y, p).to_dict()
    summary["auroc"] = 0.5  # improperly filled undefined AUROC with 0.5
    rep = verify_metric_consistency(summary, y_true=y, y_prob=p)
    assert rep.passed is False
    assert any(f.disposition == "DEFINED_STATE_MISMATCH_EXPECTED_NONE" for f in rep.findings)

    y2 = [0, 1]
    p2 = [0.2, 0.8]
    summary2 = compute_binary_metrics(y2, p2).to_dict()
    summary2["precision"] = None
    rep2 = verify_metric_consistency(summary2, y_true=y2, y_prob=p2)
    assert rep2.passed is False
    assert any(f.disposition == "DEFINED_STATE_MISMATCH_SUPPLIED_NONE" for f in rep2.findings)


def test_internal_error_taxonomy_isolation_and_inactive_mappings() -> None:
    codes = [e.value for e in FoundationErrorCode]
    assert len(codes) == 11
    assert all(c.startswith("JF_") for c in codes)
    # Must remain distinct from Shared/Judge codes
    assert "ALL_REQUIRED_GATES_PASSED" not in codes
    assert "FINAL_APPROVED" not in codes

    assert len(INACTIVE_ADAPTER_MAPPING_INVENTORY) == 11
    assert all(m.adapter_status == "INACTIVE_NOT_IMPLEMENTED" for m in INACTIVE_ADAPTER_MAPPING_INVENTORY)

    for err in (
        FoundationConfigError("bad cfg", field_id="threshold"),
        FoundationIntegrityError("bad hash"),
        FoundationPathError("traversal"),
        FoundationPrivacyError("leak"),
    ):
        d = err.to_sanitized_dict()
        assert d["error_code"].startswith("JF_")


def test_a17_q05_asymmetric_confusion_matrix_orientation_regression() -> None:
    """Explicit regression ensuring asymmetric [[TP,FN],[FP,TN]] and transpose swaps fail consistency."""
    y = [0, 0, 0, 0, 1, 1]
    p = [0.1, 0.2, 0.3, 0.8, 0.9, 0.7]
    # True orientation [[TN, FP], [FN, TP]] = [[3, 1], [0, 2]]
    base = compute_binary_metrics(y, p, threshold=0.5).to_dict()
    assert base["confusion_matrix"] == [[3, 1], [0, 2]]

    tp_first = dict(base, confusion_matrix=[[2, 0], [1, 3]])
    rep_tp = verify_metric_consistency(tp_first, y_true=y, y_prob=p)
    assert rep_tp.passed is False
    assert any(f.disposition == "CONFUSION_MATRIX_MISMATCH" for f in rep_tp.findings)

    transposed = dict(base, confusion_matrix=[[3, 0], [1, 2]])
    rep_tr = verify_metric_consistency(transposed, y_true=y, y_prob=p)
    assert rep_tr.passed is False
