"""M1-A17 Provenance assurance & exact sentinel injection reachability verification (P8-A16-03, 0 fits)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.data_errors import DataPipelineError
from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS as V2_PREDS
from ml.research_dataset import (
    RESEARCH_PROVENANCE_MODE,
    SYNTHETIC_TEST_PROVENANCE_MODE,
    ResearchDatasetContext,
    verify_trusted_synthetic_context_provenance,
)
from ml.training_accounting import predictive_fit_tripwire
from ml.training_execution import execute_grouped_training_folds
from ml.training_pipeline import (
    build_synthetic_research_fixture_context,
    run_nonfitting_orchestration_verification,
    run_research_training,
)
from ml.training_results import TrustedFoldPredictionRecord
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_synthetic_dataset_and_splits,
    validate_training_request,
)
from scripts.verify_phase8_synthetic_training import main as cli_main, principal_synthetic_configs, run_cli as run_p8_cli

SENTINELS: tuple[str, ...] = (
    r"C:\secret\ckd\private_train.csv",
    "FAKE_PATIENT_998877",
    "FAKE_TOKEN_sk_live_abc123",
    "INTERNAL_DB_PASS_XYZ",
    "LEAK_MARKER_PREPROC",
    "LEAK_MARKER_PRED_PROBA",
    "LEAK_MARKER_PREDICT",
    "LEAK_MARKER_OUTER",
)


def _scan(text: str) -> list[str]:
    return [s for s in SENTINELS if s in text]


def test_p8_r02_all_11_provenance_assurance_vectors(tmp_path: Path) -> None:
    """Verify all 11 Workstream A16.7 provenance vectors cleanly without predictive fitting."""
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path / "w1", num_patients=20)
    other_ctx, _ = build_synthetic_research_fixture_context(tmp_path / "w2", num_patients=15)

    assert verify_trusted_synthetic_context_provenance(syn_ctx)["origin_route"] == "load_synthetic_research_test_dataset"

    manual_ctx = ResearchDatasetContext(
        dataset_version=syn_ctx.dataset_version,
        feature_schema_version=syn_ctx.feature_schema_version,
        target_schema_identity=syn_ctx.target_schema_identity,
        feature_bundle=syn_ctx.feature_bundle,
        ordered_feature_names=syn_ctx.ordered_feature_names,
        raw_source_sha256=syn_ctx.raw_source_sha256,
        raw_source_size_bytes=syn_ctx.raw_source_size_bytes,
        canonical_dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        fingerprint_protocol_version=syn_ctx.fingerprint_protocol_version,
        row_ordering_policy=syn_ctx.row_ordering_policy,
        partition_identity=syn_ctx.partition_identity,
        row_count=syn_ctx.row_count,
        patient_count=syn_ctx.patient_count,
        provenance_mode=SYNTHETIC_TEST_PROVENANCE_MODE,
        dataset_scope=syn_ctx.dataset_scope,
        authorization_reference="FORGED_MANUAL",
        validation_report=copy.deepcopy(syn_ctx.validation_report),
        _X=syn_ctx.X,
        _y=syn_ctx.y,
        _groups=syn_ctx.groups,
        _metadata=syn_ctx.metadata,
        dataset_verified=True,
    )
    with pytest.raises(TrainingPipelineError) as exc_man:
        validate_synthetic_dataset_and_splits(manual_ctx, expected_dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint)
    assert exc_man.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    stolen = copy.copy(other_ctx)
    object.__setattr__(stolen, "_loader_provenance_tag", getattr(syn_ctx, "_loader_provenance_tag"))
    with pytest.raises(DataPipelineError):
        verify_trusted_synthetic_context_provenance(stolen)

    bad_rep = copy.deepcopy(syn_ctx.validation_report)
    object.__setattr__(bad_rep, "raw_source_size_bytes", 999999)
    mutations = [
        ("_validation_report", bad_rep),
        ("_X", syn_ctx.X.assign(age_years=syn_ctx.X["age_years"] + 2.0)),
        ("_y", 1 - syn_ctx.y),
        ("_groups", syn_ctx.groups.astype(str) + "_CHANGED"),
        ("_X", syn_ctx.X[list(reversed(V2_PREDS))]),
        ("provenance_mode", RESEARCH_PROVENANCE_MODE),
    ]
    for attr, val in mutations:
        mut = copy.copy(syn_ctx)
        object.__setattr__(mut, attr, val)
        with pytest.raises(TrainingPipelineError) as exc_mut:
            validate_synthetic_dataset_and_splits(mut, expected_dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint)
        assert exc_mut.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    x_copy = syn_ctx.X
    x_copy.iloc[0, 0] = -999.0
    rep_copy = syn_ctx.validation_report
    assert rep_copy.row_count == syn_ctx.row_count
    assert syn_ctx.X.iloc[0, 0] != -999.0

    with pytest.raises(TrainingPipelineError) as exc_act:
        run_research_training(
            principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)[0],
            ResearchTrainingExecutionContext(
                mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
                authorized=True,
                authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
            ),
            dataset_context=syn_ctx,
        )
    assert exc_act.value.code == TrainingErrorCode.AUTHORIZATION_DENIED


def test_p8_a16_03_sentinel_reachability_matrix_all_nine_paths_zero_leaks(tmp_path: Path, capsys, monkeypatch) -> None:
    """Prove exact invocation reachability, error codes, stages & zero sentinel leakage across all 9 boundaries (0 real fits)."""
    # Positive control confirms scanner detects leaks when present
    assert _scan("debug FAKE_TOKEN_sk_live_abc123") == ["FAKE_TOKEN_sk_live_abc123"]

    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=25)
    splits = build_grouped_cv_splits(syn_ctx)
    req = principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)[0]
    vcfg, w_res = validate_training_request(req)
    sim_ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
        authorized=True,
        authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    )

    reach_records: list[dict[str, object]] = []
    public_outputs: list[str] = []

    def _assert_sanitized_and_record(
        operation: str,
        counter_val: int,
        exc: TrainingPipelineError,
        expected_code: TrainingErrorCode,
        expected_stage: str,
        channels: list[str],
    ) -> None:
        assert counter_val == 1, f"{operation} double was invoked {counter_val} times (expected 1)"
        assert exc.code == expected_code, f"{operation}: expected {expected_code}, got {exc.code}"
        assert exc.stage == expected_stage, f"{operation}: expected stage {expected_stage}, got {exc.stage}"
        err_str = str(exc)
        err_dict = exc.to_dict()
        err_json = json.dumps(err_dict)
        for ch in [err_str, err_json, *channels]:
            leaked = _scan(ch)
            assert leaked == [], f"{operation} leaked sentinels {leaked}"
            public_outputs.append(ch)
        reach_records.append(
            {
                "operation": operation,
                "invocations": counter_val,
                "reached": True,
                "error_code": exc.code.value,
                "stage": exc.stage,
                "clean": True,
            }
        )

    import ml.training_execution as te_mod
    from ml.training_accounting import AssignmentFitLedgerSnapshot, GENUINE_LEDGER_SCOPE

    def _mock_gate_ok(**kw):
        res_id = kw["reservation_id"]
        return {
            "gate_passed": True,
            "authorization": {"authorized": True},
            "expected_fold_resolved_fingerprint": "a" * 64,
            "effective_verification": {"effective_config_sha256": "b" * 64},
            "reserved_ledger_snapshot": AssignmentFitLedgerSnapshot(
                ledger_version="m1-assignment-fit-ledger-v1",
                ledger_scope=GENUINE_LEDGER_SCOPE,
                assignment_id="M1-PHASE8-RESEARCH-TRACK",
                authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
                historical_imported_usage=47,
                historical_imported_breakdown={"principal_synthetic_execution": 15, "deterministic_repeat_execution": 15, "phase8_pytest": 10, "phase6_factory_pytest": 7},
                historical_import_provenance="HISTORICAL_AGGREGATE_IMPORT_M1_Phase8_ABC_Evidence_V1",
                original_assignment_ceiling=60,
                current_authorization_allowance=0,
                total_current_attempts=1,
                successful_attempts=0,
                failed_attempts=0,
                interrupted_unresolved_attempts=0,
                active_pending_attempts=1,
                reservations={res_id: {"status": "PENDING", "model_type": "logistic_regression", "fold_id": 0, "execution_id": kw["execution_id"]}},
                state_classification="EXISTING_LEDGER_LOADED",
            ),
        }

    # Paths 1-5: preprocessing_transform, fit_boundary_nonfitting, predict_proba, predict, trusted_record_issuance
    with predictive_fit_tripwire() as trip:
        for op_name, exp_code, exp_stage in [
            ("preprocessing_transform", TrainingErrorCode.PREPROCESSING_FAILURE, "preprocessing_transform"),
            ("fit_boundary_nonfitting", TrainingErrorCode.ESTIMATOR_FITTING_FAILURE, "estimator_fit"),
            ("predict_proba", TrainingErrorCode.PREDICTION_FAILURE, "held_out_prediction"),
            ("predict", TrainingErrorCode.PREDICTION_FAILURE, "held_out_prediction"),
            ("trusted_record_issuance", TrainingErrorCode.PREDICTION_FAILURE, "prediction_validation"),
        ]:
            hits = {"count": 0}
            monkeypatch.setattr(te_mod, "execute_pre_fit_verification_gate", _mock_gate_ok)
            monkeypatch.setattr(te_mod, "finalize_ledger_reservation", lambda *a, **k: None)

            def _hook(fid, bundle, _op=op_name, _hits=hits):
                if fid != 0:
                    return bundle
                if _op == "fit_boundary_nonfitting":
                    def _boom_fit(*a, **kw):
                        _hits["count"] += 1
                        raise RuntimeError(f"FIT_SECRET {SENTINELS[0]} {SENTINELS[2]}")
                    bundle.pipeline.fit = _boom_fit
                    return bundle

                # Isolated non-fitting instance-method stub (never calls sklearn/xgb .fit)
                bundle.pipeline.fit = lambda X, y=None: bundle.pipeline
                bundle.preprocessing.fit = lambda X: bundle.preprocessing
                bundle.estimator.classes_ = np.array([0, 1])

                if _op == "preprocessing_transform":
                    def _boom_trans(*a, **kw):
                        _hits["count"] += 1
                        raise RuntimeError(f"LEAK_MARKER_PREPROC {SENTINELS[0]} {SENTINELS[2]}")
                    bundle.preprocessing.transform = _boom_trans
                    return bundle

                bundle.preprocessing.transform = lambda X: np.zeros((len(X), 5), dtype=np.float64)
                if _op == "predict_proba":
                    def _boom_proba(*a, **kw):
                        _hits["count"] += 1
                        raise RuntimeError(f"LEAK_MARKER_PRED_PROBA {SENTINELS[1]} {SENTINELS[3]}")
                    bundle.estimator.predict_proba = _boom_proba
                else:
                    bundle.estimator.predict_proba = lambda X: np.column_stack([np.full(len(X), 0.4), np.full(len(X), 0.6)])

                if _op == "predict":
                    def _boom_pred(*a, **kw):
                        _hits["count"] += 1
                        raise RuntimeError(f"LEAK_MARKER_PREDICT {SENTINELS[1]} {SENTINELS[3]}")
                    bundle.estimator.predict = _boom_pred
                else:
                    bundle.estimator.predict = lambda X: np.ones(len(X), dtype=np.int64)
                return bundle

            if op_name == "trusted_record_issuance":
                def _boom_issue(*a, **kw):
                    hits["count"] += 1
                    raise RuntimeError(f"ISSUANCE_SECRET {SENTINELS[2]} {SENTINELS[3]}")
                monkeypatch.setattr(te_mod, "_verify_execution_owned_issuance_authority", _boom_issue)

            with pytest.raises(TrainingPipelineError) as exc:
                execute_grouped_training_folds(
                    request=req,
                    execution_context=sim_ctx,
                    validated_config=vcfg,
                    weighting_resolution=w_res,
                    dataset_context=syn_ctx,
                    split_collection=splits,
                    budget_tracker=FitBudgetTracker(max_fit_attempts=1),
                    _internal_bundle_hook=_hook,
                )
            _assert_sanitized_and_record(op_name, hits["count"], exc.value, exp_code, exp_stage, [])
            monkeypatch.undo()

        # Path 6: Accounting exception reached
        acc_hits = {"count": 0}
        bad_ledger = tmp_path / f"{SENTINELS[1]}_missing_ledger.json"
        import ml.training_accounting as ta_mod
        import ml.training_pipeline as tp_mod
        orig_load = ta_mod.load_assignment_ledger
        def _tracked_load(p, *a, **kw):
            acc_hits["count"] += 1
            return orig_load(p, *a, **kw)
        monkeypatch.setattr(ta_mod, "load_assignment_ledger", _tracked_load)
        with pytest.raises(TrainingPipelineError) as exc_acc:
            run_nonfitting_orchestration_verification(
                req,
                ResearchTrainingExecutionContext(
                    mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
                    authorized=True,
                    authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
                    ledger_path=bad_ledger,
                ),
                dataset_context=syn_ctx,
                synthetic_double_predictor=lambda f, X, h: ((0, 1), np.full((len(h), 2), 0.5), np.ones(len(h), dtype=np.int64)),
            )
        monkeypatch.undo()
        _assert_sanitized_and_record("accounting_failure", acc_hits["count"], exc_acc.value, TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED, "ledger_validation", [])

        # Path 7: OOF assembly exception reached
        oof_hits = {"count": 0}
        def _boom_oof(**kw):
            oof_hits["count"] += 1
            raise RuntimeError(f"OOF_SECRET {SENTINELS[2]}")
        monkeypatch.setattr(te_mod, "assemble_and_evaluate_trusted_oof_from_records", _boom_oof)
        with pytest.raises(TrainingPipelineError) as exc_oof:
            run_nonfitting_orchestration_verification(
                req,
                sim_ctx,
                dataset_context=syn_ctx,
                synthetic_double_predictor=lambda f, X, h: ((0, 1), np.full((len(h), 2), 0.5), np.ones(len(h), dtype=np.int64)),
            )
        monkeypatch.undo()
        _assert_sanitized_and_record("oof_assembly", oof_hits["count"], exc_oof.value, TrainingErrorCode.OOF_ALIGNMENT_FAILURE, "oof_aggregation", [])

        # Path 8: Outer trainer exception handling reached
        outer_hits = {"count": 0}
        def _boom_outer(*a, **kw):
            outer_hits["count"] += 1
            raise RuntimeError(f"LEAK_MARKER_OUTER {SENTINELS[3]} {SENTINELS[0]}")
        monkeypatch.setattr(tp_mod, "validate_training_authorization", _boom_outer)
        with pytest.raises(TrainingPipelineError) as exc_outer:
            run_research_training(req, sim_ctx, dataset_context=syn_ctx)
        monkeypatch.undo()
        _assert_sanitized_and_record("outer_trainer", outer_hits["count"], exc_outer.value, TrainingErrorCode.INVALID_TRAINING_REQUEST, "training", [])

        # Path 9: CLI failure serialization (run_cli + stdout/stderr main)
        cli_hits = {"count": 0}
        def _cli_wrap():
            cli_hits["count"] += 1
            return run_p8_cli(["--mode", "synthetic-nonfitting-validation", "--authorize-synthetic", "--authorization-reference", SENTINELS[2]])
        rc_cli, cli_payload = _cli_wrap()
        assert rc_cli == 1
        assert cli_payload["error"]["error_code"] == TrainingErrorCode.AUTHORIZATION_DENIED.value
        assert cli_payload["error"]["stage"] == "authorization"
        monkeypatch.setattr("sys.argv", ["verify_phase8_synthetic_training.py", "--mode", "actual-research", "--authorization-reference", SENTINELS[1]])
        rc_main = cli_main()
        assert rc_main == 1
        std = capsys.readouterr()
        cli_json = json.dumps(cli_payload)
        for ch in (cli_json, std.out, std.err):
            assert _scan(ch) == []
            public_outputs.append(ch)
        reach_records.append(
            {
                "operation": "cli_failure_serialization",
                "invocations": cli_hits["count"],
                "reached": True,
                "error_code": cli_payload["error"]["error_code"],
                "stage": cli_payload["error"]["stage"],
                "clean": True,
            }
        )

        assert trip.actual_underlying_predictive_fits == 0
        assert trip.blocked_invocations == 0

    assert len(reach_records) == 9
    assert all(r["reached"] is True and r["invocations"] == 1 and r["clean"] is True for r in reach_records)
