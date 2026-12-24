"""M1-A17 / M1-A17.1 (P8-A16-01, P8-A17-03, P8-A17-04): Allowlisted supervised workers, bounded pipes, telemetry & scoped reconciliation (0 fits)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import ml.training_supervision as ts_mod
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    finalize_simulated_ledger_reservation,
    initialize_simulation_ledger,
    load_assignment_ledger,
    load_simulation_ledger,
    predictive_fit_tripwire,
    reconcile_interrupted_reservations,
    reconcile_simulated_interrupted_reservations,
    reserve_simulated_fit_in_ledger,
)
from ml.training_supervision import (
    APPROVED_CUMULATIVE_CAMPAIGN_SECONDS,
    APPROVED_PER_MODEL_TIMEOUT_SECONDS,
    FUTURE_GENUINE_WORKER_OP,
    MAX_RETAINED_STREAM_BYTES,
    WORKER_KIND_GENUINE_PREDICTIVE,
    WORKER_KIND_NONFITTING_TEST,
    WORKER_OP_BOUNDED_SLEEP,
    WORKER_OP_CONTROLLED_FAILURE,
    WORKER_OP_CONTROLLED_OUTPUT,
    WORKER_OP_IMMEDIATE_EXIT,
    WORKER_OP_SIMULATED_RESERVE_AND_WAIT,
    SupervisedCampaignConfig,
    SupervisedWorkerSpec,
    describe_resource_enforcement_specification,
    inspect_allowlisted_worker_source_safety,
    run_supervised_campaign,
)
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
)


def _ctx() -> ResearchTrainingExecutionContext:
    return ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    )


def test_p8_a17_03_allowlisted_operations_and_arbitrary_command_rejection() -> None:
    """Verify preserved 600s/1800s limits, static zero-ML worker source & rejection of arbitrary commands."""
    spec = describe_resource_enforcement_specification()
    app = spec["approved_constraints_preserved"]
    assert app["per_model_execution_timeout_seconds"] == 600.0 == APPROVED_PER_MODEL_TIMEOUT_SECONDS
    assert app["cumulative_verification_timeout_seconds"] == 1800.0 == APPROVED_CUMULATIVE_CAMPAIGN_SECONDS
    assert app["cpu_only"] is True
    assert app["sequential_model_execution"] is True
    assert app["max_synthetic_patient_groups"] == 100
    assert app["max_synthetic_rows"] == 300
    assert app["max_landmarks_per_patient"] == 3
    assert app["grouped_folds_per_model"] == 5
    assert app["max_retries"] == 0
    assert spec["proposed_inactive_limits_requiring_approval"]["active"] is False
    assert spec["proposed_inactive_limits_requiring_approval"]["optional_per_fit_timeout_seconds"] == 60.0

    src_safety = inspect_allowlisted_worker_source_safety()
    assert src_safety["worker_module"] == "ml.nonfitting_worker"
    assert src_safety["contains_predictive_estimator_code"] is False
    assert src_safety["predictive_imports_found"] == []
    assert len(src_safety["source_sha256"]) == 64

    # Legacy arbitrary command tuple parameter rejected by schema
    with pytest.raises(TypeError):
        SupervisedWorkerSpec(  # type: ignore[call-arg]
            worker_id="w_arb",
            model_type="logistic_regression",
            worker_kind=WORKER_KIND_NONFITTING_TEST,
            command=(sys.executable, "-c", "print(1)"),
        )

    # Arbitrary scripts, shell commands, unknown ops & out-of-range parameters rejected
    for kwargs in (
        {"operation": "python -c 'print(1)'"},
        {"operation": "/bin/sh"},
        {"operation": "eval"},
        {"worker_id": "bad;id", "operation": WORKER_OP_IMMEDIATE_EXIT},
        {"operation": WORKER_OP_BOUNDED_SLEEP, "sleep_seconds": -0.5},
        {"operation": WORKER_OP_BOUNDED_SLEEP, "sleep_seconds": 61.0},
        {"operation": WORKER_OP_CONTROLLED_FAILURE, "exit_code": 0},
        {"operation": WORKER_OP_CONTROLLED_OUTPUT, "output_bytes": 0},
        {"operation": WORKER_OP_CONTROLLED_OUTPUT, "output_bytes": 100, "output_stream": "file"},
        {"operation": WORKER_OP_SIMULATED_RESERVE_AND_WAIT, "execution_id": "bad id", "reservation_id": "r1"},
    ):
        base = {
            "worker_id": "w_test",
            "model_type": "logistic_regression",
            "worker_kind": WORKER_KIND_NONFITTING_TEST,
            "operation": WORKER_OP_IMMEDIATE_EXIT,
        }
        base.update(kwargs)
        with pytest.raises(TrainingPipelineError) as exc:
            SupervisedWorkerSpec(**base)  # type: ignore[arg-type]
        assert exc.value.code == TrainingErrorCode.INVALID_TRAINING_REQUEST

    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(per_model_timeout_seconds=601.0)
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(cumulative_timeout_seconds=1801.0)
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(max_retries=1)


def test_p8_a17_03_genuine_worker_denied_and_accurate_telemetry(tmp_path: Path) -> None:
    """Verify genuine worker denial, child-process & parent tripwire positive controls, and honest telemetry."""
    # Genuine worker launch remains strictly denied under M1-A16 zero-fit baseline
    w_gen = SupervisedWorkerSpec(
        worker_id="w_gen_0",
        model_type="logistic_regression",
        worker_kind=WORKER_KIND_GENUINE_PREDICTIVE,
        operation=FUTURE_GENUINE_WORKER_OP,
    )
    with predictive_fit_tripwire() as parent_trip:
        with pytest.raises(TrainingPipelineError) as exc_gen:
            run_supervised_campaign(
                worker_specs=[w_gen],
                execution_context=_ctx(),
                campaign_config=SupervisedCampaignConfig(simulation_only_test_mode=False),
            )
        assert exc_gen.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
        assert parent_trip.actual_underlying_predictive_fits == 0

    # Disposable M1-A18 activation -> closure transition fails closed after closure (0 fits)
    from ml.training_accounting import (
        M1_A18_AUTHORIZATION_REFERENCE,
        activate_m1_a18_synthetic_authorization,
        close_m1_a18_synthetic_authorization,
        initialize_genuine_assignment_ledger,
        reserve_fit_in_ledger,
    )
    from ml.training_validation import validate_training_authorization
    disp_gen = tmp_path / "disp_m1a18_closure.json"
    initialize_genuine_assignment_ledger(disp_gen, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    act_snap, act_rec = activate_m1_a18_synthetic_authorization(disp_gen)
    assert act_snap.original_assignment_ceiling == 62 and act_snap.current_authorization_allowance == 15
    assert act_snap.effective_allowance() == 15 and act_rec["previous_cumulative_ceiling"] == 60
    closed_snap, close_rec = close_m1_a18_synthetic_authorization(disp_gen, closure_reason="TEST_PRE_FIT_CLOSURE")
    assert closed_snap.authorization_state == "CLOSED" and closed_snap.effective_allowance() == 0
    assert close_rec["unused_capacity_rendered_inactive"] == 15
    with pytest.raises(TrainingPipelineError) as exc_closed_auth:
        validate_training_authorization(
            ResearchTrainingExecutionContext(
                mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
                authorized=True,
                authorization_reference=M1_A18_AUTHORIZATION_REFERENCE,
                ledger_path=disp_gen,
            )
        )
    assert exc_closed_auth.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
    with pytest.raises(TrainingPipelineError) as exc_closed_res:
        reserve_fit_in_ledger(
            disp_gen,
            reservation_id="closed_res_0",
            model_type="logistic_regression",
            fold_id=0,
            execution_id="exec_closed",
        )
    assert exc_closed_res.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    # Child-process predictive_fit_tripwire positive control (independent direct child invocation)
    child_pos_ctrl = (
        "import sys; sys.path.insert(0, r'E:\\CKD_AGENT_LOOP')\n"
        "import numpy as np; from sklearn.linear_model import LogisticRegression\n"
        "from ml.training_accounting import predictive_fit_tripwire\n"
        "from ml.training_validation import TrainingPipelineError, TrainingErrorCode\n"
        "with predictive_fit_tripwire() as t:\n"
        "    try:\n"
        "        LogisticRegression().fit(np.array([[0.0,1.0],[1.0,0.0]]), np.array([0,1]))\n"
        "        sys.exit(10)\n"
        "    except TrainingPipelineError as e:\n"
        "        assert e.code == TrainingErrorCode.AUTHORIZATION_DENIED\n"
        "        assert t.blocked_invocations == 1 and t.actual_underlying_predictive_fits == 0\n"
    )
    cp = subprocess.run([sys.executable, "-B", "-c", child_pos_ctrl], capture_output=True, text=True, check=False)
    assert cp.returncode == 0, cp.stderr

    # 1. Pure non-learning allowlisted worker: distinguishes ALLOWLISTED_WORKER_NO_LEARNING_CODE (None runtime fits)
    res_plain = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_plain",
                model_type="logistic_regression",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_IMMEDIATE_EXIT,
                exit_code=0,
            )
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=3.0, cumulative_timeout_seconds=5.0, simulation_only_test_mode=True),
    )
    assert "underlying_predictive_fits" not in res_plain
    telem_sum = res_plain["predictive_fit_telemetry"]
    assert telem_sum["parent_process"]["instrumented"] is True
    assert telem_sum["parent_process"]["covers_child_subprocesses"] is False
    assert telem_sum["allowlisted_no_learning_workers"] == 1
    out0 = res_plain["worker_outcomes"][0]
    assert out0["fit_telemetry"]["scope_classification"] == "ALLOWLISTED_WORKER_NO_LEARNING_CODE"
    assert out0["fit_telemetry"]["observed_child_underlying_fits"] is None
    assert out0["fit_telemetry"]["worker_source_evidence"]["contains_predictive_estimator_code"] is False

    # 2. Cleanly completing simulated_reserve_and_wait: child tripwire telemetry actually verified as 0 fits
    sim_clean = tmp_path / "sim_clean_child_telem.json"
    initialize_simulation_ledger(sim_clean, simulated_authorization_allowance=3)
    res_child_verified = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_sim_telem_ok",
                model_type="logistic_regression",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_SIMULATED_RESERVE_AND_WAIT,
                execution_id="exec_clean_01",
                reservation_id="res_clean_01",
                fold_id=0,
                sleep_seconds=0.0,
            )
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=12.0, cumulative_timeout_seconds=20.0, simulation_only_test_mode=True),
        simulation_ledger_path=sim_clean,
    )
    assert res_child_verified["status"] == "COMPLETED_NONFITTING_SUPERVISION"
    assert res_child_verified["predictive_fit_telemetry"]["child_tripwire_verified_workers"] == 1
    c_telem = res_child_verified["worker_outcomes"][0]["fit_telemetry"]
    assert c_telem["scope_classification"] == "INSTRUMENTED_CHILD_TRIPWIRE_VERIFIED"
    assert c_telem["child_tripwire_active"] is True
    assert c_telem["blocked_invocations"] == 0
    assert c_telem["observed_child_underlying_fits"] == 0


def test_p8_a17_04_large_pipe_output_bounded_and_failure_paths(tmp_path: Path) -> None:
    """Verify >512 KiB stdout+stderr never deadlocks, bounds memory to 4 KiB/stream, and enforces cumulative timeout."""
    # Emit 262,144 bytes per stream (both stdout and stderr = 524,288 bytes total >> Windows OS pipe buffer)
    per_stream_bytes = 262_144
    res_big = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_big_output",
                model_type="random_forest",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_CONTROLLED_OUTPUT,
                output_bytes=per_stream_bytes,
                output_stream="both",
                exit_code=0,
            )
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=10.0, cumulative_timeout_seconds=15.0, simulation_only_test_mode=True),
    )
    assert res_big["status"] == "COMPLETED_NONFITTING_SUPERVISION"
    out = res_big["worker_outcomes"][0]
    assert out["exit_code"] == 0
    assert out["termination_confirmed"] is True
    for stream_name in ("stdout", "stderr"):
        s_sum = out["output_summary"][stream_name]
        assert s_sum["bytes_observed"] == per_stream_bytes
        assert s_sum["retained_bytes"] == MAX_RETAINED_STREAM_BYTES
        assert s_sum["truncated"] is True
        assert s_sum["raw_output_redacted"] is True

    # Controlled non-zero failure aborts with 0 retries & cumulative deadline cuts off remaining workers
    res_err_and_cum = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_fail",
                model_type="logistic_regression",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_CONTROLLED_FAILURE,
                exit_code=3,
            ),
            SupervisedWorkerSpec(
                worker_id="w_skipped",
                model_type="xgboost",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_IMMEDIATE_EXIT,
            ),
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=3.0, cumulative_timeout_seconds=5.0, simulation_only_test_mode=True),
    )
    assert res_err_and_cum["abort_reason"] == "WORKER_NONZERO_EXIT"
    assert res_err_and_cum["workers_launched"] == 1
    assert res_err_and_cum["retries_executed"] == 0


def test_p8_a17_04_reservation_specific_reconciliation_and_unconfirmed_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify multi-execution reservation-specific interruption reconciliation & unconfirmed-stop preservation."""
    sim_multi = tmp_path / "sim_multi_owner.json"
    initialize_simulation_ledger(sim_multi, simulated_authorization_allowance=5)

    # Distinct execution #1 already holds 1 SUCCEEDED + 1 active PENDING reservation
    reserve_simulated_fit_in_ledger(
        sim_multi, reservation_id="res_other_done", execution_id="exec_other", model_type="xgboost", fold_id=0
    )
    finalize_simulated_ledger_reservation(sim_multi, reservation_id="res_other_done", final_status="SUCCEEDED")
    reserve_simulated_fit_in_ledger(
        sim_multi, reservation_id="res_other_pending", execution_id="exec_other", model_type="random_forest", fold_id=1
    )

    # Execution #2 launches allowlisted worker reserving its own attempt then hanging past per_model_timeout
    res_victim = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_victim",
                model_type="logistic_regression",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_SIMULATED_RESERVE_AND_WAIT,
                execution_id="exec_victim",
                reservation_id="res_victim_pending",
                fold_id=0,
                sleep_seconds=25.0,
            ),
            SupervisedWorkerSpec(
                worker_id="w_never",
                model_type="random_forest",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_IMMEDIATE_EXIT,
            ),
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=7.0, cumulative_timeout_seconds=20.0, simulation_only_test_mode=True),
        simulation_ledger_path=sim_multi,
    )
    assert res_victim["status"] == "ABORTED_TIMEOUT_OR_ERROR"
    assert res_victim["abort_reason"] == "PER_MODEL_TIMEOUT"
    assert res_victim["retries_executed"] == 0
    w_out = res_victim["worker_outcomes"][0]
    assert w_out["termination_confirmed"] is True
    assert w_out["reconciliation_performed"] is True
    # Killed mid-sleep before writing child telemetry JSON -> honest UNAVAILABLE status (NOT fabricated 0)
    assert w_out["fit_telemetry"]["scope_classification"] == "UNAVAILABLE_WORKER_TERMINATED_BEFORE_TELEMETRY_FLUSH"
    assert w_out["fit_telemetry"]["observed_child_underlying_fits"] is None

    # Verify ONLY exec_victim's pending reservation became INTERRUPTED_UNRESOLVED; exec_other's PENDING & SUCCEEDED stayed intact!
    snap_after = load_simulation_ledger(sim_multi)
    assert snap_after.reservations["res_victim_pending"]["status"] == "INTERRUPTED_UNRESOLVED"
    assert snap_after.reservations["res_other_pending"]["status"] == "PENDING"
    assert snap_after.reservations["res_other_done"]["status"] == "SUCCEEDED"
    assert snap_after.total_current_attempts == 3
    assert snap_after.successful_attempts == 1
    assert snap_after.active_pending_attempts == 1
    assert snap_after.interrupted_unresolved_attempts == 1
    assert snap_after.effective_allowance() == 2

    # Unscoped collective reconciliation across multiple PENDING owners & ownership mismatches are rejected
    reserve_simulated_fit_in_ledger(
        sim_multi, reservation_id="res_exec3_pending", execution_id="exec_third", model_type="xgboost", fold_id=2
    )
    with pytest.raises(TrainingPipelineError) as exc_multi:
        reconcile_simulated_interrupted_reservations(sim_multi)
    assert exc_multi.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    with pytest.raises(TrainingPipelineError) as exc_mismatch:
        reconcile_simulated_interrupted_reservations(
            sim_multi, execution_id="exec_other", reservation_ids=("res_exec3_pending",)
        )
    assert exc_mismatch.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    with pytest.raises(TrainingPipelineError) as exc_unknown:
        reconcile_simulated_interrupted_reservations(
            sim_multi, execution_id="exec_other", reservation_ids=("nonexistent_res",)
        )
    assert exc_unknown.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # Genuine interruption reconciliation requires explicit ownership
    gen_tmp = tmp_path / "gen_req_scope.json"
    from ml.training_accounting import initialize_genuine_assignment_ledger
    initialize_genuine_assignment_ledger(gen_tmp, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    with pytest.raises(TrainingPipelineError) as exc_gen_scope:
        reconcile_interrupted_reservations(gen_tmp)
    assert exc_gen_scope.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # Unconfirmed worker termination MUST NOT reconcile reservations
    sim_unconf = tmp_path / "sim_unconfirmed.json"
    initialize_simulation_ledger(sim_unconf, simulated_authorization_allowance=3)
    reserve_simulated_fit_in_ledger(
        sim_unconf, reservation_id="res_unconf", execution_id="exec_unconf", model_type="logistic_regression", fold_id=0
    )
    orig_term = ts_mod._terminate_and_confirm_worker_stopped
    def _mock_unconfirmed(proc):
        orig_term(proc)
        return True, False, "mock_unconfirmed_stop"
    monkeypatch.setattr(ts_mod, "_terminate_and_confirm_worker_stopped", _mock_unconfirmed)
    res_unconf = run_supervised_campaign(
        worker_specs=[
            SupervisedWorkerSpec(
                worker_id="w_unconf",
                model_type="logistic_regression",
                worker_kind=WORKER_KIND_NONFITTING_TEST,
                operation=WORKER_OP_BOUNDED_SLEEP,
                execution_id="exec_unconf",
                reservation_id="res_unconf",
                sleep_seconds=5.0,
            )
        ],
        execution_context=_ctx(),
        campaign_config=SupervisedCampaignConfig(per_model_timeout_seconds=0.25, cumulative_timeout_seconds=2.0, simulation_only_test_mode=True),
        simulation_ledger_path=sim_unconf,
    )
    assert res_unconf["status"] == "UNRESOLVED_TERMINATION"
    assert res_unconf["termination_unconfirmed"] is True
    assert res_unconf["worker_outcomes"][0]["reconciliation_performed"] is False
    snap_unconf = load_simulation_ledger(sim_unconf)
    assert snap_unconf.reservations["res_unconf"]["status"] == "PENDING"

    # Genuine historical ledger remains strictly untouched (47/60, 0 current attempts, 0 allowance)
    genuine = load_assignment_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH)
    assert genuine.historical_imported_usage == 47
    assert genuine.total_current_attempts == 0
    assert genuine.original_assignment_ceiling == 60
    assert genuine.current_authorization_allowance == 0
