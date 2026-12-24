"""Focused tests for WP02-R01 (trusted campaign-parent identity) & WP02-R04 (truthful demo exit codes)."""

from __future__ import annotations

from pathlib import Path

from agent.orchestration.models import AutonomousLifecycleState
from agent.tracking.errors import TrackingOutcome
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.models import CampaignMetadataProjection
from run_standalone_demo import classify_outcome


def _cfg(tmp_path: Path) -> SyntheticMLflowConfig:
    return SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_r01.db",
        artifact_root=tmp_path / "ml_artifacts_r01",
        experiment_namespace="ckd-agent-synthetic-wp02-r01",
    )


def _meta(cid: str = "camp-r01", max_folds: int = 5) -> CampaignMetadataProjection:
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
        cv_folds=max_folds,
        random_seed=42,
    )


def test_r01_idempotent_adoption_and_trusted_identity_conflict(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    backend = LocalSyntheticMLflowBackend(cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)

    r1 = adapter.record_campaign_metadata(_meta())
    assert r1.outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Repeated call adopts same single parent run
    r2 = adapter.record_campaign_metadata(_meta())
    assert r2.outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Restart with fresh adapter adopts same single verified parent run
    adapter2 = LocalSyntheticMLflowAdapter(LocalSyntheticMLflowBackend(cfg))
    r3 = adapter2.record_campaign_metadata(_meta())
    assert r3.outcome == TrackingOutcome.CONFIRMED_SUCCESS

    runs = backend.client.search_runs([backend.backend_experiment_id])
    camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
    assert len(camp_runs) == 1

    # Conflicting payload digest (same ckd.op_id, tampered ckd.create_payload_sha256) MUST fail closed with CONFLICT
    orig_sha = camp_runs[0].data.tags["ckd.create_payload_sha256"]
    backend.client.set_tag(camp_runs[0].info.run_id, "ckd.create_payload_sha256", "0" * 64)
    r_conflict = adapter2.record_campaign_metadata(_meta())
    assert r_conflict.outcome == TrackingOutcome.CONFLICT

    # Restore valid digest, then stale cached run ID is cleared & reconciled cleanly
    backend.client.set_tag(camp_runs[0].info.run_id, "ckd.create_payload_sha256", orig_sha)
    adapter2._campaign_run_ids["camp-r01"] = "nonexistent-stale-run-id"
    r_reconcile = adapter2.record_campaign_metadata(_meta())
    assert r_reconcile.outcome == TrackingOutcome.CONFIRMED_SUCCESS


def test_r04_truthful_demo_exit_codes() -> None:
    assert classify_outcome(AutonomousLifecycleState.OPTIMIZATION_CLOSED) == ("TERMINAL_COMPLETED", 0)
    assert classify_outcome(AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY) == ("TERMINAL_COMPLETED", 0)
    assert classify_outcome(AutonomousLifecycleState.PAUSED) == ("PAUSED_INCOMPLETE", 2)
    assert classify_outcome(AutonomousLifecycleState.OPTIMIZING) == ("BOUNDED_INCOMPLETE", 2)
    assert classify_outcome(AutonomousLifecycleState.RECONCILIATION_REQUIRED) == ("RECONCILIATION_REQUIRED", 3)
    assert classify_outcome(AutonomousLifecycleState.BLOCKED_INTEGRITY) == ("FAILED_INVARIANT", 4)
    assert classify_outcome(AutonomousLifecycleState.FAILED_INIT) == ("FAILED_INVARIANT", 4)
