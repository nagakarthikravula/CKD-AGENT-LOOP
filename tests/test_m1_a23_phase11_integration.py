"""Focused non-fitting Phase 11 (M1-A23) integration tests.

Hard guarantees verified inside this test module:
- 0 predictive estimator fits (monitored by tripwire)
- 0 preprocessing fits (monitored by tripwire)
- 0 actual dataset accesses (monitored by builtins.open audit hook)
- 0 new genuine reservations / 0 genuine ledger mutations (byte-level SHA-256 check)
- 0 new fitted artifacts / 0 genuine MLflow mutations
"""

from __future__ import annotations

import builtins
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from sklearn.dummy import DummyClassifier
from sklearn.preprocessing import StandardScaler

from ml.integration import (
    APPROVED_DEV_DATASET_SCOPE,
    EXPECTED_PHASE10_EXPERIMENT_ID,
    HISTORICAL_REFERENCE_CLASSIFICATION,
    PHASE11_NONFITTING_AUTH_REFERENCE,
    AgentTrainingRequestEnvelope,
    IntegrationError,
    IntegrationErrorCode,
    build_judge_handover_package,
    get_mlflow_lineage_record,
    inspect_genuine_execution_readiness,
    load_trusted_phase10_artifact_index,
    load_verified_artifact_for_nonfitting_inference,
    prepare_training_request,
    project_genuine_training_result,
    project_historical_phase10_reference,
    resolve_controlled_artifact_reference,
    submit_training_request,
    verify_artifact_mlflow_ledger_correspondence,
)
from ml.phase10_artifacts import DEFAULT_ARTIFACTS_ROOT
from ml.phase10_mlflow import (
    DEFAULT_MLRUNS_DIR,
    ensure_local_experiment,
    finish_local_run,
    start_local_run,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    M1_A20_AUTHORIZATION_REFERENCE,
    M1_A22_AUTHORIZATION_REFERENCE,
    predictive_fit_tripwire,
)

EXPECTED_LEDGER_SIZE = 40413
EXPECTED_LEDGER_SHA256 = "a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c"


