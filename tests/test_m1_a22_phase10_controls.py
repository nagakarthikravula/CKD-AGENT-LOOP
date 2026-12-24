"""Focused non-fitting infrastructure & security tests for Phase 10 (M1-A22).

ZERO predictive estimator fitting occurs in this test module. Uses only non-fitting transformers,
disposable ledgers, disposable artifact roots, and disposable local MLflow stores.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.dummy import DummyClassifier
from sklearn.preprocessing import StandardScaler

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.phase10_artifacts import (
    EXECUTION_PURPOSE_CV_REPRODUCTION,
    EXECUTION_PURPOSE_FULL_DEV_REFIT,
    PHASE10_AUTHORIZATION_REFERENCE,
    PHASE10_MANIFEST_SCHEMA_VERSION,
    PHASE10_SERIALIZATION_FORMAT,
    ArtifactError,
    check_dependency_compatibility,
    create_phase10_authorization_handle,
    current_dependency_versions,
    inspect_pipeline_no_raw_data_leak,
    load_phase10_authorized_research_dataset,
    load_trusted_local_pipeline_artifact,
    validate_manifest_dict,
    validate_safe_artifact_identifier,
)
from ml.phase10_mlflow import (
    ensure_local_experiment,
    finish_local_run,
    start_local_run,
    verify_mlflow_runs_retrieval,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    M1_A18_AUTHORIZATION_REFERENCE,
    M1_A20_AUTHORIZATION_REFERENCE,
    M1_A21_AUTHORIZATION_REFERENCE,
    M1_A21_R01_APPROVED_CEILING,
    M1_A21_R01_AUTHORIZATION_REFERENCE,
    M1_A22_APPROVED_CEILING,
    M1_A22_AUTHORIZATION_REFERENCE,
    activate_m1_a22_phase10_authorization,
    close_m1_a22_phase10_authorization,
    predictive_fit_tripwire,
    reserve_fit_in_ledger,
)
from ml.training_validation import (
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    ResearchTrainingExecutionContext,
    TrainingErrorCode,
    TrainingPipelineError,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _build_closed_m1_a21_r01_ledger_fixture(tmp_path: Path) -> Path:
    src = DEFAULT_ASSIGNMENT_LEDGER_PATH
    dst = tmp_path / "assignment_fit_ledger.json"
    data = json.loads(src.read_text(encoding="utf-8"))
    if data.get("authorization_reference") == M1_A22_AUTHORIZATION_REFERENCE:
        kept_res = {
            rid: rinfo
            for rid, rinfo in data["reservations"].items()
            if rinfo.get("authorization_reference") != M1_A22_AUTHORIZATION_REFERENCE
        }
        prior = data.get("prior_authorization_records", {})
        fixture = {
            "ledger_version": data["ledger_version"],
            "ledger_scope": data["ledger_scope"],
            "assignment_id": data["assignment_id"],
            "authorization_reference": M1_A21_R01_AUTHORIZATION_REFERENCE,
            "historical_imported_usage": data["historical_imported_usage"],
            "historical_imported_breakdown": data["historical_imported_breakdown"],
            "historical_import_provenance": data["historical_import_provenance"],
            "original_assignment_ceiling": M1_A21_R01_APPROVED_CEILING,
            "current_authorization_allowance": 10,
            "total_current_attempts": len(kept_res),
            "successful_attempts": len(kept_res),
            "failed_attempts": 0,
            "interrupted_unresolved_attempts": 0,
            "active_pending_attempts": 0,
            "authorization_state": "CLOSED",
            "reservations": kept_res,
            "policy_transition": prior.get("m1_a21_r01_policy_transition"),
            "phase9_r01_policy_transition": prior.get("m1_a21_r01_policy_transition"),
            "closure_record": prior.get("m1_a21_r01_closure_record"),
            "phase9_r01_closure_record": prior.get("m1_a21_r01_closure_record"),
        }
        dst.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    else:
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return dst


def _valid_manifest_sample(artifact_id: str = "art_test_cv_fold0", rel_uri: str = "r1/e1/cv/fold_0/pipeline.joblib", sha: str = "a" * 64, size: int = 123) -> dict:
    return {
        "manifest_schema_version": PHASE10_MANIFEST_SCHEMA_VERSION,
        "artifact_id": artifact_id,
        "artifact_role": "CV_FOLD_PIPELINE",
        "execution_purpose": EXECUTION_PURPOSE_CV_REPRODUCTION,
        "model_type": "logistic_regression",
        "campaign_id": "cmp_test",
        "trial_id": "trial_test",
        "run_id": "r1",
        "experiment_id": "e1",
        "fold_id": 0,
        "fold_status": "FOLD_0_OF_5",
        "dataset_canonical_fingerprint": "5" * 64,
        "raw_dataset_sha256": "f" * 64,
        "preprocessing_protocol_version": "v2-train-pipeline-1.0",
        "requested_config_fingerprint": "1" * 64,
        "effective_config_sha256": "2" * 64,
        "training_row_count": 16800,
        "training_patient_count": 5600,
        "transformed_feature_count": 42,
        "class_semantics": {"0": "neg", "1": "pos"},
        "decision_threshold": 0.5,
        "reservation_id": "res_0",
        "authorization_reference": PHASE10_AUTHORIZATION_REFERENCE,
        "serialization_format": PHASE10_SERIALIZATION_FORMAT,
        "artifact_filename": "pipeline.joblib",
        "artifact_relative_uri": rel_uri,
        "artifact_size_bytes": size,
        "artifact_sha256": sha,
        "dependency_versions": current_dependency_versions(),
        "created_at_utc": "2026-12-21T00:00:00+00:00",
        "provenance_mode": "LOCAL_SUPERVISED_RESEARCH_ONLY",
        "production_lineage_eligible": False,
        "verification_status": "VERIFIED_TRUSTED_RELOAD_PASSED",
    }


def test_phase10_dataset_access_and_expired_refs_denied() -> None:
    with pytest.raises(DataPipelineError) as exc:
        load_phase10_authorized_research_dataset()
    assert exc.value.code == DataErrorCode.DATA_ACCESS_DENIED

    for expired in (M1_A18_AUTHORIZATION_REFERENCE, M1_A20_AUTHORIZATION_REFERENCE, M1_A21_AUTHORIZATION_REFERENCE, M1_A21_R01_AUTHORIZATION_REFERENCE):
        with pytest.raises(DataPipelineError):
            create_phase10_authorization_handle(authorization_reference=expired)
        with pytest.raises(DataPipelineError):
            load_phase10_authorized_research_dataset(
                research_mode_enabled=True,
                phase10_data_authorized=True,
                authorization_reference=expired,
            )

    h = create_phase10_authorization_handle(authorization_reference=PHASE10_AUTHORIZATION_REFERENCE)
    h.close(reason="TEST")
    with pytest.raises(DataPipelineError):
        load_phase10_authorized_research_dataset(
            research_mode_enabled=True,
            phase10_data_authorized=True,
            authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
            authorization_handle=h,
        )


def test_artifact_id_traversal_manifest_and_role_validation() -> None:
    assert validate_safe_artifact_identifier("run_m1a22_phase10") == "run_m1a22_phase10"
    for bad in ("../escape", "a/b", "a\\b", "CON", "foo..", "bar.", "", "c:evil"):
        with pytest.raises(ArtifactError):
            validate_safe_artifact_identifier(bad)

    m_ok = _valid_manifest_sample()
    validate_manifest_dict(m_ok)

    # Baselines excluded
    m_base = dict(m_ok, model_type="dummy_prior")
    with pytest.raises(ArtifactError) as exc:
        validate_manifest_dict(m_base)
    assert exc.value.code == "BASELINE_EXCLUDED"

    # Production lineage prohibited
    m_prod = dict(m_ok, production_lineage_eligible=True)
    with pytest.raises(ArtifactError):
        validate_manifest_dict(m_prod)

    # Unsupported serialization format rejected
    m_fmt = dict(m_ok, serialization_format="pickle-v2")
    with pytest.raises(ArtifactError) as exc2:
        validate_manifest_dict(m_fmt)
    assert exc2.value.code == "UNSUPPORTED_FORMAT"

    # CV vs FULL_DEVELOPMENT_REFIT fold separation
    m_full_bad = dict(m_ok, execution_purpose=EXECUTION_PURPOSE_FULL_DEV_REFIT, fold_id=5)
    with pytest.raises(ArtifactError):
        validate_manifest_dict(m_full_bad)
    m_full_ok = dict(
        m_ok,
        execution_purpose=EXECUTION_PURPOSE_FULL_DEV_REFIT,
        fold_id=None,
        fold_status="NOT_APPLICABLE_FULL_DEVELOPMENT_REFIT",
    )
    validate_manifest_dict(m_full_ok)


def test_trusted_loader_denies_untrusted_traversal_checksum_size_and_deps(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    art_dir = root / "r1" / "e1" / "cv" / "fold_0"
    art_dir.mkdir(parents=True)

    # Non-predictive transformer only (zero predictive estimator fitting!)
    sc = StandardScaler().fit(np.array([[1.0], [2.0], [3.0]]))
    art_file = art_dir / "pipeline.joblib"
    joblib.dump(sc, art_file, compress=3, protocol=5)
    raw = art_file.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    sz = len(raw)

    rel_uri = "r1/e1/cv/fold_0/pipeline.joblib"
    manifest = _valid_manifest_sample(rel_uri=rel_uri, sha=sha, size=sz)
    m_path = art_dir / "manifest.json"
    m_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    m_path.write_bytes(m_bytes)
    m_sha = hashlib.sha256(m_bytes).hexdigest()

    good_idx = {
        "art_test_cv_fold0": {
            "artifact_relative_uri": rel_uri,
            "artifact_sha256": sha,
            "artifact_size_bytes": sz,
            "manifest_sha256": m_sha,
        }
    }

    # Positive bounded load works
    loaded, loaded_m = load_trusted_local_pipeline_artifact(
        artifact_id="art_test_cv_fold0", artifacts_root=root, trusted_index_records=good_idx
    )
    assert isinstance(loaded, StandardScaler)
    assert loaded_m["artifact_id"] == "art_test_cv_fold0"

    # Absent from trusted index rejected before deserialization
    with pytest.raises(ArtifactError) as e1:
        load_trusted_local_pipeline_artifact(artifact_id="art_test_cv_fold0", artifacts_root=root, trusted_index_records={})
    assert e1.value.code == "UNTRUSTED_ARTIFACT"

    # Path traversal rejected
    bad_idx_trav = {"art_test_cv_fold0": dict(good_idx["art_test_cv_fold0"], artifact_relative_uri="../outside.joblib")}
    with pytest.raises(ArtifactError) as e2:
        load_trusted_local_pipeline_artifact(artifact_id="art_test_cv_fold0", artifacts_root=root, trusted_index_records=bad_idx_trav)
    assert e2.value.code == "PATH_TRAVERSAL_REJECTED"

    # Checksum mismatch rejected
    bad_idx_sha = {"art_test_cv_fold0": dict(good_idx["art_test_cv_fold0"], artifact_sha256="0" * 64)}
    with pytest.raises(ArtifactError):
        load_trusted_local_pipeline_artifact(artifact_id="art_test_cv_fold0", artifacts_root=root, trusted_index_records=bad_idx_sha)

    # Size mismatch rejected
    bad_idx_sz = {"art_test_cv_fold0": dict(good_idx["art_test_cv_fold0"], artifact_size_bytes=sz + 10)}
    with pytest.raises(ArtifactError):
        load_trusted_local_pipeline_artifact(artifact_id="art_test_cv_fold0", artifacts_root=root, trusted_index_records=bad_idx_sz)

    # Dependency mismatch rejected
    bad_deps = dict(current_dependency_versions(), scikit_learn="0.0.1")
    with pytest.raises(ArtifactError) as e3:
        check_dependency_compatibility(bad_deps)
    assert e3.value.code == "DEPENDENCY_MISMATCH"

    # Raw DataFrame retention detector catches leaks
    class _LeakyObj:
        def __init__(self) -> None:
            self.raw_df = pd.DataFrame({"a": [1]})

    leak_rep = inspect_pipeline_no_raw_data_leak(_LeakyObj())
    assert leak_rep["raw_data_retention_detected"] is True


def test_local_mlflow_tracking_undefined_metrics_and_retrieval(tmp_path: Path) -> None:
    mlruns = tmp_path / "mlruns"
    uri, exp_id = ensure_local_experiment(mlruns_dir=mlruns, experiment_name="ckd-p10-unit-test")
    assert uri.startswith("file:")

    parent_c, parent_rid = start_local_run(
        tracking_uri=uri,
        experiment_id=exp_id,
        run_name="unit_parent",
        tags={"ckd.production_lineage_eligible": "false", "ckd.run_role": "CAMPAIGN_PARENT"},
        params={"mode": "nonfitting_test"},
    )
    child_c, child_rid = start_local_run(
        tracking_uri=uri,
        experiment_id=exp_id,
        run_name="unit_child",
        tags={
            "mlflow.parentRunId": parent_rid,
            "ckd.reservation_id": "res_unit_0",
            "ckd.artifact_sha256": "a" * 64,
            "ckd.production_lineage_eligible": "false",
        },
        params={"fold_id": 0},
    )
    finish_local_run(
        child_c,
        child_rid,
        metrics={"auroc": 0.8, "precision": None},  # None must NOT be logged as 0.0!
        metric_prefix="fold.",
        undefined_reasons={"precision": "zero_predicted_positives"},
        json_artifacts={"info.json": {"ok": True}},
    )
    finish_local_run(parent_c, parent_rid, status="FINISHED")

    # Verify precision was NOT converted to 0.0
    fetched = child_c.get_run(child_rid)
    assert "fold.auroc" in fetched.data.metrics
    assert "fold.precision" not in fetched.data.metrics

    ver = verify_mlflow_runs_retrieval(
        tracking_uri=uri,
        experiment_id=exp_id,
        expected_runs=[
            {"run_id": parent_rid, "expected_status": "FINISHED"},
            {
                "run_id": child_rid,
                "expected_parent_run_id": parent_rid,
                "expected_reservation_id": "res_unit_0",
                "expected_artifact_sha256": "a" * 64,
                "expected_status": "FINISHED",
            },
        ],
    )
    assert ver["all_verified"] is True


def test_phase10_ledger_transition_88_to_106_to_closed_and_worker_rejection(tmp_path: Path) -> None:
    ledger = _build_closed_m1_a21_r01_ledger_fixture(tmp_path)
    fps = {
        "logistic_regression": "9" * 64,
        "random_forest": "8" * 64,
        "xgboost": "7" * 64,
    }
    snap, trans = activate_m1_a22_phase10_authorization(
        ledger,
        dataset_canonical_fingerprint="5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2",
        split_fingerprint="904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35",
        approved_model_config_fingerprints=fps,
        approved_execution_identities=("e1", "e2", "e3", "e4", "e5", "e6"),
    )
    assert snap.original_assignment_ceiling == M1_A22_APPROVED_CEILING == 106
    assert snap.total_cumulative_used == 88
    assert snap.effective_allowance() == 18
    assert trans["original_dummy_fold0_preserved"] == "cmp_m1a21_p9__trial_p9_dummy_prior__principal__fold0"

    # Double activation denied
    with pytest.raises(TrainingPipelineError):
        activate_m1_a22_phase10_authorization(
            ledger,
            dataset_canonical_fingerprint="5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2",
            split_fingerprint="904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35",
            approved_model_config_fingerprints=fps,
            approved_execution_identities=("e1",),
        )

    closed_snap, closure = close_m1_a22_phase10_authorization(ledger, closure_reason="UNIT_TEST_CLOSE")
    assert closed_snap.authorization_state == "CLOSED"
    assert closure["effective_remaining_after_closure"] == 0
    with pytest.raises(TrainingPipelineError):
        reserve_fit_in_ledger(
            ledger, reservation_id="fail_res", execution_id="fail_exec", model_type="xgboost", fold_id=0
        )

    # Predictive entry denied by tripwire
    with predictive_fit_tripwire() as tw:
        with pytest.raises(TrainingPipelineError) as exc:
            DummyClassifier(strategy="prior").fit(np.zeros((4, 1)), np.array([0, 1, 0, 1]))
        assert exc.value.code == TrainingErrorCode.AUTHORIZATION_DENIED
    assert tw.blocked_invocations == 1

    # Worker CLI rejects closed live ledger
    err_json = tmp_path / "p10_err.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "ml.phase10_worker",
            "--model-type",
            "logistic_regression",
            "--trial-id",
            "trial_logreg_balanced",
            "--authorization-reference",
            PHASE10_AUTHORIZATION_REFERENCE,
            "--mlflow-campaign-parent-run-id",
            "dummy_parent",
            "--mlruns-dir",
            str(tmp_path / "mlruns"),
            "--artifacts-root",
            str(tmp_path / "artifacts"),
            "--result-json-path",
            str(err_json),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    parsed = json.loads(err_json.read_text(encoding="utf-8"))
    assert parsed["status"] == "FAILED"
