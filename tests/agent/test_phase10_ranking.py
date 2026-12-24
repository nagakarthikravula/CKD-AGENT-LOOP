"""Phase 10 deterministic full-precision champion ranking tests (Section 49)."""

from __future__ import annotations

import itertools

import pytest

from agent.errors import SelectionEvidenceError
from agent.mocks.selection_judge import make_synthetic_validation_feedback
from agent.registry_models import ExperimentCategory
from agent.selection.models import (
    SelectionOutcomeStatus,
    SyntheticEvaluationStatus,
    SyntheticFeedbackAdapter,
    SyntheticValidationVerdict,
)
from agent.selection.ranking import rank_eligible_candidates
from agent.selection.selector import evaluate_selection_decision
from tests.agent.phase10_helpers import (
    make_candidate_evidence,
    make_evidence_set_for_snapshot,
    make_plan_for_snapshot,
    make_synthetic_snapshot,
)


def test_ranking_criterion_1_primary_auroc_including_sub_tolerance_precision() -> None:
    # Full precision must break ties even when difference < 1e-6 (never use METRIC_ABS_TOLERANCE)
    c_low = make_candidate_evidence("exp-a", oof_auroc=0.88000010, average_precision=0.95)
    c_high = make_candidate_evidence("exp-b", oof_auroc=0.88000050, average_precision=0.50)

    ranked = rank_eligible_candidates([c_low, c_high])
    assert [r.experiment_id for r in ranked] == ["exp-b", "exp-a"]
    assert ranked[0].tie_break_criterion == "PRIMARY_OOF_AUROC"


def test_ranking_criterion_2_average_precision_and_defined_over_none() -> None:
    c_none = make_candidate_evidence("exp-a", oof_auroc=0.88, average_precision=None, brier_score=0.01)
    c_low_ap = make_candidate_evidence("exp-b", oof_auroc=0.88, average_precision=0.70, brier_score=0.05)
    c_high_ap = make_candidate_evidence("exp-c", oof_auroc=0.88, average_precision=0.82, brier_score=0.30)

    ranked = rank_eligible_candidates([c_none, c_low_ap, c_high_ap])
    assert [r.experiment_id for r in ranked] == ["exp-c", "exp-b", "exp-a"]
    assert ranked[0].tie_break_criterion == "AVERAGE_PRECISION"


def test_ranking_criterion_3_brier_score_and_none_not_zero() -> None:
    # Brier None must NOT sort as 0.0 ahead of finite Brier scores
    c_none = make_candidate_evidence("exp-a", oof_auroc=0.88, average_precision=0.80, brier_score=None, recall=0.99)
    c_higher_brier = make_candidate_evidence("exp-b", oof_auroc=0.88, average_precision=0.80, brier_score=0.22)
    c_lower_brier = make_candidate_evidence("exp-c", oof_auroc=0.88, average_precision=0.80, brier_score=0.11)

    ranked = rank_eligible_candidates([c_none, c_higher_brier, c_lower_brier])
    assert [r.experiment_id for r in ranked] == ["exp-c", "exp-b", "exp-a"]
    assert ranked[0].tie_break_criterion == "BRIER_SCORE"


def test_ranking_criterion_4_recall_and_defined_over_none() -> None:
    c_none = make_candidate_evidence("exp-a", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=None)
    c_low = make_candidate_evidence("exp-b", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.71)
    c_high = make_candidate_evidence("exp-c", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.84)

    ranked = rank_eligible_candidates([c_none, c_low, c_high])
    assert [r.experiment_id for r in ranked] == ["exp-c", "exp-b", "exp-a"]
    assert ranked[0].tie_break_criterion == "RECALL"


def test_ranking_criterion_5_fold_auroc_std_and_defined_over_none() -> None:
    c_none = make_candidate_evidence(
        "exp-a", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=None
    )
    c_noisy = make_candidate_evidence(
        "exp-b", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=0.05
    )
    c_stable = make_candidate_evidence(
        "exp-c", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=0.01
    )

    ranked = rank_eligible_candidates([c_none, c_noisy, c_stable])
    assert [r.experiment_id for r in ranked] == ["exp-c", "exp-b", "exp-a"]
    assert ranked[0].tie_break_criterion == "FOLD_AUROC_STD"


def test_ranking_criterion_6_lexicographic_experiment_id_and_permutation_invariance() -> None:
    c1 = make_candidate_evidence(
        "exp-cand-alpha", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=0.02
    )
    c2 = make_candidate_evidence(
        "exp-cand-beta", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=0.02
    )
    c3 = make_candidate_evidence(
        "exp-cand-gamma", oof_auroc=0.88, average_precision=0.80, brier_score=0.12, recall=0.80, fold_auroc_std=0.02
    )

    expected = ["exp-cand-alpha", "exp-cand-beta", "exp-cand-gamma"]
    for perm in itertools.permutations([c1, c2, c3]):
        ranked = rank_eligible_candidates(perm)
        assert [r.experiment_id for r in ranked] == expected
        assert ranked[0].tie_break_criterion == "LEXICOGRAPHIC_EXPERIMENT_ID"


def test_ranking_handles_empty_single_and_rejects_dummy_baseline() -> None:
    assert rank_eligible_candidates([]) == ()

    single = make_candidate_evidence("exp-only", oof_auroc=0.81)
    ranked_one = rank_eligible_candidates([single])
    assert len(ranked_one) == 1
    assert ranked_one[0].rank == 1
    assert ranked_one[0].tie_break_criterion == "SINGLE_ELIGIBLE_CANDIDATE"

    dummy = make_candidate_evidence(
        "exp-dummy", model_type="dummy_prior", category=ExperimentCategory.BASELINE, oof_auroc=0.99
    )
    with pytest.raises(SelectionEvidenceError):
        rank_eligible_candidates([dummy])


def test_selection_never_picks_higher_auroc_ineligible_fail_over_lower_auroc_pass() -> None:
    high_fail = make_candidate_evidence("exp-high-fail", model_type="xgboost", oof_auroc=0.96)
    low_pass = make_candidate_evidence("exp-low-pass", model_type="logistic_regression", oof_auroc=0.79)
    snap = make_synthetic_snapshot(candidates=(high_fail, low_pass))
    plan = make_plan_for_snapshot(snap)
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)
    adapter = SyntheticFeedbackAdapter()

    fb_high_fail = adapter.normalize(
        make_synthetic_validation_feedback(
            snapshot=snap,
            candidate=high_fail,
            validation_eval_id="eval-fail-001",
            evaluation_status=SyntheticEvaluationStatus.COMPLETED,
            verdict=SyntheticValidationVerdict.FAIL,
        )
    )
    fb_low_pass = adapter.normalize(
        make_synthetic_validation_feedback(
            snapshot=snap,
            candidate=low_pass,
            validation_eval_id="eval-pass-002",
            evaluation_status=SyntheticEvaluationStatus.COMPLETED,
            verdict=SyntheticValidationVerdict.PASS,
        )
    )

    decision = evaluate_selection_decision(
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback_by_experiment={
            high_fail.experiment_id: fb_high_fail,
            low_pass.experiment_id: fb_low_pass,
        },
        campaign_blocked_integrity=False,
        has_unresolved_recovery=False,
        existing_freeze_present=False,
    )
    assert decision.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
    assert decision.selected_experiment_id == "exp-low-pass"
    assert decision.eligible_count == 1
    assert decision.excluded_count == 2  # baseline + high_fail
