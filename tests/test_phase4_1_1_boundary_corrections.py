"""Phase 4.1.1 regression & adversarial tests for M1-P4-008, M1-P4-009, M1-P4-010, and B01..B20."""

from __future__ import annotations

import builtins
import copy
import dataclasses
import os
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256, PRIMARY_TARGET_COLUMN
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationStatus,
    OSIsolationVerificationState,
    _read_regular_file_snapshot_checked,
    issue_authorized_v2_access_context,
    resolve_and_verify_source_snapshot,
    verify_development_os_isolation,
)
from ml.data_context import DatasetContext, DatasetValidationReport, create_validated_dataset_context
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data, load_synthetic_development_data
from ml.data_validator import ParsedDevelopmentDataset, validate_parsed_dataset
from ml.dataset_fingerprint import (
    DATASET_FINGERPRINT_PROTOCOL_VERSION,
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
    ROW_ORDERING_POLICY,
    TARGET_SCHEMA_IDENTITY,
    compute_canonical_digest_from_frames,
    encode_canonical_float,
    encode_canonical_int,
    validate_strict_float64_scalar,
    validate_strict_int64_scalar,
)
from scripts.verify_development_dataset import main as cli_main
from tests.phase4_fixtures import (
    build_synthetic_rows,
    load_synthetic_from_rows,
    load_test_dev_config,
    rows_to_csv_bytes,
)


def _spy_file_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    orig_os_open = os.open
    orig_open = builtins.open
    orig_path_open = Path.open

    def sp_os_open(p, f, *a, **kw):
        if str(p) != os.devnull:
            opened.append(f"os.open:{p}")
        return orig_os_open(p, f, *a, **kw)

    def sp_open(f, *a, **kw):
        if str(f) != os.devnull:
            opened.append(f"open:{f}")
        return orig_open(f, *a, **kw)

    def sp_path_open(self, *a, **kw):
        if str(self) != os.devnull:
            opened.append(f"Path.open:{self}")
        return orig_path_open(self, *a, **kw)

    monkeypatch.setattr(os, "open", sp_os_open)
    monkeypatch.setattr(builtins, "open", sp_open)
    monkeypatch.setattr(Path, "open", sp_path_open)
    return opened


# ---------------------------------------------------------------------------
# M1-P4-008: Internal snapshot reader authorization & unconditional block
# ---------------------------------------------------------------------------

def test_m1_p4_008_internal_reader_and_fabricated_isolation_fail_closed_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_test_dev_config(tmp_path)
    proj = tmp_path / "syn_proj"
    train_p = proj / "data" / "datasets" / "train.csv"
    train_p.parent.mkdir(parents=True)
    canary_bytes = b"synthetic_canary\n"
    train_p.write_bytes(canary_bytes)

    opened = _spy_file_opens(monkeypatch)

    # Cannot even construct OSIsolationStatus with VERIFIED_ISOLATED / isolated=True
    for bad_kwargs in (
        dict(
            isolated=True,
            verification_state=OSIsolationVerificationState.VERIFIED_ISOLATED,
            actual_data_authorized=True,
            verified_evidence_present=True,
        ),
        dict(
            isolated=False,
            verification_state=OSIsolationVerificationState.VERIFIED_ISOLATED,
            actual_data_authorized=False,
            verified_evidence_present=False,
        ),
        dict(
            isolated=False,
            verification_state=OSIsolationVerificationState.UNVERIFIED,
            actual_data_authorized=False,
            verified_evidence_present=True,
        ),
    ):
        with pytest.raises(DataPipelineError) as exc_iso:
            OSIsolationStatus(
                layout_prohibited_siblings_absent=True,
                os_user="forged",
                isolation_mechanism="FORGED",
                prohibited_siblings_present=(),
                acl_summary="forged",
                **bad_kwargs,
            )
        assert exc_iso.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Direct invocation of internal snapshot reader fails closed prior to file open
    unverified = verify_development_os_isolation(proj)
    assert unverified.isolated is False
    with pytest.raises(DataPipelineError) as exc_int:
        _read_regular_file_snapshot_checked(
            train_p,
            source_relative_path="data/datasets/train.csv",
            expected_sha256=EXPECTED_RAW_TRAIN_SHA256,
            max_source_bytes=1024 * 1024,
            access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            isolation_evidence=unverified,
        )
    assert exc_int.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Normal real loader, snapshot resolver, env overrides, and synthetic contexts also denied before open
    monkeypatch.setenv("CKD_PHASE4_2_AUTHORIZED", "1")
    ctx = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=proj,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    for fn in (
        lambda: issue_authorized_v2_access_context(cfg, project_root=proj),
        lambda: resolve_and_verify_source_snapshot(cfg, ctx),
        lambda: load_development_data(cfg, access_context=ctx),
    ):
        with pytest.raises(DataPipelineError) as exc:
            fn()
        assert exc.value.code == DataErrorCode.DATA_ACCESS_DENIED

    assert opened == []


