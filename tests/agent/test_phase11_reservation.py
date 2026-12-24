"""Phase 11 one-time holdout allowance, atomic reservation, and bypass prevention tests (Section 33)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from agent.errors import FinalAuthorizationError, FinalReservationError
from agent.final_approval.models import AllowanceStatus
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def test_reservation_requires_valid_authorization_and_exact_freeze_lineage(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-res1")
    svc = env["final_service"]
    op = env["operator"]

    # 1. Evaluation/reservation without authorization
    with pytest.raises(FinalAuthorizationError):
        svc.reserve_final_evaluation("camp-p11-res1")

    op.register_synthetic_holdout(canonical_holdout_id="mock-holdout-res-001")
    auth, _ = op.issue_authorization(
        campaign_id="camp-p11-res1",
        handover=env["handover"],
        synthetic_holdout_id="mock-holdout-res-001",
    )

    # 2-4. Mismatched freeze / champion artifact / baseline artifact / holdout / protocol-policy rejected
    conn = sqlite3.connect(env["reg_db"])
    for mut in (
        {"freeze_id": "freeze-wrong-999"},
        {"artifact_sha256": sha256_hex("bad-champ-art")},
        {"baseline_artifact_sha256": sha256_hex("bad-base-art")},
    ):
        tampered = env["freeze"].model_copy(update=mut)
        conn.execute(
            "UPDATE frozen_champions SET record_json = ? WHERE campaign_id = ?;",
            (tampered.model_dump_json(), "camp-p11-res1"),
        )
        conn.commit()
        with pytest.raises(Exception):
            svc.reserve_final_evaluation("camp-p11-res1", authorization_id=auth.authorization_id)

    # Restore clean freeze row
    conn.execute(
        "UPDATE frozen_champions SET record_json = ? WHERE campaign_id = ?;",
        (env["freeze"].model_dump_json(), "camp-p11-res1"),
    )
    conn.commit()
    conn.close()

    # Valid atomic reservation + identical replay + restart preservation
    op_rec, created = svc.reserve_final_evaluation("camp-p11-res1", authorization_id=auth.authorization_id)
    assert created is True
    op_rep, created_rep = svc.reserve_final_evaluation("camp-p11-res1", authorization_id=auth.authorization_id)
    assert created_rep is False
    assert op_rep == op_rec

    reg2 = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=reg2)
    allow = svc2.repository.get_allowance("mock-holdout-res-001")
    assert allow is not None and allow.allowance_status == AllowanceStatus.RESERVED

    # Conflicting / new evaluation_op_id bypass rejected
    with pytest.raises(FinalReservationError):
        svc2.reserve_final_evaluation(
            "camp-p11-res1",
            authorization_id=auth.authorization_id,
            evaluation_op_id="finalop-bypass-attempt-999",
        )


def test_cross_campaign_and_policy_renaming_holdout_allowance_bypass_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    env1 = make_frozen_campaign_env(tmp_path / "c1", valid_agent_config, campaign_id="camp-p11-c1")
    shared_db = env1["reg_db"]

    holdout_id = "mock-holdout-protected-shared"
    env1["operator"].register_synthetic_holdout(canonical_holdout_id=holdout_id)
    auth1, _ = env1["operator"].issue_authorization(
        campaign_id="camp-p11-c1",
        handover=env1["handover"],
        synthetic_holdout_id=holdout_id,
    )
    evaluator = MockFinalEvaluator()
    env1["final_service"].execute_reserved_evaluation(
        "camp-p11-c1", evaluator=evaluator, authorization_id=auth1.authorization_id
    )
    assert evaluator.invocation_count == 1

    # Consumed authorization replay returns existing result without invoking evaluator
    pub_re, _, _, exec_re = env1["final_service"].execute_reserved_evaluation(
        "camp-p11-c1", evaluator=evaluator, authorization_id=auth1.authorization_id
    )
    assert exec_re is False
    assert evaluator.invocation_count == 1
    assert pub_re.execution_status.value == "COMPLETED"

    # Build second campaign inside the SAME SQLite registry attempting to reuse the same protected holdout
    from agent.orchestration.controller import AutonomousCampaignController
    from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
    from agent.mocks.selection_judge import MockSelectionJudge
    from agent.mocks.trainer import MockTrainer
    from agent.selection.service import SelectionService

    reg = CampaignRegistry(SqliteCampaignRegistry(shared_db))
    trainer = MockTrainer(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
    ctrl2 = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs),
        optuna_storage_path=tmp_path / "c2_study.sqlite3",
        campaign_id="camp-p11-c2",
        run_id="run-p11-c2",
    )
    try:
        ctrl2.initialize_campaign()
        ctrl2.run_campaign(max_steps=4)
        ctrl2.request_permanent_stop(reason="Done")
        ho2 = ctrl2.build_development_handover()
        sel2 = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg,
            trial_registry=ctrl2.trial_registry,
            study_manager=ctrl2.study_manager,
        )
        snap2 = sel2.build_selection_snapshot(ho2)
        sel2.create_evaluation_plan(ho2)
        j = MockSelectionJudge()
        for i, c in enumerate(snap2.optimized_candidates):
            sel2.ingest_synthetic_feedback(
                ho2, j.evaluate_candidate(snapshot=snap2, candidate=c, scenario="eligible_pass" if i == 0 else "fail", eval_suffix=f"c2-{i}")
            )
        sel2.close_synthetic_evidence_set(ho2)
        sel2.select_champion(ho2)
        sel2.freeze_champion(ho2)
    finally:
        ctrl2.close()

    op2 = MockIndependentOperator(config=valid_agent_config, campaign_registry=reg)
    # 1. Cross-campaign bypass on same holdout_id rejected even with renamed protocol & policy
    with pytest.raises(FinalAuthorizationError, match="already CONSUMED"):
        op2.issue_authorization(
            campaign_id="camp-p11-c2",
            handover=ho2,
            synthetic_holdout_id=holdout_id,
            synthetic_final_protocol_version="renamed-proto-9.9",
            synthetic_final_policy_version="renamed-policy-9.9",
        )
    assert evaluator.invocation_count == 1
