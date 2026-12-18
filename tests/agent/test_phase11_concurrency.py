"""Phase 11 deterministic concurrency tests for duplicate & cross-campaign reservation races (Section 33 #9, Demo E)."""

from __future__ import annotations

from pathlib import Path
import threading

from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.orchestration.controller import AutonomousCampaignController
from agent.registry import CampaignRegistry
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env


def test_concurrent_duplicate_reservation_creates_exactly_one_operation_and_invocation(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-conc")
    env["operator"].register_synthetic_holdout(canonical_holdout_id="mock-holdout-conc-001")
    auth, _ = env["operator"].issue_authorization(
        campaign_id="camp-p11-conc",
        handover=env["handover"],
        synthetic_holdout_id="mock-holdout-conc-001",
    )

    ready = threading.Barrier(2)
    outcomes: list[tuple[str, object]] = []
    lock = threading.Lock()

    def _worker() -> None:
        reg = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
        svc = FinalApprovalService(config=valid_agent_config, campaign_registry=reg)
        ready.wait(timeout=10)
        try:
            op, created = svc.reserve_final_evaluation(
                "camp-p11-conc", authorization_id=auth.authorization_id
            )
            with lock:
                outcomes.append(("ok", (op.evaluation_op_id, created)))
        except Exception as exc:
            with lock:
                outcomes.append(("err", type(exc).__name__))

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(outcomes) == 2
    created_flags = [o[1][1] for o in outcomes if o[0] == "ok"]
    assert created_flags.count(True) == 1
    assert len({o[1][0] for o in outcomes if o[0] == "ok"}) == 1

    evaluator = MockFinalEvaluator()
    env["final_service"].execute_reserved_evaluation("camp-p11-conc", evaluator=evaluator)
    assert evaluator.invocation_count == 1


def test_concurrent_cross_campaign_holdout_race_allows_only_one_campaign(
    tmp_path: Path, valid_agent_config
) -> None:
    env1 = make_frozen_campaign_env(tmp_path / "r1", valid_agent_config, campaign_id="camp-p11-rc1")
    shared_db = env1["reg_db"]
    reg = CampaignRegistry(SqliteCampaignRegistry(shared_db))
    trainer = MockTrainer(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
    ctrl2 = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs),
        optuna_storage_path=tmp_path / "rc2_study.sqlite3",
        campaign_id="camp-p11-rc2",
        run_id="run-p11-rc2",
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
                ho2, j.evaluate_candidate(snapshot=snap2, candidate=c, scenario="eligible_pass" if i == 0 else "fail", eval_suffix=f"rc2-{i}")
            )
        sel2.close_synthetic_evidence_set(ho2)
        sel2.select_champion(ho2)
        sel2.freeze_champion(ho2)
    finally:
        ctrl2.close()

    shared_holdout = "mock-holdout-race-shared"
    env1["operator"].register_synthetic_holdout(canonical_holdout_id=shared_holdout)
    auth1, _ = env1["operator"].issue_authorization(
        campaign_id="camp-p11-rc1", handover=env1["handover"], synthetic_holdout_id=shared_holdout
    )
    from agent.mocks.final_operator import MockIndependentOperator

    op2 = MockIndependentOperator(config=valid_agent_config, campaign_registry=reg)
    auth2, _ = op2.issue_authorization(
        campaign_id="camp-p11-rc2", handover=ho2, synthetic_holdout_id=shared_holdout
    )

    ready = threading.Barrier(2)
    res_outcomes: list[tuple[str, str]] = []
    lock = threading.Lock()

    def _reserve(cid: str, aid: str) -> None:
        r = CampaignRegistry(SqliteCampaignRegistry(shared_db))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        ready.wait(timeout=10)
        try:
            s.reserve_final_evaluation(cid, authorization_id=aid)
            with lock:
                res_outcomes.append(("ok", cid))
        except Exception as exc:
            with lock:
                res_outcomes.append(("err", type(exc).__name__))

    t1 = threading.Thread(target=_reserve, args=("camp-p11-rc1", auth1.authorization_id))
    t2 = threading.Thread(target=_reserve, args=("camp-p11-rc2", auth2.authorization_id))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert sorted(o[0] for o in res_outcomes) == ["err", "ok"]