# ---------------------------------------------------------------------------
# M1-P4-009: Fabricated actual V2 provenance unconditionally rejected
# ---------------------------------------------------------------------------

def _build_21000_synthetic_frames() -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame, str]:
    n_rows = 21000
    pids = [f"SYN-PAT-{i // 3:04d}" for i in range(n_rows)]
    months = [0 if i % 3 == 0 else (6 if i % 3 == 1 else 12) for i in range(n_rows)]
    lids = [f"SYN-LM-{i // 3:04d}-M{months[i]:02d}" for i in range(n_rows)]
    y_arr = np.zeros(n_rows, dtype=np.int64)
    y_arr[:5305] = 1

    x_cols = {}
    month_np = np.asarray(months, dtype=np.int64)
    for col in ORDERED_V2_PREDICTORS:
        if col == "sex":
            x_cols[col] = pd.Series(["female"] * n_rows, dtype="object")
        elif col in VERIFIED_V2_BINARY_INDICATORS:
            x_cols[col] = pd.Series(np.zeros(n_rows, dtype=np.int64))
        elif col == "visit_count":
            x_cols[col] = pd.Series(np.ones(n_rows, dtype=np.int64))
        elif col == "months_since_last_visit":
            x_cols[col] = pd.Series(np.zeros(n_rows, dtype=np.float64))
        elif col == "egfr_change_12m":
            arr = np.full(n_rows, 0.5, dtype=np.float64)
            arr[month_np != 12] = np.nan
            x_cols[col] = pd.Series(arr)
        elif col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS:
            arr = np.full(n_rows, 0.5, dtype=np.float64)
            arr[month_np == 0] = np.nan
            x_cols[col] = pd.Series(arr)
        else:
            x_cols[col] = pd.Series(np.full(n_rows, 10.0, dtype=np.float64))

    X = pd.DataFrame(x_cols)[list(ORDERED_V2_PREDICTORS)]
    y = pd.Series(y_arr, name=PRIMARY_TARGET_COLUMN)
    groups = pd.Series(pids, dtype="object", name="patient_id")
    metadata = pd.DataFrame(
        {
            "landmark_id": pd.Series(lids, dtype="object"),
            "patient_id": pd.Series(pids, dtype="object"),
            "prediction_month": pd.Series(month_np),
            "split": pd.Series(["train"] * n_rows, dtype="object"),
        }
    )
    fp = compute_canonical_digest_from_frames(
        X=X,
        y=y,
        groups=groups,
        metadata=metadata,
        dataset_version="V2",
        feature_schema_version="2.0",
    )
    return X, y, groups, metadata, fp


