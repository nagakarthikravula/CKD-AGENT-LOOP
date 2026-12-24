"""Phase 8 observation closure tests: P6-OBS-04/P7-OBS-02, P7-OBS-03, P7-OBS-04, P7-OBS-05 (0 predictive fits)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.cross_validation import build_grouped_cv_splits
from ml.metric_aggregation import (
    aggregate_grouped_cv_metrics,
    evaluate_aligned_oof_predictions,
    evaluate_fold_predictions,
    evaluate_verified_split_oof_predictions,
    summarize_partial_folds_diagnostic,
)
from ml.metric_validation import (
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricErrorCode,
    MetricValidationError,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
)
from ml.model_configuration import ModelConfigurationError, ModelErrorCode
from ml.model_factory import (
    ModelPipelineBundle,
    build_model_pipeline,
    verify_effective_pipeline_configuration,
)
from ml.preprocessing import PreprocessingProfile, build_preprocessor
from ml.training_accounting import initialize_simulation_ledger, reserve_simulated_fit_in_ledger
from ml.training_execution import execute_grouped_training_folds
from ml.training_pipeline import build_synthetic_research_fixture_context
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_request,
)


def _auth_nonfitting_ctx() -> ResearchTrainingExecutionContext:
    return ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        runtime_n_jobs=None,
    )


def _dummy_nonfitting_predictor(fid: int, X_ho_t: np.ndarray, ho_idx: np.ndarray) -> tuple[tuple[int, int], np.ndarray, np.ndarray]:
    p1 = np.full(len(ho_idx), 0.6, dtype=np.float64)
    proba = np.column_stack([1.0 - p1, p1])
    preds = (p1 >= 0.5).astype(np.int64)
    return (0, 1), proba, preds


@pytest.mark.parametrize(
    "mutation_kind",
    [
        "changed_hp",
        "changed_random_state",
        "changed_weighting",
        "changed_profile",
        "replaced_preprocessor",
        "replaced_estimator",
        "extra_step",
        "reversed_steps",
        "prefitted_estimator",
        "prefitted_preprocessor",
        "wrong_fingerprint",
    ],
)
def test_p6_obs_04_p7_obs_02_effective_config_mutations_rejected_before_fit(
    tmp_path: Path, mutation_kind: str
) -> None:
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    splits = build_grouped_cv_splits(syn_ctx)
    req = ResearchTrainingRequest(
        campaign_id="cmp_p8_eff",
        trial_id="trial_eff_mut",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2"},
        weighting_policy="balanced",
        dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
    )
    vcfg, w_res = validate_training_request(req, runtime_n_jobs=None)
    tracker = FitBudgetTracker(max_fit_attempts=0)

    def mutating_hook(fold_id: int, bundle: ModelPipelineBundle) -> ModelPipelineBundle:
        if fold_id != 0:
            return bundle
        if mutation_kind == "changed_hp":
            bundle.estimator.set_params(C=9.5)
        elif mutation_kind == "changed_random_state":
            bundle.estimator.set_params(random_state=7)
        elif mutation_kind == "changed_weighting":
            bundle.estimator.set_params(class_weight=None)
        elif mutation_kind == "changed_profile":
            return replace(bundle, preprocessing_profile=PreprocessingProfile.UNSCALED_TREE)
        elif mutation_kind == "replaced_preprocessor":
            bad_prep = build_preprocessor(PreprocessingProfile.UNSCALED_TREE)
            bundle.pipeline.steps[0] = ("preprocessing", bad_prep)
        elif mutation_kind == "replaced_estimator":
            class CustomLR(LogisticRegression):
                pass
            bundle.pipeline.steps[1] = ("estimator", CustomLR(C=1.0, solver="liblinear", max_iter=2000, random_state=42, class_weight="balanced"))
        elif mutation_kind == "extra_step":
            bundle.pipeline.steps.append(("extra_scaler", StandardScaler()))
        elif mutation_kind == "reversed_steps":
            p_step, e_step = bundle.pipeline.steps[0], bundle.pipeline.steps[1]
            bundle.pipeline.steps[:] = [e_step, p_step]
        elif mutation_kind == "prefitted_estimator":
            bundle.estimator.classes_ = np.array([0, 1])  # simulated fitted indicator without .fit()
        elif mutation_kind == "prefitted_preprocessor":
            bundle.preprocessing.named_steps["column_transformer"].transformers_ = []
        elif mutation_kind == "wrong_fingerprint":
            return replace(bundle, config_fingerprint="0" * 64)
        return bundle

    with pytest.raises(TrainingPipelineError) as exc:
        execute_grouped_training_folds(
            request=req,
            execution_context=_auth_nonfitting_ctx(),
            validated_config=vcfg,
            weighting_resolution=w_res,
            dataset_context=syn_ctx,
            split_collection=splits,
            budget_tracker=tracker,
            _internal_bundle_hook=mutating_hook,
            _internal_nonfitting_double_predictor=_dummy_nonfitting_predictor,
        )
    assert exc.value.code in (
        TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
        TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED,
    )
    assert tracker.attempts_used == 0


def test_p6_obs_04_effective_verifier_rejects_xgb_training_fold_ratio_and_warm_start() -> None:
    xgb_ratio_bundle = build_model_pipeline(
        "xgboost",
        {
            "n_estimators": 100,
            "max_depth": 2,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
        },
        weighting_policy="training_fold_ratio",
        training_labels=[0, 0, 1],
    )
    with pytest.raises(ModelConfigurationError) as exc:
        verify_effective_pipeline_configuration(xgb_ratio_bundle, require_active_development_domain=True)
    assert exc.value.code == ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY


def test_p7_obs_03_complete_five_fold_aggregation_cannot_be_overridden() -> None:
    y_t = [0, 0, 1, 1]
    y_p = [0, 0, 1, 1]
    prob = [0.1, 0.2, 0.8, 0.9]
    folds = [
        evaluate_fold_predictions(fold_id=fid, y_true=y_t, y_pred=y_p, y_prob_positive=prob, split_fingerprint="f" * 64)
        for fid in range(3)
    ]
    with pytest.raises(MetricValidationError) as exc:
        aggregate_grouped_cv_metrics(folds, expected_n_splits=3, expected_split_fingerprint="f" * 64)
    assert exc.value.code == MetricErrorCode.INCOMPLETE_FOLD_COLLECTION

    part = summarize_partial_folds_diagnostic(folds, expected_split_fingerprint="f" * 64)
    assert part.is_complete_cv_result is False
    assert part.eligible_for_cv_reporting is False


def test_p7_obs_04_genuine_split_binding_and_same_cm_row_alignment_rejection(tmp_path: Path) -> None:
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    splits = build_grouped_cv_splits(syn_ctx)
    n_rows = len(syn_ctx.X)
    y_arr = syn_ctx.y.to_numpy(dtype=np.int64)

    dummy_prob = np.where(y_arr == 1, 0.8, 0.2)
    bundle_unverified = evaluate_aligned_oof_predictions(
        y_true=y_arr,
        oof_row_indices=np.arange(n_rows),
        y_prob_positive=dummy_prob,
        derive_predictions_from_probabilities=True,
        expected_split_fingerprint=splits.split_fingerprint,
    )
    assert bundle_unverified.patient_overlap_checked_by_upstream_split is False

    fold_evals = []
    per_fold_ho = {}
    for fold in splits.folds:
        ho = fold.held_out_indices
        per_fold_ho[fold.fold_id] = ho
        fold_evals.append(
            evaluate_fold_predictions(
                fold_id=fold.fold_id,
                y_true=y_arr[ho],
                y_prob_positive=dummy_prob[ho],
                derive_predictions_from_probabilities=True,
                split_fingerprint=splits.split_fingerprint,
            )
        )

    verified = evaluate_verified_split_oof_predictions(
        dataset_context=syn_ctx,
        split_collection=splits,
        oof_row_indices=np.arange(n_rows),
        y_true=y_arr,
        y_prob_positive=dummy_prob,
        fold_results=fold_evals,
        per_fold_held_out_indices=per_fold_ho,
        derive_predictions_from_probabilities=True,
    )
    assert verified.patient_overlap_checked_by_upstream_split is True

    bad_ho = dict(per_fold_ho)
    bad_ho[0], bad_ho[1] = per_fold_ho[1], per_fold_ho[0]
    with pytest.raises(MetricValidationError) as exc_swap:
        evaluate_verified_split_oof_predictions(
            dataset_context=syn_ctx,
            split_collection=splits,
            oof_row_indices=np.arange(n_rows),
            y_true=y_arr,
            y_prob_positive=dummy_prob,
            fold_results=fold_evals,
            per_fold_held_out_indices=bad_ho,
            derive_predictions_from_probabilities=True,
        )
    assert exc_swap.value.code == MetricErrorCode.INVALID_OOF_COVERAGE


def test_p7_obs_05_probability_tolerance_and_threshold_tie_semantics() -> None:
    y_proba = np.array([[0.7, 0.3], [0.5, 0.5], [0.3, 0.7]], dtype=np.float64)
    for bad_tol in (float("nan"), float("inf"), -1e-6, 0.0, 1e-4, 0.5, True):
        with pytest.raises(MetricValidationError) as exc:
            extract_positive_class_probabilities(y_proba, classes=[0, 1], row_sum_tolerance=bad_tol)
        assert exc.value.code == MetricErrorCode.INVALID_THRESHOLD_CONFIGURATION

    preds = derive_binary_predictions_from_probabilities([0.499999, 0.5, 0.500001])
    assert preds.tolist() == [0, 1, 1]


def test_fit_budget_exhaustion_blocks_in_disposable_ledger(tmp_path: Path) -> None:
    disp_ledger = tmp_path / "sim_ledger.json"
    initialize_simulation_ledger(disp_ledger, simulated_authorization_allowance=0)
    with pytest.raises(TrainingPipelineError) as exc:
        reserve_simulated_fit_in_ledger(
            disp_ledger,
            reservation_id="sim_res_01",
            model_type="logistic_regression",
            fold_id=0,
        )
    assert exc.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED
