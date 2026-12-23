"""Phase 8 authorization, provenance, dataset/split integrity & active domain adversarial tests (0 predictive fits)."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS
from ml.research_dataset import RESEARCH_DATASET_SCOPE
from ml.training_accounting import initialize_assignment_ledger, predictive_fit_tripwire
from ml.training_pipeline import build_synthetic_research_fixture_context, run_research_training
from ml.training_validation import (
    APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE,
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    EXPIRED_STAGE8ABC_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_synthetic_dataset_and_splits,
    validate_training_authorization,
    validate_training_request,
)
from scripts.verify_phase8_synthetic_training import run_cli as run_p8_cli


def _valid_logreg_request(fp: str) -> ResearchTrainingRequest:
    return ResearchTrainingRequest(
        campaign_id="cmp_p8_test",
        trial_id="trial_logreg_01",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2"},
        weighting_policy="balanced",
        dataset_fingerprint=fp,
    )


def _valid_nonfitting_auth_ctx() -> ResearchTrainingExecutionContext:
    return ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        allow_actual_data=False,
        runtime_n_jobs=None,
    )


@pytest.mark.parametrize(
    "ctx",
    [
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=False, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference=None),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference="M1-A10-FINAL-AUTH-01"),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference="M1-A11-AUTH-01"),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference="M1-A12-SYNTHETIC-ONLY-01"),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference=EXPIRED_STAGE8ABC_AUTH_REFERENCE),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference=APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC, authorized=True, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_ACTUAL, authorized=True, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE),
        ResearchTrainingExecutionContext(mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING, authorized=True, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE, allow_actual_data=True),
    ],
)
def test_unauthorized_actual_historical_and_m1a15_predictive_contexts_rejected(ctx: ResearchTrainingExecutionContext) -> None:
    tracker = FitBudgetTracker(max_fit_attempts=10)
    with predictive_fit_tripwire() as trip:
        with pytest.raises(TrainingPipelineError) as exc:
            run_research_training(_valid_logreg_request("a" * 64), ctx, dataset_context=None, budget_tracker=tracker)
        assert exc.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
        assert tracker.attempts_used == 0
        assert trip.actual_underlying_predictive_fits == 0


def test_cli_actual_and_predictive_modes_fail_closed_in_m1a15() -> None:
    rc_act, payload_act = run_p8_cli(["--mode", "actual-research"])
    assert rc_act == 1
    assert payload_act["actual_dataset_access_attempted"] is False
    assert payload_act["actual_dataset_access_state"] == "REJECTED_BEFORE_ACCESS"
    assert payload_act["error"]["error_code"] == TrainingErrorCode.AUTHORIZATION_DENIED.value

    rc_pred, payload_pred = run_p8_cli(
        [
            "--mode",
            "synthetic-research",
            "--authorize-synthetic",
            "--authorization-reference",
            APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        ]
    )
    assert rc_pred == 1
    assert payload_pred["error"]["error_code"] == TrainingErrorCode.AUTHORIZATION_DENIED.value


def test_forged_actual_provenance_and_invalid_dataset_contexts_rejected(tmp_path: Path) -> None:
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    req = _valid_logreg_request(syn_ctx.canonical_dataset_fingerprint)

    with pytest.raises(TrainingPipelineError) as exc_none:
        validate_synthetic_dataset_and_splits(None, expected_dataset_fingerprint=req.dataset_fingerprint)
    assert exc_none.value.code == TrainingErrorCode.INVALID_DATASET_CONTEXT

    relabeled = copy.copy(syn_ctx)
    object.__setattr__(relabeled, "provenance_mode", "LOCAL_SUPERVISED_RESEARCH_ONLY")
    with pytest.raises(TrainingPipelineError) as exc_prov:
        validate_synthetic_dataset_and_splits(relabeled, expected_dataset_fingerprint=req.dataset_fingerprint)
    assert exc_prov.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    bad_schema_ctx = copy.copy(syn_ctx)
    object.__setattr__(bad_schema_ctx, "_X", syn_ctx.X[list(reversed(ORDERED_V2_PREDICTORS))])
    with pytest.raises(TrainingPipelineError) as exc_schema:
        validate_synthetic_dataset_and_splits(bad_schema_ctx, expected_dataset_fingerprint=req.dataset_fingerprint)
    assert exc_schema.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    unver_ctx = copy.copy(syn_ctx)
    object.__setattr__(unver_ctx, "dataset_verified", False)
    with pytest.raises(TrainingPipelineError) as exc_unver:
        validate_synthetic_dataset_and_splits(unver_ctx, expected_dataset_fingerprint=req.dataset_fingerprint)
    assert exc_unver.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    with pytest.raises(TrainingPipelineError) as exc_fp:
        validate_synthetic_dataset_and_splits(syn_ctx, expected_dataset_fingerprint="b" * 64)
    assert exc_fp.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH


def test_p6_obs_01_p7_obs_01_active_weighting_and_hp_domains_enforced_before_fit() -> None:
    fp = "a" * 64

    xgb_ratio_req = ResearchTrainingRequest(
        campaign_id="cmp_p8",
        trial_id="trial_xgb_ratio",
        model_type="xgboost",
        hyperparameters={
            "n_estimators": 100,
            "max_depth": 2,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
        },
        weighting_policy="training_fold_ratio",
        dataset_fingerprint=fp,
    )
    with pytest.raises(TrainingPipelineError) as exc_ratio:
        validate_training_request(xgb_ratio_req, runtime_n_jobs=1)
    assert exc_ratio.value.code == TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY

    for bad_spw in (0, 4, 2.5, 2.0, True):
        bad_xgb = ResearchTrainingRequest(
            campaign_id="cmp_p8",
            trial_id="trial_bad_spw",
            model_type="xgboost",
            hyperparameters={
                "n_estimators": 100,
                "max_depth": 2,
                "learning_rate": 0.1,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "min_child_weight": 1,
                "reg_lambda": 1.0,
                "scale_pos_weight": bad_spw,
            },
            weighting_policy="fixed_scale_pos_weight",
            dataset_fingerprint=fp,
        )
        with pytest.raises(TrainingPipelineError) as exc_spw:
            validate_training_request(bad_xgb, runtime_n_jobs=1)
        assert exc_spw.value.code in (
            TrainingErrorCode.INVALID_HYPERPARAMETER,
            TrainingErrorCode.INVALID_RESOLVED_WEIGHTING_VALUE,
        )

    with pytest.raises(TrainingPipelineError) as exc_dum:
        validate_training_request(
            ResearchTrainingRequest(
                campaign_id="cmp_p8",
                trial_id="trial_dummy",
                model_type="dummy_prior",
                hyperparameters={},
                dataset_fingerprint=fp,
            )
        )
    assert exc_dum.value.code == TrainingErrorCode.UNSUPPORTED_MODEL

    with pytest.raises(TrainingPipelineError):
        validate_training_request(
            ResearchTrainingRequest(
                campaign_id="cmp_p8",
                trial_id="trial_cal",
                model_type="logistic_regression",
                hyperparameters={"C": 1.0, "penalty": "l2"},
                calibration_method="isotonic",
                dataset_fingerprint=fp,
            )
        )
    with pytest.raises(TrainingPipelineError):
        validate_training_request(
            ResearchTrainingRequest(
                campaign_id="cmp_p8",
                trial_id="trial_thr",
                model_type="logistic_regression",
                hyperparameters={"C": 1.0, "penalty": "l2"},
                decision_threshold=0.45,
                dataset_fingerprint=fp,
            )
        )
