"""M1-A15 Workstream A15.1: P8-R01 assignment-wide ledger accounting, cross-process persistence & tripwire (0 fits)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier

from ml.preprocessing import PreprocessingProfile, build_preprocessor
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    HISTORICAL_M1_A14_IMPORTED_TOTAL,
    HISTORICAL_M1_A14_UNUSED_ALLOWANCE,
    ORIGINAL_ASSIGNMENT_CEILING,
    finalize_simulated_ledger_reservation,
    initialize_genuine_assignment_ledger,
    initialize_simulation_ledger,
    load_assignment_ledger,
    load_simulation_ledger,
    predictive_fit_tripwire,
    reconcile_simulated_interrupted_reservations,
    reserve_simulated_fit_in_ledger,
)
from ml.training_pipeline import build_synthetic_research_fixture_context
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)


def test_real_assignment_ledger_preserves_47_of_60_and_zero_m1a15_allowance() -> None:
    snap = load_assignment_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH)
    assert snap.historical_imported_usage == 47 == HISTORICAL_M1_A14_IMPORTED_TOTAL
    assert snap.original_assignment_ceiling == 60 == ORIGINAL_ASSIGNMENT_CEILING
    assert snap.remaining_assignment_ceiling == 13 == HISTORICAL_M1_A14_UNUSED_ALLOWANCE
    assert snap.current_authorization_allowance == 0
    assert snap.effective_allowance() == 0
    assert snap.total_cumulative_used == 47


def test_caller_tracker_and_context_cannot_expand_allowance(tmp_path: Path) -> None:
    # Even with caller max_fit_attempts=50 on a fresh context, M1-A16 denies predictive fitting
    ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        max_fit_attempts=50,
    )
    with pytest.raises(TrainingPipelineError) as exc:
        validate_training_authorization(ctx)
    assert exc.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    tracker = FitBudgetTracker(max_fit_attempts=50)
    tracker.constrain_to_effective_allowance(0)
    assert tracker.max_fit_attempts == 0


def test_missing_corrupted_and_reinit_ledger_fail_closed(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    with pytest.raises(TrainingPipelineError) as exc_miss:
        load_assignment_ledger(missing)
    assert exc_miss.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not_valid_json", encoding="utf-8")
    with pytest.raises(TrainingPipelineError) as exc_corr:
        load_assignment_ledger(corrupt)
    assert exc_corr.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # Valid genuine disposable ledger cannot be silently re-initialized
    good = tmp_path / "good_genuine.json"
    initialize_genuine_assignment_ledger(good, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    with pytest.raises(TrainingPipelineError) as exc_reinit:
        initialize_genuine_assignment_ledger(good, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    assert exc_reinit.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # Tampered negative or altered historical counts rejected
    raw = json.loads(good.read_text(encoding="utf-8"))
    raw["historical_imported_usage"] = 0
    good.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(TrainingPipelineError):
        load_assignment_ledger(good)


def test_disposable_ledger_cross_process_persistence_failed_duplicate_and_interrupted(tmp_path: Path) -> None:
    sim_ledger = tmp_path / "cross_proc_ledger.json"
    initialize_simulation_ledger(sim_ledger, simulated_authorization_allowance=3)

    # Simulated reservation #1 -> FAILED (must remain counted, NOT refunded)
    reserve_simulated_fit_in_ledger(
        sim_ledger,
        reservation_id="sim_r1",
        model_type="logistic_regression",
        fold_id=0,
    )
    finalize_simulated_ledger_reservation(sim_ledger, reservation_id="sim_r1", final_status="FAILED")

    # Duplicate reservation ID rejected
    with pytest.raises(TrainingPipelineError) as exc_dup:
        reserve_simulated_fit_in_ledger(
            sim_ledger,
            reservation_id="sim_r1",
            model_type="logistic_regression",
            fold_id=0,
        )
    assert exc_dup.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    # Spawn a second OS process inspecting & reserving reservation #2 (cannot reset usage)
    proc_script = (
        "import sys; sys.path.insert(0, r'E:\\CKD_AGENT_LOOP'); "
        "from pathlib import Path; "
        "from ml.training_accounting import load_simulation_ledger, reserve_simulated_fit_in_ledger; "
        f"p = Path(r'{sim_ledger}'); "
        "s1 = load_simulation_ledger(p); "
        "assert s1.total_current_attempts == 1 and s1.failed_attempts == 1; "
        "reserve_simulated_fit_in_ledger(p, reservation_id='sim_r2_proc2', model_type='random_forest', fold_id=1)"
    )
    cp = subprocess.run([sys.executable, "-B", "-c", proc_script], capture_output=True, text=True, check=False)
    assert cp.returncode == 0, cp.stderr

    # Reservation #2 was left PENDING (simulating crash) -> conservative reconciliation
    snap_after = reconcile_simulated_interrupted_reservations(sim_ledger)
    assert snap_after.total_current_attempts == 2
    assert snap_after.failed_attempts == 1
    assert snap_after.interrupted_unresolved_attempts == 1
    assert snap_after.total_cumulative_used == 49
    assert snap_after.remaining_assignment_ceiling == 11


def test_predictive_fit_tripwire_positive_control_and_preprocessing_permitted(tmp_path: Path) -> None:
    X_tiny = np.array([[0.1, 0.2], [0.3, 0.4], [0.5, 0.6], [0.7, 0.8]])
    y_tiny = np.array([0, 1, 0, 1])

    with predictive_fit_tripwire() as trip:
        for est, label in [
            (LogisticRegression(), "LogisticRegression.fit"),
            (RandomForestClassifier(), "RandomForestClassifier.fit"),
            (XGBClassifier(), "XGBClassifier.fit"),
            (Pipeline([("estimator", LogisticRegression())]), "Pipeline.fit(LogisticRegression)"),
        ]:
            with pytest.raises(TrainingPipelineError) as exc:
                est.fit(X_tiny, y_tiny)
            assert exc.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
            assert not hasattr(est, "classes_")

        # Preprocessing-only fit on bounded <= 300-row synthetic data is allowed
        syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=10)
        prep = build_preprocessor(PreprocessingProfile.SCALED_LINEAR)
        prep.fit(syn_ctx.X)
        X_t = prep.transform(syn_ctx.X)
        assert X_t.shape[0] == 30

        assert trip.blocked_invocations == 4
        assert trip.actual_underlying_predictive_fits == 0
