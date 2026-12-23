"""Non-fitting control tests for Phase 9 (M1-A21) baseline governance, accounting, and isolation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.metric_validation import MetricValidationError
from ml.phase9_baselines import (
    APPROVED_SINGLE_EGFR_FEATURE,
    EXPECTED_PHASE9_SPLIT_FINGERPRINT,
    FIXED_PHASE9_BASELINE_SPECS,
    PHASE9_AUTHORIZATION_REFERENCE,
    RESULT_CLASS_BASELINE_REFERENCE,
    BaselineFoldPredictionRecord,
    compute_baseline_config_fingerprint,
    compute_reliability_bins,
    create_phase9_authorization_handle,
    load_phase9_authorized_research_dataset,
    validate_phase9_baseline_authorization,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    M1_A18_AUTHORIZATION_REFERENCE,
    M1_A20_APPROVED_CEILING,
    M1_A20_AUTHORIZATION_REFERENCE,
    M1_A21_APPROVED_CEILING,
    M1_A21_AUTHORIZATION_REFERENCE,
    activate_m1_a21_phase9_authorization,
    close_m1_a21_phase9_authorization,
    predictive_fit_observer,
    predictive_fit_tripwire,
    reserve_fit_in_ledger,
)
from ml.training_supervision import (
    PHASE9_BASELINE_WORKER_OP,
    WORKER_KIND_GENUINE_PREDICTIVE,
    WORKER_KIND_PHASE9_BASELINE,
    SupervisedCampaignConfig,
    SupervisedWorkerSpec,
    run_supervised_campaign,
)
from ml.training_validation import (
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _copy_closed_m1_a20_ledger(tmp_path: Path) -> Path:
    src = DEFAULT_ASSIGNMENT_LEDGER_PATH
    dst = tmp_path / "assignment_fit_ledger.json"
    data = json.loads(src.read_text(encoding="utf-8"))
    # Reconstruct closed 77/77 M1-A20 fixture even after live ledger moves to M1-A21
    if data.get("authorization_reference") in {
        M1_A21_AUTHORIZATION_REFERENCE,
        "M1-A21-R01-DUMMY-FOLD0-REPLACEMENT-01",
        "M1-A22-PHASE10-OPTIONC-18FIT-ARTIFACT-MLFLOW-01",
    }:
        kept_res = {
            rid: rinfo
            for rid, rinfo in data["reservations"].items()
            if rinfo.get("authorization_reference") in {M1_A18_AUTHORIZATION_REFERENCE, M1_A20_AUTHORIZATION_REFERENCE}
        }
        prior = data.get("prior_authorization_records", {})
        fixture = {
            "ledger_version": data["ledger_version"],
            "ledger_scope": data["ledger_scope"],
            "assignment_id": data["assignment_id"],
            "authorization_reference": M1_A20_AUTHORIZATION_REFERENCE,
            "historical_imported_usage": data["historical_imported_usage"],
            "historical_imported_breakdown": data["historical_imported_breakdown"],
            "historical_import_provenance": data["historical_import_provenance"],
            "original_assignment_ceiling": M1_A20_APPROVED_CEILING,
            "current_authorization_allowance": 15,
            "total_current_attempts": len(kept_res),
            "successful_attempts": len(kept_res),
            "failed_attempts": 0,
            "interrupted_unresolved_attempts": 0,
            "active_pending_attempts": 0,
            "authorization_state": "CLOSED",
            "reservations": kept_res,
            "policy_transition": prior.get("m1_a20_stage8e_policy_transition"),
            "stage8e_policy_transition": prior.get("m1_a20_stage8e_policy_transition"),
            "closure_record": prior.get("m1_a20_stage8e_closure_record"),
            "stage8e_closure_record": prior.get("m1_a20_stage8e_closure_record"),
        }
        dst.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    else:
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return dst


def test_phase9_dataset_access_denies_default_expired_missing_and_closed_handle() -> None:
    # Default denied
    with pytest.raises(DataPipelineError) as exc:
        load_phase9_authorized_research_dataset()
    assert exc.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Expired M1-A20 token denied
    with pytest.raises(DataPipelineError):
        load_phase9_authorized_research_dataset(
            research_mode_enabled=True,
            phase9_data_authorized=True,
            authorization_reference=M1_A20_AUTHORIZATION_REFERENCE,
            authorization_handle=None,
        )

    # Simulation token denied
    with pytest.raises(DataPipelineError):
        load_phase9_authorized_research_dataset(
            research_mode_enabled=True,
            phase9_data_authorized=True,
            authorization_reference="SIMULATION_ONLY_P9",
        )

    # Handle creation rejects non-Phase-9 reference
    with pytest.raises(DataPipelineError):
        create_phase9_authorization_handle(authorization_reference=M1_A20_AUTHORIZATION_REFERENCE)

    # Closed handle denied
    h = create_phase9_authorization_handle(authorization_reference=PHASE9_AUTHORIZATION_REFERENCE)
    h.close(reason="TEST_CLOSE")
    with pytest.raises(DataPipelineError) as exc2:
        load_phase9_authorized_research_dataset(
            research_mode_enabled=True,
            phase9_data_authorized=True,
            authorization_reference=PHASE9_AUTHORIZATION_REFERENCE,
            authorization_handle=h,
        )
    assert exc2.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_phase9_rejects_primary_models_and_primary_trainer_rejects_m1_a21(tmp_path: Path) -> None:
    assert APPROVED_SINGLE_EGFR_FEATURE == "latest_egfr"
    assert sorted(FIXED_PHASE9_BASELINE_SPECS.keys()) == ["dummy_prior", "egfr_only_logistic_regression"]

    for primary in ("logistic_regression", "random_forest", "xgboost"):
        with pytest.raises(TrainingPipelineError) as exc:
            validate_phase9_baseline_authorization(
                authorization_reference=PHASE9_AUTHORIZATION_REFERENCE,
                ledger_path=tmp_path / "missing.json",
                baseline_type=primary,
            )
        assert exc.value.code == TrainingErrorCode.UNSUPPORTED_MODEL

        with pytest.raises(TrainingPipelineError):
            SupervisedWorkerSpec(
                worker_id="w_bad",
                model_type=primary,
                worker_kind=WORKER_KIND_PHASE9_BASELINE,
                operation=PHASE9_BASELINE_WORKER_OP,
                trial_id="trial_bad",
            )

    # Primary training trainer rejects M1-A21 authorization reference
    ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
        authorized=True,
        authorization_reference=PHASE9_AUTHORIZATION_REFERENCE,
        allow_actual_data=True,
        ledger_path=DEFAULT_ASSIGNMENT_LEDGER_PATH,
    )
    with pytest.raises(TrainingPipelineError) as exc2:
        validate_training_authorization(ctx, allow_nonfitting_orchestration=False)
    assert exc2.value.code == TrainingErrorCode.AUTHORIZATION_DENIED


def test_phase9_baseline_record_cannot_claim_candidate_eligibility() -> None:
    with pytest.raises(MetricValidationError):
        BaselineFoldPredictionRecord(
            baseline_type="dummy_prior",
            fold_id=0,
            dataset_canonical_fingerprint="a" * 64,
            split_fingerprint="b" * 64,
            config_fingerprint="c" * 64,
            ordered_held_out_indices=(0, 1),
            ordered_y_prob_positive=(0.25, 0.25),
            ordered_y_pred=(0, 0),
            sample_count=2,
            reservation_id="r1",
            execution_id="e1",
            payload_sha256="d" * 64,
            _hmac_tag="e" * 64,
            eligible_for_trained_candidate=True,
        )
    assert RESULT_CLASS_BASELINE_REFERENCE == "GENUINE_BASELINE_REFERENCE_RESULT"


def test_phase9_ledger_transition_77_to_87_to_closed_on_disposable_copy(tmp_path: Path) -> None:
    ledger = _copy_closed_m1_a20_ledger(tmp_path)
    fps = {
        "dummy_prior": compute_baseline_config_fingerprint("dummy_prior"),
        "egfr_only_logistic_regression": compute_baseline_config_fingerprint("egfr_only_logistic_regression"),
    }
    snap, trans = activate_m1_a21_phase9_authorization(
        ledger,
        dataset_canonical_fingerprint="5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2",
        split_fingerprint=EXPECTED_PHASE9_SPLIT_FINGERPRINT,
        approved_baseline_config_fingerprints=fps,
    )
    assert snap.original_assignment_ceiling == M1_A21_APPROVED_CEILING == 87
    assert snap.current_authorization_allowance == 10
    assert snap.total_cumulative_used == 77
    assert snap.effective_allowance() == 10
    assert trans["completed_m1_a18_usage"] == 15
    assert trans["completed_m1_a20_usage"] == 15

    # Double activation rejected
    with pytest.raises(TrainingPipelineError):
        activate_m1_a21_phase9_authorization(
            ledger,
            dataset_canonical_fingerprint="5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2",
            split_fingerprint=EXPECTED_PHASE9_SPLIT_FINGERPRINT,
            approved_baseline_config_fingerprints=fps,
        )

    closed_snap, closure = close_m1_a21_phase9_authorization(ledger, closure_reason="TEST_CLOSURE")
    assert closed_snap.authorization_state == "CLOSED"
    assert closure["effective_remaining_after_closure"] == 0

    with pytest.raises(TrainingPipelineError):
        reserve_fit_in_ledger(
            ledger,
            reservation_id="should_fail",
            execution_id="exec_fail",
            model_type="dummy_prior",
            fold_id=0,
        )


def test_phase9_supervision_bounds_and_worker_cli_closed_ledger_rejection(tmp_path: Path) -> None:
    # Over-limit timeouts rejected
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(per_model_timeout_seconds=1201.0, phase9_baseline_mode=True)
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(cumulative_timeout_seconds=2401.0, phase9_baseline_mode=True)
    # Combining modes rejected
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(phase9_baseline_mode=True, stage8e_actual_mode=True)
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(phase9_baseline_mode=True, simulation_only_test_mode=True)

    # Non-phase9 worker rejected under phase9_baseline_mode
    cfg = SupervisedCampaignConfig(
        per_model_timeout_seconds=1200.0,
        cumulative_timeout_seconds=2400.0,
        phase9_baseline_mode=True,
    )
    exec_ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
        authorized=True,
        authorization_reference=PHASE9_AUTHORIZATION_REFERENCE,
        allow_actual_data=True,
        ledger_path=DEFAULT_ASSIGNMENT_LEDGER_PATH,
    )
    with pytest.raises(TrainingPipelineError):
        run_supervised_campaign(
            worker_specs=[
                SupervisedWorkerSpec(
                    worker_id="w_primary",
                    model_type="logistic_regression",
                    worker_kind=WORKER_KIND_GENUINE_PREDICTIVE,
                    operation="genuine_predictive_fit",
                )
            ],
            execution_context=exec_ctx,
            campaign_config=cfg,
            genuine_results_dir=tmp_path / "res",
        )

    # Worker CLI rejects closed live ledger and mismatched trial_id without fitting
    out_json = tmp_path / "worker_err.json"
    p_bad_trial = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "ml.genuine_phase9_baseline_worker",
            "--baseline-type",
            "dummy_prior",
            "--trial-id",
            "wrong_trial",
            "--authorization-reference",
            PHASE9_AUTHORIZATION_REFERENCE,
            "--result-json-path",
            str(out_json),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_bad_trial.returncode == 2

    p_closed = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "ml.genuine_phase9_baseline_worker",
            "--baseline-type",
            "dummy_prior",
            "--trial-id",
            "trial_p9_dummy_prior",
            "--authorization-reference",
            PHASE9_AUTHORIZATION_REFERENCE,
            "--result-json-path",
            str(out_json),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_closed.returncode == 1
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed["status"] == "FAILED"
    assert parsed["error"]["stage"] in {"ledger_validation", "authorization"}


def test_dummy_classifier_blocked_by_tripwire_and_reliability_bins_exact() -> None:
    from sklearn.dummy import DummyClassifier

    X = np.zeros((10, 1), dtype=np.float64)
    y = np.array([0, 0, 0, 1, 1, 0, 1, 0, 0, 1], dtype=np.int64)
    with predictive_fit_tripwire() as tw:
        with pytest.raises(TrainingPipelineError) as exc:
            DummyClassifier(strategy="prior").fit(X, y)
        assert exc.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
    assert tw.blocked_invocations == 1
    assert tw.blocked_targets == ["DummyClassifier.fit"]

    # Observer accepts 0-cap denial too
    with predictive_fit_observer(max_permitted_predictive_fits=0):
        with pytest.raises(TrainingPipelineError):
            DummyClassifier(strategy="prior").fit(X, y)

    # Reliability bins exactness
    probs = np.array([0.05, 0.15, 0.25, 0.25, 0.55, 0.65, 0.75, 0.85, 0.95, 1.0], dtype=np.float64)
    rb = compute_reliability_bins(y, probs, num_bins=10)
    assert rb["sample_count"] == 10
    assert sum(b["count"] for b in rb["bins"]) == 10
    assert 0.0 <= rb["reconstructed_ece"] <= 1.0
    assert 0.0 <= rb["reconstructed_mce"] <= 1.0


def test_phase9_post_fit_evaluation_and_record_chain_zero_fit() -> None:
    """Verify every post-fit call signature on handcrafted arrays (zero estimator fitting)."""
    import hashlib
    import hmac

    from ml.cross_validation import CV_PROTOCOL_VERSION, EXPECTED_N_SPLITS
    from ml.metric_aggregation import aggregate_grouped_cv_metrics
    from ml.metric_validation import (
        APPROVED_DECISION_THRESHOLD,
        DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        derive_binary_predictions_from_probabilities,
        extract_positive_class_probabilities,
        validate_binary_class_labels,
        validate_binary_predicted_labels,
    )
    from ml.metrics import evaluate_binary_predictions
    from ml.phase9_baselines import (
        _EXECUTION_OWNED_BASELINE_HMAC_KEY,
        _canonical_baseline_record_payload_and_digest,
        compute_landmark_diagnostics,
    )

    n_total = 60
    rng = np.random.default_rng(7)
    y_all = rng.integers(0, 2, size=n_total).astype(np.int64)
    months = np.array(([0, 6, 12] * 20), dtype=np.int64)
    split_fp, ds_fp, cfg_fp = "9" * 64, "5" * 64, "c" * 64
    fold_evals = []
    oof_p = np.zeros(n_total, dtype=np.float64)
    oof_c = np.zeros(n_total, dtype=np.int64)
    for fid in range(5):
        idx = np.arange(fid * 12, (fid + 1) * 12, dtype=np.int64)
        classes = validate_binary_class_labels(np.array([0, 1]))
        p_pos = np.full(len(idx), 0.25 + 0.05 * fid, dtype=np.float64)
        pos_probs = extract_positive_class_probabilities(
            np.column_stack([1.0 - p_pos, p_pos]),
            classes=classes,
            expected_sample_count=len(idx),
            row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        )
        preds = derive_binary_predictions_from_probabilities(
            pos_probs, decision_threshold=APPROVED_DECISION_THRESHOLD
        )
        validate_binary_predicted_labels(preds, expected_sample_count=len(idx))
        encoded, sha = _canonical_baseline_record_payload_and_digest(
            baseline_type="dummy_prior",
            fold_id=fid,
            dataset_canonical_fingerprint=ds_fp,
            split_fingerprint=split_fp,
            config_fingerprint=cfg_fp,
            ordered_held_out_indices=tuple(int(i) for i in idx),
            ordered_y_prob_positive=tuple(float(x) for x in pos_probs),
            ordered_y_pred=tuple(int(x) for x in preds),
            sample_count=len(idx),
            reservation_id=f"r{fid}",
            execution_id="e0",
        )
        tag = hmac.new(_EXECUTION_OWNED_BASELINE_HMAC_KEY, encoded, hashlib.sha256).hexdigest()
        rec = BaselineFoldPredictionRecord(
            baseline_type="dummy_prior",
            fold_id=fid,
            dataset_canonical_fingerprint=ds_fp,
            split_fingerprint=split_fp,
            config_fingerprint=cfg_fp,
            ordered_held_out_indices=tuple(int(i) for i in idx),
            ordered_y_prob_positive=tuple(float(x) for x in pos_probs),
            ordered_y_pred=tuple(int(x) for x in preds),
            sample_count=len(idx),
            reservation_id=f"r{fid}",
            execution_id="e0",
            payload_sha256=sha,
            _hmac_tag=tag,
        )
        assert rec.verify_integrity()
        oof_p[idx] = pos_probs
        oof_c[idx] = preds
        fold_evals.append(
            evaluate_binary_predictions(
                y_true=y_all[idx],
                y_pred=preds,
                y_prob_positive=pos_probs,
                decision_threshold=APPROVED_DECISION_THRESHOLD,
                derive_predictions_from_probabilities=False,
                evaluation_scope="development_cv_fold",
                fold_index=fid,
                split_fingerprint=split_fp,
            )
        )
    gagg = aggregate_grouped_cv_metrics(
        fold_evals,
        expected_n_splits=EXPECTED_N_SPLITS,
        expected_cv_protocol_version=CV_PROTOCOL_VERSION,
        expected_split_fingerprint=split_fp,
    )
    assert gagg.total_sample_count == n_total
    pe = evaluate_binary_predictions(
        y_true=y_all,
        y_pred=oof_c,
        y_prob_positive=oof_p,
        decision_threshold=APPROVED_DECISION_THRESHOLD,
        derive_predictions_from_probabilities=False,
        evaluation_scope="development_cv_oof",
        fold_index=None,
        split_fingerprint=split_fp,
    )
    rb = compute_reliability_bins(y_all, oof_p, num_bins=10)
    assert abs(rb["reconstructed_ece"] - pe.calibration_summary["expected_calibration_error"]) < 1e-12
    lm = compute_landmark_diagnostics(
        y_true=y_all,
        y_prob_positive=oof_p,
        y_pred=oof_c,
        prediction_months=months,
        split_fingerprint=split_fp,
    )
    assert lm["observed_prediction_months"] == [0, 6, 12]
    assert lm["total_rows_covered"] == n_total
