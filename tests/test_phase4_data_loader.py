"""Phase 4 tests for Categories B & C: strict CSV parsing and feature eligibility."""

from __future__ import annotations

from pathlib import Path

import pytest

from ml.config import METADATA_EXCLUSIONS, TARGET_EXCLUSIONS
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_synthetic_development_data
from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS
from tests.phase4_fixtures import (
    build_synthetic_rows,
    load_synthetic_from_rows,
    load_test_dev_config,
    rows_to_csv_bytes,
)


def _load_raw_bytes(tmp_path: Path, raw: bytes, max_bytes: int = 64 * 1024 * 1024):
    cfg = load_test_dev_config(tmp_path)
    return load_synthetic_development_data(raw, config=cfg, max_source_bytes=max_bytes)


def test_csv_invalid_utf8_and_bom_rejected(tmp_path: Path) -> None:
    with pytest.raises(DataPipelineError) as exc1:
        _load_raw_bytes(tmp_path, b"\xff\xfe\x00bad_utf8")
    assert exc1.value.code == DataErrorCode.DATA_ENCODING_INVALID

    header, rows = build_synthetic_rows(1)
    bom_bytes = b"\xef\xbb\xbf" + rows_to_csv_bytes(header, rows)
    with pytest.raises(DataPipelineError) as exc2:
        _load_raw_bytes(tmp_path, bom_bytes)
    assert exc2.value.code == DataErrorCode.DATA_ENCODING_INVALID


def test_csv_duplicate_missing_unexpected_headers_rejected(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(1)
    raw = rows_to_csv_bytes(header, rows).decode("utf-8").splitlines()

    # Duplicate header
    dup_hdr = raw[0].replace("age_years,bmi_kg_m2", "age_years,age_years")
    with pytest.raises(DataPipelineError) as exc_dup:
        _load_raw_bytes(tmp_path, "\n".join([dup_hdr, *raw[1:]]).encode("utf-8"))
    assert exc_dup.value.code == DataErrorCode.DATA_DUPLICATE_COLUMNS

    # Missing eligible predictor
    h_miss = [c for c in header if c != "mean_hba1c"]
    with pytest.raises(DataPipelineError) as exc_miss:
        _load_raw_bytes(tmp_path, rows_to_csv_bytes(h_miss, rows))
    assert exc_miss.value.code == DataErrorCode.DATA_SCHEMA_MISMATCH

    # Incorrect alias mean_hba1c_pct instead of mean_hba1c
    h_alias = ["mean_hba1c_pct" if c == "mean_hba1c" else c for c in header]
    rows_alias = [{("mean_hba1c_pct" if k == "mean_hba1c" else k): v for k, v in r.items()} for r in rows]
    with pytest.raises(DataPipelineError) as exc_alias:
        _load_raw_bytes(tmp_path, rows_to_csv_bytes(h_alias, rows_alias))
    assert exc_alias.value.code == DataErrorCode.DATA_SCHEMA_MISMATCH

    # Unexpected ordinary column
    h_extra = [*header, "extra_col"]
    rows_extra = [{**r, "extra_col": "1.0"} for r in rows]
    with pytest.raises(DataPipelineError) as exc_ext:
        _load_raw_bytes(tmp_path, rows_to_csv_bytes(h_extra, rows_extra))
    assert exc_ext.value.code == DataErrorCode.DATA_SCHEMA_MISMATCH

    # Optional target / future-derived leakage column
    for leak in ("simulated_decline_10pct_12m", "future_egfr_change_12m"):
        h_leak = [*header, leak]
        rows_leak = [{**r, leak: "0"} for r in rows]
        with pytest.raises(DataPipelineError) as exc_leak:
            _load_raw_bytes(tmp_path, rows_to_csv_bytes(h_leak, rows_leak))
        assert exc_leak.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED


def test_csv_malformed_quoting_field_counts_null_tokens_empty_oversized(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(1)
    lines = rows_to_csv_bytes(header, rows).decode("utf-8").splitlines()

    # Malformed quoting
    bad_quote = lines[0] + "\n" + '"unterminated_quote,' + lines[1].split(",", 1)[1]
    with pytest.raises(DataPipelineError) as exc_q:
        _load_raw_bytes(tmp_path, bad_quote.encode("utf-8"))
    assert exc_q.value.code == DataErrorCode.DATA_CSV_INVALID

    # Inconsistent field count
    bad_len = "\n".join([lines[0], lines[1] + ",extra_field", *lines[2:]])
    with pytest.raises(DataPipelineError) as exc_len:
        _load_raw_bytes(tmp_path, bad_len.encode("utf-8"))
    assert exc_len.value.code == DataErrorCode.DATA_CSV_INVALID

    # Blank record
    blank_row = "\n".join([lines[0], "", *lines[1:]])
    with pytest.raises(DataPipelineError) as exc_blk:
        _load_raw_bytes(tmp_path, blank_row.encode("utf-8"))
    assert exc_blk.value.code == DataErrorCode.DATA_CSV_INVALID

    # Header-only empty dataset
    with pytest.raises(DataPipelineError) as exc_emp:
        _load_raw_bytes(tmp_path, (lines[0] + "\n").encode("utf-8"))
    assert exc_emp.value.code == DataErrorCode.DATA_CSV_INVALID

    # Unsupported null tokens in nullable and non-nullable cols
    for token in ("NA", "N/A", "null", "None", "NaN", "?"):
        r_bad = [{**r} for r in rows]
        r_bad[0]["egfr_change_12m"] = token
        with pytest.raises(DataPipelineError) as exc_null:
            _load_raw_bytes(tmp_path, rows_to_csv_bytes(header, r_bad))
        assert exc_null.value.code == DataErrorCode.DATA_TYPE_INVALID

    # Oversized source rejected
    with pytest.raises(DataPipelineError) as exc_big:
        _load_raw_bytes(tmp_path, rows_to_csv_bytes(header, rows), max_bytes=100)
    assert exc_big.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE


def test_deterministic_feature_ordering_and_constant_feature_preserved(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2, constant_months_since_last_visit=True)
    # Reverse predictor column order in the input CSV to verify deterministic projection
    shuffled_header = list(METADATA_EXCLUSIONS) + list(reversed(ORDERED_V2_PREDICTORS)) + ["simulated_decline_5pct_12m"]
    _, ctx = load_synthetic_from_rows(tmp_path, shuffled_header, rows)

    assert tuple(ctx.X.columns) == ORDERED_V2_PREDICTORS
    assert "mean_hba1c" in ctx.X.columns
    assert "months_since_last_visit" in ctx.X.columns
    assert "months_since_last_visit" in ctx.validation_report.constant_predictors_observed
    assert not (set(ctx.X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)))
