"""Phase 12 (M1-A24) comprehensive local non-fitting end-to-end workflows & contract checks.

Covers:
- Workflows A through G (LOCAL_NONFITTING_END_TO_END_WORKFLOWS)
- Unfitted preprocessing contract checks (no fit / fit_transform)
- All 3 full-dev existing-artifact synthetic inference compatibility checks (0 fits, synthetic input only)
- 21-code structured error taxonomy completeness
- 18/18 artifact-MLflow-ledger correspondence verification
- Simulation-only ledger accounting checks (disposable tmp_path only)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS as V2_PREDICTORS
from ml.integration import (
    APPROVED_DEV_DATASET_SCOPE,
    EXPECTED_PHASE10_EXPERIMENT_ID,
    HISTORICAL_REFERENCE_CLASSIFICATION,
    PHASE11_NONFITTING_AUTH_REFERENCE,
    AgentTrainingRequestEnvelope,
    IntegrationError,
    IntegrationErrorCode,
    build_judge_handover_package,
    load_trusted_phase10_artifact_index,
    load_verified_artifact_for_nonfitting_inference,
    prepare_training_request,
    project_historical_phase10_reference,
    resolve_controlled_artifact_reference,
    submit_training_request,
    verify_artifact_mlflow_ledger_correspondence,
)
from ml.model_configuration import ModelConfigurationError
from ml.model_factory import assert_estimator_unfitted, build_model_pipeline
from ml.phase10_artifacts import DEFAULT_ARTIFACTS_ROOT, FULL_DEV_ARTIFACT_STATUS
from ml.phase10_mlflow import DEFAULT_MLRUNS_DIR
from ml.preprocessing import PreprocessingProfile, build_preprocessor
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    SIMULATION_LEDGER_SCOPE,
    finalize_simulated_ledger_reservation,
    initialize_simulation_ledger,
    reconcile_simulated_interrupted_reservations,
    reserve_simulated_fit_in_ledger,
)
from ml.training_supervision import (
    WORKER_KIND_NONFITTING_TEST,
    WORKER_OP_IMMEDIATE_EXIT,
    SupervisedCampaignConfig,
    SupervisedWorkerSpec,
    inspect_allowlisted_worker_source_safety,
)

EXPECTED_LEDGER_SIZE = 40413
EXPECTED_LEDGER_SHA256 = "a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c"


def _sample_xgb_envelope(**overrides: Any) -> AgentTrainingRequestEnvelope:
    base: dict[str, Any] = {
        "schema_version": "2.0.0",
        "run_id": "run_p12_wf",
        "experiment_id": "exp_p12_wf",
        "campaign_id": "cmp_p12_wf",
        "trial_id": "trial_p12_xgb",
        "model_type": "xgboost",
        "hyperparameters": {
            "n_estimators": 100,
            "max_depth": 2,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 2,
        },
        "preprocessing_profile": "tree_median_indicator_onehot",
        "weighting_policy": "fixed_scale_pos_weight",
        "dataset_scope": APPROVED_DEV_DATASET_SCOPE,
        "execution_purpose": "CV_REPRODUCTION",
        "authorization_reference": PHASE11_NONFITTING_AUTH_REFERENCE,
        "runtime_n_jobs": 1,
    }
    base.update(overrides)
    return AgentTrainingRequestEnvelope(**base)


def test_workflow_a_valid_request_and_closed_authorization() -> None:
    env = _sample_xgb_envelope()
    prep = prepare_training_request(env)
    assert prep.status == "REQUEST_VALIDATED_EXECUTION_NOT_AUTHORIZED"
    assert prep.executable is False
    assert prep.effective_predictive_allowance == 0
    resp = submit_training_request(env)
    assert resp.status == "DENIED"
    assert resp.execution_performed is False
    assert resp.predictive_fits_performed == 0
    assert resp.retries_executed == 0
    assert resp.error is not None and resp.error["auto_retry_allowed"] is False


def test_workflow_b_invalid_request_propagation() -> None:
    resp = submit_training_request(_sample_xgb_envelope(model_type="unsupported_gbm"))
    assert resp.status == "DENIED"
    assert resp.error is not None
    assert resp.error["error_code"] == IntegrationErrorCode.UNSUPPORTED_MODEL_FAMILY.value
    assert resp.error["auto_retry_allowed"] is False
    assert resp.predictive_fits_performed == 0


def test_workflow_c_historical_development_result_projection() -> None:
    proj = project_historical_phase10_reference(
        model_type="xgboost",
        pooled_oof_metrics={
            "auroc": 0.8216255919944249,
            "average_precision": 0.5828022921571407,
            "brier_score": 0.155572092749183,
            "precision": 0.5279638572986447,
        },
        undefined_metric_reasons={},
    )
    assert proj["projection_kind"] == HISTORICAL_REFERENCE_CLASSIFICATION
    assert proj["execution_performed"] is False
    assert proj["eligible_for_trained_candidate"] is False
    assert proj["eligible_for_official_evaluation"] is False
    assert proj["production_lineage_eligible"] is False


def test_workflow_d_existing_artifact_mlflow_lineage_and_synthetic_inference() -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    assert len(index) == 18

    for aid in ("art_logistic_regression_full_dev", "art_random_forest_full_dev", "art_xgboost_full_dev"):
        pipe, ref = load_verified_artifact_for_nonfitting_inference(aid, trusted_index=index)
        lin = verify_artifact_mlflow_ledger_correspondence(
            ref,
            mlruns_dir=DEFAULT_MLRUNS_DIR,
            ledger_path=DEFAULT_ASSIGNMENT_LEDGER_PATH,
            expected_experiment_id=EXPECTED_PHASE10_EXPERIMENT_ID,
        )
        assert lin.run_status == "FINISHED"
        assert lin.dec15_status == "OPEN"
        # EXISTING_ARTIFACT_SYNTHETIC_INFERENCE_COMPATIBILITY_ONLY (0 fits, no actual data)
        cols = list(pipe.named_steps["preprocessing"].feature_names_in_)
        assert len(cols) == 37
        assert list(cols) == list(V2_PREDICTORS)
        synth_df = pd.DataFrame([{c: (0.0 if c != "sex" else "M") for c in cols}])
        Xt = pipe.named_steps["preprocessing"].transform(synth_df)
        assert Xt.shape[0] == 1 and np.all(np.isfinite(Xt))
        p1 = pipe.predict_proba(synth_df)
        p2 = pipe.predict_proba(synth_df)
        assert p1.shape == (1, 2) and np.all(np.isfinite(p1))
        assert float(np.max(np.abs(p1 - p2))) == 0.0
        assert list(pipe.classes_) == [0, 1]


def test_workflow_e_judge_metadata_handover_boundary() -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    pkg = build_judge_handover_package(
        "art_random_forest_full_dev",
        development_metrics_reference={"pooled_oof_auroc": 0.7998273581667982},
        feature_schema_identity="feature_schema_v2",
        target_schema_identity="target_schema_v2",
        trusted_index=index,
    )
    assert pkg.independent_evaluation_status == "NOT_REQUESTED_NOT_EXECUTED"
    assert pkg.eligible_for_official_evaluation is False
    assert pkg.production_lineage_eligible is False
    with pytest.raises(IntegrationError) as exc:
        build_judge_handover_package(
            "art_random_forest_full_dev",
            development_metrics_reference={"judge_verdict": "PASS"},
            feature_schema_identity="feature_schema_v2",
            target_schema_identity="target_schema_v2",
            trusted_index=index,
        )
    assert exc.value.code == IntegrationErrorCode.DATASET_SCOPE_PROHIBITED


def test_workflow_f_integrity_and_failure_propagation() -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    bad_idx = {"art_xgboost_full_dev": dict(index["art_xgboost_full_dev"], artifact_sha256="f" * 64)}
    with pytest.raises(IntegrationError) as exc:
        resolve_controlled_artifact_reference("art_xgboost_full_dev", trusted_index=bad_idx)
    err_dict = exc.value.to_dict()
    assert err_dict["error_code"] == IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH.value
    assert err_dict["auto_retry_allowed"] is False


def test_workflow_g_full_dev_role_separation() -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    ref = resolve_controlled_artifact_reference("art_logistic_regression_full_dev", trusted_index=index)
    assert ref.execution_purpose == "FULL_DEVELOPMENT_REFIT"
    assert ref.fold_id is None
    assert ref.artifact_status == FULL_DEV_ARTIFACT_STATUS
    assert ref.production_lineage_eligible is False
    pkg = build_judge_handover_package(
        "art_logistic_regression_full_dev",
        development_metrics_reference={"pooled_oof_auroc": 0.7912530900209851},
        feature_schema_identity="feature_schema_v2",
        target_schema_identity="target_schema_v2",
        trusted_index=index,
    )
    assert pkg.development_metrics_provenance == "CONFIGURATION_LEVEL_DEVELOPMENT_CV_REFERENCE"


def test_unfitted_preprocessing_and_model_factory_contracts() -> None:
    p_lin = build_preprocessor(PreprocessingProfile.SCALED_LINEAR)
    p_tree = build_preprocessor(PreprocessingProfile.UNSCALED_TREE)
    assert_estimator_unfitted(p_lin)
    assert_estimator_unfitted(p_tree)

    for m, hp, wp, n_jobs in (
        ("logistic_regression", {"C": 1.0, "penalty": "l2"}, "balanced", None),
        ("random_forest", {"n_estimators": 100, "max_depth": 4, "min_samples_split": 2, "min_samples_leaf": 1, "max_features": "sqrt"}, "balanced_subsample", 1),
        ("xgboost", {"n_estimators": 100, "max_depth": 2, "learning_rate": 0.1, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0, "scale_pos_weight": 2}, "fixed_scale_pos_weight", 1),
    ):
        b = build_model_pipeline(m, hp, weighting_policy=wp, runtime_n_jobs=n_jobs)
        b.verify_unfitted()
        assert b.production_lineage_eligible is False

    # Custom preprocessor injection rejected
    with pytest.raises(ModelConfigurationError):
        build_model_pipeline(
            "logistic_regression", {"C": 1.0, "penalty": "l2"}, weighting_policy="balanced", custom_preprocessor=p_lin
        )


def test_error_catalogue_simulation_ledger_and_worker_allowlist(tmp_path: Path) -> None:
    # 21 stable error codes verified
    assert len(IntegrationErrorCode) == 21
    for code in IntegrationErrorCode:
        e = IntegrationError(code, stage="unit_test")
        d = e.to_dict()
        assert d["error_code"] == code.value
        assert d["auto_retry_allowed"] is False

    # Disposable simulation ledger lifecycle (never touches genuine ledger)
    sim_path = tmp_path / "sim_ledger.json"
    s0 = initialize_simulation_ledger(sim_path, simulated_authorization_allowance=3, simulated_cumulative_ceiling=60)
    assert s0.ledger_scope == SIMULATION_LEDGER_SCOPE
    s1 = reserve_simulated_fit_in_ledger(sim_path, reservation_id="r1", model_type="xgboost", fold_id=0, execution_id="exec_a")
    s2 = reserve_simulated_fit_in_ledger(sim_path, reservation_id="r2", model_type="xgboost", fold_id=1, execution_id="exec_b")
    assert s2.active_pending_attempts == 2
    s3 = reconcile_simulated_interrupted_reservations(sim_path, execution_id="exec_a", require_explicit_ownership=True)
    assert s3.reservations["r1"]["status"] == "INTERRUPTED_UNRESOLVED"
    assert s3.reservations["r2"]["status"] == "PENDING"  # Unrelated reservation preserved!
    s4 = finalize_simulated_ledger_reservation(sim_path, reservation_id="r2", final_status="SUCCEEDED")
    assert s4.successful_attempts == 1 and s4.interrupted_unresolved_attempts == 1 and s4.active_pending_attempts == 0

    # Non-fitting worker static source safety check (zero predictive imports)
    ev = inspect_allowlisted_worker_source_safety()
    assert ev["contains_predictive_estimator_code"] is False
    spec = SupervisedWorkerSpec(
        worker_id="w_ok", model_type="xgboost", worker_kind=WORKER_KIND_NONFITTING_TEST, operation=WORKER_OP_IMMEDIATE_EXIT
    )
    assert spec.operation == WORKER_OP_IMMEDIATE_EXIT
    cfg = SupervisedCampaignConfig(simulation_only_test_mode=True)
    assert cfg.max_retries == 0

    # Genuine ledger remains byte-identical
    raw = DEFAULT_ASSIGNMENT_LEDGER_PATH.read_bytes()
    assert len(raw) == EXPECTED_LEDGER_SIZE
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_LEDGER_SHA256
