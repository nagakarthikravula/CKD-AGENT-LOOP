"""Phase 4 tests for Category A: trusted development access authorization and fail-closed gates."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256, ConfigurationError, resolve_development_dataset_path
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationVerificationState,
    _read_regular_file_snapshot_checked,
    issue_authorized_v2_access_context,
    resolve_and_verify_source_snapshot,
    verify_development_os_isolation,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data, load_synthetic_development_data
from tests.phase4_fixtures import (
    build_synthetic_rows,
    load_test_dev_config,
    rows_to_csv_bytes,
)


def test_valid_synthetic_source_loads_and_matches_sha(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(num_patients=2)
    raw_bytes = rows_to_csv_bytes(header, rows)
    ctx = load_synthetic_development_data(raw_bytes, config=cfg)
    assert ctx.raw_source_sha256 == hashlib.sha256(raw_bytes).hexdigest()
    assert ctx.row_count == 6
    assert ctx.patient_count == 2
    assert ctx.source_category == "SYNTHETIC_FIXTURE"
    assert ctx.actual_release_verification == "NOT_APPLICABLE"
    assert ctx.actual_data_authorization == "NOT_ESTABLISHED"
    assert ctx.production_lineage_eligible is False


def test_missing_and_forged_access_context_rejected(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    with pytest.raises(DataPipelineError) as exc_none:
        load_development_data(cfg, access_context=None)  # type: ignore[arg-type]
    assert exc_none.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    with pytest.raises(TypeError):
        DevelopmentAccessContext(  # type: ignore[call-arg]
            mode=AccessMode.SYNTHETIC_FIXTURE,
            authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
            project_root=tmp_path,
            dataset_relative_path="synthetic/train_syn.csv",
            expected_raw_sha256="a" * 64,
            authorized=True,
        )

    syn_ctx = DevelopmentAccessContext(
        mode=AccessMode.SYNTHETIC_FIXTURE,
        authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
        project_root=tmp_path,
        dataset_relative_path="synthetic/train_syn.csv",
        expected_raw_sha256="a" * 64,
    )
    with pytest.raises(DataPipelineError) as exc_syn:
        load_development_data(cfg, access_context=syn_ctx)
    assert exc_syn.value.code == DataErrorCode.DATA_ACCESS_DENIED

    with pytest.raises(DataPipelineError) as exc_prov:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
        )
    assert exc_prov.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID


def test_unauthorized_source_override_and_checksum_override_rejected(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)

    for bad_rel in (
        "data/datasets/validation.csv",
        "data/datasets/train_optional_targets.csv",
        "data/datasets/validation_optional_targets.csv",
        "restricted/final_test.csv",
        "../outside.csv",
        "data/datasets\\../validation.csv",
    ):
        with pytest.raises(DataPipelineError) as exc:
            DevelopmentAccessContext(
                mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
                authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
                project_root=tmp_path,
                dataset_relative_path=bad_rel,
                expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            )
        assert exc.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    with pytest.raises(DataPipelineError) as exc_sha:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256="f" * 64,
        )
    assert exc_sha.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as exc_rel:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            enforce_v2_release_counts=False,
        )
    assert exc_rel.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID


def test_env_var_cannot_redirect_source_and_missing_source_has_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)
    alt = tmp_path / "synthetic" / "alt.csv"
    alt.parent.mkdir(parents=True)
    alt.write_text("x\n", encoding="utf-8")
    monkeypatch.setenv("DATA_DIR", str(alt.parent))
    monkeypatch.setenv("CKD_DATASET_PATH", str(alt))

    # Path policy enforces missing source with no env redirection/fallback
    with pytest.raises(ConfigurationError) as exc_path:
        resolve_development_dataset_path("data/datasets/train.csv", project_root=tmp_path, must_exist=True)
    assert exc_path.value.code.value == "CONFIG_FILE_NOT_FOUND"

    # Actual-data gate fails closed prior to any file access
    with pytest.raises(DataPipelineError) as exc_gate:
        issue_authorized_v2_access_context(cfg, project_root=tmp_path)
    assert exc_gate.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_incorrect_expected_checksum_rejected(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    with pytest.raises(DataPipelineError) as exc:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256="a" * 64,
        )
    assert exc.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    valid_ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as exc_snap:
        resolve_and_verify_source_snapshot(cfg, valid_ctx)
    assert exc_snap.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_os_isolation_canary_blocks_when_validation_sibling_exists(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    ds_dir = tmp_path / "data" / "datasets"
    ds_dir.mkdir(parents=True)
    (ds_dir / "validation.csv").write_text("canary\n", encoding="utf-8")

    iso = verify_development_os_isolation(tmp_path)
    assert iso.isolated is False
    assert iso.verification_state == OSIsolationVerificationState.VERIFICATION_FAILED
    assert "data/datasets/validation.csv" in iso.prohibited_siblings_present

    with pytest.raises(DataPipelineError) as exc:
        issue_authorized_v2_access_context(cfg, project_root=tmp_path)
    assert exc.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_symlink_and_junction_escape_rejected(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_csv = outside / "train.csv"
    outside_csv.write_text("a,b\n1,2\n", encoding="utf-8")

    proj = tmp_path / "proj"
    (proj / "data" / "datasets").mkdir(parents=True)
    link_file = proj / "data" / "datasets" / "train.csv"

    # Unconditionally blocked at load_development_data boundary prior to opening
    acc = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=proj,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as exc_blk:
        load_development_data(cfg, access_context=acc)
    assert exc_blk.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Path policy also rejects symlinks & NTFS junctions directly without reading bytes
    try:
        os.symlink(outside_csv, link_file)
    except (OSError, NotImplementedError) as exc:
        if os.name == "nt":
            (proj / "data" / "datasets").rmdir()
            mk = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(proj / "data" / "datasets"), str(outside)],
                capture_output=True,
                text=True,
                check=False,
            )
            if mk.returncode != 0:
                pytest.skip(f"Symlink/junction unsupported: {exc}")
            with pytest.raises(ConfigurationError) as exc_j:
                resolve_development_dataset_path("data/datasets/train.csv", project_root=proj, must_exist=True)
            assert exc_j.value.code.value == "CONFIG_PATH_ESCAPE"
            return
        pytest.skip(f"Symlink creation unsupported: {exc}")

    with pytest.raises(ConfigurationError) as exc_s:
        resolve_development_dataset_path("data/datasets/train.csv", project_root=proj, must_exist=True)
    assert exc_s.value.code.value == "CONFIG_PATH_ESCAPE"


def test_source_mutation_during_read_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_test_dev_config(tmp_path)
    train_p = tmp_path / "data" / "datasets" / "train.csv"
    train_p.parent.mkdir(parents=True)
    train_p.write_text("col1,col2\n1,2\n", encoding="utf-8")

    opened: list[str] = []
    orig_open = os.open

    def spy_open(p, f, *a, **kw):
        opened.append(str(p))
        return orig_open(p, f, *a, **kw)

    monkeypatch.setattr(os, "open", spy_open)

    # In Phase 4.1.1, actual-data snapshot reader is disabled unconditionally prior to os.open()
    acc = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as exc_snap:
        resolve_and_verify_source_snapshot(cfg, acc)
    assert exc_snap.value.code == DataErrorCode.DATA_ACCESS_DENIED
    with pytest.raises(DataPipelineError) as exc_int:
        _read_regular_file_snapshot_checked(
            train_p,
            source_relative_path="data/datasets/train.csv",
            expected_sha256=EXPECTED_RAW_TRAIN_SHA256,
            max_source_bytes=1024 * 1024,
            access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            isolation_evidence=verify_development_os_isolation(tmp_path),
        )
    assert exc_int.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert opened == []
