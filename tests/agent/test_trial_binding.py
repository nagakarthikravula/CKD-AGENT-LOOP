"""Phase 7 registry v1.0.0->v1.1.0 migration, 1-to-1 trial binding, and closure tests."""

from __future__ import annotations

import json
import sqlite3

import pytest

from agent.controller import AgentController
from agent.errors import PersistenceError
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.trainer import MockTrainer
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.study_manager import OptunaStudyManager, make_study_name
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import (
    REGISTRY_SCHEMA_VERSION,
    compute_immutable_campaign_policy_sha256,
)
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def test_v1_0_database_migrates_preserving_existing_phase5_records(tmp_path, valid_agent_config):
    db_path = tmp_path / "legacy_v1_0.sqlite3"
    conn = sqlite3.connect(str(db_path))
    policy_sha = compute_immutable_campaign_policy_sha256(
        valid_agent_config,
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    conn.executescript(
        f"""
        CREATE TABLE schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE campaigns (
            campaign_id TEXT PRIMARY KEY,
            campaign_id_casefold TEXT NOT NULL UNIQUE,
            execution_mode TEXT NOT NULL,
            config_snapshot_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL,
            dataset_version TEXT NOT NULL,
            dataset_fingerprint TEXT NOT NULL,
            split_manifest_id TEXT NOT NULL,
            evaluation_protocol_version TEXT NOT NULL,
            training_protocol_version TEXT NOT NULL,
            campaign_state TEXT NOT NULL,
            stop_reason TEXT,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE sessions (
            run_id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
            session_status TEXT NOT NULL,
            started_at_utc TEXT NOT NULL,
            ended_at_utc TEXT
        );
        CREATE TABLE logical_experiments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
            experiment_id TEXT NOT NULL,
            experiment_id_casefold TEXT NOT NULL,
            model_type TEXT NOT NULL,
            requested_hyperparameters_json TEXT NOT NULL,
            experiment_signature TEXT NOT NULL,
            category TEXT NOT NULL,
            logical_state TEXT NOT NULL,
            creation_order INTEGER NOT NULL,
            terminal_order INTEGER,
            created_at_utc TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL,
            UNIQUE(campaign_id, experiment_id),
            UNIQUE(campaign_id, experiment_id_casefold),
            UNIQUE(campaign_id, experiment_signature)
        );
        CREATE TABLE execution_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reservation_id TEXT NOT NULL UNIQUE,
            campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
            experiment_id TEXT NOT NULL,
            attempt INTEGER NOT NULL,
            run_id TEXT NOT NULL REFERENCES sessions(run_id),
            attempt_state TEXT NOT NULL,
            reserved_at_utc TEXT NOT NULL,
            started_at_utc TEXT,
            completed_at_utc TEXT,
            confirmed_invoked INTEGER NOT NULL DEFAULT 0,
            request_json TEXT NOT NULL,
            outcome_json TEXT,
            objective_value REAL,
            trainer_status TEXT,
            mock_judge_verdict TEXT,
            error_details_json TEXT,
            retry_classification TEXT NOT NULL,
            artifact_id TEXT,
            artifact_uri TEXT,
            provenance_sha256 TEXT,
            reconciliation_reason TEXT,
            UNIQUE(campaign_id, experiment_id, attempt)
        );
        CREATE TABLE events (
            event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
            experiment_id TEXT,
            attempt INTEGER,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );
        CREATE TABLE duplicate_proposals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id),
            experiment_id TEXT NOT NULL,
            attempt INTEGER NOT NULL,
            run_id TEXT NOT NULL REFERENCES sessions(run_id),
            proposal_signature TEXT NOT NULL,
            detected_at_utc TEXT NOT NULL
        );
        INSERT INTO schema_metadata VALUES ('schema_version', '1.0.0');
        INSERT INTO campaigns VALUES (
            'camp-legacy', 'camp-legacy', 'mock',
            '{json.dumps(valid_agent_config.model_dump(mode="json"))}',
            '{policy_sha}', 'V2', '{SYNTHETIC_DATASET_SHA256}', '{SYNTHETIC_SPLIT_MANIFEST_SHA256}',
            'v2-sgkf5-dev-1.0', 'v2-train-pipeline-1.0', 'ACTIVE', NULL,
            '2026-12-16T08:00:00+00:00', '2026-12-16T08:00:00+00:00'
        );
        INSERT INTO sessions VALUES ('run-old', 'camp-legacy', 'ACTIVE', '2026-12-16T08:00:00+00:00', NULL);
        INSERT INTO logical_experiments VALUES (
            1, 'camp-legacy', 'exp-old-01', 'exp-old-01', 'dummy_prior',
            '{json.dumps({"strategy": "prior"})}', '{"b"*64}',
            'BASELINE', 'SUCCEEDED', 1, 1,
            '2026-12-16T08:01:00+00:00', '2026-12-16T08:02:00+00:00'
        );
        """
    )
    conn.commit()
    conn.close()

    backend = SqliteCampaignRegistry(db_path)
    reg = CampaignRegistry(backend)
    reg.initialize_storage()

    camp = reg.get_campaign("camp-legacy")
    assert camp.campaign_id == "camp-legacy"
    assert camp.optimization_closed is False
    exps = reg.list_logical_experiments("camp-legacy")
    assert len(exps) == 1 and exps[0].experiment_id == "exp-old-01"
    with backend.read_connection() as rconn:
        ver = rconn.execute("SELECT value FROM schema_metadata WHERE key='schema_version';").fetchone()["value"]
        assert ver == REGISTRY_SCHEMA_VERSION


def test_unique_1_to_1_trial_binding_and_retry_reuse_and_closure(tmp_path, valid_agent_config):
    reg_db = tmp_path / "camp.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-bind-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(valid_agent_config, study_db, treg)
    planner = ExperimentPlanner(valid_agent_config, reg)

    # First run baseline with PASS trainer, then attempt 1 failure -> binding stays RETRY_PENDING
    pctrl_pass_base = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.PASS), judge=None),
    )
    drv_pass_base = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        planner=planner,
        persistent_controller=pctrl_pass_base,
        campaign_id="camp-bind-01",
        run_id="run-01",
    )
    r_base = drv_pass_base.run_step()  # dummy baseline (does NOT create Optuna trial)
    assert r_base.status == "BASELINE_COMPLETED"

    pctrl_fail = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.TRANSIENT_TRAINING_FAILURE), judge=None),
    )
    drv_fail = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        planner=planner,
        persistent_controller=pctrl_fail,
        campaign_id="camp-bind-01",
        run_id="run-01",
    )
    r_fail = drv_fail.run_step()  # trial 0 fails retryably -> kept open
    assert r_fail.status == "RETRY_PENDING"
    assert r_fail.optuna_trial_number == 0
    b0 = treg.get_binding_by_trial("camp-bind-01", 0)
    assert b0 is not None and b0.lifecycle_state == TrialLifecycleState.RETRY_PENDING

    # Unique violation if trying to bind same logical experiment to a second trial number
    study, _ = sm.load_existing_study("camp-bind-01")
    t_extra = sm.ask_trial(study)
    treg.record_asked_trial(
        campaign_id="camp-bind-01",
        study_name=make_study_name("camp-bind-01"),
        optuna_trial_number=t_extra.number,
        proposed_experiment_id="exp-dup-bind",
    )
    with pytest.raises(PersistenceError, match="uniqueness violation"):
        treg.update_binding(
            campaign_id="camp-bind-01",
            study_name=make_study_name("camp-bind-01"),
            optuna_trial_number=t_extra.number,
            bound_experiment_id=b0.bound_experiment_id,
            lifecycle_state=TrialLifecycleState.BOUND,
        )
    # Fail extra unreserved trial cleanly before retrying
    sm.tell_trial(study, t_extra.number, state="FAIL")
    treg.update_binding(
        campaign_id="camp-bind-01",
        study_name=make_study_name("camp-bind-01"),
        optuna_trial_number=t_extra.number,
        lifecycle_state=TrialLifecycleState.FAILED,
        intended_optuna_state="FAIL",
        told_optuna_state="FAIL",
    )

    # Now retry with passing Trainer -> reuses Optuna trial 0 without ask()!
    pctrl_ok = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, MockTrainer(scenario=MockScenario.PASS), judge=None),
    )
    drv_ok = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        planner=planner,
        persistent_controller=pctrl_ok,
        campaign_id="camp-bind-01",
        run_id="run-01",
    )
    trial_count_before = len(study.get_trials(deepcopy=False))
    r_retry = drv_ok.run_step()
    assert r_retry.status == "RETRY_COMPLETED"
    assert r_retry.optuna_trial_number == 0
    assert r_retry.attempt == 2
    assert r_retry.objective_value is not None
    assert len(study.get_trials(deepcopy=False)) == trial_count_before

    # Permanent closure blocks subsequent steps without asking new Optuna trials
    drv_ok.close_optimization_explicitly(reason="operator_freeze")
    r_after = drv_ok.run_step()
    assert r_after.status == "OPTIMIZATION_CLOSED"
    assert r_after.optimization_closed is True
    assert len(study.get_trials(deepcopy=False)) == trial_count_before
