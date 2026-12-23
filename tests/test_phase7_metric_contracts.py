"""Phase 7 metric inventory, Pydantic contract projection, serialization & boundary tests."""

from __future__ import annotations

import json

import pytest

from ml.contracts_proposal import EvaluationScope, FoldSummaryMetrics, MetricsReport
from ml.metric_aggregation import aggregate_grouped_cv_metrics, evaluate_fold_predictions
from ml.metrics import build_approved_metric_inventory, evaluate_binary_predictions
from ml.research_dataset import init_access_telemetry, load_research_development_dataset


def test_metric_inventory_distinguishes_approved_diagnostic_and_not_applicable() -> None:
    inv = {item["identifier"]: item for item in build_approved_metric_inventory()}
    for req in (
        "auroc",
        "average_precision",
        "accuracy",
        "balanced_accuracy",
        "precision",
        "recall",
        "specificity",
        "f1",
        "brier_score",
        "confusion_matrix_counts",
        "fold_stability",
    ):
        assert req in inv
        assert inv[req]["required"] is True

    assert inv["log_loss"]["status"] == "NOT_APPLICABLE_NOT_APPROVED"
    assert inv["negative_predictive_value"]["status"] == "NOT_APPLICABLE_NOT_APPROVED"
    assert inv["calibration_slope_and_intercept"]["status"] == "DEFERRED_PROHIBITED_IN_PHASE7"


def test_contracts_proposal_metrics_report_and_fold_summary_projection() -> None:
    y_true = [0, 0, 1, 1, 0, 1]
    y_pred = [0, 0, 0, 0, 0, 0]  # undefined precision, defined everything else
    y_prob = [0.1, 0.2, 0.3, 0.4, 0.25, 0.45]

    fold_res = [
        evaluate_fold_predictions(
            fold_id=fid,
            y_true=y_true,
            y_pred=y_pred,
            y_prob_positive=y_prob,
            split_fingerprint="f" * 64,
        )
        for fid in range(5)
    ]

    # Single fold projects cleanly to MetricsReport even when balanced_accuracy or precision is present
    rep: MetricsReport = fold_res[0].to_contracts_proposal_metrics_report()
    assert rep.evaluation_scope == EvaluationScope.DEVELOPMENT_CV_FOLD
    assert rep.fold_index == 0
    assert rep.precision is None
    assert "precision" in rep.undefined_metric_reasons
    # Strict JSON compatibility (no NaN/Inf)
    json_str = rep.model_dump_json()
    parsed = json.loads(json_str)
    assert parsed["precision"] is None
    assert MetricsReport.model_validate_json(json_str) == rep

    # 5-fold aggregate projects cleanly to FoldSummaryMetrics
    agg = aggregate_grouped_cv_metrics(fold_res, expected_split_fingerprint="f" * 64)
    fsm: FoldSummaryMetrics = agg.to_contracts_proposal_fold_summary()
    assert fsm.fold_count == 5
    assert fsm.auroc_std == pytest.approx(0.0, abs=1e-12)
    assert fold_res[0].production_lineage_eligible is False
    assert agg.production_lineage_eligible is False


def test_phase7_actual_dataset_access_stays_fail_closed() -> None:
    telem = init_access_telemetry()
    with pytest.raises(Exception):
        load_research_development_dataset(access_telemetry=telem)
    assert telem["actual_train_csv_opened"] is False
    assert telem["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"
