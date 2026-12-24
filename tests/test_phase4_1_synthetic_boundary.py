"""Phase 4.1 regression tests for M1-P4-003: synthetic ingestion boundary hardening."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import ml.data_access as data_access
from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data, load_synthetic_development_data
from tests.phase4_fixtures import build_synthetic_rows, load_test_dev_config, rows_to_csv_bytes


def test_m1_p4_003_public_filesystem_synthetic_bypass_removed() -> None:
    # General-purpose public synthetic loader accepting arbitrary roots/paths/checksums must not exist
    assert not hasattr(data_access, "build_synthetic_access_context")
    assert not hasattr(data_access, "_build_synthetic_access_context")


def test_m1_p4_003_synthetic_provenance_nonauthoritative_and_promotion_blocked(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(num_patients=2)
    raw = rows_to_csv_bytes(header, rows)
    ctx = load_synthetic_development_data(raw, config=cfg)

    assert ctx.source_category == "SYNTHETIC_FIXTURE"
    assert ctx.access_mode == "SYNTHETIC_FIXTURE"
    assert ctx.actual_release_verification == "NOT_APPLICABLE"
    assert ctx.actual_data_authorization == "NOT_ESTABLISHED"
    assert ctx.production_lineage_eligible is False
    assert ctx.actual_v2_fingerprint_status == "NOT_ESTABLISHED"
    assert ctx.validation_report.release_verification_enforced is False
    assert ctx.validation_report.release_verification_passed is False

    # Synthetic bytes cannot open host filesystem or promote to actual release provenance
    with pytest.raises(DataPipelineError) as exc_promo:
        DatasetContext(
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
            access_mode="AUTHORIZED_V2_DEVELOPMENT",
            source_category="ACTUAL_V2_DEVELOPMENT",
            actual_release_verification="VERIFIED",
            actual_data_authorization="ESTABLISHED",
            production_lineage_eligible=True,
            actual_v2_fingerprint_status="ESTABLISHED",
            validation_report=ctx.validation_report,
            _X=ctx.X,
            _y=ctx.y,
            _groups=ctx.groups,
            _metadata=ctx.metadata,
        )
    assert exc_promo.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # Cannot pass synthetic root/path strings to load_synthetic_development_data or load_development_data
    with pytest.raises(DataPipelineError) as exc_type:
        load_synthetic_development_data(str(tmp_path / "train.csv"), config=cfg)  # type: ignore[arg-type]
    assert exc_type.value.code == DataErrorCode.DATA_CSV_INVALID

    with pytest.raises(DataPipelineError) as exc_real:
        load_development_data(cfg, access_context="SYNTHETIC_FIXTURE")  # type: ignore[arg-type]
    assert exc_real.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID


def test_m1_p4_003_renamed_canary_hardlink_and_absolute_path_cannot_activate_real_loader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)
    canary_dir = tmp_path / "canary_store"
    canary_dir.mkdir()
    forbidden_canary = canary_dir / "validation.csv"
    forbidden_canary.write_text("canary_protected\n", encoding="utf-8")

    # Renamed canary / hardlink canary inside an ordinary dir
    fake_proj = tmp_path / "fake_proj"
    (fake_proj / "data" / "datasets").mkdir(parents=True)
    alias_path = fake_proj / "data" / "datasets" / "train.csv"
    try:
        os.link(forbidden_canary, alias_path)
    except OSError:
        alias_path.write_text("renamed_canary\n", encoding="utf-8")

    opened: list[str] = []
    orig_open = os.open

    def spy_open(p, f, *a, **kw):
        opened.append(str(p))
        return orig_open(p, f, *a, **kw)

    monkeypatch.setattr(os, "open", spy_open)
    with pytest.raises(DataPipelineError) as exc:
        data_access.issue_authorized_v2_access_context(cfg, project_root=fake_proj)
    assert exc.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert opened == []
