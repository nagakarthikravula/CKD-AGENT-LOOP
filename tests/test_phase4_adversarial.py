"""Phase 4 adversarial verification probes (all 20 scenarios from Section 35)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from ml.config import (
    EXPECTED_RAW_TRAIN_SHA256,
    PRIMARY_TARGET_COLUMN,
    ConfigurationError,
    resolve_development_dataset_path,
)
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    resolve_and_verify_source_snapshot,
)
from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data, load_synthetic_development_data
from ml.dataset_fingerprint import encode_canonical_float, encode_canonical_int, encode_canonical_str
from scripts.verify_development_dataset import run_dataset_verification
from tests.phase4_fixtures import (
    build_synthetic_rows,
    load_synthetic_from_rows,
    load_test_dev_config,
    rows_to_csv_bytes,
)


def test_adv_01_to_05_access_and_csv_header_attacks(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(2)

    # 1. Actual-data source snapshot path fails closed prior to os.open even with tampered train.csv
    train_p = tmp_path / "data" / "datasets" / "train.csv"
    train_p.parent.mkdir(parents=True)
    train_p.write_bytes(b"tampered_bytes\n")
    acc = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError) as e1:
        resolve_and_verify_source_snapshot(cfg, acc)
    assert e1.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 2. Forged expected checksum in AUTHORIZED_V2_DEVELOPMENT
    with pytest.raises(DataPipelineError) as e2:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256="b" * 64,
        )
    assert e2.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # 3. Redirect loader to prohibited path
    with pytest.raises(DataPipelineError) as e3:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/validation.csv",
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
        )
    assert e3.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # 4. Forged access context object (authorized=True / wrong type)
    with pytest.raises(TypeError):
        DevelopmentAccessContext(  # type: ignore[call-arg]
            mode=AccessMode.SYNTHETIC_FIXTURE,
            authority_provenance=AuthorityProvenance.SYNTHETIC_TEST_HARNESS,
            project_root=tmp_path,
            dataset_relative_path="synthetic/a1.csv",
            expected_raw_sha256="c" * 64,
            authorized=True,
        )
    with pytest.raises(DataPipelineError) as e4:
        load_development_data(cfg, access_context={"authorized": True})  # type: ignore[arg-type]
    assert e4.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # 5. Duplicate CSV headers before pandas mangling
    raw_lines = rows_to_csv_bytes(header, rows).decode("utf-8").splitlines()
    dup_bytes = "\n".join([raw_lines[0].replace("age_years,bmi_kg_m2", "age_years,age_years"), *raw_lines[1:]]).encode("utf-8")
    with pytest.raises(DataPipelineError) as e5:
        load_synthetic_development_data(dup_bytes, config=cfg)
    assert e5.value.code == DataErrorCode.DATA_DUPLICATE_COLUMNS


def test_adv_06_to_12_schema_leakage_missingness_target_attacks(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(2)

    # 6. Target-derived numerical predictor
    h6 = [*header, "future_egfr_change_12m"]
    r6 = [{**r, "future_egfr_change_12m": "-2.5"} for r in rows]
    with pytest.raises(DataPipelineError) as e6:
        load_synthetic_development_data(rows_to_csv_bytes(h6, r6), config=cfg)
    assert e6.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    # 7. Alternative target column
    h7 = [*header, "simulated_decline_15pct_12m"]
    r7 = [{**r, "simulated_decline_15pct_12m": "0"} for r in rows]
    with pytest.raises(DataPipelineError) as e7:
        load_synthetic_development_data(rows_to_csv_bytes(h7, r7), config=cfg)
    assert e7.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    # 8. Unknown category in sex
    r8 = [{**r} for r in rows]
    r8[0]["sex"] = "other"
    with pytest.raises(DataPipelineError) as e8:
        load_synthetic_development_data(rows_to_csv_bytes(header, r8), config=cfg)
    assert e8.value.code == DataErrorCode.DATA_TYPE_INVALID

    # 9. Preserve total missing counts while moving missing values to wrong landmarks
    r9 = [{**r} for r in rows]
    r9[0]["egfr_change_6m"] = r9[2]["egfr_change_6m"]
    r9[2]["egfr_change_6m"] = ""
    with pytest.raises(DataPipelineError) as e9:
        load_synthetic_development_data(rows_to_csv_bytes(header, r9), config=cfg)
    assert e9.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID

    # 10. Duplicate patient-month under distinct landmark_id
    r10 = [{**r} for r in rows]
    r10[1]["landmark_id"] = "LM-DISTINCT-NEW"
    r10[1]["prediction_month"] = r10[0]["prediction_month"]
    with pytest.raises(DataPipelineError) as e10:
        load_synthetic_development_data(rows_to_csv_bytes(header, r10), config=cfg)
    assert e10.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID

    # 11. Fractional target
    r11 = [{**r} for r in rows]
    r11[0][PRIMARY_TARGET_COLUMN] = "0.5"
    with pytest.raises(DataPipelineError) as e11:
        load_synthetic_development_data(rows_to_csv_bytes(header, r11), config=cfg)
    assert e11.value.code == DataErrorCode.DATA_TARGET_INVALID

    # 12. Infinity in eligible predictor
    r12 = [{**r} for r in rows]
    r12[0]["glucose_mg_dl"] = "inf"
    with pytest.raises(DataPipelineError) as e12:
        load_synthetic_development_data(rows_to_csv_bytes(header, r12), config=cfg)
    assert e12.value.code == DataErrorCode.DATA_NONFINITE_VALUE


def test_adv_13_to_20_context_fingerprint_escape_and_bypass_attacks(tmp_path: Path) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(2)
    _, ctx = load_synthetic_from_rows(tmp_path, header, rows)

    # 13. Change row alignment without changing array lengths
    reversed_y = ctx.y.iloc[::-1]
    with pytest.raises(DataPipelineError) as e13:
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
            access_mode=ctx.access_mode,
            validation_report=ctx.validation_report,
            _X=ctx.X,
            _y=reversed_y,
            _groups=ctx.groups,
            _metadata=ctx.metadata,
        )
    assert e13.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # 14. Mutate returned DataFrame after fingerprint calculation
    df_ret = ctx.X
    df_ret.iloc[0, 0] = -12345.0
    ctx.verify_integrity()
    assert ctx.X.iloc[0, 0] != -12345.0

    # 15. Ambiguous canonical encoding attempt
    assert encode_canonical_int(0) != encode_canonical_float(0.0, allow_missing=True)
    assert encode_canonical_str("0") != encode_canonical_int(0)
    assert encode_canonical_float(None, allow_missing=True) != encode_canonical_float(0.0, allow_missing=True)

    # 16. Change one feature value without changing row count
    r16 = [{**r} for r in rows]
    r16[0]["bmi_kg_m2"] = "44.44"
    assert load_synthetic_development_data(rows_to_csv_bytes(header, r16), config=cfg).canonical_dataset_fingerprint != ctx.canonical_dataset_fingerprint

    # 17. Change patient grouping value
    r17 = [{**r} for r in rows]
    for r in r17[:3]:
        r["patient_id"] = "PAT-ALT"
    assert load_synthetic_development_data(rows_to_csv_bytes(header, r17), config=cfg).canonical_dataset_fingerprint != ctx.canonical_dataset_fingerprint

    # 18. Symlink / NTFS junction escape attempt
    if os.name == "nt":
        outside = tmp_path / "outside_adv18"
        outside.mkdir()
        (outside / "train.csv").write_text("x\n", encoding="utf-8")
        proj = tmp_path / "proj_adv18"
        (proj / "data").mkdir(parents=True)
        junc = proj / "data" / "datasets"
        mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(outside)], capture_output=True, text=True, check=False)
        if mk.returncode == 0:
            with pytest.raises(ConfigurationError) as e18:
                resolve_development_dataset_path("data/datasets/train.csv", project_root=proj, must_exist=True)
            assert e18.value.code.value == "CONFIG_PATH_ESCAPE"

    # 19. Malformed / oversized CSV input
    oversized_bytes = b"a,b\n" + b"x" * 2048
    with pytest.raises(DataPipelineError) as e19:
        load_synthetic_development_data(oversized_bytes, config=cfg, max_source_bytes=256)
    assert e19.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE

    # 20. Attempt to bypass actual-release verification through synthetic mode for real V2 path
    with pytest.raises(DataPipelineError) as e20:
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=tmp_path,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            allow_synthetic_v2_schema_only=True,
        )
    assert e20.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    (tmp_path / "configs" / "ml").mkdir(parents=True)
    (tmp_path / "configs" / "ml" / "development.yaml").write_text(
        (Path(__file__).resolve().parent.parent / "configs" / "ml" / "development.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "data" / "datasets").mkdir(parents=True)
    (tmp_path / "data" / "datasets" / "validation.csv").write_text("canary\n", encoding="utf-8")
    rc_real, _ = run_dataset_verification(mode="real", project_root=tmp_path)
    assert rc_real == 1
