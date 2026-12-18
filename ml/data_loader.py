"""Phase 4.1 strict CSV parser, synthetic in-memory adapter, and fail-closed development loader.

Architectural separation:
- `parse_verified_csv_bytes(...)`: pure byte-snapshot parsing core.
- `load_synthetic_development_data(...)`: controlled in-memory synthetic adapter with
  explicit `SYNTHETIC_FIXTURE` non-authoritative provenance (no arbitrary file roots or
  caller-supplied checksums).
- `load_development_data(...)`: actual V2 development adapter accepting ONLY
  `AUTHORIZED_V2_DEVELOPMENT` access contexts and failing closed before any file open in
  Phase 4.1 (`M1-P4-001`, `M1-P4-002`, `M1-P4-004`).

Numerical representation policy (M1-P4-007):
- Integer fields (`prediction_month`, target, binary indicators, `visit_count`) enforce
  strict ASCII grammar `^[+-]?[0-9]+$`, max token length 64, and signed `int64`
  bounds `[-2^63, 2^63 - 1]` prior to `int()` and NumPy conversion.
- Float fields enforce strict ASCII decimal/scientific grammar, max token length 64,
  and IEEE-754 finite `float64` validation; values overflowing binary64 (`1e500`) fail
  with `DATA_NONFINITE_VALUE`; valid subnormal underflows round per IEEE-754 binary64
  with `-0.0` canonicalized to `+0.0` in `m1-dataset-fingerprint-v1`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import struct
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from ml.config import (
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    DevelopmentConfig,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_access import (
    MAX_SOURCE_FILE_BYTES,
    AccessMode,
    DevelopmentAccessContext,
    VerifiedSourceSnapshot,
    resolve_and_verify_source_snapshot,
)
from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_validator import (
    EXPECTED_DEV_SPLIT_TOKEN,
    EXPECTED_PREDICTION_MONTHS,
    EXPECTED_SEX_CATEGORIES,
    EXPECTED_SOURCE_COLUMNS,
    ParsedDevelopmentDataset,
    validate_parsed_dataset,
    validate_source_schemas_against_config,
)
from ml.dataset_fingerprint import (
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
)

MAX_NUMERIC_TOKEN_LENGTH = 64
MAX_CSV_CELL_LENGTH = 4096
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1

_STRICT_ASCII_INT_RE = re.compile(r"^[+-]?[0-9]+$", re.ASCII)
_STRICT_ASCII_FLOAT_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$",
    re.ASCII,
)
_UNSUPPORTED_NULL_TOKENS: frozenset[str] = frozenset(
    {"na", "n/a", "null", "none", "nan", "nil", "?", "-", "."}
)
_NONFINITE_TOKENS: frozenset[str] = frozenset(
    {"inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "nan", "+nan", "-nan"}
)


def _parse_strict_int_token(raw: str, *, col_name: str, is_target: bool = False) -> int:
    err_code = DataErrorCode.DATA_TARGET_INVALID if is_target else DataErrorCode.DATA_TYPE_INVALID
    if raw == "" or raw.strip() == "":
        raise DataPipelineError(
            DataErrorCode.DATA_TARGET_INVALID if is_target else DataErrorCode.DATA_MISSINGNESS_INVALID,
            "Missing value in required integer column.",
            safe_context={"column": col_name},
        )
    if len(raw) > MAX_NUMERIC_TOKEN_LENGTH:
        raise DataPipelineError(
            err_code,
            "Numeric integer token exceeds maximum permitted length.",
            safe_context={"column": col_name, "max_token_length": MAX_NUMERIC_TOKEN_LENGTH},
        )
    if raw != raw.strip():
        raise DataPipelineError(
            err_code,
            "Leading or trailing whitespace prohibited in integer column.",
            safe_context={"column": col_name},
        )
    if raw.lower() in _UNSUPPORTED_NULL_TOKENS:
        raise DataPipelineError(
            err_code,
            "Unsupported null token in integer column.",
            safe_context={"column": col_name},
        )
    if not _STRICT_ASCII_INT_RE.fullmatch(raw):
        raise DataPipelineError(
            err_code,
            "Invalid non-integer or non-ASCII lexical token in integer column.",
            safe_context={"column": col_name},
        )
    try:
        ival = int(raw)
    except ValueError:
        raise DataPipelineError(
            err_code,
            "Integer conversion rejected.",
            safe_context={"column": col_name},
        ) from None
    if ival < _INT64_MIN or ival > _INT64_MAX:
        raise DataPipelineError(
            err_code,
            "Integer value exceeds representable signed int64 bounds.",
            safe_context={"column": col_name},
        )
    return ival


def _parse_strict_float_token(raw: str, *, col_name: str, allow_missing: bool) -> float:
    if raw == "":
        if not allow_missing:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Missing value in non-nullable numeric predictor.",
                safe_context={"column": col_name},
            )
        return float("nan")
    if len(raw) > MAX_NUMERIC_TOKEN_LENGTH:
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Numeric float token exceeds maximum permitted length.",
            safe_context={"column": col_name, "max_token_length": MAX_NUMERIC_TOKEN_LENGTH},
        )
    if raw.strip() == "":
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Whitespace-only token is not a valid missing marker.",
            safe_context={"column": col_name},
        )
    if raw != raw.strip():
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Whitespace-padded numeric token prohibited.",
            safe_context={"column": col_name},
        )
    lowered = raw.lower()
    if lowered in _NONFINITE_TOKENS:
        if lowered.endswith("inf") or lowered.endswith("infinity"):
            raise DataPipelineError(
                DataErrorCode.DATA_NONFINITE_VALUE,
                "Non-finite token in numeric predictor.",
                safe_context={"column": col_name},
            )
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Unsupported NaN token in numeric predictor; only empty cell '' represents structural missingness.",
            safe_context={"column": col_name},
        )
    if lowered in _UNSUPPORTED_NULL_TOKENS:
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Unsupported null token in numeric predictor.",
            safe_context={"column": col_name},
        )
    if not _STRICT_ASCII_FLOAT_RE.fullmatch(raw):
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Invalid or unsupported numeric token format in predictor.",
            safe_context={"column": col_name},
        )
    try:
        val = float(raw)
    except (ValueError, OverflowError):
        raise DataPipelineError(
            DataErrorCode.DATA_NONFINITE_VALUE,
            "Numeric token overflowed binary64 conversion.",
            safe_context={"column": col_name},
        ) from None
    if not math.isfinite(val):
        raise DataPipelineError(
            DataErrorCode.DATA_NONFINITE_VALUE,
            "Non-finite float value (overflow to infinity) in predictor.",
            safe_context={"column": col_name},
        )
    return val


def _length_framed_row_digest(row: list[str]) -> bytes:
    hasher = hashlib.sha256()
    for cell in row:
        cb = cell.encode("utf-8")
        hasher.update(struct.pack(">I", len(cb)))
        hasher.update(cb)
    return hasher.digest()


def parse_verified_csv_bytes(
    raw_bytes: bytes,
    *,
    raw_sha256: str,
    access_mode: AccessMode,
    source_label: str,
) -> ParsedDevelopmentDataset:
    """Strictly decode and parse an already-verified bounded CSV byte payload.

    All raised errors are strictly sanitized and never include untrusted header
    names, raw CSV cells, or chained parser exception traces.
    """
    if not isinstance(raw_bytes, bytes):
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "CSV payload must be raw bytes.",
        )
    if len(raw_bytes) == 0:
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Source CSV payload is empty (0 bytes).",
        )
    if len(raw_bytes) > MAX_SOURCE_FILE_BYTES:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_TOO_LARGE,
            "Source CSV payload exceeds maximum permitted size.",
            safe_context={"max_source_bytes": MAX_SOURCE_FILE_BYTES},
        )

    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise DataPipelineError(
            DataErrorCode.DATA_ENCODING_INVALID,
            "Source CSV bytes must be valid strict UTF-8.",
        ) from None

    if text.startswith("\ufeff"):
        raise DataPipelineError(
            DataErrorCode.DATA_ENCODING_INVALID,
            "UTF-8 BOM is prohibited in CSV header.",
        )

    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(reader, None)
        if header is None or len(header) == 0:
            raise DataPipelineError(
                DataErrorCode.DATA_CSV_INVALID,
                "Source CSV has no header row.",
            )

        if any(col == "" or col.strip() == "" or col != col.strip() or len(col) > 128 for col in header):
            raise DataPipelineError(
                DataErrorCode.DATA_CSV_INVALID,
                "Source CSV contains blank, oversized, or whitespace-padded column header.",
            )

        counts = Counter(header)
        dup_count = sum(1 for _, n in counts.items() if n > 1)
        if dup_count > 0:
            raise DataPipelineError(
                DataErrorCode.DATA_DUPLICATE_COLUMNS,
                "Duplicate CSV header columns detected.",
                safe_context={"duplicate_column_count": dup_count},
            )

        header_set = set(header)
        expected_set = set(EXPECTED_SOURCE_COLUMNS)
        unexpected = sorted(header_set - expected_set)
        if unexpected:
            if any(
                col in TARGET_EXCLUSIONS or col.startswith(("future_", "simulated_decline_"))
                for col in unexpected
            ):
                raise DataPipelineError(
                    DataErrorCode.DATA_LEAKAGE_DETECTED,
                    "Prohibited target or future-derived column(s) present in CSV header.",
                    safe_context={"unexpected_column_count": len(unexpected)},
                )
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Unexpected CSV column(s) present in header.",
                safe_context={"unexpected_column_count": len(unexpected)},
            )

        missing = sorted(expected_set - header_set)
        if missing:
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Missing required CSV column(s) in header.",
                safe_context={"missing_column_count": len(missing)},
            )

        col_idx = {col: i for i, col in enumerate(header)}
        meta_cols_data: dict[str, list[Any]] = {c: [] for c in METADATA_EXCLUSIONS}
        pred_cols_data: dict[str, list[Any]] = {c: [] for c in ORDERED_V2_PREDICTORS}
        target_data: list[int] = []

        row_digests: set[bytes] = set()
        duplicate_row_count = 0
        row_count = 0

        for line_num, row in enumerate(reader, start=2):
            if len(row) == 0:
                raise DataPipelineError(
                    DataErrorCode.DATA_CSV_INVALID,
                    "Unexpected blank CSV row detected.",
                    safe_context={"stage": "csv_row_read"},
                )
            if len(row) != len(header):
                raise DataPipelineError(
                    DataErrorCode.DATA_CSV_INVALID,
                    "Malformed CSV record with inconsistent field count.",
                    safe_context={"expected_count": len(header), "observed_count": len(row)},
                )
            if any(len(cell) > MAX_CSV_CELL_LENGTH for cell in row):
                raise DataPipelineError(
                    DataErrorCode.DATA_CSV_INVALID,
                    "CSV cell exceeds maximum permitted character length.",
                    safe_context={"max_token_length": MAX_CSV_CELL_LENGTH},
                )

            row_count += 1
            row_hash = _length_framed_row_digest(row)
            if row_hash in row_digests:
                duplicate_row_count += 1
            else:
                row_digests.add(row_hash)

            for mcol in ("landmark_id", "patient_id"):
                val = row[col_idx[mcol]]
                if val == "" or val.strip() == "" or val.lower() in _UNSUPPORTED_NULL_TOKENS:
                    raise DataPipelineError(
                        DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                        "Missing or invalid opaque identifier value.",
                        safe_context={"column": mcol},
                    )
                meta_cols_data[mcol].append(val)

            pm = _parse_strict_int_token(row[col_idx["prediction_month"]], col_name="prediction_month")
            if pm not in EXPECTED_PREDICTION_MONTHS:
                raise DataPipelineError(
                    DataErrorCode.DATA_MISSINGNESS_INVALID,
                    "Invalid prediction_month value; expected one of {0, 6, 12}.",
                    safe_context={"column": "prediction_month"},
                )
            meta_cols_data["prediction_month"].append(pm)

            split_val = row[col_idx["split"]]
            if split_val != EXPECTED_DEV_SPLIT_TOKEN:
                raise DataPipelineError(
                    DataErrorCode.DATA_PARTITION_INVALID,
                    "Unauthorized split partition token detected; expected 'train'.",
                    safe_context={"column": "split"},
                )
            meta_cols_data["split"].append(split_val)

            t_raw = row[col_idx[PRIMARY_TARGET_COLUMN]]
            t_val = _parse_strict_int_token(t_raw, col_name=PRIMARY_TARGET_COLUMN, is_target=True)
            if t_val not in (0, 1):
                raise DataPipelineError(
                    DataErrorCode.DATA_TARGET_INVALID,
                    "Target label must be 0 or 1.",
                    safe_context={"column": PRIMARY_TARGET_COLUMN},
                )
            target_data.append(t_val)

            for pcol in ORDERED_V2_PREDICTORS:
                raw_cell = row[col_idx[pcol]]
                if pcol == "sex":
                    if raw_cell == "" or raw_cell.strip() == "":
                        raise DataPipelineError(
                            DataErrorCode.DATA_MISSINGNESS_INVALID,
                            "Missing required categorical predictor 'sex'.",
                            safe_context={"column": "sex"},
                        )
                    if raw_cell not in EXPECTED_SEX_CATEGORIES:
                        raise DataPipelineError(
                            DataErrorCode.DATA_TYPE_INVALID,
                            "Invalid category value in 'sex'; expected 'female' or 'male'.",
                            safe_context={"column": "sex"},
                        )
                    pred_cols_data[pcol].append(raw_cell)
                elif pcol in VERIFIED_V2_BINARY_INDICATORS:
                    bval = _parse_strict_int_token(raw_cell, col_name=pcol)
                    if bval not in (0, 1):
                        raise DataPipelineError(
                            DataErrorCode.DATA_TYPE_INVALID,
                            "Binary indicator must equal 0 or 1.",
                            safe_context={"column": pcol},
                        )
                    pred_cols_data[pcol].append(bval)
                elif pcol == "visit_count":
                    vc = _parse_strict_int_token(raw_cell, col_name=pcol)
                    if vc < 0:
                        raise DataPipelineError(
                            DataErrorCode.DATA_TYPE_INVALID,
                            "Integer predictor 'visit_count' must be >= 0.",
                            safe_context={"column": "visit_count"},
                        )
                    pred_cols_data[pcol].append(vc)
                else:
                    fval = _parse_strict_float_token(
                        raw_cell,
                        col_name=pcol,
                        allow_missing=(pcol in NULLABLE_HISTORICAL_FLOAT_PREDICTORS),
                    )
                    pred_cols_data[pcol].append(fval)

        if row_count == 0:
            raise DataPipelineError(
                DataErrorCode.DATA_CSV_INVALID,
                "Source CSV contains header only (0 data rows).",
            )
    except DataPipelineError:
        raise
    except csv.Error:
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Strict CSV parsing failed due to malformed CSV syntax.",
        ) from None

    x_series_map: dict[str, pd.Series] = {}
    for pcol in ORDERED_V2_PREDICTORS:
        if pcol == "sex":
            x_series_map[pcol] = pd.Series(pred_cols_data[pcol], dtype="object")
        elif pcol in VERIFIED_V2_BINARY_INDICATORS or pcol == "visit_count":
            x_series_map[pcol] = pd.Series(np.asarray(pred_cols_data[pcol], dtype=np.int64))
        else:
            x_series_map[pcol] = pd.Series(np.asarray(pred_cols_data[pcol], dtype=np.float64))

    X = pd.DataFrame(x_series_map)[list(ORDERED_V2_PREDICTORS)]
    y = pd.Series(np.asarray(target_data, dtype=np.int64), name=PRIMARY_TARGET_COLUMN)
    groups = pd.Series(meta_cols_data["patient_id"], dtype="object", name="patient_id")
    metadata = pd.DataFrame(
        {
            "landmark_id": pd.Series(meta_cols_data["landmark_id"], dtype="object"),
            "patient_id": pd.Series(meta_cols_data["patient_id"], dtype="object"),
            "prediction_month": pd.Series(np.asarray(meta_cols_data["prediction_month"], dtype=np.int64)),
            "split": pd.Series(meta_cols_data["split"], dtype="object"),
        }
    )

    return ParsedDevelopmentDataset(
        source_relative_path=source_label,
        raw_source_sha256=raw_sha256,
        access_mode=access_mode,
        header=tuple(header),
        X=X,
        y=y,
        groups=groups,
        metadata=metadata,
        duplicate_row_count=duplicate_row_count,
        source_category="SYNTHETIC_FIXTURE" if access_mode == AccessMode.SYNTHETIC_FIXTURE else "ACTUAL_V2_DEVELOPMENT",
    )


def parse_verified_csv_snapshot(
    snapshot: VerifiedSourceSnapshot,
    *,
    config: DevelopmentConfig,
) -> ParsedDevelopmentDataset:
    """Parse an already-verified filesystem byte snapshot (blocked for actual V2 in Phase 4.1.1)."""
    if not isinstance(snapshot, VerifiedSourceSnapshot):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "snapshot must be a VerifiedSourceSnapshot instance.",
        )
    if snapshot.access_mode != AccessMode.SYNTHETIC_FIXTURE or snapshot.source_category != "SYNTHETIC_FIXTURE":
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual V2 snapshot parsing is disabled in Phase 4.1.1 pending Phase 4.2 isolation.",
        )
    return parse_verified_csv_bytes(
        snapshot.raw_bytes,
        raw_sha256=snapshot.raw_sha256,
        access_mode=snapshot.access_mode,
        source_label=snapshot.source_relative_path,
    )


def load_synthetic_development_data(
    raw_bytes: bytes,
    *,
    config: DevelopmentConfig,
    enforce_v2_landmark_missingness: bool = True,
    require_3_landmarks_per_patient: bool = True,
    max_source_bytes: int = MAX_SOURCE_FILE_BYTES,
) -> DatasetContext:
    """Controlled synthetic in-memory ingestion adapter (M1-P4-003).

    - Accepts ONLY bounded in-memory CSV bytes (no filesystem root, relative path,
      or caller-supplied checksums).
    - Never opens host dataset directories or source schemas.
    - Always marks provenance `SYNTHETIC_FIXTURE` with `actual_release_verification="NOT_APPLICABLE"`,
      `actual_data_authorization="NOT_ESTABLISHED"`, `production_lineage_eligible=False`,
      and `actual_v2_fingerprint_status="NOT_ESTABLISHED"`.
    """
    if not isinstance(config, DevelopmentConfig):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "config must be a validated DevelopmentConfig instance.",
        )
    if isinstance(max_source_bytes, bool) or not isinstance(max_source_bytes, int) or max_source_bytes <= 0 or max_source_bytes > MAX_SOURCE_FILE_BYTES:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "max_source_bytes must be within valid structural bounds.",
        )
    if not isinstance(raw_bytes, bytes):
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Synthetic fixture input must be raw UTF-8 CSV bytes.",
        )
    if len(raw_bytes) > max_source_bytes:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_TOO_LARGE,
            "Synthetic fixture payload exceeds max_source_bytes.",
            safe_context={"actual_byte_size": len(raw_bytes), "max_source_bytes": max_source_bytes},
        )

    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    parsed = parse_verified_csv_bytes(
        raw_bytes,
        raw_sha256=raw_sha,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        source_label="in_memory://synthetic_fixture",
    )
    _, ctx = validate_parsed_dataset(
        parsed,
        config=config,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        enforce_v2_release_counts=False,
        enforce_v2_landmark_missingness=enforce_v2_landmark_missingness,
        require_3_landmarks_per_patient=require_3_landmarks_per_patient,
        access_context=None,
    )
    return ctx


def load_development_data(
    config: DevelopmentConfig,
    *,
    access_context: DevelopmentAccessContext,
    verify_source_schemas: bool = True,
    require_3_landmarks_per_patient: bool = True,
) -> DatasetContext:
    """Actual V2 development dataset loader (strictly fail-closed in Phase 4.1).

    Order of operations (Section 19):
    1. Reject missing/invalid or synthetic `access_context`.
    2. Enforce Phase 4.2 independent runtime isolation via
       `resolve_and_verify_source_snapshot()` BEFORE any file or schema read.
    3. Verify source schemas against `config`.
    4. Strictly parse verified byte snapshot, validate V2 release invariants, and
       construct `DatasetContext`.
    """
    if not isinstance(access_context, DevelopmentAccessContext):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "access_context must be a valid DevelopmentAccessContext instance.",
        )
    if access_context.mode != AccessMode.AUTHORIZED_V2_DEVELOPMENT:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "load_development_data accepts AUTHORIZED_V2_DEVELOPMENT only; synthetic fixtures must use load_synthetic_development_data().",
        )

    # Step 1 & 2: Fail-closed authority verification happens BEFORE opening train.csv or data/schema/
    snapshot = resolve_and_verify_source_snapshot(config, access_context)

    if verify_source_schemas:
        validate_source_schemas_against_config(config, project_root=access_context.project_root)

    parsed = parse_verified_csv_snapshot(snapshot, config=config)
    _, ctx = validate_parsed_dataset(
        parsed,
        config=config,
        access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        enforce_v2_release_counts=True,
        enforce_v2_landmark_missingness=True,
        require_3_landmarks_per_patient=require_3_landmarks_per_patient,
        access_context=access_context,
    )
    return ctx
