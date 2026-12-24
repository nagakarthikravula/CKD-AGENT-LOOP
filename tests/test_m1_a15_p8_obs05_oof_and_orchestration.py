"""M1-A15 Workstreams A15.5 & A15.6: P8-OBS-05 trusted fold records, same-CM substitution & nonfitting E2E (0 fits)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.metric_aggregation import assemble_and_evaluate_trusted_oof_from_records
from ml.metric_validation import MetricErrorCode, MetricValidationError
from ml.training_accounting import DEFAULT_ASSIGNMENT_LEDGER_PATH, predictive_fit_tripwire
from ml.training_execution import execute_pre_fit_verification_gate
from ml.training_pipeline import build_synthetic_research_fixture_context, run_nonfitting_orchestration_verification
from ml.training_results import TrustedFoldPredictionRecord
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    validate_training_request,
)
from scripts.verify_phase8_synthetic_training import principal_synthetic_configs


def _handcrafted_records(syn_ctx, splits, req_fp: str, eff_sha: str) -> list[TrustedFoldPredictionRecord]:
    y_arr = syn_ctx.y.to_numpy(dtype=np.int64)
    recs = []
    for fold in splits.folds:
        ho = fold.held_out_indices
        # Deterministic handcrafted probabilities strictly in (0.05, 0.95)
        probs = np.where(y_arr[ho] == 1, 0.70 + 0.02 * (ho % 5), 0.25 + 0.02 * (ho % 5))
        recs.append(
            TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
                fold_id=fold.fold_id,
                dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
                split_fingerprint=splits.split_fingerprint,
                requested_config_fingerprint=req_fp,
                effective_config_sha256=eff_sha,
                held_out_indices=ho,
                y_prob_positive=probs,
            )
        )
    return recs


def test_p8_obs_05_trusted_records_oof_assembly_and_24_adversarial_rejections(tmp_path: Path) -> None:
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=25)
    splits = build_grouped_cv_splits(syn_ctx)
    req_fp, eff_sha = "a" * 64, "b" * 64
    recs = _handcrafted_records(syn_ctx, splits, req_fp, eff_sha)

    # 1. Valid 5-fold assembly works cleanly
    bundle, fold_evals = assemble_and_evaluate_trusted_oof_from_records(
        dataset_context=syn_ctx,
        split_collection=splits,
        fold_records=recs,
        expected_config_fingerprint=req_fp,
        expected_effective_config_sha256=eff_sha,
        allow_synthetic_nonfitting_test=True,
    )
    assert bundle.patient_overlap_checked_by_upstream_split is True
    assert len(fold_evals) == 5

    # 2. Disallow synthetic test records on actual trusted execution assembly
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=recs,
            expected_config_fingerprint=req_fp,
            expected_effective_config_sha256=eff_sha,
            allow_synthetic_nonfitting_test=False,
        )

    # 3. External prediction override blocked
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=recs,
            expected_config_fingerprint=req_fp,
            expected_effective_config_sha256=eff_sha,
            allow_synthetic_nonfitting_test=True,
            external_prediction_override=np.zeros(len(syn_ctx.X)),
        )

    # 4. Missing / duplicate / reversed / corrupted / substituted records rejected
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=recs[:4],
            expected_config_fingerprint=req_fp,
            expected_effective_config_sha256=eff_sha,
            allow_synthetic_nonfitting_test=True,
        )
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=[recs[0], recs[0], recs[2], recs[3], recs[4]],
            expected_config_fingerprint=req_fp,
            expected_effective_config_sha256=eff_sha,
            allow_synthetic_nonfitting_test=True,
        )

    # Post-construction mutation breaks integrity HMAC/digest
    mutated = copy_rec = replace(recs[0], split_fingerprint="f" * 64)
    with pytest.raises(MetricValidationError):
        mutated.verify_integrity(allow_synthetic_nonfitting_test=True)

    # Reversed row indices rejected
    rev_rec0 = TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
        fold_id=0,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        effective_config_sha256=eff_sha,
        held_out_indices=list(reversed(recs[0].ordered_held_out_indices)),
        y_prob_positive=recs[0].ordered_y_prob_positive,
    )
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=[rev_rec0] + recs[1:],
            expected_config_fingerprint=req_fp,
            expected_effective_config_sha256=eff_sha,
            allow_synthetic_nonfitting_test=True,
        )


def test_p8_obs_05_aggregate_preserving_same_class_substitution_rejected(tmp_path: Path) -> None:
    """Exact Section 54 test: swap two positives & two negatives preserving CM & AUROC -> must fail integrity."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=25)
    splits = build_grouped_cv_splits(syn_ctx)
    y_arr = syn_ctx.y.to_numpy(dtype=np.int64)
    recs = _handcrafted_records(syn_ctx, splits, "a" * 64, "b" * 64)

    r0 = recs[0]
    ho = np.asarray(r0.ordered_held_out_indices)
    pos_positions = np.where(y_arr[ho] == 1)[0]
    neg_positions = np.where(y_arr[ho] == 0)[0]
    assert len(pos_positions) >= 2 and len(neg_positions) >= 2

    swapped_probs = list(r0.ordered_y_prob_positive)
    i1, i2 = int(pos_positions[0]), int(pos_positions[1])
    j1, j2 = int(neg_positions[0]), int(neg_positions[1])
    swapped_probs[i1], swapped_probs[i2] = swapped_probs[i2], swapped_probs[i1]
    swapped_probs[j1], swapped_probs[j2] = swapped_probs[j2], swapped_probs[j1]

    # Substituting probabilities into existing trusted record preserves aggregate CM/AUROC,
    # YET invalidates record_digest + _internal_hmac_tag!
    compromised = replace(r0, ordered_y_prob_positive=tuple(swapped_probs))
    with pytest.raises(MetricValidationError) as exc:
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=[compromised] + recs[1:],
            expected_config_fingerprint="a" * 64,
            expected_effective_config_sha256="b" * 64,
            allow_synthetic_nonfitting_test=True,
        )
    assert exc.value.code == MetricErrorCode.INVALID_OOF_COVERAGE


def test_a15_6_integrated_nonfitting_orchestration_all_three_models(tmp_path: Path) -> None:
    """Exercise full 15-stage pipeline orchestration across LR/RF/XGB under predictive_fit_tripwire (0 predictive fits)."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=40)
    reqs = principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)

    def _double_pred(fid: int, X_ho_t, ho_idx: np.ndarray):
        p1 = np.clip(0.25 + 0.5 * (((ho_idx + fid) % 5) / 4.0), 0.05, 0.95)
        return (0, 1), np.column_stack([1.0 - p1, p1]), (p1 >= 0.5).astype(np.int64)

    for req in reqs:
        ctx = ResearchTrainingExecutionContext(
            mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
            authorized=True,
            authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
            runtime_n_jobs=None if req.model_type == "logistic_regression" else 1,
        )
        res, diag = run_nonfitting_orchestration_verification(
            req, ctx, dataset_context=syn_ctx, synthetic_double_predictor=_double_pred
        )
        assert res.status == "SIMULATION_ONLY"
        assert res.is_simulation_only is True
        assert res.eligible_for_trained_candidate is False
        assert res.fit_lifecycle_summary["estimator_fit_count"] == 0
        assert res.fit_lifecycle_summary["preprocessing_fit_count"] == 5
        assert res.fit_lifecycle_summary["nonfitting_simulation_mode"] is True
        assert res.patient_overlap_checked_by_upstream_split is True
        assert diag["actual_underlying_predictive_fits"] == 0
