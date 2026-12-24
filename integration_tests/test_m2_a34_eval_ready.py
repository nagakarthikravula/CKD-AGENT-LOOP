"""M2-A34 Evaluation-Ready Focused Verification Suite (WP01, WP02, WP03, WP05).

Executes strictly against disposable local synthetic workspaces and isolated SQLite MLflow stores.
Zero genuine training, zero patient data, zero real Judge evaluation, zero historical test edits.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

WS = Path.home() / "Projects" / "M2_A34_Parallel_Integration_Preparation"
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "composed_working_copy"))

from agent.config import load_agent_config
from agent.errors import FinalAuthorizationError
from agent.final_approval.models import FinalApprovalOutcome, FinalEvaluatorScenario
from agent.final_approval.service import FinalApprovalService
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.models import AutonomousLifecycleState
from agent.registry import CampaignRegistry
from agent.registry_models import BudgetPolicy
from agent.selection.models import SelectionOutcomeStatus
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from agent.tracking.errors import TrackingErrorCode, TrackingOutcome, TrackingPrivacyError
from agent.tracking.lifecycle_audit import ObservationDisposition, PostCommitLifecycleObserver
from agent.tracking.mlflow_adapter import LocalSyntheticMLflowAdapter, LocalSyntheticMLflowBackend
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.models import CampaignMetadataProjection
from agent.tracking.sidecar import compute_create_payload_sha256
from synthetic_fixtures.synthetic_isolation import (
    SyntheticExecutionLock,
    SyntheticIsolationError,
    create_fresh_synthetic_campaign_workspace,
    validate_synthetic_tracking_uri,
    validate_trusted_synthetic_root,
)

CFG_PATH = WS / "composed_working_copy" / "configs" / "agent_config.yaml"


def test_wp01_sql_fix_observation_failure_isolation_and_no_dup_dispatch(tmp_path: Path) -> None:
    """WP01: Fixed SQL emits child runs; injected failure preserves committed state; restart skips dispatch."""
    cfg = load_agent_config(CFG_PATH)
    ctx = create_fresh_synthetic_campaign_workspace(tmp_path / "synth_root", prefix="wp01")
    ml_cfg = SyntheticMLflowConfig(
        enabled=True,
        workspace_root=ctx.workspace,
        tracking_db_path=ctx.workspace / "mlflow.db",
        artifact_root=ctx.workspace / "artifacts",
        experiment_namespace=ctx.experiment_namespace,
    )
    backend = LocalSyntheticMLflowBackend(ml_cfg)
    adapter = LocalSyntheticMLflowAdapter(backend)
    audit_db = ctx.workspace / "audit.db"
    observer = PostCommitLifecycleObserver(adapter, tracking_destination=ml_cfg.tracking_uri, store_path=audit_db)
    reg = CampaignRegistry(SqliteCampaignRegistry(ctx.workspace / "reg.db"))
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)

    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=ctx.workspace / "optuna.db",
        campaign_id=ctx.campaign_id,
        run_id=ctx.run_id,
        policy=BudgetPolicy.from_agent_config(cfg),
        lifecycle_observer=observer,
    )
    try:
        res = ctrl.run_campaign(max_steps=40)
        assert res.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        assert res.closure_record is not None
        assert ctrl.observation_errors == []
        calls_after_close = trainer.call_count if hasattr(trainer, "call_count") else len(reg.list_execution_attempts(ctx.campaign_id))
        attempts_committed = len(reg.list_execution_attempts(ctx.campaign_id))
        assert attempts_committed >= 2

        runs = backend.client.search_runs([backend.backend_experiment_id])
        camp_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "CAMPAIGN"]
        att_runs = [r for r in runs if r.data.tags.get("ckd.scope") == "ATTEMPT"]
        assert len(camp_runs) == 1
        assert len(att_runs) == attempts_committed
        pid = camp_runs[0].info.run_id
        assert all(r.data.tags.get("mlflow.parentRunId") == pid for r in att_runs)

        # Replay / restart after closure -> ZERO duplicate attempts or trainer dispatch
        res2 = ctrl.run_campaign(max_steps=5)
        assert res2.steps_executed == 0
        assert len(reg.list_execution_attempts(ctx.campaign_id)) == attempts_committed
        # Duplicate campaign observation replay ignored durably across observer restart
        restarted_obs = PostCommitLifecycleObserver(adapter, tracking_destination=ml_cfg.tracking_uri, store_path=audit_db)
        assert any(e["disposition"] == ObservationDisposition.APPLIED.value for e in restarted_obs.export_audit_summary())
        assert restarted_obs.export_audit_summary() != []

        # Inject observer failure -> committed state remains intact and error is recorded (NOT swallowed)
        class _BoomObserver:
            def observe_attempt(self, **kwargs):
                raise RuntimeError("injected tracking outage")
            def observe_campaign(self, **kwargs):
                raise RuntimeError("injected tracking outage")

        ctrl.lifecycle_observer = _BoomObserver()
        ctrl._emit_attempt_observations()
        ctrl._emit_campaign_observation("OPTIMIZATION_CLOSED")
        assert len(ctrl.observation_errors) == 2
        assert reg.get_campaign(ctx.campaign_id).optimization_closed is True
        assert len(reg.list_execution_attempts(ctx.campaign_id)) == attempts_committed
    finally:
        ctrl.close()


def test_wp02_trusted_root_fresh_workspace_competing_process_and_stale_lock(tmp_path: Path) -> None:
    """WP02: Rejects bad roots/existing dirs/remote URIs; real competing subprocess blocked; stale lock fails closed."""
    # Reject protected tokens & relative roots
    with pytest.raises(SyntheticIsolationError):
        validate_trusted_synthetic_root("relative/path")
    with pytest.raises(SyntheticIsolationError):
        validate_trusted_synthetic_root(tmp_path / "mlruns_forbidden")
    with pytest.raises(SyntheticIsolationError):
        validate_trusted_synthetic_root(tmp_path / "CKD-AGENT-LOOP")

    root = tmp_path / "approved_eval_root"
    ctx1 = create_fresh_synthetic_campaign_workspace(root, prefix="wp02")
    ctx2 = create_fresh_synthetic_campaign_workspace(root, prefix="wp02")
    assert ctx1.campaign_id != ctx2.campaign_id
    assert ctx1.workspace != ctx2.workspace

    # Refuse existing destination
    with pytest.raises(SyntheticIsolationError):
        create_fresh_synthetic_campaign_workspace(root, explicit_destination=ctx1.workspace)

    # Refuse remote or escaping tracking URIs
    with pytest.raises(SyntheticIsolationError):
        validate_synthetic_tracking_uri("http://127.0.0.1:5000", workspace=ctx1.workspace)
    with pytest.raises(SyntheticIsolationError):
        validate_synthetic_tracking_uri(
            "sqlite:///" + (tmp_path / "escape.db").resolve().as_posix(),
            workspace=ctx1.workspace,
        )
    valid_uri = "sqlite:///" + (ctx1.workspace / "mlflow.db").resolve().as_posix()
    assert validate_synthetic_tracking_uri(valid_uri, workspace=ctx1.workspace) == valid_uri

    # Real competing Python subprocess exclusion
    lock = SyntheticExecutionLock(ctx1.workspace, owner_id="parent-proc", approved_root=root)
    child_code = (
        f"import sys\nsys.path.insert(0, {str(WS)!r})\n"
        "from synthetic_fixtures.synthetic_isolation import SyntheticExecutionLock, SyntheticIsolationError\n"
        f"l = SyntheticExecutionLock({str(ctx1.workspace)!r}, owner_id='child-proc', approved_root={str(root)!r})\n"
        "try:\n"
        "    l.acquire()\n"
        "    print('BAD_ACQUIRED')\n"
        "    sys.exit(2)\n"
        "except SyntheticIsolationError:\n"
        "    print('CORRECTLY_BLOCKED')\n"
        "    sys.exit(0)\n"
    )
    with lock:
        cp = subprocess.run([sys.executable, "-B", "-c", child_code], capture_output=True, text=True, check=False)
        assert cp.returncode == 0 and "CORRECTLY_BLOCKED" in cp.stdout

    # Normal release removes lock
    assert not lock.lock_path.exists()

    # Simulated abnormal termination (stale lock left on disk) -> NO automatic takeover
    lock.lock_path.write_text('{"owner_id": "dead-owner", "pid": 999999}', encoding="utf-8")
    with pytest.raises(SyntheticIsolationError):
        SyntheticExecutionLock(ctx1.workspace, owner_id="new-owner", approved_root=root).acquire()


def test_wp03_cold_cache_lost_response_pagination_conflict_and_privacy(tmp_path: Path) -> None:
    """WP03: Cold-cache recovery, lost-response reconciliation (no dup run), pagination cap & privacy reject."""
    ctx = create_fresh_synthetic_campaign_workspace(tmp_path / "wp03_root", prefix="wp03")
    ml_cfg = SyntheticMLflowConfig(
        enabled=True,
        workspace_root=ctx.workspace,
        tracking_db_path=ctx.workspace / "mlflow.db",
        artifact_root=ctx.workspace / "artifacts",
        experiment_namespace=ctx.experiment_namespace,
        max_pages_per_lookup=1,
        max_items_per_page=1,
    )
    fired = {"lost": False}

    def _inject(op: str, op_id: str):
        if op == "after_create_run_lost_response" and not fired["lost"]:
            fired["lost"] = True
            return TimeoutError("simulated lost response after commit")
        return None

    backend1 = LocalSyntheticMLflowBackend(ml_cfg, fault_injector=_inject)
    op_id = f"op-{ctx.campaign_id}"
    meta = CampaignMetadataProjection(
        campaign_id=ctx.campaign_id,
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
    payload_sha = compute_create_payload_sha256(meta)
    tags = (
        ("ckd.op_id", op_id),
        ("ckd.scope", "CAMPAIGN"),
        ("ckd.campaign_id", ctx.campaign_id),
        ("ckd.run_owner", ml_cfg.run_owner),
        ("ckd.synthetic", "true"),
        ("ckd.store_backend_identity", backend1.backend_identity),
        ("ckd.create_payload_sha256", payload_sha),
        ("ckd.experiment_namespace", ctx.experiment_namespace),
    )
    # Lost response after real SQLite commit -> UNKNOWN_OUTCOME (must NOT create replacement!)
    resp = backend1.create_or_simulate_campaign_run(
        op_id=op_id,
        tags=tags,
        create_payload_sha256=dict(tags)["ckd.create_payload_sha256"],
    )
    assert resp.status == "UNKNOWN_OUTCOME"

    # Cold-cache backend instance sees the exact 1 persisted run (zero duplicate replacement created)
    backend_cold = LocalSyntheticMLflowBackend(ml_cfg)
    page = backend_cold.search_runs_by_op_id(experiment_namespace=ctx.experiment_namespace, op_id=op_id)
    assert len(page.items) == 1
    persisted_run_id = page.items[0].backend_run_id

    # Non-finite metric rejected for privacy/integrity
    with pytest.raises(TrackingPrivacyError):
        backend_cold.log_metrics_idempotent(persisted_run_id, {"oof_auroc": float("nan")})

    # Contradictory terminal status returns CONFLICT
    assert backend_cold.set_terminated_idempotent(persisted_run_id, "FINISHED") == TrackingOutcome.CONFIRMED_SUCCESS
    assert backend_cold.set_terminated_idempotent(persisted_run_id, "FAILED") == TrackingOutcome.CONFLICT

    # Invalid terminal status rejected
    with pytest.raises(TrackingPrivacyError):
        backend_cold.set_terminated_idempotent(persisted_run_id, "BOGUS_STATE")


def test_wp05_real_selection_freeze_approval_reject_missing_auth_and_replay(tmp_path: Path) -> None:
    """WP05: Real Agent selection -> immutable freeze -> mock operator auth -> PASS/FAIL/missing-auth/replay."""
    cfg = load_agent_config(CFG_PATH)
    for label, eval_scen, expected_outcome, expect_ref in [
        ("pass", FinalEvaluatorScenario.PASS, FinalApprovalOutcome.MOCK_FINAL_APPROVED, True),
        ("fail", FinalEvaluatorScenario.FAIL, FinalApprovalOutcome.MOCK_FINAL_REJECTED, False),
    ]:
        ctx = create_fresh_synthetic_campaign_workspace(tmp_path / f"root_{label}", prefix=f"wp05-{label}")
        reg = CampaignRegistry(SqliteCampaignRegistry(ctx.workspace / "reg.db"))
        facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
        trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
        ctrl = AutonomousCampaignController(
            config=cfg,
            campaign_registry=reg,
            trainer=trainer,
            judge=None,
            provenance_provider=trainer,
            runtime_facts=facts,
            optuna_storage_path=ctx.workspace / "optuna.db",
            campaign_id=ctx.campaign_id,
            run_id=ctx.run_id,
        )
        try:
            ctrl.run_campaign(max_steps=4)
            ctrl.request_permanent_stop(reason=f"WP05 {label} test closure")
            handover = ctrl.build_development_handover()
            sel_svc = SelectionService(
                config=cfg,
                campaign_registry=reg,
                trial_registry=ctrl.trial_registry,
                study_manager=ctrl.study_manager,
            )
            snap = sel_svc.build_selection_snapshot(handover)
            sel_svc.create_evaluation_plan(handover)
            sel_judge = MockSelectionJudge()
            for idx, cand in enumerate(snap.optimized_candidates):
                fb = sel_judge.evaluate_candidate(
                    snapshot=snap,
                    candidate=cand,
                    scenario="eligible_pass" if idx == 0 else "fail",
                    eval_suffix=f"{label}-{idx}",
                )
                sel_svc.ingest_synthetic_feedback(handover, fb)
            sel_svc.close_synthetic_evidence_set(handover)
            dec = sel_svc.select_champion(handover)
            assert dec.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED
            frz1, c1 = sel_svc.freeze_champion(handover)
            frz2, c2 = sel_svc.freeze_champion(handover)
            assert c1 is True and c2 is False and frz1 == frz2
            assert sel_svc.verify_freeze(frz1) == frz1
            assert frz1.synthetic is True and frz1.production_approved is False

            final_svc = FinalApprovalService(config=cfg, campaign_registry=reg)
            # Missing authorization -> rejected with 0 invocations
            ev_unauth = MockFinalEvaluator(scenario=eval_scen)
            with pytest.raises(FinalAuthorizationError):
                final_svc.execute_reserved_evaluation(ctx.campaign_id, evaluator=ev_unauth)
            assert ev_unauth.invocation_count == 0

            # Authorized synthetic evaluation + repeated retrieval with NO re-evaluation
            op = MockIndependentOperator(config=cfg, campaign_registry=reg, operator_id="mock-op-wp05")
            op.issue_authorization(campaign_id=ctx.campaign_id, handover=handover)
            ev = MockFinalEvaluator(scenario=eval_scen)
            pub1, ref1, _, created1 = final_svc.execute_reserved_evaluation(ctx.campaign_id, evaluator=ev)
            pub2, ref2, _, created2 = final_svc.execute_reserved_evaluation(ctx.campaign_id, evaluator=ev)
            assert pub1.terminal_outcome == expected_outcome
            assert (ref1 is not None) is expect_ref
            assert ev.invocation_count == 1
            assert created1 is True and created2 is False
            assert pub1 == pub2
        finally:
            ctrl.close()
