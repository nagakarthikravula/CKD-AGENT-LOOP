"""Unit tests for independent binary metrics and non-fitting calibration diagnostics (Phase 2)."""

from __future__ import annotations

import itertools
import random

import pytest

from judge_foundation.errors import FoundationInputError
from judge_foundation.metrics import (
    compute_binary_metrics,
    compute_calibration_diagnostics,
)


def _combinatorial_auroc_oracle(y_true: list[int], y_prob: list[float]) -> float:
    """Exact pairwise concordance oracle over all (positive, negative) pairs."""
    pos_scores = [p for y, p in zip(y_true, y_prob) if y == 1]
    neg_scores = [p for y, p in zip(y_true, y_prob) if y == 0]
    total = len(pos_scores) * len(neg_scores)
    wins = 0.0
    for ps in pos_scores:
        for ns in neg_scores:
            if ps > ns:
                wins += 1.0
            elif ps == ns:
                wins += 0.5
    return wins / total


def test_hand_calculated_binary_metrics() -> None:
    # y_true = [1, 1, 0, 0], y_prob = [0.9, 0.4, 0.7, 0.1], threshold = 0.5
    # preds  = [1, 0, 1, 0] -> TP=1, FN=1, FP=1, TN=1
    m = compute_binary_metrics([1, 1, 0, 0], [0.9, 0.4, 0.7, 0.1], threshold=0.5)
    assert m.observation_count == 4
    assert m.positive_prevalence == 0.5
    assert m.confusion_matrix == ((1, 1), (1, 1))
    assert m.accuracy == pytest.approx(0.5, abs=1e-6)
    assert m.precision == pytest.approx(0.5, abs=1e-6)
    assert m.recall == pytest.approx(0.5, abs=1e-6)
    assert m.specificity == pytest.approx(0.5, abs=1e-6)
    assert m.f1_score == pytest.approx(0.5, abs=1e-6)
    assert m.balanced_accuracy == pytest.approx(0.5, abs=1e-6)
    # Brier: ((0.9-1)^2 + (0.4-1)^2 + (0.7-0)^2 + (0.1-0)^2)/4 = (0.01+0.36+0.49+0.01)/4 = 0.87/4 = 0.2175
    assert m.brier_score == pytest.approx(0.2175, abs=1e-6)
    # AUROC: pairs (0.9 vs 0.7, 0.1)=2 wins; (0.4 vs 0.7, 0.1)=1 win -> 3/4 = 0.75
    assert m.auroc == pytest.approx(0.75, abs=1e-6)
    # AP: scores desc: 0.9(y=1 -> 1/1 * 0.5=0.5), 0.7(y=0), 0.4(y=1 -> 2/3 * 0.5=1/3), 0.1(y=0) => 5/6
    assert m.average_precision == pytest.approx(5.0 / 6.0, abs=1e-6)
    assert m.undefined_reasons == {}


def test_perfect_and_completely_incorrect_predictions() -> None:
    perf = compute_binary_metrics([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9])
    assert perf.confusion_matrix == ((2, 0), (0, 2))
    assert perf.auroc == pytest.approx(1.0, abs=1e-6)
    assert perf.average_precision == pytest.approx(1.0, abs=1e-6)
    assert perf.accuracy == 1.0
    assert perf.f1_score == 1.0
    assert perf.balanced_accuracy == 1.0

    inv = compute_binary_metrics([0, 0, 1, 1], [0.9, 0.8, 0.2, 0.1])
    assert inv.confusion_matrix == ((0, 2), (2, 0))
    assert inv.auroc == pytest.approx(0.0, abs=1e-6)
    # AP: desc 0.9(0), 0.8(0), 0.2(1 -> 1/3 * 0.5), 0.1(1 -> 2/4 * 0.5) => 1/6 + 1/4 = 5/12
    assert inv.average_precision == pytest.approx(5.0 / 12.0, abs=1e-6)
    assert inv.accuracy == 0.0
    assert inv.f1_score == 0.0


