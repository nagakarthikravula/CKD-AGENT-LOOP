"""Phase 4.2 Stage B trusted synthetic snapshot ingestion tests (Stage 4.2.B.1 updated for M1-P4-013)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ml.config import load_development_config
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.dataset_fingerprint import compute_dataset_fingerprint
from ml.runtime_boundary import (
    execute_restricted_synthetic_snapshot_ingestion,
    ingest_verified_synthetic_bytes,
)
from tests.phase4_fixtures import build_synthetic_rows, rows_to_csv_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_SCHEMA_DIR = REPO_ROOT / "data" / "schema"
REAL_CFG_PATH = REPO_ROOT / "configs" / "ml" / "development.yaml"


def _stage_schema_config(tmp_path: Path) -> tuple[Path, object]:
    ws = tmp_path / "ws"
    (ws / "data" / "schema").mkdir(parents=True)
    (ws / "configs" / "ml").mkdir(parents=True)
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        (ws / "data" / "schema" / fname).write_bytes((REAL_SCHEMA_DIR / fname).read_bytes())
    cfg_p = ws / "configs" / "ml" / "development.yaml"
    cfg_p.write_bytes(REAL_CFG_PATH.read_bytes())
    cfg = load_development_config(cfg_p, project_root=ws, verify_dataset_exists=False)
    return ws, cfg


def test_restricted_synthetic_snapshot_ingestion_validates_and_fingerprints(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=4, months=(0, 6, 12))
    raw_bytes = rows_to_csv_bytes(header, rows)
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()

    ws, cfg = _stage_schema_config(tmp_path)
    rep, ctx = ingest_verified_synthetic_bytes(
        raw_bytes,
        expected_synthetic_sha256=expected_sha,
        config=cfg,  # type: ignore[arg-type]
        project_root=ws,
    )

    assert rep.validation_status == "PASS"
    assert rep.row_count == 12
    assert rep.patient_count == 4
    assert rep.feature_count == 37
    assert ctx.source_category == "SYNTHETIC_FIXTURE"
    assert ctx.actual_v2_fingerprint_status == "NOT_ESTABLISHED"
    assert ctx.production_lineage_eligible is False
    assert compute_dataset_fingerprint(ctx) == ctx.canonical_dataset_fingerprint


def test_restricted_synthetic_snapshot_ingestion_rejects_arbitrary_paths_and_bad_bytes(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
    raw_bytes = rows_to_csv_bytes(header, rows)
    ws, cfg = _stage_schema_config(tmp_path)

    # Arbitrary-path reader is permanently disabled (M1-P4-013)
    arb = tmp_path / "arbitrary.csv"
    arb.write_bytes(raw_bytes)
    with pytest.raises(DataPipelineError) as e_arb:
        execute_restricted_synthetic_snapshot_ingestion(input_path=arb)
    assert e_arb.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Wrong expected hash -> DATA_SOURCE_IDENTITY_MISMATCH
    with pytest.raises(DataPipelineError) as e_sha:
        ingest_verified_synthetic_bytes(
            raw_bytes, expected_synthetic_sha256="0" * 64, config=cfg, project_root=ws  # type: ignore[arg-type]
        )
    assert e_sha.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # Malformed hash -> DATA_ACCESS_CONTEXT_INVALID
    with pytest.raises(DataPipelineError) as e_fmt:
        ingest_verified_synthetic_bytes(
            raw_bytes, expected_synthetic_sha256="not-a-sha", config=cfg, project_root=ws  # type: ignore[arg-type]
        )
    assert e_fmt.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # Empty bytes -> DATA_SOURCE_TOO_LARGE
    with pytest.raises(DataPipelineError) as e_size:
        ingest_verified_synthetic_bytes(
            b"", expected_synthetic_sha256=hashlib.sha256(b"").hexdigest(), config=cfg, project_root=ws  # type: ignore[arg-type]
        )
    assert e_size.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE
