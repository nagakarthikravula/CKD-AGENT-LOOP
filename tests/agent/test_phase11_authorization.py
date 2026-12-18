"""Phase 11 authorization tests covering all 12 Section 32 requirements."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from agent.errors import FinalAuthorizationError, IntegrityIncidentError
from agent.final_approval.models import FinalAuthorizationState, SYNTHETIC_HOLDOUT_ID_DEFAULT
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def test_authorization_without_freeze_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p11-nofreeze", steps=3)
    env["controller"].close()
    op = MockIndependentOperator(config=valid_agent_config, campaign_registry=env["registry"])
    with pytest.raises(FinalAuthorizationError):
        op.issue_authorization(campaign_id="camp-p11-nofreeze", handover=env["handover"])


def test_authorization_with_corrupted_freeze_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-badfreeze")
    tampered = env["freeze"].model_copy(update={"freeze_digest": sha256_hex("corrupted-freeze")})
    conn = sqlite3.connect(env["reg_db"])
    conn.execute(
        "UPDATE frozen_champions SET record_json = ? WHERE campaign_id = ?;",
        (tampered.model_dump_json(), "camp-p11-badfreeze"),
    )
    conn.commit()
    conn.close()

    with pytest.raises(FinalAuthorizationError):
        env["operator"].issue_authorization(campaign_id="camp-p11-badfreeze", handover=env["handover"])


def test_authorization_with_integrity_blocked_campaign_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-blk")
    conn = sqlite3.connect(env["reg_db"])
    conn.execute(
        "UPDATE campaigns SET blocked_integrity = 1, integrity_block_reason = 'Simulated incident' WHERE campaign_id = ?;",
        ("camp-p11-blk",),
    )
    conn.commit()
    conn.close()

    with pytest.raises(IntegrityIncidentError):
        env["operator"].issue_authorization(campaign_id="camp-p11-blk", handover=env["handover"])


def test_authorization_with_incomplete_evidence_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p11-inc", steps=3)
    env["controller"].close()
    snap = env["service"].build_selection_snapshot(env["handover"])
    env["service"].create_evaluation_plan(env["handover"])
    judge = MockSelectionJudge()
    env["service"].ingest_synthetic_feedback(
        env["handover"],
        judge.evaluate_candidate(snapshot=snap, candidate=snap.optimized_candidates[0], scenario="eligible_pass"),
    )
    # Evidence set never closed and no freeze exists
    op = MockIndependentOperator(config=valid_agent_config, campaign_registry=env["registry"])
    with pytest.raises(FinalAuthorizationError):
        op.issue_authorization(campaign_id="camp-p11-inc", handover=env["handover"])


def test_authorization_with_no_eligible_champion_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_frozen_campaign_env(
        tmp_path, valid_agent_config, campaign_id="camp-p11-noelig", all_candidates_fail=True
    )
    assert env["freeze"] is None
    with pytest.raises(FinalAuthorizationError):
        env["operator"].issue_authorization(campaign_id="camp-p11-noelig", handover=env["handover"])


def test_agent_self_authorization_rejected(tmp_path: Path, valid_agent_config) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-self")
    svc = env["final_service"]
    assert not hasattr(svc, "issue_authorization")
    assert not hasattr(svc, "revoke_authorization")
    with pytest.raises(FinalAuthorizationError, match="cannot grant itself"):
        svc.reject_self_authorization()


def test_valid_authorization_identical_and_conflicting_replay_and_restart(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-auth")
    op: MockIndependentOperator = env["operator"]
    auth, created1 = op.issue_authorization(
        campaign_id="camp-p11-auth",
        handover=env["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    assert created1 is True
    assert auth.authorization_state == FinalAuthorizationState.ISSUED
    assert auth.synthetic is True
    assert auth.execution_mode == "mock"
    assert auth.production_approved is False
    assert auth.clinical_approved is False
    assert auth.final_evaluation_authorized is False
    assert auth.final_evaluation_performed is False
    assert auth.synthetic_final_authorized is True

    # Identical replay is idempotent
    auth2, created2 = op.issue_authorization(
        campaign_id="camp-p11-auth",
        handover=env["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    assert created2 is False
    assert auth2 == auth

    # Restart persistence via new CampaignRegistry instance
    reg_reopened = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc_reopened = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_reopened)
    persisted = svc_reopened.repository.get_active_authorization("camp-p11-auth")
    assert persisted == auth

    # Conflicting replay (different holdout ID) preserves original record, blocks integrity & raises
    op_reopened = MockIndependentOperator(config=valid_agent_config, campaign_registry=reg_reopened)
    op_reopened.register_synthetic_holdout(canonical_holdout_id="mock-holdout-other-999")
    with pytest.raises(FinalAuthorizationError, match="Conflicting final authorization"):
        op_reopened.issue_authorization(
            campaign_id="camp-p11-auth",
            handover=env["handover"],
            synthetic_holdout_id="mock-holdout-other-999",
        )
    assert svc_reopened.repository.get_authorization_by_id(auth.authorization_id) == auth
    assert reg_reopened.get_campaign("camp-p11-auth").blocked_integrity is True


def test_revocation_before_and_after_reservation(tmp_path: Path, valid_agent_config) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-rev")
    op = env["operator"]
    svc = env["final_service"]

    op.register_synthetic_holdout(canonical_holdout_id="mock-holdout-rev-001")
    auth1, _ = op.issue_authorization(
        campaign_id="camp-p11-rev",
        handover=env["handover"],
        synthetic_holdout_id="mock-holdout-rev-001",
    )
    revoked = op.revoke_authorization(
        campaign_id="camp-p11-rev",
        authorization_id=auth1.authorization_id,
        reason="Operator cancelled prior to reservation",
    )
    assert revoked.authorization_state == FinalAuthorizationState.REVOKED
    assert svc.repository.get_active_authorization("camp-p11-rev") is None
    # Historical revoked record preserved in ledger
    history = svc.repository.list_authorizations("camp-p11-rev")
    assert len(history) == 1 and history[0].authorization_state == FinalAuthorizationState.REVOKED

    # Revoked authorization cannot be used for reservation
    with pytest.raises(FinalAuthorizationError, match="REVOKED"):
        svc.reserve_final_evaluation("camp-p11-rev", authorization_id=auth1.authorization_id)

    # Fresh authorization & reservation, then revocation must be rejected
    auth2, created2 = op.issue_authorization(
        campaign_id="camp-p11-rev",
        handover=env["handover"],
        synthetic_holdout_id="mock-holdout-rev-001",
    )
    assert created2 is True
    assert len(svc.repository.list_authorizations("camp-p11-rev")) == 2
    svc.reserve_final_evaluation("camp-p11-rev", authorization_id=auth2.authorization_id)
    with pytest.raises(FinalAuthorizationError, match="already reserved/consumed"):
        op.revoke_authorization(
            campaign_id="camp-p11-rev",
            authorization_id=auth2.authorization_id,
            reason="Too late to revoke",
        )
