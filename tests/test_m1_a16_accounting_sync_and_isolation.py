"""M1-A16 Workstreams A16.1, A16.2, A16.3: Cross-process lock synchronization, allowance arithmetic & simulation isolation (0 fits)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    GENUINE_LEDGER_SCOPE,
    HISTORICAL_M1_A14_IMPORTED_TOTAL,
    M1_A16_AUTHORIZATION_REFERENCE,
    ORIGINAL_ASSIGNMENT_CEILING,
    finalize_simulated_ledger_reservation,
    initialize_assignment_ledger,
    initialize_genuine_assignment_ledger,
    initialize_simulation_ledger,
    load_assignment_ledger,
    load_simulation_ledger,
    reconcile_simulated_interrupted_reservations,
    reserve_fit_in_ledger,
    reserve_simulated_fit_in_ledger,
)
from ml.training_pipeline import run_research_training
from ml.training_validation import (
    APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE,
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_p8_a15_01_concurrent_two_processes_competing_for_one_remaining_attempt(tmp_path: Path) -> None:
    """Real concurrent subprocesses with synchronized start barrier competing for 1 final slot."""
    sim_ledger = tmp_path / "race_one_slot.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=1)
    go_flag = tmp_path / "go.flag"
    ready_dir = tmp_path / "ready"
    ready_dir.mkdir()

    worker = (
        "import sys, time; sys.path.insert(0, r'E:\\CKD_AGENT_LOOP'); "
        "from pathlib import Path; "
        "from ml.training_accounting import reserve_simulated_fit_in_ledger; "
        "from ml.training_validation import TrainingPipelineError; "
        "wid = sys.argv[1]; ledger = Path(sys.argv[2]); ready_dir = Path(sys.argv[3]); go = Path(sys.argv[4]); "
        "(ready_dir / wid).write_text('1', encoding='utf-8'); "
        "t0 = time.monotonic()\n"
        "while not go.exists():\n"
        "    if time.monotonic() - t0 > 10: raise TimeoutError('barrier')\n"
        "    time.sleep(0.002)\n"
        "try:\n"
        "    reserve_simulated_fit_in_ledger(ledger, reservation_id=f'res_{wid}', model_type='logistic_regression', fold_id=0)\n"
        "    print('WON')\n"
        "except TrainingPipelineError as exc:\n"
        "    print(f'REJECTED:{exc.code.value}')\n"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", worker, str(i), str(sim_ledger), str(ready_dir), str(go_flag)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for i in range(2)
    ]
    deadline = time.monotonic() + 10.0
    while len(list(ready_dir.iterdir())) < 2:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    go_flag.write_text("GO", encoding="utf-8")

    outputs = [p.communicate(timeout=15) for p in procs]
    for p in procs:
        assert p.returncode == 0
    stdout_lines = [out.strip() for out, _ in outputs]
    assert stdout_lines.count("WON") == 1
    assert stdout_lines.count("REJECTED:RESOURCE_BUDGET_EXCEEDED") == 1

    snap = load_simulation_ledger(sim_ledger)
    assert snap.total_current_attempts == 1
    assert snap.total_cumulative_used == 48
    assert snap.effective_allowance() == 0


def test_p8_a15_01_concurrent_six_processes_competing_for_four_slots(tmp_path: Path) -> None:
    """Six real subprocesses contend simultaneously for 4 slots: exact 4 succeed, 2 reject, zero lost updates."""
    sim_ledger = tmp_path / "race_four_slots.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=4)
    go_flag = tmp_path / "go6.flag"
    ready_dir = tmp_path / "ready6"
    ready_dir.mkdir()

    worker = (
        "import sys, time; sys.path.insert(0, r'E:\\CKD_AGENT_LOOP'); "
        "from pathlib import Path; "
        "from ml.training_accounting import reserve_simulated_fit_in_ledger; "
        "from ml.training_validation import TrainingPipelineError; "
        "wid = sys.argv[1]; ledger = Path(sys.argv[2]); ready_dir = Path(sys.argv[3]); go = Path(sys.argv[4]); "
        "(ready_dir / wid).write_text('1', encoding='utf-8'); "
        "t0 = time.monotonic()\n"
        "while not go.exists():\n"
        "    if time.monotonic() - t0 > 10: raise TimeoutError('barrier')\n"
        "    time.sleep(0.002)\n"
        "try:\n"
        "    reserve_simulated_fit_in_ledger(ledger, reservation_id=f'res_{wid}', model_type='xgboost', fold_id=int(wid))\n"
        "    print('WON')\n"
        "except TrainingPipelineError as exc:\n"
        "    print(f'REJECTED:{exc.code.value}')\n"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", worker, str(i), str(sim_ledger), str(ready_dir), str(go_flag)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for i in range(6)
    ]
    deadline = time.monotonic() + 10.0
    while len(list(ready_dir.iterdir())) < 6:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    go_flag.write_text("GO", encoding="utf-8")

    outputs = [p.communicate(timeout=20) for p in procs]
    stdout_lines = [out.strip() for out, _ in outputs]
    assert stdout_lines.count("WON") == 4
    assert stdout_lines.count("REJECTED:RESOURCE_BUDGET_EXCEEDED") == 2

    snap = load_simulation_ledger(sim_ledger)
    assert snap.total_current_attempts == 4
    assert len(snap.reservations) == 4
    assert snap.effective_allowance() == 0


def test_p8_a15_01_lock_timeout_fails_closed(tmp_path: Path) -> None:
    """Holding companion lockfile in another process forces fail-closed lock timeout."""
    sim_ledger = tmp_path / "timeout_ledger.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=3)
    lock_path = tmp_path / "timeout_ledger.json.lock"
    held_flag = tmp_path / "held.flag"
    release_flag = tmp_path / "release.flag"

    holder = (
        "import os, sys, time, msvcrt; "
        "from pathlib import Path; "
        "lp = Path(sys.argv[1]); held = Path(sys.argv[2]); rel = Path(sys.argv[3]); "
        "fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600)\n"
        "if os.fstat(fd).st_size == 0: os.write(fd, b'\\0')\n"
        "os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)\n"
        "held.write_text('LOCKED', encoding='utf-8')\n"
        "t0 = time.monotonic()\n"
        "while not rel.exists() and time.monotonic() - t0 < 10.0:\n"
        "    time.sleep(0.02)\n"
        "os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_UNLCK, 1); os.close(fd)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", holder, str(lock_path), str(held_flag), str(release_flag)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10.0
        while not held_flag.exists():
            assert time.monotonic() < deadline
            time.sleep(0.01)

        with pytest.raises(TrainingPipelineError) as exc:
            reserve_simulated_fit_in_ledger(
                sim_ledger,
                reservation_id="should_timeout",
                model_type="logistic_regression",
                fold_id=0,
                timeout_seconds=0.15,
            )
        assert exc.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED
    finally:
        release_flag.write_text("1", encoding="utf-8")
        proc.communicate(timeout=10)


def test_p8_a15_02_allowance_arithmetic_all_13_usable_no_premature_stop_and_multi_exec(tmp_path: Path) -> None:
    """Verify exact (H, C, A, U, E, V, T) arithmetic across all boundaries in simulation state."""
    # 1. H=47, C=60, sim A=13 -> all 13 reservations accepted (no premature failure after 7), 14th rejected
    l13 = tmp_path / "sim_13.json"
    initialize_simulation_ledger(l13, simulated_authorization_allowance=13, simulated_cumulative_ceiling=60)
    for idx in range(13):
        snap = reserve_simulated_fit_in_ledger(
            l13,
            reservation_id=f"r13_{idx}",
            execution_id="exec_shared",
            model_type="logistic_regression",
            fold_id=idx % 5,
        )
        assert snap.total_current_attempts == idx + 1
    assert snap.total_cumulative_used == 60
    assert snap.effective_allowance() == 0
    with pytest.raises(TrainingPipelineError) as exc14:
        reserve_simulated_fit_in_ledger(
            l13,
            reservation_id="r13_13",
            execution_id="exec_shared",
            model_type="logistic_regression",
            fold_id=0,
        )
    assert exc14.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # 2. Failed & interrupted reservations stay consumed; multi-execution sharing 1 authorization
    l_multi = tmp_path / "sim_multi_exec.json"
    initialize_simulation_ledger(l_multi, simulated_authorization_allowance=5, simulated_cumulative_ceiling=60)
    reserve_simulated_fit_in_ledger(l_multi, reservation_id="m0", execution_id="exec_A", model_type="logistic_regression", fold_id=0, caller_execution_limit=2)
    finalize_simulated_ledger_reservation(l_multi, reservation_id="m0", final_status="FAILED")
    reserve_simulated_fit_in_ledger(l_multi, reservation_id="m1", execution_id="exec_A", model_type="logistic_regression", fold_id=1, caller_execution_limit=2)
    snap_pending = reconcile_simulated_interrupted_reservations(l_multi)
    assert snap_pending.failed_attempts == 1 and snap_pending.interrupted_unresolved_attempts == 1
    # exec_A hit V=2 == E=2 -> 3rd attempt on exec_A rejected even though authorization remaining is 3!
    with pytest.raises(TrainingPipelineError):
        reserve_simulated_fit_in_ledger(l_multi, reservation_id="m2_a", execution_id="exec_A", model_type="logistic_regression", fold_id=2, caller_execution_limit=2)
    # exec_B sharing same authorization succeeds cleanly (remaining_auth = 3)
    snap_b = reserve_simulated_fit_in_ledger(l_multi, reservation_id="m2_b", execution_id="exec_B", model_type="random_forest", fold_id=0, caller_execution_limit=10)
    assert snap_b.consumed_for_authorization() == 3
    assert snap_b.consumed_for_execution("exec_B") == 1

    # 3. Hypothetical test-only C=62, sim A=15 -> 15 accepted, 16th rejected (strictly inactive on genuine!)
    l15 = tmp_path / "sim_15_hypothetical.json"
    initialize_simulation_ledger(l15, simulated_authorization_allowance=15, simulated_cumulative_ceiling=62)
    for idx in range(15):
        reserve_simulated_fit_in_ledger(
            l15,
            reservation_id=f"r15_{idx}",
            model_type="xgboost",
            fold_id=idx % 5,
            simulated_cumulative_ceiling=62,
        )
    with pytest.raises(TrainingPipelineError):
        reserve_simulated_fit_in_ledger(
            l15,
            reservation_id="r15_15",
            model_type="xgboost",
            fold_id=0,
            simulated_cumulative_ceiling=62,
        )


def test_p8_a15_02_rejects_negative_inconsistent_bool_float_counters(tmp_path: Path) -> None:
    for bad_field, bad_val in [
        ("total_current_attempts", True),
        ("total_current_attempts", 1.5),
        ("total_current_attempts", -1),
        ("successful_attempts", 99),
        ("original_assignment_ceiling", 62),  # ceiling=62 forbidden on genuine load!
        ("current_authorization_allowance", 5),  # disagrees with active genuine policy (0)
    ]:
        p = tmp_path / f"bad_{bad_field}_{type(bad_val).__name__}.json"
        initialize_genuine_assignment_ledger(p, authorization_reference=M1_A16_AUTHORIZATION_REFERENCE)
        raw = json.loads(p.read_text(encoding="utf-8"))
        raw[bad_field] = bad_val
        p.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(TrainingPipelineError):
            load_assignment_ledger(p)


def test_p8_a15_03_simulation_and_genuine_ledger_strict_isolation(tmp_path: Path) -> None:
    """Verify simulation APIs cannot overwrite/use genuine ledger, genuine APIs reject sim state/args, and genuine SHA-256 stays unchanged."""
    genuine_before_sha = _sha256(DEFAULT_ASSIGNMENT_LEDGER_PATH)
    genuine_snap = load_assignment_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH)
    assert genuine_snap.ledger_scope == GENUINE_LEDGER_SCOPE
    assert genuine_snap.original_assignment_ceiling == 60
    assert genuine_snap.historical_imported_usage == HISTORICAL_M1_A14_IMPORTED_TOTAL == 47
    assert genuine_snap.current_authorization_allowance == 0

    # Genuine initializers no longer accept _simulated_current_auth_allowance or overwrite_existing
    with pytest.raises(TypeError):
        initialize_assignment_ledger(tmp_path / "x.json", overwrite_existing=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        initialize_genuine_assignment_ledger(tmp_path / "y.json", _simulated_current_auth_allowance=5)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        reserve_fit_in_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH, reservation_id="r", model_type="logistic_regression", fold_id=0, enforce_zero_in_m1_a15=False)  # type: ignore[call-arg]

    # Simulation initializer cannot target genuine ledger path OR overwrite an existing genuine ledger copy
    with pytest.raises(TrainingPipelineError) as exc_target_real:
        initialize_simulation_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH, simulated_authorization_allowance=5)
    assert exc_target_real.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    genuine_copy = tmp_path / "genuine_copy.json"
    initialize_genuine_assignment_ledger(genuine_copy, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    with pytest.raises(TrainingPipelineError):
        initialize_simulation_ledger(genuine_copy, simulated_authorization_allowance=5, overwrite_existing=True)

    # Genuine loader & training entry point reject simulation ledger & simulation auth reference
    sim_ledger = tmp_path / "isolated_sim.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=5)
    with pytest.raises(TrainingPipelineError) as exc_sim_load:
        load_assignment_ledger(sim_ledger)
    assert exc_sim_load.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    for bad_ref in ("SIMULATION_ONLY_TEST_AUTH_01", APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE, "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01"):
        with pytest.raises(TrainingPipelineError) as exc_auth:
            validate_training_authorization(
                ResearchTrainingExecutionContext(
                    mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
                    authorized=True,
                    authorization_reference=bad_ref,
                    ledger_path=sim_ledger,
                    max_fit_attempts=15,
                )
            )
        assert exc_auth.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    # Genuine ledger remains byte-identical after all simulation activity
    assert _sha256(DEFAULT_ASSIGNMENT_LEDGER_PATH) == genuine_before_sha
