"""Phase 11 V3 tests for M2-P11V2-001: authoritative execution claim binding, lifecycle, publication & usability."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import FinalExecutionOwnershipError, FinalProjectionError, IntegrityIncidentError
from agent.final_approval.models import (
    AllowanceStatus,
    ApprovalUsabilityStatus,
    FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluationVerdict,
    FinalEvaluatorScenario,
    FinalExecutionClaimState,
    MockFinalExecutionClaim,
    MockPrivateFinalEvaluationRecord,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    compute_execution_claim_digest,
    compute_execution_claim_intent_digest,
    compute_private_result_digest,
)
from agent.final_approval.service import FinalApprovalService
from agent.final_approval.verification import verify_operational_approval_lineage
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def _clone_db(src: Path, dst: Path) -> None:
    dst.write_bytes(src.read_bytes())


def _create_completed_pass_env(tmp_path: Path, cfg, *, cid: str):
    env = make_frozen_campaign_env(tmp_path, cfg, campaign_id=cid)
    env["operator"].issue_authorization(
        campaign_id=cid,
        handover=env["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    pub, app, dec, executed = env["final_service"].execute_reserved_evaluation(cid, evaluator=ev)
    assert executed is True and app is not None and pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    return env, ev, pub, app, dec


def _assert_post_approval_tamper_fails_closed(
    db_path: Path,
    cfg,
    *,
    cid: str,
    orig_approval_id: str,
) -> None:
    reg = CampaignRegistry(SqliteCampaignRegistry(db_path))
    svc = FinalApprovalService(config=cfg, campaign_registry=reg)
    ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)

    # Operational approval retrieval must fail closed
    with pytest.raises(IntegrityIncidentError):
        svc.get_approved_reference(cid)

    # Status must report integrity invalidation and preserve historical outcome separately
    st = svc.inspect_status(cid)
    assert st.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED
    assert st.current_approval_usable is False
    assert st.approval_id is None
    assert st.terminal_outcome is None
    assert st.historical_terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    assert st.historical_approval_id == orig_approval_id
    assert st.approval_usability_status in (
        ApprovalUsabilityStatus.INVALIDATED_TAMPERED_LINEAGE,
        ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED,
    )

    # Export must exclude operational approved_reference
    exp = svc.export_permitted_terminal_evidence(cid)
    assert exp["current_approval_usable"] is False
    assert exp["approved_reference"] is None
    assert exp["historical_approval_id"] == orig_approval_id

    # Replay must fail closed without invoking evaluator or resetting allowance
    with pytest.raises(IntegrityIncidentError):
        svc.execute_reserved_evaluation(cid, evaluator=ev)
    assert ev.invocation_count == 0
    assert svc.repository.get_allowance(SYNTHETIC_HOLDOUT_ID_DEFAULT).allowance_status == AllowanceStatus.CONSUMED

    # Immutable historical row preserved in SQLite
    raw_hist = svc.repository.get_raw_historical_approved_reference(cid)
    assert raw_hist is not None and raw_hist.approval_id == orig_approval_id


def test_p11_v3_001_valid_completed_claim_remains_usable_and_survives_restart(
    tmp_path: Path, valid_agent_config
) -> None:
    """Tests #15 & #17: Valid completed claim remains usable initially and across service restarts."""

    env, ev, pub, app, dec = _create_completed_pass_env(tmp_path / "valid", valid_agent_config, cid="v3-claim-valid")
    reg_restarted = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc_restarted = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_restarted)

    assert svc_restarted.get_approved_reference("v3-claim-valid").approval_id == app.approval_id
    st = svc_restarted.inspect_status("v3-claim-valid")
    assert st.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_APPROVED
    assert st.current_approval_usable is True
    assert st.approval_usability_status == ApprovalUsabilityStatus.USABLE_MOCK_APPROVED

    pub2, app2, dec2, ex2 = svc_restarted.execute_reserved_evaluation("v3-claim-valid", evaluator=ev)
    assert ex2 is False and app2 is not None and app2.approval_id == app.approval_id
    assert ev.invocation_count == 1


