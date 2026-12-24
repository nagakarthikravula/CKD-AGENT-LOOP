"""Stage 12.1 synthetic tracking foundation tests (pure in-memory, zero DB, zero MLflow)."""

from __future__ import annotations

import ast
import copy
import json
import math
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys

from pydantic import ValidationError
import pytest
import yaml

from agent.config import AgentConfig, ExecutionMode, TrackingMode, TrackingSection, load_agent_config
from agent.errors import AgentConfigurationError
import agent.tracking as tracking_pkg
from agent.tracking import (
    ArtifactReferenceProjection,
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    DEFERRED_STAGE12_4_OBSERVATION_KEYS,
    FoldMetricProjection,
    InMemoryFakeTrackingAdapter,
    NoOpTrackingAdapter,
    PROHIBITED_TRACKING_KEYS,
    PooledOOFMetricsProjection,
    RequestedDummyHyperparams,
    RequestedLogRegHyperparams,
    RequestedRFHyperparams,
    RequestedXGBHyperparams,
    ResolvedDummyHyperparams,
    ResolvedLogRegHyperparams,
    ResolvedRFHyperparams,
    ResolvedXGBHyperparams,
    TrackingDeferredOperationError,
    TrackingDiagnostic,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPort,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
    project_artifact_reference,
    project_attempt_payload,
    project_campaign_metadata,
    reject_deferred_audit_event_export,
    reject_deferred_terminal_observation,
    sanitize_unexpected_error,
    validate_kv_pairs_limits,
)
from shared.schemas import ArtifactManifest, CandidateResult, ExperimentRequest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CFG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"
EX_REQ_PATH = REPO_ROOT / "docs" / "shared" / "examples" / "experiment_request.json"
EX_RES_PATH = REPO_ROOT / "docs" / "shared" / "examples" / "candidate_success.json"


@pytest.fixture
def block_prohibited_side_effects(monkeypatch):
    """Runtime guard failing any test if SQLite, network sockets, or subprocesses are invoked."""

    def _deny(*args, **kwargs):
        raise AssertionError("Prohibited side effect attempted during Stage 12.1 foundation test")

    monkeypatch.setattr(sqlite3, "connect", _deny)
    monkeypatch.setattr(socket, "socket", _deny)
    monkeypatch.setattr(subprocess, "Popen", _deny)


@pytest.fixture
def disabled_cfg() -> AgentConfig:
    return load_agent_config(DEFAULT_CFG_PATH)


@pytest.fixture
def enabled_fake_cfg() -> AgentConfig:
    raw = yaml.safe_load(DEFAULT_CFG_PATH.read_text(encoding="utf-8"))
    raw["tracking"]["enabled"] = True
    raw["tracking"]["tracking_mode"] = "in_memory_fake"
    raw["tracking"]["synthetic_experiment_namespace"] = "CKD_AGENT_LOOP_V2_MOCK"
    return AgentConfig.model_validate(raw)


@pytest.fixture
def sample_req() -> ExperimentRequest:
    return ExperimentRequest.model_validate(json.loads(EX_REQ_PATH.read_text(encoding="utf-8")))


@pytest.fixture
def sample_res() -> CandidateResult:
    return CandidateResult.model_validate(json.loads(EX_RES_PATH.read_text(encoding="utf-8")))


def _make_req(model_type: str, hyperparameters: dict, **overrides) -> ExperimentRequest:
    d = json.loads(EX_REQ_PATH.read_text(encoding="utf-8"))
    d["model_type"] = model_type
    d["hyperparameters"] = hyperparameters
    d["experiment_id"] = f"exp-{model_type.replace('_', '-')}-0001"
    d.update(overrides)
    return ExperimentRequest.model_validate(d)


def _dump_all_strings(obj) -> str:
    return json.dumps(obj.model_dump(mode="json") if hasattr(obj, "model_dump") else obj, sort_keys=True)


# --- AC12-03 / AC12-33 / FND12-22: Tracking configuration ---

