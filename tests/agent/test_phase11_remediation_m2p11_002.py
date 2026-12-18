"""Phase 11 V2 M2-P11-002 tests: durable execution ownership, lease/inactivity checks & fencing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import (
    ClockAnomalyError,
    FinalEvaluationError,
    FinalExecutionOwnershipError,
    FinalReservationError,
    PersistenceError,
    ReconciliationRequiredError,
)
from agent.final_approval.models import (
    AllowanceStatus,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluatorScenario,
    FinalExecutionClaimState,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
)
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env


def test_p11_002_active_worker_blocks_concurrent_recovery_and_completes_normally(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #1, #2, #3: Worker B recovery denied while Worker A active; Worker A finishes PASS."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-m2p11-002-act")
    reg_db = env["reg_db"]
    env["operator"].issue_authorization(campaign_id="cmp-m2p11-002-act", handover=env["handover"])

    a_entered = threading.Event()
    b_done = threading.Event()
    a_out: list[object] = []
    b_out: list[object] = []

    def _hook(_res) -> None:
        a_entered.set()
        assert b_done.wait(timeout=10)

    ev_a = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS, on_invoke_hook=_hook)

    def _worker_a() -> None:
        r = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        try:
            a_out.append(("ok", s.execute_reserved_evaluation("cmp-m2p11-002-act", evaluator=ev_a)))
        except Exception as exc:
            a_out.append(("err", type(exc).__name__, str(exc)))

    def _worker_b() -> None:
        assert a_entered.wait(timeout=10)
        r = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        op_b = MockIndependentOperator(config=valid_agent_config, campaign_registry=r)
        try:
            # 1. Reconcile without operator inactivity confirmation DENIED
            try:
                s.reconcile("cmp-m2p11-002-act")
                b_out.append(("unexpected_reconcile_ok",))
            except FinalExecutionOwnershipError as exc:
                b_out.append(("reconcile_denied", str(exc)))
            # 2. Unverified operator inactivity while lease active & unverified DENIED
            try:
                op_b.confirm_execution_inactivity(
                    campaign_id="cmp-m2p11-002-act",
                    reason="Premature check without verification",
                    verified_worker_inactive=False,
                )
                b_out.append(("unexpected_confirm_ok",))
            except FinalExecutionOwnershipError as exc:
                b_out.append(("confirm_denied", str(exc)))
        finally:
            b_done.set()

    ta = threading.Thread(target=_worker_a)
    tb = threading.Thread(target=_worker_b)
    ta.start()
    tb.start()
    ta.join(timeout=15)
    tb.join(timeout=15)

    assert [x[0] for x in b_out] == ["reconcile_denied", "confirm_denied"]
    assert a_out[0][0] == "ok"
    pub, app, dec, executed = a_out[0][1]
    assert executed is True
    assert pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    assert app is not None and dec.terminal_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED
    assert ev_a.invocation_count == 1
    assert env["final_service"].get_approved_reference("cmp-m2p11-002-act") == app


def test_p11_002_fencing_stale_worker_unknown_and_no_reevaluation(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #4, #5, #6, #7, #8, #9, #13, #14: Confirmed inactive worker fenced; late PASS/tokens/fabricated rejected."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-m2p11-002-fnc")
    svc: FinalApprovalService = env["final_service"]
    op: MockIndependentOperator = env["operator"]
    op.issue_authorization(campaign_id="cmp-m2p11-002-fnc", handover=env["handover"])

    # #9 Unclaimed RESERVED publication rejected
    op_rec, _ = svc.reserve_final_evaluation("cmp-m2p11-002-fnc")
    pre_priv = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS).evaluate_reserved(
        request=op_rec.request, reservation=op_rec.reservation
    )
    with pytest.raises(FinalExecutionOwnershipError, match="requires valid persisted execution claim"):
        svc.repository.persist_private_result_atomically(
            private_result=pre_priv, owner_token="fexec-unclaimed001", fencing_token=1
        )

    # Claim RUNNING cleanly
    running = svc.repository.claim_evaluation_running_atomically(
        campaign_id="cmp-m2p11-002-fnc",
        evaluation_op_id=op_rec.evaluation_op_id,
    )
    assert running.execution_claim is not None
    orig_owner = running.execution_claim.owner_token
    orig_fencing = running.execution_claim.fencing_token

    # #6 Stale/wrong owner_token rejected while RUNNING
    with pytest.raises(FinalExecutionOwnershipError, match="stale or unauthorized"):
        svc.repository.persist_private_result_atomically(
            private_result=pre_priv, owner_token="fexec-wrongowner999", fencing_token=orig_fencing
        )
    # #7 Wrong fencing_token rejected
    with pytest.raises(FinalExecutionOwnershipError, match="stale or unauthorized"):
        svc.repository.persist_private_result_atomically(
            private_result=pre_priv, owner_token=orig_owner, fencing_token=orig_fencing + 9
        )
    # #8 Missing/fabricated claim token rejected
    with pytest.raises(FinalExecutionOwnershipError, match="stale or unauthorized"):
        svc.repository.persist_private_result_atomically(
            private_result=pre_priv, owner_token=None, fencing_token=None
        )

    # #4 Operator confirms verified worker inactivity -> fences Worker A & reconciles -> UNKNOWN
    fenced_claim = op.confirm_execution_inactivity(
        campaign_id="cmp-m2p11-002-fnc",
        evaluation_op_id=op_rec.evaluation_op_id,
        reason="Confirmed hung worker process terminated",
        verified_worker_inactive=True,
    )
    assert fenced_claim.claim_state == FinalExecutionClaimState.FENCED_OUT
    assert fenced_claim.fencing_token == orig_fencing + 1

    rep = svc.reconcile("cmp-m2p11-002-fnc")
    assert rep.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN
    allow = svc.repository.get_allowance(SYNTHETIC_HOLDOUT_ID_DEFAULT)
    assert allow is not None and allow.allowance_status == AllowanceStatus.UNCERTAIN_LOCKED
    assert svc.get_approved_reference("cmp-m2p11-002-fnc") is None

    # #5 Late PASS from stale Worker A (with old owner/fencing) rejected cleanly; UNKNOWN preserved!
    with pytest.raises(FinalExecutionOwnershipError):
        svc.repository.persist_private_result_atomically(
            private_result=pre_priv, owner_token=orig_owner, fencing_token=orig_fencing
        )
    assert svc.get_public_result("cmp-m2p11-002-fnc").terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_UNKNOWN
    assert svc.get_approved_reference("cmp-m2p11-002-fnc") is None

    # #14 Replay after terminal reconciliation does NOT invoke evaluator
    ev_replay = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    pub_re, app_re, dec_re, exec_re = svc.execute_reserved_evaluation(
        "cmp-m2p11-002-fnc", evaluator=ev_replay
    )
    assert exec_re is False and app_re is None and ev_replay.invocation_count == 0
    assert pub_re.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_UNKNOWN
    assert dec_re.terminal_state == FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN


def test_p11_002_concurrent_claims_lease_expiry_clock_anomaly_and_historical_missing_claim(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #10, #11, #12, #15, #16, #17."""

    # Part A: Concurrent execution claims permit at most one claim/invocation (#10)
    env = make_frozen_campaign_env(tmp_path / "a", valid_agent_config, campaign_id="cmp-m2p11-002-cc")
    env["operator"].issue_authorization(campaign_id="cmp-m2p11-002-cc", handover=env["handover"])
    op_rec, _ = env["final_service"].reserve_final_evaluation("cmp-m2p11-002-cc")

    barrier = threading.Barrier(2)
    claim_results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def _claim() -> None:
        r = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        barrier.wait(timeout=10)
        try:
            rop = s.repository.claim_evaluation_running_atomically(
                campaign_id="cmp-m2p11-002-cc",
                evaluation_op_id=op_rec.evaluation_op_id,
                lease_ttl_seconds=10,
            )
            with lock:
                claim_results.append(("ok", rop.execution_claim))
        except Exception as exc:
            with lock:
                claim_results.append(("err", type(exc).__name__))

    t1 = threading.Thread(target=_claim)
    t2 = threading.Thread(target=_claim)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert sorted(r[0] for r in claim_results) == ["err", "ok"]

    # Part B: Expired lease ALONE does NOT allow reconcile or grant reevaluation (#11) & restart preserves (#12)
    reg2 = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=reg2)
    future = datetime.now(timezone.utc) + timedelta(minutes=10)
    with pytest.raises(FinalExecutionOwnershipError, match="lease expiry alone"):
        svc2.reconcile("cmp-m2p11-002-cc", now_utc=future)
    with pytest.raises(ReconciliationRequiredError):
        svc2.execute_reserved_evaluation("cmp-m2p11-002-cc", evaluator=MockFinalEvaluator())

    # #16 Clock anomaly (backwards timestamp > 5s) fails closed & records integrity block!
    backwards = datetime.now(timezone.utc) - timedelta(hours=1)
    with pytest.raises(ClockAnomalyError):
        svc2.reconcile("cmp-m2p11-002-cc", now_utc=backwards)
    assert reg2.get_campaign("cmp-m2p11-002-cc").blocked_integrity is True

    # Part C: #15 Rollback preserves claim state & #17 Missing historical claim evidence fails closed
    env_hist = make_frozen_campaign_env(tmp_path / "b", valid_agent_config, campaign_id="cmp-m2p11-002-hist")
    env_hist["operator"].issue_authorization(campaign_id="cmp-m2p11-002-hist", handover=env_hist["handover"])
    op_h, _ = env_hist["final_service"].reserve_final_evaluation("cmp-m2p11-002-hist")
    env_hist["final_service"].repository.claim_evaluation_running_atomically(
        campaign_id="cmp-m2p11-002-hist", evaluation_op_id=op_h.evaluation_op_id
    )
    # Force rollback-safety test: delete claim to simulate legacy 1.5.0 RUNNING without ownership
    conn = sqlite3.connect(env_hist["reg_db"])
    conn.execute("DELETE FROM synthetic_final_execution_claims;")
    conn.execute("UPDATE synthetic_final_operations SET active_owner_token = NULL, fencing_token = 0, claim_state = NULL;")
    conn.commit()
    conn.close()

    with pytest.raises(FinalExecutionOwnershipError, match="without durable execution claim"):
        env_hist["final_service"].reconcile("cmp-m2p11-002-hist")
    with pytest.raises(FinalExecutionOwnershipError, match="without durable execution claim"):
        env_hist["operator"].confirm_execution_inactivity(
            campaign_id="cmp-m2p11-002-hist",
            reason="Confirm historical missing claim",
            verified_worker_inactive=True,
        )