@pytest.mark.parametrize(
    "case_name",
    [
        "1_deleted_claim",
        "2_corrupted_claim_digest",
        "3_corrupted_claim_intent_digest",
        "4_invalid_claim_state_active",
        "4b_invalid_claim_state_fenced",
        "5_contradictory_fencing_token",
        "6_incorrect_owner_token",
        "7_claim_bound_to_another_op",
        "8_claim_bound_to_another_campaign",
        "9_operation_wrong_authorization",
        "10_missing_authoritative_operation",
        "11_fabricated_claim_wrong_binding_recomputed_digest",
    ],
)
def test_p11_v3_001_post_approval_claim_and_operation_tampering_all_fail_closed(
    tmp_path: Path, valid_agent_config, case_name: str
) -> None:
    """Tests #1-#11 & #14 & #17: Every claim/operation tampering or deletion fails closed after approval & restart."""

    base_env, _, _, base_app, _ = _create_completed_pass_env(tmp_path / "base", valid_agent_config, cid="v3-tamper")
    db = tmp_path / f"{case_name}.sqlite3"
    _clone_db(base_env["reg_db"], db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    claim_row = conn.execute("SELECT * FROM synthetic_final_execution_claims WHERE campaign_id = 'v3-tamper';").fetchone()
    claim_obj = json.loads(claim_row["record_json"])

    if case_name == "1_deleted_claim":
        conn.execute("DELETE FROM synthetic_final_execution_claims WHERE campaign_id = 'v3-tamper';")
    elif case_name == "2_corrupted_claim_digest":
        bad_sha = sha256_hex("bad-claim-digest")
        claim_obj["claim_digest"] = bad_sha
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (bad_sha, json.dumps(claim_obj)),
        )
    elif case_name == "3_corrupted_claim_intent_digest":
        bad_intent = sha256_hex("bad-intent-digest")
        claim_obj["claim_intent_digest"] = bad_intent
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_intent_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (bad_intent, json.dumps(claim_obj)),
        )
    elif case_name == "4_invalid_claim_state_active":
        claim_obj["claim_state"] = "ACTIVE"
        claim_obj["claim_digest"] = compute_execution_claim_digest(claim_obj)
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_state = 'ACTIVE', claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (claim_obj["claim_digest"], json.dumps(claim_obj)),
        )
    elif case_name == "4b_invalid_claim_state_fenced":
        claim_obj["claim_state"] = "FENCED_OUT"
        claim_obj["operator_inactivity_confirmed"] = True
        claim_obj["claim_digest"] = compute_execution_claim_digest(claim_obj)
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_state = 'FENCED_OUT', operator_inactivity_confirmed = 1, claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (claim_obj["claim_digest"], json.dumps(claim_obj)),
        )
    elif case_name == "5_contradictory_fencing_token":
        conn.execute(
            "UPDATE synthetic_final_operations SET fencing_token = 9 WHERE campaign_id = 'v3-tamper';"
        )
    elif case_name == "6_incorrect_owner_token":
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET owner_token = 'fexec-tampered-col' WHERE campaign_id = 'v3-tamper';"
        )
    elif case_name == "7_claim_bound_to_another_op":
        claim_obj["evaluation_op_id"] = "fop-other-operation-999"
        claim_obj["claim_intent_digest"] = compute_execution_claim_intent_digest(claim_obj)
        claim_obj["claim_digest"] = compute_execution_claim_digest(claim_obj)
        conn.execute("PRAGMA ignore_check_constraints = ON;")
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_intent_digest = ?, claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (claim_obj["claim_intent_digest"], claim_obj["claim_digest"], json.dumps(claim_obj)),
        )
    elif case_name == "8_claim_bound_to_another_campaign":
        claim_obj["campaign_id"] = "other-campaign-999"
        claim_obj["claim_intent_digest"] = compute_execution_claim_intent_digest(claim_obj)
        claim_obj["claim_digest"] = compute_execution_claim_digest(claim_obj)
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET claim_intent_digest = ?, claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (claim_obj["claim_intent_digest"], claim_obj["claim_digest"], json.dumps(claim_obj)),
        )
    elif case_name == "9_operation_wrong_authorization":
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute(
            "UPDATE synthetic_final_operations SET authorization_id = 'fauth-other-999' WHERE campaign_id = 'v3-tamper';"
        )
    elif case_name == "10_missing_authoritative_operation":
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("DELETE FROM synthetic_final_operations WHERE campaign_id = 'v3-tamper';")
    elif case_name == "11_fabricated_claim_wrong_binding_recomputed_digest":
        # Replace original claim with a syntactically valid freshly digested claim carrying different owner_token & fenced flag
        claim_obj["owner_token"] = "fexec-fabricated-999"
        claim_obj["operator_inactivity_confirmed"] = True
        claim_obj["claim_intent_digest"] = compute_execution_claim_intent_digest(claim_obj)
        claim_obj["claim_digest"] = compute_execution_claim_digest(claim_obj)
        conn.execute(
            "UPDATE synthetic_final_execution_claims SET owner_token = ?, operator_inactivity_confirmed = 1, claim_intent_digest = ?, claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-tamper';",
            (claim_obj["owner_token"], claim_obj["claim_intent_digest"], claim_obj["claim_digest"], json.dumps(claim_obj)),
        )
    conn.commit()
    conn.close()

    _assert_post_approval_tamper_fails_closed(
        db,
        valid_agent_config,
        cid="v3-tamper",
        orig_approval_id=base_app.approval_id,
    )


