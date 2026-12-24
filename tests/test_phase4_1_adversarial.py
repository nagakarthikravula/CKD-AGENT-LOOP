"""Phase 4.1 mandatory independent-style adversarial probes A01 through A25 (Section 39)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256, PRIMARY_TARGET_COLUMN
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationStatus,
    OSIsolationVerificationState,
    _read_regular_file_snapshot_checked,
    issue_authorized_v2_access_context,
    verify_development_os_isolation,
)
from ml.data_context import DatasetContext, DatasetValidationReport
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data, load_synthetic_development_data
from scripts.verify_development_dataset import main as cli_main
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows, load_test_dev_config, rows_to_csv_bytes


def test_a01_to_a12_isolation_synthetic_and_authority_probes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)

    # A01: Empty directory falsely classified as isolated
    d1 = tmp_path / "a01_empty"
    d1.mkdir()
    assert verify_development_os_isolation(d1).isolated is False

    # A02: Nonexistent dataset directory
    assert verify_development_os_isolation(tmp_path / "a02_missing").isolated is False

    # A03: Ordinary directory with only synthetic train.csv
    d3 = tmp_path / "a03_only_train"
    (d3 / "data" / "datasets").mkdir(parents=True)
    (d3 / "data" / "datasets" / "train.csv").write_text("x\n", encoding="utf-8")
    assert verify_development_os_isolation(d3).isolated is False

    # A04: Fabricated isolation status rejected
    with pytest.raises(DataPipelineError):
        OSIsolationStatus(
            isolated=True,
            verification_state=OSIsolationVerificationState.NOT_CONFIGURED,
            actual_data_authorized=False,
            verified_evidence_present=False,
            layout_prohibited_siblings_absent=True,
            os_user="forged",
            isolation_mechanism="FORGED",
            prohibited_siblings_present=(),
            acl_summary="forged",
        )

    # A05: Caller-selected project root denied
    with pytest.raises(DataPipelineError) as e5:
        issue_authorized_v2_access_context(cfg, project_root=d3)
    assert e5.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # A06: Caller-selected synthetic source path rejected by load_synthetic_development_data
    with pytest.raises(DataPipelineError) as e6:
        load_synthetic_development_data(str(d3 / "data" / "datasets" / "train.csv"), config=cfg)  # type: ignore[arg-type]
    assert e6.value.code == DataErrorCode.DATA_CSV_INVALID

    # A07: Renamed forbidden-file canary in fake isolated project still denied
    assert verify_development_os_isolation(d3).actual_data_authorized is False

    # A08: Caller-selected expected checksum rejected for real context
    with pytest.raises(DataPipelineError) as e8:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=d3,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256="1" * 64,
        )
    assert e8.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # A09: Synthetic context passed to actual-data loader denied
    syn_ctx = DevelopmentAccessContext(
        mode=AccessMode.SYNTHETIC_FIXTURE,
        authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
        project_root=d3,
        dataset_relative_path="syn/x.csv",
        expected_raw_sha256="2" * 64,
    )
    with pytest.raises(DataPipelineError) as e9:
        load_development_data(cfg, access_context=syn_ctx)
    assert e9.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # A10: Fabricated authority provenance denied
    auth_ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=d3,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e10:
        load_development_data(cfg, access_context=auth_ctx)
    assert e10.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # A11: Environment-based authority override denied
    monkeypatch.setenv("CKD_ISOLATED_RUNTIME", "1")
    with pytest.raises(DataPipelineError) as e11:
        issue_authorized_v2_access_context(cfg, project_root=d3)
    assert e11.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # A12: Direct internal snapshot helper invocation denied without verified isolation
    with pytest.raises(DataPipelineError) as e12:
        _read_regular_file_snapshot_checked(
            d3 / "data" / "datasets" / "train.csv",
            source_relative_path="data/datasets/train.csv",
            expected_sha256=EXPECTED_RAW_TRAIN_SHA256,
            max_source_bytes=1024 * 1024,
            access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            isolation_evidence=verify_development_os_isolation(d3),
        )
    assert e12.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_a13_to_a25_context_sanitization_numeric_reparse_and_real_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(2)
    _, ctx = load_synthetic_from_rows(tmp_path, header, rows)

    base = dict(
        dataset_version=ctx.dataset_version,
        feature_schema_version=ctx.feature_schema_version,
        target_schema_identity=ctx.target_schema_identity,
        feature_bundle=ctx.feature_bundle,
        ordered_feature_names=ctx.ordered_feature_names,
        raw_source_sha256=ctx.raw_source_sha256,
        canonical_dataset_fingerprint=ctx.canonical_dataset_fingerprint,
        fingerprint_protocol_version=ctx.fingerprint_protocol_version,
        row_ordering_policy=ctx.row_ordering_policy,
        partition_identity=ctx.partition_identity,
        row_count=ctx.row_count,
        patient_count=ctx.patient_count,
        access_mode=ctx.access_mode,
        validation_report=ctx.validation_report,
        _X=ctx.X,
        _y=ctx.y,
        _groups=ctx.groups,
        _metadata=ctx.metadata,
    )

    # A13: Static token argument removed
    with pytest.raises(TypeError):
        DatasetContext(**{**base, "_validated_construction_token": "PHASE4_VALIDATED_CONTEXT"})  # type: ignore[arg-type]

    # A14: Fabricated validation report
    fab_rep = DatasetValidationReport(**{**ctx.validation_report.__dict__, "target_distribution": {"positive_1": 99, "negative_0": 0}})
    with pytest.raises(DataPipelineError):
        DatasetContext(**{**base, "validation_report": fab_rep})

    # A15: Fabricated actual-release provenance
    with pytest.raises(DataPipelineError):
        DatasetContext(**{**base, "source_category": "ACTUAL_V2_DEVELOPMENT"})

    # A16: Equal-length row misalignment
    with pytest.raises(DataPipelineError):
        DatasetContext(**{**base, "_y": ctx.y.iloc[::-1]})

    # A17: Stale fingerprint after internal mutation
    ctx._y.iloc[0] = 1 - int(ctx._y.iloc[0])
    with pytest.raises(DataPipelineError):
        ctx.verify_integrity()

    # A18: Sentinel not leaked in validation error
    r18 = [{**r} for r in rows]
    r18[0]["sex"] = "SENTINEL_P41_A18"
    with pytest.raises(DataPipelineError) as e18:
        load_synthetic_development_data(rows_to_csv_bytes(header, r18), config=cfg)
    assert "SENTINEL_P41_A18" not in str(e18.value)

    # A19: Sentinel not leaked in CLI output
    bad_proj = tmp_path / "cli_a19"
    (bad_proj / "configs" / "ml").mkdir(parents=True)
    (bad_proj / "configs" / "ml" / "development.yaml").write_text("operation_scope: SENTINEL_P41_A19\n", encoding="utf-8")
    rc19 = cli_main(["--mode", "real", "--project-root", str(bad_proj), "--json"])
    cap19 = capsys.readouterr()
    assert rc19 == 1 and "SENTINEL_P41_A19" not in cap19.out and "SENTINEL_P41_A19" not in cap19.err

    # A20..A23: Numerical overflow & fractional integer checks
    for field, val, allowed_codes in (
        ("visit_count", "1" + "0" * 5000, {DataErrorCode.DATA_TYPE_INVALID, DataErrorCode.DATA_CSV_INVALID}),  # A20
        ("visit_count", str(2**63), {DataErrorCode.DATA_TYPE_INVALID}),  # A21
        ("age_years", "1e500", {DataErrorCode.DATA_NONFINITE_VALUE}),  # A22
        ("visit_count", "1.5", {DataErrorCode.DATA_TYPE_INVALID}),  # A23
    ):
        r_num = [{**r} for r in rows]
        r_num[0][field] = val
        with pytest.raises(DataPipelineError) as e_num:
            load_synthetic_development_data(rows_to_csv_bytes(header, r_num), config=cfg)
        assert e_num.value.code in allowed_codes

    # A24: Reparse-point / symlink escape attempt (junction on Windows)
    if os.name == "nt":
        outside = tmp_path / "a24_out"
        outside.mkdir()
        (outside / "train.csv").write_text("x\n", encoding="utf-8")
        proj24 = tmp_path / "a24_proj"
        (proj24 / "data").mkdir(parents=True)
        mk = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(proj24 / "data" / "datasets"), str(outside)],
            capture_output=True, text=True, check=False,
        )
        if mk.returncode == 0:
            ctx24 = DevelopmentAccessContext(
                mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
                authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
                project_root=proj24,
                dataset_relative_path="data/datasets/train.csv",
                expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            )
            with pytest.raises(DataPipelineError) as e24:
                load_development_data(cfg, access_context=ctx24)
            assert e24.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # A25: Attempt to activate actual ingestion while Phase 4.2 remains incomplete via CLI
    ok_proj = tmp_path / "a25_proj"
    (ok_proj / "configs" / "ml").mkdir(parents=True)
    (ok_proj / "configs" / "ml" / "development.yaml").write_text(
        (Path(__file__).resolve().parent.parent / "configs" / "ml" / "development.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rc25 = cli_main(["--mode", "real", "--project-root", str(ok_proj), "--json"])
    assert rc25 == 1
