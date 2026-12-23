"""M1-A17 / M1-A17.1 P8-A16-02 + P8-A17-01/02: Closed signing boundary, execution authority & simulation ineligibility (0 fits)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.metric_aggregation import assemble_and_evaluate_trusted_oof_from_records
from ml.metric_validation import MetricErrorCode, MetricValidationError
from ml.model_factory import build_model_pipeline
from ml.training_accounting import (
    initialize_genuine_assignment_ledger,
    initialize_simulation_ledger,
    load_assignment_ledger,
    predictive_fit_tripwire,
    reserve_simulated_fit_in_ledger,
    finalize_simulated_ledger_reservation,
)
import ml.training_execution as te_mod
import ml.training_results as tr_mod
from ml.training_pipeline import (
    build_synthetic_research_fixture_context,
    run_nonfitting_orchestration_verification,
    run_research_training,
)
from ml.training_results import (
    RESULT_CLASS_SIMULATION_ONLY,
    SYNTHETIC_NONFITTING_RECORD_PROVENANCE,
    TRUSTED_FOLD_RECORD_PROVENANCE,
    FoldExecutionLifecycle,
    TrustedFoldPredictionRecord,
    project_diagnostic_simulation_metrics,
    project_trained_candidate_summary,
)
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
)
from scripts.verify_phase8_synthetic_training import principal_synthetic_configs


def test_p8_a17_01_02_signing_boundary_closed_and_execution_authority_enforced(tmp_path: Path) -> None:
    """Verify P8-A17-01 & P8-A17-02 Sections 3-5 requirements in non-fitting scope (0 fits)."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    splits = build_grouped_cv_splits(syn_ctx)
    ho = splits.folds[0].held_out_indices
    idx_tup = tuple(int(x) for x in ho.tolist())
    probs = np.full(len(ho), 0.7, dtype=np.float64)
    prob_tup = tuple(float(x) for x in probs.tolist())
    preds = np.ones(len(ho), dtype=np.int64)
    pred_tup = tuple(int(x) for x in preds.tolist())
    req_fp, eff_sha, fold_fp = "a" * 64, "b" * 64, "c" * 64

    # 1. Historical unrestricted lower-level signing methods & callback hooks no longer exist
    assert not hasattr(TrustedFoldPredictionRecord, "_build_record")
    assert not hasattr(TrustedFoldPredictionRecord, "_issue_from_controlled_execution")
    assert not hasattr(tr_mod, "_compute_record_digest_and_hmac")
    assert not hasattr(tr_mod, "_register_genuine_record_hmac_verifier")
    assert not hasattr(tr_mod, "_genuine_record_hmac_verifier")

    # 2. Caller-selected provenance cannot promote simulation/diagnostic constructors or records
    with pytest.raises(TypeError):
        TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(  # type: ignore[call-arg]
            fold_id=0,
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint=req_fp,
            effective_config_sha256=eff_sha,
            held_out_indices=ho,
            y_prob_positive=probs,
            provenance_kind=TRUSTED_FOLD_RECORD_PROVENANCE,
        )

    syn_rec = TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
        fold_id=0,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        effective_config_sha256=eff_sha,
        fold_resolved_fingerprint=fold_fp,
        held_out_indices=ho,
        y_prob_positive=probs,
    )
    assert syn_rec.record_provenance_kind == SYNTHETIC_NONFITTING_RECORD_PROVENANCE
    with pytest.raises(MetricValidationError):
        syn_rec.verify_integrity(allow_synthetic_nonfitting_test=False)
    # Promoting provenance field on signed synthetic record fails both kind & separated genuine HMAC verification
    promoted = dataclasses.replace(
        syn_rec,
        record_provenance_kind=TRUSTED_FOLD_RECORD_PROVENANCE,
        reservation_id="forged_res",
        issuance_capability_id="d" * 64,
    )
    with pytest.raises(MetricValidationError):
        promoted.verify_integrity(allow_synthetic_nonfitting_test=False)

    # 3. Direct constructor / diagnostic lifecycle cannot obtain genuine provenance
    with pytest.raises(MetricValidationError):
        TrustedFoldPredictionRecord.create_from_trusted_execution(
            fold_id=0,
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint=req_fp,
            effective_config_sha256=eff_sha,
            fold_resolved_fingerprint=fold_fp,
            held_out_indices=ho,
            y_prob_positive=probs,
            y_pred=preds,
        )

    forged_direct = TrustedFoldPredictionRecord(
        fold_id=0,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        effective_config_sha256=eff_sha,
        fold_resolved_fingerprint=fold_fp,
        ordered_held_out_indices=idx_tup,
        ordered_y_prob_positive=prob_tup,
        ordered_y_pred=pred_tup,
        sample_count=len(idx_tup),
        prediction_source="derived_from_threshold_gte_0.5",
        metric_definition_protocol_version=syn_rec.metric_definition_protocol_version,
        record_provenance_kind=TRUSTED_FOLD_RECORD_PROVENANCE,
        reservation_id="forged_res",
        issuance_capability_id="e" * 64,
        record_digest=syn_rec.record_digest,
        _internal_hmac_tag="0" * 64,
    )
    with pytest.raises(MetricValidationError):
        forged_direct.verify_integrity(allow_synthetic_nonfitting_test=False)

    lc_caller = FoldExecutionLifecycle(
        fold_id=0,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        effective_config_sha256=eff_sha,
        fold_resolved_fingerprint=fold_fp,
        is_simulation_only=False,
    )
    lc_caller.mark_fold_context_validated(fold_id=0)
    lc_caller.mark_configuration_verified(eff_sha=eff_sha, fold_fp=fold_fp)
    lc_caller.mark_fit_reserved(reservation_id="res_single_use")
    lc_caller.mark_fit_completed(succeeded=True)
    lc_caller.mark_held_out_prediction_completed(prediction_op_id="pred_single_use")
    lc_caller.mark_predictions_validated()
    with pytest.raises(MetricValidationError) as exc_caller_lc:
        lc_caller.issue_trusted_fold_record(held_out_indices=ho, y_prob_positive=probs, y_pred=preds)
    assert exc_caller_lc.value.code == MetricErrorCode.INVALID_OOF_COVERAGE

    # 4, 5, 6. Fabricated/unregistered state, prediction substitution, unrelated identity, revoked/reused authority rejected
    unfitted_bundle = build_model_pipeline("logistic_regression", {"C": 1.0, "penalty": "l2"}, weighting_policy="balanced")
    gen_zero_ledger = tmp_path / "gen_zero.json"
    initialize_genuine_assignment_ledger(gen_zero_ledger, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    gen_zero_snap = load_assignment_ledger(gen_zero_ledger)
    sim_ledger = tmp_path / "sim_issuance.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=3)
    reserve_simulated_fit_in_ledger(sim_ledger, reservation_id="sim_res_0", execution_id="exec_0", model_type="logistic_regression", fold_id=0)
    sim_snap = finalize_simulated_ledger_reservation(sim_ledger, reservation_id="sim_res_0", final_status="SUCCEEDED")

    fabricated_state = te_mod._ControlledFoldExecutionState(
        execution_id="exec_0",
        model_type="logistic_regression",
        fold_id=0,
        reservation_id="sim_res_0",
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        split_fingerprint=splits.split_fingerprint,
        requested_config_fingerprint=req_fp,
        fold_resolved_fingerprint=fold_fp,
        effective_config_sha256=eff_sha,
        ledger_target=gen_zero_ledger,
        pipeline_obj_id=id(unfitted_bundle.pipeline),
        estimator_obj_id=id(unfitted_bundle.estimator),
        reserved=True,
        fit_completed=True,
        finalized=True,
        prediction_completed=True,
        prediction_op_id="pred_fabricated",
        values_binding_sha256=te_mod._compute_values_binding_digest(idx_tup, prob_tup, pred_tup),
    )

    # 4a. Unregistered fabricated state rejected
    with pytest.raises(MetricValidationError):
        te_mod._verify_execution_owned_issuance_authority(
            fold_state=fabricated_state,
            execution_id="exec_0",
            model_type="logistic_regression",
            fold_id=0,
            reservation_id="sim_res_0",
            finalized_ledger_snapshot=sim_snap,
            pipeline=unfitted_bundle.pipeline,
            estimator=unfitted_bundle.estimator,
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint=req_fp,
            fold_resolved_fingerprint=fold_fp,
            effective_config_sha256=eff_sha,
            ordered_indices=idx_tup,
            ordered_probs=prob_tup,
            ordered_preds=pred_tup,
        )

    # Even if registered temporarily in test, must fail on:
    # (a) prediction substitution, (b) unrelated fold/execution, (c) zero-allowance ledger, (d) revoked/consumed
    te_mod._ACTIVE_CONTROLLED_FOLD_STATES[id(fabricated_state)] = fabricated_state
    try:
        alt_probs = tuple(0.65 for _ in prob_tup)
        for overrides in (
            {"ordered_probs": alt_probs},
            {"execution_id": "exec_other"},
            {"fold_id": 1},
            {"dataset_canonical_fingerprint": "f" * 64},
            {},  # fails zero-allowance / missing reservation / unfitted checks
        ):
            kw = dict(
                fold_state=fabricated_state,
                execution_id="exec_0",
                model_type="logistic_regression",
                fold_id=0,
                reservation_id="sim_res_0",
                finalized_ledger_snapshot=gen_zero_snap,
                pipeline=unfitted_bundle.pipeline,
                estimator=unfitted_bundle.estimator,
                dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
                split_fingerprint=splits.split_fingerprint,
                requested_config_fingerprint=req_fp,
                fold_resolved_fingerprint=fold_fp,
                effective_config_sha256=eff_sha,
                ordered_indices=idx_tup,
                ordered_probs=prob_tup,
                ordered_preds=pred_tup,
            )
            kw.update(overrides)
            with pytest.raises(MetricValidationError):
                te_mod._verify_execution_owned_issuance_authority(**kw)  # type: ignore[arg-type]

        fabricated_state.revoke()
        with pytest.raises(MetricValidationError):
            te_mod._verify_execution_owned_issuance_authority(
                fold_state=fabricated_state,
                execution_id="exec_0",
                model_type="logistic_regression",
                fold_id=0,
                reservation_id="sim_res_0",
                finalized_ledger_snapshot=gen_zero_snap,
                pipeline=unfitted_bundle.pipeline,
                estimator=unfitted_bundle.estimator,
                dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
                split_fingerprint=splits.split_fingerprint,
                requested_config_fingerprint=req_fp,
                fold_resolved_fingerprint=fold_fp,
                effective_config_sha256=eff_sha,
                ordered_indices=idx_tup,
                ordered_probs=prob_tup,
                ordered_preds=pred_tup,
            )
    finally:
        fabricated_state.revoke()

    # 7. Zero-fit genuine execution remains strictly denied before fit or signing
    req = principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)[0]
    with predictive_fit_tripwire() as trip:
        with pytest.raises(TrainingPipelineError) as exc_deny:
            run_research_training(
                req,
                ResearchTrainingExecutionContext(
                    mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
                    authorized=True,
                    authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
                ),
                dataset_context=syn_ctx,
            )
        assert exc_deny.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
        assert trip.actual_underlying_predictive_fits == 0


