"""Phase 5 end-to-end integration and CLI safety tests."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.phase5_preparation import (
    load_phase5_authorized_research_dataset,
    verify_phase5_preparation,
    verify_phase5_preparation_on_context,
)
from ml.research_dataset import init_access_telemetry, load_synthetic_research_test_dataset
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes
from scripts.verify_phase5_preparation import run_cli


def _make_ctx(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    ws = tmp_path / "ws"
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, ws / "data" / "schema" / fname)
    payload = _generate_synthetic_v2_like_csv_bytes(num_patients=20)
    sha = hashlib.sha256(payload).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(payload)
    return load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )


def test_phase5_preparation_ten_fold_profiles_on_synthetic_context(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    res = verify_phase5_preparation_on_context(ctx, verify_preprocessing_reproducibility=True)
    assert res["fold_profile_count"] == 10
    assert len(res["ten_fold_profile_summaries"]) == 10
    assert res["preprocessing_reproducibility_status"] == "PASS"
    assert res["preprocessing_reproducibility_all_passed"] is True
    assert res["fitted_instances_distinct_verification"]["live_identity_check_used"] is True
    assert res["fitted_instances_distinct_verification"]["id_reuse_free"] is True
    assert res["fitted_instances_distinct_verification"]["distinct_instance_count"] == 10
    assert res["cv_reproducibility"]["reproducible"] is True
    assert res["predictive_models_fitted"] == 0
    assert res["mlflow_runs_created"] == 0
    for s in res["ten_fold_profile_summaries"]:
        assert s["all_outputs_finite_and_non_missing"] is True
        assert s["fresh_reproducibility_status"] == "PASS"
        assert s["fresh_reproducibility_verified"] is True


def test_p5_obs_01_shared_instance_reuse_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P5-OBS-01: Live pairwise identity verification catches shared fitted_preprocessor reuse."""
    import ml.phase5_preparation as p5p
    from ml.preprocessing import PreprocessingProfile, prepare_fold

    ctx = _make_ctx(tmp_path)
    shared_pipe = None
    orig_prepare = prepare_fold

    def _inject_shared_pipe(dataset_context, fold_split, *, profile):
        nonlocal shared_pipe
        out = orig_prepare(dataset_context, fold_split, profile=profile)
        if profile == PreprocessingProfile.SCALED_LINEAR:
            if shared_pipe is None:
                shared_pipe = out.fitted_preprocessor
            else:
                object.__setattr__(out, "fitted_preprocessor", shared_pipe)
        return out

    monkeypatch.setattr(p5p, "prepare_fold", _inject_shared_pipe)
    with pytest.raises(DataPipelineError) as exc_shared:
        verify_phase5_preparation_on_context(ctx, verify_preprocessing_reproducibility=False)
    assert exc_shared.value.code == DataErrorCode.DATA_CONTEXT_INVALID


def test_p5_obs_02_reproducibility_state_semantics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P5-OBS-02: Disabled checks report NOT_EXECUTED; mismatches report FAIL; incomplete never PASS."""
    import ml.phase5_preparation as p5p
    from ml.phase5_preparation import evaluate_reproducibility_states
    from ml.preprocessing import prepare_fold

    ctx = _make_ctx(tmp_path)
    # Disabled verification reports NOT_EXECUTED (never True)
    res_disabled = verify_phase5_preparation_on_context(ctx, verify_preprocessing_reproducibility=False)
    assert res_disabled["preprocessing_reproducibility_status"] == "NOT_EXECUTED"
    assert res_disabled["preprocessing_reproducibility_all_passed"] is False
    for s in res_disabled["ten_fold_profile_summaries"]:
        assert s["fresh_reproducibility_status"] == "NOT_EXECUTED"
        assert s["fresh_reproducibility_verified"] is None

    # Incomplete or failed aggregate state classification
    inc = evaluate_reproducibility_states(["PASS"] * 9 + ["NOT_EXECUTED"], expected_count=10)
    assert inc["status"] == "NOT_EXECUTED" and inc["all_passed"] is False
    fail_agg = evaluate_reproducibility_states(["PASS"] * 9 + ["FAIL"], expected_count=10)
    assert fail_agg["status"] == "FAIL" and fail_agg["all_passed"] is False

    # Executed mismatch reports FAIL and raises cleanly by default
    call_idx = 0
    orig_prepare = prepare_fold

    def _corrupt_second_pass(dataset_context, fold_split, *, profile):
        nonlocal call_idx
        out = orig_prepare(dataset_context, fold_split, profile=profile)
        call_idx += 1
        if call_idx == 2:
            arr = out.X_train_transformed
            arr[0, 0] += 100.0
            arr.setflags(write=False)
            object.__setattr__(out, "_X_train_transformed", arr)
        return out

    monkeypatch.setattr(p5p, "prepare_fold", _corrupt_second_pass)
    with pytest.raises(DataPipelineError) as exc_fail:
        verify_phase5_preparation_on_context(ctx, verify_preprocessing_reproducibility=True)
    assert exc_fail.value.code == DataErrorCode.DATA_FINGERPRINT_ERROR

    call_idx = 0
    res_fail = verify_phase5_preparation_on_context(
        ctx, verify_preprocessing_reproducibility=True, raise_on_reproducibility_failure=False
    )
    assert res_fail["preprocessing_reproducibility_status"] == "FAIL"
    assert res_fail["preprocessing_reproducibility_all_passed"] is False
    assert res_fail["ten_fold_profile_summaries"][0]["fresh_reproducibility_status"] == "FAIL"
    assert res_fail["ten_fold_profile_summaries"][0]["fresh_reproducibility_verified"] is False


def test_phase5_default_denial_and_cli_synthetic_execution() -> None:
    telem = init_access_telemetry()
    with pytest.raises(DataPipelineError) as exc1:
        load_phase5_authorized_research_dataset(access_telemetry=telem)
    assert exc1.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert telem["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"
    assert telem["actual_train_csv_opened"] is False

    telem2 = init_access_telemetry()
    with pytest.raises(DataPipelineError) as exc2:
        verify_phase5_preparation(research_mode_enabled=True, actual_data_authorized=False, access_telemetry=telem2)
    assert exc2.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert telem2["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"

    # CLI actual-phase5 fails closed without flags and NEVER opens train.csv
    rc_deny, payload_deny = run_cli(["--mode", "actual-phase5"])
    assert rc_deny == 1
    assert payload_deny["status"] == "BLOCKED_OR_FAILED"
    assert payload_deny["actual_train_csv_opened"] is False
    assert payload_deny["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"

    # CLI synthetic-test succeeds with zero actual data touched and zero models trained
    rc_syn, payload_syn = run_cli(["--mode", "synthetic-test", "--enable-research-mode"])
    assert rc_syn == 0
    assert payload_syn["status"] == "PASS"
    assert payload_syn["actual_train_csv_opened"] is False
    assert payload_syn["phase5_preparation"]["fold_profile_count"] == 10
    assert payload_syn["phase5_preparation"]["predictive_models_fitted"] == 0
    assert payload_syn["phase5_preparation"]["mlflow_runs_created"] == 0
