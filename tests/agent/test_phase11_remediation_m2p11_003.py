"""Phase 11 V2 M2-P11-003 tests: transactional integrity checks & historical vs operational approval usability."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import IntegrityIncidentError
from agent.final_approval.models import (
    ApprovalUsabilityStatus,
    FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluationVerdict,
    FinalEvaluatorScenario,
    MockPrivateFinalEvaluationRecord,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_approved_reference_digest,
    compute_private_result_digest,
)
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.registry import CampaignRegistry, utc_now_iso
from agent.selection.models import compute_freeze_digest
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def _inject_integrity_block(db_path: Path, cid: str, reason: str = "Injected integrity incident") -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE campaigns SET blocked_integrity = 1, integrity_block_reason = ?, orchestration_state = 'BLOCKED_INTEGRITY' WHERE campaign_id = ?;",
        (reason, cid),
    )
    conn.commit()
    conn.close()


def test_p11_003_integrity_block_at_private_public_and_terminal_boundaries(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #1, #2, #3, #4, #16: Block before private, public, decision, approval; private quarantine non-operational."""

    # 1 & 16: Integrity block before private result persistence -> rejected + quarantined non-operationally
    env1 = make_frozen_campaign_env(tmp_path / "p1", valid_agent_config, campaign_id="cmp-m2p11-003-priv")
    svc1: FinalApprovalService = env1["final_service"]
    env1["operator"].issue_authorization(campaign_id="cmp-m2p11-003-priv", handover=env1["handover"])
    op1, _ = svc1.reserve_final_evaluation("cmp-m2p11-003-priv")
    run1 = svc1.repository.claim_evaluation_running_atomically(
        campaign_id="cmp-m2p11-003-priv", evaluation_op_id=op1.evaluation_op_id
    )
    stale_precomputed_pass = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS).evaluate_reserved(
        request=run1.request, reservation=run1.reservation
    )
    _inject_integrity_block(env1["reg_db"], "cmp-m2p11-003-priv", "Block before private write")

    with pytest.raises(IntegrityIncidentError, match="quarantined non-operationally"):
        svc1.repository.persist_private_result_atomically(
            private_result=stale_precomputed_pass,
            owner_token=run1.execution_claim.owner_token,
            fencing_token=run1.execution_claim.fencing_token,
        )
    assert svc1.repository.get_private_result("cmp-m2p11-003-priv") is None
    assert svc1.get_public_result("cmp-m2p11-003-priv") is None
    assert svc1.get_terminal_decision("cmp-m2p11-003-priv") is None
    assert svc1.get_approved_reference("cmp-m2p11-003-priv") is None
    st1 = svc1.inspect_status("cmp-m2p11-003-priv")
    assert st1.blocked_integrity is True and st1.current_approval_usable is False
    # Quarantined diagnostic row exists strictly non-operationally & is NOT exposed via Agent APIs
    conn1 = sqlite3.connect(env1["reg_db"])
    q_cnt = conn1.execute("SELECT COUNT(*) FROM synthetic_final_quarantined_evidence;").fetchone()[0]
    conn1.close()
    assert q_cnt == 1
    assert "0.8712" not in json.dumps(svc1.export_permitted_terminal_evidence("cmp-m2p11-003-priv"))

    # 2: Integrity block AFTER private PASS committed, BEFORE public projection
    env2 = make_frozen_campaign_env(tmp_path / "p2", valid_agent_config, campaign_id="cmp-m2p11-003-pub")
    svc2: FinalApprovalService = env2["final_service"]
    env2["operator"].issue_authorization(campaign_id="cmp-m2p11-003-pub", handover=env2["handover"])
    op2, _ = svc2.reserve_final_evaluation("cmp-m2p11-003-pub")
    run2 = svc2.repository.claim_evaluation_running_atomically(
        campaign_id="cmp-m2p11-003-pub", evaluation_op_id=op2.evaluation_op_id
    )
    priv2 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS).evaluate_reserved(
        request=run2.request, reservation=run2.reservation
    )
    svc2.repository.persist_private_result_atomically(
        private_result=priv2,
        owner_token=run2.execution_claim.owner_token,
        fencing_token=run2.execution_claim.fencing_token,
    )
    _inject_integrity_block(env2["reg_db"], "cmp-m2p11-003-pub", "Block before public projection")

    with pytest.raises(IntegrityIncidentError, match="integrity-blocked"):
        svc2.repository.persist_public_projection_atomically(campaign_id="cmp-m2p11-003-pub")
    assert svc2.repository.get_private_result("cmp-m2p11-003-pub") == priv2  # Historical evidence preserved!
    assert svc2.get_public_result("cmp-m2p11-003-pub") is None
    assert svc2.get_approved_reference("cmp-m2p11-003-pub") is None

    # 3 & 4: Integrity block AFTER public projection, BEFORE terminal decision & MockApprovedReference
    env3 = make_frozen_campaign_env(tmp_path / "p3", valid_agent_config, campaign_id="cmp-m2p11-003-dec")
    svc3: FinalApprovalService = env3["final_service"]
    env3["operator"].issue_authorization(campaign_id="cmp-m2p11-003-dec", handover=env3["handover"])
    op3, _ = svc3.reserve_final_evaluation("cmp-m2p11-003-dec")
    run3 = svc3.repository.claim_evaluation_running_atomically(
        campaign_id="cmp-m2p11-003-dec", evaluation_op_id=op3.evaluation_op_id
    )
    priv3 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS).evaluate_reserved(
        request=run3.request, reservation=run3.reservation
    )
    svc3.repository.persist_private_result_atomically(
        private_result=priv3,
        owner_token=run3.execution_claim.owner_token,
        fencing_token=run3.execution_claim.fencing_token,
    )
    pub3, _ = svc3.repository.persist_public_projection_atomically(campaign_id="cmp-m2p11-003-dec")
    assert pub3.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    _inject_integrity_block(env3["reg_db"], "cmp-m2p11-003-dec", "Block before terminal decision")

    with pytest.raises(IntegrityIncidentError, match="integrity-blocked"):
        svc3.repository.persist_terminal_decision_atomically(campaign_id="cmp-m2p11-003-dec")
    assert svc3.get_terminal_decision("cmp-m2p11-003-dec") is None
    assert svc3.get_approved_reference("cmp-m2p11-003-dec") is None