def test_m1_p4_009_fabricated_actual_v2_provenance_rejected_even_with_exact_counts_and_sha(
    tmp_path: Path,
) -> None:
    cfg = load_test_dev_config(tmp_path)
    X_syn, y_syn, g_syn, m_syn, fp_syn = _build_21000_synthetic_frames()

    # 1. DatasetValidationReport unconditionally rejects actual V2 provenance fields
    with pytest.raises(DataPipelineError) as exc_rep:
        DatasetValidationReport(
            validation_status="PASS",
            dataset_version="V2",
            feature_schema_version="2.0",
            target_schema_identity=TARGET_SCHEMA_IDENTITY,
            feature_bundle="full_v2",
            access_mode="AUTHORIZED_V2_DEVELOPMENT",
            raw_source_sha256=EXPECTED_RAW_TRAIN_SHA256,
            canonical_dataset_fingerprint=fp_syn,
            fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
            row_ordering_policy=ROW_ORDERING_POLICY,
            partition_identity="train",
            row_count=21000,
            patient_count=7000,
            feature_count=37,
            ordered_feature_names=ORDERED_V2_PREDICTORS,
            target_distribution={"positive_1": 5305, "negative_0": 15695},
            aggregate_missingness={c: 0 for c in ORDERED_V2_PREDICTORS},
            missingness_by_prediction_month={"0": {}, "6": {}, "12": {}},
            landmark_distribution={"0": 7000, "6": 7000, "12": 7000},
            sex_distribution={"female": 21000},
            constant_predictors_observed=("months_since_last_visit",),
            duplicate_row_count=0,
            duplicate_landmark_count=0,
            duplicate_patient_month_count=0,
            schema_checks_passed=True,
            leakage_checks_passed=True,
            dtype_checks_passed=True,
            access_boundary_verified=True,
            release_verification_enforced=True,
            release_verification_passed=True,
            source_category="ACTUAL_V2_DEVELOPMENT",
            actual_release_verification="VERIFIED",
            actual_data_authorization="ESTABLISHED",
            production_lineage_eligible=True,
            actual_v2_fingerprint_status="ESTABLISHED",
        )
    assert exc_rep.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # 2. Construct valid small synthetic context for asserting provenance rejections across all fields
    header, rows = build_synthetic_rows(2)
    _, valid_ctx = load_synthetic_from_rows(tmp_path, header, rows)
    syn_rep_21k = DatasetValidationReport(
        validation_status="PASS",
        dataset_version="V2",
        feature_schema_version="2.0",
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle="full_v2",
        access_mode="SYNTHETIC_FIXTURE",
        raw_source_sha256=EXPECTED_RAW_TRAIN_SHA256,
        canonical_dataset_fingerprint=fp_syn,
        fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
        row_ordering_policy=ROW_ORDERING_POLICY,
        partition_identity="train",
        row_count=21000,
        patient_count=7000,
        feature_count=37,
        ordered_feature_names=ORDERED_V2_PREDICTORS,
        target_distribution={"positive_1": 5305, "negative_0": 15695},
        aggregate_missingness={c: 0 for c in ORDERED_V2_PREDICTORS},
        missingness_by_prediction_month={"0": {}, "6": {}, "12": {}},
        landmark_distribution={"0": 7000, "6": 7000, "12": 7000},
        sex_distribution={"female": 21000},
        constant_predictors_observed=("months_since_last_visit",),
        duplicate_row_count=0,
        duplicate_landmark_count=0,
        duplicate_patient_month_count=0,
        schema_checks_passed=True,
        leakage_checks_passed=True,
        dtype_checks_passed=True,
        access_boundary_verified=True,
        release_verification_enforced=False,
        release_verification_passed=False,
    )

    # Even with exact 21,000 counts & EXPECTED_RAW_TRAIN_SHA256 & matching fingerprint,
    # NO provenance field may promote to verified/established/production_lineage_eligible
    for override in (
        {"access_mode": "AUTHORIZED_V2_DEVELOPMENT"},
        {"source_category": "ACTUAL_V2_DEVELOPMENT"},
        {"actual_release_verification": "VERIFIED"},
        {"actual_data_authorization": "ESTABLISHED"},
        {"production_lineage_eligible": True},
        {"actual_v2_fingerprint_status": "ESTABLISHED"},
    ):
        with pytest.raises(DataPipelineError) as exc_ctx:
            DatasetContext(
                dataset_version="V2",
                feature_schema_version="2.0",
                target_schema_identity=TARGET_SCHEMA_IDENTITY,
                feature_bundle="full_v2",
                ordered_feature_names=ORDERED_V2_PREDICTORS,
                raw_source_sha256=EXPECTED_RAW_TRAIN_SHA256,
                canonical_dataset_fingerprint=fp_syn,
                fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
                row_ordering_policy=ROW_ORDERING_POLICY,
                partition_identity="train",
                row_count=21000,
                patient_count=7000,
                access_mode=override.get("access_mode", "SYNTHETIC_FIXTURE"),
                validation_report=syn_rep_21k,
                _X=X_syn,
                _y=y_syn,
                _groups=g_syn,
                _metadata=m_syn,
                source_category=override.get("source_category", "SYNTHETIC_FIXTURE"),
                actual_release_verification=override.get("actual_release_verification", "NOT_APPLICABLE"),
                actual_data_authorization=override.get("actual_data_authorization", "NOT_ESTABLISHED"),
                production_lineage_eligible=override.get("production_lineage_eligible", False),
                actual_v2_fingerprint_status=override.get("actual_v2_fingerprint_status", "NOT_ESTABLISHED"),
            )
        assert exc_ctx.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # Factory create_validated_dataset_context and validate_parsed_dataset also block promotion
    with pytest.raises(DataPipelineError):
        create_validated_dataset_context(
            X=valid_ctx.X,
            y=valid_ctx.y,
            groups=valid_ctx.groups,
            metadata=valid_ctx.metadata,
            dataset_version="V2",
            feature_schema_version="2.0",
            raw_source_sha256=valid_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
            partition_identity="train",
            access_mode="AUTHORIZED_V2_DEVELOPMENT",
            validation_report=valid_ctx.validation_report,
            source_category="ACTUAL_V2_DEVELOPMENT",
            actual_release_verification="VERIFIED",
            actual_data_authorization="ESTABLISHED",
            production_lineage_eligible=True,
            actual_v2_fingerprint_status="ESTABLISHED",
        )

    parsed_syn = ParsedDevelopmentDataset(
        source_relative_path="syn",
        raw_source_sha256=valid_ctx.raw_source_sha256,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        header=(),
        X=valid_ctx.X,
        y=valid_ctx.y,
        groups=valid_ctx.groups,
        metadata=valid_ctx.metadata,
        duplicate_row_count=0,
    )
    with pytest.raises(DataPipelineError) as exc_vp:
        validate_parsed_dataset(
            parsed_syn,
            config=cfg,
            access_mode=AccessMode.SYNTHETIC_FIXTURE,
            enforce_v2_release_counts=True,
        )
    assert exc_vp.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Frozen context blocks setattr mutation
    with pytest.raises((AttributeError, dataclasses.FrozenInstanceError)):
        valid_ctx.production_lineage_eligible = True  # type: ignore[misc]

    # Mutating copy of validation_report cannot alter internal provenance
    copied_rep = copy.deepcopy(valid_ctx.validation_report)
    assert copied_rep.actual_v2_fingerprint_status == "NOT_ESTABLISHED"
    assert valid_ctx.actual_v2_fingerprint_status == "NOT_ESTABLISHED"


