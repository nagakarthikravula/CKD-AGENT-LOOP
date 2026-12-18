"""Phase 7 crash windows, orphaned trials, pending-tell recovery, and subprocess interruption tests."""

from __future__ import annotations

import os
import subprocess
import sys

from optuna.trial import TrialState
import pytest

from agent.controller import AgentController
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import MockTrainer
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import reconcile_campaign_and_study
from agent.optimization.study_manager import OptunaStudyManager, make_study_name
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import AttemptState
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def _setup(tmp_path, cfg, cid="camp-rec-01", name="rec"):
    reg_db = tmp_path / f"{name}_camp.sqlite3"
    study_db = tmp_path / f"{name}_study.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(cfg, study_db, treg)
    planner = ExperimentPlanner(cfg, reg)
    return reg_db, study_db, reg, treg, sm, planner


def test_orphaned_running_trial_and_pre_reservation_interruption_failed_safely(
    tmp_path, valid_agent_config
):
    _, _, reg, treg, sm, _ = _setup(tmp_path, valid_agent_config, name="orphan")
    study, _ = sm.ensure_study_initialized("camp-rec-01")
    study_name = make_study_name("camp-rec-01")

    # Trial 0: pure orphaned ask (never even wrote optuna_trial_bindings)
    t_orphan = sm.ask_trial(study)
    assert t_orphan.number == 0

    # Trial 1: wrote ASKED binding but crashed BEFORE reservation
    t_pre = sm.ask_trial(study)
    assert t_pre.number == 1
    treg.record_asked_trial(
        campaign_id="camp-rec-01",
        study_name=study_name,
        optuna_trial_number=1,
        proposed_experiment_id="exp-opt-pre-crash",
    )

    rep = reconcile_campaign_and_study(
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        campaign_id="camp-rec-01",
        current_run_id="run-02",
    )
    assert rep.orphaned_trials_failed == 1
    assert rep.pre_reservation_trials_failed == 1
    assert rep.reconciliation_required is False
    assert rep.safe_to_continue is True

    assert sm.get_trial(study, 0).state == TrialState.FAIL
    assert sm.get_trial(study, 1).state == TrialState.FAIL
    assert treg.get_binding_by_trial("camp-rec-01", 0).lifecycle_state == TrialLifecycleState.FAILED
    assert treg.get_binding_by_trial("camp-rec-01", 1).lifecycle_state == TrialLifecycleState.FAILED
    # Zero training slots consumed
    assert reg.get_budget_snapshot("camp-rec-01").total_reservations_used == 0


def test_pending_tell_recovery_without_retraining_and_idempotent_sync_and_conflict(
    tmp_path, valid_agent_config
):
    class _CountingTrainer:
        def __init__(self):
            self.calls = 0
            self.inner = MockTrainer(scenario=MockScenario.PASS)

        def train_candidate(self, req):
            self.calls += 1
            return self.inner.train_candidate(req)

        def get_last_provenance(self, req):
            return self.inner.get_last_provenance(req)

    reg_db, study_db, reg, treg, sm, planner = _setup(tmp_path, valid_agent_config, name="tellrec")
    study, _ = sm.ensure_study_initialized("camp-rec-01")
    study_name = make_study_name("camp-rec-01")

    trainer = _CountingTrainer()
    pctrl = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, trainer, judge=None),
    )

    # Execute candidate 0 cleanly through PersistentAgentController and leave binding in TELL_PENDING
    t0 = sm.ask_trial(study)
    treg.record_asked_trial(
        campaign_id="camp-rec-01",
        study_name=study_name,
        optuna_trial_number=t0.number,
        proposed_experiment_id="exp-opt-lr-t0000",
    )
    _, req = planner.plan_optimized_proposal(
        campaign_id="camp-rec-01",
        run_id="run-01",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
        optuna_trial_number=t0.number,
    )
    out = pctrl.execute(req, skip_mock_judge=True)
    assert trainer.calls == 1
    assert out.objective_value is not None

    treg.update_binding(
        campaign_id="camp-rec-01",
        study_name=study_name,
        optuna_trial_number=t0.number,
        bound_experiment_id=req.experiment_id,
        last_reservation_id=out.reservation_id,
        lifecycle_state=TrialLifecycleState.TELL_PENDING,
        intended_optuna_state="COMPLETE",
        intended_objective_value=out.objective_value,
    )

    # Crash simulated right before study.tell(); reconcile in restarted process WITHOUT invoking Trainer!
    rep = reconcile_campaign_and_study(
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        campaign_id="camp-rec-01",
        current_run_id="run-02",
    )
    assert rep.pending_tells_synced == 1
    assert rep.safe_to_continue is True
    assert trainer.calls == 1  # Never retrained!
    assert sm.get_trial(study, 0).state == TrialState.COMPLETE
    assert sm.get_trial(study, 0).value == pytest.approx(out.objective_value, abs=1e-12)
    assert treg.get_binding_by_trial("camp-rec-01", 0).lifecycle_state == TrialLifecycleState.TOLD

    # Idempotent sync if crashed AFTER study.tell() but BEFORE binding updated to TOLD
    treg.update_binding(
        campaign_id="camp-rec-01",
        study_name=study_name,
        optuna_trial_number=0,
        lifecycle_state=TrialLifecycleState.TELL_PENDING,
    )
    rep_idem = reconcile_campaign_and_study(
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        campaign_id="camp-rec-01",
        current_run_id="run-03",
    )
    assert rep_idem.pending_tells_synced == 1
    assert rep_idem.safe_to_continue is True
    assert treg.get_binding_by_trial("camp-rec-01", 0).lifecycle_state == TrialLifecycleState.TOLD

    # Conflicting Optuna value fails closed cleanly
    treg.update_binding(
        campaign_id="camp-rec-01",
        study_name=study_name,
        optuna_trial_number=0,
        lifecycle_state=TrialLifecycleState.TELL_PENDING,
        intended_objective_value=0.123456,
    )
    rep_conflict = reconcile_campaign_and_study(
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        campaign_id="camp-rec-01",
        current_run_id="run-04",
    )
    assert rep_conflict.reconciliation_required is True
    assert rep_conflict.safe_to_continue is False
    assert treg.get_binding_by_trial("camp-rec-01", 0).lifecycle_state == TrialLifecycleState.RECONCILIATION_REQUIRED


