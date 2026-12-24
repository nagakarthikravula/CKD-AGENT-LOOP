"""Stage I4: Multi-process & concurrent SQLite transaction/reservation contention tests."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3

import pytest

from agent.config import load_agent_config
from agent.errors import (
    BudgetExhaustedError,
    DuplicateProposalError,
    IdentityCollisionError,
    PersistenceError,
    SequentialExecutionError,
)
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"


def _subproc_worker_reserve(args: tuple[str, str, str, float]) -> str:
    db_str, camp_id, exp_id, c_val = args
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    cfg = load_agent_config(CONFIG_PATH)
    reg = CampaignRegistry(SqliteCampaignRegistry(Path(db_str), busy_timeout_ms=5000))
    run_id = f"run-worker-{exp_id}"
    try:
        reg.open_campaign_session(
            cfg,
            campaign_id=camp_id,
            run_id=run_id,
            dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
            split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
        )
        req = build_synthetic_experiment_request(
            campaign_id=camp_id,
            run_id=run_id,
            experiment_id=exp_id,
            hyperparameters={"C": c_val, "penalty": "l2", "class_weight": None},
        )
        res = reg.reserve_execution(req, run_id=run_id)
        return f"RESERVED:{res.reservation_id}"
    except Exception as exc:
        return f"REJECTED:{type(exc).__name__}"


def test_multiprocess_concurrent_reservations_enforce_single_active_slot(
    tmp_path, valid_agent_config
):
    db = tmp_path / "mp_reserve.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-mp-01",
        run_id="run-main",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    tasks = [
        (str(db), "camp-mp-01", f"exp-w-{idx:02d}", 0.5 + idx * 0.25)
        for idx in range(4)
    ]
    with ProcessPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_subproc_worker_reserve, tasks, timeout=30))

    reserved = [o for o in outcomes if o.startswith("RESERVED:")]
    rejected = [o for o in outcomes if o.startswith("REJECTED:")]
    assert len(reserved) == 1
    assert len(rejected) == 3
    assert len(reg.list_unresolved_attempts("camp-mp-01")) == 1
    assert len(reg.list_logical_experiments("camp-mp-01")) == 1


def test_concurrent_claim_same_reservation_and_case_variants(
    tmp_path, valid_agent_config
):
    db = tmp_path / "claim_race.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-race-01",
        run_id="run-main",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    req = build_synthetic_experiment_request(
        campaign_id="camp-race-01",
        run_id="run-main",
        experiment_id="exp-race-01",
    )
    res = reg.reserve_execution(req, run_id="run-main")

    def _claim(_idx: int) -> str:
        local_reg = CampaignRegistry(SqliteCampaignRegistry(db, busy_timeout_ms=5000))
        try:
            att = local_reg.claim_and_mark_running(res.reservation_id, run_id="run-main")
            return f"CLAIMED:{att.reservation_id}"
        except Exception as exc:
            return f"REJECTED:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        claim_results = list(pool.map(_claim, range(4), timeout=15))
    assert sum(1 for r in claim_results if r.startswith("CLAIMED:")) == 1
    assert sum(1 for r in claim_results if r.startswith("REJECTED:")) == 3


def test_concurrent_duplicate_and_final_budget_slot_contention(
    tmp_path, valid_agent_config
):
    from agent.controller import AgentController
    from agent.mocks.judge import MockJudge
    from agent.mocks.trainer import MockTrainer
    from agent.persistent_controller import PersistentAgentController

    db = tmp_path / "slot_race.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-slot-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    pctrl = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(), MockJudge()),
    )

    # Complete 11 of 12 optimized experiments so only 1 optimized slot remains
    for i in range(1, 12):
        r = build_synthetic_experiment_request(
            campaign_id="camp-slot-01",
            run_id="run-01",
            experiment_id=f"exp-fill-{i:02d}",
            hyperparameters={"C": 0.1 * i, "penalty": "l2", "class_weight": None},
        )
        assert pctrl.execute(r).execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"

    # Contend on the 12th (final) optimized slot across 3 threads
    def _try_last(idx: int) -> str:
        local_reg = CampaignRegistry(SqliteCampaignRegistry(db, busy_timeout_ms=5000))
        local_ctrl = AgentController(valid_agent_config, MockTrainer(), MockJudge())
        local_pctrl = PersistentAgentController(valid_agent_config, local_reg, local_ctrl)
        req_last = build_synthetic_experiment_request(
            campaign_id="camp-slot-01",
            run_id="run-01",
            experiment_id=f"exp-last-{idx}",
            hyperparameters={"C": 5.0 + idx * 0.5, "penalty": "l2", "class_weight": None},
        )
        out = local_pctrl.execute(req_last)
        return str(
            out.execution_status.value
            if hasattr(out.execution_status, "value")
            else out.execution_status
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        statuses = list(pool.map(_try_last, range(3), timeout=20))

    assert statuses.count("SYNTHETIC_EVALUATION_COMPLETED") == 1
    assert reg.get_budget_snapshot("camp-slot-01").optimized_used == 12
    assert reg.get_budget_snapshot("camp-slot-01").optimized_remaining == 0

    # Database lock check: hold an external write transaction, confirm busy_timeout raises PersistenceError cleanly
    lock_conn = sqlite3.connect(str(db), isolation_level=None)
    lock_conn.execute("BEGIN IMMEDIATE;")
    try:
        short_reg = CampaignRegistry(SqliteCampaignRegistry(db, busy_timeout_ms=100))
        req_locked = build_synthetic_experiment_request(
            campaign_id="camp-slot-01",
            run_id="run-01",
            experiment_id="exp-locked-01",
        )
        with pytest.raises(PersistenceError):
            short_reg.reserve_execution(req_locked, run_id="run-01")
    finally:
        lock_conn.execute("ROLLBACK;")
        lock_conn.close()