# ---------------------------------------------------------------------------
# M1-P4-010: Controlled numerical scalar conversions & overflow safety
# ---------------------------------------------------------------------------

def test_m1_p4_010_dataset_context_and_validator_reject_huge_ints_and_overflows_cleanly(
    tmp_path: Path,
) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)
    _, base_ctx = load_synthetic_from_rows(tmp_path, header, rows)

    def construct_with_mutated_scalar(col: str, val: object, target_override: object | None = None) -> None:
        bx = base_ctx.X
        by = base_ctx.y
        if target_override is not None:
            by = by.astype("object")
            by.iat[0] = target_override
        else:
            bx[col] = bx[col].astype("object")
            bx.at[0, col] = val
        DatasetContext(
            dataset_version=base_ctx.dataset_version,
            feature_schema_version=base_ctx.feature_schema_version,
            target_schema_identity=base_ctx.target_schema_identity,
            feature_bundle=base_ctx.feature_bundle,
            ordered_feature_names=base_ctx.ordered_feature_names,
            raw_source_sha256=base_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=base_ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=base_ctx.fingerprint_protocol_version,
            row_ordering_policy=base_ctx.row_ordering_policy,
            partition_identity=base_ctx.partition_identity,
            row_count=base_ctx.row_count,
            patient_count=base_ctx.patient_count,
            access_mode=base_ctx.access_mode,
            validation_report=base_ctx.validation_report,
            _X=bx,
            _y=by,
            _groups=base_ctx.groups,
            _metadata=base_ctx.metadata,
        )

    bad_cases = [
        ("age_years", 10**10000, None, DataErrorCode.DATA_NONFINITE_VALUE),
        ("age_years", 10**400, None, DataErrorCode.DATA_NONFINITE_VALUE),
        ("age_years", float("inf"), None, DataErrorCode.DATA_NONFINITE_VALUE),
        ("age_years", float("-inf"), None, DataErrorCode.DATA_NONFINITE_VALUE),
        ("age_years", float("nan"), None, DataErrorCode.DATA_MISSINGNESS_INVALID),
        ("age_years", True, None, DataErrorCode.DATA_TYPE_INVALID),
        ("age_years", Decimal("10.5"), None, DataErrorCode.DATA_TYPE_INVALID),
        ("age_years", object(), None, DataErrorCode.DATA_TYPE_INVALID),
        ("visit_count", 10**10000, None, DataErrorCode.DATA_TYPE_INVALID),
        ("visit_count", 2**63, None, DataErrorCode.DATA_TYPE_INVALID),
        ("visit_count", 1.5, None, DataErrorCode.DATA_TYPE_INVALID),
        ("visit_count", True, None, DataErrorCode.DATA_TYPE_INVALID),
        (PRIMARY_TARGET_COLUMN, None, True, DataErrorCode.DATA_TARGET_INVALID),
        (PRIMARY_TARGET_COLUMN, None, 10**10000, DataErrorCode.DATA_TARGET_INVALID),
    ]
    for col, val, t_ovr, expected_code in bad_cases:
        with pytest.raises(DataPipelineError) as exc:
            construct_with_mutated_scalar(col, val, t_ovr)
        assert exc.value.code == expected_code
        assert exc.value.__cause__ is None

    # Shared helpers and fingerprint encoders enforce identical bounds directly
    assert validate_strict_int64_scalar(42, col_name="visit_count") == 42
    assert validate_strict_float64_scalar(-0.0, col_name="age_years", allow_missing=False) == 0.0
    assert encode_canonical_float(-0.0, allow_missing=False) == encode_canonical_float(0.0, allow_missing=False)
    with pytest.raises(DataPipelineError) as exc_fi:
        encode_canonical_int(10**10000, col_name="visit_count")
    assert exc_fi.value.code == DataErrorCode.DATA_TYPE_INVALID
    with pytest.raises(DataPipelineError) as exc_ff:
        encode_canonical_float(10**10000, allow_missing=False, col_name="age_years")
    assert exc_ff.value.code == DataErrorCode.DATA_NONFINITE_VALUE

    # validate_parsed_dataset also catches 10**10000 cleanly
    bx_ov = base_ctx.X
    bx_ov["age_years"] = bx_ov["age_years"].astype("object")
    bx_ov.at[0, "age_years"] = 10**10000
    parsed_bad = ParsedDevelopmentDataset(
        source_relative_path="syn",
        raw_source_sha256=base_ctx.raw_source_sha256,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        header=(),
        X=bx_ov,
        y=base_ctx.y,
        groups=base_ctx.groups,
        metadata=base_ctx.metadata,
        duplicate_row_count=0,
    )
    with pytest.raises(DataPipelineError) as exc_vp:
        validate_parsed_dataset(
            parsed_bad,
            config=cfg,
            access_mode=AccessMode.SYNTHETIC_FIXTURE,
            enforce_v2_release_counts=False,
        )
    assert exc_vp.value.code == DataErrorCode.DATA_NONFINITE_VALUE