def test_tied_scores_ap_is_step_not_trapezoidal_and_permutation_invariant() -> None:
    # Exact tie handling check:
    # Scores: 0.8 (y=1), 0.5 (y=1), 0.5 (y=0), 0.2 (y=0)
    # Tied group at 0.5 has cum_tp=2, cum_total=3, recall_delta=0.5 -> AP = 1.0*0.5 + (2/3)*0.5 = 5/6
    y_base = [1, 1, 0, 0]
    p_base = [0.8, 0.5, 0.5, 0.2]
    m0 = compute_binary_metrics(y_base, p_base)
    assert m0.auroc == pytest.approx(_combinatorial_auroc_oracle(y_base, p_base), abs=1e-6)
    assert m0.average_precision == pytest.approx(5.0 / 6.0, abs=1e-6)

    # Permute order arbitrarily and confirm exact invariance
    for perm in itertools.permutations(range(len(y_base))):
        yp = [y_base[i] for i in perm]
        pp = [p_base[i] for i in perm]
        mp = compute_binary_metrics(yp, pp)
        assert mp.auroc == pytest.approx(m0.auroc, abs=1e-12)
        assert mp.average_precision == pytest.approx(m0.average_precision, abs=1e-12)
        assert mp.confusion_matrix == m0.confusion_matrix


def test_constant_probabilities_and_undefined_single_class_cases() -> None:
    # Constant probs at exact threshold 0.5 => all predicted positive
    const_m = compute_binary_metrics([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5], threshold=0.5)
    assert const_m.confusion_matrix == ((0, 2), (0, 2))
    assert const_m.auroc == pytest.approx(0.5, abs=1e-6)
    assert const_m.average_precision == pytest.approx(0.5, abs=1e-6)

    # Zero predicted positives (probs < 0.5)
    zpred = compute_binary_metrics([0, 1, 0, 1], [0.1, 0.4, 0.2, 0.3], threshold=0.5)
    assert zpred.precision is None
    assert zpred.f1_score is None
    assert "precision" in zpred.undefined_reasons

    # Zero actual positives (all 0s)
    all_neg = compute_binary_metrics([0, 0, 0], [0.1, 0.6, 0.2], threshold=0.5)
    assert all_neg.auroc is None
    assert all_neg.average_precision is None
    assert all_neg.recall is None
    assert all_neg.balanced_accuracy is None
    assert all_neg.f1_score is None
    assert all_neg.specificity == pytest.approx(2.0 / 3.0, abs=1e-6)

    # Zero actual negatives (all 1s)
    all_pos = compute_binary_metrics([1, 1, 1], [0.1, 0.6, 0.9], threshold=0.5)
    assert all_pos.auroc is None
    assert all_pos.average_precision == pytest.approx(1.0, abs=1e-6)
    assert all_pos.specificity is None
    assert all_pos.balanced_accuracy is None
    assert all_pos.recall == pytest.approx(2.0 / 3.0, abs=1e-6)


def test_deterministic_synthetic_array_matches_combinatorial_auroc() -> None:
    rng = random.Random(20261223)
    y = [rng.choice([0, 1]) for _ in range(60)]
    p = [round(rng.uniform(0.0, 1.0), 2) for _ in range(60)]
    m = compute_binary_metrics(y, p)
    assert m.auroc == pytest.approx(_combinatorial_auroc_oracle(y, p), abs=1e-6)


def test_non_fitting_calibration_diagnostics() -> None:
    diag = compute_calibration_diagnostics([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9], n_bins=5, reference_brier_score=0.25)
    # Bins of width 0.2: [0,0.2] has 0.1(y=0),0.2(y=0) acc=0 conf=0.15 gap=0.15; (0.6,0.8] has 0.8(y=1) acc=1 conf=0.8 gap=0.2; (0.8,1.0] has 0.9(y=1) acc=1 conf=0.9 gap=0.1
    # ECE = (2/4)*0.15 + (1/4)*0.2 + (1/4)*0.1 = 0.075 + 0.05 + 0.025 = 0.15
    assert diag.non_empty_bins == 3
    assert diag.expected_calibration_error == pytest.approx(0.15, abs=1e-6)
    assert diag.maximum_calibration_error == pytest.approx(0.20, abs=1e-6)
    assert diag.brier_skill_score is not None

    diag_no_ref = compute_calibration_diagnostics([0, 1], [0.2, 0.8], reference_brier_score=0.0)
    assert diag_no_ref.brier_skill_score is None
    assert "brier_skill_score" in diag_no_ref.undefined_reasons

    with pytest.raises(FoundationInputError):
        compute_calibration_diagnostics([0, 1], [0.2, 0.8], n_bins=0)
