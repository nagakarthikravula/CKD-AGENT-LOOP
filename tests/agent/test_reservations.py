"""Stage D4/D5/E1: Transactional reservations, rollback, duplicate commit, and claim tests."""

from __future__ import annotations

import pytest

from agent.errors import (
    DuplicateProposalError,
    PersistenceError,
    SequentialExecutionError,
)
from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def test_atomic_reservation_sequential_block_and_single_claim(tmp_path, valid_agent_config):
    db = tmp_path / "res.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-res-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    req1 = build_synthetic_experiment_request(
        campaign_id="camp-res-01",
        run_id="run-01",
        experiment_id="exp-001",
    )
    res1 = reg.reserve_execution(req1, run_id="run-01")
    assert res1.attempt == 1

    # Sequential constraint blocks second concurrent reservation
    req2 = build_synthetic_experiment_request(
        campaign_id="camp-res-01",
        run_id="run-01",
        experiment_id="exp-002",
        hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
    )
    with pytest.raises(SequentialExecutionError):
        reg.reserve_execution(req2, run_id="run-01")
    assert len(reg.list_logical_experiments("camp-res-01")) == 1

    # Claiming succeeds once and refuses second claim
    att = reg.claim_and_mark_running(res1.reservation_id, run_id="run-01")
    assert att.attempt_state.value == "RUNNING"
    assert att.confirmed_invoked is True

    with pytest.raises(SequentialExecutionError):
        reg.claim_and_mark_running(res1.reservation_id, run_id="run-01")


def test_duplicate_commits_audit_despite_exception_and_casefold_experiment_rejected(
    tmp_path, valid_agent_config
):
    from agent.controller import AgentController
    from agent.mock_contracts import MockScenario
    from agent.mocks.judge import MockJudge
    from agent.mocks.trainer import MockTrainer
    from agent.persistent_controller import PersistentAgentController

    db = tmp_path / "dup_commit.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-dup-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    ctrl = AgentController(valid_agent_config, MockTrainer(), MockJudge())
    pctrl = PersistentAgentController(valid_agent_config, reg, ctrl)

    req1 = build_synthetic_experiment_request(
        campaign_id="camp-dup-01",
        run_id="run-01",
        experiment_id="exp-lower-01",
    )
    pctrl.execute(req1)

    # Duplicate exception commits durable duplicate record & event!
    req_dup = build_synthetic_experiment_request(
        campaign_id="camp-dup-01",
        run_id="run-01",
        experiment_id="exp-other-02",
    )
    with pytest.raises(DuplicateProposalError):
        reg.reserve_execution(req_dup, run_id="run-01")
    assert len(reg.list_duplicate_proposals("camp-dup-01")) == 1
    assert reg.get_budget_snapshot("camp-dup-01").total_reservations_used == 1

    # Case-variant experiment_id cannot coexist (and must fail cleanly without partial rows)
    from shared import ExperimentRequest

    case_req = ExperimentRequest.model_validate({
        **req1.model_dump(mode="json"),
        "experiment_id": "EXP-LOWER-01",
        "attempt": 2,
    })
    from agent.errors import IdentityCollisionError

    with pytest.raises(IdentityCollisionError):
        reg.reserve_execution(case_req, run_id="run-01")