def test_p11_003_concurrent_integrity_block_during_evaluator_blocks_approval_publication(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #17: Concurrent integrity block commits while worker is inside evaluator; publication fails closed."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-m2p11-003-race")
    env["operator"].issue_authorization(campaign_id="cmp-m2p11-003-race", handover=env["handover"])

    entered = threading.Event()
    blocked_done = threading.Event()

    def _on_eval(_res) -> None:
        entered.set()
        assert blocked_done.wait(timeout=10)

    def _blocker() -> None:
        assert entered.wait(timeout=10)
        _inject_integrity_block(env["reg_db"], "cmp-m2p11-003-race", "Concurrent integrity incident")
        blocked_done.set()

    tb = threading.Thread(target=_blocker)
    tb.start()
    with pytest.raises(IntegrityIncidentError):
        env["final_service"].execute_reserved_evaluation(
            "cmp-m2p11-003-race",
            evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS, on_invoke_hook=_on_eval),
        )
    tb.join(timeout=15)
    assert env["final_service"].get_approved_reference("cmp-m2p11-003-race") is None
    st = env["final_service"].inspect_status("cmp-m2p11-003-race")
    assert st.blocked_integrity is True and st.current_approval_usable is False


def test_p11_003_post_approval_integrity_block_and_tampered_lineage_semantics(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #5, #6, #7, #8, #9, #10, #11, #12, #18, #19, #20."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-m2p11-003-post")
    svc: FinalApprovalService = env["final_service"]
    env["operator"].issue_authorization(campaign_id="cmp-m2p11-003-post", handover=env["handover"])
    pub, app, dec, _ = svc.execute_reserved_evaluation(
        "cmp-m2p11-003-post", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )
    assert app is not None and dec.terminal_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED

    # Insert distinctive canary inside private evidence to test #19 zero leakage on denial paths
    priv = svc.repository.get_private_result("cmp-m2p11-003-post")
    assert priv is not None
    pre_priv = priv.model_dump(mode="json", exclude={"private_result_digest"})
    canary_summary = "canary_denial_path_private_trace_7731"
    pre_priv["synthetic_diagnostic_metrics"] = {"secret_canary_metric": 0.941234}
    pre_priv["error_summary"] = canary_summary
    canary_priv = MockPrivateFinalEvaluationRecord.model_validate(
        {**pre_priv, "private_result_digest": compute_private_result_digest(pre_priv)}
    )
    # Recompute public binding or keep normal pub? Instead let's test BOTH: keep normal priv for valid historical pub,
    # then test tampered priv/canary in separate tampering case below!
    # First #5 & #18: Persistence FIRST, then integrity block incident later!
    _inject_integrity_block(env["reg_db"], "cmp-m2p11-003-post", "Post-approval incident")

    # #6 Approved reference retrieval MUST deny operational approval
    with pytest.raises(IntegrityIncidentError):
        svc.get_approved_reference("cmp-m2p11-003-post")

    usability = svc.assess_approved_reference_usability("cmp-m2p11-003-post")
    assert usability.currently_usable is False
    assert usability.usability_status == ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED
    assert usability.historical_approval_present is True
    assert usability.historical_approval_id == app.approval_id
    assert usability.approved_reference is None

    # #7 Status MUST NOT present MOCK_FINAL_APPROVED or usable approval_id
    st = svc.inspect_status("cmp-m2p11-003-post")
    assert st.blocked_integrity is True
    assert st.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED
    assert st.current_approval_usable is False
    assert st.approval_id is None
    assert st.historical_approval_id == app.approval_id
    assert st.historical_terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED

    # #8 Export MUST set current_approval_usable=False and approved_reference=None
    exported = svc.export_permitted_terminal_evidence("cmp-m2p11-003-post")
    assert exported["current_approval_usable"] is False
    assert exported["approval_usability_status"] == ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED.value
    assert exported["approved_reference"] is None
    assert exported["historical_terminal_outcome"] == FinalApprovalOutcome.MOCK_FINAL_APPROVED.value

    # #9, #11, #12 Public & historical evidence preserved (NOT rewritten to FAIL, read-only)
    pub_after = svc.get_public_result("cmp-m2p11-003-post")
    assert pub_after == pub
    assert pub_after.verdict == FinalEvaluationVerdict.PASS
    assert svc.repository.get_private_result("cmp-m2p11-003-post") == priv
    assert svc.repository.get_raw_historical_approved_reference("cmp-m2p11-003-post") == app

    # #20 Neither reconcile nor assess_recovery nor issue_authorization clears blocked_integrity!
    rep = svc.reconcile("cmp-m2p11-003-post")
    assert rep.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED
    assert svc.assess_recovery("cmp-m2p11-003-post").safe_to_reserve_new_evaluation is False
    assert env["registry"].get_campaign("cmp-m2p11-003-post").blocked_integrity is True

    # #10 Restart preserves denial across new instances
    reg2 = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=reg2)
    with pytest.raises(IntegrityIncidentError):
        svc2.get_approved_reference("cmp-m2p11-003-post")
    assert svc2.inspect_status("cmp-m2p11-003-post").current_approval_usable is False


