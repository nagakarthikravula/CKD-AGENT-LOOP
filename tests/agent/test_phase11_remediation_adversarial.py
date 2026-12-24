"""Phase 11 V2 corrected independent adversarial tests mapped 1-to-1 to V1 concerns (P11-C01..P11-C06).

Preserves explicit traceability to `M2_Phase11_Independent_Verification_V1` without altering historical V1 evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading

import pytest

from agent.errors import (
    FinalAuthorizationError,
    FinalEvaluationError,
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
    IntegrityIncidentError,
    PersistenceError,
)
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
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    compute_private_result_digest,
)
from agent.final_approval.reservation import (
    build_final_evaluation_request,
    build_final_evaluation_reservation,
)
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import REGISTRY_SCHEMA_VERSION
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env


def test_v2_adv_p11_c01_unregistered_alias_bypass_blocked(tmp_path: Path, valid_agent_config) -> None:
    """Mapped to V1 `test_p11_c01_holdout_identity_origin_and_alias_reset_probe`: M2-P11-001 resolved."""

    env1 = make_frozen_campaign_env(tmp_path / "c1", valid_agent_config, campaign_id="cmp-v2-c01-1")
    auth1, _ = env1["operator"].issue_authorization(
        campaign_id="cmp-v2-c01-1",
        handover=env1["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    pub1, app1, _, _ = env1["final_service"].execute_reserved_evaluation(
        "cmp-v2-c01-1", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )
    assert pub1.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED and app1 is not None

    from tests.agent.test_phase11_remediation_m2p11_001 import _make_frozen_in_shared_db

    _, ho2, _, svc2, op2 = _make_frozen_in_shared_db(
        tmp_path / "c2", valid_agent_config, "cmp-v2-c01-2", shared_db=env1["reg_db"]
    )
    with pytest.raises(FinalHoldoutRegistryError, match="Unregistered"):
        op2.issue_authorization(
            campaign_id="cmp-v2-c01-2",
            handover=ho2,
            synthetic_holdout_id="unregistered-holdout-alias-v2",
        )
    assert svc2.get_approved_reference("cmp-v2-c01-2") is None


def test_v2_adv_p11_c02_direct_evaluator_cannot_publish_without_persisted_claim(
    tmp_path: Path, valid_agent_config
) -> None:
    """Mapped to V1 `test_p11_c02_direct_evaluator_invocation_and_publish_isolation`: preserved & hardened."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-v2-c02")
    svc: FinalApprovalService = env["final_service"]
    op: MockIndependentOperator = env["operator"]
    op.register_synthetic_holdout(canonical_holdout_id="mock-holdout-v2-c02")
    auth, _ = op.issue_authorization(
        campaign_id="cmp-v2-c02", handover=env["handover"], synthetic_holdout_id="mock-holdout-v2-c02"
    )
    req = build_final_evaluation_request(auth)
    res = build_final_evaluation_reservation(req)

    # Helper remains callable in memory, but repository refuses unpersisted / RESERVED / unowned publish
    direct_priv = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS).evaluate_reserved(
        request=req, reservation=res
    )
    with pytest.raises(FinalEvaluationError):
        svc.repository.persist_private_result_atomically(
            private_result=direct_priv, owner_token="fexec-fake001", fencing_token=1
        )
    svc.reserve_final_evaluation("cmp-v2-c02", authorization_id=auth.authorization_id)
    with pytest.raises(FinalExecutionOwnershipError, match="persisted execution claim"):
        svc.repository.persist_private_result_atomically(
            private_result=direct_priv, owner_token="fexec-fake001", fencing_token=1
        )