def test_ac12_03_04_33_config_defaults_and_rejections(tmp_path, disabled_cfg, enabled_fake_cfg, block_prohibited_side_effects):
    assert disabled_cfg.tracking.enabled is False
    assert disabled_cfg.tracking.tracking_mode == TrackingMode.DISABLED
    assert disabled_cfg.tracking.synthetic_experiment_namespace is None
    assert disabled_cfg.tracking.mlflow_experiment_name == "CKD_AGENT_LOOP_V2"

    assert enabled_fake_cfg.tracking.enabled is True
    assert enabled_fake_cfg.tracking.tracking_mode == TrackingMode.IN_MEMORY_FAKE
    assert enabled_fake_cfg.tracking.synthetic_experiment_namespace == "CKD_AGENT_LOOP_V2_MOCK"

    base = yaml.safe_load(DEFAULT_CFG_PATH.read_text(encoding="utf-8"))
    bad_cases = [
        {"tracking": {"enabled": True}},  # missing mode/namespace (legacy compat!)
        {"tracking": {"enabled": True, "tracking_mode": "in_memory_fake"}},  # missing namespace
        {"tracking": {"enabled": True, "tracking_mode": "in_memory_fake", "synthetic_experiment_namespace": "CKD_AGENT_LOOP_V2"}},
        {"tracking": {"enabled": True, "tracking_mode": "mlflow_local", "synthetic_experiment_namespace": "CKD_AGENT_LOOP_V2_MOCK"}},
        {"tracking": {"enabled": True, "tracking_mode": "in_memory_fake", "synthetic_experiment_namespace": "https://u:p@host"}},
        {"tracking": {"enabled": False, "tracking_mode": "in_memory_fake"}},
        {"tracking": {"enabled": False, "synthetic_experiment_namespace": "CKD_AGENT_LOOP_V2_MOCK"}},
        {"tracking": {"enabled": True, "tracking_mode": "in_memory_fake", "synthetic_experiment_namespace": "CKD_AGENT_LOOP_V2_MOCK", "tracking_uri": "http://127.0.0.1:5000"}},
    ]
    for idx, patch in enumerate(bad_cases):
        d = copy.deepcopy(base)
        d["tracking"].update(patch["tracking"])
        p = tmp_path / f"bad_trk_{idx}.yaml"
        p.write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")
        with pytest.raises(AgentConfigurationError):
            load_agent_config(p)

    # FND12-22: production mode cannot enable synthetic tracking
    prod = copy.deepcopy(base)
    prod["project"]["execution_mode"] = "production"
    prod["tracking"]["enabled"] = True
    prod["tracking"]["tracking_mode"] = "in_memory_fake"
    prod["tracking"]["synthetic_experiment_namespace"] = "CKD_AGENT_LOOP_V2_MOCK"
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(prod)


# --- AC12-52(12.1) / FND12-23: Zero MLflow imports & pure package import ---

def test_ac12_52_fnd12_23_zero_mlflow_imports_and_clean_import(block_prohibited_side_effects):
    pkg_dir = REPO_ROOT / "agent" / "tracking"
    py_files = sorted(pkg_dir.glob("*.py"))
    expected_stage12_1 = {
        "__init__.py",
        "adapters.py",
        "errors.py",
        "interfaces.py",
        "models.py",
        "privacy.py",
    }
    expected_stage12_2_added = {"enrollment.py", "sidecar.py", "reconciler.py"}
    expected_sqlite_allowed = {"enrollment.py", "sidecar.py"}
    assert {pf.name for pf in py_files} == (expected_stage12_1 | expected_stage12_2_added)
    for pf in py_files:
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("mlflow"), f"mlflow import in {pf}"
                    if pf.name not in expected_sqlite_allowed:
                        assert alias.name != "sqlite3", f"sqlite3 import in {pf}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith("mlflow"), f"mlflow import in {pf}"
                if pf.name not in expected_sqlite_allowed:
                    assert mod != "sqlite3", f"sqlite3 import in {pf}"
    assert "mlflow" not in sys.modules or sys.modules["mlflow"] is None
    assert hasattr(tracking_pkg, "TrackingPort")


# --- FND12-01 & FND12-02: Exact 156 Stage 12.1 keys & 7 deferred keys excluded ---