def test_real_subprocess_crash_mid_execution_blocks_until_reconciled(tmp_path, valid_agent_config):
    reg_db, study_db, reg, treg, sm, planner = _setup(tmp_path, valid_agent_config, name="subkill")
    study, _ = sm.ensure_study_initialized("camp-rec-01")
    study_name = make_study_name("camp-rec-01")

    script = f"""
import sys, time
sys.path.insert(0, r'C:\\Projects\\CKD-AGENT-LOOP')
from pathlib import Path
from agent.config import load_agent_config
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256, SYNTHETIC_SPLIT_MANIFEST_SHA256
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry

cfg = load_agent_config(r'C:\\Projects\\CKD-AGENT-LOOP\\configs\\agent_config.yaml')
reg = CampaignRegistry(SqliteCampaignRegistry(Path(r'{reg_db}')))
treg = OptunaTrialRegistry(reg)
sm = OptunaStudyManager(cfg, Path(r'{study_db}'), treg)
planner = ExperimentPlanner(cfg, reg)
study, _ = sm.ensure_study_initialized('camp-rec-01')
trial = sm.ask_trial(study)
treg.record_asked_trial(campaign_id='camp-rec-01', study_name='{study_name}', optuna_trial_number=trial.number, proposed_experiment_id='exp-opt-lr-t0000')
_, req = planner.plan_optimized_proposal(campaign_id='camp-rec-01', run_id='run-01', model_type='logistic_regression', hyperparameters={{'C': 1.0, 'penalty': 'l2', 'class_weight': None}}, optuna_trial_number=trial.number)
res = reg.reserve_execution(req, run_id='run-01')
reg.claim_and_mark_running(res.reservation_id, run_id='run-01')
treg.update_binding(campaign_id='camp-rec-01', study_name='{study_name}', optuna_trial_number=trial.number, bound_experiment_id=req.experiment_id, last_reservation_id=res.reservation_id, lifecycle_state=TrialLifecycleState.EXECUTION_RESERVED)
print('READY_TO_CRASH', flush=True)
time.sleep(10)
"""
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    line = proc.stdout.readline().strip() if proc.stdout else ""
    assert line == "READY_TO_CRASH"
    proc.terminate()
    proc.wait(timeout=5)

    # New restarted session must NOT auto-retrain and MUST block optimization until explicitly reconciled
    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    treg2 = OptunaTrialRegistry(reg2)
    sm2 = OptunaStudyManager(valid_agent_config, study_db, treg2)
    reg2.open_campaign_session(
        valid_agent_config,
        campaign_id="camp-rec-01",
        run_id="run-02",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    drv2 = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg2,
        trial_registry=treg2,
        study_manager=sm2,
        planner=ExperimentPlanner(valid_agent_config, reg2),
        persistent_controller=PersistentAgentController(
            valid_agent_config,
            reg2,
            AgentController(valid_agent_config, MockTrainer(), judge=None),
        ),
        campaign_id="camp-rec-01",
        run_id="run-02",
    )
    blocked = drv2.run_step()
    assert blocked.status == "RECONCILIATION_REQUIRED"
    assert blocked.reconciliation_required is True
    assert blocked.trainer_invocation_count == 0

    unresolved = reg2.list_unresolved_attempts("camp-rec-01")
    assert len(unresolved) == 1
    assert reg2.get_budget_snapshot("camp-rec-01").total_reservations_used == 1

    # Explicit operator reconciliation abandons reservation WITHOUT refunding slot and unblocks
    att = reg2.reconcile_unresolved_attempt(
        "camp-rec-01",
        unresolved[0].reservation_id,
        reason="Confirmed subprocess terminated cleanly",
        confirm_prior_executor_inactive=True,
    )
    assert att.attempt_state == AttemptState.INTERRUPTED
    assert reg2.get_budget_snapshot("camp-rec-01").total_reservations_used == 1

    rep_after = reconcile_campaign_and_study(
        campaign_registry=reg2,
        trial_registry=treg2,
        study_manager=sm2,
        campaign_id="camp-rec-01",
        current_run_id="run-02",
    )
    assert rep_after.safe_to_continue is True
    assert sm2.get_trial(sm2.load_existing_study("camp-rec-01")[0], 0).state == TrialState.FAIL
