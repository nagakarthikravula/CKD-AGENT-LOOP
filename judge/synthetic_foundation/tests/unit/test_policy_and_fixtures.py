"""Unit tests for synthetic policy engine and deterministic synthetic fixtures (Phase 6 & 8)."""

from __future__ import annotations

import math

import pytest

from judge_foundation.errors import FoundationConfigError
from judge_foundation.metrics import compute_binary_metrics
from judge_foundation.policy import (
    SyntheticPolicyConfig,
    SyntheticPolicyOutcome,
    evaluate_synthetic_policy,
)
from judge_foundation.synthetic_fixtures import (
    fixture_constant_probabilities,
    fixture_imbalanced_labels,
    fixture_invalid_nan_prob,
    fixture_metric_mismatch_summary,
    fixture_perfect_binary,
    fixture_poor_binary,
    fixture_privacy_leakage_attempt,
    fixture_single_class_all_zero,
    fixture_synthetic_policy_dicts,
    fixture_threshold_boundary,
    fixture_tied_probabilities,
)


def _cfg(**overrides: object) -> SyntheticPolicyConfig:
    base = {
        "policy_id": "syn_test_pol",
        "policy_version": "1.0.0-synthetic",
        "synthetic_only": True,
        "require_integrity_pass": True,
        "require_consistency_pass": True,
        "rules": [
            {"rule_id": "z_brier", "metric": "brier_score", "operator": "le", "threshold": 0.25, "required": True},
            {"rule_id": "a_auroc", "metric": "auroc", "operator": "ge", "threshold": 0.70, "required": True},
        ],
        "baseline_comparisons": [
            {"rule_id": "cmp_auroc", "metric": "auroc", "operator": "gt", "min_margin": 0.05, "required": True},
        ],
    }
    base.update(overrides)
    return SyntheticPolicyConfig.from_dict(base)


def test_policy_pass_and_exact_min_max_equality() -> None:
    cfg = _cfg()
    metrics = {"auroc": 0.70, "brier_score": 0.25}
    res = evaluate_synthetic_policy(
        cfg,
        metrics,
        integrity_passed=True,
        consistency_passed=True,
        baseline_metrics={"auroc": 0.50},
    )
    assert res.overall_outcome == SyntheticPolicyOutcome.SYNTHETIC_PASS
    assert res.official_judge_verdict is False
    # Deterministic sorted ordering across rules (a_auroc before z_brier)
    rule_ids = [r.rule_id for r in res.rule_results]
    assert rule_ids.index("a_auroc") < rule_ids.index("z_brier")


def test_policy_failures_missing_undefined_integrity_and_baseline() -> None:
    cfg = _cfg()
    # Threshold failure + multiple simultaneous failures
    res_fail = evaluate_synthetic_policy(
        cfg,
        {"auroc": 0.50, "brier_score": 0.40},
        integrity_passed=False,
        consistency_passed=True,
        baseline_metrics={"auroc": 0.60},
    )
    assert res_fail.overall_outcome == SyntheticPolicyOutcome.SYNTHETIC_FAIL
    failed_ids = {r.rule_id for r in res_fail.rule_results if r.outcome == SyntheticPolicyOutcome.SYNTHETIC_FAIL}
    assert {"prereq_integrity", "a_auroc", "z_brier", "cmp_auroc"} <= failed_ids

    # Missing/undefined required metric yields INCONCLUSIVE (when no hard fail)
    res_inc = evaluate_synthetic_policy(
        cfg,
        {"auroc": None, "brier_score": 0.10},
        integrity_passed=True,
        consistency_passed=True,
        baseline_metrics={"auroc": 0.50},
    )
    assert res_inc.overall_outcome == SyntheticPolicyOutcome.SYNTHETIC_INCONCLUSIVE

    # Baseline comparison insufficient margin fails
    res_base = evaluate_synthetic_policy(
        cfg,
        {"auroc": 0.72, "brier_score": 0.10},
        integrity_passed=True,
        consistency_passed=True,
        baseline_metrics={"auroc": 0.70},
    )
    assert res_base.overall_outcome == SyntheticPolicyOutcome.SYNTHETIC_FAIL


@pytest.mark.parametrize(
    "bad_patch",
    [
        {"synthetic_only": False},
        {"policy_version": "2.0.0"},
        {"rules": [{"rule_id": "r1", "metric": "auroc", "operator": "ge", "threshold": math.nan}]},
        {"rules": [{"rule_id": "r1", "metric": "auroc", "operator": "neq", "threshold": 0.5}]},
        {
            "rules": [
                {"rule_id": "dup", "metric": "auroc", "operator": "ge", "threshold": 0.5},
                {"rule_id": "dup", "metric": "brier_score", "operator": "le", "threshold": 0.5},
            ]
        },
        {
            "rules": [
                {"rule_id": "r1", "metric": "auroc", "operator": "ge", "threshold": 0.8},
                {"rule_id": "r2", "metric": "auroc", "operator": "le", "threshold": 0.6},
            ]
        },
    ],
)
def test_invalid_policy_configs_rejected(bad_patch: dict) -> None:
    with pytest.raises(FoundationConfigError):
        _cfg(**bad_patch)


def test_deterministic_synthetic_fixtures_catalog() -> None:
    for fn in (
        fixture_perfect_binary,
        fixture_poor_binary,
        fixture_tied_probabilities,
        fixture_constant_probabilities,
        fixture_imbalanced_labels,
        fixture_single_class_all_zero,
        fixture_threshold_boundary,
    ):
        ds1 = fn()
        ds2 = fn()
        assert ds1 == ds2
        summary = compute_binary_metrics(ds1.y_true, ds1.y_prob, threshold=ds1.threshold)
        assert summary.synthetic_only is True

    assert math.isnan(fixture_invalid_nan_prob()["y_prob"][1])
    _, bad_sum = fixture_metric_mismatch_summary()
    assert bad_sum["auroc"] == 0.5
    pols = fixture_synthetic_policy_dicts()
    assert SyntheticPolicyConfig.from_dict(pols["pass"]).policy_id == "syn_fixture_policy_pass"
    assert SyntheticPolicyConfig.from_dict(pols["fail"]).policy_id == "syn_fixture_policy_fail"
    assert "api_key" in fixture_privacy_leakage_attempt()
