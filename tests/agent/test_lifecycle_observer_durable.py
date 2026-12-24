"""Focused regression tests for F02 (AttemptTrackingPayload field fix) and
F03 (durable SQLite lifecycle observation persistence and restart recovery).
"""

from __future__ import annotations

from pathlib import Path

from agent.tracking.errors import TrackingOutcome
from agent.tracking.lifecycle_audit import ObservationDisposition, PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.models import (
    ArtifactReferenceProjection,
    AttemptIdentityProjection,
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    PooledOOFMetricsProjection,
    RequestedLogRegHyperparams,
    ResolvedLogRegHyperparams,
    TrackingLifecycleStatusProjection,
    TrackingOperationResult,
)


def _cfg(tmp_path: Path, *, enabled: bool = True) -> SyntheticMLflowConfig:
    return SyntheticMLflowConfig(
        enabled=enabled,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_synth.db",
        artifact_root=tmp_path / "artifacts",
        experiment_namespace="ckd-agent-synthetic-f02-f03",
    )


def _campaign(cid: str = "camp-f03-01") -> CampaignMetadataProjection:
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
        cv_folds=5,
        random_seed=42,
    )


def _attempt(
    cid: str = "camp-f03-01",
    eid: str = "exp-lr-01",
    attempt: int = 1,
    state: str = "SUCCEEDED",
    terminal: str = "FINISHED",
) -> AttemptTrackingPayload:
    return AttemptTrackingPayload(
        campaign=_campaign(cid),
        attempt=AttemptIdentityProjection(
            campaign_id=cid,
            session_run_id="run-01",
            experiment_id=eid,
            attempt=attempt,
            model_type="logistic_regression",
            optuna_trial_number=0,
        ),
        requested_hyperparameters=RequestedLogRegHyperparams(C=1.0, penalty="l2", class_weight=None),
        resolved_hyperparameters=ResolvedLogRegHyperparams(
            C=1.0, penalty="l2", class_weight=None, solver="liblinear", max_iter=1000, random_state=42
        ),
        pooled_oof_metrics=PooledOOFMetricsProjection(
            auroc=0.81,
            average_precision=0.72,
            brier_score=0.18,
            accuracy=0.79,
            precision=0.75,
            recall=0.70,
            f1=0.72,
            specificity=0.82,
        ),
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
        lifecycle_status=TrackingLifecycleStatusProjection(
            authoritative_state=state,
            mlflow_terminal_status=terminal,
        ),
    )


def test_f02_observe_attempt_and_f03_restart_persistence(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    backend = LocalSyntheticMLflowBackend(cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    store = tmp_path / "lifecycle_audit.db"

    obs1 = PostCommitLifecycleObserver(adapter, tracking_destination="local-sqlite-f02-f03", store_path=store)
    e_camp = obs1.observe_campaign(
        observation_id="obs-camp-1",
        metadata=_campaign(),
        lifecycle_state="INITIALIZED",
        committed_seq=1,
    )
    assert e_camp.disposition == ObservationDisposition.APPLIED

    e_att = obs1.observe_attempt(
        observation_id="obs-att-1",
        payload=_attempt(),
        lifecycle_state="SUCCEEDED",
        committed_seq=2,
    )
    assert e_att.disposition == ObservationDisposition.APPLIED
    assert e_att.campaign_id == "camp-f03-01"
    assert e_att.attempt_id == "exp-lr-01:a1"

    # Simulate process restart with a brand-new observer pointing at the same SQLite store
    obs2 = PostCommitLifecycleObserver(adapter, tracking_destination="local-sqlite-f02-f03", store_path=store)
    e_dup = obs2.observe_attempt(
        observation_id="obs-att-1",
        payload=_attempt(),
        lifecycle_state="SUCCEEDED",
        committed_seq=2,
    )
    assert e_dup.disposition == ObservationDisposition.DUPLICATE_IGNORED

    e_stale = obs2.observe_attempt(
        observation_id="obs-att-stale",
        payload=_attempt(),
        lifecycle_state="RUNNING",
        committed_seq=1,
    )
    assert e_stale.disposition == ObservationDisposition.STALE_IGNORED

    # Conflicting observation identity (same observation_id, different state)
    e_id_conflict = obs2.observe_attempt(
        observation_id="obs-att-1",
        payload=_attempt(state="FAILED", terminal="FAILED"),
        lifecycle_state="FAILED",
        committed_seq=2,
    )
    assert e_id_conflict.disposition == ObservationDisposition.CONFLICT_RECORDED

    # Equal-sequence contradictory observation (new observation_id, same seq=2, different state)
    e_eq_conflict = obs2.observe_attempt(
        observation_id="obs-att-eq-conflict",
        payload=_attempt(state="FAILED", terminal="FAILED"),
        lifecycle_state="FAILED",
        committed_seq=2,
    )
    assert e_eq_conflict.disposition == ObservationDisposition.CONFLICT_RECORDED
    assert len(obs2.export_audit_summary()) == 6


class _FlakyThenOkAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def record_campaign_metadata(self, metadata: CampaignMetadataProjection) -> TrackingOperationResult:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("simulated transient transport failure")
        return TrackingOperationResult(outcome=TrackingOutcome.CONFIRMED_SUCCESS, recorded_count=1)


def test_f03_unresolved_observation_retried_after_restart_and_verifier_enforced(tmp_path: Path) -> None:
    store = tmp_path / "lifecycle_retry.db"
    flaky = _FlakyThenOkAdapter()

    obs1 = PostCommitLifecycleObserver(flaky, tracking_destination="local-flaky", store_path=store)  # type: ignore[arg-type]
    first = obs1.observe_campaign(
        observation_id="obs-camp-retry",
        metadata=_campaign("camp-retry"),
        lifecycle_state="INITIALIZED",
        committed_seq=1,
    )
    assert first.disposition == ObservationDisposition.TRACKING_FAILED_ISOLATED
    assert first.reconciliation_required is True

    # Restart: unresolved observation MUST NOT be ignored as duplicate; it retries and succeeds.
    obs2 = PostCommitLifecycleObserver(flaky, tracking_destination="local-flaky", store_path=store)  # type: ignore[arg-type]
    second = obs2.observe_campaign(
        observation_id="obs-camp-retry",
        metadata=_campaign("camp-retry"),
        lifecycle_state="INITIALIZED",
        committed_seq=1,
    )
    assert second.disposition == ObservationDisposition.APPLIED
    assert second.reconciliation_required is False
    assert flaky.calls == 2

    # Verifier rejects unverified transition even if caller passes committed=True
    obs3 = PostCommitLifecycleObserver(
        flaky,  # type: ignore[arg-type]
        tracking_destination="local-flaky",
        store_path=store,
        committed_verifier=lambda cid, aid, state, seq: False,
    )
    rejected = obs3.observe_campaign(
        observation_id="obs-unverified",
        metadata=_campaign("camp-retry"),
        lifecycle_state="OPTIMIZATION_CLOSED",
        committed_seq=99,
        committed=True,
    )
    assert rejected.disposition == ObservationDisposition.OUT_OF_ORDER_DEFERRED
    assert rejected.reconciliation_required is True
