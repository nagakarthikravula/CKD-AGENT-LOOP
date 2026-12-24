"""Stage I6: Crash recovery, unresolved-attempt blocking, and explicit reconciliation tests."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

from agent.errors import ReconciliationRequiredError, SequentialExecutionError
from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.registry import CampaignRegistry
from agent.registry_models import AttemptState, CampaignState, LogicalExperimentState
from agent.storage.sqlite_registry import SqliteCampaignRegistry


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_recovery_after_reserved_and_running_and_explicit_reconcile(tmp_path, valid_agent_config):
    db = tmp_path / "recovery.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-rec-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    req1 = build_synthetic_experiment_request(
        campaign_id="camp-rec-01",
        run_id="run-01",
        experiment_id="exp-rec-01",
    )
    res1 = reg.reserve_execution(req1, run_id="run-01")
    reg.claim_and_mark_running(res1.reservation_id, run_id="run-01")

    # Simulate process restart with new session run-02: MUST NOT auto-mark run-01 dead!
    reg2 = CampaignRegistry(SqliteCampaignRegistry(db))
    camp, _, assessment = reg2.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-rec-01",
        run_id="run-02",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    assert assessment.safe_to_execute_new_work is False
    assert assessment.requires_explicit_operator_recovery is True
    assert assessment.other_session_unresolved is True
    assert len(assessment.unresolved_attempts) == 1
    assert assessment.unresolved_attempts[0].attempt_state == AttemptState.RUNNING

    # Competing proposal blocked while unresolved
    req2 = build_synthetic_experiment_request(
        campaign_id="camp-rec-01",
        run_id="run-02",
        experiment_id="exp-rec-02",
        hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
    )
    with pytest.raises(SequentialExecutionError):
        reg2.reserve_execution(req2, run_id="run-02")

    # Explicit reconciliation requires confirm_prior_executor_inactive=True
    with pytest.raises(ReconciliationRequiredError):
        reg2.reconcile_unresolved_attempt(
            "camp-rec-01",
            res1.reservation_id,
            reason="Verified PID dead",
            confirm_prior_executor_inactive=False,
        )

    # Execute conservative reconciliation: marks INTERRUPTED, consumes budget (no refund!), no retry granted
    reconciled = reg2.reconcile_unresolved_attempt(
        "camp-rec-01",
        res1.reservation_id,
        reason="Operator confirmed run-01 exited unexpectedly before outcome commit.",
        confirm_prior_executor_inactive=True,
    )
    assert reconciled.attempt_state == AttemptState.INTERRUPTED
    snap = reg2.get_budget_snapshot("camp-rec-01")
    assert snap.total_reservations_used == 1
    assert snap.optimized_used == 1
    assert snap.consecutive_failed_experiments == 1

    # Repeated reconciliation rejected
    with pytest.raises(ReconciliationRequiredError):
        reg2.reconcile_unresolved_attempt(
            "camp-rec-01",
            res1.reservation_id,
            reason="Second attempt",
            confirm_prior_executor_inactive=True,
        )

    # Cannot automatically retry reconciled uncertain experiment
    with pytest.raises(Exception):
        reg2.reserve_execution(
            req1.model_copy(update={"attempt": 2, "run_id": "run-02"}),
            run_id="run-02",
        )

    # Subsequent distinct experiment succeeds now that reconciliation cleared active lock
    res2 = reg2.reserve_execution(req2, run_id="run-02")
    assert res2.attempt == 1


def test_subprocess_simulated_termination_leaves_recoverable_running_reservation(
    tmp_path, default_config_path, valid_agent_config
):
    db = tmp_path / "subproc_crash.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-sub-01",
        run_id="run-sub-1",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    child_code = (
        "import sys; "
        "from agent.mocks.trainer import build_synthetic_experiment_request; "
        "from agent.registry import CampaignRegistry; "
        "from agent.storage.sqlite_registry import SqliteCampaignRegistry; "
        f"reg = CampaignRegistry(SqliteCampaignRegistry(r'{db}')); "
        "req = build_synthetic_experiment_request(campaign_id='camp-sub-01', run_id='run-sub-1', experiment_id='exp-sub-01'); "
        "res = reg.reserve_execution(req, run_id='run-sub-1'); "
        "reg.claim_and_mark_running(res.reservation_id, run_id='run-sub-1'); "
        "sys.exit(99)"
    )
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", "-c", child_code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 99

    reg_restart = CampaignRegistry(SqliteCampaignRegistry(db))
    _, _, assess = reg_restart.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-sub-01",
        run_id="run-sub-2",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    assert assess.requires_explicit_operator_recovery is True
    assert assess.unresolved_attempts[0].attempt_state == AttemptState.RUNNING
