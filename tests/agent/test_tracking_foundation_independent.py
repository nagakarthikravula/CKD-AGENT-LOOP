"""Independent M2-A20 Stage 12.1 verification tests (pure in-memory, zero DB, zero MLflow).

Uses M2_Phase12_Stage12_1_Privacy_Field_Inventory.json as an independent oracle and tests
genuine sentinel injection, all 4 model families, exact key sets, metric swap sensitivity,
direct DTO/adapter boundary validation, and all 6 outcome / 13 diagnostic codes.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import socket
import sqlite3
import subprocess

from pydantic import ValidationError
import pytest
import yaml

from agent.config import AgentConfig, ExecutionMode, TrackingMode, load_agent_config
from agent.tracking import (
    ArtifactReferenceProjection,
    AttemptIdentityProjection,
    AttemptTrackingPayload,
    CVSummaryMetricsProjection,
    CampaignMetadataProjection,
    DEFERRED_STAGE12_4_OBSERVATION_KEYS,
    FoldMetricProjection,
    InMemoryFakeTrackingAdapter,
    NoOpTrackingAdapter,
    PooledOOFMetricsProjection,
    RETRY_ELIGIBLE_OUTCOMES,
    RequestedDummyHyperparams,
    RequestedLogRegHyperparams,
    RequestedRFHyperparams,
    RequestedXGBHyperparams,
    ResolvedDummyHyperparams,
    ResolvedLogRegHyperparams,
    ResolvedRFHyperparams,
    ResolvedXGBHyperparams,
    SAFE_DIAGNOSTIC_TEMPLATES,
    TrackingDeferredOperationError,
    TrackingErrorCode,
    TrackingLifecycleStatusProjection,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
    get_template_message,
    project_artifact_reference,
    project_attempt_payload,
    project_campaign_metadata,
    reject_deferred_audit_event_export,
    reject_deferred_terminal_observation,
    sanitize_unexpected_error,
)
from shared.schemas import ArtifactManifest, CandidateResult, ExperimentRequest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CFG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"
EX_REQ_PATH = REPO_ROOT / "docs" / "shared" / "examples" / "experiment_request.json"
EX_RES_PATH = REPO_ROOT / "docs" / "shared" / "examples" / "candidate_success.json"
INV_PATH = Path(r"C:\Projects\CKD_CONTRACT_REVIEW\M2_Phase12_Focused_Specification_Correction\M2_Phase12_Stage12_1_Privacy_Field_Inventory.json")


def _no_dup_pairs(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON key: {k}")
        obj[k] = v
    return obj


def _load_oracle_inventory() -> dict:
    return json.loads(INV_PATH.read_text(encoding="utf-8"), object_pairs_hook=_no_dup_pairs)


def _oracle_keys(inv: dict, family: str) -> set[str]:
    return {f["destination_key"] for f in inv["fields"] if f["projection_family"] == family}


def _check_kv_correspondence(actual: dict, expected: dict) -> list[str]:
    """Independent correspondence checker sensitive to rename, missing, extra, swap, type, null/zero."""

    errors: list[str] = []
    if set(actual.keys()) != set(expected.keys()):
        missing = sorted(set(expected.keys()) - set(actual.keys()))
        extra = sorted(set(actual.keys()) - set(expected.keys()))
        if missing:
            errors.append(f"MISSING:{missing}")
        if extra:
            errors.append(f"EXTRA:{extra}")
    for k in sorted(set(actual.keys()) & set(expected.keys())):
        av, ev = actual[k], expected[k]
        if type(av) is not type(ev):
            errors.append(f"TYPE:{k}:{type(av).__name__}!={type(ev).__name__}")
        elif av != ev:
            errors.append(f"VALUE:{k}:{av!r}!={ev!r}")
    return errors


@pytest.fixture(autouse=True)
def _guard_io(monkeypatch):
    def _deny(*args, **kwargs):
        raise AssertionError("Prohibited operation invoked during independent M2-A20 test")

    monkeypatch.setattr(sqlite3, "connect", _deny)
    monkeypatch.setattr(socket, "socket", _deny)
    monkeypatch.setattr(subprocess, "Popen", _deny)


@pytest.fixture
def enabled_cfg() -> AgentConfig:
    raw = yaml.safe_load(DEFAULT_CFG_PATH.read_text(encoding="utf-8"))
    raw["tracking"]["enabled"] = True
    raw["tracking"]["tracking_mode"] = "in_memory_fake"
    raw["tracking"]["synthetic_experiment_namespace"] = "CKD_AGENT_LOOP_V2_MOCK"
    return AgentConfig.model_validate(raw)


@pytest.fixture
def base_req_dict() -> dict:
    return json.loads(EX_REQ_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def base_res_dict() -> dict:
    return json.loads(EX_RES_PATH.read_text(encoding="utf-8"))


# --- 1. Exact oracle-driven correspondence across all 156 permitted fields ---

def test_oracle_exact_correspondence_all_156_fields(enabled_cfg, base_req_dict, base_res_dict):
    inv = _load_oracle_inventory()
    req = ExperimentRequest.model_validate(base_req_dict)
    res = CandidateResult.model_validate(base_res_dict)
    payload = project_attempt_payload(enabled_cfg, req, res)

    # Campaign metadata (13)
    ct, cp = payload.campaign.to_tags_and_params()
    camp_map = dict(ct + cp)
    assert set(camp_map.keys()) == _oracle_keys(inv, "campaign_metadata")
    assert camp_map["ckd.campaign_id"] == "campaign-ckd-001"
    assert camp_map["ckd.execution_mode"] == "mock"
    assert camp_map["ckd.tracking_scope"] == "synthetic_mock"
    assert camp_map["dataset_version"] == "V2"
    assert camp_map["decision_threshold"] == "0.5"
    assert camp_map["random_seed"] == "42"
    assert camp_map["cv_folds"] == "5"

    # Attempt identity (7)
    at, ap = payload.attempt.to_tags_and_params()
    att_map = dict(at + ap)
    assert set(att_map.keys()) == _oracle_keys(inv, "attempt_identity")
    assert att_map["ckd.session_run_id"] == "run-session-001"
    assert att_map["ckd.experiment_id"] == "exp-logreg-0001"
    assert att_map["ckd.attempt"] == "1"
    assert att_map["model_type"] == "logistic_regression"
    assert att_map["ckd.optuna_trial_number"] == "0"
    assert att_map["ckd.artifact_id"] == "art-logreg-0001-a001"

    # Requested & resolved HP for all 4 model families
    assert dict(RequestedDummyHyperparams(strategy="prior").to_params()).keys() == _oracle_keys(inv, "requested_hp_dummy_prior")
    assert dict(payload.requested_hyperparameters.to_params()).keys() == _oracle_keys(inv, "requested_hp_logistic_regression")
    assert dict(RequestedRFHyperparams(n_estimators=150, max_depth=8, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight=None).to_params()).keys() == _oracle_keys(inv, "requested_hp_random_forest")
    assert dict(RequestedXGBHyperparams(n_estimators=150, max_depth=3, learning_rate=0.1, subsample=0.85, colsample_bytree=0.85, min_child_weight=1.0, reg_lambda=1.0, scale_pos_weight=1).to_params()).keys() == _oracle_keys(inv, "requested_hp_xgboost")

    assert dict(ResolvedDummyHyperparams(strategy="prior").to_params()).keys() == _oracle_keys(inv, "resolved_hp_dummy_prior")
    assert dict(payload.resolved_hyperparameters.to_params()).keys() == _oracle_keys(inv, "resolved_hp_logistic_regression")
    assert dict(ResolvedRFHyperparams(n_estimators=150, max_depth=8, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight=None, random_state=42, bootstrap=True).to_params()).keys() == _oracle_keys(inv, "resolved_hp_random_forest")
    assert dict(ResolvedXGBHyperparams(
        n_estimators=150, max_depth=3, learning_rate=0.1, subsample=0.85, colsample_bytree=0.85,
        min_child_weight=1.0, gamma=0, reg_alpha=0, reg_lambda=1.0, scale_pos_weight=1,
        random_state=42, tree_method="hist", eval_metric="logloss", objective="binary:logistic", device="cpu",
    ).to_params()).keys() == _oracle_keys(inv, "resolved_hp_xgboost")

    # Metrics: pooled (8), fold (40), summary (24) — distinct pooled vs mean fold AUROC!
    oof_map = dict(payload.pooled_oof_metrics.to_metrics())
    assert set(oof_map.keys()) == _oracle_keys(inv, "pooled_oof_metrics")
    assert oof_map["cv_oof_auroc"] == 0.785
    assert oof_map["cv_oof_brier_score"] == 0.175

    fold_map = {}
    for fm in payload.fold_metrics:
        fold_map.update(dict(fm.to_metrics()))
    assert set(fold_map.keys()) == _oracle_keys(inv, "fold_metrics")
    assert fold_map["cv_fold_0_auroc"] == 0.79
    assert fold_map["cv_fold_4_auroc"] == 0.8

    sum_map = dict(payload.cv_summary_metrics.to_metrics())
    assert set(sum_map.keys()) == _oracle_keys(inv, "cv_summary_metrics")
    assert sum_map["cv_summary_auroc_mean"] == 0.7859999999999999
    assert sum_map["cv_summary_auroc_mean"] != oof_map["cv_oof_auroc"]
    assert sum_map["cv_summary_auroc_defined_folds"] == 5 and type(sum_map["cv_summary_auroc_defined_folds"]) is int

    # Artifact ref (10)
    art_map = dict(payload.artifact_reference.to_tags())
    assert set(art_map.keys()) == _oracle_keys(inv, "artifact_reference")
    assert art_map["ckd.artifact_uri"] == "campaign-ckd-001/exp-logreg-0001/attempt_001/pipeline.joblib"
    assert art_map["ckd.artifact_size_bytes"] == "4096"

    # Lifecycle status (2)
    st_map = dict(payload.lifecycle_status.to_tags())
    assert set(st_map.keys()) == _oracle_keys(inv, "tracking_lifecycle_status")
    assert st_map == {"ckd.authoritative_state": "SUCCEEDED", "ckd.mlflow_terminal_status": "FINISHED"}

    # Diagnostics (4)
    diag = build_safe_diagnostic(TrackingErrorCode.TRK_PRIVACY_REJECTED, severity=TrackingSeverity.ERROR, retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT)
    assert set(diag.model_dump().keys()) == _oracle_keys(inv, "tracking_diagnostics")


# --- 2. End-to-end projection for all 4 model families including ignored n_jobs ---

@pytest.mark.parametrize(
    "model_type,req_hp,res_hp,expected_res_count",
    [
        ("dummy_prior", {"strategy": "prior"}, {"strategy": "prior"}, 1),
        (
            "random_forest",
            {"n_estimators": 150, "max_depth": 8, "min_samples_split": 4, "min_samples_leaf": 2, "max_features": "sqrt", "class_weight": None},
            {"n_estimators": 150, "max_depth": 8, "min_samples_split": 4, "min_samples_leaf": 2, "max_features": "sqrt", "class_weight": None, "random_state": 42, "bootstrap": True, "n_jobs": 2},
            8,
        ),
        (
            "xgboost",
            {"n_estimators": 150, "max_depth": 3, "learning_rate": 0.1, "subsample": 0.85, "colsample_bytree": 0.85, "min_child_weight": 1.0, "reg_lambda": 1.0, "scale_pos_weight": 1},
            {"n_estimators": 150, "max_depth": 3, "learning_rate": 0.1, "subsample": 0.85, "colsample_bytree": 0.85, "min_child_weight": 1.0, "gamma": 0, "reg_alpha": 0, "reg_lambda": 1.0, "scale_pos_weight": 1, "random_state": 42, "tree_method": "hist", "eval_metric": "logloss", "objective": "binary:logistic", "device": "cpu", "n_jobs": 2},
            15,
        ),
    ],
)
def test_all_model_families_end_to_end_and_n_jobs_excluded(enabled_cfg, base_req_dict, base_res_dict, model_type, req_hp, res_hp, expected_res_count):
    rd = copy.deepcopy(base_req_dict)
    rd["model_type"] = model_type
    rd["hyperparameters"] = req_hp
    rd["experiment_id"] = f"exp-{model_type.replace('_', '-')}-0001"
    rd["optuna_trial_number"] = None if model_type == "dummy_prior" else 0
    sd = copy.deepcopy(base_res_dict)
    sd["model_type"] = model_type
    sd["hyperparameters"] = req_hp
    sd["resolved_hyperparameters"] = res_hp
    sd["experiment_id"] = rd["experiment_id"]
    sd["optuna_trial_number"] = rd["optuna_trial_number"]
    sd["artifact_manifest"]["model_type"] = model_type
    sd["artifact_manifest"]["experiment_id"] = rd["experiment_id"]
    for k in ("artifact_uri", "manifest_uri", "provenance_uri"):
        sd["artifact_manifest"][k] = sd["artifact_manifest"][k].replace("exp-logreg-0001", rd["experiment_id"])
    req = ExperimentRequest.model_validate(rd)
    res = CandidateResult.model_validate(sd)
    payload = project_attempt_payload(enabled_cfg, req, res)
    res_params = dict(payload.resolved_hyperparameters.to_params())
    assert len(res_params) == expected_res_count
    assert not any("n_jobs" in k for k in res_params)


# --- 3. Metric zero preservation & correspondence checker sensitivity ---

def test_metric_zero_preserved_and_checker_sensitivity():
    pm = PooledOOFMetricsProjection(auroc=0.0, average_precision=None, brier_score=0.0)
    m = dict(pm.to_metrics())
    assert m == {"cv_oof_auroc": 0.0, "cv_oof_brier_score": 0.0}
    assert "cv_oof_average_precision" not in m

    expected = {"cv_oof_auroc": 0.785, "cv_oof_brier_score": 0.175}
    assert _check_kv_correspondence(expected, expected) == []
    # Rename key (same count!)
    assert _check_kv_correspondence({"cv_oof_auc": 0.785, "cv_oof_brier_score": 0.175}, expected)
    # Missing key
    assert _check_kv_correspondence({"cv_oof_auroc": 0.785}, expected)
    # Extra key
    assert _check_kv_correspondence({"cv_oof_auroc": 0.785, "cv_oof_brier_score": 0.175, "extra": 0.1}, expected)
    # Swapped values
    assert _check_kv_correspondence({"cv_oof_auroc": 0.175, "cv_oof_brier_score": 0.785}, expected)
    # Wrong type (int vs float)
    assert _check_kv_correspondence({"cv_oof_auroc": 1, "cv_oof_brier_score": 0.175}, {"cv_oof_auroc": 1.0, "cv_oof_brier_score": 0.175})
    # Undefined replaced with zero
    assert _check_kv_correspondence({"cv_oof_auroc": 0.0, "cv_oof_brier_score": 0.175}, {"cv_oof_brier_score": 0.175})
    # Legitimate zero omitted
    assert _check_kv_correspondence({"cv_oof_brier_score": 0.175}, {"cv_oof_auroc": 0.0, "cv_oof_brier_score": 0.175})
    # Deferred field injected
    assert _check_kv_correspondence({**expected, "observed_terminal_outcome": "MOCK_FINAL_APPROVED"}, expected)


# --- 4. Genuine sentinel injection across source, DTO, and adapter boundaries ---

@pytest.mark.parametrize(
    "sentinel_id,sentinel_val",
    [
        ("PV12-01_patient_id", "PAT-SENTINEL-999"),
        ("PV12-02_feature_row", {"creatinine_sentinel": 4.2}),
        ("PV12-03_raw_prediction", [0.91, 0.09]),
        ("PV12-04_label", [1, 0]),
        ("PV12-05_private_auroc", 0.987654),
        ("PV12-06_private_bundle", {"private_auroc": 0.987654}),
        ("PV12-07_private_digest", "f" * 64),
        ("PV12-08_auth_or_claim_token", "tok_sentinel_secret_123"),
        ("PV12-12_extra_nested_key", {"extra_secret_key": "sentinel"}),
    ],
)
def test_genuine_sentinel_injection_rejected_and_control_passes(enabled_cfg, base_req_dict, base_res_dict, sentinel_id, sentinel_val):
    # Control passes
    ctrl_req = ExperimentRequest.model_validate(base_req_dict)
    ctrl_res = CandidateResult.model_validate(base_res_dict)
    ctrl_payload = project_attempt_payload(enabled_cfg, ctrl_req, ctrl_res)
    fake = InMemoryFakeTrackingAdapter()
    assert fake.record_attempt_payload(ctrl_payload).outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Inject sentinel genuinely into ExperimentRequest source boundary
    bad_req_d = copy.deepcopy(base_req_dict)
    bad_req_d[sentinel_id] = sentinel_val
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(bad_req_d)

    # Inject sentinel genuinely onto ExperimentRequest via object.__setattr__ (bypassing Pydantic!)
    forged_req = ExperimentRequest.model_construct(**ctrl_req.model_dump(mode="python"))
    object.__setattr__(forged_req, sentinel_id, sentinel_val)
    assert getattr(forged_req, sentinel_id) == sentinel_val  # prove sentinel truly present!
    with pytest.raises(TrackingPrivacyError) as exc:
        project_attempt_payload(enabled_cfg, forged_req, ctrl_res)
    assert exc.value.diagnostic.diag_code == TrackingErrorCode.TRK_PRIVACY_REJECTED
    assert sentinel_id not in json.dumps(exc.value.diagnostic.model_dump())
    assert len(fake.recorded_attempts) == 1  # only control recorded


def test_direct_dto_and_adapter_boundary_remediation(enabled_cfg, base_req_dict, base_res_dict):
    # M2-A20-001: Direct CampaignMetadataProjection rejects credentials & absolute paths
    with pytest.raises(ValidationError):
        CampaignMetadataProjection(
            campaign_id="camp-1",
            evaluation_protocol_version="https://user:secret@evil.local/proto",
            training_protocol_version="v2-train-pipeline-1.0",
            decision_threshold=0.5,
            random_seed=42,
        )
    with pytest.raises(ValidationError):
        CampaignMetadataProjection(
            campaign_id="camp-1",
            evaluation_protocol_version="v2-sgkf5-dev-1.0",
            training_protocol_version=r"C:\Users\secret\train",
            decision_threshold=0.5,
            random_seed=42,
        )

    # M2-A20-001: Direct ArtifactReferenceProjection rejects abs Windows/POSIX/traversal/URI schemes
    for bad_uri in (r"C:\Users\secret\model.joblib", "/etc/passwd", "camp/exp/attempt_001/../x", "file:///tmp/x"):
        with pytest.raises(ValidationError):
            ArtifactReferenceProjection(
                artifact_id="art-1", artifact_uri=bad_uri, manifest_uri="camp/exp/attempt_001/manifest.json",
                provenance_uri="camp/exp/attempt_001/provenance.json", serialization_format="joblib",
                artifact_sha256="a" * 64, artifact_size_bytes=123, provenance_sha256="b" * 64,
                dataset_fingerprint="c" * 64, split_manifest_id="d" * 64,
            )

    # M2-A20-002: model_construct DTO with bad protocol handed straight to adapter returns sanitized rejection
    fake = InMemoryFakeTrackingAdapter()
    forged_camp = CampaignMetadataProjection.model_construct(
        campaign_id="camp-1",
        execution_mode="mock",
        tracking_scope="synthetic_mock",
        dataset_version="V2",
        feature_schema_version="2.0",
        feature_bundle="full_v2",
        evaluation_protocol_version="https://user:secret@evil.local/proto",
        training_protocol_version="v2-train-pipeline-1.0",
        preprocessing_profile="default_v2",
        calibration_method="none",
        decision_threshold=0.5,
        random_seed=42,
        cv_folds=5,
    )
    res = fake.record_campaign_metadata(forged_camp)
    assert res.outcome == TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT
    assert res.recorded_count == 0
    assert res.diagnostic is not None and res.diagnostic.diag_code == TrackingErrorCode.TRK_PRIVACY_REJECTED
    assert "secret" not in json.dumps(res.diagnostic.model_dump())
    assert len(fake.recorded_campaigns) == 0

    # Adapter rejects deferred keys injected via model_construct
    req = ExperimentRequest.model_validate(base_req_dict)
    cres = CandidateResult.model_validate(base_res_dict)
    valid_payload = project_attempt_payload(enabled_cfg, req, cres)
    for dkey in DEFERRED_STAGE12_4_OBSERVATION_KEYS:
        with pytest.raises(ValidationError):
            AttemptTrackingPayload.model_validate({**valid_payload.model_dump(mode="python"), dkey: "bad"})

    # Adapter instance isolation
    fake2 = InMemoryFakeTrackingAdapter()
    assert fake.record_attempt_payload(valid_payload).outcome == TrackingOutcome.CONFIRMED_SUCCESS
    assert len(fake.recorded_attempts) == 1
    assert len(fake2.recorded_attempts) == 0


def test_all_six_outcomes_and_thirteen_diagnostic_templates():
    outcomes = {
        TrackingOutcome.NOT_SUBMITTED,
        TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
        TrackingOutcome.CONFIRMED_SUCCESS,
        TrackingOutcome.UNKNOWN_OUTCOME,
        TrackingOutcome.CONFLICT,
        TrackingOutcome.PERMANENT_FAILURE,
    }
    assert set(TrackingOutcome) == outcomes
    assert RETRY_ELIGIBLE_OUTCOMES == frozenset()
    for out_state in (TrackingOutcome.UNKNOWN_OUTCOME, TrackingOutcome.CONFLICT, TrackingOutcome.PERMANENT_FAILURE):
        fake = InMemoryFakeTrackingAdapter(injected_outcome=out_state)
        c = CampaignMetadataProjection(
            campaign_id="camp-out-1", evaluation_protocol_version="v2-sgkf5-dev-1.0",
            training_protocol_version="v2-train-pipeline-1.0", decision_threshold=0.5, random_seed=42,
        )
        r = fake.record_campaign_metadata(c)
        assert r.outcome == out_state
        assert r.outcome not in RETRY_ELIGIBLE_OUTCOMES
        assert r.recorded_count == 0

    # Exact 13 accepted Stage 12.1 codes plus exactly 2 owner-approved Stage 12.2 codes (D-12.2-05)
    expected_stage12_1_codes = {
        "TRK_CONFIG_INVALID",
        "TRK_ENROLLMENT_MISSING",
        "TRK_SIDECAR_UNAVAILABLE",
        "TRK_SIDECAR_CORRUPT",
        "TRK_BACKEND_UNAVAILABLE",
        "TRK_SUBMIT_AMBIGUOUS",
        "TRK_LOOKUP_INCOMPLETE",
        "TRK_IDENTITY_CONFLICT",
        "TRK_PARAM_CONFLICT",
        "TRK_LIMIT_EXCEEDED",
        "TRK_PRIVACY_REJECTED",
        "TRK_UNSUPPORTED_OPERATION",
        "TRK_INTERNAL_ERROR",
    }
    expected_stage12_2_codes = {"TRK_ENROLLMENT_CORRUPT", "TRK_RESTORATION_SUSPECTED"}
    assert {c.value for c in TrackingErrorCode} == (expected_stage12_1_codes | expected_stage12_2_codes)
    for code in TrackingErrorCode:
        d = build_safe_diagnostic(code, retry_class=TrackingOutcome.UNKNOWN_OUTCOME)
        msg = get_template_message(d.safe_template_id)
        assert msg == SAFE_DIAGNOSTIC_TEMPLATES[code][1]
        assert "Traceback" not in msg