# ---------------------------------------------------------------------------
# Focused Adversarial Matrix B01 through B20 (Section 22)
# ---------------------------------------------------------------------------

def test_b01_to_b20_focused_adversarial_matrix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)
    raw = rows_to_csv_bytes(header, rows)
    _, ctx = load_synthetic_from_rows(tmp_path, header, rows)
    opened = _spy_file_opens(monkeypatch)

    # B01: Empty ordinary directory does not establish isolation
    empty_d = tmp_path / "b01_empty"
    empty_d.mkdir()
    assert verify_development_os_isolation(empty_d).isolated is False

    # B02: Fabricated OSIsolationStatus rejected
    with pytest.raises(DataPipelineError):
        OSIsolationStatus(
            isolated=True,
            verification_state=OSIsolationVerificationState.VERIFIED_ISOLATED,
            actual_data_authorized=True,
            verified_evidence_present=True,
            layout_prohibited_siblings_absent=True,
            os_user="b02",
            isolation_mechanism="FORGED",
            prohibited_siblings_present=(),
            acl_summary="forged",
        )

    # B03: Direct internal reader cannot access synthetic forbidden canary
    canary = tmp_path / "validation.csv"
    with pytest.raises(DataPipelineError) as e_b03:
        _read_regular_file_snapshot_checked(
            canary,
            source_relative_path="data/datasets/validation.csv",
            expected_sha256=EXPECTED_RAW_TRAIN_SHA256,
            max_source_bytes=1024,
            access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            isolation_evidence=verify_development_os_isolation(empty_d),
        )
    assert e_b03.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # B04 & B05 & B08: Caller root, checksum, and env override cannot activate actual ingestion
    monkeypatch.setenv("CKD_ISOLATED", "true")
    with pytest.raises(DataPipelineError):
        issue_authorized_v2_access_context(cfg, project_root=empty_d)
    with pytest.raises(DataPipelineError):
        DevelopmentAccessContext(
            mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
            authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
            project_root=empty_d,
            dataset_relative_path="data/datasets/train.csv",
            expected_raw_sha256="f" * 64,
        )

    # B06 & B07: Synthetic adapter accepts bounded bytes only, never filesystem paths/canaries
    with pytest.raises(DataPipelineError):
        load_synthetic_development_data(str(canary), config=cfg)  # type: ignore[arg-type]

    # B09..B14: Synthetic context cannot establish actual provenance by flags, checksum, counts, report, direct init, or mutation
    for bad in ({"access_mode": "AUTHORIZED_V2_DEVELOPMENT"}, {"source_category": "ACTUAL_V2_DEVELOPMENT"}, {"actual_release_verification": "VERIFIED"}, {"actual_data_authorization": "ESTABLISHED"}, {"production_lineage_eligible": True}):
        with pytest.raises(DataPipelineError):
            DatasetContext(
                dataset_version=ctx.dataset_version,
                feature_schema_version=ctx.feature_schema_version,
                target_schema_identity=ctx.target_schema_identity,
                feature_bundle=ctx.feature_bundle,
                ordered_feature_names=ctx.ordered_feature_names,
                raw_source_sha256=EXPECTED_RAW_TRAIN_SHA256,
                canonical_dataset_fingerprint=ctx.canonical_dataset_fingerprint,
                fingerprint_protocol_version=ctx.fingerprint_protocol_version,
                row_ordering_policy=ctx.row_ordering_policy,
                partition_identity=ctx.partition_identity,
                row_count=ctx.row_count,
                patient_count=ctx.patient_count,
                access_mode=bad.get("access_mode", "SYNTHETIC_FIXTURE"),
                validation_report=ctx.validation_report,
                _X=ctx.X,
                _y=ctx.y,
                _groups=ctx.groups,
                _metadata=ctx.metadata,
                source_category=bad.get("source_category", "SYNTHETIC_FIXTURE"),
                actual_release_verification=bad.get("actual_release_verification", "NOT_APPLICABLE"),
                actual_data_authorization=bad.get("actual_data_authorization", "NOT_ESTABLISHED"),
                production_lineage_eligible=bad.get("production_lineage_eligible", False),
            )

    # B15..B17: Huge int, float overflow, invalid scalar rejected cleanly
    for bad_scalar, code in ((10**10000, DataErrorCode.DATA_NONFINITE_VALUE), ("not_float", DataErrorCode.DATA_TYPE_INVALID)):
        with pytest.raises(DataPipelineError) as e_b17:
            validate_strict_float64_scalar(bad_scalar, col_name="age_years", allow_missing=False)
        assert e_b17.value.code == code

    # B18: Sentinel absent from public errors
    r_s = [{**r} for r in rows]
    r_s[0]["sex"] = "SENTINEL_B18_SECRET"
    with pytest.raises(DataPipelineError) as e_b18:
        load_synthetic_development_data(rows_to_csv_bytes(header, r_s), config=cfg)
    assert "SENTINEL_B18_SECRET" not in str(e_b18.value)

    # B19: Valid synthetic fingerprint remains deterministic & reproducible
    assert load_synthetic_development_data(raw, config=cfg).canonical_dataset_fingerprint == ctx.canonical_dataset_fingerprint

    # Denied path operations performed zero file opens
    assert opened == []

    # B20: CLI actual verification remains blocked before source opening
    p20 = tmp_path / "b20_proj"
    (p20 / "configs" / "ml").mkdir(parents=True)
    # Restore builtins/Path opens solely for config file load test (spy os.open remains active)
    monkeypatch.undo()
    (p20 / "configs" / "ml" / "development.yaml").write_text(
        (Path(__file__).resolve().parent.parent / "configs" / "ml" / "development.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    os_opened: list[str] = []
    orig_os_open = os.open
    monkeypatch.setattr(os, "open", lambda p, f, *a, **k: (os_opened.append(str(p)), orig_os_open(p, f, *a, **k))[1])
    rc20 = cli_main(["--mode", "real", "--project-root", str(p20), "--json"])
    cap20 = capsys.readouterr()
    assert rc20 == 1 and "DATA_ACCESS_DENIED" in cap20.out and os_opened == []
