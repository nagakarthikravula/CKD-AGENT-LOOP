"""Automated unit tests for Phase 1 dataset inspection, schema checks, and leakage audit.

Uses small synthetic fixtures in temporary directories and never modifies or
exposes real project datasets.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import inspect_data  # noqa: E402


PREDICTORS: list[str] = [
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
]

INT_PREDICTORS = {
    "diabetes_history",
    "hypertension_history",
    "kidney_marker_abnormal",
    "visit_count",
}

METADATA_COLS = ["landmark_id", "patient_id", "prediction_month", "split"]
PRIMARY_TARGET = "simulated_decline_5pct_12m"
OPTIONAL_TARGETS = [
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "future_egfr_change_12m",
]


def _build_fixture_row(
    patient_id: str,
    month: int,
    split: str,
    target: int,
    sex: str = "female",
) -> dict[str, str]:
    """Build a valid synthetic CSV row obeying month-specific missingness rules."""
    row: dict[str, str] = {
        "landmark_id": f"{patient_id}_m{month}",
        "patient_id": patient_id,
        "prediction_month": str(month),
        "split": split,
    }
    for col in PREDICTORS:
        if col == "sex":
            row[col] = sex
        elif col == "diabetes_history":
            row[col] = "1" if patient_id.endswith("1") else "0"
        elif col == "hypertension_history":
            row[col] = "0"
        elif col == "kidney_marker_abnormal":
            row[col] = "1" if month == 12 else "0"
        elif col == "visit_count":
            row[col] = str(1 if month == 0 else (2 if month == 6 else 3))
        elif col == "history_duration_months":
            row[col] = str(float(month))
        elif col == "months_since_last_visit":
            row[col] = "0.0"
        elif col == "egfr_change_12m":
            row[col] = "-2.5" if month == 12 else ""
        elif col in ("egfr_change_6m", "egfr_slope_per_year", "egfr_std", "uacr_slope_per_year"):
            row[col] = "1.25" if month in (6, 12) else ""
        else:
            row[col] = "50.0"
    row[PRIMARY_TARGET] = str(target)
    return row


def _build_optional_row(primary_row: dict[str, str]) -> dict[str, str]:
    """Build a valid matching optional target row for a primary row."""
    target = int(primary_row[PRIMARY_TARGET])
    return {
        "landmark_id": primary_row["landmark_id"],
        "patient_id": primary_row["patient_id"],
        "prediction_month": primary_row["prediction_month"],
        "split": primary_row["split"],
        "simulated_decline_5pct_12m": str(target),
        "simulated_decline_10pct_12m": "0",
        "simulated_decline_15pct_12m": "0",
        "simulated_decline_20pct_12m": "0",
        "future_egfr_change_12m": "-4.5" if target == 1 else "-0.5",
    }


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def create_valid_handover_fixture(root: Path) -> tuple[Path, Path]:
    """Create a minimal valid 11-file CKD_ML_Handover_V2 fixture."""
    data_dir = root / "data"
    out_dir = root / "out"
    (data_dir / "datasets").mkdir(parents=True, exist_ok=True)
    (data_dir / "reports").mkdir(parents=True, exist_ok=True)
    (data_dir / "schema").mkdir(parents=True, exist_ok=True)

    (data_dir / "README.md").write_text("# CKD ML Handover V2\n", encoding="utf-8")
    (data_dir / "LIMITATIONS.md").write_text("# Limitations\n- Synthetic.\n", encoding="utf-8")

    feature_schema = {
        "version": "2.0",
        "feature_count": len(PREDICTORS),
        "predictor_columns": PREDICTORS,
        "categorical_columns": ["sex"],
        "numeric_columns": [c for c in PREDICTORS if c != "sex"],
        "metadata_columns": METADATA_COLS,
        "excluded_from_model": METADATA_COLS + OPTIONAL_TARGETS,
        "missing_history_policy": "Fit imputation using training data only.",
    }
    (data_dir / "schema/feature_schema.json").write_text(
        json.dumps(feature_schema, indent=2), encoding="utf-8"
    )

    target_schema = {
        "primary_target": PRIMARY_TARGET,
        "task": "binary_classification",
        "prediction_horizon_months": 12,
        "positive_class": 1,
        "negative_class": 0,
        "definition": "Simulated eGFR decline of at least 5 percent at exactly 12 months.",
        "optional_targets": OPTIONAL_TARGETS,
        "clinical_validation": False,
    }
    (data_dir / "schema/target_schema.json").write_text(
        json.dumps(target_schema, indent=2), encoding="utf-8"
    )

    dict_rows = []
    for col in PREDICTORS:
        dtype = "str" if col == "sex" else ("int64" if col in INT_PREDICTORS else "float64")
        missing = 4 if col == "egfr_change_12m" else (
            2 if col in ("egfr_change_6m", "egfr_slope_per_year", "egfr_std", "uacr_slope_per_year") else 0
        )
        dict_rows.append(
            {
                "column": col,
                "role": "predictor",
                "dtype": dtype,
                "train_missing_count": str(missing),
            }
        )
    _write_csv(
        data_dir / "schema/feature_dictionary.csv",
        ["column", "role", "dtype", "train_missing_count"],
        dict_rows,
    )

    # 2 train patients x 3 months = 6 rows; 1 val patient x 3 months = 3 rows
    train_rows = [
        _build_fixture_row("P_TR_1", 0, "train", 0, sex="female"),
        _build_fixture_row("P_TR_1", 6, "train", 1, sex="female"),
        _build_fixture_row("P_TR_1", 12, "train", 0, sex="female"),
        _build_fixture_row("P_TR_2", 0, "train", 1, sex="male"),
        _build_fixture_row("P_TR_2", 6, "train", 0, sex="male"),
        _build_fixture_row("P_TR_2", 12, "train", 0, sex="male"),
    ]
    val_rows = [
        _build_fixture_row("P_VA_1", 0, "validation", 0, sex="female"),
        _build_fixture_row("P_VA_1", 6, "validation", 1, sex="female"),
        _build_fixture_row("P_VA_1", 12, "validation", 0, sex="female"),
    ]
    primary_cols = METADATA_COLS + PREDICTORS + [PRIMARY_TARGET]
    _write_csv(data_dir / "datasets/train.csv", primary_cols, train_rows)
    _write_csv(data_dir / "datasets/validation.csv", primary_cols, val_rows)

    opt_cols = METADATA_COLS + OPTIONAL_TARGETS
    _write_csv(
        data_dir / "datasets/train_optional_targets.csv",
        opt_cols,
        [_build_optional_row(r) for r in train_rows],
    )
    _write_csv(
        data_dir / "datasets/validation_optional_targets.csv",
        opt_cols,
        [_build_optional_row(r) for r in val_rows],
    )

    (data_dir / "reports/dataset_summary.json").write_text(
        json.dumps(
            {
                "training_rows": 6,
                "validation_rows": 3,
                "training_patients": 2,
                "validation_patients": 1,
                "training_positive_count": 2,
                "validation_positive_count": 1,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (data_dir / "reports/leakage_summary.json").write_text(
        json.dumps(
            {
                "dataset_checks": 9,
                "dataset_checks_passed": 9,
                "replay_cases": 300,
                "replay_cases_passed": 300,
                "red_team_attacks": 5,
                "red_team_attacks_detected": 5,
                "availability_assumed": True,
                "scope": "Synthetic timeline POC",
                "status": "PASS",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return data_dir, out_dir


class Phase1InspectionTests(unittest.TestCase):
    """Test suite covering all mandatory Phase 1 inspection & validation checks."""

    def _mutate_csv_rows(
        self, csv_path: Path, mutator
    ) -> None:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = list(csv.DictReader(handle))
            fieldnames = list(reader[0].keys())
        mutator(reader, fieldnames)
        _write_csv(csv_path, fieldnames, reader)

    def test_01_valid_dataset_inspection_and_report_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            stdout_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf):
                exit_code = inspect_data.main(
                    ["--data-dir", str(data_dir), "--output-dir", str(out_dir)]
                )
            self.assertEqual(exit_code, 0)
            self.assertIn("Phase 1 inspection PASSED", stdout_buf.getvalue())
            for name in (
                "dataset_inventory.json",
                "dataset_inspection.json",
                "feature_manifest.json",
                "leakage_audit.json",
                "inspection_summary.md",
            ):
                self.assertTrue((out_dir / name).is_file(), f"Missing {name}")

            inspection = json.loads(
                (out_dir / "dataset_inspection.json").read_text(encoding="utf-8")
            )
            self.assertEqual(inspection["overall_status"], "PASS")
            self.assertEqual(inspection["primary_datasets"]["train"]["total_rows"], 6)
            self.assertEqual(inspection["primary_datasets"]["validation"]["total_rows"], 3)

    def test_02_missing_required_file_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            (data_dir / "datasets/validation_optional_targets.csv").unlink()
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("validation_optional_targets.csv" in msg for msg in result["critical_failures"])
            )

    def test_03_missing_required_column_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def drop_col(rows, fieldnames):
                fieldnames.remove("age_years")
                for row in rows:
                    row.pop("age_years", None)

            self._mutate_csv_rows(data_dir / "datasets/train.csv", drop_col)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("missing required columns" in msg for msg in result["critical_failures"])
            )

    def test_04_unexpected_column_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def add_col(rows, fieldnames):
                fieldnames.append("extra_leak_col")
                for row in rows:
                    row["extra_leak_col"] = "99"

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", add_col)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("unexpected columns" in msg for msg in result["critical_failures"])
            )

    def test_05_duplicate_csv_header_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            train_csv = data_dir / "datasets/train.csv"
            lines = train_csv.read_text(encoding="utf-8").splitlines()
            lines[0] = lines[0] + ",age_years"
            for i in range(1, len(lines)):
                lines[i] = lines[i] + ",40.0"
            train_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("duplicate CSV headers" in msg for msg in result["critical_failures"])
            )

    def test_06_malformed_csv_row_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            train_csv = data_dir / "datasets/train.csv"
            with train_csv.open("a", encoding="utf-8", newline="") as handle:
                handle.write("bad_row_only_two_cols,123\n")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("malformed CSV rows" in msg for msg in result["critical_failures"])
            )

    def test_07_duplicate_landmark_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def dup_lid(rows, _fieldnames):
                rows[1]["landmark_id"] = rows[0]["landmark_id"]

            self._mutate_csv_rows(data_dir / "datasets/train.csv", dup_lid)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("duplicate landmark_id" in msg for msg in result["critical_failures"])
            )

    def test_08_missing_patient_identifier_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def blank_pid(rows, _fieldnames):
                rows[0]["patient_id"] = ""

            self._mutate_csv_rows(data_dir / "datasets/train.csv", blank_pid)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("missing patient_id" in msg for msg in result["critical_failures"])
            )

    def test_09_missing_landmark_identifier_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def blank_lid(rows, _fieldnames):
                rows[0]["landmark_id"] = "   "

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", blank_lid)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("missing landmark_id" in msg for msg in result["critical_failures"])
            )

    def test_10_patient_overlap_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def overlap_pid(rows, _fieldnames):
                for row in rows:
                    row["patient_id"] = "P_TR_1"

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", overlap_pid)
            self._mutate_csv_rows(
                data_dir / "datasets/validation_optional_targets.csv", overlap_pid
            )
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("patient overlap" in msg.lower() for msg in result["critical_failures"])
            )

    def test_11_landmark_overlap_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def overlap_lid(rows, _fieldnames):
                rows[0]["landmark_id"] = "P_TR_1_m0"

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", overlap_lid)
            self._mutate_csv_rows(
                data_dir / "datasets/validation_optional_targets.csv", overlap_lid
            )
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("landmark overlap" in msg.lower() for msg in result["critical_failures"])
            )

    def test_12_duplicate_patient_month_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def dup_pm(rows, _fieldnames):
                rows[1]["prediction_month"] = "0"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", dup_pm)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("duplicate (patient_id, prediction_month)" in msg for msg in result["critical_failures"])
            )

    def test_13_invalid_prediction_month_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_month(rows, _fieldnames):
                rows[0]["prediction_month"] = "9"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", bad_month)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("prediction_month" in msg for msg in result["critical_failures"])
            )

    def test_14_invalid_split_label_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_split(rows, _fieldnames):
                rows[0]["split"] = "test"

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", bad_split)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("split" in msg for msg in result["critical_failures"])
            )

    def test_15_invalid_binary_target_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_target(rows, _fieldnames):
                rows[0][PRIMARY_TARGET] = "2"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", bad_target)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("primary target" in msg for msg in result["critical_failures"])
            )

    def test_16_missing_target_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def missing_target(rows, _fieldnames):
                rows[0][PRIMARY_TARGET] = ""

            self._mutate_csv_rows(data_dir / "datasets/train.csv", missing_target)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("primary target" in msg for msg in result["critical_failures"])
            )

    def test_17_unauthorized_predictor_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            schema_path = data_dir / "schema/feature_schema.json"
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema["predictor_columns"].append("patient_id")
            schema["numeric_columns"].append("patient_id")
            schema["feature_count"] = len(schema["predictor_columns"])
            schema_path.write_text(json.dumps(schema), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("metadata_disjoint_from_predictors" in msg for msg in result["critical_failures"])
            )

    def test_18_future_outcome_feature_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            schema_path = data_dir / "schema/feature_schema.json"
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema["predictor_columns"].append("future_egfr_change_12m")
            schema["numeric_columns"].append("future_egfr_change_12m")
            schema["feature_count"] = len(schema["predictor_columns"])
            schema_path.write_text(json.dumps(schema), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any(
                    "optional_targets_excluded_from_predictors" in msg
                    or "no_future_named_predictors" in msg
                    for msg in result["critical_failures"]
                )
            )

    def test_19_missing_value_calculation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            exit_code, _ = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 0)
            inspection = json.loads(
                (out_dir / "dataset_inspection.json").read_text(encoding="utf-8")
            )
            train_missing = inspection["primary_datasets"]["train"]["missing_values"]
            self.assertEqual(train_missing["egfr_change_12m"]["count"], 4)
            self.assertAlmostEqual(train_missing["egfr_change_12m"]["pct"], 66.666667, places=4)
            self.assertEqual(train_missing["egfr_change_6m"]["count"], 2)
            self.assertAlmostEqual(train_missing["egfr_change_6m"]["pct"], 33.333333, places=4)
            self.assertEqual(train_missing["age_years"]["count"], 0)

    def test_20_invalid_numerical_value_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_num(rows, _fieldnames):
                rows[0]["bun_mg_dl"] = "not_a_number"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", bad_num)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("numerical parsing failures" in msg for msg in result["critical_failures"])
            )

    def test_21_infinite_and_nan_numerical_value_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def inf_num(rows, _fieldnames):
                rows[0]["glucose_mg_dl"] = "inf"
                rows[1]["hba1c_pct"] = "nan"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", inf_num)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("infinite numerical values" in msg for msg in result["critical_failures"])
            )
            self.assertTrue(
                any("literal NaN numerical values" in msg for msg in result["critical_failures"])
            )

    def test_22_unexpected_categorical_value_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_cat(rows, _fieldnames):
                rows[0]["sex"] = "unknown"

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", bad_cat)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("unexpected categorical values" in msg for msg in result["critical_failures"])
            )

    def test_23_optional_target_alignment_mismatch_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def drop_opt_row(rows, _fieldnames):
                rows.pop()

            self._mutate_csv_rows(
                data_dir / "datasets/validation_optional_targets.csv", drop_opt_row
            )
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("landmark alignment mismatch" in msg for msg in result["critical_failures"])
            )

    def test_24_primary_target_disagreement_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def flip_opt_target(rows, _fieldnames):
                rows[0][PRIMARY_TARGET] = "1" if rows[0][PRIMARY_TARGET] == "0" else "0"

            self._mutate_csv_rows(
                data_dir / "datasets/train_optional_targets.csv", flip_opt_target
            )
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("primary target disagreements" in msg for msg in result["critical_failures"])
            )

    def test_25_sha256_fingerprint_reproducibility_and_immutability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            target_file = data_dir / "datasets/train.csv"
            hash_1 = inspect_data.compute_sha256(target_file)
            hash_2 = inspect_data.compute_sha256(target_file)
            self.assertEqual(hash_1, hash_2)
            self.assertEqual(len(hash_1), 64)

            exit_code, _ = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 0)
            inventory = json.loads(
                (out_dir / "dataset_inventory.json").read_text(encoding="utf-8")
            )
            self.assertTrue(inventory["source_immutability_verified_during_run"])
            hash_after = inspect_data.compute_sha256(target_file)
            self.assertEqual(hash_1, hash_after)

    def test_26_nested_decline_threshold_violation_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def bad_nested(rows, _fieldnames):
                rows[0][PRIMARY_TARGET] = "0"
                rows[0]["simulated_decline_15pct_12m"] = "1"

            # Keep primary aligned on 5pct, violate 15pct > 5pct
            self._mutate_csv_rows(
                data_dir / "datasets/train_optional_targets.csv", bad_nested
            )
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("nested decline threshold violations" in msg for msg in result["critical_failures"])
            )

    def test_27_deterministic_report_output_excluding_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir, out_1 = create_valid_handover_fixture(root)
            out_2 = root / "out_2"
            self.assertEqual(inspect_data.run_inspection(data_dir, out_1)[0], 0)
            self.assertEqual(inspect_data.run_inspection(data_dir, out_2)[0], 0)

            for fname in (
                "dataset_inventory.json",
                "dataset_inspection.json",
                "feature_manifest.json",
                "leakage_audit.json",
            ):
                p1 = json.loads((out_1 / fname).read_text(encoding="utf-8"))
                p2 = json.loads((out_2 / fname).read_text(encoding="utf-8"))
                p1.pop("generated_at_utc", None)
                p2.pop("generated_at_utc", None)
                self.assertEqual(p1, p2, f"Non-deterministic report content in {fname}")

    def test_28_numeric_stats_and_quantiles(self) -> None:
        stats = inspect_data.compute_numeric_stats([10.0, 20.0, 30.0, 40.0, 50.0], missing_count=2)
        self.assertEqual(stats["valid_count"], 5)
        self.assertEqual(stats["missing_count"], 2)
        self.assertEqual(stats["min"], 10.0)
        self.assertEqual(stats["max"], 50.0)
        self.assertEqual(stats["mean"], 30.0)
        self.assertEqual(stats["median"], 30.0)
        self.assertEqual(stats["q1"], 20.0)
        self.assertEqual(stats["q3"], 40.0)

    def test_29_cli_exit_code_nonzero_on_critical_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            (data_dir / "datasets/train.csv").unlink()
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                exit_code = inspect_data.main(
                    ["--data-dir", str(data_dir), "--output-dir", str(out_dir)]
                )
            self.assertEqual(exit_code, 1)
            self.assertIn("Phase 1 inspection FAILED", stderr_buf.getvalue())

    def test_30_incorrect_feature_schema_version_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            schema_path = data_dir / "schema/feature_schema.json"
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema["version"] = "1.0"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("Feature schema version mismatch" in msg for msg in result["critical_failures"])
            )

    def test_31_incorrect_prediction_horizon_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            target_path = data_dir / "schema/target_schema.json"
            target = json.loads(target_path.read_text(encoding="utf-8"))
            target["prediction_horizon_months"] = 6
            target_path.write_text(json.dumps(target), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("target_horizon_is_12_months" in msg for msg in result["critical_failures"])
            )

    def test_32_incorrect_feature_dictionary_missing_count_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def wrong_missing(rows, _fieldnames):
                for row in rows:
                    if row["column"] == "age_years":
                        row["train_missing_count"] = "3"

            self._mutate_csv_rows(data_dir / "schema/feature_dictionary.csv", wrong_missing)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("train_missing_count mismatch for 'age_years'" in msg for msg in result["critical_failures"])
            )

        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def negative_missing(rows, _fieldnames):
                for row in rows:
                    if row["column"] == "age_years":
                        row["train_missing_count"] = "-1"

            self._mutate_csv_rows(data_dir / "schema/feature_dictionary.csv", negative_missing)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("negative=" in msg for msg in result["critical_failures"])
            )

    def test_33_unexpected_handover_file_rejected_without_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            # Write non-UTF-8 binary payload to prove unexpected files are never read.
            unexpected = data_dir / "restricted_extra.bin"
            unexpected.write_bytes(b"\xff\xfe\x00\x81restricted")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("Unexpected file(s)" in msg and "restricted_extra.bin" in msg for msg in result["critical_failures"])
            )

    def test_34_incorrect_dataset_summary_count_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            summary_path = data_dir / "reports/dataset_summary.json"
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            summary["training_positive_count"] = 999
            summary_path.write_text(json.dumps(summary), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("dataset_summary.json mismatch for 'training_positive_count'" in msg for msg in result["critical_failures"])
            )

    def test_35_unexpected_missing_or_populated_predictor_by_month_rejected(self) -> None:
        # Case A: unexpected missing predictor at month 0
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def blank_m0_age(rows, _fieldnames):
                for row in rows:
                    if row["prediction_month"] == "0":
                        row["age_years"] = ""
                        break

            self._mutate_csv_rows(data_dir / "datasets/train.csv", blank_m0_age)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("prediction_month=0: unexpected missing predictor(s): ['age_years']" in msg for msg in result["critical_failures"])
            )

        # Case B: unexpectedly populated historical predictor at month 6
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def fill_m6_12m(rows, _fieldnames):
                for row in rows:
                    if row["prediction_month"] == "6":
                        row["egfr_change_12m"] = "-1.0"
                        break

            self._mutate_csv_rows(data_dir / "datasets/validation.csv", fill_m6_12m)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("validation prediction_month=6: 12m historical predictor not 100% missing" in msg for msg in result["critical_failures"])
            )

    def test_36_incorrect_dataset_version_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            (data_dir / "README.md").write_text("# CKD ML Handover V1\n", encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("Dataset version mismatch" in msg for msg in result["critical_failures"])
            )

    def test_37_invalid_target_schema_semantics_and_classes_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            target_path = data_dir / "schema/target_schema.json"
            target = json.loads(target_path.read_text(encoding="utf-8"))
            target["positive_class"] = 2
            target["clinical_validation"] = True
            target["definition"] = "Clinically confirmed progression."
            target_path.write_text(json.dumps(target), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("target_classes_are_1_and_0" in msg for msg in result["critical_failures"])
            )
            self.assertTrue(
                any("target_clinical_validation_is_false" in msg for msg in result["critical_failures"])
            )
            self.assertTrue(
                any("target_definition_valid_v2_semantics" in msg for msg in result["critical_failures"])
            )

    def test_38_duplicate_schema_list_entries_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            schema_path = data_dir / "schema/feature_schema.json"
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema["excluded_from_model"].append("patient_id")
            schema_path.write_text(json.dumps(schema), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("Duplicate entries in schema list(s)" in msg for msg in result["critical_failures"])
            )

    def test_39_predictor_in_excluded_from_model_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            schema_path = data_dir / "schema/feature_schema.json"
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schema["excluded_from_model"].append("age_years")
            schema_path.write_text(json.dumps(schema), encoding="utf-8")

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("no_predictor_in_excluded_from_model" in msg for msg in result["critical_failures"])
            )

    def test_40_integer_predictor_float_value_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))

            def float_visit_count(rows, _fieldnames):
                rows[0]["visit_count"] = "1.5"

            self._mutate_csv_rows(data_dir / "datasets/train.csv", float_visit_count)
            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("integer dtype violations" in msg and "visit_count" in msg for msg in result["critical_failures"])
            )

    def test_41_malformed_csv_quotation_syntax_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            train_csv = data_dir / "datasets/train.csv"
            with train_csv.open("a", encoding="utf-8", newline="") as handle:
                handle.write('"unclosed_quote_field,P_TR_3\n')

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("Error" in msg and "train.csv" in msg for msg in result["critical_failures"])
            )

    def test_42_empty_primary_dataset_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            primary_cols = METADATA_COLS + PREDICTORS + [PRIMARY_TARGET]
            _write_csv(data_dir / "datasets/train.csv", primary_cols, [])

            exit_code, result = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("empty (0 data rows)" in msg for msg in result["critical_failures"])
            )

    def test_43_unsafe_output_dir_inside_data_dir_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, _ = create_valid_handover_fixture(Path(tmp))
            unsafe_out = data_dir / "nested_reports"

            exit_code, result = inspect_data.run_inspection(data_dir, unsafe_out)
            self.assertEqual(exit_code, 1)
            self.assertFalse(unsafe_out.exists())
            self.assertTrue(
                any("Unsafe output directory" in msg for msg in result["critical_failures"])
            )

    def test_44_stale_pass_reports_overwritten_on_subsequent_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            self.assertEqual(inspect_data.run_inspection(data_dir, out_dir)[0], 0)

            # Subsequent run fails early at inventory stage
            (data_dir / "datasets/train.csv").unlink()
            exit_code, _ = inspect_data.run_inspection(data_dir, out_dir)
            self.assertEqual(exit_code, 1)

            for fname in (
                "dataset_inventory.json",
                "dataset_inspection.json",
                "feature_manifest.json",
                "leakage_audit.json",
            ):
                payload = json.loads((out_dir / fname).read_text(encoding="utf-8"))
                self.assertEqual(payload["overall_status"], "FAIL", f"Stale PASS in {fname}")
                self.assertTrue(payload["critical_validation_failures"])

    def test_45_v2_reference_counts_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir, out_dir = create_valid_handover_fixture(Path(tmp))
            exit_code, result = inspect_data.run_inspection(
                data_dir, out_dir, verify_v2_counts=True
            )
            self.assertEqual(exit_code, 1)
            self.assertTrue(
                any("V2 reference mismatch" in msg for msg in result["critical_failures"])
            )


if __name__ == "__main__":
    unittest.main()
