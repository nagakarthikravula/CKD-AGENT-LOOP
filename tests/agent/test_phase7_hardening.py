"""Phase 7 targeted hardening verification tests (M2-P7-001 through M2-P7-006)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import optuna
import pytest

from agent.budget import APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES, classify_prior_attempt_for_retry
from agent.controller import AgentController
from agent.errors import (
    BudgetExhaustedError,
    ClockAnomalyError,
    ControllerOwnershipError,
    PersistenceError,
)
from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    MockScenario,
    SyntheticRuntimeFacts,
)
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import reconcile_campaign_and_study
from agent.optimization.study_manager import OptunaStudyManager, _startup_key, make_study_name
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import (
    AttemptState,
    ExecutionAttemptRecord,
    LogicalExperimentState,
    REGISTRY_SCHEMA_VERSION,
    RetryClassification,
)
from agent.search_space import STARTUP_TRIAL_CONFIGS, canonical_to_optuna_params
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import ErrorCode, ErrorStage, StructuredError


def _new_campaign(tmp_path: Path, cfg, *, cid: str = "camp-p7-hard-001"):
    backend = SqliteCampaignRegistry(tmp_path / "registry.sqlite3")
    reg = CampaignRegistry(backend)
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-p7-init-001",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    return backend, reg


# ---------------------------------------------------------------------------
# M2-P7-001: Startup trial enqueue crash consistency
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pre_crash_enqueued", [0, 1, 2, 3])
def test_m2_p7_001_startup_crash_recovery_all_windows(
    tmp_path: Path, valid_agent_config, pre_crash_enqueued: int
) -> None:
    cid = f"camp-p7-start-{pre_crash_enqueued}"
    _, reg = _new_campaign(tmp_path, valid_agent_config, cid=cid)
    trial_reg = OptunaTrialRegistry(reg)
    study_db = tmp_path / "study.sqlite3"
    mgr = OptunaStudyManager(valid_agent_config, study_db, trial_reg)
    try:
        study_name = make_study_name(cid)
        if pre_crash_enqueued > 0:
            # Simulate partial crash AFTER optuna_studies row creation & partial enqueue,
            # BEFORE startup_enqueued=True was persisted
            from agent.search_space import compute_search_space_digest

            digest = compute_search_space_digest(
                supported_models=valid_agent_config.optimization.supported_optimization_models
            )
            trial_reg.register_or_verify_study(
                campaign_id=cid,
                study_name=study_name,
                sampler_seed=valid_agent_config.optimization.sampler_seed,
                startup_trials=valid_agent_config.optimization.startup_trials,
                search_space_digest=digest,
            )
            raw_study = optuna.create_study(
                study_name=study_name,
                storage=f"sqlite:///{study_db.as_posix()}",
                direction="maximize",
                load_if_exists=True,
            )
            raw_study.set_user_attr("campaign_id", cid)
            raw_study.set_user_attr("objective", valid_agent_config.optimization.objective)
            raw_study.set_user_attr("sampler", "TPESampler")
            raw_study.set_user_attr("sampler_seed", valid_agent_config.optimization.sampler_seed)
            raw_study.set_user_attr("startup_trials", valid_agent_config.optimization.startup_trials)
            raw_study.set_user_attr("search_space_digest", digest)
            for idx in range(pre_crash_enqueued):
                mtype, hp = STARTUP_TRIAL_CONFIGS[idx]
                op_params = canonical_to_optuna_params(mtype, hp)
                raw_study.enqueue_trial(
                    op_params,
                    user_attrs={
                        "startup_coverage": True,
                        "startup_key": _startup_key(mtype),
                        "family": mtype,
                    },
                )

        study, rec = mgr.ensure_study_initialized(cid)
        assert rec.startup_enqueued is True
        trials = study.get_trials(deepcopy=False)
        assert len(trials) == len(STARTUP_TRIAL_CONFIGS)
        keys = [t.user_attrs.get("startup_key") for t in trials]
        assert len(set(keys)) == len(STARTUP_TRIAL_CONFIGS)
        # Re-calling after acknowledgement remains idempotent
        study_again, _ = mgr.ensure_study_initialized(cid)
        assert len(study_again.get_trials(deepcopy=False)) == len(STARTUP_TRIAL_CONFIGS)
    finally:
        mgr.close()


def test_m2_p7_001_conflicting_or_missing_startup_blocks_optimization(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p7-start-conflict"
    _, reg = _new_campaign(tmp_path, valid_agent_config, cid=cid)
    trial_reg = OptunaTrialRegistry(reg)
    study_db = tmp_path / "study.sqlite3"
    mgr = OptunaStudyManager(valid_agent_config, study_db, trial_reg)
    try:
        study, _ = mgr.ensure_study_initialized(cid)
        mgr.close()
        # Simulate tampered Optuna study where startup_enqueued=True but conflicting startup params exist
        raw_study = optuna.load_study(
            study_name=make_study_name(cid),
            storage=f"sqlite:///{study_db.as_posix()}",
        )
        raw_study.enqueue_trial(
            {"model_type": "logistic_regression", "lr_C": 999.0},
            user_attrs={
                "startup_coverage": True,
                "startup_key": _startup_key("logistic_regression"),
                "family": "logistic_regression",
            },
        )
        mgr2 = OptunaStudyManager(valid_agent_config, study_db, trial_reg)
        try:
            with pytest.raises((PersistenceError, Exception), match="Conflicting"):
                mgr2.ensure_study_initialized(cid)
        finally:
            mgr2.close()
    finally:
        mgr.close()


# ---------------------------------------------------------------------------
# M2-P7-002: Concurrent optimizer protection, fencing, and real subprocess race
# ---------------------------------------------------------------------------


def test_m2_p7_002_lease_ownership_and_stale_fencing_rejection(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p7-lease-001"
    _, reg = _new_campaign(tmp_path, valid_agent_config, cid=cid)
    lease1 = reg.acquire_controller_lease(cid, run_id="run-worker-1", owner_token="owner-1")
    assert lease1.fencing_token == 1

    # Competing controller process must be rejected while lease1 is active
    with pytest.raises(ControllerOwnershipError):
        reg.acquire_controller_lease(cid, run_id="run-worker-2", owner_token="owner-2")

    reg.release_controller_lease(cid, owner_token="owner-1", fencing_token=lease1.fencing_token)
    lease2 = reg.acquire_controller_lease(cid, run_id="run-worker-2", owner_token="owner-2")
    assert lease2.fencing_token == 2

    # Stale owner/fencing token rejected loudly
    with pytest.raises(ControllerOwnershipError):
        reg.verify_controller_lease(cid, owner_token="owner-1", fencing_token=lease1.fencing_token)
    reg.release_controller_lease(cid, owner_token="owner-2", fencing_token=lease2.fencing_token)


def test_m2_p7_002_real_subprocess_concurrent_optimizer_race(
    tmp_path: Path, default_config_path: Path
) -> None:
    cid = "camp-p7-proc-race"
    reg_db = tmp_path / "registry.sqlite3"
    study_db = tmp_path / "study.sqlite3"

    # Initialize campaign via CLI subprocess first
    repo_root = Path(__file__).resolve().parents[2]
    env_cmd = [
        sys.executable,
        "-B",
        "-m",
        "scripts.run_autonomous_agent",
        "init",
        "--config",
        str(default_config_path),
        "--campaign",
        cid,
        "--registry-db",
        str(reg_db),
        "--study-db",
        str(study_db),
        "--run-id",
        "run-init",
    ]
    init_proc = subprocess.run(env_cmd, cwd=repo_root, capture_output=True, text=True, check=True)
    assert init_proc.returncode == 0

    # Spawn two concurrent `run` subprocesses racing on the exact same campaign databases
    p1 = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.run_autonomous_agent",
            "run",
            "--config",
            str(default_config_path),
            "--campaign",
            cid,
            "--registry-db",
            str(reg_db),
            "--study-db",
            str(study_db),
            "--run-id",
            "run-racer-a",
            "--max-steps",
            "4",
        ],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p2 = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.run_autonomous_agent",
            "run",
            "--config",
            str(default_config_path),
            "--campaign",
            cid,
            "--registry-db",
            str(reg_db),
            "--study-db",
            str(study_db),
            "--run-id",
            "run-racer-b",
            "--max-steps",
            "4",
        ],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _, err1 = p1.communicate(timeout=90)
    _, err2 = p2.communicate(timeout=90)

    codes = sorted([p1.returncode, p2.returncode])
    # Conservative exclusion: either one wins cleanly (0) and the racer hits lease contention (2)
    # or both run sequentially after lease release (0, 0) WITHOUT budget cap / trial corruption.
    assert set(codes).issubset({0, 2}), f"Unexpected subprocess codes: {(p1.returncode, p2.returncode, err1, err2)}"

    backend = SqliteCampaignRegistry(reg_db)
    reg = CampaignRegistry(backend)
    snap = reg.get_budget_snapshot(cid)
    assert snap.total_reservations_used <= 15
    assert snap.baseline_used <= 1
    assert snap.unresolved_attempts_count == 0


# ---------------------------------------------------------------------------
# M2-P7-003: Closure and pending-work consistency
# ---------------------------------------------------------------------------


def test_m2_p7_003_closure_terminalizes_retry_pending_and_blocks_new_work(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p7-close-pending"
    backend, reg = _new_campaign(tmp_path, valid_agent_config, cid=cid)
    reg.open_campaign_session(
        valid_agent_config,
        campaign_id=cid,
        run_id="run-close-test",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    trial_reg = OptunaTrialRegistry(reg)
    facts = SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs)
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.TRANSIENT_TRAINING_FAILURE)
    ctrl = AgentController(valid_agent_config, trainer, judge=None, runtime_facts=facts)
    pctrl = PersistentAgentController(valid_agent_config, reg, ctrl)
    mgr = OptunaStudyManager(valid_agent_config, tmp_path / "study.sqlite3", trial_reg)
    planner = ExperimentPlanner(valid_agent_config, reg, runtime_facts=facts)
    driver = MockOptimizationDriver(
        config=valid_agent_config,
        campaign_registry=reg,
        trial_registry=trial_reg,
        study_manager=mgr,
        planner=planner,
        persistent_controller=pctrl,
        campaign_id=cid,
        run_id="run-close-test",
    )
    try:
        # Execute passing baseline first using PASS trainer then transient failing trial
        driver.persistent_controller.controller.trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
        s0 = driver.run_step()
        assert s0.status == "BASELINE_COMPLETED", f"s0={s0}, attempts={reg.list_execution_attempts(cid)}"

        driver.persistent_controller.controller.trainer = trainer
        s1 = driver.run_step()
        assert s1.status == "RETRY_PENDING"
        assert s1.experiment_id is not None

        # Permanently close optimization while experiment is RETRY_PENDING
        trial_reg.close_optimization(cid, reason="Operator closed during retry pending")

        exps = reg.list_logical_experiments(cid)
        exp = next(e for e in exps if e.experiment_id == s1.experiment_id)
        assert exp.logical_state == LogicalExperimentState.FAILED

        binding = trial_reg.get_binding_by_experiment(cid, s1.experiment_id)
        assert binding is not None
        assert binding.lifecycle_state == TrialLifecycleState.TELL_PENDING
        assert binding.intended_optuna_state == "FAIL"

        # New attempt / retry reservation must be rejected after permanent closure
        retry_req = build_synthetic_experiment_request(
            campaign_id=cid,
            run_id="run-close-test",
            experiment_id=s1.experiment_id,
            attempt=2,
            model_type=exp.model_type,
            hyperparameters=exp.requested_hyperparameters,
        )
        with pytest.raises(BudgetExhaustedError, match="closed"):
            reg.reserve_execution(retry_req)

        # Reconciling tells syncs FAIL cleanly to Optuna without retraining
        rec = reconcile_campaign_and_study(
            campaign_registry=reg,
            trial_registry=trial_reg,
            study_manager=mgr,
            campaign_id=cid,
            current_run_id="run-close-test",
        )
        assert rec.pending_tells_synced == 1
        binding_after = trial_reg.get_binding_by_experiment(cid, s1.experiment_id)
        assert binding_after is not None
        assert binding_after.lifecycle_state == TrialLifecycleState.TOLD
        assert binding_after.told_optuna_state == "FAIL"
    finally:
        mgr.close()


# ---------------------------------------------------------------------------
# M2-P7-004: Registry migration v1.0.0 / v1.1.0 -> v1.2.0 and rollback
# ---------------------------------------------------------------------------


def test_m2_p7_004_v1_1_migration_preserves_data_and_rolls_back_on_error(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_v11.sqlite3"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_metadata(key, value) VALUES ('schema_version', '1.1.0');
            CREATE TABLE campaigns (
                campaign_id TEXT PRIMARY KEY,
                campaign_id_casefold TEXT NOT NULL UNIQUE,
                execution_mode TEXT NOT NULL,
                config_sha256 TEXT NOT NULL,
                config_snapshot_json TEXT NOT NULL,
                dataset_version TEXT NOT NULL,
                dataset_fingerprint TEXT NOT NULL,
                split_manifest_id TEXT NOT NULL,
                evaluation_protocol_version TEXT NOT NULL,
                training_protocol_version TEXT NOT NULL,
                campaign_state TEXT NOT NULL,
                stop_reason TEXT,
                optimization_closed INTEGER NOT NULL DEFAULT 0,
                optimization_closed_at_utc TEXT,
                optimization_close_reason TEXT,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            CREATE TABLE sessions (
                run_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL,
                session_status TEXT NOT NULL,
                started_at_utc TEXT NOT NULL,
                ended_at_utc TEXT
            );
            CREATE TABLE logical_experiments (
                campaign_id TEXT NOT NULL,
                experiment_id TEXT NOT NULL,
                experiment_id_casefold TEXT NOT NULL,
                model_type TEXT NOT NULL,
                requested_hp_json TEXT NOT NULL,
                experiment_signature TEXT NOT NULL,
                category TEXT NOT NULL,
                logical_state TEXT NOT NULL,
                creation_order INTEGER NOT NULL,
                terminal_order INTEGER,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                PRIMARY KEY (campaign_id, experiment_id)
            );
            CREATE TABLE execution_attempts (
                reservation_id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL,
                experiment_id TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                attempt_state TEXT NOT NULL,
                reserved_at_utc TEXT NOT NULL,
                started_at_utc TEXT,
                completed_at_utc TEXT,
                confirmed_invoked INTEGER NOT NULL DEFAULT 0,
                objective_value REAL,
                trainer_status TEXT,
                mock_judge_verdict TEXT,
                retry_classification TEXT NOT NULL,
                artifact_id TEXT,
                artifact_uri TEXT,
                provenance_sha256 TEXT,
                reconciliation_reason TEXT,
                request_json TEXT NOT NULL,
                error_details_json TEXT,
                outcome_json TEXT
            );
            CREATE TABLE duplicate_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id TEXT NOT NULL,
                experiment_id TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                proposal_signature TEXT NOT NULL,
                detected_at_utc TEXT NOT NULL
            );
            CREATE TABLE events (
                event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id TEXT NOT NULL,
                experiment_id TEXT,
                attempt INTEGER,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE optuna_studies (
                campaign_id TEXT PRIMARY KEY,
                study_name TEXT NOT NULL UNIQUE,
                direction TEXT NOT NULL,
                objective_name TEXT NOT NULL,
                sampler_name TEXT NOT NULL,
                sampler_seed INTEGER NOT NULL,
                startup_trials INTEGER NOT NULL,
                search_space_digest TEXT NOT NULL,
                startup_enqueued INTEGER NOT NULL DEFAULT 0,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL
            );
            CREATE TABLE optuna_trial_bindings (
                campaign_id TEXT NOT NULL,
                study_name TEXT NOT NULL,
                optuna_trial_number INTEGER NOT NULL,
                bound_experiment_id TEXT,
                proposed_experiment_id TEXT NOT NULL,
                model_type TEXT,
                requested_hyperparameters_json TEXT,
                experiment_signature TEXT,
                proposal_source TEXT,
                lifecycle_state TEXT NOT NULL,
                intended_optuna_state TEXT,
                intended_objective_value REAL,
                told_optuna_state TEXT,
                told_objective_value REAL,
                last_reservation_id TEXT,
                reason TEXT,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                PRIMARY KEY (campaign_id, optuna_trial_number)
            );
            """
        )
        conn.execute(
            """
            INSERT INTO campaigns VALUES (
                'camp-legacy', 'camp-legacy', 'mock', ?, '{}', 'V2', ?, ?,
                'v2-sgkf5-dev-1.0', 'v2-train-pipeline-1.0', 'ACTIVE', NULL, 0, NULL, NULL,
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'
            );
            """,
            ("a" * 64, SYNTHETIC_DATASET_SHA256, SYNTHETIC_SPLIT_MANIFEST_SHA256),
        )
        conn.commit()
    finally:
        conn.close()

    backend = SqliteCampaignRegistry(db_path)

    # First inject failure mid-migration -> transaction must roll back cleanly to 1.1.0
    def _boom(_conn):
        raise RuntimeError("Simulated power loss mid-migration")

    with pytest.raises(PersistenceError, match="rolled back"):
        backend.initialize(_migration_hook=_boom)

    raw_chk = sqlite3.connect(db_path)
    raw_chk.row_factory = sqlite3.Row
    try:
        assert raw_chk.execute("SELECT value FROM schema_metadata WHERE key='schema_version';").fetchone()["value"] == "1.1.0"
        assert raw_chk.execute("SELECT COUNT(*) FROM campaigns;").fetchone()[0] == 1
    finally:
        raw_chk.close()

    # Now migrate normally -> upgrades to 1.2.0 and preserves historical row
    backend.initialize()
    with backend.read_connection() as conn:
        assert (
            conn.execute("SELECT value FROM schema_metadata WHERE key='schema_version';").fetchone()["value"]
            == REGISTRY_SCHEMA_VERSION
        )
        assert conn.execute("SELECT campaign_id FROM campaigns;").fetchone()[0] == "camp-legacy"
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert {"controller_leases", "feedback_decisions", "closure_records"}.issubset(tables)


