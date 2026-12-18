"""Phase 11 SQLite v1.5.0 migration and all 9 crash/interruption boundary recovery tests (Section 35)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from agent.errors import FinalAuthorizationError, FinalExecutionOwnershipError, PersistenceError, ReconciliationRequiredError
from agent.final_approval.models import (
    AllowanceStatus,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluatorScenario,
)
from agent.final_approval.service import FinalApprovalService, _InjectedCrashError
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.registry import CampaignRegistry
from agent.registry_models import REGISTRY_SCHEMA_VERSION
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env


def _create_legacy_db(db_path: Path, schema_version: str) -> None:
    backend = SqliteCampaignRegistry(db_path)
    backend.initialize()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE schema_metadata SET value = ? WHERE key = 'schema_version';",
            (schema_version,),
        )
        for tbl in (
            "synthetic_final_quarantined_evidence",
            "synthetic_final_execution_claims",
            "synthetic_holdout_aliases",
            "synthetic_holdout_registry",
            "synthetic_final_decisions",
            "mock_approved_references",
            "synthetic_final_public_results",
            "synthetic_final_private_results",
            "synthetic_final_operations",
            "synthetic_holdout_allowances",
            "synthetic_final_authorizations",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {tbl};")
        if schema_version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
            conn.execute("DROP TABLE IF EXISTS expected_evaluation_plans;")
        if schema_version in ("1.0.0", "1.1.0", "1.2.0"):
            for tbl in (
                "frozen_champions",
                "selection_decisions",
                "synthetic_validation_feedback",
                "selection_evidence_sets",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {tbl};")
        if schema_version in ("1.0.0", "1.1.0"):
            conn.execute("DROP TABLE IF EXISTS controller_leases;")
            conn.execute("DROP TABLE IF EXISTS feedback_decisions;")
            conn.execute("DROP TABLE IF EXISTS closure_records;")
        if schema_version == "1.0.0":
            conn.execute("DROP TABLE IF EXISTS optuna_studies;")
            conn.execute("DROP TABLE IF EXISTS optuna_trial_bindings;")
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("prior_version", ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"])
def test_v1_5_migration_preserves_rows_supports_rollback_and_does_not_grant_auth(
    tmp_path: Path, valid_agent_config, prior_version: str
) -> None:
    db_path = tmp_path / f"legacy_{prior_version}.sqlite3"
    if prior_version == "1.4.0":
        env = make_frozen_campaign_env(tmp_path / "f14", valid_agent_config, campaign_id="camp-v14-hist")
        db_path = env["reg_db"]
        conn = sqlite3.connect(db_path)
        for tbl in (
            "synthetic_final_quarantined_evidence",
            "synthetic_final_execution_claims",
            "synthetic_holdout_aliases",
            "synthetic_holdout_registry",
            "synthetic_final_decisions",
            "mock_approved_references",
            "synthetic_final_public_results",
            "synthetic_final_private_results",
            "synthetic_final_operations",
            "synthetic_holdout_allowances",
            "synthetic_final_authorizations",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {tbl};")
        conn.execute("UPDATE schema_metadata SET value = '1.4.0' WHERE key = 'schema_version';")
        conn.commit()
        conn.close()
    else:
        _create_legacy_db(db_path, prior_version)

    # Injected mid-migration crash rolls back cleanly
    def _fail_hook(_conn: sqlite3.Connection) -> None:
        raise RuntimeError("Simulated mid-v1.5 migration crash")

    with pytest.raises((PersistenceError, RuntimeError)):
        SqliteCampaignRegistry(db_path).initialize(_migration_hook=_fail_hook)

    conn = sqlite3.connect(db_path)
    assert (
        conn.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0]
        == prior_version
    )
    conn.close()

    # Clean migration + idempotency
    clean = SqliteCampaignRegistry(db_path)
    clean.initialize()
    clean.initialize()
    with clean.read_connection() as rconn:
        assert (
            rconn.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0]
            == REGISTRY_SCHEMA_VERSION
        )
    if prior_version == "1.4.0":
        reg2 = CampaignRegistry(clean)
        svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=reg2)
        # Historical freezes receive NO fabricated authorization or allowance
        assert svc2.inspect_status("camp-v14-hist").lifecycle_state == FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION
        assert svc2.repository.get_active_authorization("camp-v14-hist") is None
        with pytest.raises(FinalAuthorizationError):
            svc2.reserve_final_evaluation("camp-v14-hist")


def test_crash_and_interruption_boundaries_1_to_9(tmp_path: Path, valid_agent_config) -> None:
    # Boundaries 1-3: No partial auth/reservation state prior to commit
    env1 = make_frozen_campaign_env(tmp_path / "b1", valid_agent_config, campaign_id="camp-p11-b1")
    svc1: FinalApprovalService = env1["final_service"]
    assert svc1.inspect_status("camp-p11-b1").lifecycle_state == FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION
    env1["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b1")
    auth1, _ = env1["operator"].issue_authorization(
        campaign_id="camp-p11-b1", handover=env1["handover"], synthetic_holdout_id="mock-holdout-b1"
    )
    assert svc1.inspect_status("camp-p11-b1").lifecycle_state == FinalApprovalLifecycleState.MOCK_AUTHORIZED
    assert svc1.assess_recovery("camp-p11-b1").safe_to_reserve_new_evaluation is True

    # Boundary 4: Crash after reservation commit before evaluator invocation -> no auto-refund or reeval
    env4 = make_frozen_campaign_env(tmp_path / "b4", valid_agent_config, campaign_id="camp-p11-b4")
    svc4: FinalApprovalService = env4["final_service"]
    env4["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b4")
    auth4, _ = env4["operator"].issue_authorization(
        campaign_id="camp-p11-b4", handover=env4["handover"], synthetic_holdout_id="mock-holdout-b4"
    )
    svc4.reserve_final_evaluation("camp-p11-b4", authorization_id=auth4.authorization_id)
    rec4 = svc4.assess_recovery("camp-p11-b4")
    assert rec4.requires_explicit_reconciliation is True
    assert rec4.safe_to_reserve_new_evaluation is False
    reconciled4 = svc4.reconcile("camp-p11-b4")
    assert reconciled4.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
    assert svc4.repository.get_allowance("mock-holdout-b4").allowance_status == AllowanceStatus.UNCERTAIN_LOCKED

    # Boundary 5 & 6: Crash after RUNNING commit or during evaluator execution
    env5 = make_frozen_campaign_env(tmp_path / "b5", valid_agent_config, campaign_id="camp-p11-b5")
    svc5: FinalApprovalService = env5["final_service"]
    env5["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b5")
    env5["operator"].issue_authorization(
        campaign_id="camp-p11-b5", handover=env5["handover"], synthetic_holdout_id="mock-holdout-b5"
    )
    ev5 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    with pytest.raises(_InjectedCrashError):
        svc5.execute_reserved_evaluation("camp-p11-b5", evaluator=ev5, _crash_after_running=True)
    assert ev5.invocation_count == 0
    with pytest.raises(ReconciliationRequiredError):
        svc5.execute_reserved_evaluation("camp-p11-b5", evaluator=ev5)
    assert svc5.assess_recovery("camp-p11-b5").requires_explicit_reconciliation is True
    with pytest.raises(FinalExecutionOwnershipError):
        svc5.reconcile("camp-p11-b5")
    env5["operator"].confirm_execution_inactivity(
        campaign_id="camp-p11-b5", reason="Verified worker crash B5", verified_worker_inactive=True
    )
    reconciled5 = svc5.reconcile("camp-p11-b5")
    assert reconciled5.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
    assert ev5.invocation_count == 0  # NO automatic reevaluation

    # Boundary 6: Crash inside evaluator invocation
    env6 = make_frozen_campaign_env(tmp_path / "b6", valid_agent_config, campaign_id="camp-p11-b6")
    svc6: FinalApprovalService = env6["final_service"]
    env6["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b6")
    env6["operator"].issue_authorization(
        campaign_id="camp-p11-b6", handover=env6["handover"], synthetic_holdout_id="mock-holdout-b6"
    )
    ev6 = MockFinalEvaluator(
        scenario=FinalEvaluatorScenario.PASS,
        on_invoke_hook=lambda _res: (_ for _ in ()).throw(RuntimeError("Simulated evaluator crash")),
    )
    with pytest.raises(RuntimeError, match="Simulated evaluator crash"):
        svc6.execute_reserved_evaluation("camp-p11-b6", evaluator=ev6)
    assert ev6.invocation_count == 1
    with pytest.raises(FinalExecutionOwnershipError):
        svc6.reconcile("camp-p11-b6")
    env6["operator"].confirm_execution_inactivity(
        campaign_id="camp-p11-b6", reason="Verified worker crash B6", verified_worker_inactive=True
    )
    assert svc6.reconcile("camp-p11-b6").lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
    assert ev6.invocation_count == 1

    # Boundary 7: Evaluator returns private result, crash BEFORE private result persistence
    env7 = make_frozen_campaign_env(tmp_path / "b7", valid_agent_config, campaign_id="camp-p11-b7")
    svc7: FinalApprovalService = env7["final_service"]
    env7["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b7")
    env7["operator"].issue_authorization(
        campaign_id="camp-p11-b7", handover=env7["handover"], synthetic_holdout_id="mock-holdout-b7"
    )
    class _CrashAfterEvalPort:
        def __init__(self) -> None:
            self.invocation_count = 0
            self._inner = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)

        def evaluate_reserved(self, *, request, reservation):
            self.invocation_count += 1
            _ = self._inner.evaluate_reserved(request=request, reservation=reservation)
            raise RuntimeError("Simulated crash after evaluator return before private DB write")

    ev7 = _CrashAfterEvalPort()
    with pytest.raises(RuntimeError, match="Simulated crash after evaluator return"):
        svc7.execute_reserved_evaluation("camp-p11-b7", evaluator=ev7)
    assert ev7.invocation_count == 1
    assert svc7.assess_recovery("camp-p11-b7").requires_explicit_reconciliation is True
    with pytest.raises(FinalExecutionOwnershipError):
        svc7.reconcile("camp-p11-b7")
    env7["operator"].confirm_execution_inactivity(
        campaign_id="camp-p11-b7", reason="Verified worker crash B7", verified_worker_inactive=True
    )
    assert svc7.reconcile("camp-p11-b7").lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
    assert ev7.invocation_count == 1

    # Boundary 8: Crash after private result commit before public projection -> recovers WITHOUT reevaluation
    env8 = make_frozen_campaign_env(tmp_path / "b8", valid_agent_config, campaign_id="camp-p11-b8")
    svc8: FinalApprovalService = env8["final_service"]
    env8["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b8")
    env8["operator"].issue_authorization(
        campaign_id="camp-p11-b8", handover=env8["handover"], synthetic_holdout_id="mock-holdout-b8"
    )
    ev8 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    with pytest.raises(_InjectedCrashError):
        svc8.execute_reserved_evaluation("camp-p11-b8", evaluator=ev8, _crash_after_private=True)
    assert ev8.invocation_count == 1
    rec8_before = svc8.assess_recovery("camp-p11-b8")
    assert rec8_before.requires_explicit_reconciliation is True
    rec8_done = svc8.reconcile("camp-p11-b8")
    assert rec8_done.recovered_projection_from_private is True
    assert rec8_done.recovered_terminal_decision_from_public is True
    assert rec8_done.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED
    assert ev8.invocation_count == 1

    # Boundary 9: Crash after public projection before terminal decision -> recovers decision cleanly
    env9 = make_frozen_campaign_env(tmp_path / "b9", valid_agent_config, campaign_id="camp-p11-b9")
    svc9: FinalApprovalService = env9["final_service"]
    env9["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-b9")
    env9["operator"].issue_authorization(
        campaign_id="camp-p11-b9", handover=env9["handover"], synthetic_holdout_id="mock-holdout-b9"
    )
    ev9 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    with pytest.raises(_InjectedCrashError):
        svc9.execute_reserved_evaluation("camp-p11-b9", evaluator=ev9, _crash_after_public=True)
    assert svc9.get_public_result("camp-p11-b9") is not None
    assert svc9.get_terminal_decision("camp-p11-b9") is None
    rec9 = svc9.reconcile("camp-p11-b9")
    assert rec9.recovered_projection_from_private is False
    assert rec9.recovered_terminal_decision_from_public is True
    assert rec9.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED
    assert ev9.invocation_count == 1


def test_subprocess_restart_recovers_persisted_final_approval_without_hardcoded_paths(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-sub")
    env["operator"].issue_authorization(campaign_id="camp-p11-sub", handover=env["handover"])
    ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    pub, _, dec, _ = env["final_service"].execute_reserved_evaluation("camp-p11-sub", evaluator=ev)
    assert pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED

    repo_root = Path(__file__).resolve().parents[2]
    cfg_path = repo_root / "configs" / "agent_config.yaml"
    code = (
        "from agent.config import load_agent_config; "
        "from agent.final_approval.service import FinalApprovalService; "
        "from agent.registry import CampaignRegistry; "
        "from agent.storage.sqlite_registry import SqliteCampaignRegistry; "
        f"cfg = load_agent_config({str(cfg_path)!r}); "
        f"reg = CampaignRegistry(SqliteCampaignRegistry({str(env['reg_db'])!r})); "
        "svc = FinalApprovalService(config=cfg, campaign_registry=reg); "
        "st = svc.inspect_status('camp-p11-sub'); "
        "assert st.lifecycle_state.value == 'MOCK_FINAL_APPROVED'; "
        "assert svc.get_approved_reference('camp-p11-sub') is not None"
    )
    res = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
