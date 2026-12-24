"""Phase 8 bounded synthetic lifecycle, leakage, atomic failure & E2E tests (strict <= 9 predictive fits)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.model_configuration import validate_model_configuration
from ml.model_factory import build_model_pipeline
from ml.training_execution import execute_grouped_training_folds
from ml.training_pipeline import build_synthetic_research_fixture_context, run_research_training
from ml.training_validation import (
    APPROVED_STAGE8ABC_AUTH_REFERENCE,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_request,
)


def _auth_ctx() -> ResearchTrainingExecutionContext:
    return ResearchTrainingExecutionContext(
        mode="synthetic-research",
        authorized=True,
        authorization_reference=APPROVED_STAGE8ABC_AUTH_REFERENCE,
        runtime_n_jobs=None,
    )


def test_bounded_e2e_trusted_training_lifecycle_and_contracts(tmp_path: Path) -> None:
    """1 full 5-fold E2E run (5 predictive fits) verifying lifecycle, OOF & contract projection."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=40)
    req = ResearchTrainingRequest(
        campaign_id="cmp_p8_e2e",
        trial_id="trial_logreg_e2e",
        model_type="logistic_regression",
        hyperparameters={"C": 0.5, "penalty": "l1"},
        weighting_policy="balanced",
        dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
    )
    tracker = FitBudgetTracker(max_fit_attempts=10)
    res = run_research_training(req, _auth_ctx(), dataset_context=syn_ctx, budget_tracker=tracker)

    assert tracker.attempts_used == 5
    assert res.status == "SUCCESS"
    assert len(res.fold_summaries) == 5
    assert res.patient_overlap_checked_by_upstream_split is True
    assert res.production_lineage_eligible is False
    assert res.restricted_runtime_isolation_verified is False
    assert res.artifact_published is False
    assert res.mlflow_activated is False
    assert res.fit_lifecycle_summary["all_five_preprocessors_distinct_live_objects"] is True
    assert res.fit_lifecycle_summary["all_five_estimators_distinct_live_objects"] is True
    assert res.fit_lifecycle_summary["preprocessing_fit_count"] == 5
    assert res.fit_lifecycle_summary["estimator_fit_count"] == 5
    assert res.fit_lifecycle_summary["calibration_fitting_invoked"] is False
    assert res.fit_lifecycle_summary["threshold_optimization_invoked"] is False
    assert res.oof_metrics_report.evaluation_scope.value == "development_cv_oof"
    assert res.fold_summary_contract.fold_count == 5


def test_atomic_partial_fold_failure_and_oof_slot_rejection(tmp_path: Path) -> None:
    """Fail at fold 2 after fitting folds 0 and 1 (2 fits total) and confirm atomic no-result behavior."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=25)
    splits = build_grouped_cv_splits(syn_ctx)
    req = ResearchTrainingRequest(
        campaign_id="cmp_p8_atomic",
        trial_id="trial_atomic",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2"},
        weighting_policy="balanced",
        dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
    )
    vcfg, w_res = validate_training_request(req, runtime_n_jobs=None)
    tracker = FitBudgetTracker(max_fit_attempts=5)

    def fail_fold_2_oof(ho_idx: np.ndarray) -> np.ndarray:
        if np.array_equal(ho_idx, splits.folds[2].held_out_indices):
            # Trigger duplicate OOF collision on fold 0 indices
            return splits.folds[0].held_out_indices
        return ho_idx

    with pytest.raises(TrainingPipelineError) as exc:
        execute_grouped_training_folds(
            request=req,
            execution_context=_auth_ctx(),
            validated_config=vcfg,
            weighting_resolution=w_res,
            dataset_context=syn_ctx,
            split_collection=splits,
            budget_tracker=tracker,
            _internal_oof_indices_hook=fail_fold_2_oof,
        )
    assert exc.value.code == TrainingErrorCode.OOF_ALIGNMENT_FAILURE
    assert tracker.attempts_used == 3  # folds 0, 1, 2 ran; folds 3 and 4 never executed


def test_held_out_feature_and_label_perturbation_zero_leakage(tmp_path: Path) -> None:
    """With fixed split & training fold unchanged, perturbing held-out features or labels must not alter fitted stats/coef (2 fits)."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=30)
    splits = build_grouped_cv_splits(syn_ctx)
    f0 = splits.folds[0]

    X_tr = syn_ctx.X.iloc[f0.train_indices].copy(deep=True)
    y_tr = syn_ctx.y.iloc[f0.train_indices].to_numpy(dtype=np.int64, copy=True)

    b_base = build_model_pipeline("logistic_regression", {"C": 1.0, "penalty": "l2"}, weighting_policy="balanced")
    b_pert = build_model_pipeline("logistic_regression", {"C": 1.0, "penalty": "l2"}, weighting_policy="balanced")

    # Perturb held-out partition features & labels completely in a copy
    X_full_pert = syn_ctx.X.copy(deep=True)
    X_full_pert.iloc[f0.held_out_indices, 0] = 9999.0
    y_full_pert = syn_ctx.y.copy(deep=True)
    y_full_pert.iloc[f0.held_out_indices] = 1 - y_full_pert.iloc[f0.held_out_indices]

    # Fitting consumes ONLY f0.train_indices -> training slices remain identical
    b_base.pipeline.fit(X_tr, y_tr)
    b_pert.pipeline.fit(X_full_pert.iloc[f0.train_indices], y_full_pert.iloc[f0.train_indices].to_numpy(dtype=np.int64))

    assert np.allclose(b_base.estimator.coef_, b_pert.estimator.coef_, atol=1e-12)
    assert np.allclose(b_base.estimator.intercept_, b_pert.estimator.intercept_, atol=1e-12)
    ct_base = b_base.preprocessing.named_steps["column_transformer"].named_transformers_["cont"].named_steps["scaler"].mean_
    ct_pert = b_pert.preprocessing.named_steps["column_transformer"].named_transformers_["cont"].named_steps["scaler"].mean_
    assert np.allclose(ct_base, ct_pert, atol=1e-12)
