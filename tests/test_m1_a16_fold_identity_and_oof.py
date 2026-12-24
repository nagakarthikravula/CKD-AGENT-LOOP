"""M1-A16 / M1-A17 Fold-resolved identity recomputation, OOF integration & mismatch tests (0 fits)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.metric_aggregation import assemble_and_evaluate_trusted_oof_from_records
from ml.metric_validation import MetricErrorCode, MetricValidationError
from ml.model_factory import (
    ModelPipelineBundle,
    build_model_pipeline,
    compute_independent_fold_resolved_fingerprint,
    verify_effective_pipeline_configuration,
)
from ml.training_accounting import predictive_fit_tripwire
from ml.training_execution import execute_grouped_training_folds
from ml.training_pipeline import build_synthetic_research_fixture_context
from ml.training_results import (
    ExpectedFoldIdentity,
    TrustedFoldPredictionRecord,
)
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


def _issue_diagnostic_nonfitting_fold_record(
    *,
    fold_id: int,
    syn_ctx,
    splits,
    req_fp: str,
    eff_sha: str,
    fold_fp: str,
    ho_idx: np.ndarray,
    probs: np.ndarray,
) -> TrustedFoldPredictionRecord:
    """Issue non-fitting diagnostic record with non-null fold_resolved_fingerprint (never genuine provenance)."""
    return TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
        fold_id=fold_id,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        effective_config_sha256=eff_sha,
        fold_resolved_fingerprint=fold_fp,
        held_out_indices=ho_idx,
        y_prob_positive=probs,
        prediction_source="derived_from_threshold_gte_0.5",
    )


def test_p8_a15_05_reproduces_m1a15_none_mismatch_and_verifies_corrected_per_fold_integration(tmp_path: Path) -> None:
    """Reproduce original None-vs-non-null OOF mismatch and verify corrected ExpectedFoldIdentity mapping (0 fits)."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=25)
    splits = build_grouped_cv_splits(syn_ctx)
    req = ResearchTrainingRequest(
        campaign_id="cmp_a16_oof",
        trial_id="trial_logreg",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2"},
        weighting_policy="balanced",
        dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
    )
    vcfg, w_res = validate_training_request(req)
    bundle = build_model_pipeline(
        req.model_type, dict(req.hyperparameters), weighting_policy=req.weighting_policy
    )
    eff_diag = verify_effective_pipeline_configuration(bundle, expected_config_fingerprint=vcfg.config_fingerprint)
    ind_fold_fp = compute_independent_fold_resolved_fingerprint(vcfg, w_res)
    assert bundle.fold_resolved_fingerprint == ind_fold_fp
    assert eff_diag["fold_resolved_fingerprint"] == ind_fold_fp
    eff_sha = eff_diag["effective_config_sha256"]

    y_arr = syn_ctx.y.to_numpy(dtype=np.int64)
    records = []
    expected_map: dict[int, ExpectedFoldIdentity] = {}
    for f in splits.folds:
        ho = f.held_out_indices
        probs = np.where(y_arr[ho] == 1, 0.72 + 0.01 * (ho % 5), 0.28 - 0.01 * (ho % 5))
        records.append(
            _issue_diagnostic_nonfitting_fold_record(
                fold_id=f.fold_id,
                syn_ctx=syn_ctx,
                splits=splits,
                req_fp=vcfg.config_fingerprint,
                eff_sha=eff_sha,
                fold_fp=ind_fold_fp,
                ho_idx=ho,
                probs=probs,
            )
        )
        expected_map[f.fold_id] = ExpectedFoldIdentity(
            fold_id=f.fold_id,
            ordered_held_out_indices=tuple(int(x) for x in ho.tolist()),
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint=vcfg.config_fingerprint,
            fold_resolved_fingerprint=ind_fold_fp,
            effective_config_sha256=eff_sha,
            prediction_source="derived_from_threshold_gte_0.5",
        )

    # 1. Original buggy None invocation FAILS both in nonfitting test mode (mismatch) & genuine mode (None prohibited)
    with pytest.raises(MetricValidationError) as exc_orig_bug:
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=records,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_effective_config_sha256=eff_sha,
            expected_fold_resolved_fingerprint=None,
            allow_synthetic_nonfitting_test=True,
        )
    assert exc_orig_bug.value.code == MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY

    # Genuine OOF mode rejects None & rejects synthetic nonfitting records
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=records,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_effective_config_sha256=eff_sha,
            expected_fold_resolved_fingerprint=None,
            allow_synthetic_nonfitting_test=False,
        )
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=records,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_effective_config_sha256=eff_sha,
            expected_fold_identities=expected_map,
            allow_synthetic_nonfitting_test=False,
        )

    # 2. Corrected per-fold ExpectedFoldIdentity mapping PASSES for simulation/diagnostic OOF verification
    bundle_out, fold_evals = assemble_and_evaluate_trusted_oof_from_records(
        dataset_context=syn_ctx,
        split_collection=splits,
        fold_records=records,
        expected_config_fingerprint=vcfg.config_fingerprint,
        expected_effective_config_sha256=eff_sha,
        expected_fold_identities=expected_map,
        allow_synthetic_nonfitting_test=True,
    )
    assert len(fold_evals) == 5
    assert bundle_out.patient_overlap_checked_by_upstream_split is True

    # 3. Distinct per-fold expected identities ALSO supported & cross-fold substitution rejected
    distinct_recs = []
    distinct_map = {}
    for f in splits.folds:
        ho = f.held_out_indices
        probs = np.where(y_arr[ho] == 1, 0.72, 0.28)
        xb = build_model_pipeline(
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
            training_labels=y_arr[f.train_indices],
        )
        fp_fold = xb.fold_resolved_fingerprint
        assert fp_fold is not None
        eff_fold = verify_effective_pipeline_configuration(xb, require_active_development_domain=False)["effective_config_sha256"]
        distinct_recs.append(
            _issue_diagnostic_nonfitting_fold_record(
                fold_id=f.fold_id,
                syn_ctx=syn_ctx,
                splits=splits,
                req_fp=xb.config_fingerprint,
                eff_sha=eff_fold,
                fold_fp=fp_fold,
                ho_idx=ho,
                probs=probs,
            )
        )
        distinct_map[f.fold_id] = ExpectedFoldIdentity(
            fold_id=f.fold_id,
            ordered_held_out_indices=tuple(int(x) for x in ho.tolist()),
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint=xb.config_fingerprint,
            fold_resolved_fingerprint=fp_fold,
            effective_config_sha256=eff_fold,
            prediction_source="derived_from_threshold_gte_0.5",
        )

    b_distinct, _ = assemble_and_evaluate_trusted_oof_from_records(
        dataset_context=syn_ctx,
        split_collection=splits,
        fold_records=distinct_recs,
        expected_config_fingerprint=distinct_recs[0].requested_config_fingerprint,
        expected_effective_config_sha256=distinct_recs[0].effective_config_sha256,
        expected_fold_identities=distinct_map,
        allow_synthetic_nonfitting_test=True,
    )
    assert b_distinct.patient_overlap_checked_by_upstream_split is True

    # Negative: Wrong expected identity & cross-fold substitution rejected
    wrong_exp_map = dict(expected_map)
    wrong_exp_map[0] = replace(expected_map[0], fold_resolved_fingerprint="e" * 64)
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=records,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_effective_config_sha256=eff_sha,
            expected_fold_identities=wrong_exp_map,
            allow_synthetic_nonfitting_test=True,
        )

    if len({r.fold_resolved_fingerprint for r in distinct_recs}) > 1:
        cross_fold_exp = dict(distinct_map)
        cross_fold_exp[0] = replace(distinct_map[0], fold_resolved_fingerprint=distinct_map[1].fold_resolved_fingerprint, effective_config_sha256=distinct_map[1].effective_config_sha256)
        with pytest.raises(MetricValidationError):
            assemble_and_evaluate_trusted_oof_from_records(
                dataset_context=syn_ctx,
                split_collection=splits,
                fold_records=distinct_recs,
                expected_config_fingerprint=distinct_recs[0].requested_config_fingerprint,
                expected_effective_config_sha256=distinct_recs[0].effective_config_sha256,
                expected_fold_identities=cross_fold_exp,
                allow_synthetic_nonfitting_test=True,
            )


