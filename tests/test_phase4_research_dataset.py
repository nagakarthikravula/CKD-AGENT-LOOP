"""Focused Phase 4 research-only dataset tests (T01-T22) using synthetic fixtures only."""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256, METADATA_EXCLUSIONS, TARGET_EXCLUSIONS, load_development_config
from ml.data_access import issue_authorized_v2_access_context, verify_development_os_isolation
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_validator import EXPECTED_SOURCE_COLUMNS
from ml.research_dataset import (
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_MODE_ENABLED_DEFAULT,
    RESEARCH_PROVENANCE_MODE,
    ResearchDatasetContext,
    ResearchValidationReport,
    load_research_development_dataset,
    load_synthetic_research_test_dataset,
    verify_research_reproducibility,
)
from scripts.launch_development_verification import run_restricted_d1_verification
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes
from scripts.verify_research_dataset import run_cli


def _prepare_temp_workspace(tmp_path: Path, raw_bytes: bytes | None = None) -> tuple[Path, bytes, str]:
    repo_root = Path(__file__).resolve().parent.parent
    (tmp_path / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", tmp_path / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, tmp_path / "data" / "schema" / fname)

    payload = raw_bytes if raw_bytes is not None else _generate_synthetic_v2_like_csv_bytes(num_patients=4)
    sha = hashlib.sha256(payload).hexdigest()
    (tmp_path / "data" / "datasets" / "train.csv").write_bytes(payload)
    return tmp_path, payload, sha


def _parse_rows(raw_bytes: bytes) -> tuple[list[str], list[list[str]]]:
    reader = csv.reader(io.StringIO(raw_bytes.decode("utf-8"), newline=""))
    header = next(reader)
    rows = list(reader)
    return header, rows


def _to_csv_bytes(header: list[str], rows: list[list[str]]) -> tuple[bytes, str]:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    b = buf.getvalue().encode("utf-8")
    return b, hashlib.sha256(b).hexdigest()


# T01: Research mode disabled by default
def test_t01_research_mode_disabled_by_default(tmp_path: Path) -> None:
    assert RESEARCH_MODE_ENABLED_DEFAULT is False
    root, _, sha = _prepare_temp_workspace(tmp_path)

    with pytest.raises(DataPipelineError) as exc_actual:
        load_research_development_dataset(project_root=root, actual_data_authorized=True, authorization_reference="M1-AUTH")
    assert exc_actual.value.code == DataErrorCode.DATA_ACCESS_DENIED

    with pytest.raises(DataPipelineError) as exc_auth:
        load_research_development_dataset(
            project_root=root,
            research_mode_enabled=True,
            actual_data_authorized=False,
            authorization_reference=None,
        )
    assert exc_auth.value.code == DataErrorCode.DATA_ACCESS_DENIED

    with pytest.raises(DataPipelineError) as exc_syn:
        load_synthetic_research_test_dataset(
            disposable_project_root=root, expected_raw_sha256=sha, synthetic_test_authorized=True
        )
    assert exc_syn.value.code == DataErrorCode.DATA_ACCESS_DENIED

    rc, cli_payload = run_cli(["--mode", "synthetic-test"])
    assert rc == 1
    assert cli_payload["actual_train_csv_opened"] is False


# T02, T13, T14: Valid synthetic dataset accepted & metadata/target excluded from X
def test_t02_t13_t14_valid_synthetic_and_phase5_interface(tmp_path: Path) -> None:
    root, _, sha = _prepare_temp_workspace(tmp_path)
    ctx = load_synthetic_research_test_dataset(
        disposable_project_root=root,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )
    assert ctx.dataset_verified is True
    assert ctx.production_lineage_eligible is False
    assert ctx.restricted_runtime_isolation_verified is False
    assert ctx.X.shape == (12, 37)
    assert ctx.y.shape == (12,)
    assert ctx.groups.shape == (12,)
    assert ctx.metadata.shape == (12, 4)
    assert set(ctx.X.columns).isdisjoint(set(METADATA_EXCLUSIONS))
    assert set(ctx.X.columns).isdisjoint(set(TARGET_EXCLUSIONS))
    assert ctx.groups.tolist() == ctx.metadata["patient_id"].tolist()

    # Mutating returned defensive copies does not alter internal state
    x_copy = ctx.X
    x_copy["age_years"] = -999.0
    assert (ctx.X["age_years"] != -999.0).all()


# T03, T04, T21: Incorrect dataset scope, unexpected paths & prohibited datasets rejected before disk open
@pytest.mark.parametrize(
    "bad_scope",
    [
        "VALIDATION",
        "OFFICIAL_VALIDATION",
        "OPTIONAL_TARGETS",
        "RESTRICTED_FINAL",
        "PRODUCTION",
    ],
)
def test_t03_t21_prohibited_scopes_rejected(tmp_path: Path, bad_scope: str) -> None:
    root, _, sha = _prepare_temp_workspace(tmp_path)
    with pytest.raises(DataPipelineError) as exc:
        load_research_development_dataset(
            project_root=root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="SYN-ONLY",
            dataset_scope=bad_scope,
        )
    assert exc.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    with pytest.raises(DataPipelineError) as exc_s:
        load_synthetic_research_test_dataset(
            disposable_project_root=root,
            expected_raw_sha256=sha,
            research_mode_enabled=True,
            synthetic_test_authorized=True,
            dataset_scope=bad_scope,
        )
    assert exc_s.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED


@pytest.mark.parametrize(
    "bad_relpath",
    [
        "data/datasets/validation.csv",
        "data/datasets/validation_optional_targets.csv",
        "data/datasets/train_optional_targets.csv",
        "data/datasets/final_test.csv",
        "data/datasets/other.csv",
        "../outside.csv",
    ],
)
def test_t04_t21_unexpected_paths_rejected(tmp_path: Path, bad_relpath: str) -> None:
    root, _, sha = _prepare_temp_workspace(tmp_path)
    with pytest.raises(DataPipelineError) as exc:
        load_research_development_dataset(
            project_root=root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="SYN-ONLY",
            dataset_relative_path=bad_relpath,
        )
    assert exc.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    with pytest.raises(DataPipelineError) as exc2:
        load_synthetic_research_test_dataset(
            disposable_project_root=root,
            expected_raw_sha256=sha,
            research_mode_enabled=True,
            synthetic_test_authorized=True,
            dataset_relative_path=bad_relpath,
        )
    assert exc2.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED


# T05: Incorrect raw identity rejected (and cannot override V2 SHA/size on actual path)
def test_t05_wrong_raw_identity_rejected(tmp_path: Path) -> None:
    root, _, sha = _prepare_temp_workspace(tmp_path)
    wrong_sha = ("0" if sha[0] != "0" else "1") + sha[1:]
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(
            disposable_project_root=root,
            expected_raw_sha256=wrong_sha,
            research_mode_enabled=True,
            synthetic_test_authorized=True,
        )
    assert exc.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    with pytest.raises(DataPipelineError) as exc2:
        load_research_development_dataset(
            project_root=root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="SYN-ONLY",
            expected_raw_sha256=sha,
            expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
        )
    assert exc2.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID


# T06-T12, T15, T16: Structural, leakage, target, identifier & missingness negative tests
def test_t06_missing_required_feature_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    drop_idx = hdr.index("age_years")
    b, sha = _to_csv_bytes(hdr[:drop_idx] + hdr[drop_idx + 1 :], [r[:drop_idx] + r[drop_idx + 1 :] for r in rows])
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_SCHEMA_MISMATCH


def test_t07_unexpected_feature_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    b, sha = _to_csv_bytes(hdr + ["extra_col"], [r + ["1"] for r in rows])
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_SCHEMA_MISMATCH


def test_t08_invalid_target_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    t_idx = hdr.index("simulated_decline_5pct_12m")
    rows[0][t_idx] = "2"
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_TARGET_INVALID


def test_t09_missing_patient_id_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    p_idx = hdr.index("patient_id")
    rows[0][p_idx] = ""
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_PATIENT_GROUP_INVALID


def test_t10_duplicate_landmark_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    l_idx = hdr.index("landmark_id")
    rows[1][l_idx] = rows[0][l_idx]
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_DUPLICATE_LANDMARK


def test_t11_invalid_prediction_month_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    m_idx = hdr.index("prediction_month")
    rows[0][m_idx] = "3"
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID


@pytest.mark.parametrize("leak_col", ["future_egfr_change_12m", "simulated_decline_10pct_12m", "future_outcome"])
def test_t12_prohibited_future_or_optional_target_rejected(tmp_path: Path, leak_col: str) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    b, sha = _to_csv_bytes(hdr + [leak_col], [r + ["0"] for r in rows])
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED


def test_t15_nonfinite_numeric_value_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    idx = hdr.index("age_years")
    rows[0][idx] = "inf"
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_NONFINITE_VALUE


def test_t16_unexpected_missingness_rejected(tmp_path: Path) -> None:
    hdr, rows = _parse_rows(_generate_synthetic_v2_like_csv_bytes(num_patients=4))
    m0_idx = next(i for i, r in enumerate(rows) if r[hdr.index("prediction_month")] == "0")
    rows[m0_idx][hdr.index("egfr_change_12m")] = "1.2500"
    b, sha = _to_csv_bytes(hdr, rows)
    root, _, _ = _prepare_temp_workspace(tmp_path, b)
    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_research_test_dataset(disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True)
    assert exc.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID


# T17 & T18: Deterministic canonical fingerprint across row permutations & sensitivity to data edits
def test_t17_t18_fingerprint_determinism_and_change_sensitivity(tmp_path: Path) -> None:
    base_bytes = _generate_synthetic_v2_like_csv_bytes(num_patients=4)
    root1, _, sha1 = _prepare_temp_workspace(tmp_path / "r1", base_bytes)

    hdr, rows = _parse_rows(base_bytes)
    rev_bytes, sha_rev = _to_csv_bytes(hdr, list(reversed(rows)))
    root2, _, _ = _prepare_temp_workspace(tmp_path / "r2", rev_bytes)

    ctx1 = load_synthetic_research_test_dataset(
        disposable_project_root=root1, expected_raw_sha256=sha1, research_mode_enabled=True, synthetic_test_authorized=True
    )
    ctx2 = load_synthetic_research_test_dataset(
        disposable_project_root=root2, expected_raw_sha256=sha_rev, research_mode_enabled=True, synthetic_test_authorized=True
    )
    assert ctx1.raw_source_sha256 != ctx2.raw_source_sha256
    assert ctx1.canonical_dataset_fingerprint == ctx2.canonical_dataset_fingerprint

    ctx1b = load_synthetic_research_test_dataset(
        disposable_project_root=root1, expected_raw_sha256=sha1, research_mode_enabled=True, synthetic_test_authorized=True
    )
    repro = verify_research_reproducibility(ctx1, ctx1b)
    assert repro["reproducible"] is True

    # Identical object instance must be rejected
    with pytest.raises(DataPipelineError):
        verify_research_reproducibility(ctx1, ctx1)

    # Perturbing one numeric predictor changes canonical identity
    mod_rows = [list(r) for r in rows]
    age_idx = hdr.index("age_years")
    mod_rows[0][age_idx] = f"{float(mod_rows[0][age_idx]) + 1.0:.4f}"
    mod_bytes, mod_sha = _to_csv_bytes(hdr, mod_rows)
    root3, _, _ = _prepare_temp_workspace(tmp_path / "r3", mod_bytes)
    ctx3 = load_synthetic_research_test_dataset(
        disposable_project_root=root3, expected_raw_sha256=mod_sha, research_mode_enabled=True, synthetic_test_authorized=True
    )
    assert ctx3.canonical_dataset_fingerprint != ctx1.canonical_dataset_fingerprint


# T19: Research provenance cannot establish production eligibility
def test_t19_research_provenance_cannot_establish_production_eligibility(tmp_path: Path) -> None:
    root, _, sha = _prepare_temp_workspace(tmp_path)
    ctx = load_synthetic_research_test_dataset(
        disposable_project_root=root, expected_raw_sha256=sha, research_mode_enabled=True, synthetic_test_authorized=True
    )
    rep = ctx.validation_report
    with pytest.raises(DataPipelineError):
        ResearchValidationReport(
            **{**rep.__dict__, "production_lineage_eligible": True},
        )
    with pytest.raises(DataPipelineError):
        ResearchValidationReport(
            **{**rep.__dict__, "restricted_runtime_isolation_verified": True},
        )
    with pytest.raises(DataPipelineError):
        ResearchDatasetContext(
            dataset_version=ctx.dataset_version,
            feature_schema_version=ctx.feature_schema_version,
            target_schema_identity=ctx.target_schema_identity,
            feature_bundle=ctx.feature_bundle,
            ordered_feature_names=ctx.ordered_feature_names,
            raw_source_sha256=ctx.raw_source_sha256,
            raw_source_size_bytes=ctx.raw_source_size_bytes,
            canonical_dataset_fingerprint=ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=ctx.fingerprint_protocol_version,
            row_ordering_policy=ctx.row_ordering_policy,
            partition_identity=ctx.partition_identity,
            row_count=ctx.row_count,
            patient_count=ctx.patient_count,
            provenance_mode=RESEARCH_PROVENANCE_MODE,
            dataset_scope=RESEARCH_DATASET_SCOPE,
            authorization_reference="FORGE_ATTEMPT",
            validation_report=rep,
            _X=ctx.X,
            _y=ctx.y,
            _groups=ctx.groups,
            _metadata=ctx.metadata,
            production_lineage_eligible=True,
        )


# T20 & T22: Existing restricted authority path stays fail-closed & CLI synthetic test has zero training side effects
def test_t20_t22_restricted_path_fail_closed_and_cli_no_side_effects(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    cfg = load_development_config(repo_root / "configs" / "ml" / "development.yaml", project_root=repo_root, verify_dataset_exists=False)
    iso = verify_development_os_isolation(repo_root)
    assert iso.isolated is False

    with pytest.raises(DataPipelineError) as exc1:
        issue_authorized_v2_access_context(cfg, project_root=repo_root)
    assert exc1.value.code == DataErrorCode.DATA_ACCESS_DENIED

    with pytest.raises(DataPipelineError) as exc2:
        run_restricted_d1_verification(approval_id="NONEXISTENT_APPROVAL")
    assert exc2.value.code == DataErrorCode.DATA_ACCESS_DENIED

    rc, cli_payload = run_cli(["--mode", "synthetic-test", "--enable-research-mode"])
    assert rc == 0
    assert cli_payload["status"] == "PASS"
    assert cli_payload["actual_train_csv_opened"] is False
    assert cli_payload["reproducibility"]["reproducible"] is True
    assert cli_payload["side_effects"] == {
        "preprocessing_fitted": False,
        "models_trained": False,
        "mlflow_activated": False,
    }


# Q01-Q03: Caller overrides rejected, accurate access telemetry, and pinned config/schema identities
def test_q01_q02_q03_research_dataset_qualifications(tmp_path: Path) -> None:
    from ml.research_dataset import (
        EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
        EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
        init_access_telemetry,
        verify_schema_and_config_identities,
    )

    repo_root = Path(__file__).resolve().parent.parent
    schema_ids = verify_schema_and_config_identities(repo_root, enforce_pinned_hashes=True)
    assert len(schema_ids) == 4
    for rel, info in schema_ids.items():
        assert info["pinned_match"] is True, rel

    # Q01: Non-repo root, non-development config, wrong hashes, or verify_source_schemas=False are rejected BEFORE access
    root, _, sha = _prepare_temp_workspace(tmp_path)
    telem_pre = init_access_telemetry()
    with pytest.raises(DataPipelineError) as exc_root:
        load_research_development_dataset(
            project_root=root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="M1-A11-AUTH-01",
            access_telemetry=telem_pre,
        )
    assert exc_root.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert telem_pre["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"
    assert telem_pre["actual_train_csv_opened"] is False

    telem_fp = init_access_telemetry()
    with pytest.raises(DataPipelineError) as exc_fp:
        load_research_development_dataset(
            project_root=repo_root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="M1-A11-AUTH-01",
            expected_canonical_fingerprint="0" * 64,
            access_telemetry=telem_fp,
        )
    assert exc_fp.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID
    assert telem_fp["actual_dataset_access_state"] == "REJECTED_BEFORE_ACTUAL_ACCESS"
    assert telem_fp["actual_train_csv_opened"] is False

    with pytest.raises(DataPipelineError) as exc_sch:
        load_research_development_dataset(
            project_root=repo_root,
            research_mode_enabled=True,
            actual_data_authorized=True,
            authorization_reference="M1-A11-AUTH-01",
            verify_source_schemas=False,
        )
    assert exc_sch.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # Q02: Post-read validation failure on synthetic runner accurately records ACTUAL_BYTES_READ_VALIDATION_FAILED
    bad_bytes = b"not_a_valid_csv\n1,2,3\n"
    bad_root, _, bad_sha = _prepare_temp_workspace(tmp_path / "bad_post_read", bad_bytes)
    telem_post = init_access_telemetry()
    with pytest.raises(DataPipelineError):
        load_synthetic_research_test_dataset(
            disposable_project_root=bad_root,
            expected_raw_sha256=bad_sha,
            research_mode_enabled=True,
            synthetic_test_authorized=True,
            access_telemetry=telem_post,
        )
    assert telem_post["actual_train_csv_opened"] is True
    assert telem_post["actual_dataset_bytes_read"] is True
    assert telem_post["post_read_validation_failed"] is True
    assert telem_post["actual_dataset_access_state"] == "ACTUAL_BYTES_READ_VALIDATION_FAILED"

    # Q03: Tampered schema/config identity fails closed
    tampered_root, _, _ = _prepare_temp_workspace(tmp_path / "tampered_schema")
    (tampered_root / "data" / "schema" / "target_schema.json").write_text("{}", encoding="utf-8")
    with pytest.raises(DataPipelineError) as exc_tamper:
        verify_schema_and_config_identities(tampered_root, enforce_pinned_hashes=True)
    assert exc_tamper.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
    assert len(EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT) == 64
    assert EXPECTED_ACTUAL_TRAIN_SIZE_BYTES == 8887715