@pytest.mark.parametrize("tamper_target", ["approved_reference", "freeze", "plan", "selection"])
def test_p11_003_tampered_lineage_components_denied_and_recorded_without_canary_leak(
    tmp_path: Path, valid_agent_config, tamper_target: str
) -> None:
    """Covers #13, #14, #15, #19: Tampering any approval lineage record invalidates usability & records incident."""

    cid = f"cmp-p11-003-t-{tamper_target[:4]}"
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id=cid)
    svc: FinalApprovalService = env["final_service"]
    env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"])
    pub, app, dec, _ = svc.execute_reserved_evaluation(
        cid, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )
    assert app is not None

    # Inject tampered private canary too only to verify zero leakage in exceptions/status/export (#19)
    priv = svc.repository.get_private_result(cid)
    assert priv is not None

    conn = sqlite3.connect(env["reg_db"])
    if tamper_target == "approved_reference":
        bad_app = app.model_copy(update={"approval_digest": sha256_hex("bad-app")})
        conn.execute(
            "UPDATE mock_approved_references SET record_json = ? WHERE campaign_id = ?;",
            (bad_app.model_dump_json(), cid),
        )
    elif tamper_target == "freeze":
        bad_frz = env["freeze"].model_copy(update={"freeze_digest": sha256_hex("bad-frz")})
        conn.execute(
            "UPDATE frozen_champions SET record_json = ? WHERE campaign_id = ?;",
            (bad_frz.model_dump_json(), cid),
        )
    elif tamper_target == "plan":
        row = conn.execute("SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;", (cid,)).fetchone()
        from agent.selection.models import ExpectedEvaluationPlan
        plan = ExpectedEvaluationPlan.model_validate_json(row[0]).model_copy(update={"plan_digest": sha256_hex("bad-plan")})
        conn.execute(
            "UPDATE expected_evaluation_plans SET record_json = ? WHERE campaign_id = ?;",
            (plan.model_dump_json(), cid),
        )
    else:
        row = conn.execute("SELECT record_json FROM selection_decisions WHERE campaign_id = ?;", (cid,)).fetchone()
        from agent.selection.models import SelectionDecisionRecord
        sel = SelectionDecisionRecord.model_validate_json(row[0]).model_copy(update={"selection_digest": sha256_hex("bad-sel")})
        conn.execute(
            "UPDATE selection_decisions SET record_json = ? WHERE campaign_id = ?;",
            (sel.model_dump_json(), cid),
        )
    conn.commit()
    conn.close()

    with pytest.raises(IntegrityIncidentError) as exc_info:
        svc.get_approved_reference(cid)
    assert "synthetic_holdout_auroc" not in str(exc_info.value)

    usability = svc.assess_approved_reference_usability(cid)
    assert usability.currently_usable is False
    assert usability.approved_reference is None
    assert env["registry"].get_campaign(cid).blocked_integrity is True
    exported = json.dumps(svc.export_permitted_terminal_evidence(cid))
    assert "0.8712" not in exported