# ---------------------------------------------------------------------------
# M2-P7-005: Ambiguous and non-transient errors rejected for retry
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "detail_code"),
    [
        (ErrorCode.TRAINING_FAILED, "MOCK_TRAINING_FAILURE"),
        (ErrorCode.DATA_VALIDATION_FAILED, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.ARTIFACT_FAILED, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.INVALID_HYPERPARAMETERS, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.TRACKING_FAILED, "MOCK_TRACKING_FAILURE"),
    ],
)
def test_m2_p7_005_ambiguous_or_non_transient_errors_never_retryable(
    code: ErrorCode, detail_code: str
) -> None:
    assert "MOCK_TRAINING_FAILURE" not in APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES
    att = ExecutionAttemptRecord(
        reservation_id="res-p7-retry-check",
        campaign_id="camp-p7-retry",
        experiment_id="exp-p7-retry",
        attempt=1,
        run_id="run-p7-retry",
        attempt_state=AttemptState.COMPLETED,
        reserved_at_utc="2026-01-01T00:00:00+00:00",
        confirmed_invoked=True,
        error_details=StructuredError(
            error_code=code,
            stage=ErrorStage.TRAINING,
            message="Synthetic failure event",
            retryable=True,
            safe_context={"error_detail_code": detail_code},
        ),
        retry_classification=RetryClassification.INITIAL_ATTEMPT,
    )
    assert classify_prior_attempt_for_retry(att) == RetryClassification.NOT_RETRYABLE


# ---------------------------------------------------------------------------
# M2-P7-006: Persistent UTC campaign deadline & backwards clock anomaly
# ---------------------------------------------------------------------------


def test_m2_p7_006_persistent_deadline_and_clock_skew_detection(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p7-clock-001"
    backend, reg = _new_campaign(tmp_path, valid_agent_config, cid=cid)

    # Expired persisted deadline across restarts triggers expiry check
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    expired, _ = reg.check_campaign_timing(cid, now_utc=datetime.now(timezone.utc) + timedelta(hours=3))
    assert expired is True

    # Fresh campaign with future last_observed_utc simulates backwards clock tampering
    cid2 = "camp-p7-clock-skew"
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id=cid2,
        run_id="run-skew",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    future_iso = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    with backend.write_transaction() as conn:
        conn.execute(
            "UPDATE campaigns SET last_observed_utc = ? WHERE campaign_id = ?;",
            (future_iso, cid2),
        )
    with pytest.raises(ClockAnomalyError, match="backwards"):
        reg.check_campaign_timing(cid2, now_utc=past)
    assert reg.get_campaign(cid2).blocked_integrity is True
