"""Stage 12.4 post-commit lifecycle tracking, P12-A17-004 ordering, and audit tests."""

from __future__ import annotations

from pathlib import Path

from agent.tracking.errors import TrackingOutcome
from agent.tracking.lifecycle_audit import ObservationDisposition, PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.models import CampaignMetadataProjection


def _cfg(tmp_path: Path) -> SyntheticMLflowConfig:
    return SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_s124.db",
        artifact_root=tmp_path / "artifacts",
        experiment_namespace="ckd-agent-synthetic-stage12-4",
    )


def _camp(cid: str = "camp-s124-01") -> CampaignMetadataProjection:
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


def test_post_commit_ordering_duplicate_and_stale_p12_a17_004(tmp_path: Path):
    backend = LocalSyntheticMLflowBackend(_cfg(tmp_path))
    adapter = LocalSyntheticMLflowAdapter(backend)
    obs = PostCommitLifecycleObserver(adapter, tracking_destination=backend.backend_identity)

    # Uncommitted transition rejected
    e0 = obs.observe_campaign(observation_id="obs-0", metadata=_camp(), lifecycle_state="INITIALIZING", committed_seq=1, committed=False)
    assert e0.disposition == ObservationDisposition.OUT_OF_ORDER_DEFERRED
    assert e0.tracking_outcome == TrackingOutcome.NOT_SUBMITTED

    # Committed transition applied
    e1 = obs.observe_campaign(observation_id="obs-1", metadata=_camp(), lifecycle_state="CLOSED", committed_seq=5, committed=True)
    assert e1.disposition == ObservationDisposition.APPLIED
    assert e1.tracking_outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Duplicate observation_id ignored
    e2 = obs.observe_campaign(observation_id="obs-1", metadata=_camp(), lifecycle_state="CLOSED", committed_seq=5, committed=True)
    assert e2.disposition == ObservationDisposition.DUPLICATE_IGNORED

    # Stale older committed_seq ignored without overwriting newer state
    e3 = obs.observe_campaign(observation_id="obs-stale", metadata=_camp(), lifecycle_state="RUNNING", committed_seq=2, committed=True)
    assert e3.disposition == ObservationDisposition.STALE_IGNORED

    audit = obs.export_audit_summary()
    assert len(audit) == 4
    assert [x["disposition"] for x in audit] == [
        "OUT_OF_ORDER_DEFERRED",
        "APPLIED",
        "DUPLICATE_IGNORED",
        "STALE_IGNORED",
    ]


def test_tracking_failure_is_isolated_from_authoritative_state(tmp_path: Path):
    def _boom(op: str, _op_id: str) -> Exception | None:
        if op == "before_create_run":
            return RuntimeError("simulated MLflow backend outage")
        return None

    backend = LocalSyntheticMLflowBackend(_cfg(tmp_path), fault_injector=_boom)
    adapter = LocalSyntheticMLflowAdapter(backend)
    obs = PostCommitLifecycleObserver(adapter, tracking_destination=backend.backend_identity)

    e = obs.observe_campaign(observation_id="obs-fail", metadata=_camp(), lifecycle_state="ACTIVE", committed_seq=1, committed=True)
    assert e.disposition == ObservationDisposition.TRACKING_FAILED_ISOLATED
    assert e.tracking_outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert e.reconciliation_required is True
