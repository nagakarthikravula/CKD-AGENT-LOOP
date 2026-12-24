"""Stage 12.3 local synthetic SQLite-backed MLflow adapter tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.tracking.errors import TrackingErrorCode, TrackingOutcome, TrackingPrivacyError
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.mlflow_classifier import classify_mlflow_outcome
from agent.tracking.models import (
    ArtifactReferenceProjection,
    AttemptIdentityProjection,
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    PooledOOFMetricsProjection,
    RequestedLogRegHyperparams,
    ResolvedLogRegHyperparams,
    TrackingLifecycleStatusProjection,
)


def _cfg(tmp_path: Path, *, enabled: bool = True, namespace: str = "ckd-agent-synthetic-stage12-3") -> SyntheticMLflowConfig:
    return SyntheticMLflowConfig(
        enabled=enabled,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_synth.db",
        artifact_root=tmp_path / "artifacts",
        experiment_namespace=namespace,
    )


def _campaign_dto(cid: str = "camp-s123-01") -> CampaignMetadataProjection:
    return CampaignMetadataProjection(
        campaign_id=cid,
        execution_mode="mock",
        tracking_scope="synthetic_mock",
        dataset_version="V2",
        feature_schema_version="2.0",
        feature_bundle="full_v2",
        evaluation_protocol_version="v2-sgkf5-dev-1.0",
        training_protocol_version="v2-train-pipeline-1.0",
        preprocessing_profile="default_v2",
        calibration_method="none",
        decision_threshold=0.5,
        random_seed=42,
        cv_folds=5,
    )


def _attempt_dto(cid: str = "camp-s123-01", eid: str = "exp-lr-01", attempt: int = 1) -> AttemptTrackingPayload:
    return AttemptTrackingPayload(
        campaign=_campaign_dto(cid),
        attempt=AttemptIdentityProjection(
            campaign_id=cid,
            session_run_id="run-01",
            experiment_id=eid,
            attempt=attempt,
            model_type="logistic_regression",
            optuna_trial_number=0,
        ),
        requested_hyperparameters=RequestedLogRegHyperparams(C=1.0, penalty="l2", class_weight=None),
        resolved_hyperparameters=ResolvedLogRegHyperparams(C=1.0, penalty="l2", class_weight=None, solver="liblinear", max_iter=1000, random_state=42),
        pooled_oof_metrics=PooledOOFMetricsProjection(auroc=0.81, average_precision=0.72, brier_score=0.18, accuracy=0.79, precision=0.75, recall=0.70, f1=0.72, specificity=0.82),
        artifact_reference=ArtifactReferenceProjection(
            artifact_id="art-001",
            artifact_uri=f"{cid}/{eid}/attempt_{attempt:03d}/pipeline.joblib",
            manifest_uri=f"{cid}/{eid}/attempt_{attempt:03d}/manifest.json",
            provenance_uri=f"{cid}/{eid}/attempt_{attempt:03d}/provenance.json",
            artifact_sha256="a" * 64,
            provenance_sha256="b" * 64,
            artifact_size_bytes=1024,
            serialization_format="joblib",
            dataset_fingerprint="c" * 64,
            split_manifest_id="d" * 64,
        ),
        lifecycle_status=TrackingLifecycleStatusProjection(authoritative_state="SUCCEEDED", mlflow_terminal_status="FINISHED"),
    )


def test_tracking_disabled_default_is_noop(tmp_path: Path):
    cfg = _cfg(tmp_path, enabled=False)
    backend = LocalSyntheticMLflowBackend(cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    res = adapter.record_campaign_metadata(_campaign_dto())
    assert res.outcome == TrackingOutcome.NOT_SUBMITTED
    assert res.recorded_count == 0
    assert not (tmp_path / "mlflow_synth.db").exists()


def test_config_rejects_escape_and_non_synthetic_namespace(tmp_path: Path):
    with pytest.raises(TrackingPrivacyError):
        SyntheticMLflowConfig(
            enabled=True,
            workspace_root=tmp_path,
            tracking_db_path=tmp_path.parent / "escape.db",
            artifact_root=tmp_path / "artifacts",
        )
    with pytest.raises(ValueError):
        _cfg(tmp_path, namespace="ckd-production-tracking")


def test_campaign_and_attempt_runs_parent_and_persistence(tmp_path: Path):
    cfg = _cfg(tmp_path)
    backend = LocalSyntheticMLflowBackend(cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    c_res = adapter.record_campaign_metadata(_campaign_dto())
    assert c_res.outcome == TrackingOutcome.CONFIRMED_SUCCESS
    a_res = adapter.record_attempt_payload(_attempt_dto())
    assert a_res.outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Reopen store from scratch
    backend2 = LocalSyntheticMLflowBackend(cfg)
    exp_id = backend2.backend_experiment_id
    runs = backend2.client.search_runs([exp_id])
    assert len(runs) == 2
    camp = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
    att = [r for r in runs if r.data.tags.get("ckd.scope") == "ATTEMPT"]
    assert len(camp) == 1 and len(att) == 1
    assert att[0].data.tags.get("mlflow.parentRunId") == camp[0].info.run_id
    assert att[0].data.tags.get("ckd.synthetic") == "true"
    assert att[0].data.tags.get("ckd.artifact_sha256") == "a" * 64


def test_param_metric_tag_terminal_replay_and_conflicts(tmp_path: Path):
    cfg = _cfg(tmp_path)
    backend = LocalSyntheticMLflowBackend(cfg)
    exp_id = backend.backend_experiment_id
    run = backend.client.create_run(exp_id, tags={"ckd.synthetic": "true", "ckd.op_id": "trop-replay"})
    rid = run.info.run_id

    # Parameter idempotent replay & conflict
    assert backend.log_params_idempotent(rid, {"model_type": "logistic_regression"}) == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend.log_params_idempotent(rid, {"model_type": "logistic_regression"}) == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend.log_params_idempotent(rid, {"model_type": "xgboost"}) == TrackingOutcome.CONFLICT

    # Metric idempotent replay (no duplicate history rows), None omitted, non-finite rejected
    assert backend.log_metrics_idempotent(rid, {"auroc": 0.82, "brier": None}, step=0, timestamp_ms=1700000000000) == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend.log_metrics_idempotent(rid, {"auroc": 0.82}, step=0, timestamp_ms=1700000000000) == TrackingOutcome.CONFIRMED_SUCCESS
    hist = backend.client.get_metric_history(rid, "auroc")
    assert len(hist) == 1
    assert backend.log_metrics_idempotent(rid, {"auroc": 0.99}, step=0, timestamp_ms=1700000000000) == TrackingOutcome.CONFLICT
    with pytest.raises(TrackingPrivacyError):
        backend.log_metrics_idempotent(rid, {"auroc": float("nan")})

    # Identity tag immutability
    assert backend.set_tags_preserving_identity(rid, {"ckd.op_id": "trop-other"}, immutable_keys=frozenset({"ckd.op_id"})) == TrackingOutcome.CONFLICT

    # Terminal status idempotent & contradictory rejection
    assert backend.set_terminated_idempotent(rid, "FINISHED") == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend.set_terminated_idempotent(rid, "FINISHED") == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend.set_terminated_idempotent(rid, "FAILED") == TrackingOutcome.CONFLICT


def test_classifier_conservative_unknown_outcome():
    c_timeout = classify_mlflow_outcome(TimeoutError("network timeout"), dispatched=True, operation="create_run")
    assert c_timeout.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert c_timeout.retryable is False
    assert c_timeout.reconciliation_required is True

    c_priv = classify_mlflow_outcome(TrackingPrivacyError(), dispatched=False, operation="create_run")
    assert c_priv.outcome == TrackingOutcome.NOT_SUBMITTED
    assert c_priv.reconciliation_required is False

    c_param = classify_mlflow_outcome(RuntimeError("Changing param values is not allowed"), dispatched=True, operation="log_param")
    assert c_param.outcome == TrackingOutcome.CONFLICT
    assert c_param.error_code == TrackingErrorCode.TRK_PARAM_CONFLICT
