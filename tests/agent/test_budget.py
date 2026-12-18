"""Stage I3: Durable campaign execution budget boundary and streak policy tests."""

from __future__ import annotations

import pytest

from agent.controller import AgentController
from agent.errors import BudgetExhaustedError, DuplicateProposalError
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.persistent_controller import PersistentAgentController
from agent.registry import CampaignRegistry
from agent.registry_models import CampaignState
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def _setup_camp(tmp_path, valid_agent_config, name="budget.sqlite3"):
    db = tmp_path / name
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-budget-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    return db, reg


def _run_ok(reg, cfg, exp_id, model="logistic_regression", hp=None, attempt=1, scenario=MockScenario.PASS, run_id="run-01"):
    ctrl = AgentController(cfg, MockTrainer(scenario=scenario), MockJudge(scenario=MockScenario.PASS))
    pctrl = PersistentAgentController(cfg, reg, ctrl)
    req = build_synthetic_experiment_request(
        campaign_id="camp-budget-01",
        run_id=run_id,
        experiment_id=exp_id,
        attempt=attempt,
        model_type=model,
        hyperparameters=hp,
    )
    return pctrl.execute(req)


def test_dummy_baseline_and_12_optimized_and_2_retries_15_total_cap(tmp_path, valid_agent_config):
    db, reg = _setup_camp(tmp_path, valid_agent_config)

    # 1st dummy baseline accepted
    r0 = _run_ok(reg, valid_agent_config, "exp-base-01", model="dummy_prior")
    assert r0.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"

    # 2nd dummy baseline rejected (even with different experiment_id!)
    r0_dup = _run_ok(
        reg,
        valid_agent_config,
        "exp-base-02",
        model="dummy_prior",
    )
    # Note: identical signature triggers duplicate or baseline limit -> Trainer never called
    assert r0_dup.trainer_invocation_count == 0

    # Run 12 unique optimized experiments, with 2 retries (slots 13, 14) -> total = 1 + 12 + 2 = 15
    retry_used = 0
    for i in range(1, 13):
        scen = MockScenario.TRANSIENT_TRAINING_FAILURE if i in (1, 2) else MockScenario.PASS
        out = _run_ok(
            reg,
            valid_agent_config,
            f"exp-opt-{i:02d}",
            model="logistic_regression",
            hp={"C": 0.05 * i, "penalty": "l2", "class_weight": None},
            scenario=scen,
        )
        if i in (1, 2):
            assert out.execution_status.value == "TRAINER_FAILED"
            out_r = _run_ok(
                reg,
                valid_agent_config,
                f"exp-opt-{i:02d}",
                model="logistic_regression",
                hp={"C": 0.05 * i, "penalty": "l2", "class_weight": None},
                attempt=2,
                scenario=MockScenario.PASS,
            )
            assert out_r.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"
            retry_used += 1
        else:
            assert out.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"

    assert retry_used == 2
    snap = reg.get_budget_snapshot("camp-budget-01")
    assert snap.baseline_used == 1
    assert snap.optimized_used == 12
    assert snap.retries_used == 2
    assert snap.total_reservations_used == 15
    assert snap.total_reservations_remaining == 0
    assert snap.campaign_state == CampaignState.STOPPED_BUDGET

    # Reopen across restart: budget limits stay exhausted (never reset!)
    reg2 = CampaignRegistry(SqliteCampaignRegistry(db))
    reg2.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-budget-01",
        run_id="run-02",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    out_16 = _run_ok(
        reg2,
        valid_agent_config,
        "exp-opt-13",
        model="logistic_regression",
        hp={"C": 5.0, "penalty": "l2", "class_weight": None},
        run_id="run-02",
    )
    assert out_16.execution_status == "BUDGET_REJECTED"
    assert out_16.trainer_invocation_count == 0


def test_consecutive_3_failures_and_20th_duplicate_stop_policies(tmp_path, valid_agent_config):
    # Case 1: 3 consecutive terminal failures stop campaign; retry success resets streak
    db1, reg1 = _setup_camp(tmp_path, valid_agent_config, "streak.sqlite3")
    # Experiment 1 fails on attempt 1 (pending retry), succeeds on attempt 2 -> resets streak = 0!
    _run_ok(
        reg1, valid_agent_config, "exp-s1",
        hp={"C": 0.1, "penalty": "l2", "class_weight": None}, scenario=MockScenario.TRANSIENT_TRAINING_FAILURE,
    )
    _run_ok(
        reg1, valid_agent_config, "exp-s1", attempt=2,
        hp={"C": 0.1, "penalty": "l2", "class_weight": None}, scenario=MockScenario.PASS,
    )
    assert reg1.get_budget_snapshot("camp-budget-01").consecutive_failed_experiments == 0

    # Now 3 consecutive terminal failures (attempt 1 fail + attempt 2 fail counts as 1 terminal failed, or identity mismatch fail counts as non-retryable terminal fail!)
    for idx in range(2, 5):
        out = _run_ok(
            reg1, valid_agent_config, f"exp-s{idx}",
            hp={"C": 0.2 * idx, "penalty": "l2", "class_weight": None},
            scenario=MockScenario.INVALID_IDENTITY,
        )
        assert out.execution_status.value == "INVALID_TRAINER_RESPONSE"

    snap1 = reg1.get_budget_snapshot("camp-budget-01")
    assert snap1.consecutive_failed_experiments == 3
    assert snap1.campaign_state == CampaignState.STOPPED_CONSECUTIVE_FAILURES

    blocked = _run_ok(
        reg1, valid_agent_config, "exp-after-streak",
        hp={"C": 9.0, "penalty": "l2", "class_weight": None},
    )
    assert blocked.execution_status == "BUDGET_REJECTED"
    assert blocked.trainer_invocation_count == 0

    # Case 2: 20th duplicate records & sets STOPPED_DUPLICATES
    db2, reg2 = _setup_camp(tmp_path, valid_agent_config, "dups.sqlite3")
    _run_ok(
        reg2, valid_agent_config, "exp-orig",
        hp={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    for d in range(1, 20):
        dup_out = _run_ok(
            reg2, valid_agent_config, f"exp-dup-{d:02d}",
            hp={"C": 1.0, "penalty": "l2", "class_weight": None},
        )
        assert dup_out.execution_status == "DUPLICATE_REJECTED"
        assert dup_out.trainer_invocation_count == 0
        assert reg2.get_budget_snapshot("camp-budget-01").campaign_state == CampaignState.ACTIVE

    dup_20 = _run_ok(
        reg2, valid_agent_config, "exp-dup-20",
        hp={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    assert dup_20.execution_status == "DUPLICATE_REJECTED"
    assert dup_20.budget_snapshot is not None
    assert dup_20.budget_snapshot.duplicate_proposals == 20
    assert dup_20.budget_snapshot.campaign_state == CampaignState.STOPPED_DUPLICATES

    # New unique experiment is now rejected after 20th duplicate
    after_dup = _run_ok(
        reg2, valid_agent_config, "exp-fresh",
        hp={"C": 2.5, "penalty": "l2", "class_weight": None},
    )
    assert after_dup.execution_status == "BUDGET_REJECTED"
    assert after_dup.trainer_invocation_count == 0
