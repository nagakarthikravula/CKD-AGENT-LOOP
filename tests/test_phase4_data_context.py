"""Phase 4 tests for Categories H & J: DatasetContext alignment, mutation safety, and isolation."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_validator import validate_development_data
from scripts.verify_development_dataset import run_dataset_verification
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_dataset_context_alignment_and_defensive_copy_mutation_protection(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2)
    _, ctx = load_synthetic_from_rows(tmp_path, header, rows)

    report = validate_development_data(ctx)
    assert report.validation_status == "PASS"
    assert ctx.X.index.equals(ctx.y.index)
    assert ctx.X.index.equals(ctx.groups.index)
    assert ctx.X.index.equals(ctx.metadata.index)

    # Mutating returned X, y, groups, metadata, validation_report cannot corrupt internal state
    orig_fp = ctx.canonical_dataset_fingerprint
    x_copy = ctx.X
    x_copy.iloc[0, 0] = 999999.0
    y_copy = ctx.y
    y_copy.iloc[0] = 1 - int(y_copy.iloc[0])
    g_copy = ctx.groups
    g_copy.iloc[0] = "TAMPERED"
    m_copy = ctx.metadata
    m_copy.iloc[0, 0] = "TAMPERED-LM"
    r_copy = ctx.validation_report
    r_copy.target_distribution["positive_1"] = 999999

    ctx.verify_integrity()
    assert ctx.canonical_dataset_fingerprint == orig_fp
    assert ctx.X.iloc[0, 0] != 999999.0
    assert ctx.groups.iloc[0] != "TAMPERED"
    assert ctx.metadata.iloc[0, 0] != "TAMPERED-LM"
    assert ctx.validation_report.target_distribution["positive_1"] != 999999

    # Tampering internal _X directly must immediately invalidate context & prevent stale fingerprint
    ctx._X.iloc[0, 0] = 888888.0
    with pytest.raises(DataPipelineError) as exc:
        ctx.verify_integrity()
    assert exc.value.code == DataErrorCode.DATA_CONTEXT_INVALID


def test_direct_unvalidated_and_misaligned_context_construction_rejected(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2)
    _, valid_ctx = load_synthetic_from_rows(tmp_path, header, rows)

    # Direct construction with mismatched semantic field (no static token bypass) rejected
    bad_x_domain = valid_ctx.X
    bad_x_domain.iloc[0, bad_x_domain.columns.get_loc("sex")] = "INVALID_SEX"
    with pytest.raises(DataPipelineError) as exc_dom:
        DatasetContext(
            dataset_version=valid_ctx.dataset_version,
            feature_schema_version=valid_ctx.feature_schema_version,
            target_schema_identity=valid_ctx.target_schema_identity,
            feature_bundle=valid_ctx.feature_bundle,
            ordered_feature_names=valid_ctx.ordered_feature_names,
            raw_source_sha256=valid_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=valid_ctx.fingerprint_protocol_version,
            row_ordering_policy=valid_ctx.row_ordering_policy,
            partition_identity=valid_ctx.partition_identity,
            row_count=valid_ctx.row_count,
            patient_count=valid_ctx.patient_count,
            access_mode=valid_ctx.access_mode,
            validation_report=valid_ctx.validation_report,
            _X=bad_x_domain,
            _y=valid_ctx.y,
            _groups=valid_ctx.groups,
            _metadata=valid_ctx.metadata,
        )
    assert exc_dom.value.code == DataErrorCode.DATA_TYPE_INVALID

    # Feature-target row mismatch rejected
    with pytest.raises(DataPipelineError) as exc_row:
        DatasetContext(
            dataset_version=valid_ctx.dataset_version,
            feature_schema_version=valid_ctx.feature_schema_version,
            target_schema_identity=valid_ctx.target_schema_identity,
            feature_bundle=valid_ctx.feature_bundle,
            ordered_feature_names=valid_ctx.ordered_feature_names,
            raw_source_sha256=valid_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=valid_ctx.fingerprint_protocol_version,
            row_ordering_policy=valid_ctx.row_ordering_policy,
            partition_identity=valid_ctx.partition_identity,
            row_count=valid_ctx.row_count,
            patient_count=valid_ctx.patient_count,
            access_mode=valid_ctx.access_mode,
            validation_report=valid_ctx.validation_report,
            _X=valid_ctx.X,
            _y=valid_ctx.y.iloc[:-1],
            _groups=valid_ctx.groups,
            _metadata=valid_ctx.metadata,
        )
    assert exc_row.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # Wrong feature order rejected
    bad_x = valid_ctx.X[list(reversed(valid_ctx.ordered_feature_names))]
    with pytest.raises(DataPipelineError) as exc_ord:
        DatasetContext(
            dataset_version=valid_ctx.dataset_version,
            feature_schema_version=valid_ctx.feature_schema_version,
            target_schema_identity=valid_ctx.target_schema_identity,
            feature_bundle=valid_ctx.feature_bundle,
            ordered_feature_names=valid_ctx.ordered_feature_names,
            raw_source_sha256=valid_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=valid_ctx.fingerprint_protocol_version,
            row_ordering_policy=valid_ctx.row_ordering_policy,
            partition_identity=valid_ctx.partition_identity,
            row_count=valid_ctx.row_count,
            patient_count=valid_ctx.patient_count,
            access_mode=valid_ctx.access_mode,
            validation_report=valid_ctx.validation_report,
            _X=bad_x,
            _y=valid_ctx.y,
            _groups=valid_ctx.groups,
            _metadata=valid_ctx.metadata,
        )
    assert exc_ord.value.code == DataErrorCode.DATA_FEATURE_INVALID


def test_phase4_isolation_and_zero_side_effects(tmp_path: Path) -> None:
    phase4_modules = (
        REPO_ROOT / "ml" / "data_errors.py",
        REPO_ROOT / "ml" / "data_access.py",
        REPO_ROOT / "ml" / "data_context.py",
        REPO_ROOT / "ml" / "data_validator.py",
        REPO_ROOT / "ml" / "data_loader.py",
        REPO_ROOT / "ml" / "dataset_fingerprint.py",
    )
    prohibited_imports = {"optuna", "mlflow", "agent", "judge", "shared", "sklearn", "xgboost"}
    for py_file in phase4_modules:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0].lower() not in prohibited_imports
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0].lower() not in prohibited_imports

    # CLI synthetic verification succeeds with zero side effects
    (tmp_path / "configs" / "ml").mkdir(parents=True)
    (tmp_path / "configs" / "ml" / "development.yaml").write_text(
        (REPO_ROOT / "configs" / "ml" / "development.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rc_syn, rep_syn = run_dataset_verification(mode="synthetic", project_root=tmp_path)
    assert rc_syn == 0
    assert rep_syn["status"] == "PASS"
    assert rep_syn["side_effects"]["model_training_executed"] is False
    assert rep_syn["side_effects"]["mlflow_runs_created"] == 0

    # CLI real mode fails closed regardless of whether validation.csv canary exists
    rc_clean, rep_clean = run_dataset_verification(mode="real", project_root=tmp_path)
    assert rc_clean == 1
    assert rep_clean["error"]["error_code"] == "DATA_ACCESS_DENIED"
    assert rep_clean["side_effects"]["real_train_csv_opened"] is False

    ds_dir = tmp_path / "data" / "datasets"
    ds_dir.mkdir(parents=True)
    (ds_dir / "train.csv").write_text("canary\n", encoding="utf-8")
    (ds_dir / "validation.csv").write_text("canary\n", encoding="utf-8")
    rc_real, rep_real = run_dataset_verification(mode="real", project_root=tmp_path)
    assert rc_real == 1
    assert rep_real["error"]["error_code"] == "DATA_ACCESS_DENIED"
    assert rep_real["side_effects"]["real_train_csv_opened"] is False

    # Importing Phase 4 modules in a clean subprocess opens zero CSV files
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import pathlib; "
                "orig = pathlib.Path.open; "
                "pathlib.Path.open = lambda self, *a, **k: (_ for _ in ()).throw(AssertionError(self)) if self.suffix=='.csv' else orig(self, *a, **k); "
                "import ml.data_errors, ml.data_access, ml.dataset_fingerprint, ml.data_context, ml.data_validator, ml.data_loader; "
                "print('CLEAN_IMPORT_OK')"
            ),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CLEAN_IMPORT_OK" in proc.stdout
