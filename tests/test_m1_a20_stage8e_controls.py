"""Stage 8E (M1-A20) non-fitting access, accounting transition, timeout, and boundary tests (0 predictive fits)."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    init_access_telemetry,
    load_research_development_dataset,
    verify_trusted_actual_context_provenance,
)
from ml.stage8e_verification import (
    EXPIRED_OR_NON_STAGE8E_REFS,
    STAGE8E_AUTHORIZATION_REFERENCE,
    create_stage8e_authorization_handle,
    load_stage8e_authorized_research_dataset,
)
from ml.training_accounting import (
    M1_A18_AUTHORIZATION_REFERENCE,
    M1_A20_AUTHORIZATION_REFERENCE,
    activate_m1_a18_synthetic_authorization,
    activate_m1_a20_stage8e_authorization,
    close_m1_a18_synthetic_authorization,
    close_m1_a20_stage8e_authorization,
    finalize_ledger_reservation,
    initialize_genuine_assignment_ledger,
    predictive_fit_tripwire,
    reserve_fit_in_ledger,
)
from ml.training_pipeline import build_synthetic_research_fixture_context, run_research_training
from ml.training_supervision import SupervisedCampaignConfig, WORKER_KIND_GENUINE_PREDICTIVE, SupervisedWorkerSpec, FUTURE_GENUINE_WORKER_OP, run_supervised_campaign
from ml.training_validation import (
    ACTUAL_DEV_EXECUTION_SCOPE,
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_actual_development_dataset_and_splits,
    validate_training_authorization,
    validate_training_request,
)


def _create_closed_m1a18_disposable_ledger(tmp_ledger: Path) -> None:
    initialize_genuine_assignment_ledger(tmp_ledger, authorization_reference=APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE)
    activate_m1_a18_synthetic_authorization(tmp_ledger)
    for model_type, exec_id in (
        ("logistic_regression", "cmp_m1a18_syn__trial_logreg_balanced__principal"),
        ("random_forest", "cmp_m1a18_syn__trial_rf_balanced_sub__principal"),
        ("xgboost", "cmp_m1a18_syn__trial_xgb_fixed_spw2__principal"),
    ):
        for fid in range(5):
            rid = f"{exec_id}__fold_{fid}__test"
            reserve_fit_in_ledger(tmp_ledger, reservation_id=rid, execution_id=exec_id, model_type=model_type, fold_id=fid)
            finalize_ledger_reservation(tmp_ledger, reservation_id=rid, final_status="SUCCEEDED")
    close_m1_a18_synthetic_authorization(tmp_ledger, closure_reason="M1_A18_CAMPAIGN_COMPLETED")


def test_stage8e_dataset_access_controls_and_closed_handle_denied() -> None:
    telem = init_access_telemetry()
    with predictive_fit_tripwire() as trip:
        # 1. Default denial & missing handle
        with pytest.raises(DataPipelineError) as exc_def:
            load_stage8e_authorized_research_dataset(access_telemetry=telem)
        assert exc_def.value.code == DataErrorCode.DATA_ACCESS_DENIED
        assert telem["actual_train_csv_opened"] is False

        # 2. Expired M1-A10..M1-A19 & simulation tokens denied before disk access
        handle = create_stage8e_authorization_handle(authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE)
        for bad_ref in (*EXPIRED_OR_NON_STAGE8E_REFS, "SIMULATION_ONLY_TEST_01", "", None):
            with pytest.raises(DataPipelineError) as exc_ref:
                load_stage8e_authorized_research_dataset(
                    research_mode_enabled=True,
                    stage8e_data_authorized=True,
                    authorization_reference=bad_ref,
                    authorization_handle=handle,
                    access_telemetry=telem,
                )
            assert exc_ref.value.code == DataErrorCode.DATA_ACCESS_DENIED
            assert telem["actual_train_csv_opened"] is False

        # 3. Closed handle denied before disk access
        handle.close(reason="TEST_CLOSED")
        with pytest.raises(DataPipelineError) as exc_closed:
            load_stage8e_authorized_research_dataset(
                research_mode_enabled=True,
                stage8e_data_authorized=True,
                authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE,
                authorization_handle=handle,
                access_telemetry=telem,
            )
        assert exc_closed.value.code == DataErrorCode.DATA_ACCESS_DENIED
        assert telem["actual_train_csv_opened"] is False

        # 4. Path, hash, scope, schema overrides denied before disk access
        for bad_kw in (
            {"dataset_relative_path": "data/datasets/validation.csv"},
            {"dataset_scope": "OFFICIAL_VALIDATION"},
            {"dataset_scope": "RESTRICTED_FINAL"},
            {"dataset_scope": "OPTIONAL_TARGETS"},
            {"expected_raw_sha256": "0" * 64},
            {"expected_size_bytes": 123},
            {"expected_canonical_fingerprint": "f" * 64},
            {"verify_source_schemas": False},
        ):
            kw = {
                "research_mode_enabled": True,
                "actual_data_authorized": True,
                "authorization_reference": STAGE8E_AUTHORIZATION_REFERENCE,
                "dataset_scope": RESEARCH_DATASET_SCOPE,
                "dataset_relative_path": AUTHORIZED_DEV_DATASET_RELPATH,
                "expected_raw_sha256": EXPECTED_RAW_TRAIN_SHA256,
                "expected_size_bytes": EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
                "expected_canonical_fingerprint": EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
                "verify_source_schemas": True,
                "access_telemetry": telem,
            }
            kw.update(bad_kw)
            with pytest.raises(DataPipelineError):
                load_research_development_dataset(**kw)  # type: ignore[arg-type]
            assert telem["actual_train_csv_opened"] is False
        assert trip.actual_underlying_predictive_fits == 0


def test_stage8e_ledger_transition_bounds_and_provenance_isolation(tmp_path: Path) -> None:
    disp_ledger = tmp_path / "stage8e_disp_ledger.json"
    _create_closed_m1a18_disposable_ledger(disp_ledger)

    # Activation transitions closed 62/62 -> active 62/77 with +15 allowance
    active_snap, receipt = activate_m1_a20_stage8e_authorization(
        disp_ledger,
        dataset_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
        split_fingerprint="904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35",
        approved_model_config_fingerprints={"logistic_regression": "a" * 64},
    )
    assert active_snap.original_assignment_ceiling == 77
    assert active_snap.current_authorization_allowance == 15
    assert active_snap.total_cumulative_used == 62
    assert active_snap.effective_allowance() == 15
    assert receipt["previous_cumulative_ceiling"] == 62
    assert receipt["new_cumulative_ceiling"] == 77

    # Synthetic context rejected by actual provenance verifier and actual trainer
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path / "syn_ws", num_patients=20)
    with pytest.raises(DataPipelineError):
        verify_trusted_actual_context_provenance(syn_ctx)
    with pytest.raises(TrainingPipelineError) as exc_prov:
        validate_actual_development_dataset_and_splits(syn_ctx, expected_dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint)
    assert exc_prov.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    # Execution scope mismatch and wrong mode rejected
    bad_scope_req = ResearchTrainingRequest(
        campaign_id="cmp_m1a20_test",
        trial_id="trial_logreg_balanced",
        model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2"},
        weighting_policy="balanced",
        dataset_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    )
    with pytest.raises(TrainingPipelineError) as exc_sc:
        validate_training_request(bad_scope_req, allowed_execution_scopes=(ACTUAL_DEV_EXECUTION_SCOPE,))
    assert exc_sc.value.code == TrainingErrorCode.INVALID_TRAINING_REQUEST

    # Timeout bounds: default >600s rejected; Stage 8E allows <=1200s/3600s and rejects >1200s/3600s
    with pytest.raises(TrainingPipelineError) as exc_t600:
        SupervisedCampaignConfig(per_model_timeout_seconds=1200.0, cumulative_timeout_seconds=3600.0, stage8e_actual_mode=False)
    assert exc_t600.value.code == TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED

    cfg_8e = SupervisedCampaignConfig(
        per_model_timeout_seconds=1200.0,
        cumulative_timeout_seconds=3600.0,
        stage8e_actual_mode=True,
    )
    assert cfg_8e.per_model_timeout_seconds == 1200.0
    assert cfg_8e.cumulative_timeout_seconds == 3600.0
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(per_model_timeout_seconds=1201.0, cumulative_timeout_seconds=3600.0, stage8e_actual_mode=True)
    with pytest.raises(TrainingPipelineError):
        SupervisedCampaignConfig(per_model_timeout_seconds=1200.0, cumulative_timeout_seconds=3601.0, stage8e_actual_mode=True)

    # Genuine supervision without stage8e_actual_mode rejects actual mode
    with pytest.raises(TrainingPipelineError) as exc_sup:
        run_supervised_campaign(
            worker_specs=[
                SupervisedWorkerSpec(
                    worker_id="w_test",
                    model_type="logistic_regression",
                    worker_kind=WORKER_KIND_GENUINE_PREDICTIVE,
                    operation=FUTURE_GENUINE_WORKER_OP,
                    campaign_id="cmp_m1a20_test",
                    trial_id="trial_logreg_balanced",
                )
            ],
            execution_context=ResearchTrainingExecutionContext(
                mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
                authorized=True,
                authorization_reference=M1_A20_AUTHORIZATION_REFERENCE,
                allow_actual_data=True,
                max_run_seconds=1200.0,
                ledger_path=disp_ledger,
            ),
            campaign_config=SupervisedCampaignConfig(stage8e_actual_mode=False),
            genuine_results_dir=tmp_path / "res",
        )
    assert exc_sup.value.code == TrainingErrorCode.AUTHORIZATION_DENIED

    # Closing Stage 8E authorization renders unused allowance inactive and fails closed afterward
    closed_snap, close_rec = close_m1_a20_stage8e_authorization(disp_ledger, closure_reason="TEST_CLOSURE")
    assert closed_snap.authorization_state == "CLOSED"
    assert closed_snap.effective_allowance() == 0
    assert close_rec["unused_capacity_rendered_inactive"] == 15

    with pytest.raises(TrainingPipelineError) as exc_post:
        validate_training_authorization(
            ResearchTrainingExecutionContext(
                mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
                authorized=True,
                authorization_reference=M1_A20_AUTHORIZATION_REFERENCE,
                allow_actual_data=True,
                max_run_seconds=1200.0,
                ledger_path=disp_ledger,
            )
        )
    assert exc_post.value.code == TrainingErrorCode.AUTHORIZATION_DENIED


def test_stage8e_worker_cli_rejects_closed_live_ledger_and_bad_args(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    out_json = tmp_path / "worker_denied.json"
    # Wrong trial_id
    p1 = subprocess.run(
        [
            sys.executable, "-B", "-m", "ml.genuine_stage8e_worker",
            "--model-type", "logistic_regression",
            "--campaign-id", "cmp_test",
            "--trial-id", "wrong_trial",
            "--authorization-reference", STAGE8E_AUTHORIZATION_REFERENCE,
            "--result-json-path", str(out_json),
        ],
        capture_output=True, text=True, check=False,
    )
    assert p1.returncode == 2

    # Wrong auth ref
    p2 = subprocess.run(
        [
            sys.executable, "-B", "-m", "ml.genuine_stage8e_worker",
            "--model-type", "logistic_regression",
            "--campaign-id", "cmp_test",
            "--trial-id", "trial_logreg_balanced",
            "--authorization-reference", M1_A18_AUTHORIZATION_REFERENCE,
            "--result-json-path", str(out_json),
        ],
        capture_output=True, text=True, check=False,
    )
    assert p2.returncode == 3

    # Closed live ledger (fails closed before opening train.csv)
    p3 = subprocess.run(
        [
            sys.executable, "-B", "-m", "ml.genuine_stage8e_worker",
            "--model-type", "logistic_regression",
            "--campaign-id", "cmp_test",
            "--trial-id", "trial_logreg_balanced",
            "--authorization-reference", STAGE8E_AUTHORIZATION_REFERENCE,
            "--result-json-path", str(out_json),
        ],
        capture_output=True, text=True, check=False,
    )
    assert p3.returncode == 1
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["status"] == "FAILED"
    assert payload["error"]["error_code"] == TrainingErrorCode.AUTHORIZATION_DENIED.value
    assert payload["error"]["stage"] in {"authorization", "ledger_validation"}