def test_v2_adv_p11_c03_concurrent_recovery_denied_while_worker_active(
    tmp_path: Path, valid_agent_config
) -> None:
    """Mapped to V1 `test_p11_c03_concurrent_recovery_while_worker_active_in_evaluator`: M2-P11-002 resolved."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-v2-c03")
    env["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-v2-c03")
    env["operator"].issue_authorization(
        campaign_id="cmp-v2-c03", handover=env["handover"], synthetic_holdout_id="mock-holdout-v2-c03"
    )

    entered = threading.Event()
    b_done = threading.Event()
    a_out: list[object] = []
    b_out: list[object] = []

    def _hook(_res) -> None:
        entered.set()
        assert b_done.wait(timeout=10)

    ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS, on_invoke_hook=_hook)

    def _wa() -> None:
        r = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        a_out.append(s.execute_reserved_evaluation("cmp-v2-c03", evaluator=ev))

    def _wb() -> None:
        assert entered.wait(timeout=10)
        r = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        try:
            s.reconcile("cmp-v2-c03")
            b_out.append("unexpected_ok")
        except FinalExecutionOwnershipError as exc:
            b_out.append(("denied", str(exc)))
        finally:
            b_done.set()

    ta = threading.Thread(target=_wa)
    tb = threading.Thread(target=_wb)
    ta.start()
    tb.start()
    ta.join(timeout=15)
    tb.join(timeout=15)

    assert b_out[0][0] == "denied"
    pub, app, dec, executed = a_out[0]
    assert executed is True and app is not None
    assert pub.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    assert ev.invocation_count == 1


def test_v2_adv_p11_c04_agent_capability_boundaries_preserved(
    tmp_path: Path, valid_agent_config
) -> None:
    """Mapped to V1 `test_p11_c04_agent_facing_authority_and_cli_surface`: preserved without expanding Agent authority."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-v2-c04")
    svc: FinalApprovalService = env["final_service"]
    assert not hasattr(svc, "issue_authorization")
    assert not hasattr(svc, "revoke_authorization")
    assert not hasattr(svc, "register_synthetic_holdout")
    assert not hasattr(svc, "confirm_execution_inactivity")
    with pytest.raises(FinalAuthorizationError):
        svc.reject_self_authorization()
    with pytest.raises(FinalAuthorizationError):
        svc.reserve_final_evaluation("cmp-v2-c04")
    assert svc.get_public_result("cmp-v2-c04") is None


def test_v2_adv_p11_c05_post_incident_approval_invalidated_everywhere(
    tmp_path: Path, valid_agent_config
) -> None:
    """Mapped to V1 `test_p11_c05_approval_publication_race_and_post_incident_retrieval`: M2-P11-003 resolved."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-v2-c05")
    svc: FinalApprovalService = env["final_service"]
    env["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-v2-c05")
    env["operator"].issue_authorization(
        campaign_id="cmp-v2-c05", handover=env["handover"], synthetic_holdout_id="mock-holdout-v2-c05"
    )
    _, app, _, _ = svc.execute_reserved_evaluation(
        "cmp-v2-c05", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )
    assert app is not None

    conn = sqlite3.connect(env["reg_db"])
    conn.execute(
        "UPDATE campaigns SET blocked_integrity = 1, integrity_block_reason = 'Post-approval compromise', orchestration_state = 'BLOCKED_INTEGRITY' WHERE campaign_id = ?;",
        ("cmp-v2-c05",),
    )
    conn.commit()
    conn.close()

    with pytest.raises(IntegrityIncidentError):
        svc.get_approved_reference("cmp-v2-c05")
    st = svc.inspect_status("cmp-v2-c05")
    assert st.blocked_integrity is True
    assert st.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_INTEGRITY_INVALIDATED
    assert st.current_approval_usable is False
    assert st.approval_id is None
    exported = svc.export_permitted_terminal_evidence("cmp-v2-c05")
    assert exported["current_approval_usable"] is False and exported["approved_reference"] is None
    assert svc.assess_approved_reference_usability("cmp-v2-c05").usability_status == ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED


def test_v2_adv_p11_c06_private_canary_isolation_on_v2_and_denial_paths(
    tmp_path: Path, valid_agent_config
) -> None:
    """Mapped to V1 `test_p11_c06_private_canary_leakage_across_all_surfaces`: zero leaks across V2 paths."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-v2-c06")
    svc: FinalApprovalService = env["final_service"]
    env["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-v2-c06")
    env["operator"].issue_authorization(
        campaign_id="cmp-v2-c06", handover=env["handover"], synthetic_holdout_id="mock-holdout-v2-c06"
    )
    op_rec, _ = svc.reserve_final_evaluation("cmp-v2-c06")
    running = svc.repository.claim_evaluation_running_atomically(
        campaign_id="cmp-v2-c06", evaluation_op_id=op_rec.evaluation_op_id
    )
    canary_summary = "canary_v2_private_trace_zeta_88412"
    pre_priv = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "private_result_schema_version": FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "synthetic_final_execution_completed": True,
        "private_result_id": "fpriv-v2can0000000001",
        "evaluation_op_id": running.evaluation_op_id,
        "authorization_id": running.authorization_id,
        "campaign_id": "cmp-v2-c06",
        "freeze_id": running.freeze_id,
        "freeze_digest": running.reservation.freeze_digest,
        "selected_experiment_id": running.request.selected_experiment_id,
        "selected_attempt": running.request.selected_attempt,
        "artifact_sha256": running.request.artifact_sha256,
        "provenance_sha256": running.request.provenance_sha256,
        "baseline_experiment_id": running.request.baseline_experiment_id,
        "baseline_attempt": running.request.baseline_attempt,
        "baseline_artifact_sha256": running.request.baseline_artifact_sha256,
        "baseline_provenance_sha256": running.request.baseline_provenance_sha256,
        "synthetic_holdout_id": running.request.synthetic_holdout_id,
        "synthetic_final_protocol_version": running.request.synthetic_final_protocol_version,
        "synthetic_final_policy_version": running.request.synthetic_final_policy_version,
        "execution_status": FinalEvaluationExecutionStatus.COMPLETED,
        "verdict": FinalEvaluationVerdict.PASS,
        "feedback_codes": ("SYNTHETIC_FINAL_PASS_COMPLETED",),
        "synthetic_diagnostic_metrics": {"v2_secret_auroc": 0.923456, "v2_secret_brier": 0.077123},
        "synthetic_audit_ref": "mock-final-audit:v2c06",
        "error_code": "V2_CANARY_ERR_77",
        "error_summary": canary_summary,
        "evaluated_at_utc": utc_now_iso(),
    }
    priv = MockPrivateFinalEvaluationRecord.model_validate(
        {**pre_priv, "private_result_digest": compute_private_result_digest(pre_priv)}
    )
    svc.repository.persist_private_result_atomically(
        private_result=priv,
        owner_token=running.execution_claim.owner_token,
        fencing_token=running.execution_claim.fencing_token,
    )
    svc.repository.persist_public_projection_atomically(campaign_id="cmp-v2-c06")
    svc.repository.persist_terminal_decision_atomically(campaign_id="cmp-v2-c06")

    # Inject post-approval block too so denial surfaces are swept for canaries
    conn = sqlite3.connect(env["reg_db"])
    conn.execute("UPDATE campaigns SET blocked_integrity = 1 WHERE campaign_id = 'cmp-v2-c06';")
    conn.commit()
    conn.close()

    usability = svc.assess_approved_reference_usability("cmp-v2-c06")
    status = svc.inspect_status("cmp-v2-c06")
    exported = svc.export_permitted_terminal_evidence("cmp-v2-c06")
    rec_rep = svc.assess_recovery("cmp-v2-c06")
    err_str = ""
    try:
        svc.get_approved_reference("cmp-v2-c06")
    except IntegrityIncidentError as exc:
        err_str = str(exc)

    surfaces = [
        usability.model_dump_json(),
        status.model_dump_json(),
        json.dumps(exported),
        rec_rep.model_dump_json(),
        err_str,
    ]
    for surf in surfaces:
        for tok in ("0.923456", "0.077123", "v2_secret_auroc", canary_summary, "V2_CANARY_ERR_77"):
            assert tok not in surf


