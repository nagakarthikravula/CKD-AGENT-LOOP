"""Targeted concurrent & transactional conflict tests for M2-P9-003."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import BudgetExhaustedError, IntegrityIncidentError, PersistenceError
from agent.feedback import (
    FeedbackCategory,
    FeedbackInput,
    FeedbackProcessor,
    FeedbackSource,
    OrchestrationAction,
)
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.orchestration import AutonomousCampaignController, AutonomousLifecycleState
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import ErrorCode, ErrorStage, StructuredError


def _init_proc(tmp_path: Path, cfg, *, cid: str = "camp-p9003"):
    reg_db = tmp_path / "registry.sqlite3"
    backend = SqliteCampaignRegistry(reg_db)
    reg = CampaignRegistry(backend)
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-p9003",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    proc = FeedbackProcessor(reg, trial_registry=OptunaTrialRegistry(reg))
    return backend, reg, proc, cid, reg_db


def test_m2_p9_003_initial_and_second_transactional_conflict_paths_equivalent(
    tmp_path: Path, valid_agent_config
) -> None:
    # Path 1: First lookup detects conflict
    _, reg1, proc1, cid1, _ = _init_proc(tmp_path / "p1", valid_agent_config, cid="camp-p9003-p1")
    ev1 = FeedbackInput(
        campaign_id=cid1,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="shared-ev-key",
        experiment_id="exp-p1",
        attempt=1,
    )
    fb_a = FeedbackInput(
        campaign_id=cid1,
        source=FeedbackSource.OPTUNA_STEP,
        evidence_key="shared-ev-key",
        experiment_id="exp-opt-001",
        attempt=1,
        timing_incident=False,
    )
    # Build two valid but distinct evidence inputs sharing evidence_key
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    req_a = build_synthetic_experiment_request(
        campaign_id=cid1, run_id="run-p9003", experiment_id="exp-p1-a", attempt=1, model_type="logistic_regression"
    )
    cand_a = trainer.train_candidate(req_a)
    in_a = FeedbackInput(
        campaign_id=cid1,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="same-ev-key",
        request=req_a,
        candidate_result=cand_a,
        provenance=trainer.get_last_provenance(req_a),
    )
    in_b = in_a.model_copy(update={"attempt": 2})

    d_first = proc1.process(in_a)
    assert d_first.action == OrchestrationAction.CONTINUE_OPTIMIZATION

    # Identical replay still yields idempotent NO_ACTION
    d_replay = proc1.process(in_a)
    assert d_replay.action == OrchestrationAction.NO_ACTION_ALREADY_PROCESSED
    assert reg1.get_campaign(cid1).blocked_integrity is False

    # First lookup conflict
    d_conflict_1 = proc1.process(in_b)
    assert d_conflict_1.feedback_category == FeedbackCategory.INTEGRITY_INCIDENT
    assert d_conflict_1.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert d_conflict_1.reason_code == "CONFLICTING_EVIDENCE_DIGEST_FOR_KEY"
    assert reg1.get_campaign(cid1).blocked_integrity is True
    assert proc1.get_decision(cid1, "same-ev-key").decision_id == d_first.decision_id

    # Path 2: Deterministic second transactional recheck conflict via _pre_tx_hook barrier
    backend2, reg2, proc2, cid2, _ = _init_proc(tmp_path / "p2", valid_agent_config, cid="camp-p9003-p2")
    req_2 = build_synthetic_experiment_request(
        campaign_id=cid2, run_id="run-p9003", experiment_id="exp-p2-a", attempt=1, model_type="logistic_regression"
    )
    cand_2 = trainer.train_candidate(req_2)
    in_2a = FeedbackInput(
        campaign_id=cid2,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="race-ev-key",
        request=req_2,
        candidate_result=cand_2,
        provenance=trainer.get_last_provenance(req_2),
    )
    in_2b = in_2a.model_copy(update={"attempt": 2})

    def _inject_winning_writer():
        # Runs AFTER proc2(in_2b) passed initial read lookup and BEFORE write_transaction!
        d_winner = proc2.process(in_2a)
        assert d_winner.action == OrchestrationAction.CONTINUE_OPTIMIZATION

    d_conflict_2 = proc2.process(in_2b, _pre_tx_hook=_inject_winning_writer)
    assert d_conflict_2.feedback_category == FeedbackCategory.INTEGRITY_INCIDENT
    assert d_conflict_2.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert d_conflict_2.reason_code == "CONFLICTING_EVIDENCE_DIGEST_FOR_KEY"
    assert reg2.get_campaign(cid2).blocked_integrity is True
    assert reg2.get_campaign(cid2).orchestration_state == "BLOCKED_INTEGRITY"

    # Original accepted decision preserved, conflict event logged under transactional_recheck
    persisted_orig = proc2.get_decision(cid2, "race-ev-key")
    assert persisted_orig is not None
    assert persisted_orig.action == OrchestrationAction.CONTINUE_OPTIMIZATION
    events = reg2.list_events(cid2)
    conflict_ev = [e for e in events if e.event_type == "FEEDBACK_CONFLICT_INTEGRITY_BLOCK"]
    assert len(conflict_ev) == 1
    assert conflict_ev[0].payload["detection_path"] == "transactional_recheck"


def test_m2_p9_003_simultaneous_barrier_threads_and_post_conflict_blocks(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p9003-threads"
    _, reg, proc, _, reg_db = _init_proc(tmp_path, valid_agent_config, cid=cid)
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    req = build_synthetic_experiment_request(
        campaign_id=cid, run_id="run-p9003", experiment_id="exp-race-1", attempt=1, model_type="logistic_regression"
    )
    cand = trainer.train_candidate(req)
    in_a = FeedbackInput(
        campaign_id=cid,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="concurrent-key",
        request=req,
        candidate_result=cand,
        provenance=trainer.get_last_provenance(req),
    )
    in_b = in_a.model_copy(update={"attempt": 2})

    barrier = threading.Barrier(2)
    results = []
    errors = []

    def _worker(inp: FeedbackInput):
        local_proc = FeedbackProcessor(CampaignRegistry(SqliteCampaignRegistry(reg_db)))
        try:
            res = local_proc.process(inp, _pre_tx_hook=lambda: barrier.wait(timeout=10))
            results.append(res)
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=_worker, args=(in_a,))
    t2 = threading.Thread(target=_worker, args=(in_b,))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors, f"Unexpected thread errors: {errors}"
    assert len(results) == 2
    actions = {r.action for r in results}
    assert actions == {
        OrchestrationAction.CONTINUE_OPTIMIZATION,
        OrchestrationAction.BLOCK_INTEGRITY_FAILURE,
    }

    # Restart / reload fresh registry + controller after conflict: blocked everywhere!
    reg_restarted = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    assert reg_restarted.get_campaign(cid).blocked_integrity is True
    assert reg_restarted.get_budget_snapshot(cid).total_reservations_used == 0

    # Reservation / retry / continuation / handover must all fail closed
    req_next = build_synthetic_experiment_request(
        campaign_id=cid, run_id="run-p9003", experiment_id="exp-after-conflict", attempt=1, model_type="logistic_regression"
    )
    with pytest.raises((BudgetExhaustedError, IntegrityIncidentError)):
        reg_restarted.reserve_execution(req_next)

    retry_req = build_synthetic_experiment_request(
        campaign_id=cid, run_id="run-p9003", experiment_id="exp-race-1", attempt=2, model_type="logistic_regression"
    )
    with pytest.raises((BudgetExhaustedError, IntegrityIncidentError)):
        reg_restarted.reserve_execution(retry_req)

    ctrl = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=reg_restarted,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=2),
        optuna_storage_path=tmp_path / "study.sqlite3",
        campaign_id=cid,
        run_id="run-p9003",
    )
    try:
        step_out = ctrl.run_step()
        assert step_out.step_executed is False
        assert step_out.lifecycle_state == AutonomousLifecycleState.BLOCKED_INTEGRITY
        with pytest.raises(IntegrityIncidentError):
            ctrl.build_development_handover()
    finally:
        ctrl.close()


def test_m2_p9_003_db_failure_while_persisting_conflict_does_not_claim_durable_block(
    tmp_path: Path, valid_agent_config
) -> None:
    backend, reg, proc, cid, _ = _init_proc(tmp_path, valid_agent_config, cid="camp-p9003-dbfail")
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    req = build_synthetic_experiment_request(
        campaign_id=cid, run_id="run-p9003", experiment_id="exp-dbfail", attempt=1, model_type="logistic_regression"
    )
    cand = trainer.train_candidate(req)
    in_a = FeedbackInput(
        campaign_id=cid,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="dbfail-key",
        request=req,
        candidate_result=cand,
        provenance=trainer.get_last_provenance(req),
    )
    proc.process(in_a)
    in_b = in_a.model_copy(update={"attempt": 2})

    # Inject write_transaction failure so conflict integrity block cannot persist
    orig_write_tx = backend.write_transaction

    def _failing_write_tx():
        raise PersistenceError("Simulated read-only filesystem during conflict persistence")

    backend.write_transaction = _failing_write_tx
    try:
        with pytest.raises(PersistenceError, match="uncertain"):
            proc.process(in_b)
    finally:
        backend.write_transaction = orig_write_tx

    # Campaign record in DB genuinely did not receive the block when write failed
    assert reg.get_campaign(cid).blocked_integrity is False
