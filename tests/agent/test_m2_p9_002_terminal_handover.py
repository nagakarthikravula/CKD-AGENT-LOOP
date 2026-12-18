"""Targeted adversarial tests for M2-P9-002 complete handover terminal & Optuna cross-store checks."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import optuna
from optuna.trial import TrialState
import pytest

from agent.errors import IntegrityIncidentError, PersistenceError, ReconciliationRequiredError
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.optimization.study_manager import _startup_key
from agent.optimization.trial_models import TrialLifecycleState
from agent.orchestration import (
    AutonomousCampaignController,
    build_verified_development_handover,
    evaluate_handover_readiness,
)
from agent.registry import CampaignRegistry
from agent.registry_models import AttemptState, LogicalExperimentState
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import CandidateExecutionStatus


def _build_closed_campaign_fixture(
    tmp_path: Path,
    cfg,
    *,
    cid: str = "camp-p9002",
    steps: int = 2,
):
    """Create a cleanly initialized, executed, and early-closed campaign (baseline + 1 Optuna trial).

    Leaves 2 queued WAITING startup coverage trials (1 and 2) in Optuna by design when steps=2.
    """

    reg_db = tmp_path / "registry.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    backend = SqliteCampaignRegistry(reg_db)
    reg = CampaignRegistry(backend)
    trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=study_db,
        campaign_id=cid,
        run_id="run-p9002",
    )
    ctrl.initialize_campaign()
    res = ctrl.run_campaign(max_steps=steps)
    assert res.steps_executed == steps
    ctrl.request_permanent_stop(reason="Authorized early closure")
    return ctrl, backend, reg, reg_db, study_db


def test_m2_p9_002_valid_early_closure_with_unused_waiting_startup_trials(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p9002-early"
    ctrl, _, reg, _, _ = _build_closed_campaign_fixture(tmp_path, valid_agent_config, cid=cid, steps=2)
    try:
        ready, reason = evaluate_handover_readiness(
            reg,
            ctrl.trial_registry,
            cid,
            study_manager=ctrl.study_manager,
        )
        assert ready is True, reason
        pkg = ctrl.build_development_handover()
        assert pkg.unused_waiting_startup_trials == (1, 2)
        assert len(pkg.succeeded_optimized_candidates) == 1
        assert pkg.closure_record.succeeded_experiments == 2  # baseline + 1 opt trial
    finally:
        ctrl.close()


@pytest.mark.parametrize(
    "bad_state",
    [
        TrialLifecycleState.ASKED,
        TrialLifecycleState.PROPOSAL_VALIDATED,
        TrialLifecycleState.BOUND,
        TrialLifecycleState.EXECUTION_RESERVED,
        TrialLifecycleState.EXECUTION_COMPLETED,
        TrialLifecycleState.RETRY_PENDING,
        TrialLifecycleState.TELL_PENDING,
        TrialLifecycleState.RECONCILIATION_REQUIRED,
    ],
)
def test_m2_p9_002_non_terminal_optuna_binding_states_rejected(
    tmp_path: Path, valid_agent_config, bad_state: TrialLifecycleState
) -> None:
    cid = f"camp-p9002-b-{bad_state.value.lower()[:12]}"
    ctrl, backend, reg, _, _ = _build_closed_campaign_fixture(tmp_path, valid_agent_config, cid=cid, steps=2)
    try:
        with backend.write_transaction() as conn:
            conn.execute(
                "UPDATE optuna_trial_bindings SET lifecycle_state = ? WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (bad_state.value, cid),
            )
        ready, reason = evaluate_handover_readiness(
            reg, ctrl.trial_registry, cid, study_manager=ctrl.study_manager
        )
        assert ready is False
        assert reason is not None
        with pytest.raises(ReconciliationRequiredError):
            ctrl.build_development_handover()
    finally:
        ctrl.close()


def test_m2_p9_002_cross_store_optuna_running_and_state_mismatches_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    # 1. Registry TOLD COMPLETE but Optuna study has trial still RUNNING
    cid1 = "camp-p9002-optrun"
    ctrl1, backend1, reg1, _, study_db1 = _build_closed_campaign_fixture(tmp_path / "c1", valid_agent_config, cid=cid1, steps=2)
    try:
        study, _ = ctrl1.study_manager.load_existing_study(cid1)
        # Ask trial 1 (so Optuna has RUNNING trial 1) and insert matching TOLD COMPLETE binding pointing to trial 1
        t_run = study.ask()
        exp_id = ctrl1.campaign_registry.list_logical_experiments(cid1)[-1].experiment_id
        with backend1.write_transaction() as conn:
            conn.execute(
                "UPDATE optuna_trial_bindings SET optuna_trial_number = ? WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (t_run.number, cid1),
            )
        ready, reason = evaluate_handover_readiness(
            reg1, ctrl1.trial_registry, cid1, study_manager=ctrl1.study_manager
        )
        assert ready is False
        assert reason is not None
    finally:
        ctrl1.close()

    # 2. Registry TOLD COMPLETE (SUCCEEDED) vs Optuna FAIL
    cid2 = "camp-p9002-succfail"
    ctrl2, backend2, reg2, _, _ = _build_closed_campaign_fixture(tmp_path / "c2", valid_agent_config, cid=cid2, steps=2)
    try:
        study2, _ = ctrl2.study_manager.load_existing_study(cid2)
        t_fail = study2.ask()
        study2.tell(t_fail.number, state=TrialState.FAIL)
        with backend2.write_transaction() as conn:
            conn.execute(
                "UPDATE optuna_trial_bindings SET optuna_trial_number = ? WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (t_fail.number, cid2),
            )
        ready2, reason2 = evaluate_handover_readiness(
            reg2, ctrl2.trial_registry, cid2, study_manager=ctrl2.study_manager
        )
        assert ready2 is False
        assert "!= COMPLETE" in (reason2 or "") or "Unexplained" in (reason2 or "")
    finally:
        ctrl2.close()

    # 3. Registry FAILED (TOLD FAIL) vs Optuna COMPLETE
    cid3 = "camp-p9002-failcomp"
    ctrl3, backend3, reg3, _, _ = _build_closed_campaign_fixture(tmp_path / "c3", valid_agent_config, cid=cid3, steps=2)
    try:
        opt_exp = next(
            e for e in reg3.list_logical_experiments(cid3) if e.experiment_id.startswith("exp-opt")
        )
        with backend3.write_transaction() as conn:
            conn.execute(
                "UPDATE logical_experiments SET logical_state = 'FAILED' WHERE campaign_id = ? AND experiment_id = ?;",
                (cid3, opt_exp.experiment_id),
            )
            conn.execute(
                "UPDATE execution_attempts SET trainer_status = 'FAILED', objective_value = NULL WHERE campaign_id = ? AND experiment_id = ?;",
                (cid3, opt_exp.experiment_id),
            )
            conn.execute(
                "UPDATE optuna_trial_bindings SET told_optuna_state = 'FAIL', told_objective_value = NULL WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (cid3,),
            )
            conn.execute(
                """
                UPDATE closure_records
                SET record_json = json_set(record_json, '$.succeeded_experiments', 1, '$.failed_experiments', 1, '$.best_observed_experiment_id', NULL, '$.best_observed_oof_auroc', NULL)
                WHERE campaign_id = ?;
                """,
                (cid3,),
            )
        ready3, reason3 = evaluate_handover_readiness(
            reg3, ctrl3.trial_registry, cid3, study_manager=ctrl3.study_manager
        )
        assert ready3 is False
        assert "!= FAIL" in (reason3 or "")
    finally:
        ctrl3.close()


def test_m2_p9_002_conflicting_objective_missing_binding_and_unexplained_optuna_trial(
    tmp_path: Path, valid_agent_config
) -> None:
    # 1. Conflicting recorded objective between binding and execution attempt
    cid1 = "camp-p9002-objdiff"
    ctrl1, backend1, reg1, _, _ = _build_closed_campaign_fixture(tmp_path / "d1", valid_agent_config, cid=cid1, steps=2)
    try:
        with backend1.write_transaction() as conn:
            conn.execute(
                "UPDATE optuna_trial_bindings SET told_objective_value = 0.9999 WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (cid1,),
            )
        ready, reason = evaluate_handover_readiness(
            reg1, ctrl1.trial_registry, cid1, study_manager=ctrl1.study_manager
        )
        assert ready is False
        assert "conflicts" in (reason or "").lower()
    finally:
        ctrl1.close()

    # 2. Missing trial binding for SUCCEEDED optimized experiment
    cid2 = "camp-p9002-nobind"
    ctrl2, backend2, reg2, _, _ = _build_closed_campaign_fixture(tmp_path / "d2", valid_agent_config, cid=cid2, steps=2)
    try:
        with backend2.write_transaction() as conn:
            conn.execute("DELETE FROM optuna_trial_bindings WHERE campaign_id = ?;", (cid2,))
        ready2, reason2 = evaluate_handover_readiness(
            reg2, ctrl2.trial_registry, cid2, study_manager=ctrl2.study_manager
        )
        assert ready2 is False
    finally:
        ctrl2.close()

    # 3. Unexplained Optuna trial (executed COMPLETE trial with no binding row, AND non-startup WAITING trial)
    cid3 = "camp-p9002-unexp"
    ctrl3, _, reg3, _, _ = _build_closed_campaign_fixture(tmp_path / "d3", valid_agent_config, cid=cid3, steps=2)
    try:
        study3, _ = ctrl3.study_manager.load_existing_study(cid3)
        extra_t = study3.ask()
        study3.tell(extra_t.number, 0.88)
        ready3, reason3 = evaluate_handover_readiness(
            reg3, ctrl3.trial_registry, cid3, study_manager=ctrl3.study_manager
        )
        assert ready3 is False
        assert "Unexplained" in (reason3 or "")
    finally:
        ctrl3.close()


def test_m2_p9_002_duplicate_identity_missing_baseline_failed_baseline_and_integrity_block(
    tmp_path: Path, valid_agent_config, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. SQLite UNIQUE constraints forbid duplicate bound_experiment_id AND defensive Python check also blocks
    cid1 = "camp-p9002-dup"
    ctrl1, backend1, reg1, _, _ = _build_closed_campaign_fixture(tmp_path / "e1", valid_agent_config, cid=cid1, steps=2)
    try:
        row = None
        with backend1.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM optuna_trial_bindings WHERE campaign_id = ? AND optuna_trial_number = 0;",
                (cid1,),
            ).fetchone()
        assert row is not None
        # Database schema rejects duplicate (campaign_id, bound_experiment_id) directly
        with pytest.raises(PersistenceError, match="IntegrityError"):
            with backend1.write_transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO optuna_trial_bindings(
                        campaign_id, study_name, optuna_trial_number,
                        bound_experiment_id, proposed_experiment_id, model_type,
                        requested_hyperparameters_json, experiment_signature, proposal_source,
                        lifecycle_state, intended_optuna_state, intended_objective_value,
                        told_optuna_state, told_objective_value, last_reservation_id,
                        reason, created_at_utc, updated_at_utc
                    )
                    VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, 'TOLD', 'COMPLETE', ?, 'COMPLETE', ?, ?, 'dup', ?, ?);
                    """,
                    (
                        cid1, row["study_name"], row["bound_experiment_id"], row["proposed_experiment_id"],
                        row["model_type"], row["requested_hyperparameters_json"], row["experiment_signature"],
                        row["proposal_source"], row["intended_objective_value"], row["told_objective_value"],
                        row["last_reservation_id"], row["created_at_utc"], row["updated_at_utc"],
                    ),
                )

        # Controlled in-memory duplicate candidate identity spy verifies defensive handover check
        exps = reg1.list_logical_experiments(cid1)
        dup_exp = exps[0].model_copy(
            update={"experiment_id": exps[0].experiment_id.upper(), "experiment_signature": "f" * 64}
        )
        orig_list_exps = reg1.list_logical_experiments
        monkeypatch.setattr(reg1, "list_logical_experiments", lambda cid: (*orig_list_exps(cid), dup_exp))
        ready1, reason1 = evaluate_handover_readiness(
            reg1, ctrl1.trial_registry, cid1, study_manager=ctrl1.study_manager
        )
        assert ready1 is False
        assert "Duplicate logical experiment identity" in (reason1 or "")
        monkeypatch.undo()
    finally:
        ctrl1.close()

    # 1b. Failed baseline closed campaign -> rejected
    cid_fbase = "camp-p9002-fbase"
    backend_fb = SqliteCampaignRegistry(tmp_path / "fbase" / "registry.sqlite3")
    reg_fb = CampaignRegistry(backend_fb)
    tr_fail = MockTrainer(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs, scenario=MockScenario.TRAINER_FAILURE)
    ctrl_fb = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=reg_fb,
        trainer=tr_fail,
        judge=None,
        provenance_provider=tr_fail,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs),
        optuna_storage_path=tmp_path / "fbase" / "optuna.sqlite3",
        campaign_id=cid_fbase,
        run_id="run-fbase",
    )
    try:
        ctrl_fb.run_campaign(max_steps=5)
        ready_fb, reason_fb = evaluate_handover_readiness(
            reg_fb, ctrl_fb.trial_registry, cid_fbase, study_manager=ctrl_fb.study_manager
        )
        assert ready_fb is False
        assert "baseline" in (reason_fb or "").lower()
    finally:
        ctrl_fb.close()

    # 2. Missing baseline evidence (missing provenance on completed baseline attempt)
    cid2 = "camp-p9002-nobase"
    ctrl2, backend2, reg2, _, _ = _build_closed_campaign_fixture(tmp_path / "e2", valid_agent_config, cid=cid2, steps=2)
    try:
        with backend2.write_transaction() as conn:
            conn.execute(
                "UPDATE execution_attempts SET provenance_sha256 = NULL WHERE campaign_id = ? AND experiment_id = 'exp-baseline-dummy-001';",
                (cid2,),
            )
        ready2, _ = evaluate_handover_readiness(
            reg2, ctrl2.trial_registry, cid2, study_manager=ctrl2.study_manager
        )
        assert ready2 is False
    finally:
        ctrl2.close()

    # 3. Non-terminal execution attempt despite closed flag -> rejected
    cid3 = "camp-p9002-nontermatt"
    ctrl3, backend3, reg3, _, _ = _build_closed_campaign_fixture(tmp_path / "e3", valid_agent_config, cid=cid3, steps=2)
    try:
        with backend3.write_transaction() as conn:
            conn.execute(
                "UPDATE execution_attempts SET attempt_state = 'RUNNING' WHERE campaign_id = ? AND experiment_id != 'exp-baseline-dummy-001';",
                (cid3,),
            )
        ready3, _ = evaluate_handover_readiness(
            reg3, ctrl3.trial_registry, cid3, study_manager=ctrl3.study_manager
        )
        assert ready3 is False
    finally:
        ctrl3.close()

    # 4. Integrity-blocked campaign -> rejected with IntegrityIncidentError
    cid4 = "camp-p9002-intblk"
    ctrl4, _, reg4, _, _ = _build_closed_campaign_fixture(tmp_path / "e4", valid_agent_config, cid=cid4, steps=2)
    try:
        reg4.record_integrity_incident(cid4, reason="Simulated audit integrity block")
        ready4, _ = evaluate_handover_readiness(
            reg4, ctrl4.trial_registry, cid4, study_manager=ctrl4.study_manager
        )
        assert ready4 is False
        with pytest.raises(IntegrityIncidentError):
            ctrl4.build_development_handover()
    finally:
        ctrl4.close()
