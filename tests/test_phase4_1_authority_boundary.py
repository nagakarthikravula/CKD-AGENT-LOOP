"""Phase 4.1 regression tests for M1-P4-004: caller-controlled authority provenance boundary."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationStatus,
    OSIsolationVerificationState,
    _read_regular_file_snapshot_checked,
    issue_authorized_v2_access_context,
    resolve_and_verify_source_snapshot,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from tests.phase4_fixtures import load_test_dev_config


def test_m1_p4_004_all_caller_authority_attempts_fail_before_file_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)
    proj = tmp_path / "caller_proj"
    train_p = proj / "data" / "datasets" / "train.csv"
    train_p.parent.mkdir(parents=True)
    train_p.write_text("dummy\n", encoding="utf-8")

    opened: list[str] = []
    orig_open = os.open

    def spy_open(path, flags, *args, **kwargs):
        opened.append(str(path))
        return orig_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy_open)

    # 1. Missing context
    with pytest.raises(DataPipelineError) as e1:
        load_development_data(cfg, access_context=None)  # type: ignore[arg-type]
    assert e1.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # 2. Caller-constructed DevelopmentAccessContext claiming INDEPENDENT_ISOLATED_LAUNCHER
    caller_ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=proj,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e2:
        load_development_data(cfg, access_context=caller_ctx)
    assert e2.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 3. Synthetic context modified via dataclasses.replace
    syn_ctx = DevelopmentAccessContext(
        mode=AccessMode.SYNTHETIC_FIXTURE,
        authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
        project_root=proj,
        dataset_relative_path="synthetic/x.csv",
        expected_raw_sha256="a" * 64,
    )
    with pytest.raises(DataPipelineError) as e3:
        load_development_data(cfg, access_context=syn_ctx)
    assert e3.value.code == DataErrorCode.DATA_ACCESS_DENIED

    promoted = dataclasses.replace(
        syn_ctx,
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e4:
        resolve_and_verify_source_snapshot(cfg, promoted)
    assert e4.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 4. Env overrides cannot enable actual ingestion
    monkeypatch.setenv("CKD_PHASE4_2_ISOLATED", "1")
    monkeypatch.setenv("DATA_DIR", str(train_p.parent))
    with pytest.raises(DataPipelineError) as e5:
        issue_authorized_v2_access_context(cfg, project_root=proj)
    assert e5.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 5. Direct internal snapshot helper invocation fails closed when evidence is unverified or prohibited file
    unverified_status = OSIsolationStatus(
        isolated=False,
        verification_state=OSIsolationVerificationState.UNVERIFIED,
        actual_data_authorized=False,
        verified_evidence_present=False,
        layout_prohibited_siblings_absent=True,
        os_user="test",
        isolation_mechanism="UNVERIFIED",
        prohibited_siblings_present=(),
        acl_summary="test",
    )
    with pytest.raises(DataPipelineError) as e6:
        _read_regular_file_snapshot_checked(
            train_p,
            source_relative_path="data/datasets/train.csv",
            expected_sha256=EXPECTED_RAW_TRAIN_SHA256,
            max_source_bytes=1024 * 1024,
            access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            isolation_evidence=unverified_status,
        )
    assert e6.value.code == DataErrorCode.DATA_ACCESS_DENIED

    assert opened == []