def test_fnd12_01_02_exact_156_inventory_keys_and_7_deferred_excluded(enabled_fake_cfg, sample_req, sample_res, block_prohibited_side_effects):
    payload = project_attempt_payload(enabled_fake_cfg, sample_req, sample_res)
    camp_tags, camp_params = payload.campaign.to_tags_and_params()
    att_tags, att_params = payload.attempt.to_tags_and_params()
    assert len(camp_tags) + len(camp_params) == 13
    assert len(att_tags) + len(att_params) == 7
    assert len(payload.requested_hyperparameters.to_params()) == 3
    assert payload.resolved_hyperparameters is not None
    assert len(payload.resolved_hyperparameters.to_params()) == 6
    assert payload.pooled_oof_metrics is not None
    assert len(payload.pooled_oof_metrics.to_metrics()) == 8
    assert len(payload.fold_metrics) == 5
    assert sum(len(fm.to_metrics()) for fm in payload.fold_metrics) == 40
    assert payload.cv_summary_metrics is not None
    assert len(payload.cv_summary_metrics.to_metrics()) == 24
    assert payload.artifact_reference is not None
    assert len(payload.artifact_reference.to_tags()) == 10
    assert payload.lifecycle_status is not None
    assert len(payload.lifecycle_status.to_tags()) == 2

    # Mock placeholder mlflow_run_id must NOT appear anywhere in projected payload
    serialized = _dump_all_strings(payload)
    assert "mlflow_child_run_0001" not in serialized
    assert "parent_mlflow_run_001" not in serialized
    assert "confusion_matrix" not in serialized
    assert "calibration_summary" not in serialized
    for deferred_key in DEFERRED_STAGE12_4_OBSERVATION_KEYS:
        assert deferred_key not in serialized

    with pytest.raises(TrackingDeferredOperationError):
        reject_deferred_terminal_observation()
    with pytest.raises(TrackingDeferredOperationError):
        reject_deferred_audit_event_export()


# --- Model-specific requested & resolved hyperparameters (FND12-04, FND12-05) ---

