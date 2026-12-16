"""Phase 1 dataset inspection, schema verification, and structural leakage audit.

Inspects the authorized CKD ML Handover V2 package using Python 3.11 standard
library modules only, without modifying source data or exporting patient-level
records.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EXPECTED_HANDOVER_FILES: dict[str, str] = {
    "LIMITATIONS.md": "markdown",
    "README.md": "markdown",
    "datasets/train.csv": "csv",
    "datasets/validation.csv": "csv",
    "datasets/train_optional_targets.csv": "csv",
    "datasets/validation_optional_targets.csv": "csv",
    "reports/dataset_summary.json": "json",
    "reports/leakage_summary.json": "json",
    "schema/feature_dictionary.csv": "csv",
    "schema/feature_schema.json": "json",
    "schema/target_schema.json": "json",
}

EXPECTED_DATASET_VERSION = "V2"
EXPECTED_FEATURE_SCHEMA_VERSION = "2.0"

EXPECTED_V2_PREDICTORS: tuple[str, ...] = (
    "age_years",
    "bmi_kg_m2",
    "bun_mg_dl",
    "diabetes_history",
    "diastolic_bp_mmhg",
    "egfr_change_12m",
    "egfr_change_6m",
    "egfr_max",
    "egfr_mean",
    "egfr_min",
    "egfr_slope_per_year",
    "egfr_std",
    "glucose_mg_dl",
    "hba1c_pct",
    "history_duration_months",
    "hypertension_history",
    "kidney_marker_abnormal",
    "latest_egfr",
    "latest_uacr",
    "mean_diastolic_bp",
    "mean_glucose",
    "mean_hba1c",
    "mean_systolic_bp",
    "months_since_last_visit",
    "potassium_mmol_l",
    "serum_albumin_g_dl",
    "serum_creatinine_mg_dl",
    "sex",
    "sodium_mmol_l",
    "systolic_bp_mmhg",
    "uacr_max",
    "uacr_mean",
    "uacr_slope_per_year",
    "uric_acid_mg_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    "visit_count",
)
EXPECTED_V2_CATEGORICAL_COLUMNS: tuple[str, ...] = ("sex",)
EXPECTED_V2_METADATA_COLUMNS: tuple[str, ...] = (
    "landmark_id",
    "patient_id",
    "prediction_month",
    "split",
)
EXPECTED_V2_PRIMARY_TARGET = "simulated_decline_5pct_12m"
EXPECTED_V2_OPTIONAL_TARGETS: tuple[str, ...] = (
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "future_egfr_change_12m",
)

V2_HISTORY_12M_COLUMNS: frozenset[str] = frozenset({"egfr_change_12m"})
V2_HISTORY_6M_COLUMNS: frozenset[str] = frozenset(
    {"egfr_change_6m", "egfr_slope_per_year", "egfr_std", "uacr_slope_per_year"}
)

V2_HANDOVER_REFERENCE_COUNTS: dict[str, int] = {
    "training_rows": 21000,
    "validation_rows": 4500,
    "training_patients": 7000,
    "validation_patients": 1500,
    "training_positive_count": 5305,
    "training_negative_count": 15695,
    "validation_positive_count": 1081,
    "validation_negative_count": 3419,
    "total_columns": 42,
    "authorized_predictors": 37,
}

EXPECTED_PREDICTION_MONTHS: tuple[int, ...] = (0, 6, 12)
EXPECTED_SEX_VALUES: tuple[str, ...] = ("female", "male")
EXPECTED_BINARY_VALUES: tuple[str, ...] = ("0", "1")
EXPECTED_SPLITS: dict[str, str] = {
    "train": "train",
    "validation": "validation",
}


def compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hex digest of a file using buffered binary reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def linear_quantile(sorted_values: list[float], q: float) -> float:
    """Compute a quantile via linear interpolation (Type 7 / NumPy linear method).

    For sorted values x[0..n-1] and probability q in [0, 1], evaluates at index
    pos = q * (n - 1), linearly interpolating between floor(pos) and ceil(pos).
    """
    if not sorted_values:
        raise ValueError("Cannot compute quantile of an empty sequence.")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    lower = math.floor(pos)
    upper = math.ceil(pos)
    if lower == upper:
        return float(sorted_values[lower])
    fraction = pos - lower
    return float(
        sorted_values[lower] + fraction * (sorted_values[upper] - sorted_values[lower])
    )


def compute_numeric_stats(
    values: list[float], missing_count: int
) -> dict[str, Any]:
    """Compute descriptive statistics for valid finite numeric observations."""
    valid_count = len(values)
    total_count = valid_count + missing_count
    missing_pct = (missing_count / total_count * 100.0) if total_count > 0 else 0.0

    if valid_count == 0:
        return {
            "valid_count": 0,
            "missing_count": missing_count,
            "missing_pct": round(missing_pct, 6),
            "min": None,
            "max": None,
            "mean": None,
            "median": None,
            "std": None,
            "q1": None,
            "q3": None,
        }

    sorted_vals = sorted(values)
    mean_val = statistics.fmean(sorted_vals)
    median_val = linear_quantile(sorted_vals, 0.5)
    q1_val = linear_quantile(sorted_vals, 0.25)
    q3_val = linear_quantile(sorted_vals, 0.75)
    std_val = statistics.stdev(sorted_vals) if valid_count >= 2 else 0.0

    return {
        "valid_count": valid_count,
        "missing_count": missing_count,
        "missing_pct": round(missing_pct, 6),
        "min": round(sorted_vals[0], 6),
        "max": round(sorted_vals[-1], 6),
        "mean": round(mean_val, 6),
        "median": round(median_val, 6),
        "std": round(std_val, 6),
        "q1": round(q1_val, 6),
        "q3": round(q3_val, 6),
    }


def _is_strict_int_value(value: Any) -> bool:
    """Return True if value is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_string_list(value: Any) -> bool:
    """Return True if value is a list containing only strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _find_duplicates(items: list[str]) -> list[str]:
    """Return sorted duplicate entries in a list of strings."""
    counts = Counter(items)
    return sorted(item for item, cnt in counts.items() if cnt > 1)


def _inspect_single_file(data_dir: Path, rel_path: str, file_type: str) -> dict[str, Any]:
    """Inspect existence, size, checksum, readability, and basic syntax of one file."""
    target = data_dir / rel_path
    record: dict[str, Any] = {
        "relative_path": rel_path,
        "file_type": file_type,
        "exists": target.is_file(),
        "size_bytes": None,
        "sha256": None,
        "readable": False,
        "valid_format": False,
        "error": None,
    }
    if not target.is_file():
        record["error"] = "Missing required handover file."
        return record

    try:
        record["size_bytes"] = target.stat().st_size
        record["sha256"] = compute_sha256(target)
        if file_type == "json":
            with target.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            record["readable"] = True
            if not isinstance(payload, dict):
                record["error"] = "JSON root must be an object."
            else:
                record["valid_format"] = True
        elif file_type == "csv":
            with target.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.reader(handle, strict=True)
                header = next(reader, None)
                if header is None or len(header) == 0:
                    record["readable"] = True
                    record["error"] = "CSV file has no header row."
                else:
                    for _ in reader:
                        pass
                    record["readable"] = True
                    record["valid_format"] = True
        else:
            with target.open("r", encoding="utf-8") as handle:
                _ = handle.read()
            record["readable"] = True
            record["valid_format"] = True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error) as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"

    return record


def build_inventory(data_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """Verify the 11 authorized handover files and reject any unexpected files."""
    failures: list[str] = []
    files_info: list[dict[str, Any]] = []

    if not data_dir.is_dir():
        failures.append(f"Data directory does not exist or is not a directory: {data_dir.as_posix()}")

    for rel_path, file_type in sorted(EXPECTED_HANDOVER_FILES.items()):
        info = _inspect_single_file(data_dir, rel_path, file_type)
        files_info.append(info)
        if not info["exists"] or not info["readable"] or not info["valid_format"]:
            failures.append(
                f"Inventory check failed for {rel_path}: {info['error']}"
            )

    # List unexpected relative paths only; never open or read their contents.
    unexpected_files: list[str] = []
    if data_dir.is_dir():
        for path in sorted(data_dir.rglob("*")):
            if path.is_file():
                rel = path.relative_to(data_dir).as_posix()
                if rel not in EXPECTED_HANDOVER_FILES:
                    unexpected_files.append(rel)

    if unexpected_files:
        failures.append(
            "Unexpected file(s) present in authorized data directory "
            f"(not inspected): {unexpected_files}"
        )

    inventory = {
        "expected_file_count": len(EXPECTED_HANDOVER_FILES),
        "present_file_count": sum(1 for item in files_info if item["exists"]),
        "valid_file_count": sum(1 for item in files_info if item["valid_format"]),
        "unexpected_files": unexpected_files,
        "files": files_info,
    }
    return inventory, failures


def load_json_file(path: Path) -> dict[str, Any]:
    """Load a UTF-8 JSON file and validate that its root is an object."""
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object in {path.name}.")
    return payload


def read_strict_csv(path: Path) -> tuple[list[str], list[list[str]], dict[str, Any]]:
    """Read a CSV file strictly, checking quotation syntax, duplicate headers, and row lengths.

    Returns (header, valid_rows, parse_diagnostics).
    Malformed rows with column counts not equal to len(header) are counted and
    excluded from valid_rows rather than silently padded or truncated.
    """
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header = next(reader, None)
        if header is None or len(header) == 0:
            raise ValueError(f"CSV file {path.name} is empty and has no header.")

        header_counts = Counter(header)
        duplicate_headers = sorted(
            col for col, count in header_counts.items() if count > 1
        )
        blank_headers = sum(1 for col in header if col.strip() == "")

        valid_rows: list[list[str]] = []
        malformed_row_numbers: list[int] = []
        total_data_rows = 0

        for line_num, row in enumerate(reader, start=2):
            total_data_rows += 1
            if len(row) != len(header):
                malformed_row_numbers.append(line_num)
            else:
                valid_rows.append(row)

    diagnostics = {
        "total_data_rows": total_data_rows,
        "valid_column_count_rows": len(valid_rows),
        "malformed_row_count": len(malformed_row_numbers),
        "malformed_row_numbers_sample": malformed_row_numbers[:10],
        "duplicate_headers": duplicate_headers,
        "blank_header_count": blank_headers,
    }
    return header, valid_rows, diagnostics


def parse_readme_version(readme_path: Path) -> str | None:
    """Extract the dataset version tag (e.g., V2) from data/README.md."""
    text = readme_path.read_text(encoding="utf-8")
    match = re.search(r"Handover\s+(V\d+(?:\.\d+)?)", text, flags=re.IGNORECASE)
    return match.group(1).upper() if match else None


def _is_valid_v2_target_definition(definition: Any) -> bool:
    """Validate that target definition matches the approved V2 simulated 5% 12m eGFR semantics."""
    if not isinstance(definition, str):
        return False
    lowered = " ".join(definition.lower().split())
    if not lowered:
        return False
    if "confirmed" in lowered:
        return False
    has_pct = ("5 percent" in lowered) or ("5%" in lowered)
    return (
        "simulated" in lowered
        and "egfr" in lowered
        and "decline" in lowered
        and has_pct
        and "at least 5" in lowered
        and "exact" in lowered
        and "12" in lowered
    )


def inspect_schemas(
    data_dir: Path, inventory: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Inspect official schemas, enforce V2 contract rules, and cross-check feature_dictionary.csv."""
    failures: list[str] = []
    file_hashes = {
        item["relative_path"]: item["sha256"] for item in inventory["files"]
    }

    feature_schema = load_json_file(data_dir / "schema/feature_schema.json")
    target_schema = load_json_file(data_dir / "schema/target_schema.json")
    dict_header, dict_rows, dict_diag = read_strict_csv(
        data_dir / "schema/feature_dictionary.csv"
    )
    dataset_version = parse_readme_version(data_dir / "README.md")

    if dict_diag["duplicate_headers"] or dict_diag["malformed_row_count"] > 0 or dict_diag["blank_header_count"] > 0:
        failures.append(
            "feature_dictionary.csv failed strict CSV parsing: "
            f"duplicate_headers={dict_diag['duplicate_headers']}, "
            f"malformed_rows={dict_diag['malformed_row_count']}, "
            f"blank_headers={dict_diag['blank_header_count']}"
        )

    expected_dict_cols = ["column", "role", "dtype", "train_missing_count"]
    if dict_header != expected_dict_cols:
        failures.append(
            f"Unexpected feature_dictionary.csv header: {dict_header} != {expected_dict_cols}"
        )

    required_feature_schema_keys = {
        "version",
        "feature_count",
        "predictor_columns",
        "categorical_columns",
        "numeric_columns",
        "metadata_columns",
        "excluded_from_model",
        "missing_history_policy",
    }
    missing_fs_keys = sorted(required_feature_schema_keys - set(feature_schema.keys()))
    if missing_fs_keys:
        failures.append(f"feature_schema.json missing mandatory fields: {missing_fs_keys}")

    required_target_schema_keys = {
        "primary_target",
        "task",
        "prediction_horizon_months",
        "positive_class",
        "negative_class",
        "definition",
        "optional_targets",
        "clinical_validation",
    }
    missing_ts_keys = sorted(required_target_schema_keys - set(target_schema.keys()))
    if missing_ts_keys:
        failures.append(f"target_schema.json missing mandatory fields: {missing_ts_keys}")

    # Validate list types cleanly before converting to sets
    list_type_errors: list[str] = []
    for key in (
        "predictor_columns",
        "categorical_columns",
        "numeric_columns",
        "metadata_columns",
        "excluded_from_model",
    ):
        val = feature_schema.get(key)
        if not _is_string_list(val):
            list_type_errors.append(f"feature_schema.{key}")
    if not _is_string_list(target_schema.get("optional_targets")):
        list_type_errors.append("target_schema.optional_targets")
    if list_type_errors:
        failures.append(
            f"Invalid non-string-list schema field(s): {list_type_errors}"
        )

    predictor_columns: list[str] = (
        list(feature_schema["predictor_columns"])
        if _is_string_list(feature_schema.get("predictor_columns"))
        else []
    )
    categorical_columns: list[str] = (
        list(feature_schema["categorical_columns"])
        if _is_string_list(feature_schema.get("categorical_columns"))
        else []
    )
    numeric_columns: list[str] = (
        list(feature_schema["numeric_columns"])
        if _is_string_list(feature_schema.get("numeric_columns"))
        else []
    )
    metadata_columns: list[str] = (
        list(feature_schema["metadata_columns"])
        if _is_string_list(feature_schema.get("metadata_columns"))
        else []
    )
    excluded_from_model: list[str] = (
        list(feature_schema["excluded_from_model"])
        if _is_string_list(feature_schema.get("excluded_from_model"))
        else []
    )
    feature_count = feature_schema.get("feature_count")
    schema_version = feature_schema.get("version")
    missing_history_policy = feature_schema.get("missing_history_policy")

    primary_target_raw = target_schema.get("primary_target")
    primary_target: str = primary_target_raw if isinstance(primary_target_raw, str) else ""
    optional_targets: list[str] = (
        list(target_schema["optional_targets"])
        if _is_string_list(target_schema.get("optional_targets"))
        else []
    )
    excluded_future_outcomes = [
        col for col in optional_targets if col != primary_target
    ]

    # Duplicate checks across every schema list
    schema_list_duplicates = {
        k: dups
        for k, lst in (
            ("predictor_columns", predictor_columns),
            ("categorical_columns", categorical_columns),
            ("numeric_columns", numeric_columns),
            ("metadata_columns", metadata_columns),
            ("excluded_from_model", excluded_from_model),
            ("optional_targets", optional_targets),
        )
        if (dups := _find_duplicates(lst))
    }

    predictor_set = set(predictor_columns)
    cat_set = set(categorical_columns)
    num_set = set(numeric_columns)
    meta_set = set(metadata_columns)
    excluded_set = set(excluded_from_model)
    opt_set = set(optional_targets)

    checks: dict[str, Any] = {}
    checks["dataset_version_is_v2"] = dataset_version == EXPECTED_DATASET_VERSION
    checks["feature_schema_version_is_2_0"] = (
        isinstance(schema_version, str) and schema_version == EXPECTED_FEATURE_SCHEMA_VERSION
    )
    checks["missing_history_policy_present"] = (
        isinstance(missing_history_policy, str) and missing_history_policy.strip() != ""
    )
    checks["no_duplicate_schema_list_entries"] = len(schema_list_duplicates) == 0
    checks["feature_count_matches_predictor_list"] = (
        _is_strict_int_value(feature_count)
        and feature_count == len(predictor_columns)
        and len(predictor_columns) == len(predictor_set)
    )
    checks["exact_37_predictors_36_numeric_1_categorical"] = (
        len(predictor_columns) == 37
        and len(predictor_set) == 37
        and len(numeric_columns) == 36
        and len(num_set) == 36
        and len(categorical_columns) == 1
        and len(cat_set) == 1
    )
    checks["authorized_predictors_match_v2_reference"] = (
        predictor_set == set(EXPECTED_V2_PREDICTORS)
        and cat_set == set(EXPECTED_V2_CATEGORICAL_COLUMNS)
        and num_set == (set(EXPECTED_V2_PREDICTORS) - set(EXPECTED_V2_CATEGORICAL_COLUMNS))
    )
    checks["metadata_columns_match_v2_reference"] = (
        len(metadata_columns) == 4
        and meta_set == set(EXPECTED_V2_METADATA_COLUMNS)
    )
    checks["categorical_and_numeric_partition_predictors"] = (
        (cat_set | num_set) == predictor_set and len(cat_set & num_set) == 0
    )
    checks["metadata_disjoint_from_predictors"] = len(meta_set & predictor_set) == 0
    checks["no_predictor_in_excluded_from_model"] = len(predictor_set & excluded_set) == 0
    checks["primary_target_excluded_from_predictors"] = (
        primary_target != "" and primary_target not in predictor_set
    )
    checks["optional_targets_excluded_from_predictors"] = (
        len(opt_set & predictor_set) == 0
    )
    future_named_predictors = sorted(
        col for col in predictor_columns if col.startswith(("future_", "simulated_decline_"))
    )
    checks["no_future_named_predictors"] = len(future_named_predictors) == 0
    checks["all_metadata_and_targets_in_excluded_from_model"] = (
        (meta_set | opt_set | {primary_target}) <= excluded_set
    )

    # Target schema enforcement (Correction B + Hardening 4)
    checks["target_schema_mandatory_fields_present"] = len(missing_ts_keys) == 0
    checks["target_primary_matches_v2"] = primary_target == EXPECTED_V2_PRIMARY_TARGET
    checks["target_task_is_binary_classification"] = (
        target_schema.get("task") == "binary_classification"
    )
    checks["target_horizon_is_12_months"] = (
        _is_strict_int_value(target_schema.get("prediction_horizon_months"))
        and target_schema.get("prediction_horizon_months") == 12
    )
    checks["target_classes_are_1_and_0"] = (
        _is_strict_int_value(target_schema.get("positive_class"))
        and target_schema.get("positive_class") == 1
        and _is_strict_int_value(target_schema.get("negative_class"))
        and target_schema.get("negative_class") == 0
    )
    checks["target_clinical_validation_is_false"] = (
        isinstance(target_schema.get("clinical_validation"), bool)
        and target_schema.get("clinical_validation") is False
    )
    checks["target_definition_valid_v2_semantics"] = _is_valid_v2_target_definition(
        target_schema.get("definition")
    )
    checks["optional_targets_match_v2_reference"] = (
        len(optional_targets) == len(EXPECTED_V2_OPTIONAL_TARGETS)
        and opt_set == set(EXPECTED_V2_OPTIONAL_TARGETS)
    )

    # Parse feature_dictionary.csv
    dict_entries: dict[str, dict[str, Any]] = {}
    dict_duplicate_columns: list[str] = []
    dict_invalid_missing_counts: list[str] = []
    dict_negative_missing_counts: list[str] = []

    if dict_header == expected_dict_cols:
        col_idx = {name: i for i, name in enumerate(dict_header)}
        for row in dict_rows:
            col_name = row[col_idx["column"]]
            role = row[col_idx["role"]]
            dtype = row[col_idx["dtype"]]
            missing_raw = row[col_idx["train_missing_count"]]
            if col_name in dict_entries:
                dict_duplicate_columns.append(col_name)
            parsed_missing = _parse_strict_int(missing_raw)
            if parsed_missing is None:
                missing_int: int | None = None
                dict_invalid_missing_counts.append(col_name)
            else:
                missing_int = parsed_missing
                if missing_int < 0:
                    dict_negative_missing_counts.append(col_name)
            dict_entries[col_name] = {
                "role": role,
                "dtype": dtype,
                "documented_train_missing_count": missing_int,
            }

    dict_cols_set = set(dict_entries.keys())
    dtype_mismatches: list[str] = []
    non_predictor_roles: list[str] = []
    for col_name, info in dict_entries.items():
        if info["role"] != "predictor":
            non_predictor_roles.append(col_name)
        if col_name in cat_set and info["dtype"] not in ("str", "string", "object"):
            dtype_mismatches.append(col_name)
        if col_name in num_set and info["dtype"] not in ("float64", "int64"):
            dtype_mismatches.append(col_name)

    checks["dictionary_matches_predictor_columns"] = (
        dict_cols_set == predictor_set and len(dict_duplicate_columns) == 0
    )
    checks["dictionary_roles_all_predictor"] = len(non_predictor_roles) == 0
    checks["dictionary_dtypes_consistent"] = len(dtype_mismatches) == 0
    checks["dictionary_missing_counts_valid_non_negative_integers"] = (
        len(dict_invalid_missing_counts) == 0 and len(dict_negative_missing_counts) == 0
    )

    discrepancies: list[str] = []
    for check_name, passed in checks.items():
        if not passed:
            msg = f"Schema validation failed: {check_name}"
            if check_name == "dataset_version_is_v2":
                msg = f"Dataset version mismatch: observed {dataset_version!r}, expected {EXPECTED_DATASET_VERSION!r}."
            elif check_name == "feature_schema_version_is_2_0":
                msg = f"Feature schema version mismatch: observed {schema_version!r}, expected {EXPECTED_FEATURE_SCHEMA_VERSION!r}."
            elif check_name == "no_duplicate_schema_list_entries":
                msg = f"Duplicate entries in schema list(s): {schema_list_duplicates}."
            elif check_name == "dictionary_missing_counts_valid_non_negative_integers":
                msg = (
                    "Invalid or negative train_missing_count in feature_dictionary.csv: "
                    f"invalid={dict_invalid_missing_counts}, negative={dict_negative_missing_counts}."
                )
            discrepancies.append(msg)
            failures.append(msg)

    binary_indicator_candidates = sorted(
        col
        for col, info in dict_entries.items()
        if info["dtype"] == "int64" and col.endswith(("_history", "_abnormal"))
    )
    integer_predictors = sorted(
        col
        for col, info in dict_entries.items()
        if info["dtype"] == "int64"
    )

    feature_definitions: dict[str, dict[str, Any]] = {}
    for col in predictor_columns:
        d_info = dict_entries.get(col, {})
        feature_definitions[col] = {
            "category": "categorical" if col in cat_set else "numeric",
            "is_binary_indicator_candidate": col in binary_indicator_candidates,
            "is_integer_dtype": col in integer_predictors,
            "dictionary_role": d_info.get("role"),
            "dictionary_dtype": d_info.get("dtype"),
            "documented_train_missing_count": d_info.get("documented_train_missing_count"),
            "prose_definition_documented": False,
            "unit_explicitly_documented": False,
        }

    manifest = {
        "dataset_version": dataset_version,
        "feature_schema_version": schema_version,
        "source_schema_fingerprints": {
            "schema/feature_schema.json": file_hashes.get("schema/feature_schema.json"),
            "schema/target_schema.json": file_hashes.get("schema/target_schema.json"),
            "schema/feature_dictionary.csv": file_hashes.get("schema/feature_dictionary.csv"),
        },
        "predictor_count": len(predictor_columns),
        "authorized_predictors": predictor_columns,
        "feature_categories": {
            "categorical": categorical_columns,
            "numeric": numeric_columns,
            "integer_predictors": integer_predictors,
            "binary_indicator_candidates": binary_indicator_candidates,
        },
        "metadata_columns": metadata_columns,
        "primary_target": {
            "name": primary_target,
            "task": target_schema.get("task"),
            "prediction_horizon_months": target_schema.get("prediction_horizon_months"),
            "positive_class": target_schema.get("positive_class"),
            "negative_class": target_schema.get("negative_class"),
            "definition": target_schema.get("definition"),
            "clinical_validation": target_schema.get("clinical_validation"),
        },
        "optional_targets": optional_targets,
        "excluded_future_outcome_columns": excluded_future_outcomes,
        "excluded_from_model": excluded_from_model,
        "missing_history_policy": missing_history_policy,
        "feature_definitions": feature_definitions,
        "schema_notes": {
            "dictionary_columns": dict_header,
            "prose_definitions_and_units_present_in_dictionary": False,
            "target_schema_documents_future_egfr_change_formula": False,
        },
        "schema_cross_check": {
            "checks": checks,
            "schema_list_duplicates": schema_list_duplicates,
            "dictionary_only_columns": sorted(dict_cols_set - predictor_set),
            "schema_only_columns": sorted(predictor_set - dict_cols_set),
            "dictionary_duplicate_columns": dict_duplicate_columns,
            "dictionary_invalid_missing_counts": dict_invalid_missing_counts,
            "dictionary_negative_missing_counts": dict_negative_missing_counts,
            "dtype_mismatches": dtype_mismatches,
            "discrepancies": discrepancies,
        },
    }
    return manifest, failures


