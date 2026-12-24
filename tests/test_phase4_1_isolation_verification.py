"""Phase 4.1 regression tests for M1-P4-002: fail-closed OS isolation verification."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationStatus,
    OSIsolationVerificationState,
    issue_authorized_v2_access_context,
    resolve_and_verify_source_snapshot,
    verify_development_os_isolation,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from tests.phase4_fixtures import load_test_dev_config


def test_m1_p4_002_ordinary_and_fabricated_directories_never_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)

    # 1. Empty temporary directory
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    iso1 = verify_development_os_isolation(empty_dir)
    assert iso1.isolated is False
    assert iso1.actual_data_authorized is False
    assert iso1.verified_evidence_present is False
    assert iso1.verification_state == OSIsolationVerificationState.UNVERIFIED
    assert iso1.isolation_mechanism != "ISOLATED_DEVELOPMENT_MOUNT_NO_PROHIBITED_SIBLINGS"

    # 2. Nonexistent dataset directory
    nonexistent = tmp_path / "does_not_exist"
    iso2 = verify_development_os_isolation(nonexistent)
    assert iso2.isolated is False
    assert iso2.verification_state == OSIsolationVerificationState.UNVERIFIED

    # 3. Ordinary directory containing only a synthetic train.csv without siblings
    only_train = tmp_path / "only_train"
    (only_train / "data" / "datasets").mkdir(parents=True)
    (only_train / "data" / "datasets" / "train.csv").write_text("synthetic\n", encoding="utf-8")
    iso3 = verify_development_os_isolation(only_train)
    assert iso3.isolated is False
    assert iso3.layout_prohibited_siblings_absent is True
    assert iso3.actual_data_authorized is False
    assert iso3.verification_state == OSIsolationVerificationState.UNVERIFIED

    # 4. Ordinary directory without prohibited sibling filenames + 5. Caller-supplied project_root
    with pytest.raises(DataPipelineError) as exc_issue:
        issue_authorized_v2_access_context(cfg, project_root=only_train)
    assert exc_issue.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 6. Directory with ACL summary populated still not verified isolated
    assert iso3.acl_summary != "" and iso3.isolated is False

    # 7. Environment variables claiming container/isolated execution are ignored
    for env_k, env_v in (
        ("CONTAINER", "docker"),
        ("CKD_OS_ISOLATED", "true"),
        ("ISOLATION_MECHANISM", "VERIFIED_CONTAINER"),
    ):
        monkeypatch.setenv(env_k, env_v)
    iso7 = verify_development_os_isolation(only_train)
    assert iso7.isolated is False
    assert iso7.verification_state == OSIsolationVerificationState.UNVERIFIED

    # 8. Caller-supplied isolation mechanism name / 9. Fabricated isolation status invariants
    with pytest.raises(DataPipelineError) as exc_fab:
        OSIsolationStatus(
            isolated=True,
            verification_state=OSIsolationVerificationState.UNVERIFIED,
            actual_data_authorized=False,
            verified_evidence_present=False,
            layout_prohibited_siblings_absent=True,
            os_user="forged",
            isolation_mechanism="FORGED_MOUNT",
            prohibited_siblings_present=(),
            acl_summary="forged",
        )
    assert exc_fab.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 10. Real ingestion fails closed BEFORE calling os.open
    opened: list[str] = []
    orig_open = os.open

    def spying_open(path, flags, *args, **kwargs):
        opened.append(str(path))
        return orig_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", spying_open)
    forged_ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=only_train,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256="f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b",
    )
    with pytest.raises(DataPipelineError) as exc_snap:
        resolve_and_verify_source_snapshot(cfg, forged_ctx)
    assert exc_snap.value.code == DataErrorCode.DATA_ACCESS_DENIED
    with pytest.raises(DataPipelineError) as exc_load:
        load_development_data(cfg, access_context=forged_ctx)
    assert exc_load.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert opened == []