def test_model_specific_hp_allowlists_and_cross_model_rejection(enabled_fake_cfg, block_prohibited_side_effects):
    assert len(RequestedDummyHyperparams(strategy="prior").to_params()) == 1
    assert len(RequestedLogRegHyperparams(C=1.0, penalty="l2", class_weight=None).to_params()) == 3
    assert len(RequestedRFHyperparams(n_estimators=150, max_depth=8, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight=None).to_params()) == 6
    assert len(RequestedXGBHyperparams(n_estimators=150, max_depth=3, learning_rate=0.1, subsample=0.85, colsample_bytree=0.85, min_child_weight=1.0, reg_lambda=1.0, scale_pos_weight=1).to_params()) == 8

    assert len(ResolvedDummyHyperparams(strategy="prior").to_params()) == 1
    assert len(ResolvedLogRegHyperparams(C=1.0, penalty="l2", solver="liblinear", max_iter=2000, class_weight=None, random_state=42).to_params()) == 6
    rf_res = ResolvedRFHyperparams(n_estimators=150, max_depth=8, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight=None, random_state=42, bootstrap=True)
    assert len(rf_res.to_params()) == 8
    assert "n_jobs" not in dict(rf_res.to_params())
    xgb_res = ResolvedXGBHyperparams(
        n_estimators=150, max_depth=3, learning_rate=0.1, subsample=0.85, colsample_bytree=0.85,
        min_child_weight=1.0, gamma=0, reg_alpha=0, reg_lambda=1.0, scale_pos_weight=1,
        random_state=42, tree_method="hist", eval_metric="logloss", objective="binary:logistic", device="cpu",
    )
    assert len(xgb_res.to_params()) == 15
    assert "n_jobs" not in dict(xgb_res.to_params())

    # FND12-03 & FND12-04: unknown top-level & unknown nested HP rejected
    with pytest.raises(ValidationError):
        CampaignMetadataProjection(
            campaign_id="camp-1", evaluation_protocol_version="v2-sgkf5-dev-1.0",
            training_protocol_version="v2-train-pipeline-1.0", decision_threshold=0.5,
            random_seed=42, extra_key="forbidden",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        RequestedLogRegHyperparams(C=1.0, penalty="l2", class_weight=None, extra_hp=123)  # type: ignore[call-arg]

    # FND12-05: cross-model HP rejected
    bad_req = _make_req("logistic_regression", {"C": 1.0, "penalty": "l2", "class_weight": None})
    object.__setattr__(bad_req, "hyperparameters", {"n_estimators": 150, "max_depth": 8})
    with pytest.raises(TrackingPrivacyError):
        project_attempt_payload(enabled_fake_cfg, bad_req)


# --- FND12-06, 07, 08, 09: Strict ints, finite floats, undefined omission, range ---

def test_fnd12_06_to_09_metric_and_type_strictness(block_prohibited_side_effects):
    # FND12-06: bool masquerading as int rejected
    with pytest.raises(ValidationError):
        RequestedRFHyperparams(n_estimators=True, max_depth=8, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight=None)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        FoldMetricProjection(fold_index=True, brier_score=0.2)  # type: ignore[arg-type]

    # FND12-07: NaN and Inf rejected
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            PooledOOFMetricsProjection(auroc=bad, brier_score=0.2)

    # FND12-08: undefined metrics omitted (never fabricated 0.0)
    pm = PooledOOFMetricsProjection(auroc=None, average_precision=None, brier_score=0.18)
    md = dict(pm.to_metrics())
    assert "cv_oof_auroc" not in md
    assert "cv_oof_average_precision" not in md
    assert md == {"cv_oof_brier_score": 0.18}

    # FND12-09: out-of-range metric rejected
    with pytest.raises(ValidationError):
        PooledOOFMetricsProjection(auroc=1.2, brier_score=0.2)
    with pytest.raises(ValidationError):
        PooledOOFMetricsProjection(auroc=-0.01, brier_score=0.2)


# --- FND12-10, 11, 12: Source mutation/subclass & identity mismatch ---

def test_fnd12_10_11_12_source_integrity_and_identity_binding(enabled_fake_cfg, sample_req, sample_res, block_prohibited_side_effects):
    # FND12-10: model_construct bypass rejected
    forged_cfg = AgentConfig.model_construct(project=enabled_fake_cfg.project)
    with pytest.raises(TrackingPrivacyError):
        project_campaign_metadata(forged_cfg, campaign_id="camp-001")

    class _SubReq(ExperimentRequest):
        pass

    sub_req = _SubReq.model_validate(sample_req.model_dump(mode="python"))
    with pytest.raises(TrackingPrivacyError):
        project_attempt_payload(enabled_fake_cfg, sub_req)

    # FND12-11: mismatched campaign/attempt identity across independently valid contracts
    mismatched_req = sample_req.model_copy(update={"attempt": 2})
    with pytest.raises(TrackingPrivacyError) as exc_info:
        project_attempt_payload(enabled_fake_cfg, mismatched_req, sample_res)
    assert exc_info.value.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT

    # FND12-12: mismatched artifact manifest identity
    assert sample_res.artifact_manifest is not None
    with pytest.raises(TrackingPrivacyError) as art_exc:
        project_artifact_reference(
            sample_res.artifact_manifest,
            expected_campaign_id="other-campaign",
            expected_experiment_id=sample_req.experiment_id,
            expected_attempt=1,
        )
    assert art_exc.value.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT


# --- PV12-01..12, 16, 18..20 & FND12-13..17, 24 ---

def test_pv12_sentinels_and_value_level_privacy(enabled_fake_cfg, sample_req, sample_res, block_prohibited_side_effects):
    # PV12-09 / PV12-18 / FND12-13: credential-bearing string rejected
    with pytest.raises(TrackingPrivacyError):
        validate_kv_pairs_limits((("k", "https://user:supersecret@tracker.local/api"),), is_tag=True)
    with pytest.raises(TrackingPrivacyError):
        validate_kv_pairs_limits((("k", "Bearer eyJhbGciOiJIUzI1NiJ9"),), is_tag=False)

    # PV12-10 / PV12-19 / FND12-14 / FND12-15: absolute paths & traversal URIs rejected
    for bad_path in (
        r"C:\Users\secret\model.joblib",
        "/etc/passwd",
        r"\\server\share\file",
        "file:///tmp/art.joblib",
        "mlflow-artifacts://exp/art",
        "campaign/exp/attempt_001/../secret",
    ):
        with pytest.raises(TrackingPrivacyError):
            validate_kv_pairs_limits((("ckd.artifact_uri", bad_path),), is_tag=True)

    # FND12-16: oversize value rejected without silent truncation
    with pytest.raises(TrackingPrivacyError) as lim_k:
        validate_kv_pairs_limits((("k" * 251, "ok"),), is_tag=True)
    assert lim_k.value.diagnostic.diag_code == TrackingErrorCode.TRK_LIMIT_EXCEEDED
    with pytest.raises(TrackingPrivacyError) as lim_p:
        validate_kv_pairs_limits((("k", "v" * 6001),), is_tag=False)
    assert lim_p.value.diagnostic.diag_code == TrackingErrorCode.TRK_LIMIT_EXCEEDED
    with pytest.raises(TrackingPrivacyError) as lim_t:
        validate_kv_pairs_limits((("k", "v" * 5001),), is_tag=True)
    assert lim_t.value.diagnostic.diag_code == TrackingErrorCode.TRK_LIMIT_EXCEEDED

    # PV12-01..06 / PV12-12: prohibited extra/nested data cannot enter projection DTOs
    payload = project_attempt_payload(enabled_fake_cfg, sample_req, sample_res)
    dump = _dump_all_strings(payload)
    for prohibited in (
        "PAT-SENTINEL-999", "creatinine_sentinel", "pred_prob_sentinel", "label_sentinel",
        "0.987654", "extra_secret_key", *PROHIBITED_TRACKING_KEYS,
    ):
        assert prohibited not in dump

    # PV12-11 / PV12-16 / PV12-20 / FND12-17: raw exception & traceback excluded
    try:
        raise RuntimeError("SECRET_TOKEN=xyz123 C:\\Users\\secret\\db")
    except RuntimeError:
        diag = sanitize_unexpected_error()
    diag_dump = _dump_all_strings(diag)
    assert "SECRET_TOKEN" not in diag_dump
    assert "xyz123" not in diag_dump
    assert "Traceback" not in diag_dump
    assert "RuntimeError" not in diag_dump
    assert diag.diag_code == TrackingErrorCode.TRK_INTERNAL_ERROR
    assert diag.safe_template_id == "TPL_TRK_INTERNAL_ERROR"

    # FND12-24: no protected lifecycle tokens in DTOs
    assert "claim_token" not in dump and "fence_seq" not in dump


# --- AC12-04 / FND12-18 / D12-B (Stage 12.1): NoOp adapter ---

def test_d12_b_stage12_1_noop_zero_io(disabled_cfg, sample_req, sample_res, block_prohibited_side_effects):
    assert disabled_cfg.tracking.enabled is False
    noop = NoOpTrackingAdapter()
    assert isinstance(noop, TrackingPort)
    camp = project_campaign_metadata(
        disabled_cfg.model_copy(
            update={
                "tracking": TrackingSection(
                    enabled=True,
                    tracking_mode=TrackingMode.IN_MEMORY_FAKE,
                    synthetic_experiment_namespace="CKD_AGENT_LOOP_V2_MOCK",
                )
            }
        ),
        campaign_id=sample_req.campaign_id,
    )
    res1 = noop.record_campaign_metadata(camp)
    assert res1.outcome == TrackingOutcome.NOT_SUBMITTED
    assert res1.disabled is True
    assert res1.synthetic is True
    assert res1.recorded_count == 0
    assert res1.diagnostic is None


# --- FND12-19, 20, 21 & AC12-49(12.1): InMemoryFakeTrackingAdapter & controlled demo ---

def test_fnd12_19_20_21_fake_adapter_and_synthetic_demo(enabled_fake_cfg, sample_req, sample_res, block_prohibited_side_effects):
    fake = InMemoryFakeTrackingAdapter()
    assert isinstance(fake, TrackingPort)

    camp = project_campaign_metadata(enabled_fake_cfg, campaign_id=sample_req.campaign_id)
    payload = project_attempt_payload(enabled_fake_cfg, sample_req, sample_res)

    r_camp = fake.record_campaign_metadata(camp)
    r_att = fake.record_attempt_payload(payload)
    assert r_camp.outcome == TrackingOutcome.CONFIRMED_SUCCESS and r_camp.synthetic is True
    assert r_att.outcome == TrackingOutcome.CONFIRMED_SUCCESS and r_att.synthetic is True
    assert len(fake.recorded_campaigns) == 1
    assert len(fake.recorded_attempts) == 1

    # FND12-20: defensive copy / immutability
    snap = fake.recorded_attempts[0]
    with pytest.raises(ValidationError):
        snap.campaign = camp  # type: ignore[misc]
    assert snap is not fake.recorded_attempts[0]

    # Reject raw unprojected dict at fake adapter boundary (AC12-49 Stage 12.1)
    bad = fake.record_attempt_payload({"secret": "PAT-SENTINEL-999"})  # type: ignore[arg-type]
    assert bad.outcome == TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT
    assert bad.recorded_count == 0
    assert bad.diagnostic is not None and bad.diagnostic.diag_code == TrackingErrorCode.TRK_PRIVACY_REJECTED
    assert len(fake.recorded_attempts) == 1

    # FND12-21: unknown outcome never implies retry permission
    ambig_fake = InMemoryFakeTrackingAdapter(injected_outcome=TrackingOutcome.UNKNOWN_OUTCOME)
    r_ambig = ambig_fake.record_attempt_payload(payload)
    assert r_ambig.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_ambig.recorded_count == 0
    assert r_ambig.diagnostic is not None
    assert r_ambig.diagnostic.retry_class == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_ambig.outcome not in tracking_pkg.RETRY_ELIGIBLE_OUTCOMES

    # Controlled unexpected exception inside fake stays sanitized
    err_fake = InMemoryFakeTrackingAdapter(raise_unexpected=True)
    r_err = err_fake.record_campaign_metadata(camp)
    assert r_err.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_err.diagnostic is not None and r_err.diagnostic.diag_code == TrackingErrorCode.TRK_INTERNAL_ERROR