def _is_missing(raw_value: str) -> bool:
    """Return True only when a CSV cell is empty or whitespace-only."""
    return raw_value.strip() == ""


def _parse_strict_int(raw_value: str) -> int | None:
    """Parse a clean integer representation without accepting floats."""
    text = raw_value.strip()
    if not re.fullmatch(r"[+-]?\d+", text):
        return None
    return int(text)


def inspect_primary_dataset(
    csv_path: Path,
    expected_split: str,
    manifest: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Inspect a primary dataset CSV and return (public_summary, internal_sets, failures)."""
    failures: list[str] = []
    header, valid_rows, parse_diag = read_strict_csv(csv_path)

    predictor_cols: list[str] = manifest["authorized_predictors"]
    categorical_cols: set[str] = set(manifest["feature_categories"]["categorical"])
    numeric_cols: list[str] = manifest["feature_categories"]["numeric"]
    integer_cols: set[str] = set(manifest["feature_categories"].get("integer_predictors", []))
    binary_cols: set[str] = set(manifest["feature_categories"]["binary_indicator_candidates"])
    metadata_cols: list[str] = manifest["metadata_columns"]
    primary_target: str = manifest["primary_target"]["name"]

    required_cols = metadata_cols + predictor_cols + [primary_target]
    required_set = set(required_cols)
    header_set = set(header)

    missing_required_columns = sorted(required_set - header_set)
    unexpected_columns = sorted(header_set - required_set)

    if parse_diag["total_data_rows"] == 0:
        failures.append(f"{csv_path.name}: primary dataset is empty (0 data rows).")
    if parse_diag["duplicate_headers"]:
        failures.append(
            f"{csv_path.name}: duplicate CSV headers detected: {parse_diag['duplicate_headers']}"
        )
    if parse_diag["blank_header_count"] > 0:
        failures.append(
            f"{csv_path.name}: {parse_diag['blank_header_count']} blank CSV header column(s)."
        )
    if parse_diag["malformed_row_count"] > 0:
        failures.append(
            f"{csv_path.name}: {parse_diag['malformed_row_count']} malformed CSV rows with wrong column count."
        )
    if missing_required_columns:
        failures.append(
            f"{csv_path.name}: missing required columns: {missing_required_columns}"
        )
    if unexpected_columns:
        failures.append(
            f"{csv_path.name}: unexpected columns: {unexpected_columns}"
        )

    col_index: dict[str, int] = {}
    for idx, col_name in enumerate(header):
        if col_name not in col_index:
            col_index[col_name] = idx

    patient_ids: set[str] = set()
    landmark_ids: set[str] = set()
    duplicate_landmark_count = 0
    missing_patient_id_count = 0
    missing_landmark_id_count = 0

    patient_months: dict[str, list[int]] = defaultdict(list)
    duplicate_patient_month_count = 0
    seen_patient_month_pairs: set[tuple[str, int]] = set()

    row_hashes: set[bytes] = set()
    completely_duplicated_row_count = 0

    target_counts: Counter[str] = Counter()
    missing_target_count = 0
    invalid_target_values: Counter[str] = Counter()

    month_counts: Counter[str] = Counter()
    missing_month_count = 0
    invalid_month_values: Counter[str] = Counter()

    split_counts: Counter[str] = Counter()
    missing_split_count = 0
    unexpected_split_values: Counter[str] = Counter()

    missing_counts: dict[str, int] = {col: 0 for col in header}
    numeric_parse_failures: dict[str, int] = {col: 0 for col in numeric_cols if col in col_index}
    integer_parse_failures: dict[str, int] = {col: 0 for col in integer_cols if col in col_index}
    infinite_numeric_values: dict[str, int] = {col: 0 for col in numeric_cols if col in col_index}
    nan_numeric_values: dict[str, int] = {col: 0 for col in numeric_cols if col in col_index}
    numeric_values: dict[str, list[float]] = {col: [] for col in numeric_cols if col in col_index}

    categorical_counts: dict[str, Counter[str]] = {
        col: Counter() for col in categorical_cols if col in col_index
    }
    unexpected_categorical_values: dict[str, Counter[str]] = {
        col: Counter() for col in categorical_cols if col in col_index
    }
    unexpected_binary_values: dict[str, Counter[str]] = {
        col: Counter() for col in binary_cols if col in col_index
    }

    missing_by_month: dict[str, dict[str, int]] = {
        str(m): {col: 0 for col in predictor_cols if col in col_index}
        for m in EXPECTED_PREDICTION_MONTHS
    }
    rows_by_month: dict[str, int] = {str(m): 0 for m in EXPECTED_PREDICTION_MONTHS}

    landmark_records: dict[str, dict[str, str]] = {}
    target_equal_predictors: set[str] = {
        col for col in predictor_cols if col in col_index
    }

    for row in valid_rows:
        row_digest = hashlib.sha256("\x1f".join(row).encode("utf-8")).digest()
        if row_digest in row_hashes:
            completely_duplicated_row_count += 1
        else:
            row_hashes.add(row_digest)

        for col_name, idx in col_index.items():
            if _is_missing(row[idx]):
                missing_counts[col_name] += 1

        pid = row[col_index["patient_id"]].strip() if "patient_id" in col_index else ""
        lid = row[col_index["landmark_id"]].strip() if "landmark_id" in col_index else ""

        if "patient_id" in col_index:
            if pid == "":
                missing_patient_id_count += 1
            else:
                patient_ids.add(pid)

        if "landmark_id" in col_index:
            if lid == "":
                missing_landmark_id_count += 1
            else:
                if lid in landmark_ids:
                    duplicate_landmark_count += 1
                else:
                    landmark_ids.add(lid)

        month_int: int | None = None
        if "prediction_month" in col_index:
            raw_month = row[col_index["prediction_month"]].strip()
            if raw_month == "":
                missing_month_count += 1
            else:
                month_counts[raw_month] += 1
                parsed_month = _parse_strict_int(raw_month)
                if parsed_month is None or parsed_month not in EXPECTED_PREDICTION_MONTHS:
                    invalid_month_values[raw_month] += 1
                else:
                    month_int = parsed_month
                    rows_by_month[str(month_int)] += 1

        if pid != "" and month_int is not None:
            pair = (pid, month_int)
            if pair in seen_patient_month_pairs:
                duplicate_patient_month_count += 1
            else:
                seen_patient_month_pairs.add(pair)
            patient_months[pid].append(month_int)

        split_val = ""
        if "split" in col_index:
            split_val = row[col_index["split"]].strip()
            if split_val == "":
                missing_split_count += 1
            else:
                split_counts[split_val] += 1
                if split_val != expected_split:
                    unexpected_split_values[split_val] += 1

        target_val = ""
        if primary_target in col_index:
            target_val = row[col_index[primary_target]].strip()
            if target_val == "":
                missing_target_count += 1
            elif target_val not in EXPECTED_BINARY_VALUES:
                invalid_target_values[target_val] += 1
            else:
                target_counts[target_val] += 1

        if lid != "" and lid not in landmark_records:
            landmark_records[lid] = {
                "patient_id": pid,
                "prediction_month": str(month_int) if month_int is not None else "",
                "split": split_val,
                "primary_target": target_val,
            }

        for col in predictor_cols:
            if col not in col_index:
                continue
            raw_cell = row[col_index[col]]
            stripped = raw_cell.strip()

            if col in target_equal_predictors and stripped != target_val:
                target_equal_predictors.discard(col)

            if stripped == "":
                if month_int is not None:
                    missing_by_month[str(month_int)][col] += 1
                continue

            if col in categorical_cols:
                categorical_counts[col][stripped] += 1
                if col == "sex" and stripped not in EXPECTED_SEX_VALUES:
                    unexpected_categorical_values[col][stripped] += 1
            else:
                if col in integer_cols:
                    parsed_int = _parse_strict_int(stripped)
                    if parsed_int is None:
                        integer_parse_failures[col] += 1
                        try:
                            num_val = float(stripped)
                        except ValueError:
                            numeric_parse_failures[col] += 1
                        else:
                            if math.isnan(num_val):
                                nan_numeric_values[col] += 1
                            elif math.isinf(num_val):
                                infinite_numeric_values[col] += 1
                        continue
                    num_val = float(parsed_int)
                else:
                    try:
                        num_val = float(stripped)
                    except ValueError:
                        numeric_parse_failures[col] += 1
                        continue
                    if math.isnan(num_val):
                        nan_numeric_values[col] += 1
                        continue
                    if math.isinf(num_val):
                        infinite_numeric_values[col] += 1
                        continue
                numeric_values[col].append(num_val)
                if col in binary_cols and stripped not in EXPECTED_BINARY_VALUES:
                    unexpected_binary_values[col][stripped] += 1

    # Summarize landmarks per patient
    landmarks_per_patient_dist: Counter[int] = Counter()
    patients_with_exact_expected_months = 0
    expected_months_sorted = sorted(EXPECTED_PREDICTION_MONTHS)
    for months in patient_months.values():
        landmarks_per_patient_dist[len(months)] += 1
        if sorted(months) == expected_months_sorted:
            patients_with_exact_expected_months += 1

    total_rows = len(valid_rows)
    pos_count = target_counts.get("1", 0)
    neg_count = target_counts.get("0", 0)
    pos_pct = (pos_count / total_rows * 100.0) if total_rows > 0 else 0.0
    neg_pct = (neg_count / total_rows * 100.0) if total_rows > 0 else 0.0

    missing_summary: dict[str, dict[str, Any]] = {}
    for col in header:
        count = missing_counts[col]
        pct = (count / total_rows * 100.0) if total_rows > 0 else 0.0
        missing_summary[col] = {"count": count, "pct": round(pct, 6)}

    missing_by_month_summary: dict[str, Any] = {}
    for m_str, col_map in missing_by_month.items():
        m_rows = rows_by_month[m_str]
        nonzero_cols = {
            col: {
                "count": cnt,
                "pct": round((cnt / m_rows * 100.0) if m_rows > 0 else 0.0, 6),
            }
            for col, cnt in col_map.items()
            if cnt > 0
        }
        missing_by_month_summary[m_str] = {
            "row_count": m_rows,
            "features_with_missing": nonzero_cols,
        }

    numeric_stats = {
        col: compute_numeric_stats(numeric_values[col], missing_counts[col])
        for col in numeric_cols
        if col in col_index
    }

    categorical_stats: dict[str, Any] = {}
    for col, counts in categorical_counts.items():
        cat_total = sum(counts.values()) + missing_counts[col]
        categorical_stats[col] = {
            "missing_count": missing_counts[col],
            "categories": {
                k: {
                    "count": v,
                    "pct": round((v / cat_total * 100.0) if cat_total > 0 else 0.0, 6),
                }
                for k, v in sorted(counts.items())
            },
        }

    # Aggregate validation failures for this primary dataset
    if missing_patient_id_count > 0:
        failures.append(f"{csv_path.name}: {missing_patient_id_count} missing patient_id values.")
    if missing_landmark_id_count > 0:
        failures.append(f"{csv_path.name}: {missing_landmark_id_count} missing landmark_id values.")
    if duplicate_landmark_count > 0:
        failures.append(f"{csv_path.name}: {duplicate_landmark_count} duplicate landmark_id values.")
    if duplicate_patient_month_count > 0:
        failures.append(
            f"{csv_path.name}: {duplicate_patient_month_count} duplicate (patient_id, prediction_month) pairs."
        )
    if missing_month_count > 0 or invalid_month_values:
        failures.append(
            f"{csv_path.name}: invalid/missing prediction_month values: missing={missing_month_count}, invalid={dict(invalid_month_values)}"
        )
    if missing_split_count > 0 or unexpected_split_values:
        failures.append(
            f"{csv_path.name}: invalid/missing split values: missing={missing_split_count}, unexpected={dict(unexpected_split_values)}"
        )
    if missing_target_count > 0 or invalid_target_values:
        failures.append(
            f"{csv_path.name}: invalid/missing primary target values: missing={missing_target_count}, invalid={dict(invalid_target_values)}"
        )

    total_parse_fails = sum(numeric_parse_failures.values())
    total_int_fails = sum(integer_parse_failures.values())
    total_inf_vals = sum(infinite_numeric_values.values())
    total_nan_vals = sum(nan_numeric_values.values())
    if total_parse_fails > 0:
        nonzero = {k: v for k, v in numeric_parse_failures.items() if v > 0}
        failures.append(f"{csv_path.name}: numerical parsing failures: {nonzero}")
    if total_int_fails > 0:
        nonzero = {k: v for k, v in integer_parse_failures.items() if v > 0}
        failures.append(f"{csv_path.name}: integer dtype violations in int64 column(s): {nonzero}")
    if total_inf_vals > 0:
        nonzero = {k: v for k, v in infinite_numeric_values.items() if v > 0}
        failures.append(f"{csv_path.name}: infinite numerical values: {nonzero}")
    if total_nan_vals > 0:
        nonzero = {k: v for k, v in nan_numeric_values.items() if v > 0}
        failures.append(f"{csv_path.name}: literal NaN numerical values: {nonzero}")

    for col, bad in unexpected_categorical_values.items():
        if bad:
            failures.append(f"{csv_path.name}: unexpected categorical values in {col}: {dict(bad)}")
    for col, bad in unexpected_binary_values.items():
        if bad:
            failures.append(f"{csv_path.name}: unexpected binary values in {col}: {dict(bad)}")

    if (
        len(patient_ids) > 0
        and patients_with_exact_expected_months != len(patient_ids)
    ):
        failures.append(
            f"{csv_path.name}: {len(patient_ids) - patients_with_exact_expected_months} patients do not have exact landmarks {expected_months_sorted}."
        )

    for m_int in EXPECTED_PREDICTION_MONTHS:
        if rows_by_month[str(m_int)] == 0:
            failures.append(
                f"{csv_path.name}: prediction_month={m_int} has 0 records."
            )

    summary = {
        "file": csv_path.name,
        "total_rows": parse_diag["total_data_rows"],
        "valid_parsed_rows": total_rows,
        "total_columns": len(header),
        "column_names": header,
        "missing_required_columns": missing_required_columns,
        "unexpected_columns": unexpected_columns,
        "csv_parsing_diagnostics": parse_diag,
        "unique_patient_count": len(patient_ids),
        "unique_landmark_count": len(landmark_ids),
        "duplicate_landmark_count": duplicate_landmark_count,
        "completely_duplicated_row_count": completely_duplicated_row_count,
        "missing_patient_id_count": missing_patient_id_count,
        "missing_landmark_id_count": missing_landmark_id_count,
        "duplicate_patient_month_count": duplicate_patient_month_count,
        "landmarks_per_patient_distribution": {
            str(k): v for k, v in sorted(landmarks_per_patient_dist.items())
        },
        "patients_with_exact_expected_months": patients_with_exact_expected_months,
        "target_distribution": {
            "positive_count": pos_count,
            "negative_count": neg_count,
            "positive_pct": round(pos_pct, 6),
            "negative_pct": round(neg_pct, 6),
            "missing_count": missing_target_count,
            "invalid_values": dict(invalid_target_values),
        },
        "prediction_month_distribution": dict(sorted(month_counts.items())),
        "missing_prediction_month_count": missing_month_count,
        "invalid_prediction_month_values": dict(invalid_month_values),
        "split_distribution": dict(sorted(split_counts.items())),
        "missing_split_count": missing_split_count,
        "unexpected_split_values": dict(unexpected_split_values),
        "missing_values": missing_summary,
        "missing_values_by_prediction_month": missing_by_month_summary,
        "numerical_parsing_failures": {
            k: v for k, v in numeric_parse_failures.items() if v > 0
        },
        "integer_parsing_failures": {
            k: v for k, v in integer_parse_failures.items() if v > 0
        },
        "infinite_numerical_values": {
            k: v for k, v in infinite_numeric_values.items() if v > 0
        },
        "nan_numerical_values": {
            k: v for k, v in nan_numeric_values.items() if v > 0
        },
        "unexpected_categorical_values": {
            k: dict(v) for k, v in unexpected_categorical_values.items() if v
        },
        "unexpected_binary_values": {
            k: dict(v) for k, v in unexpected_binary_values.items() if v
        },
        "numeric_statistics": numeric_stats,
        "categorical_statistics": categorical_stats,
    }

    internal_sets = {
        "patient_ids": patient_ids,
        "landmark_ids": landmark_ids,
        "landmark_records": landmark_records,
        "target_equal_predictors": sorted(target_equal_predictors),
    }
    return summary, internal_sets, failures


def inspect_optional_targets(
    csv_path: Path,
    expected_split: str,
    manifest: dict[str, Any],
    primary_internal: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Inspect an optional targets CSV and verify alignment with its primary dataset."""
    failures: list[str] = []
    header, valid_rows, parse_diag = read_strict_csv(csv_path)

    metadata_cols: list[str] = manifest["metadata_columns"]
    optional_targets: list[str] = manifest["optional_targets"]
    expected_cols = metadata_cols + optional_targets
    expected_set = set(expected_cols)
    header_set = set(header)

    missing_cols = sorted(expected_set - header_set)
    unexpected_cols = sorted(header_set - expected_set)

    if parse_diag["total_data_rows"] == 0:
        failures.append(f"{csv_path.name}: optional targets dataset is empty (0 data rows).")
    if parse_diag["duplicate_headers"]:
        failures.append(
            f"{csv_path.name}: duplicate CSV headers: {parse_diag['duplicate_headers']}"
        )
    if parse_diag["blank_header_count"] > 0:
        failures.append(
            f"{csv_path.name}: {parse_diag['blank_header_count']} blank CSV header column(s)."
        )
    if parse_diag["malformed_row_count"] > 0:
        failures.append(
            f"{csv_path.name}: {parse_diag['malformed_row_count']} malformed CSV rows."
        )
    if missing_cols:
        failures.append(f"{csv_path.name}: missing required columns: {missing_cols}")
    if unexpected_cols:
        failures.append(f"{csv_path.name}: unexpected columns: {unexpected_cols}")

    col_index: dict[str, int] = {}
    for idx, col_name in enumerate(header):
        if col_name not in col_index:
            col_index[col_name] = idx

    binary_target_cols = [
        col for col in optional_targets if col.startswith("simulated_decline_")
    ]
    continuous_target_col = "future_egfr_change_12m"

    opt_landmark_ids: set[str] = set()
    duplicate_landmark_count = 0
    missing_id_rows = 0
    missing_counts: dict[str, int] = {col: 0 for col in header}

    patient_id_mismatches = 0
    prediction_month_mismatches = 0
    split_mismatches = 0
    primary_target_mismatches = 0
    unexpected_split_count = 0

    binary_counts: dict[str, Counter[str]] = {col: Counter() for col in binary_target_cols}
    invalid_binary_values: dict[str, Counter[str]] = {col: Counter() for col in binary_target_cols}
    continuous_vals: list[float] = []
    continuous_parse_failures = 0
    continuous_non_finite = 0
    nested_threshold_violations = 0

    for row in valid_rows:
        for col_name, idx in col_index.items():
            if _is_missing(row[idx]):
                missing_counts[col_name] += 1

        lid = row[col_index["landmark_id"]].strip() if "landmark_id" in col_index else ""
        pid = row[col_index["patient_id"]].strip() if "patient_id" in col_index else ""
        month_raw = (
            row[col_index["prediction_month"]].strip()
            if "prediction_month" in col_index
            else ""
        )
        split_val = row[col_index["split"]].strip() if "split" in col_index else ""

        if lid == "" or pid == "":
            missing_id_rows += 1
        if lid != "":
            if lid in opt_landmark_ids:
                duplicate_landmark_count += 1
            else:
                opt_landmark_ids.add(lid)

        if split_val != expected_split:
            unexpected_split_count += 1

        primary_rec = primary_internal["landmark_records"].get(lid)
        if primary_rec is not None:
            if pid != primary_rec["patient_id"]:
                patient_id_mismatches += 1
            if month_raw != primary_rec["prediction_month"]:
                prediction_month_mismatches += 1
            if split_val != primary_rec["split"]:
                split_mismatches += 1
            if "simulated_decline_5pct_12m" in col_index:
                opt_primary = row[col_index["simulated_decline_5pct_12m"]].strip()
                if opt_primary != primary_rec["primary_target"]:
                    primary_target_mismatches += 1

        parsed_bins: dict[str, int] = {}
        for col in binary_target_cols:
            if col not in col_index:
                continue
            val = row[col_index[col]].strip()
            if val == "":
                continue
            if val not in EXPECTED_BINARY_VALUES:
                invalid_binary_values[col][val] += 1
            else:
                binary_counts[col][val] += 1
                parsed_bins[col] = int(val)

        if all(
            k in parsed_bins
            for k in (
                "simulated_decline_5pct_12m",
                "simulated_decline_10pct_12m",
                "simulated_decline_15pct_12m",
                "simulated_decline_20pct_12m",
            )
        ):
            v5 = parsed_bins["simulated_decline_5pct_12m"]
            v10 = parsed_bins["simulated_decline_10pct_12m"]
            v15 = parsed_bins["simulated_decline_15pct_12m"]
            v20 = parsed_bins["simulated_decline_20pct_12m"]
            if not (v20 <= v15 <= v10 <= v5):
                nested_threshold_violations += 1

        if continuous_target_col in col_index:
            raw_cont = row[col_index[continuous_target_col]].strip()
            if raw_cont != "":
                try:
                    c_val = float(raw_cont)
                    if not math.isfinite(c_val):
                        continuous_non_finite += 1
                    else:
                        continuous_vals.append(c_val)
                except ValueError:
                    continuous_parse_failures += 1

    primary_lids: set[str] = primary_internal["landmark_ids"]
    missing_in_optional_count = len(primary_lids - opt_landmark_ids)
    extra_in_optional_count = len(opt_landmark_ids - primary_lids)
    exact_landmark_alignment = (
        missing_in_optional_count == 0
        and extra_in_optional_count == 0
        and duplicate_landmark_count == 0
    )

    if not exact_landmark_alignment:
        failures.append(
            f"{csv_path.name}: landmark alignment mismatch "
            f"(missing_in_optional={missing_in_optional_count}, "
            f"extra_in_optional={extra_in_optional_count}, "
            f"duplicates={duplicate_landmark_count})."
        )
    if missing_id_rows > 0:
        failures.append(f"{csv_path.name}: {missing_id_rows} rows missing required IDs.")
    if any(cnt > 0 for cnt in missing_counts.values()):
        nonzero_missing = {k: v for k, v in missing_counts.items() if v > 0}
        failures.append(f"{csv_path.name}: unexpected missing values: {nonzero_missing}")
    if patient_id_mismatches > 0:
        failures.append(f"{csv_path.name}: {patient_id_mismatches} patient_id mismatches with primary dataset.")
    if prediction_month_mismatches > 0:
        failures.append(f"{csv_path.name}: {prediction_month_mismatches} prediction_month mismatches.")
    if split_mismatches > 0 or unexpected_split_count > 0:
        failures.append(
            f"{csv_path.name}: split inconsistency (mismatches={split_mismatches}, unexpected={unexpected_split_count})."
        )
    if primary_target_mismatches > 0:
        failures.append(
            f"{csv_path.name}: {primary_target_mismatches} primary target disagreements with primary dataset."
        )
    for col, bad in invalid_binary_values.items():
        if bad:
            failures.append(f"{csv_path.name}: invalid binary values in {col}: {dict(bad)}")
    if continuous_parse_failures > 0 or continuous_non_finite > 0:
        failures.append(
            f"{csv_path.name}: invalid {continuous_target_col} values "
            f"(parse_failures={continuous_parse_failures}, non_finite={continuous_non_finite})."
        )
    if nested_threshold_violations > 0:
        failures.append(
            f"{csv_path.name}: {nested_threshold_violations} nested decline threshold violations."
        )

    total_rows = len(valid_rows)
    binary_summary = {
        col: {
            "positive_count": counts.get("1", 0),
            "negative_count": counts.get("0", 0),
            "positive_pct": round(
                (counts.get("1", 0) / total_rows * 100.0) if total_rows > 0 else 0.0, 6
            ),
        }
        for col, counts in binary_counts.items()
    }

    summary = {
        "file": csv_path.name,
        "total_rows": parse_diag["total_data_rows"],
        "valid_parsed_rows": total_rows,
        "total_columns": len(header),
        "column_names": header,
        "missing_required_columns": missing_cols,
        "unexpected_columns": unexpected_cols,
        "unique_landmark_count": len(opt_landmark_ids),
        "duplicate_landmark_count": duplicate_landmark_count,
        "missing_id_rows": missing_id_rows,
        "missing_values": {k: v for k, v in missing_counts.items() if v > 0},
        "alignment_with_primary": {
            "exact_landmark_alignment": exact_landmark_alignment,
            "missing_in_optional_count": missing_in_optional_count,
            "extra_in_optional_count": extra_in_optional_count,
            "patient_id_mismatches": patient_id_mismatches,
            "prediction_month_mismatches": prediction_month_mismatches,
            "split_mismatches": split_mismatches,
            "primary_target_mismatches": primary_target_mismatches,
        },
        "nested_decline_threshold_violations": nested_threshold_violations,
        "binary_target_distributions": binary_summary,
        "continuous_target_stats": {
            continuous_target_col: compute_numeric_stats(
                continuous_vals, missing_counts.get(continuous_target_col, 0)
            ),
            "parse_failures": continuous_parse_failures,
            "non_finite_values": continuous_non_finite,
        },
    }
    return summary, failures


def verify_feature_dictionary_missing_counts(
    manifest: dict[str, Any],
    train_summary: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Verify feature_dictionary.csv train_missing_count matches observed train.csv counts."""
    failures: list[str] = []
    train_rows = train_summary["valid_parsed_rows"]
    train_missing = train_summary["missing_values"]
    feature_defs = manifest.get("feature_definitions", {})

    mismatches: list[dict[str, Any]] = []
    out_of_range: list[dict[str, Any]] = []

    for col in manifest.get("authorized_predictors", []):
        doc_count = feature_defs.get(col, {}).get("documented_train_missing_count")
        obs_count = train_missing.get(col, {}).get("count")

        if not _is_strict_int_value(doc_count):
            mismatches.append(
                {
                    "feature": col,
                    "documented_train_missing_count": doc_count,
                    "observed_train_missing_count": obs_count,
                    "reason": "missing_or_invalid_documented_count",
                }
            )
            failures.append(
                f"Feature dictionary missing/invalid train_missing_count for '{col}': "
                f"documented={doc_count!r}, observed={obs_count!r}."
            )
            continue

        if doc_count < 0 or doc_count > train_rows:
            out_of_range.append(
                {
                    "feature": col,
                    "documented_train_missing_count": doc_count,
                    "train_rows": train_rows,
                }
            )
            failures.append(
                f"Feature dictionary train_missing_count out of range [0, {train_rows}] "
                f"for '{col}': documented={doc_count}, observed={obs_count}."
            )

        if obs_count is None or doc_count != obs_count:
            mismatches.append(
                {
                    "feature": col,
                    "documented_train_missing_count": doc_count,
                    "observed_train_missing_count": obs_count,
                    "reason": "count_mismatch",
                }
            )
            failures.append(
                f"Feature dictionary train_missing_count mismatch for '{col}': "
                f"documented={doc_count}, observed={obs_count}."
            )

    result = {
        "passed": len(failures) == 0,
        "checked_predictor_count": len(manifest.get("authorized_predictors", [])),
        "mismatches": mismatches,
        "out_of_range": out_of_range,
    }
    return result, failures


def verify_dataset_summary_consistency(
    data_dir: Path,
    train_summary: dict[str, Any],
    val_summary: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Enforce exact consistency between reports/dataset_summary.json and CSV observations."""
    failures: list[str] = []
    inherited_dataset_summary = load_json_file(data_dir / "reports/dataset_summary.json")

    expected_observed: dict[str, int] = {
        "training_rows": train_summary["valid_parsed_rows"],
        "validation_rows": val_summary["valid_parsed_rows"],
        "training_patients": train_summary["unique_patient_count"],
        "validation_patients": val_summary["unique_patient_count"],
        "training_positive_count": train_summary["target_distribution"]["positive_count"],
        "validation_positive_count": val_summary["target_distribution"]["positive_count"],
    }

    verified_fields: dict[str, bool] = {}
    mismatches: dict[str, dict[str, Any]] = {}

    for key, obs_val in expected_observed.items():
        if key not in inherited_dataset_summary:
            verified_fields[f"{key}_match"] = False
            mismatches[key] = {"reported": None, "observed": obs_val, "reason": "missing_field"}
            failures.append(
                f"dataset_summary.json missing required field '{key}' (observed={obs_val})."
            )
            continue
        rep_val = inherited_dataset_summary[key]
        if not _is_strict_int_value(rep_val) or rep_val < 0:
            verified_fields[f"{key}_match"] = False
            mismatches[key] = {"reported": rep_val, "observed": obs_val, "reason": "invalid_integer"}
            failures.append(
                f"dataset_summary.json invalid integer for '{key}': reported={rep_val!r}, observed={obs_val}."
            )
            continue
        is_match = rep_val == obs_val
        verified_fields[f"{key}_match"] = is_match
        if not is_match:
            mismatches[key] = {"reported": rep_val, "observed": obs_val, "reason": "value_mismatch"}
            failures.append(
                f"dataset_summary.json mismatch for '{key}': reported={rep_val}, observed={obs_val}."
            )

    for rate_key, pos_key, rows_key in (
        ("training_positive_rate", "training_positive_count", "training_rows"),
        ("validation_positive_rate", "validation_positive_count", "validation_rows"),
    ):
        if rate_key in inherited_dataset_summary:
            rep_rate = inherited_dataset_summary[rate_key]
            rows = expected_observed[rows_key]
            obs_rate = (expected_observed[pos_key] / rows) if rows > 0 else 0.0
            if (
                isinstance(rep_rate, bool)
                or not isinstance(rep_rate, (int, float))
                or not math.isfinite(float(rep_rate))
                or abs(float(rep_rate) - obs_rate) > 1e-6
            ):
                verified_fields[f"{rate_key}_match"] = False
                mismatches[rate_key] = {
                    "reported": rep_rate,
                    "observed": round(obs_rate, 12),
                    "reason": "rate_mismatch_or_invalid",
                }
                failures.append(
                    f"dataset_summary.json inconsistent '{rate_key}': reported={rep_rate!r}, observed={obs_rate:.12f}."
                )
            else:
                verified_fields[f"{rate_key}_match"] = True

    comparison = {
        "source_file": "reports/dataset_summary.json",
        "reported_values": inherited_dataset_summary,
        "observed_values": expected_observed,
        "verified_against_csvs": verified_fields,
        "mismatches": mismatches,
        "passed": len(failures) == 0,
    }
    return comparison, failures


def verify_v2_reference_counts(inspection_payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Verify the actual V2 handover dataset against known Phase 1 V2 reference counts."""
    failures: list[str] = []
    train = inspection_payload.get("primary_datasets", {}).get("train", {})
    val = inspection_payload.get("primary_datasets", {}).get("validation", {})

    observed = {
        "training_rows": train.get("valid_parsed_rows"),
        "validation_rows": val.get("valid_parsed_rows"),
        "training_patients": train.get("unique_patient_count"),
        "validation_patients": val.get("unique_patient_count"),
        "training_positive_count": train.get("target_distribution", {}).get("positive_count"),
        "training_negative_count": train.get("target_distribution", {}).get("negative_count"),
        "validation_positive_count": val.get("target_distribution", {}).get("positive_count"),
        "validation_negative_count": val.get("target_distribution", {}).get("negative_count"),
        "train_total_columns": train.get("total_columns"),
        "validation_total_columns": val.get("total_columns"),
    }
    expected = {
        "training_rows": V2_HANDOVER_REFERENCE_COUNTS["training_rows"],
        "validation_rows": V2_HANDOVER_REFERENCE_COUNTS["validation_rows"],
        "training_patients": V2_HANDOVER_REFERENCE_COUNTS["training_patients"],
        "validation_patients": V2_HANDOVER_REFERENCE_COUNTS["validation_patients"],
        "training_positive_count": V2_HANDOVER_REFERENCE_COUNTS["training_positive_count"],
        "training_negative_count": V2_HANDOVER_REFERENCE_COUNTS["training_negative_count"],
        "validation_positive_count": V2_HANDOVER_REFERENCE_COUNTS["validation_positive_count"],
        "validation_negative_count": V2_HANDOVER_REFERENCE_COUNTS["validation_negative_count"],
        "train_total_columns": V2_HANDOVER_REFERENCE_COUNTS["total_columns"],
        "validation_total_columns": V2_HANDOVER_REFERENCE_COUNTS["total_columns"],
    }

    mismatches: dict[str, dict[str, Any]] = {}
    for key, exp_val in expected.items():
        if observed.get(key) != exp_val:
            mismatches[key] = {"expected": exp_val, "observed": observed.get(key)}
            failures.append(
                f"V2 reference mismatch for '{key}': expected={exp_val}, observed={observed.get(key)}."
            )

    return {
        "passed": len(failures) == 0,
        "expected": expected,
        "observed": observed,
        "mismatches": mismatches,
    }, failures


def _evaluate_month_availability(
    split_name: str,
    summary: dict[str, Any],
    predictor_cols: list[str],
) -> tuple[dict[str, Any], list[str]]:
    """Enforce complete landmark-specific missingness rules across months 0, 6, and 12."""
    failures: list[str] = []
    by_month = summary["missing_values_by_prediction_month"]
    predictor_set = set(predictor_cols)
    expected_m0_missing = V2_HISTORY_12M_COLUMNS | V2_HISTORY_6M_COLUMNS
    expected_m6_missing = V2_HISTORY_12M_COLUMNS

    m0_rows = by_month["0"]["row_count"]
    m6_rows = by_month["6"]["row_count"]
    m12_rows = by_month["12"]["row_count"]

    m0_missing = by_month["0"]["features_with_missing"]
    m6_missing = by_month["6"]["features_with_missing"]
    m12_missing = by_month["12"]["features_with_missing"]

    if m0_rows <= 0:
        failures.append(f"{split_name}: prediction_month=0 has 0 rows.")
    if m6_rows <= 0:
        failures.append(f"{split_name}: prediction_month=6 has 0 rows.")
    if m12_rows <= 0:
        failures.append(f"{split_name}: prediction_month=12 has 0 rows.")

    # Month 0: exactly the 5 historical features must be 100% missing; all 32 others 0% missing
    m0_unexpected_missing = sorted(set(m0_missing.keys()) - expected_m0_missing)
    m0_unexpected_present = sorted(
        col for col in expected_m0_missing
        if m0_missing.get(col, {}).get("count", 0) != m0_rows
    )
    if m0_unexpected_missing:
        failures.append(
            f"{split_name} prediction_month=0: unexpected missing predictor(s): {m0_unexpected_missing}."
        )
    if m0_unexpected_present and m0_rows > 0:
        failures.append(
            f"{split_name} prediction_month=0: historical predictor(s) not 100% missing: {m0_unexpected_present}."
        )

    # Month 6: only egfr_change_12m must be 100% missing; all 36 others 0% missing
    m6_unexpected_missing = sorted(set(m6_missing.keys()) - expected_m6_missing)
    m6_unexpected_present = sorted(
        col for col in expected_m6_missing
        if m6_missing.get(col, {}).get("count", 0) != m6_rows
    )
    if m6_unexpected_missing:
        failures.append(
            f"{split_name} prediction_month=6: unexpected missing predictor(s): {m6_unexpected_missing}."
        )
    if m6_unexpected_present and m6_rows > 0:
        failures.append(
            f"{split_name} prediction_month=6: 12m historical predictor not 100% missing: {m6_unexpected_present}."
        )

    # Month 12: all 37 predictors must be 100% present (0 missing)
    m12_unexpected_missing = sorted(set(m12_missing.keys()) & predictor_set)
    if m12_unexpected_missing:
        failures.append(
            f"{split_name} prediction_month=12: unexpected missing predictor(s): {m12_unexpected_missing}."
        )

    m0_all_hist_missing = (
        m0_rows > 0
        and len(m0_unexpected_present) == 0
    )
    m0_only_expected_missing = (
        m0_rows > 0
        and set(m0_missing.keys()) == expected_m0_missing
        and len(m0_unexpected_present) == 0
    )
    m6_12m_missing = (
        m6_rows > 0
        and len(m6_unexpected_present) == 0
    )
    m6_only_expected_missing = (
        m6_rows > 0
        and set(m6_missing.keys()) == expected_m6_missing
        and len(m6_unexpected_present) == 0
    )
    m12_all_present = m12_rows > 0 and len(m12_missing) == 0

    details = {
        "month_0_rows": m0_rows,
        "month_6_rows": m6_rows,
        "month_12_rows": m12_rows,
        "month_0_history_features_100pct_missing": m0_all_hist_missing,
        "month_0_only_expected_5_missing": m0_only_expected_missing,
        "month_0_unexpected_missing": m0_unexpected_missing,
        "month_0_unexpected_present": m0_unexpected_present,
        "month_6_12m_change_100pct_missing": m6_12m_missing,
        "month_6_only_egfr_change_12m_missing": m6_only_expected_missing,
        "month_6_6m_history_0pct_missing": all(
            m6_missing.get(col, {}).get("count", 0) == 0
            for col in V2_HISTORY_6M_COLUMNS
        ),
        "month_6_unexpected_missing": m6_unexpected_missing,
        "month_6_unexpected_present": m6_unexpected_present,
        "month_12_no_missing_predictors": m12_all_present,
        "month_12_unexpected_missing": m12_unexpected_missing,
    }
    return details, failures


def run_leakage_audit(
    data_dir: Path,
    manifest: dict[str, Any],
    train_summary: dict[str, Any],
    val_summary: dict[str, Any],
    train_internal: dict[str, Any],
    val_internal: dict[str, Any],
    train_opt_summary: dict[str, Any],
    val_opt_summary: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Perform independent structural leakage checks and separate inherited claims."""
    failures: list[str] = []
    predictor_cols: list[str] = manifest["authorized_predictors"]
    predictor_set = set(predictor_cols)
    metadata_set = set(manifest["metadata_columns"])
    primary_target = manifest["primary_target"]["name"]
    optional_set = set(manifest["optional_targets"])
    future_set = set(manifest["excluded_future_outcome_columns"])

    patient_overlap_count = len(
        train_internal["patient_ids"] & val_internal["patient_ids"]
    )
    landmark_overlap_count = len(
        train_internal["landmark_ids"] & val_internal["landmark_ids"]
    )

    if patient_overlap_count > 0:
        failures.append(
            f"Cross-split patient overlap detected: {patient_overlap_count} shared patients."
        )
    if landmark_overlap_count > 0:
        failures.append(
            f"Cross-split landmark overlap detected: {landmark_overlap_count} shared landmarks."
        )

    train_avail, train_avail_failures = _evaluate_month_availability(
        "train", train_summary, predictor_cols
    )
    val_avail, val_avail_failures = _evaluate_month_availability(
        "validation", val_summary, predictor_cols
    )
    failures.extend(train_avail_failures)
    failures.extend(val_avail_failures)

    target_equiv_train = train_internal["target_equal_predictors"]
    target_equiv_val = val_internal["target_equal_predictors"]

    independent_checks: dict[str, dict[str, Any]] = {
        "zero_patient_overlap": {
            "passed": patient_overlap_count == 0,
            "observed": patient_overlap_count,
            "expected": 0,
        },
        "zero_landmark_overlap": {
            "passed": landmark_overlap_count == 0,
            "observed": landmark_overlap_count,
            "expected": 0,
        },
        "zero_duplicate_landmarks": {
            "passed": (
                train_summary["duplicate_landmark_count"] == 0
                and val_summary["duplicate_landmark_count"] == 0
            ),
            "observed": {
                "train": train_summary["duplicate_landmark_count"],
                "validation": val_summary["duplicate_landmark_count"],
            },
            "expected": 0,
        },
        "zero_duplicate_patient_month_pairs": {
            "passed": (
                train_summary["duplicate_patient_month_count"] == 0
                and val_summary["duplicate_patient_month_count"] == 0
            ),
            "observed": {
                "train": train_summary["duplicate_patient_month_count"],
                "validation": val_summary["duplicate_patient_month_count"],
            },
            "expected": 0,
        },
        "no_target_columns_in_predictors": {
            "passed": len((optional_set | {primary_target}) & predictor_set) == 0,
            "observed_overlap": sorted((optional_set | {primary_target}) & predictor_set),
        },
        "no_future_outcome_columns_in_predictors": {
            "passed": len(future_set & predictor_set) == 0,
            "observed_overlap": sorted(future_set & predictor_set),
        },
        "no_metadata_or_id_columns_in_predictors": {
            "passed": len(metadata_set & predictor_set) == 0,
            "observed_overlap": sorted(metadata_set & predictor_set),
        },
        "no_unauthorized_columns_in_primary_datasets": {
            "passed": (
                len(train_summary["unexpected_columns"]) == 0
                and len(val_summary["unexpected_columns"]) == 0
            ),
            "observed": {
                "train": train_summary["unexpected_columns"],
                "validation": val_summary["unexpected_columns"],
            },
        },
        "historical_missingness_consistent_with_prediction_month": {
            "passed": (len(train_avail_failures) == 0 and len(val_avail_failures) == 0),
            "train": train_avail,
            "validation": val_avail,
        },
        "no_target_equivalent_predictor_columns": {
            "passed": len(target_equiv_train) == 0 and len(target_equiv_val) == 0,
            "observed": {
                "train": target_equiv_train,
                "validation": target_equiv_val,
            },
        },
        "optional_targets_separate_and_aligned": {
            "passed": (
                train_opt_summary["alignment_with_primary"]["exact_landmark_alignment"]
                and val_opt_summary["alignment_with_primary"]["exact_landmark_alignment"]
            ),
        },
    }

    for check_name, result in independent_checks.items():
        if not result["passed"]:
            failures.append(f"Leakage audit check failed: {check_name}")

    inherited_leakage_report = load_json_file(data_dir / "reports/leakage_summary.json")
    dataset_summary_comparison, summary_failures = verify_dataset_summary_consistency(
        data_dir, train_summary, val_summary
    )
    failures.extend(summary_failures)

    audit = {
        "audit_scope": "Structural and schema-level leakage verification on authorized handover files only.",
        "independent_checks": independent_checks,
        "inherited_data_engineering_claims": {
            "source_file": "reports/leakage_summary.json",
            "reported_values": inherited_leakage_report,
            "independently_reproduced_in_phase1": {
                "dataset_checks": "Partially checked structurally (11 structural checks run in Phase 1; original 9-check implementation code is not in handover).",
                "replay_cases": False,
                "red_team_attacks": False,
            },
            "reason_not_independently_reproduced": (
                "Raw longitudinal patient visit timelines, truncation replay scripts, and "
                "red-team leakage test suites are not included in CKD_ML_Handover_V2."
            ),
        },
        "inherited_dataset_summary_comparison": dataset_summary_comparison,
        "residual_risks": [
            "Structural checks cannot verify temporal feature computation against raw visit timestamps.",
            "Availability month is simulated and assumed per LIMITATIONS.md and leakage_summary.json.",
            "Splits are patient-disjoint rather than strictly chronological.",
            "Future preprocessing (imputation, scaling, feature selection) must fit strictly on training data within patient-grouped CV folds.",
        ],
    }
    return audit, failures


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write deterministic formatted JSON with UTF-8 encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=4, sort_keys=False)
        handle.write("\n")


def render_inspection_summary_md(
    inventory: dict[str, Any],
    manifest: dict[str, Any],
    inspection: dict[str, Any],
    leakage: dict[str, Any],
    critical_failures: list[str],
) -> str:
    """Render a concise, patient-safe human-readable summary of inspection results."""
    train = inspection["primary_datasets"].get("train", {})
    val = inspection["primary_datasets"].get("validation", {})
    status = "FAIL" if critical_failures else "PASS"

    lines = [
        "# Phase 1 Automated Inspection Summary",
        "",
        f"- **Status**: {status}",
        f"- **Dataset Version**: {manifest.get('dataset_version')}",
        f"- **Feature Schema Version**: {manifest.get('feature_schema_version')}",
        f"- **Authorized Predictors**: {manifest.get('predictor_count')}",
        f"- **Handover Files Present/Valid**: {inventory.get('present_file_count')}/{inventory.get('expected_file_count')} present, {inventory.get('valid_file_count')}/{inventory.get('expected_file_count')} valid",
        "",
        "## Primary Datasets",
        "",
        "| Metric | Training | Validation |",
        "|---|---:|---:|",
        f"| Rows | {train.get('valid_parsed_rows')} | {val.get('valid_parsed_rows')} |",
        f"| Columns | {train.get('total_columns')} | {val.get('total_columns')} |",
        f"| Unique Patients | {train.get('unique_patient_count')} | {val.get('unique_patient_count')} |",
        f"| Unique Landmarks | {train.get('unique_landmark_count')} | {val.get('unique_landmark_count')} |",
        f"| Duplicate Landmarks | {train.get('duplicate_landmark_count')} | {val.get('duplicate_landmark_count')} |",
        f"| Positive Target Count | {train.get('target_distribution', {}).get('positive_count')} | {val.get('target_distribution', {}).get('positive_count')} |",
        f"| Positive Target (%) | {train.get('target_distribution', {}).get('positive_pct')}% | {val.get('target_distribution', {}).get('positive_pct')}% |",
        "",
        "## Leakage Audit (Independent Structural Checks)",
        "",
    ]

    for check_name, res in leakage.get("independent_checks", {}).items():
        lines.append(f"- `{check_name}`: {'PASS' if res.get('passed') else 'FAIL'}")

    if critical_failures:
        lines.extend(["", "## Critical Validation Failures", ""])
        for failure in critical_failures:
            lines.append(f"- {failure}")

    lines.append("")
    return "\n".join(lines)


def _is_unsafe_output_dir(data_dir: Path, output_dir: Path) -> bool:
    """Return True if output_dir is equal to or nested inside data_dir."""
    data_resolved = data_dir.resolve()
    out_resolved = output_dir.resolve()
    return out_resolved == data_resolved or out_resolved.is_relative_to(data_resolved)


def run_inspection(
    data_dir: Path,
    output_dir: Path,
    verify_v2_counts: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Execute the full Phase 1 inspection workflow and emit fail-closed reports."""
    if _is_unsafe_output_dir(data_dir, output_dir):
        msg = (
            f"Unsafe output directory '{output_dir.as_posix()}': output_dir must not "
            f"be located inside or equal to source data_dir '{data_dir.as_posix()}'."
        )
        return 1, {
            "exit_code": 1,
            "critical_failures": [msg],
            "output_dir": output_dir.as_posix(),
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    critical_failures: list[str] = []

    inventory_before, inv_failures = build_inventory(data_dir)
    critical_failures.extend(inv_failures)

    manifest: dict[str, Any] = {}
    inspection_payload: dict[str, Any] = {
        "statistical_methods": {
            "standard_deviation": "Sample standard deviation (ddof=1 via Python statistics.stdev; 0.0 if n < 2).",
            "quantiles": "Linear interpolation on sorted valid finite observations (Type 7 / NumPy linear method).",
        },
        "primary_datasets": {},
        "optional_targets": {},
        "cross_dataset_checks": {},
        "feature_dictionary_missing_count_check": {},
        "dataset_summary_consistency_check": {},
        "v2_reference_counts_comparison": {},
    }
    leakage_payload: dict[str, Any] = {}

    if not inv_failures:
        try:
            manifest, schema_failures = inspect_schemas(data_dir, inventory_before)
            critical_failures.extend(schema_failures)

            can_inspect_datasets = (
                bool(manifest.get("authorized_predictors"))
                and bool(manifest.get("metadata_columns"))
                and bool(manifest.get("primary_target", {}).get("name"))
                and bool(manifest.get("optional_targets"))
            )

            if can_inspect_datasets:
                train_summary, train_internal, train_failures = inspect_primary_dataset(
                    data_dir / "datasets/train.csv", EXPECTED_SPLITS["train"], manifest
                )
                val_summary, val_internal, val_failures = inspect_primary_dataset(
                    data_dir / "datasets/validation.csv", EXPECTED_SPLITS["validation"], manifest
                )
                critical_failures.extend(train_failures)
                critical_failures.extend(val_failures)

                dict_missing_check, dict_missing_failures = verify_feature_dictionary_missing_counts(
                    manifest, train_summary
                )
                critical_failures.extend(dict_missing_failures)

                identical_columns = train_summary["column_names"] == val_summary["column_names"]
                if not identical_columns:
                    critical_failures.append(
                        "Column names or column order differ between train.csv and validation.csv."
                    )

                train_opt_summary, train_opt_failures = inspect_optional_targets(
                    data_dir / "datasets/train_optional_targets.csv",
                    EXPECTED_SPLITS["train"],
                    manifest,
                    train_internal,
                )
                val_opt_summary, val_opt_failures = inspect_optional_targets(
                    data_dir / "datasets/validation_optional_targets.csv",
                    EXPECTED_SPLITS["validation"],
                    manifest,
                    val_internal,
                )
                critical_failures.extend(train_opt_failures)
                critical_failures.extend(val_opt_failures)

                leakage_payload, leakage_failures = run_leakage_audit(
                    data_dir,
                    manifest,
                    train_summary,
                    val_summary,
                    train_internal,
                    val_internal,
                    train_opt_summary,
                    val_opt_summary,
                )
                critical_failures.extend(leakage_failures)

                inspection_payload["primary_datasets"] = {
                    "train": train_summary,
                    "validation": val_summary,
                }
                inspection_payload["optional_targets"] = {
                    "train": train_opt_summary,
                    "validation": val_opt_summary,
                }
                inspection_payload["cross_dataset_checks"] = {
                    "identical_primary_column_order": identical_columns,
                    "patient_overlap_count": leakage_payload["independent_checks"]["zero_patient_overlap"]["observed"],
                    "landmark_overlap_count": leakage_payload["independent_checks"]["zero_landmark_overlap"]["observed"],
                }
                inspection_payload["feature_dictionary_missing_count_check"] = dict_missing_check
                inspection_payload["dataset_summary_consistency_check"] = (
                    leakage_payload["inherited_dataset_summary_comparison"]
                )

                v2_ref_comp, v2_ref_failures = verify_v2_reference_counts(inspection_payload)
                inspection_payload["v2_reference_counts_comparison"] = {
                    "enforced": verify_v2_counts,
                    **v2_ref_comp,
                }
                if verify_v2_counts:
                    critical_failures.extend(v2_ref_failures)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error, ValueError, KeyError) as exc:
            critical_failures.append(
                f"Malformed input encountered during inspection: {type(exc).__name__}: {exc}"
            )

    inventory_after, _ = build_inventory(data_dir)
    before_hashes = {
        f["relative_path"]: f["sha256"] for f in inventory_before["files"]
    }
    after_hashes = {
        f["relative_path"]: f["sha256"] for f in inventory_after["files"]
    }
    immutability_verified = before_hashes == after_hashes
    if not immutability_verified:
        critical_failures.append(
            "Source dataset fingerprints changed during inspection execution."
        )

    # Deduplicate failures while preserving order
    critical_failures = list(dict.fromkeys(critical_failures))
    overall_status = "FAIL" if critical_failures else "PASS"
    timestamp = datetime.now(timezone.utc).isoformat()

    inventory_report = {
        "generated_at_utc": timestamp,
        "overall_status": overall_status,
        "critical_validation_failures": critical_failures,
        "data_directory": data_dir.as_posix(),
        "source_immutability_verified_during_run": immutability_verified,
        **inventory_before,
    }
    inspection_payload["generated_at_utc"] = timestamp
    inspection_payload["critical_validation_failures"] = critical_failures
    inspection_payload["overall_status"] = overall_status

    # Always write all report files so stale PASS reports can never survive a failed run.
    if not manifest:
        manifest = {
            "generated_at_utc": timestamp,
            "overall_status": overall_status,
            "critical_validation_failures": critical_failures,
        }
    else:
        manifest["generated_at_utc"] = timestamp
        manifest["overall_status"] = overall_status
        manifest["critical_validation_failures"] = critical_failures

    if not leakage_payload:
        leakage_payload = {
            "generated_at_utc": timestamp,
            "overall_status": overall_status,
            "critical_validation_failures": critical_failures,
            "independent_checks": {},
        }
    else:
        leakage_payload["generated_at_utc"] = timestamp
        leakage_payload["critical_validation_failures"] = critical_failures
        leakage_payload["overall_status"] = overall_status

    write_json(output_dir / "feature_manifest.json", manifest)
    write_json(output_dir / "leakage_audit.json", leakage_payload)
    write_json(output_dir / "dataset_inventory.json", inventory_report)
    write_json(output_dir / "dataset_inspection.json", inspection_payload)

    summary_md = render_inspection_summary_md(
        inventory_report,
        manifest,
        inspection_payload,
        leakage_payload,
        critical_failures,
    )
    (output_dir / "inspection_summary.md").write_text(summary_md, encoding="utf-8")

    exit_code = 1 if critical_failures else 0
    return exit_code, {
        "exit_code": exit_code,
        "critical_failures": critical_failures,
        "output_dir": output_dir.as_posix(),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments for Phase 1 dataset inspection."""
    parser = argparse.ArgumentParser(
        description=(
            "Phase 1 CKD ML Handover V2 dataset inspection, schema verification, "
            "and structural leakage audit."
        )
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Path to the authorized handover data directory (default: data).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports/ml/phase1"),
        help="Directory where inspection reports will be written (default: reports/ml/phase1).",
    )
    parser.add_argument(
        "--verify-v2-counts",
        action="store_true",
        help="Enforce exact V2 handover reference counts (21000 train / 4500 validation).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    exit_code, result = run_inspection(
        args.data_dir,
        args.output_dir,
        verify_v2_counts=args.verify_v2_counts,
    )
    if exit_code == 0:
        print(
            f"Phase 1 inspection PASSED. Reports written to {result['output_dir']}."
        )
    else:
        print(
            f"Phase 1 inspection FAILED with {len(result['critical_failures'])} critical failure(s):",
            file=sys.stderr,
        )
        for item in result["critical_failures"]:
            print(f"  - {item}", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
