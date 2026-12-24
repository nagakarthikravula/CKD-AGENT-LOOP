"""Phase 4.1 dataset schema, integrity, grouping, missingness, and leakage validator.

All raised `DataPipelineError` instances emit sanitized messages using allowlisted
schema identifiers and `from None` exception handling (no raw cell values,
untrusted column names, raw patient/landmark IDs, or chained tracebacks).
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ml.config import (
    EXPECTED_FEATURE_BUNDLE,
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_CATEGORICAL_PREDICTORS,
    VERIFIED_V2_ELIGIBLE_PREDICTORS,
    VERIFIED_V2_NUMERIC_PREDICTORS,
    DevelopmentConfig,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_access import AccessMode, DevelopmentAccessContext
from ml.data_context import (
    DatasetContext,
    DatasetValidationReport,
    create_validated_dataset_context,
)
from ml.data_errors import DataErrorCode, DataPipelineError, safe_schema_column_label
from ml.dataset_fingerprint import (
    DATASET_FINGERPRINT_PROTOCOL_VERSION,
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
    ROW_ORDERING_POLICY,
    TARGET_SCHEMA_IDENTITY,
    compute_canonical_digest_from_frames,
    validate_strict_float64_scalar,
    validate_strict_int64_scalar,
)

EXPECTED_PREDICTION_MONTHS = frozenset({0, 6, 12})
EXPECTED_SEX_CATEGORIES = frozenset({"female", "male"})
EXPECTED_DEV_SPLIT_TOKEN = "train"
EXPECTED_SOURCE_COLUMNS: tuple[str, ...] = (
    METADATA_EXCLUSIONS + ORDERED_V2_PREDICTORS + (PRIMARY_TARGET_COLUMN,)
)
_ASCII_INT_RE = re.compile(r"^[+-]?[0-9]+$", re.ASCII)


@dataclass(frozen=True)
class ParsedDevelopmentDataset:
    """Internal pre-validation dataset container produced by strict CSV parsing."""

    source_relative_path: str
    raw_source_sha256: str
    access_mode: AccessMode
    header: tuple[str, ...]
    X: pd.DataFrame
    y: pd.Series
    groups: pd.Series
    metadata: pd.DataFrame
    duplicate_row_count: int
    source_category: str = "SYNTHETIC_FIXTURE"


def validate_source_schemas_against_config(
    config: DevelopmentConfig,
    *,
    project_root: Path,
) -> dict[str, Any]:
    """Validate data/schema/{feature_schema.json,feature_dictionary.csv,target_schema.json}.

    Never opens any patient-level CSV file and rejects symlinked schema files.
    """
    if not isinstance(config, DevelopmentConfig):
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "config must be a validated DevelopmentConfig instance.",
        )
    if not isinstance(project_root, Path):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "project_root must be a pathlib.Path.",
        )

    schema_dir = project_root / "data" / "schema"
    if schema_dir.is_symlink():
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Symlink schema directory is prohibited.",
        )

    fs_path = schema_dir / "feature_schema.json"
    fd_path = schema_dir / "feature_dictionary.csv"
    ts_path = schema_dir / "target_schema.json"

    for fname, p in (
        ("feature_schema.json", fs_path),
        ("feature_dictionary.csv", fd_path),
        ("target_schema.json", ts_path),
    ):
        if p.is_symlink():
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Symlink schema file is prohibited.",
                safe_context={"schema_file": fname},
            )
        if not p.is_file():
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Required source schema file is missing.",
                safe_context={"schema_file": fname},
            )

    try:
        feature_schema = json.loads(fs_path.read_text(encoding="utf-8"))
        target_schema = json.loads(ts_path.read_text(encoding="utf-8"))
    except Exception:
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "Failed parsing source schema JSON.",
        ) from None

    if not isinstance(feature_schema, dict) or not isinstance(target_schema, dict):
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "Source schema JSON must decode to mappings.",
        )

    if feature_schema.get("version") != config.feature_target_policy.feature_schema_version:
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "feature_schema.json version mismatches config feature_schema_version.",
            safe_context={"schema_file": "feature_schema.json"},
        )
    if feature_schema.get("feature_count") != 37:
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "feature_schema.json feature_count must equal 37.",
            safe_context={"schema_file": "feature_schema.json"},
        )

    pred_cols = feature_schema.get("predictor_columns")
    if pred_cols != list(ORDERED_V2_PREDICTORS) or "mean_hba1c_pct" in (pred_cols or []):
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "feature_schema.json predictor_columns do not match ordered 37 V2 predictors with mean_hba1c.",
            safe_context={"schema_file": "feature_schema.json"},
        )
    if feature_schema.get("categorical_columns") != list(VERIFIED_V2_CATEGORICAL_PREDICTORS):
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "feature_schema.json categorical_columns mismatch.",
            safe_context={"schema_file": "feature_schema.json"},
        )
    if feature_schema.get("numeric_columns") != list(VERIFIED_V2_NUMERIC_PREDICTORS):
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "feature_schema.json numeric_columns mismatch.",
            safe_context={"schema_file": "feature_schema.json"},
        )
    if feature_schema.get("metadata_columns") != list(METADATA_EXCLUSIONS):
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "feature_schema.json metadata_columns mismatch.",
            safe_context={"schema_file": "feature_schema.json"},
        )

    excluded = set(feature_schema.get("excluded_from_model", []))
    if not (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)) <= excluded:
        raise DataPipelineError(
            DataErrorCode.DATA_LEAKAGE_DETECTED,
            "feature_schema.json excluded_from_model omits required metadata or target exclusions.",
            safe_context={"schema_file": "feature_schema.json"},
        )
    if set(pred_cols) & excluded:
        raise DataPipelineError(
            DataErrorCode.DATA_LEAKAGE_DETECTED,
            "feature_schema.json predictor_columns overlap excluded_from_model.",
            safe_context={"schema_file": "feature_schema.json"},
        )

    # Validate feature_dictionary.csv strictly without chained parser tracebacks
    try:
        with fd_path.open("r", encoding="utf-8", errors="strict", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            fd_header = next(reader, None)
            if fd_header != ["column", "role", "dtype", "train_missing_count"]:
                raise DataPipelineError(
                    DataErrorCode.DATA_SCHEMA_MISMATCH,
                    "feature_dictionary.csv header mismatch.",
                    safe_context={"schema_file": "feature_dictionary.csv"},
                )
            dict_map: dict[str, tuple[str, str, int]] = {}
            for row in reader:
                if len(row) != 4:
                    raise DataPipelineError(
                        DataErrorCode.DATA_SCHEMA_MISMATCH,
                        "Malformed row in feature_dictionary.csv.",
                        safe_context={"schema_file": "feature_dictionary.csv"},
                    )
                col, role, dtype, miss_s = row
                if col in dict_map:
                    raise DataPipelineError(
                        DataErrorCode.DATA_DUPLICATE_COLUMNS,
                        "Duplicate column detected in feature_dictionary.csv.",
                        safe_context={"schema_file": "feature_dictionary.csv", "column": col},
                    )
                if not _ASCII_INT_RE.fullmatch(miss_s) or len(miss_s) > 16:
                    raise DataPipelineError(
                        DataErrorCode.DATA_TYPE_INVALID,
                        "Invalid train_missing_count integer in feature_dictionary.csv.",
                        safe_context={"schema_file": "feature_dictionary.csv", "column": col},
                    )
                dict_map[col] = (role, dtype, int(miss_s))
    except DataPipelineError:
        raise
    except (OSError, UnicodeError, csv.Error):
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "Failed reading or parsing feature_dictionary.csv.",
            safe_context={"schema_file": "feature_dictionary.csv"},
        ) from None

    if set(dict_map.keys()) != set(ORDERED_V2_PREDICTORS):
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "feature_dictionary.csv columns do not match 37 V2 predictors.",
            safe_context={"schema_file": "feature_dictionary.csv"},
        )
    for col, (role, dtype, miss_cnt) in dict_map.items():
        if role != "predictor":
            raise DataPipelineError(
                DataErrorCode.DATA_FEATURE_INVALID,
                "feature_dictionary.csv non-predictor role detected.",
                safe_context={"schema_file": "feature_dictionary.csv", "column": col},
            )
        expected_dtype = (
            "str"
            if col == "sex"
            else ("int64" if col in (set(VERIFIED_V2_BINARY_INDICATORS) | {"visit_count"}) else "float64")
        )
        if dtype != expected_dtype:
            raise DataPipelineError(
                DataErrorCode.DATA_TYPE_INVALID,
                "feature_dictionary.csv dtype mismatch for predictor.",
                safe_context={"schema_file": "feature_dictionary.csv", "column": col},
            )
        expected_miss = (
            14000
            if col == "egfr_change_12m"
            else (7000 if col in (NULLABLE_HISTORICAL_FLOAT_PREDICTORS - {"egfr_change_12m"}) else 0)
        )
        if miss_cnt != expected_miss:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "feature_dictionary.csv missing count mismatch for predictor.",
                safe_context={"schema_file": "feature_dictionary.csv", "column": col},
            )

    if (
        target_schema.get("primary_target") != PRIMARY_TARGET_COLUMN
        or target_schema.get("task") != "binary_classification"
        or target_schema.get("prediction_horizon_months") != 12
        or target_schema.get("positive_class") != 1
        or target_schema.get("negative_class") != 0
        or target_schema.get("clinical_validation") is not False
        or set(target_schema.get("optional_targets", [])) != set(TARGET_EXCLUSIONS)
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_TARGET_INVALID,
            "target_schema.json does not match V2 simulated_decline_5pct_12m definition.",
            safe_context={"schema_file": "target_schema.json"},
        )

    return {
        "feature_schema_version": feature_schema["version"],
        "ordered_predictors": tuple(pred_cols),
        "primary_target": target_schema["primary_target"],
        "prediction_horizon_months": target_schema["prediction_horizon_months"],
        "clinical_validation": target_schema["clinical_validation"],
    }


def _canonicalize_order(
    X: pd.DataFrame,
    y: pd.Series,
    groups: pd.Series,
    metadata: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame]:
    """Sort all aligned structures canonically by unique landmark_id with RangeIndex."""
    n = len(X)
    order = sorted(range(n), key=lambda i: str(metadata["landmark_id"].iloc[i]))
    x_sorted = X.iloc[order].reset_index(drop=True)
    y_sorted = y.iloc[order].reset_index(drop=True)
    g_sorted = groups.iloc[order].reset_index(drop=True)
    m_sorted = metadata.iloc[order].reset_index(drop=True)
    return x_sorted, y_sorted, g_sorted, m_sorted


def validate_parsed_dataset(
    parsed: ParsedDevelopmentDataset,
    *,
    config: DevelopmentConfig,
    access_mode: AccessMode,
    enforce_v2_release_counts: bool,
    enforce_v2_landmark_missingness: bool = True,
    require_3_landmarks_per_patient: bool = True,
    access_context: DevelopmentAccessContext | None = None,
) -> tuple[DatasetValidationReport, DatasetContext]:
    """Validate parsed data against V2 invariants and return sanitized (report, DatasetContext)."""
    if not isinstance(parsed, ParsedDevelopmentDataset):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "parsed must be a ParsedDevelopmentDataset instance.",
        )
    if not isinstance(config, DevelopmentConfig):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "config must be a validated DevelopmentConfig instance.",
        )
    if not isinstance(access_mode, AccessMode):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "access_mode must be a valid AccessMode.",
        )

    is_synthetic = access_mode == AccessMode.SYNTHETIC_FIXTURE
    if not is_synthetic or enforce_v2_release_counts or access_context is not None:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual V2 dataset validation and release verification are blocked in Phase 4.1.1 pending Phase 4.2 isolation.",
        )

    if parsed.duplicate_row_count > 0:
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Exact duplicate rows detected in dataset.",
            safe_context={"duplicate_row_count": int(parsed.duplicate_row_count)},
        )

    X = parsed.X
    y = parsed.y
    groups = parsed.groups
    metadata = parsed.metadata
    n = len(X)
    if n == 0:
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Parsed dataset contains 0 rows.",
        )

    if not (len(y) == n and len(groups) == n and len(metadata) == n):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Row count mismatch between parsed X, y, groups, and metadata.",
        )
    if not (X.index.equals(y.index) and X.index.equals(groups.index) and X.index.equals(metadata.index)):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Index alignment broken between parsed X, y, groups, and metadata.",
        )

    if tuple(X.columns) != ORDERED_V2_PREDICTORS:
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "Feature matrix columns do not match exact ordered 37 V2 predictors.",
        )
    if "mean_hba1c_pct" in X.columns or "mean_hba1c" not in X.columns:
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "Feature matrix must contain 'mean_hba1c' and reject 'mean_hba1c_pct'.",
        )
    if set(X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)):
        raise DataPipelineError(
            DataErrorCode.DATA_LEAKAGE_DETECTED,
            "Prohibited metadata or target columns found in predictor matrix X.",
        )

    if tuple(metadata.columns) != METADATA_EXCLUSIONS:
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "Metadata columns do not match expected V2 metadata inventory.",
        )

    splits = metadata["split"].tolist()
    bad_split_count = sum(1 for sp in splits if sp != EXPECTED_DEV_SPLIT_TOKEN)
    if bad_split_count > 0:
        raise DataPipelineError(
            DataErrorCode.DATA_PARTITION_INVALID,
            "Mixed or unauthorized split labels detected.",
            safe_context={"column": "split", "violation_count": bad_split_count},
        )

    patient_vals = metadata["patient_id"].tolist()
    landmark_vals = metadata["landmark_id"].tolist()
    month_vals = metadata["prediction_month"].tolist()
    group_vals = groups.tolist()

    if any(not isinstance(v, str) or v.strip() == "" for v in patient_vals):
        raise DataPipelineError(
            DataErrorCode.DATA_PATIENT_GROUP_INVALID,
            "Missing or invalid patient_id values detected.",
            safe_context={"column": "patient_id"},
        )
    if any(not isinstance(v, str) or v.strip() == "" for v in landmark_vals):
        raise DataPipelineError(
            DataErrorCode.DATA_PATIENT_GROUP_INVALID,
            "Missing or invalid landmark_id values detected.",
            safe_context={"column": "landmark_id"},
        )
    if any(not isinstance(g, str) for g in group_vals) or group_vals != patient_vals:
        raise DataPipelineError(
            DataErrorCode.DATA_PATIENT_GROUP_INVALID,
            "Grouping vector misaligned with metadata.patient_id.",
            safe_context={"column": "patient_id"},
        )

    if len(set(landmark_vals)) != n:
        dup_lm_count = n - len(set(landmark_vals))
        raise DataPipelineError(
            DataErrorCode.DATA_DUPLICATE_LANDMARK,
            "Duplicate landmark_id values detected.",
            safe_context={"column": "landmark_id", "duplicate_landmark_count": dup_lm_count},
        )

    patient_month_map: dict[str, list[int]] = defaultdict(list)
    seen_pm: set[tuple[str, int]] = set()
    clean_months: list[int] = []
    for pid, pm in zip(patient_vals, month_vals):
        pm_int = validate_strict_int64_scalar(pm, col_name="prediction_month")
        if pm_int not in EXPECTED_PREDICTION_MONTHS:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Unexpected prediction_month value; expected one of {0, 6, 12}.",
                safe_context={"column": "prediction_month"},
            )
        if (pid, pm_int) in seen_pm:
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Duplicate (patient_id, prediction_month) combination detected.",
            )
        seen_pm.add((pid, pm_int))
        patient_month_map[pid].append(pm_int)
        clean_months.append(pm_int)

    if enforce_v2_release_counts or require_3_landmarks_per_patient:
        incomplete_patients = sum(
            1 for months in patient_month_map.values() if set(months) != EXPECTED_PREDICTION_MONTHS or len(months) != 3
        )
        if incomplete_patients > 0:
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Patients lack complete {0, 6, 12} landmark triplets.",
                safe_context={"incomplete_patient_count": incomplete_patients},
            )

    y_list = y.tolist()
    pos_count = 0
    for v in y_list:
        y_int = validate_strict_int64_scalar(
            v,
            col_name=PRIMARY_TARGET_COLUMN,
            min_value=0,
            max_value=1,
            is_target=True,
        )
        if y_int == 1:
            pos_count += 1
    neg_count = n - pos_count

    sex_vals = X["sex"].tolist()
    invalid_sex_count = sum(1 for v in sex_vals if not isinstance(v, str) or v not in EXPECTED_SEX_CATEGORIES)
    if invalid_sex_count > 0:
        raise DataPipelineError(
            DataErrorCode.DATA_TYPE_INVALID,
            "Invalid categorical value(s) detected in 'sex'.",
            safe_context={"column": "sex", "violation_count": invalid_sex_count},
        )
    sex_counts = Counter(sex_vals)

    for bcol in VERIFIED_V2_BINARY_INDICATORS:
        for v in X[bcol].tolist():
            validate_strict_int64_scalar(v, col_name=bcol, min_value=0, max_value=1)

    for v in X["visit_count"].tolist():
        validate_strict_int64_scalar(v, col_name="visit_count", min_value=0, max_value=(2**63 - 1))

    aggregate_missingness: dict[str, int] = {}
    missing_by_month: dict[str, dict[str, int]] = {"0": {}, "6": {}, "12": {}}
    month_series = pd.Series(clean_months, index=metadata.index, dtype=np.int64)
    landmark_dist = {str(m): int((month_series == m).sum()) for m in (0, 6, 12)}

    for col in VERIFIED_V2_NUMERIC_PREDICTORS:
        allow_null = col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS
        arr = np.asarray(
            [validate_strict_float64_scalar(nv, col_name=col, allow_missing=allow_null) for nv in X[col].tolist()],
            dtype=np.float64,
        )
        is_nan = np.isnan(arr)
        total_miss = int(np.sum(is_nan))
        aggregate_missingness[col] = total_miss

        if col not in NULLABLE_HISTORICAL_FLOAT_PREDICTORS:
            if total_miss > 0:
                raise DataPipelineError(
                    DataErrorCode.DATA_MISSINGNESS_INVALID,
                    "Unexpected missing value(s) in non-nullable predictor.",
                    safe_context={"column": col, "missing_count": total_miss},
                )
        elif enforce_v2_landmark_missingness:
            for m in (0, 6, 12):
                mask = (month_series == m).to_numpy()
                if not np.any(mask):
                    continue
                m_miss = int(np.sum(is_nan[mask]))
                m_total = int(np.sum(mask))
                missing_by_month[str(m)][col] = m_miss

                if m == 0 and m_miss != m_total:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Structural missingness violation at prediction_month=0.",
                        safe_context={"column": col, "prediction_month": 0},
                    )
                if m == 6:
                    if col == "egfr_change_12m" and m_miss != m_total:
                        raise DataPipelineError(
                            DataErrorCode.DATA_MISSINGNESS_INVALID,
                            "Structural missingness violation at prediction_month=6.",
                            safe_context={"column": col, "prediction_month": 6},
                        )
                    if col != "egfr_change_12m" and m_miss != 0:
                        raise DataPipelineError(
                            DataErrorCode.DATA_MISSINGNESS_INVALID,
                            "Unexpected missing value at prediction_month=6.",
                            safe_context={"column": col, "prediction_month": 6},
                        )
                if m == 12 and m_miss != 0:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Structural missingness violation at prediction_month=12.",
                        safe_context={"column": col, "prediction_month": 12},
                    )

    aggregate_missingness["sex"] = 0

    release_passed = False
    if enforce_v2_release_counts:
        ds = config.dataset_identity
        if (
            n != ds.expected_rows
            or len(patient_month_map) != ds.expected_patients
            or pos_count != ds.positive_target_rows
            or neg_count != ds.negative_target_rows
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Dataset row/patient/target counts do not match verified V2 release invariants.",
                safe_context={
                    "observed_rows": n,
                    "observed_patients": len(patient_month_map),
                    "observed_pos": pos_count,
                    "observed_neg": neg_count,
                },
            )
        if any(landmark_dist[str(m)] != ds.expected_patients for m in (0, 6, 12)):
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "V2 release requires 7,000 rows at each prediction_month {0, 6, 12}.",
            )
        if aggregate_missingness["egfr_change_12m"] != 14000 or any(
            aggregate_missingness[c] != 7000
            for c in (NULLABLE_HISTORICAL_FLOAT_PREDICTORS - {"egfr_change_12m"})
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "V2 release missing counts do not match 14,000 / 7,000 baseline.",
            )
        release_passed = True

    constant_observed = tuple(
        col
        for col in VERIFIED_V2_NUMERIC_PREDICTORS
        if X[col].nunique(dropna=True) <= 1
    )

    x_canon, y_canon, g_canon, m_canon = _canonicalize_order(X, y, groups, metadata)
    canonical_fp = compute_canonical_digest_from_frames(
        X=x_canon,
        y=y_canon,
        groups=g_canon,
        metadata=m_canon,
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=config.feature_target_policy.feature_bundle,
        ordered_predictors=ORDERED_V2_PREDICTORS,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
    )

    source_category = "SYNTHETIC_FIXTURE" if is_synthetic else "ACTUAL_V2_DEVELOPMENT"
    actual_rel_ver = "NOT_APPLICABLE" if is_synthetic else "VERIFIED"
    actual_auth = "NOT_ESTABLISHED" if is_synthetic else "ESTABLISHED"
    prod_eligible = not is_synthetic
    actual_fp_status = "NOT_ESTABLISHED" if is_synthetic else "ESTABLISHED"

    report = DatasetValidationReport(
        validation_status="PASS",
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=EXPECTED_FEATURE_BUNDLE,
        access_mode=access_mode.value,
        raw_source_sha256=parsed.raw_source_sha256,
        canonical_dataset_fingerprint=canonical_fp,
        fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
        row_ordering_policy=ROW_ORDERING_POLICY,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
        row_count=n,
        patient_count=len(patient_month_map),
        feature_count=len(ORDERED_V2_PREDICTORS),
        ordered_feature_names=ORDERED_V2_PREDICTORS,
        target_distribution={"positive_1": pos_count, "negative_0": neg_count},
        aggregate_missingness=aggregate_missingness,
        missingness_by_prediction_month=missing_by_month,
        landmark_distribution=landmark_dist,
        sex_distribution={k: int(v) for k, v in sorted(sex_counts.items())},
        constant_predictors_observed=constant_observed,
        duplicate_row_count=parsed.duplicate_row_count,
        duplicate_landmark_count=0,
        duplicate_patient_month_count=0,
        schema_checks_passed=True,
        leakage_checks_passed=True,
        dtype_checks_passed=True,
        access_boundary_verified=True,
        release_verification_enforced=enforce_v2_release_counts,
        release_verification_passed=release_passed,
        source_category=source_category,
        actual_release_verification=actual_rel_ver,
        actual_data_authorization=actual_auth,
        production_lineage_eligible=prod_eligible,
        actual_v2_fingerprint_status=actual_fp_status,
        error_codes=(),
        warnings=(),
        limitations=(
            "Synthetic POC dataset (clinical_validation=False); static CSV checks cannot independently prove upstream longitudinal timeline generation.",
        ),
    )

    ctx = create_validated_dataset_context(
        X=x_canon,
        y=y_canon,
        groups=g_canon,
        metadata=m_canon,
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        raw_source_sha256=parsed.raw_source_sha256,
        canonical_dataset_fingerprint=canonical_fp,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
        access_mode=access_mode.value,
        validation_report=report,
        source_category=source_category,
        actual_release_verification=actual_rel_ver,
        actual_data_authorization=actual_auth,
        production_lineage_eligible=prod_eligible,
        actual_v2_fingerprint_status=actual_fp_status,
    )
    return report, ctx


def validate_development_data(dataset_context: DatasetContext) -> DatasetValidationReport:
    """Public validation interface verifying DatasetContext integrity and invariants."""
    if not isinstance(dataset_context, DatasetContext):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "dataset_context must be a DatasetContext instance.",
        )
    dataset_context.verify_integrity()
    return dataset_context.validation_report
