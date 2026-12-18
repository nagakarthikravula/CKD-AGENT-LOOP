"""Stage 4.2.B.1 M1-P4-013 tests: synthetic reader boundary & fail-closed guarantees (R17-R24)."""

from __future__ import annotations

import builtins
import hashlib
import os
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_access import AccessMode, AuthorityProvenance, DevelopmentAccessContext, issue_authorized_v2_access_context
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from ml.runtime_boundary import (
    CONTAINER_FIXED_SYNTHETIC_INPUT,
    execute_fixed_container_synthetic_ingestion,
    execute_restricted_synthetic_snapshot_ingestion,
    ingest_verified_synthetic_bytes,
)
from tests.phase4_fixtures import build_synthetic_rows, load_test_dev_config, rows_to_csv_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent


def _spy_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    orig_os_open = os.open
    orig_open = builtins.open

    def sp_os(p, flags, *a, **kw):
        opened.append(str(p))
        return orig_os_open(p, flags, *a, **kw)

    def sp_open(f, *a, **kw):
        opened.append(str(f))
        return orig_open(f, *a, **kw)

    monkeypatch.setattr(os, "open", sp_os)
    monkeypatch.setattr(builtins, "open", sp_open)
    return opened


def test_r17_to_r24_synthetic_ingestion_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
    raw = rows_to_csv_bytes(header, rows)
    syn_sha = hashlib.sha256(raw).hexdigest()
    arb = tmp_path / "arbitrary_canary.csv"
    arb.write_bytes(raw)
    cfg = load_test_dev_config(tmp_path)

    # R17 & R18 & R21: Arbitrary synthetic path & caller checksum cannot invoke removed reader before open
    opened = _spy_opens(monkeypatch)
    with pytest.raises(DataPipelineError) as e_r17:
        execute_restricted_synthetic_snapshot_ingestion(
            input_path=arb,
            schema_root=REPO_ROOT / "data" / "schema",
            config_path=REPO_ROOT / "configs" / "ml" / "development.yaml",
            expected_synthetic_sha256=syn_sha,
        )
    assert e_r17.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert str(arb) not in opened

    # R19: Fixed container entrypoint rejects missing fixed /workspace path before any open
    if not CONTAINER_FIXED_SYNTHETIC_INPUT.exists():
        with pytest.raises(DataPipelineError) as e_r19:
            execute_fixed_container_synthetic_ingestion(expected_synthetic_sha256=syn_sha)
        assert e_r19.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R20: Environment overrides cannot enable actual mode
    monkeypatch.setenv("CKD_ALLOW_ACTUAL_V2", "1")
    with pytest.raises(DataPipelineError) as e_r20:
        issue_authorized_v2_access_context(cfg, project_root=tmp_path)
    assert e_r20.value.code == DataErrorCode.DATA_ACCESS_DENIED

    ctx_attempt = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e_load:
        load_development_data(cfg, access_context=ctx_attempt)
    assert e_load.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R22: Checksum mismatch blocks parsing in pure byte ingestion
    with pytest.raises(DataPipelineError) as e_r22:
        ingest_verified_synthetic_bytes(
            raw,
            expected_synthetic_sha256="0" * 64,
            config=cfg,
            project_root=REPO_ROOT,
        )
    assert e_r22.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # R23 & R24: Approved synthetic byte ingestion validates & preserves exact synthetic fingerprint
    rep, ctx = ingest_verified_synthetic_bytes(
        raw,
        expected_synthetic_sha256=syn_sha,
        config=cfg,
        project_root=REPO_ROOT,
    )
    assert rep.validation_status == "PASS"
    assert ctx.source_category == "SYNTHETIC_FIXTURE"
    assert ctx.actual_v2_fingerprint_status == "NOT_ESTABLISHED"
    assert ctx.production_lineage_eligible is False
    assert ctx.canonical_dataset_fingerprint == "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