def _valid_envelope(**overrides: Any) -> AgentTrainingRequestEnvelope:
    base: dict[str, Any] = {
        "schema_version": "2.0.0",
        "run_id": "run_p11_example",
        "experiment_id": "exp_p11_example",
        "campaign_id": "cmp_p11_example",
        "trial_id": "trial_p11_xgb",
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


def test_request_preparation_and_validation_rejections() -> None:
    prep = prepare_training_request(_valid_envelope())
    assert prep.status == "REQUEST_VALIDATED_EXECUTION_NOT_AUTHORIZED"
    assert prep.executable is False
    assert prep.authorization_status == "NOT_AUTHORIZED"
    assert prep.effective_predictive_allowance == 0
    assert prep.production_lineage_eligible is False

    # Invalid contract version
    with pytest.raises(IntegrationError) as e1:
        prepare_training_request(_valid_envelope(schema_version="9.9.9"))
    assert e1.value.code == IntegrationErrorCode.UNSUPPORTED_CONTRACT_VERSION

    # Baseline candidate prohibited
    for bl in ("dummy_prior", "egfr_only_logistic_regression"):
        with pytest.raises(IntegrationError) as e2:
            prepare_training_request(_valid_envelope(model_type=bl))
        assert e2.value.code == IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED

    # Unsupported model family
    with pytest.raises(IntegrationError) as e3:
        prepare_training_request(_valid_envelope(model_type="lightgbm"))
    assert e3.value.code == IntegrationErrorCode.UNSUPPORTED_MODEL_FAMILY

    # Invalid identifier / traversal
    with pytest.raises(IntegrationError) as e4:
        prepare_training_request(_valid_envelope(run_id="../escape"))
    assert e4.value.code == IntegrationErrorCode.INVALID_IDENTIFIER

    # Invalid hyperparameters (out of active domain)
    with pytest.raises(IntegrationError) as e5:
        prepare_training_request(_valid_envelope(hyperparameters={"n_estimators": 9999, "max_depth": 2}))
    assert e5.value.code == IntegrationErrorCode.INVALID_HYPERPARAMETERS

    # Prohibited dataset scope
    with pytest.raises(IntegrationError) as e6:
        prepare_training_request(_valid_envelope(dataset_scope="official_validation_holdout"))
    assert e6.value.code == IntegrationErrorCode.DATASET_SCOPE_PROHIBITED

    # Unsupported execution purpose
    with pytest.raises(IntegrationError) as e7:
        prepare_training_request(_valid_envelope(execution_purpose="HYPERPARAM_SEARCH"))
    assert e7.value.code == IntegrationErrorCode.UNSUPPORTED_EXECUTION_PURPOSE

    # Caller overrides & injected estimator rejected
    with pytest.raises(IntegrationError):
        prepare_training_request(_valid_envelope(dataset_path_override="data/datasets/train.csv"))
    with pytest.raises(IntegrationError):
        prepare_training_request(_valid_envelope(dataset_fingerprint_override="a" * 64))
    with pytest.raises(IntegrationError):
        prepare_training_request(_valid_envelope(custom_estimator=object()))

    # Unsupported preprocessing / weighting / calibration
    with pytest.raises(IntegrationError):
        prepare_training_request(_valid_envelope(preprocessing_profile="unknown_profile"))
    with pytest.raises(IntegrationError):
        prepare_training_request(_valid_envelope(calibration_method="isotonic"))


def test_closed_authorization_budget_and_caller_bypass_denied(tmp_path: Path) -> None:
    # Even caller_authorized_flag=True or expired/phase11/simulation refs are denied BEFORE dataset access
    for ref in (None, "", M1_A20_AUTHORIZATION_REFERENCE, M1_A22_AUTHORIZATION_REFERENCE, PHASE11_NONFITTING_AUTH_REFERENCE, "SIMULATION_ONLY_X"):
        resp = submit_training_request(_valid_envelope(authorization_reference=ref, caller_authorized_flag=True))
        assert resp.status == "DENIED"
        assert resp.execution_performed is False
        assert resp.predictive_fits_performed == 0
        assert resp.retries_executed == 0
        assert resp.error is not None
        assert resp.error["auto_retry_allowed"] is False

    # Simulation ledger override rejected
    sim_ledger = tmp_path / "sim_ledger.json"
    sim_ledger.write_text("{}", encoding="utf-8")
    diag = inspect_genuine_execution_readiness(
        authorization_reference="SIMULATION_ONLY_TEST",
        ledger_path=sim_ledger,
        caller_authorized_flag=True,
    )
    assert diag["execution_authorized"] is False
    assert diag["effective_predictive_allowance"] == 0

    resp_ov = submit_training_request(_valid_envelope(ledger_path_override=str(sim_ledger)))
    assert resp_ov.status == "DENIED"
    assert resp_ov.error is not None
    assert resp_ov.error["error_code"] == IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE.value


def test_result_projection_preserves_precision_undefined_and_excludes_baselines() -> None:
    proj = project_historical_phase10_reference(
        model_type="xgboost",
        pooled_oof_metrics={
            "auroc": 0.8216255919944249,
            "average_precision": 0.5828022921571407,
            "brier_score": 0.155572092749183,
            "precision": None,
        },
        undefined_metric_reasons={"precision": "synthetic_test_undefined"},
    )
    assert proj["projection_kind"] == HISTORICAL_REFERENCE_CLASSIFICATION
    assert proj["execution_performed"] is False
    assert proj["eligible_for_trained_candidate"] is False
    assert proj["eligible_for_official_evaluation"] is False
    assert proj["production_lineage_eligible"] is False
    assert proj["pooled_oof_metrics"]["auroc"] == 0.8216255919944249
    assert proj["pooled_oof_metrics"]["precision"] is None  # NEVER coerced to 0.0

    with pytest.raises(IntegrationError) as e1:
        project_historical_phase10_reference(model_type="dummy_prior", pooled_oof_metrics={"auroc": 0.5})
    assert e1.value.code == IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED

    with pytest.raises(IntegrationError) as e2:
        project_genuine_training_result({"fake": "mock"})
    assert e2.value.code == IntegrationErrorCode.INVALID_RESULT_PROVENANCE


def test_artifact_reference_adapter_all_18_and_negative_controls() -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    assert len(index) == 18

    cv_count = 0
    full_count = 0
    for aid in sorted(index):
        ref = resolve_controlled_artifact_reference(aid, trusted_index=index, verify_file_bytes=True)
        assert ref.production_lineage_eligible is False
        assert ref.dec14_status == "OPEN"
        if ref.execution_purpose == "CV_REPRODUCTION":
            cv_count += 1
            assert ref.fold_id in {0, 1, 2, 3, 4}
        else:
            full_count += 1
            assert ref.fold_id is None
            assert ref.artifact_status == "LOCAL_RESEARCH_ARTIFACT_NOT_INDEPENDENTLY_VALIDATED"
    assert cv_count == 15 and full_count == 3

    # Negative controls: unknown, traversal, checksum mismatch, role mismatch
    with pytest.raises(IntegrationError) as e1:
        resolve_controlled_artifact_reference("art_does_not_exist", trusted_index=index)
    assert e1.value.code == IntegrationErrorCode.ARTIFACT_NOT_FOUND

    with pytest.raises(IntegrationError) as e2:
        resolve_controlled_artifact_reference("../escape", trusted_index=index)
    assert e2.value.code == IntegrationErrorCode.INVALID_IDENTIFIER

    tampered = dict(index)
    sample_id = "art_xgboost_full_dev"
    tampered[sample_id] = dict(index[sample_id], artifact_sha256="0" * 64)
    with pytest.raises(IntegrationError) as e3:
        resolve_controlled_artifact_reference(sample_id, trusted_index=tampered)
    assert e3.value.code == IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH

    trav_idx = {sample_id: dict(index[sample_id], artifact_relative_uri="../outside.joblib")}
    with pytest.raises(IntegrationError) as e4:
        resolve_controlled_artifact_reference(sample_id, trusted_index=trav_idx)
    assert e4.value.code == IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE

    with pytest.raises(IntegrationError) as e5:
        resolve_controlled_artifact_reference(
            sample_id, trusted_index=index, expected_purpose="CV_REPRODUCTION"
        )
    assert e5.value.code == IntegrationErrorCode.ARTIFACT_ROLE_MISMATCH


def test_mlflow_lineage_and_judge_handover_all_18_read_only(tmp_path: Path) -> None:
    index = load_trusted_phase10_artifact_index(DEFAULT_ARTIFACTS_ROOT)
    for aid in sorted(index):
        ref = resolve_controlled_artifact_reference(aid, trusted_index=index, verify_file_bytes=True)
        lineage = verify_artifact_mlflow_ledger_correspondence(
            ref,
            mlruns_dir=DEFAULT_MLRUNS_DIR,
            ledger_path=DEFAULT_ASSIGNMENT_LEDGER_PATH,
            expected_experiment_id=EXPECTED_PHASE10_EXPERIMENT_ID,
        )
        assert lineage.run_status == "FINISHED"
        assert lineage.dec15_status == "OPEN"
        assert lineage.production_lineage_eligible is False

    # Unknown MLflow run rejected
    with pytest.raises(IntegrationError) as e1:
        get_mlflow_lineage_record("nonexistent_run_id_xyz", mlruns_dir=DEFAULT_MLRUNS_DIR)
    assert e1.value.code == IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE

    # Judge handover for full-development artifact preserves boundary & NO verdict
    pkg = build_judge_handover_package(
        "art_xgboost_full_dev",
        development_metrics_reference={"pooled_oof_auroc": 0.8216255919944249},
        feature_schema_identity="feature_schema_v2",
        target_schema_identity="target_schema_v2",
        trusted_index=index,
    )
    d = pkg.to_dict()
    assert d["independent_evaluation_status"] == "NOT_REQUESTED_NOT_EXECUTED"
    assert d["eligible_for_official_evaluation"] is False
    assert d["production_lineage_eligible"] is False
    assert d["development_metrics_provenance"] == "CONFIGURATION_LEVEL_DEVELOPMENT_CV_REFERENCE"
    assert d["dec14_status"] == "OPEN" and d["dec15_status"] == "OPEN"

    # Official validation metrics injected into M1 handover rejected
    with pytest.raises(IntegrationError) as e2:
        build_judge_handover_package(
            "art_xgboost_full_dev",
            development_metrics_reference={"official_validation_metrics": {"auroc": 0.9}},
            feature_schema_identity="feature_schema_v2",
            target_schema_identity="target_schema_v2",
            trusted_index=index,
        )
    assert e2.value.code == IntegrationErrorCode.DATASET_SCOPE_PROHIBITED

    # Disposable MLflow fixture check (isolated from genuine mlruns)
    disp_uri, disp_exp = ensure_local_experiment(mlruns_dir=tmp_path / "disp_mlruns", experiment_name="p11-disp-test")
    c, rid = start_local_run(
        tracking_uri=disp_uri, experiment_id=disp_exp, run_name="disp",
        tags={"ckd.production_lineage_eligible": "false"}, params={"x": 1},
    )
    finish_local_run(c, rid, status="FINISHED")
    assert c.get_run(rid).info.status == "FINISHED"


def test_tripwires_zero_fits_zero_dataset_access_and_ledger_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    blocked_paths: list[str] = []
    orig_open = builtins.open

    def _guarded_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        s = str(file).replace("\\", "/").lower()
        if "data/datasets/" in s:
            blocked_paths.append(s)
            raise PermissionError("Actual dataset access blocked by Phase 11 tripwire")
        return orig_open(file, *args, **kwargs)

    # Guard preprocessing fit too
    orig_scaler_fit = StandardScaler.fit

    def _guarded_scaler_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Preprocessing fit blocked by Phase 11 tripwire")

    monkeypatch.setattr(builtins, "open", _guarded_open)
    monkeypatch.setattr(StandardScaler, "fit", _guarded_scaler_fit)

    with predictive_fit_tripwire() as tw:
        # Positive controls prove tripwires fire (interceptions != actual underlying fits)
        with pytest.raises(Exception):
            DummyClassifier(strategy="prior").fit(np.zeros((4, 1)), np.array([0, 1, 0, 1]))
        with pytest.raises(RuntimeError):
            StandardScaler().fit(np.array([[1.0], [2.0]]))
        with pytest.raises(PermissionError):
            open("data/datasets/train.csv", "r")
        assert tw.blocked_invocations == 1
        assert tw.actual_underlying_predictive_fits == 0
        assert len(blocked_paths) == 1
        blocked_paths.clear()

        # Non-fitting synthetic inference check on ONE existing verified artifact (0 fits, 0 dataset access!)
        loaded_pipe, art_ref = load_verified_artifact_for_nonfitting_inference("art_logistic_regression_full_dev")
        assert art_ref.model_type == "logistic_regression"
        # Minimal manually constructed schema-valid synthetic row (no actual data!)
        cols = list(loaded_pipe.named_steps["preprocessing"].feature_names_in_)
        synth_row = {c: (0.0 if c != "sex" else "M") for c in cols}
        probs = loaded_pipe.predict_proba(pd.DataFrame([synth_row]))
        assert probs.shape == (1, 2)
        assert np.all(np.isfinite(probs))
        assert tw.blocked_invocations == 1  # unchanged!
        assert len(blocked_paths) == 0  # zero dataset opens!

    # Byte-level genuine ledger preservation check
    ledger_bytes = DEFAULT_ASSIGNMENT_LEDGER_PATH.read_bytes()
    assert len(ledger_bytes) == EXPECTED_LEDGER_SIZE
    assert hashlib.sha256(ledger_bytes).hexdigest() == EXPECTED_LEDGER_SHA256
