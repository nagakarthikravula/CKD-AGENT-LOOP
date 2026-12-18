"""Phase 4 tests for Categories D, E, F, G: target, grouping, dtypes, and missingness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ml.config import PRIMARY_TARGET_COLUMN
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_synthetic_development_data
from ml.data_validator import validate_source_schemas_against_config
from tests.phase4_fixtures import (
    build_synthetic_rows,
    load_test_dev_config,
    rows_to_csv_bytes,
)


def _load_mutated(
    tmp_path: Path,
    header: list[str],
    rows: list[dict[str, str]],
    *,
    name: str,
    require_3_landmarks: bool = True,
    enforce_landmark_missingness: bool = True,
):
    del name
    cfg = load_test_dev_config(tmp_path)
    raw = rows_to_csv_bytes(header, rows)
    return load_synthetic_development_data(
        raw,
        config=cfg,
        enforce_v2_landmark_missingness=enforce_landmark_missingness,
        require_3_landmarks_per_patient=require_3_landmarks,
    )


@pytest.mark.parametrize(
    "bad_target",
    ["", "-1", "2", "1.0", "0.5", "true", "yes", "nan", "inf"],
)
def test_target_validation_rejects_invalid_labels(tmp_path: Path, bad_target: str) -> None:
    header, rows = build_synthetic_rows(1)
    rows[0][PRIMARY_TARGET_COLUMN] = bad_target
    with pytest.raises(DataPipelineError) as exc:
        _load_mutated(tmp_path, header, rows, name=f"t_{abs(hash(bad_target))}")
    assert exc.value.code == DataErrorCode.DATA_TARGET_INVALID


def test_patient_grouping_metadata_and_split_validation(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(2)

    # Missing patient_id
    r1 = [{**r} for r in rows]
    r1[0]["patient_id"] = ""
    with pytest.raises(DataPipelineError) as e1:
        _load_mutated(tmp_path, header, r1, name="miss_pid")
    assert e1.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID

    # Missing landmark_id
    r2 = [{**r} for r in rows]
    r2[0]["landmark_id"] = "   "
    with pytest.raises(DataPipelineError) as e2:
        _load_mutated(tmp_path, header, r2, name="miss_lid")
    assert e2.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID

    # Duplicate landmark_id
    r3 = [{**r} for r in rows]
    r3[1]["landmark_id"] = r3[0]["landmark_id"]
    with pytest.raises(DataPipelineError) as e3:
        _load_mutated(tmp_path, header, r3, name="dup_lid")
    assert e3.value.code == DataErrorCode.DATA_DUPLICATE_LANDMARK

    # Duplicate (patient_id, prediction_month) under distinct landmark_id
    r4 = [{**r} for r in rows]
    r4[1]["prediction_month"] = r4[0]["prediction_month"]
    with pytest.raises(DataPipelineError) as e4:
        _load_mutated(tmp_path, header, r4, name="dup_pm")
    assert e4.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID

    # Unexpected prediction_month
    r5 = [{**r} for r in rows]
    r5[0]["prediction_month"] = "3"
    with pytest.raises(DataPipelineError) as e5:
        _load_mutated(tmp_path, header, r5, name="bad_pm")
    assert e5.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID

    # Missing expected landmark (only months 0 and 6)
    h6, r6 = build_synthetic_rows(1, months=(0, 6))
    with pytest.raises(DataPipelineError) as e6:
        _load_mutated(tmp_path, h6, r6, name="incomplete_lm", require_3_landmarks=True)
    assert e6.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID

    # Mixed split labels rejected
    r7 = [{**r} for r in rows]
    r7[0]["split"] = "validation"
    with pytest.raises(DataPipelineError) as e7:
        _load_mutated(tmp_path, header, r7, name="mixed_split")
    assert e7.value.code == DataErrorCode.DATA_PARTITION_INVALID

    # Opaque string IDs with leading zeros preserved without integer coercion
    r8 = [{**r} for r in rows]
    for r in r8[:3]:
        r["patient_id"] = "000123"
    ctx = _load_mutated(tmp_path, header, r8, name="opaque_id")
    assert "000123" in set(ctx.groups.tolist())


def test_numerical_and_categorical_validation(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(1)

    for bad_inf in ("inf", "-inf", "Infinity"):
        r = [{**x} for x in rows]
        r[0]["age_years"] = bad_inf
        with pytest.raises(DataPipelineError) as exc:
            _load_mutated(tmp_path, header, r, name=f"inf_{bad_inf}")
        assert exc.value.code == DataErrorCode.DATA_NONFINITE_VALUE

    # Invalid numeric text, fractional count, invalid binary indicator
    for col, bad_val in (
        ("age_years", "not_a_num"),
        ("visit_count", "2.0"),
        ("visit_count", "-1"),
        ("diabetes_history", "2"),
        ("diabetes_history", "1.0"),
        ("sex", "Female"),
        ("sex", "unknown"),
        ("sex", " female "),
    ):
        r = [{**x} for x in rows]
        r[0][col] = bad_val
        with pytest.raises(DataPipelineError) as exc:
            _load_mutated(tmp_path, header, r, name=f"dt_{col}_{abs(hash(bad_val))}")
        assert exc.value.code == DataErrorCode.DATA_TYPE_INVALID

    # Missing required sex
    r_m = [{**x} for x in rows]
    r_m[0]["sex"] = ""
    with pytest.raises(DataPipelineError) as exc_m:
        _load_mutated(tmp_path, header, r_m, name="miss_sex")
    assert exc_m.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID


def test_structural_missingness_per_landmark_enforced(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(2)

    # Unexpected missing in non-nullable predictor
    r1 = [{**x} for x in rows]
    r1[0]["latest_egfr"] = ""
    with pytest.raises(DataPipelineError) as e1:
        _load_mutated(tmp_path, header, r1, name="miss_nonnull")
    assert e1.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID

    # Unexpected value at month 0 where structural missingness is required
    r2 = [{**x} for x in rows]
    r2[0]["egfr_change_6m"] = "0.5"
    with pytest.raises(DataPipelineError) as e2:
        _load_mutated(tmp_path, header, r2, name="val_at_m0")
    assert e2.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID

    # Missing value at month 12 where value is required
    r3 = [{**x} for x in rows]
    r3[2]["egfr_change_12m"] = ""
    with pytest.raises(DataPipelineError) as e3:
        _load_mutated(tmp_path, header, r3, name="miss_at_m12")
    assert e3.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID

    # Preserve total missing counts while swapping missing values between month 0 and month 12!
    r4 = [{**x} for x in rows]
    r4[0]["egfr_change_6m"] = r4[2]["egfr_change_6m"]
    r4[2]["egfr_change_6m"] = ""
    with pytest.raises(DataPipelineError) as e4:
        _load_mutated(tmp_path, header, r4, name="swap_missing_months")
    assert e4.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID


def test_source_schema_validation_against_synthetic_schema_dir(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    repo_root = Path(__file__).resolve().parent.parent
    res = validate_source_schemas_against_config(cfg, project_root=repo_root)
    assert res["feature_schema_version"] == "2.0"
    assert res["primary_target"] == "simulated_decline_5pct_12m"

    # Mutated target schema horizon rejected
    schema_dir = tmp_path / "data" / "schema"
    schema_dir.mkdir(parents=True)
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        (schema_dir / fname).write_text(
            (repo_root / "data" / "schema" / fname).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    ts = json.loads((schema_dir / "target_schema.json").read_text(encoding="utf-8"))
    ts["prediction_horizon_months"] = 24
    (schema_dir / "target_schema.json").write_text(json.dumps(ts), encoding="utf-8")
    with pytest.raises(DataPipelineError) as exc:
        validate_source_schemas_against_config(cfg, project_root=tmp_path)
    assert exc.value.code == DataErrorCode.DATA_TARGET_INVALID
