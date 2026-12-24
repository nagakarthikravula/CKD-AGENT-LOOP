"""Phase 4.1 regression tests for M1-P4-007: strict numerical grammar and overflow bounds."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from ml.config import PRIMARY_TARGET_COLUMN
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_synthetic_development_data
from ml.dataset_fingerprint import encode_canonical_float, encode_canonical_int
from tests.phase4_fixtures import build_synthetic_rows, load_test_dev_config, rows_to_csv_bytes


def test_m1_p4_007_integer_boundaries_and_overflow_rejection(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)

    # 1. Valid representable boundaries: int64 max for visit_count
    r_max = [{**r} for r in rows]
    r_max[0]["visit_count"] = str(2**63 - 1)
    ctx_max = load_synthetic_development_data(rows_to_csv_bytes(header, r_max), config=cfg)
    assert int(ctx_max.X["visit_count"].iloc[0]) == 2**63 - 1

    # 2. Integer above int64 maximum rejected cleanly with DataPipelineError (never OverflowError)
    for col, bad_int, allowed_codes in (
        ("visit_count", str(2**63), {DataErrorCode.DATA_TYPE_INVALID}),
        ("visit_count", "9999999999999999999999999", {DataErrorCode.DATA_TYPE_INVALID}),
        ("visit_count", str(-(2**63) - 1), {DataErrorCode.DATA_TYPE_INVALID}),
        ("visit_count", "1" + "0" * 200, {DataErrorCode.DATA_TYPE_INVALID}),  # > MAX_NUMERIC_TOKEN_LENGTH (64)
        ("visit_count", "1" + "0" * 5000, {DataErrorCode.DATA_TYPE_INVALID, DataErrorCode.DATA_CSV_INVALID}),  # > 4300 digits & cell bound
        ("visit_count", "٢", {DataErrorCode.DATA_TYPE_INVALID}),  # Unicode Arabic-Indic digit
        ("visit_count", "1_000", {DataErrorCode.DATA_TYPE_INVALID}),  # Python underscore numeric literal
        ("visit_count", "0x10", {DataErrorCode.DATA_TYPE_INVALID}),  # hex
        ("visit_count", "2.0", {DataErrorCode.DATA_TYPE_INVALID}),  # fractional count
        ("diabetes_history", "1.0", {DataErrorCode.DATA_TYPE_INVALID}),  # fractional binary
        ("diabetes_history", "true", {DataErrorCode.DATA_TYPE_INVALID}),  # boolean-like string
        ("prediction_month", "0.0", {DataErrorCode.DATA_TYPE_INVALID}),  # fractional prediction month
    ):
        r_bad = [{**r} for r in rows]
        r_bad[0][col] = bad_int
        with pytest.raises(DataPipelineError) as exc:
            load_synthetic_development_data(rows_to_csv_bytes(header, r_bad), config=cfg)
        assert exc.value.code in allowed_codes

    # 3. Fractional/overflow target rejected with controlled DataPipelineError
    for bad_t in ("1.0", "0.5", "999999999999999999999", "1" + "0" * 200, "1" + "0" * 5000, "True"):
        r_t = [{**r} for r in rows]
        r_t[0][PRIMARY_TARGET_COLUMN] = bad_t
        with pytest.raises(DataPipelineError) as exc_t:
            load_synthetic_development_data(rows_to_csv_bytes(header, r_t), config=cfg)
        assert exc_t.value.code in {DataErrorCode.DATA_TARGET_INVALID, DataErrorCode.DATA_CSV_INVALID}

    # 4. Canonical int encoder also rejects out-of-range int64 cleanly
    with pytest.raises(DataPipelineError) as exc_ci:
        encode_canonical_int(2**63)
    assert exc_ci.value.code == DataErrorCode.DATA_TYPE_INVALID


def test_m1_p4_007_float_overflow_nonfinite_format_and_underflow_policy(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)

    # Overflow to +inf/-inf rejected with DATA_NONFINITE_VALUE
    for over_tok in ("1e500", "-1e500", "inf", "-inf", "Infinity"):
        r_ov = [{**r} for r in rows]
        r_ov[0]["age_years"] = over_tok
        with pytest.raises(DataPipelineError) as exc_ov:
            load_synthetic_development_data(rows_to_csv_bytes(header, r_ov), config=cfg)
        assert exc_ov.value.code == DataErrorCode.DATA_NONFINITE_VALUE

    # Invalid float representations rejected with DATA_TYPE_INVALID
    for bad_flt in (
        "nan",
        "NaN",
        " 10.0",
        "10.0 ",
        "1_000.5",
        "0x1.0p0",
        "١٠.٥",
        "1." + "0" * 200,
    ):
        r_bf = [{**r} for r in rows]
        r_bf[0]["age_years"] = bad_flt
        with pytest.raises(DataPipelineError) as exc_bf:
            load_synthetic_development_data(rows_to_csv_bytes(header, r_bf), config=cfg)
        assert exc_bf.value.code == DataErrorCode.DATA_TYPE_INVALID

    # Explicit binary64 underflow and signed-zero canonicalization policy:
    # '1e-400' and '-0.0' both underflow/normalize deterministically to +0.0 binary64
    r_u = [{**r} for r in rows]
    r_u[0]["age_years"] = "1e-400"
    ctx_u = load_synthetic_development_data(rows_to_csv_bytes(header, r_u), config=cfg)
    r_z = [{**r} for r in rows]
    r_z[0]["age_years"] = "-0.0"
    ctx_z = load_synthetic_development_data(rows_to_csv_bytes(header, r_z), config=cfg)
    assert math.isclose(float(ctx_u.X["age_years"].iloc[0]), 0.0, abs_tol=0.0)
    assert ctx_u.canonical_dataset_fingerprint == ctx_z.canonical_dataset_fingerprint
    assert encode_canonical_float(-0.0, allow_missing=False) == encode_canonical_float(0.0, allow_missing=False)
