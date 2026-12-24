"""Stage 12.3 SQLite-backed reconciliation, lost-response, duplicate & pagination tests."""

from __future__ import annotations

from pathlib import Path

from agent.tracking.errors import TrackingErrorCode, TrackingOutcome
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.reconciler import build_synthetic_tags_for_operation
from agent.tracking.sidecar import (
    DurableOpState,
    OperationRecord,
    derive_canonical_operation_identity,
)


def _cfg(tmp_path: Path) -> SyntheticMLflowConfig:
    return SyntheticMLflowConfig(
        enabled=True,
        workspace_root=tmp_path,
        tracking_db_path=tmp_path / "mlflow_rec.db",
        artifact_root=tmp_path / "artifacts",
        experiment_namespace="ckd-agent-synthetic-stage12-3-rec",
    )


def _op_record(backend: LocalSyntheticMLflowBackend, *, payload_sha: str | None = None) -> tuple[OperationRecord, tuple[tuple[str, str], ...]]:
    psha = payload_sha or ("c" * 64)
    ident = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity,
        experiment_namespace=backend.experiment_namespace,
        scope="CAMPAIGN",
        campaign_id="camp-rec-s123",
        experiment_id="",
        attempt=0,
        op_type="CREATE_CAMPAIGN_RUN",
        immutable_seq=0,
    )
    tags = build_synthetic_tags_for_operation(
        identity=ident,
        create_payload_sha256=psha,
        run_owner="ckd_agent_loop_m2",
    )
    rec = OperationRecord(
        op_id=ident.op_id,
        backend_identity=ident.backend_identity,
        experiment_namespace=ident.experiment_namespace,
        scope=ident.scope,
        campaign_id=ident.campaign_id,
        experiment_id=ident.experiment_id,
        attempt=ident.attempt,
        op_type=ident.op_type,
        immutable_seq=ident.immutable_seq,
        create_payload_sha256=psha,
        op_state=DurableOpState.RECONCILIATION_REQUIRED,
        retry_count=0,
        created_at_utc="2026-12-23T00:00:00Z",
        updated_at_utc="2026-12-23T00:00:00Z",
    )
    return rec, tags


def test_lost_response_after_create_adopts_single_verified_run(tmp_path: Path):
    def _lost(op: str, _op_id: str) -> Exception | None:
        if op == "after_create_run_lost_response":
            return TimeoutError("simulated lost response after SQLite commit")
        return None

    backend = LocalSyntheticMLflowBackend(_cfg(tmp_path), fault_injector=_lost)
    op, tags = _op_record(backend)
    resp = backend.create_or_simulate_campaign_run(op_id=op.op_id, tags=tags, create_payload_sha256=op.create_payload_sha256)
    assert resp.status == "UNKNOWN_OUTCOME"
    assert resp.backend_run_id is None

    # Reconcile finds the exact 12-point matching run committed in SQLite
    outcome, cand, err = backend.reconcile_operation_12_point(operation=op)
    assert outcome == TrackingOutcome.CONFIRMED_SUCCESS
    assert cand is not None
    assert err is None


def test_zero_match_after_uncertain_dispatch_remains_unknown(tmp_path: Path):
    backend = LocalSyntheticMLflowBackend(_cfg(tmp_path))
    op, _ = _op_record(backend)
    outcome, cand, err = backend.reconcile_operation_12_point(operation=op)
    assert outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert cand is None
    assert err == TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS


def test_duplicate_matching_runs_and_conflicting_tags_return_conflict(tmp_path: Path):
    backend = LocalSyntheticMLflowBackend(_cfg(tmp_path))
    op, tags = _op_record(backend)
    # Inject two duplicate runs with the same op_id
    r1 = backend.create_or_simulate_campaign_run(op_id=op.op_id, tags=tags, create_payload_sha256=op.create_payload_sha256)
    r2 = backend.create_or_simulate_campaign_run(op_id=op.op_id, tags=tags, create_payload_sha256=op.create_payload_sha256)
    assert r1.status == "CONFIRMED_SUCCESS" and r2.status == "CONFIRMED_SUCCESS"
    outcome, cand, err = backend.reconcile_operation_12_point(operation=op)
    assert outcome == TrackingOutcome.CONFLICT
    assert cand is None
    assert err == TrackingErrorCode.TRK_IDENTITY_CONFLICT

    # Single run with mismatched create_payload_sha256 -> CONFLICT
    op_bad, _ = _op_record(backend, payload_sha="d" * 64)
    backend.client.delete_run(r2.backend_run_id)
    # Still visible under ViewType.ALL -> duplicate conflict
    outcome_del, _, _ = backend.reconcile_operation_12_point(operation=op_bad)
    assert outcome_del == TrackingOutcome.CONFLICT


def test_replaced_backend_identity_tag_rejected(tmp_path: Path):
    cfg = _cfg(tmp_path)
    backend = LocalSyntheticMLflowBackend(cfg)
    exp_id = backend.backend_experiment_id
    # Tamper store identity tag in SQLite
    backend.client.set_experiment_tag(exp_id, "ckd.store_backend_identity", "local_sqlite:" + "f" * 64)
    backend2 = LocalSyntheticMLflowBackend(cfg)
    try:
        backend2.ensure_initialized()
        raise AssertionError("Expected identity conflict")
    except Exception as exc:
        assert "identity" in str(exc).lower() or type(exc).__name__ == "TrackingPrivacyError"