def test_a16_9_simulation_result_ineligible_for_candidate_and_separated_as_diagnostic(tmp_path: Path) -> None:
    """Complete 5-fold simulation result preserves integrity/OOF compatibility and rejects candidate promotion (0 fits)."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=40)
    req = principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)[0]
    ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    )

    def _double_pred(fid: int, X_ho_t, ho_idx: np.ndarray):
        p1 = np.clip(0.25 + 0.5 * (((ho_idx + fid) % 5) / 4.0), 0.05, 0.95)
        return (0, 1), np.column_stack([1.0 - p1, p1]), (p1 >= 0.5).astype(np.int64)

    with predictive_fit_tripwire() as trip:
        sim_res, _ = run_nonfitting_orchestration_verification(
            req, ctx, dataset_context=syn_ctx, synthetic_double_predictor=_double_pred
        )
        assert trip.actual_underlying_predictive_fits == 0

    assert sim_res.status == "SIMULATION_ONLY"
    assert sim_res.result_classification == RESULT_CLASS_SIMULATION_ONLY
    assert sim_res.is_simulation_only is True
    assert sim_res.eligible_for_trained_candidate is False

    with pytest.raises(TrainingPipelineError) as exc_proj:
        project_trained_candidate_summary(sim_res)
    assert exc_proj.value.code == TrainingErrorCode.INVALID_TRAINING_REQUEST

    with pytest.raises(TrainingPipelineError):
        dataclasses.replace(sim_res, status="SUCCESS", is_simulation_only=False, eligible_for_trained_candidate=True)

    diag_proj = project_diagnostic_simulation_metrics(sim_res)
    assert diag_proj["diagnostic_only"] is True
    assert diag_proj["eligible_for_trained_candidate"] is False
    assert diag_proj["provisional_agent_activation_allowed"] is False

    # OOF compatibility preserved for explicit synthetic nonfitting records (rejected in genuine mode)
    splits = build_grouped_cv_splits(syn_ctx)
    recs = [
        TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
            fold_id=f.fold_id,
            dataset_canonical_fingerprint=syn_ctx.canonical_dataset_fingerprint,
            split_fingerprint=splits.split_fingerprint,
            requested_config_fingerprint="a" * 64,
            effective_config_sha256="b" * 64,
            fold_resolved_fingerprint="c" * 64,
            held_out_indices=f.held_out_indices,
            y_prob_positive=np.full(len(f.held_out_indices), 0.65),
        )
        for f in splits.folds
    ]
    bundle, fold_evals = assemble_and_evaluate_trusted_oof_from_records(
        dataset_context=syn_ctx,
        split_collection=splits,
        fold_records=recs,
        expected_config_fingerprint="a" * 64,
        expected_effective_config_sha256="b" * 64,
        expected_fold_resolved_fingerprint="c" * 64,
        allow_synthetic_nonfitting_test=True,
    )
    assert len(fold_evals) == 5 and bundle.pooled_oof_evaluation.sample_count == len(syn_ctx.X)
    with pytest.raises(MetricValidationError):
        assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=syn_ctx,
            split_collection=splits,
            fold_records=recs,
            expected_config_fingerprint="a" * 64,
            expected_effective_config_sha256="b" * 64,
            expected_fold_resolved_fingerprint="c" * 64,
            allow_synthetic_nonfitting_test=False,
        )
