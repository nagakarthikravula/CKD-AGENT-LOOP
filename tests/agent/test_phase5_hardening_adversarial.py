"""M2-P5-003: Targeted adversarial persistence, budget, recovery, and retry-terminalization tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.controller import AgentController
from agent.errors import (
    BudgetExhaustedError,
    CampaignConfigurationMismatchError,
    PersistenceError,
    ReconciliationRequiredError,
    SequentialExecutionError,
)
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.persistent_controller import PersistentAgentController
from agent.registry import CampaignRegistry
from agent.registry_models import (
    AttemptState,
    CampaignState,
    LogicalExperimentState,
)
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import ErrorCode, ErrorStage, StructuredError


def _init(tmp_path, cfg, name="adv_p5.sqlite3", cid="camp-adv-01"):
    db = tmp_path / name
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    return db, reg


def test_final_remaining_reservation_contention(tmp_path, valid_agent_config):
    db, reg = _init(tmp_path, valid_agent_config, "final_slot.sqlite3")
    p_ok = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )
    p_ok.execute(
        build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id="exp-b1",
            model_type="dummy_prior",
        )
    )
    # 11 optimized + 2 retries -> 14 reservations used; 1 slot remaining (opt #12)
    for i in range(1, 12):
        scen = MockScenario.TRANSIENT_TRAINING_FAILURE if i in (1, 2) else MockScenario.PASS
        ctrl = AgentController(
            valid_agent_config,
            MockTrainer(scenario=scen),
            MockJudge(),
        )
        req = build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id=f"exp-o{i:02d}",
            model_type="logistic_regression",
            hyperparameters={"C": 0.05 * i, "penalty": "l2", "class_weight": None},
        )
        PersistentAgentController(valid_agent_config, reg, ctrl).execute(req)
        if i in (1, 2):
            p_ok.execute(req.model_copy(update={"attempt": 2}))

    assert reg.get_budget_snapshot("camp-adv-01").total_reservations_used == 14

    def _race_last(idx: int) -> bool:
        r_local = CampaignRegistry(SqliteCampaignRegistry(db))
        req_last = build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id=f"exp-race-{idx}",
            model_type="logistic_regression",
            hyperparameters={"C": 5.0 + idx, "penalty": "l2", "class_weight": None},
        )
        try:
            r_local.reserve_execution(req_last, run_id="run-01")
            return True
        except (SequentialExecutionError, BudgetExhaustedError):
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_race_last, range(4)))
    assert outcomes.count(True) == 1
    assert reg.get_budget_snapshot("camp-adv-01").total_reservations_used == 15


def test_retry_pending_terminalizes_when_retry_budget_exhausted(tmp_path, valid_agent_config):
    _, reg = _init(tmp_path, valid_agent_config, "retry_term_retries.sqlite3")
    p_fail = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.TRANSIENT_TRAINING_FAILURE), MockJudge()),
    )
    p_ok = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )

    # E1 enters RETRY_PENDING while retries remain
    req1 = build_synthetic_experiment_request(
        campaign_id="camp-adv-01",
        run_id="run-01",
        experiment_id="exp-e1",
        hyperparameters={"C": 0.1, "penalty": "l2", "class_weight": None},
    )
    p_fail.execute(req1)
    assert next(e for e in reg.list_logical_experiments("camp-adv-01") if e.experiment_id == "exp-e1").logical_state == LogicalExperimentState.RETRY_PENDING

    # E2 & E3 fail attempt 1 and consume both retries (retries_used == 2)
    for idx in (2, 3):
        r = build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id=f"exp-e{idx}",
            hyperparameters={"C": 0.2 * idx, "penalty": "l2", "class_weight": None},
        )
        p_fail.execute(r)
        p_ok.execute(r.model_copy(update={"attempt": 2}))

    assert reg.get_budget_snapshot("camp-adv-01").retries_remaining == 0
    exps = {e.experiment_id: e for e in reg.list_logical_experiments("camp-adv-01")}
    assert exps["exp-e1"].logical_state == LogicalExperimentState.FAILED
    assert exps["exp-e1"].terminal_order is not None
    assert not any(e.logical_state == LogicalExperimentState.RETRY_PENDING for e in exps.values())


def test_retry_pending_terminalizes_when_total_budget_exhausted(tmp_path, valid_agent_config):
    _, reg = _init(tmp_path, valid_agent_config, "retry_term_total.sqlite3")
    p_fail = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.TRANSIENT_TRAINING_FAILURE), MockJudge()),
    )
    p_ok = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )
    p_ok.execute(
        build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id="exp-b1",
            model_type="dummy_prior",
        )
    )  # 1
    # E1 fails (pos 2 -> RETRY_PENDING while retries=2); then E2..E12 succeed (pos 3..13)
    # Wait: use 12 optimized + 1 retry on E2 -> 15 total without exhausting retries before E2 retry!
    # E1 fail (#2, RETRY_PENDING), E2 fail (#3) + retry (#4, 1 retry left!), then E3..E12 + another opt?
    #Wait: max_optimized=12, baseline=1 => 13 slots + 1 retry on E2 = 14 slots! 1 slot left if E1 retries,
    # Wait: if all 15 slots are full (e.g. baseline 1 + opt 12 + retry E2 + retry E3 => retries also 0).
    # What if 11 optimized + baseline + retry E2 = 13, wait total=15 -> E1 fails at #15?
    # At slot 14, retries_remaining=1 and total_reservations_remaining=1 -> E13 fills slot 14 and FAILS:
    # WAIT: slot 14 fail still leaves slot 15. If instead E1 failed when total_remaining > 0 and THEN slot 15 completes!
    # Let's check: E1 fail (slot 2 -> RETRY_PENDING); E2 fail (slot 3) + retry (slot 4) => retries_remaining=1.
    # Now E3..E12 succeed (slots 5..14), leaving 1 total reservation and 1 retry, and then E13 isn't allowed (opt limit 12).
    # And if E1 failed on slot 15 via retry=2 already used -> retries_remaining == 0!
    # Verify BOTH direct failure with retries_remaining=0 AND pending-retry terminalization when budget hits STOPPED_BUDGET:
    req_e1 = build_synthetic_experiment_request(
        campaign_id="camp-adv-01",
        run_id="run-01",
        experiment_id="exp-e1",
        hyperparameters={"C": 0.1, "penalty": "l2", "class_weight": None},
    )
    p_fail.execute(req_e1)  # slot 2, opt 1 -> RETRY_PENDING
    req_e2 = build_synthetic_experiment_request(
        campaign_id="camp-adv-01",
        run_id="run-01",
        experiment_id="exp-e2",
        hyperparameters={"C": 0.2, "penalty": "l2", "class_weight": None},
    )
    p_fail.execute(req_e2)  # slot 3, opt 2
    p_ok.execute(req_e2.model_copy(update={"attempt": 2}))  # slot 4, retry 1
    for i in range(3, 13):
        p_ok.execute(
            build_synthetic_experiment_request(
                campaign_id="camp-adv-01",
                run_id="run-01",
                experiment_id=f"exp-o{i:02d}",
                hyperparameters={"C": 0.3 + 0.1 * i, "penalty": "l2", "class_weight": None},
            )
        )
    # 14 slots used, 1 retry remaining, 0 opt remaining -> retry E1 consumes slot 15 and fails -> must terminalize FAILED (never RETRY_PENDING)
    p_fail.execute(req_e1.model_copy(update={"attempt": 2}))
    snap = reg.get_budget_snapshot("camp-adv-01")
    assert snap.total_reservations_used == 15
    assert snap.campaign_state == CampaignState.STOPPED_BUDGET
    assert not any(
        e.logical_state == LogicalExperimentState.RETRY_PENDING
        for e in reg.list_logical_experiments("camp-adv-01")
    )


def test_twentieth_duplicate_stop_and_post_claim_restart_and_config_mismatch(
    tmp_path, valid_agent_config
):
    db, reg = _init(tmp_path, valid_agent_config, "adv_ops.sqlite3")

    # Config mismatch across resumed sessions rejected cleanly
    altered_cfg = valid_agent_config.model_copy(
        update={
            "resource_policy": valid_agent_config.resource_policy.model_copy(
                update={"runtime_n_jobs": 4}
            )
        }
    )
    with pytest.raises(CampaignConfigurationMismatchError):
        reg.open_campaign_session(
            altered_cfg,
            campaign_id="camp-adv-01",
            run_id="run-02",
            dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )

    # Restart after reservation + claim (before Trainer invocation) blocks new work and preserves slot on reconcile
    req = build_synthetic_experiment_request(
        campaign_id="camp-adv-01",
        run_id="run-01",
        experiment_id="exp-claimed",
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    res = reg.reserve_execution(req, run_id="run-01")
    reg.claim_and_mark_running(res.reservation_id, run_id="run-01")

    # Attempted repeated invocation using same reservation rejected
    with pytest.raises(SequentialExecutionError):
        reg.claim_and_mark_running(res.reservation_id, run_id="run-01")

    reg2 = CampaignRegistry(SqliteCampaignRegistry(db))
    _, _, assess = reg2.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-adv-01",
        run_id="run-02",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    assert assess.requires_explicit_operator_recovery is True
    assert assess.safe_to_execute_new_work is False
    with pytest.raises(SequentialExecutionError):
        reg2.reserve_execution(
            build_synthetic_experiment_request(
                campaign_id="camp-adv-01",
                run_id="run-02",
                experiment_id="exp-next",
                hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
            ),
            run_id="run-02",
        )

    # Operator reconciles -> INTERRUPTED, NOT refunded (total_reservations_used still 1)
    att = reg2.reconcile_unresolved_attempt(
        "camp-adv-01",
        res.reservation_id,
        reason="Confirmed worker stopped before Trainer invocation",
        confirm_prior_executor_inactive=True,
    )
    assert att.attempt_state == AttemptState.INTERRUPTED
    assert reg2.get_budget_snapshot("camp-adv-01").total_reservations_used == 1

    # Seed one completed experiment and hit 20th duplicate -> STOPPED_DUPLICATES
    p_ok = PersistentAgentController(
        valid_agent_config,
        reg2,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )
    p_ok.execute(
        build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-02",
            experiment_id="exp-ok-seed",
            hyperparameters={"C": 1.5, "penalty": "l2", "class_weight": None},
        )
    )
    for d in range(1, 21):
        out_d = p_ok.execute(
            build_synthetic_experiment_request(
                campaign_id="camp-adv-01",
                run_id="run-02",
                experiment_id=f"exp-dup-{d:02d}",
                hyperparameters={"C": 1.5, "penalty": "l2", "class_weight": None},
            )
        )
        assert out_d.execution_status == "DUPLICATE_REJECTED"
    assert reg2.get_budget_snapshot("camp-adv-01").campaign_state == CampaignState.STOPPED_DUPLICATES


def test_post_trainer_persistence_failure_marks_reconciliation_required(tmp_path, valid_agent_config):
    _, reg = _init(tmp_path, valid_agent_config, "post_fail.sqlite3")
    pctrl = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )
    orig = reg.record_execution_outcome

    def _boom(*args, **kwargs):
        raise PersistenceError("Simulated disk error after Trainer finished")

    reg.record_execution_outcome = _boom  # type: ignore[method-assign]
    out = pctrl.execute(
        build_synthetic_experiment_request(
            campaign_id="camp-adv-01",
            run_id="run-01",
            experiment_id="exp-post-boom",
            hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
        )
    )
    reg.record_execution_outcome = orig  # type: ignore[method-assign]

    assert out.execution_status == "PERSISTENCE_FAILED"
    assert out.reconciliation_required is True
    assert reg.get_budget_snapshot("camp-adv-01").campaign_state == CampaignState.BLOCKED_RECONCILIATION
    with pytest.raises(ReconciliationRequiredError):
        reg.reserve_execution(
            build_synthetic_experiment_request(
                campaign_id="camp-adv-01",
                run_id="run-01",
                experiment_id="exp-after-boom",
                hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
            ),
            run_id="run-01",
        )