def test_registry_v1_6_migration_rollback_and_future_version_rejection(
    tmp_path: Path, valid_agent_config
) -> None:
    """Verify atomic v1.5 -> v1.6 migration, rollback on crash, and future schema rejection."""

    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="cmp-mig-16")
    db = env["reg_db"]
    conn = sqlite3.connect(db)
    conn.execute("UPDATE schema_metadata SET value = '1.5.0' WHERE key = 'schema_version';")
    for tbl in (
        "synthetic_holdout_registry",
        "synthetic_holdout_aliases",
        "synthetic_final_execution_claims",
        "synthetic_final_quarantined_evidence",
    ):
        conn.execute(f"DROP TABLE IF EXISTS {tbl};")
    conn.commit()
    conn.close()

    def _boom(_conn: sqlite3.Connection) -> None:
        raise RuntimeError("Simulated mid-1.6 migration crash")

    with pytest.raises((PersistenceError, RuntimeError)):
        SqliteCampaignRegistry(db).initialize(_migration_hook=_boom)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0] == "1.5.0"
    conn.close()

    SqliteCampaignRegistry(db).initialize()
    with SqliteCampaignRegistry(db).read_connection() as rconn:
        assert (
            rconn.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0]
            == REGISTRY_SCHEMA_VERSION
            == "1.6.0"
        )

    conn = sqlite3.connect(db)
    conn.execute("UPDATE schema_metadata SET value = '9.9.0' WHERE key = 'schema_version';")
    conn.commit()
    conn.close()
    with pytest.raises(PersistenceError, match="Unsupported registry schema_version"):
        SqliteCampaignRegistry(db).initialize()