def test_p11_v3_001_claim_corruption_before_public_and_terminal_publication(
    tmp_path: Path, valid_agent_config
) -> None:
    """Tests #12 & #13: Claim corruption before persist_public_projection_atomically or
    persist_terminal_decision_atomically fails closed inside tx without creating approval."""

    # #12: Crash after private result -> corrupt claim before public projection
    env1 = make_frozen_campaign_env(tmp_path / "bpub", valid_agent_config, campaign_id="v3-bpub")
    env1["operator"].issue_authorization(
        campaign_id="v3-bpub", handover=env1["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT
    )
    ev1 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    with pytest.raises(RuntimeError, match="Simulated crash immediately after private"):
        env1["final_service"].execute_reserved_evaluation("v3-bpub", evaluator=ev1, _crash_after_private=True)

    c1 = sqlite3.connect(env1["reg_db"])
    c1.execute("DELETE FROM synthetic_final_execution_claims WHERE campaign_id = 'v3-bpub';")
    c1.commit()
    c1.close()
    with pytest.raises(FinalExecutionOwnershipError):
        env1["final_service"].repository.persist_public_projection_atomically(campaign_id="v3-bpub")
    assert env1["final_service"].get_public_result("v3-bpub") is None
    assert env1["final_service"].get_approved_reference("v3-bpub") is None

    # #13: Crash after public result -> corrupt claim before terminal decision / approved reference
    env2 = make_frozen_campaign_env(tmp_path / "bdec", valid_agent_config, campaign_id="v3-bdec")
    env2["operator"].issue_authorization(
        campaign_id="v3-bdec", handover=env2["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT
    )
    ev2 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    with pytest.raises(RuntimeError, match="Simulated crash immediately after public"):
        env2["final_service"].execute_reserved_evaluation("v3-bdec", evaluator=ev2, _crash_after_public=True)

    c2 = sqlite3.connect(env2["reg_db"])
    row2 = c2.execute("SELECT record_json FROM synthetic_final_execution_claims WHERE campaign_id = 'v3-bdec';").fetchone()
    obj2 = json.loads(row2[0])
    obj2["claim_digest"] = sha256_hex("corrupt-before-decision")
    c2.execute(
        "UPDATE synthetic_final_execution_claims SET claim_digest = ?, record_json = ? WHERE campaign_id = 'v3-bdec';",
        (obj2["claim_digest"], json.dumps(obj2)),
    )
    c2.commit()
    c2.close()
    with pytest.raises(FinalExecutionOwnershipError):
        env2["final_service"].repository.persist_terminal_decision_atomically(campaign_id="v3-bdec")
    assert env2["final_service"].get_terminal_decision("v3-bdec") is None
    assert env2["final_service"].get_approved_reference("v3-bdec") is None


def test_p11_v3_001_concurrent_claim_invalidation_blocks_fenced_stale_worker_publish(
    tmp_path: Path, valid_agent_config
) -> None:
    """Tests #11 (unpersisted claim), #16 & #18: Concurrent claim invalidation during evaluation blocks stale publish."""

    env = make_frozen_campaign_env(tmp_path / "conc", valid_agent_config, campaign_id="v3-conc-claim")
    env["operator"].issue_authorization(
        campaign_id="v3-conc-claim", handover=env["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT
    )
    svc_a = env["final_service"]
    reg_b = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    op_b = type(env["operator"])(config=valid_agent_config, campaign_registry=reg_b)

    entered = threading.Event()
    release = threading.Event()

    class _BarrierEv:
        def __init__(self) -> None:
            self.inner = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)

        def evaluate_reserved(self, *, request, reservation):
            entered.set()
            assert release.wait(timeout=15)
            return self.inner.evaluate_reserved(request=request, reservation=reservation)

    err_box: list[Exception] = []

    def _worker() -> None:
        try:
            svc_a.execute_reserved_evaluation("v3-conc-claim", evaluator=_BarrierEv())
        except Exception as exc:
            err_box.append(exc)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    assert entered.wait(timeout=10)
    op_b.confirm_execution_inactivity(
        campaign_id="v3-conc-claim",
        reason="Concurrent fencing test #18",
        verified_worker_inactive=True,
    )
    release.set()
    t.join(timeout=15)

    assert len(err_box) == 1 and isinstance(err_box[0], FinalExecutionOwnershipError)
    assert svc_a.get_approved_reference("v3-conc-claim") is None
    assert svc_a.repository.get_private_result("v3-conc-claim") is None


def test_p11_v3_001_verify_operational_approval_lineage_rejects_omitted_claim(
    tmp_path: Path, valid_agent_config
) -> None:
    """Direct call to verify_operational_approval_lineage cannot bypass claim verification by omitting claim."""

    env, _, pub, app, dec = _create_completed_pass_env(tmp_path / "direct", valid_agent_config, cid="v3-direct")
    reg = env["registry"]
    svc = env["final_service"]
    op = svc.repository.get_operation("v3-direct")
    priv = svc.repository.get_private_result("v3-direct")
    auth = svc.repository.get_active_authorization("v3-direct")
    sel = env["selection"]
    freeze = env["freeze"]
    with reg.backend.read_connection() as conn:
        from agent.selection.models import ExpectedEvaluationPlan

        plan = ExpectedEvaluationPlan.model_validate_json(
            conn.execute("SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = 'v3-direct';").fetchone()[0]
        )

    with pytest.raises(FinalExecutionOwnershipError, match="requires authoritative operation and execution claim"):
        verify_operational_approval_lineage(
            freeze=freeze,
            plan=plan,
            selection=sel,
            authorization=auth,
            private_result=priv,
            public_result=pub,
            decision=dec,
            approved_reference=app,
            operation=op,
            execution_claim=None,
        )