def test_p8_a15_05_bundle_fold_resolved_fingerprint_mutation_rejected_at_gate(tmp_path: Path) -> None:
    """Mutating bundle.fold_resolved_fingerprint to None or forged value fails pre-fit verification gate."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    splits = build_grouped_cv_splits(syn_ctx)
    req = ResearchTrainingRequest(
        campaign_id="cmp_gate_fp",
        trial_id="trial_gate_fp",
        model_type="random_forest",
        hyperparameters={"n_estimators": 100, "max_depth": 4, "min_samples_split": 2, "min_samples_leaf": 1, "max_features": "sqrt"},
        weighting_policy="balanced_subsample",
        dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
    )
    vcfg, w_res = validate_training_request(req, runtime_n_jobs=1)
    ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        runtime_n_jobs=1,
    )

    def _tamper_fold_fp(fid: int, bundle: ModelPipelineBundle) -> ModelPipelineBundle:
        return replace(bundle, fold_resolved_fingerprint="0" * 64) if fid == 0 else bundle

    def _null_fold_fp(fid: int, bundle: ModelPipelineBundle) -> ModelPipelineBundle:
        return replace(bundle, fold_resolved_fingerprint=None) if fid == 0 else bundle

    for hook in (_tamper_fold_fp, _null_fold_fp):
        with predictive_fit_tripwire() as trip:
            with pytest.raises(TrainingPipelineError) as exc:
                execute_grouped_training_folds(
                    request=req,
                    execution_context=ctx,
                    validated_config=vcfg,
                    weighting_resolution=w_res,
                    dataset_context=syn_ctx,
                    split_collection=splits,
                    budget_tracker=FitBudgetTracker(max_fit_attempts=0),
                    _internal_bundle_hook=hook,
                    _internal_nonfitting_double_predictor=lambda f, X, h: ((0, 1), np.full((len(h), 2), 0.5), np.ones(len(h), dtype=np.int64)),
                )
            assert exc.value.code == TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH
            assert trip.actual_underlying_predictive_fits == 0
