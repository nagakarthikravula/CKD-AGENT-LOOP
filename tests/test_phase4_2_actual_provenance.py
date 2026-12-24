"""Phase 4.2 Stage B tests confirming Phase 4.1.1 actual-data blockers remain intact."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationVerificationState,
    issue_authorized_v2_access_context,
    verify_development_os_isolation,
)
from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from scripts.verify_development_dataset import main as dataset_cli_main
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows, load_test_dev_config


def test_actual_data_blockers_remain_fail_closed_during_stage_42b(tmp_path: Path) -> None:
    iso = verify_development_os_isolation(tmp_path)
    assert iso.isolated is False
    assert iso.verification_state == OSIsolationVerificationState.UNVERIFIED
    assert iso.actual_data_authorized is False

    cfg = load_test_dev_config(tmp_path)
    with pytest.raises(DataPipelineError) as e_issue:
        issue_authorized_v2_access_context(cfg, project_root=tmp_path)
    assert e_issue.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Even constructing a synthetic DevelopmentAccessContext with launcher provenance fails load_development_data
    syn_ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e_load:
        load_development_data(cfg, access_context=syn_ctx)
    assert e_load.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_fabricated_actual_v2_provenance_remains_rejected(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
    _, base_ctx = load_synthetic_from_rows(tmp_path, header, rows)
    base_rep = base_ctx.validation_report

    for rep_kw in (
        {"access_mode": "AUTHORIZED_V2_DEVELOPMENT"},
        {"source_category": "ACTUAL_V2_DEVELOPMENT"},
        {"actual_v2_fingerprint_status": "ESTABLISHED"},
        {"actual_release_verification": "VERIFIED"},
        {"actual_data_authorization": "ESTABLISHED"},
        {"production_lineage_eligible": True},
        {"release_verification_enforced": True},
        {"release_verification_passed": True},
    ):
        with pytest.raises(DataPipelineError):
            dataclasses.replace(base_rep, **rep_kw)

    for ctx_kw in (
        {"source_category": "ACTUAL_V2_DEVELOPMENT"},
        {"actual_v2_fingerprint_status": "ESTABLISHED"},
        {"actual_release_verification": "VERIFIED"},
        {"actual_data_authorization": "ESTABLISHED"},
        {"production_lineage_eligible": True},
    ):
        kwargs = {
            "dataset_version": base_ctx.dataset_version,
            "feature_schema_version": base_ctx.feature_schema_version,
            "target_schema_identity": base_ctx.target_schema_identity,
            "feature_bundle": base_ctx.feature_bundle,
            "ordered_feature_names": base_ctx.ordered_feature_names,
            "raw_source_sha256": base_ctx.raw_source_sha256,
            "canonical_dataset_fingerprint": base_ctx.canonical_dataset_fingerprint,
            "fingerprint_protocol_version": base_ctx.fingerprint_protocol_version,
            "row_ordering_policy": base_ctx.row_ordering_policy,
            "partition_identity": base_ctx.partition_identity,
            "row_count": base_ctx.row_count,
            "patient_count": base_ctx.patient_count,
            "access_mode": base_ctx.access_mode,
            "validation_report": base_rep,
            "_X": base_ctx.X,
            "_y": base_ctx.y,
            "_groups": base_ctx.groups,
            "_metadata": base_ctx.metadata,
        }
        kwargs.update(ctx_kw)
        with pytest.raises(DataPipelineError):
            DatasetContext(**kwargs)  # type: ignore[arg-type]


def test_real_mode_cli_fails_closed() -> None:
    rc = dataset_cli_main(["--mode", "real"])
    assert rc == 1
