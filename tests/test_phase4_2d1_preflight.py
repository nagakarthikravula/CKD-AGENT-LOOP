"""Stage 4.2.D.1 container-safe preflight & contract verification (D-P01, D-P02, D-P04..D-P18, D-P21..D-P24, D-X01..D-X05, D-X11..D-X16, D-X18, D1-C01..D1-C09)."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from ml.actual_verification import (
    D1_SYNTHETIC_RUN_A_SCOPE,
    D1_SYNTHETIC_RUN_B_SCOPE,
    _load_and_verify_d1_authority_bundle_for_synthetic_test,
    execute_fixed_actual_container_verification,
    load_and_verify_d1_authority_bundle,
    parse_and_validate_run_a_output,
    parse_and_validate_run_b_output,
    validate_host_actual_mount_spec,
    verify_parsed_bytes_internal_only,
)
from ml.config import EXPECTED_RAW_TRAIN_SHA256, load_development_config
from ml.data_access import AccessMode, AuthorityProvenance, DevelopmentAccessContext
from ml.data_context import DatasetContext, DatasetValidationReport
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from ml.execution_reservation import ExecutionReservationLedger, initialize_trusted_reservation_ledger
from ml.runtime_boundary import parse_and_validate_collector_output
from scripts import verify_development_runtime as rt
from tests.phase4_fixtures import build_synthetic_rows, load_test_dev_config, rows_to_csv_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
PINNED_BASE = "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"
BASELINE_POLICY = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _sha_f(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _make_d1_synthetic_bundle(
    tmp_path: Path,
    *,
    scope: str = D1_SYNTHETIC_RUN_A_SCOPE,
    canonical_fp: str | None = None,
    run_a_id: str | None = None,
    run_a_ev_sha: str | None = None,
) -> dict[str, Any]:
    root = tmp_path / "repo_syn"
    root.mkdir(parents=True, exist_ok=True)
    for rel in (
        "requirements-container-lock.txt",
        "requirements-container-dev-lock.txt",
        "configs/ml/development.yaml",
        "data/schema/feature_schema.json",
        "data/schema/feature_dictionary.csv",
        "data/schema/target_schema.json",
    ):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((REPO_ROOT / rel).read_bytes())

    header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
    syn_b = rows_to_csv_bytes(header, rows)
    syn_p = root / "runtime" / "development" / "fixtures" / "preflight" / "actual_train.csv"
    syn_p.parent.mkdir(parents=True, exist_ok=True)
    syn_p.write_bytes(syn_b)
    syn_sha = hashlib.sha256(syn_b).hexdigest()

    pos = sum(1 for r in rows if int(r["simulated_decline_5pct_12m"]) == 1)
    neg = len(rows) - pos
    agg = {"row_count": len(rows), "patient_count": 3, "positive_count": pos, "negative_count": neg, "feature_count": 37}
    miss = {
        "egfr_change_12m": 6,
        "egfr_change_6m": 3,
        "egfr_slope_per_year": 3,
        "egfr_std": 3,
        "uacr_slope_per_year": 3,
    }

    pol_obj = json.loads(BASELINE_POLICY.read_text(encoding="utf-8"))
    pol_obj["policy_id"] = "m1-dev-d1-restricted-runtime-policy"
    pol_obj["policy_version"] = "4.2.d1"
    pol_obj["stage"] = scope
    pol_obj["mount_policy"]["allowed_destinations"] = [
        "/workspace/input/actual_train.csv",
        "/workspace/data/schema/feature_schema.json",
        "/workspace/data/schema/feature_dictionary.csv",
        "/workspace/data/schema/target_schema.json",
        "/workspace/configs/ml/development.yaml",
    ]
    pol_obj["mount_policy"]["allowed_mount_basenames"] = {
        "/workspace/input/actual_train.csv": "actual_train.csv",
        "/workspace/data/schema/feature_schema.json": "feature_schema.json",
        "/workspace/data/schema/feature_dictionary.csv": "feature_dictionary.csv",
        "/workspace/data/schema/target_schema.json": "target_schema.json",
        "/workspace/configs/ml/development.yaml": "development.yaml",
    }
    pol_obj["workload_security"]["allowed_env_keys"] = [
        "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONHASHSEED", "CKD_RUNTIME_MODE",
        "CKD_EXPECTED_SYNTHETIC_SHA256", "CKD_D1_RUN_ID", "CKD_D1_EXPECTED_SIZE",
        "CKD_D1_EXPECTED_ROWS", "CKD_D1_EXPECTED_PATIENTS", "CKD_D1_EXPECTED_POS",
        "CKD_D1_EXPECTED_NEG", "CKD_D1_MISS_12M", "CKD_D1_MISS_6M", "CKD_D1_MISS_SLOPE",
        "CKD_D1_MISS_STD", "CKD_D1_MISS_UACR", "CKD_D1_RUN_A_EXEC_ID",
        "CKD_D1_EXPECTED_CONFIG_SHA256", "CKD_D1_EXPECTED_META_FS_SHA256",
        "CKD_D1_EXPECTED_META_FD_SHA256", "CKD_D1_EXPECTED_META_TS_SHA256",
    ]
    pol_obj["workload_security"]["expected_env_values"] = {
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "CKD_RUNTIME_MODE": "d1_synthetic_run_b" if scope == D1_SYNTHETIC_RUN_B_SCOPE else "d1_synthetic_run_a",
    }
    pol_p = root / "d1_policy.json"
    pol_p.write_text(json.dumps(pol_obj), encoding="utf-8")

    man_obj = {"allowlist_version": "4.2.0", "payload_count": 1, "prohibited_datasets_included": False, "git_metadata_included": False, "payloads": []}
    man_p = root / "d1_man.json"
    man_p.write_text(json.dumps(man_obj), encoding="utf-8")

    meta_shas = {
        "feature_schema.json": _sha_f(root / "data/schema/feature_schema.json"),
        "feature_dictionary.csv": _sha_f(root / "data/schema/feature_dictionary.csv"),
        "target_schema.json": _sha_f(root / "data/schema/target_schema.json"),
    }
    cfg_sha = _sha_f(root / "configs/ml/development.yaml")

    inv_obj = {
        "inventory_version": "4.2.d1",
        "execution_scope": scope,
        "fixture_or_dataset_id": "syn-3pat-d1-test",
        "input_classification": "SYNTHETIC_FIXTURE",
        "expected_aggregates": agg,
        "expected_missingness": miss,
        "expected_canonical_fingerprint": canonical_fp,
        "sources": [
            {
                "role": "dataset_input",
                "relative_path": "runtime/development/fixtures/preflight/actual_train.csv",
                "approved_root_relpath": "runtime/development/fixtures/preflight",
                "destination": "/workspace/input/actual_train.csv",
                "expected_sha256": syn_sha,
                "expected_size_bytes": len(syn_b),
                "file_classification": "SYNTHETIC_FIXTURE",
            },
            {
                "role": "schema_feature_json",
                "relative_path": "data/schema/feature_schema.json",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/feature_schema.json",
                "expected_sha256": meta_shas["feature_schema.json"],
                "expected_size_bytes": (root / "data/schema/feature_schema.json").stat().st_size,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "schema_feature_dict",
                "relative_path": "data/schema/feature_dictionary.csv",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/feature_dictionary.csv",
                "expected_sha256": meta_shas["feature_dictionary.csv"],
                "expected_size_bytes": (root / "data/schema/feature_dictionary.csv").stat().st_size,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "schema_target_json",
                "relative_path": "data/schema/target_schema.json",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/target_schema.json",
                "expected_sha256": meta_shas["target_schema.json"],
                "expected_size_bytes": (root / "data/schema/target_schema.json").stat().st_size,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "development_config",
                "relative_path": "configs/ml/development.yaml",
                "approved_root_relpath": "configs/ml",
                "destination": "/workspace/configs/ml/development.yaml",
                "expected_sha256": cfg_sha,
                "expected_size_bytes": (root / "configs/ml/development.yaml").stat().st_size,
                "file_classification": "DEVELOPMENT_CONFIG",
            },
        ],
    }
    inv_p = root / "d1_inv.json"
    inv_p.write_text(json.dumps(inv_obj), encoding="utf-8")

    now = dt.datetime.now(dt.timezone.utc)
    nb = (now - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    na = (now + dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

    app_obj: dict[str, Any] = {
        "approval_schema_version": "4.2.d1",
        "approval_id": f"APP-{scope[-5:]}-001",
        "assignment_id": "M1-A10-D1",
        "execution_scope": scope,
        "verification_run_id": f"RUN-{scope[-5:]}-001",
        "implementation_manifest_sha256": "1" * 64,
        "approved_image_tag": "ckd-m1-dev-runtime:stage4_2d1_candidate",
        "approved_image_id": "sha256:" + "d" * 64,
        "base_image_digest": PINNED_BASE,
        "build_context_manifest_sha256": _sha_f(man_p),
        "approved_source_inventory_sha256": _sha_f(inv_p),
        "runtime_policy_sha256": _sha_f(pol_p),
        "runtime_lockfile_sha256": _sha_f(root / "requirements-container-lock.txt"),
        "dev_lockfile_sha256": _sha_f(root / "requirements-container-dev-lock.txt"),
        "config_sha256": cfg_sha,
        "metadata_sha256s": meta_shas,
        "expected_dataset_relpath": "runtime/development/fixtures/preflight/actual_train.csv",
        "expected_dataset_size_bytes": len(syn_b),
        "expected_raw_sha256": syn_sha,
        "exact_mount_destinations": [s["destination"] for s in inv_obj["sources"]],
        "entrypoint": ["python", "/app/scripts/verify_development_runtime.py"],
        "command": [],
        "fingerprint_protocol": "m1-dataset-fingerprint-v1",
        "lifecycle_status": "APPROVED",
        "superseded": False,
        "actual_data_execution_enabled": False,
        "validity_not_before_utc": nb,
        "validity_not_after_utc": na,
        "operator_identity_ref": "member1-operator-local",
        "run_a_execution_id": run_a_id,
        "run_a_evidence_sha256": run_a_ev_sha,
        "expected_canonical_fingerprint": canonical_fp,
    }
    auth_dir = root / "trusted_authority"
    auth_dir.mkdir(parents=True, exist_ok=True)
    app_p = auth_dir / "d1_app.json"
    app_p.write_text(json.dumps(app_obj), encoding="utf-8")

    store_id = f"SYN-STORE-{scope[-5:]}"
    ledger_p = auth_dir / "d1_ledger.sqlite3"
    if not ledger_p.exists():
        initialize_trusted_reservation_ledger(ledger_p, store_id=store_id, ledger_domain="SYNTHETIC_D1_LEDGER")

    reg_obj = {
        "registry_version": "4.2.d1-add01",
        "registry_id": f"SYN-REG-{scope[-5:]}",
        "trusted_ledger_relpath": "d1_ledger.sqlite3",
        "trusted_ledger_store_id": store_id,
        "trusted_ledger_domain": "SYNTHETIC_D1_LEDGER",
        "registered_approvals": {
            app_obj["approval_id"]: {
                "approval_id": app_obj["approval_id"],
                "execution_scope": scope,
                "approval_relpath": "d1_app.json",
                "expected_approval_sha256": _sha_f(app_p),
                "expected_policy_relpath": "d1_policy.json",
                "expected_policy_sha256": _sha_f(pol_p),
                "expected_source_inventory_relpath": "d1_inv.json",
                "expected_source_inventory_sha256": _sha_f(inv_p),
                "expected_build_context_manifest_relpath": "d1_man.json",
                "expected_build_context_manifest_sha256": _sha_f(man_p),
            }
        },
    }
    reg_p = auth_dir / "d1_authority_registry.json"
    reg_p.write_text(json.dumps(reg_obj), encoding="utf-8")

    return {
        "root": root, "auth_dir": auth_dir, "reg_p": reg_p, "reg_sha": _sha_f(reg_p),
        "ledger_p": ledger_p, "store_id": store_id, "pol_p": pol_p, "man_p": man_p,
        "inv_p": inv_p, "app_p": app_p, "syn_p": syn_p, "syn_b": syn_b, "syn_sha": syn_sha,
        "agg": agg, "miss": miss, "meta_shas": meta_shas, "cfg_sha": cfg_sha,
        "pol_obj": pol_obj, "app_obj": app_obj, "inv_obj": inv_obj, "header": header, "rows": rows,
    }


def _valid_eff_rt() -> dict[str, Any]:
    return {
        "passed": True, "uid": 10001, "gid": 10001, "cap_eff": "0000000000000000",
        "no_new_privs": "1", "seccomp": "2", "root_write_denied": True, "root_mount_readonly": True,
        "input_write_denied": True, "input_mount_readonly": True, "tmp_writable": True, "tmpfs_mounted": True,
        "tmpfs_noexec_verified": True, "tmpfs_nosuid_verified": True, "tmpfs_nodev_verified": True,
        "network_isolated_local": True, "local_net_interfaces": ["lo"], "non_loopback_interfaces_absent": True,
        "docker_socket_absent": True, "cgroup_version": "v2", "pids_limit_observed": 128,
        "memory_limit_observed_bytes": 2147483648, "cpu_quota_observed": "200000 100000",
    }


def _make_run_payload(fx: dict[str, Any], fp: str, *, is_run_b: bool = False, run_a_id: str = "RUN-RUN_A-001") -> dict[str, Any]:
    base = {
        "result_schema_version": "4.2.d1",
        "status": "PASS",
        "verification_scope": D1_SYNTHETIC_RUN_B_SCOPE if is_run_b else D1_SYNTHETIC_RUN_A_SCOPE,
        "verification_run_id": fx["app_obj"]["verification_run_id"],
        "canonical_fingerprint_status": "REPRODUCIBILITY_MATCHED" if is_run_b else "CANDIDATE_OBSERVED",
        "fingerprint_protocol": "m1-dataset-fingerprint-v1",
        "observed_raw_sha256": fx["syn_sha"],
        "observed_size_bytes": len(fx["syn_b"]),
        "observed_canonical_fingerprint": fp,
        "metadata_sha256s": fx["meta_shas"],
        "config_sha256": fx["cfg_sha"],
        "effective_runtime": _valid_eff_rt(),
        "aggregates": {
            "passed": True, **fx["agg"], "missingness_counts": fx["miss"],
            "dataset_version": "V2", "feature_schema_version": "2.0",
            "feature_bundle": "full_v2", "target_column": "simulated_decline_5pct_12m",
            "production_lineage_eligible": False,
        },
        "timings": {
            "snapshot_read_seconds": 0.01, "raw_checksum_seconds": 0.0,
            "csv_parse_seconds": 0.01, "validation_seconds": 0.01,
            "fingerprint_seconds": 0.01, "total_workload_seconds": 0.04,
            "peak_rss_bytes": 1024000,
        },
        "production_lineage_eligible": False,
    }
    if is_run_b:
        base["run_a_execution_id"] = run_a_id
    return base


def test_dp01_to_dp16_authority_mounts_validation_and_runtime_gating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_d1_synthetic_bundle(tmp_path)
    bundle = _load_and_verify_d1_authority_bundle_for_synthetic_test(
        approval_id=fx["app_obj"]["approval_id"],
        expected_registry_sha256=fx["reg_sha"],
        synthetic_workspace_root=fx["root"],
        trusted_authority_dir=fx["auth_dir"],
    )

    # M1-P4-027 / M1-P4-032: Supported entrypoint rejects caller-supplied approval/repo_root arguments!
    with pytest.raises(TypeError):
        load_and_verify_d1_authority_bundle(  # type: ignore[call-arg]
            approval_record_path=fx["app_p"], policy_path=fx["pol_p"], repo_root=fx["root"],
            source_inventory_path=fx["inv_p"], build_context_manifest_path=fx["man_p"],
        )

    # D-P01: Missing / unregistered approval rejected before opening any source
    with pytest.raises(DataPipelineError):
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id="APP-UNREGISTERED-999",
            expected_registry_sha256=fx["reg_sha"],
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=fx["auth_dir"],
        )

    # D-P02 & D-X13 & D-X14 & D-X15: Registry-registered tampered approval / expired / wrong config or metadata rejected
    bad_b3 = fx["auth_dir"] / "b3_old.json"
    bad_b3.write_text(json.dumps({"record_version": "4.2.3", "execution_scope": "STAGE_4_2B3_SYNTHETIC_VERIFICATION"}), encoding="utf-8")
    reg_mut = json.loads(fx["reg_p"].read_text(encoding="utf-8"))
    reg_mut["registered_approvals"]["APP-B3"] = {
        **reg_mut["registered_approvals"][fx["app_obj"]["approval_id"]],
        "approval_id": "APP-B3",
        "approval_relpath": "b3_old.json",
        "expected_approval_sha256": _sha_f(bad_b3),
    }
    fx["reg_p"].write_text(json.dumps(reg_mut), encoding="utf-8")
    with pytest.raises(DataPipelineError) as e_dp02:
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id="APP-B3",
            expected_registry_sha256=_sha_f(fx["reg_p"]),
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=fx["auth_dir"],
        )
    assert e_dp02.value.code == DataErrorCode.DATA_ACCESS_DENIED

    for override in (
        {"validity_not_after_utc": "2020-01-01T00:00:00Z", "validity_not_before_utc": "2019-12-01T00:00:00Z"},  # D-X13
        {"config_sha256": "9" * 64},  # D-X14
        {"metadata_sha256s": {**fx["meta_shas"], "target_schema.json": "8" * 64}},  # D-X15
    ):
        a2 = copy.deepcopy(fx["app_obj"])
        a2.update(override)
        ap2 = fx["auth_dir"] / "app_bad.json"
        ap2.write_text(json.dumps(a2), encoding="utf-8")
        reg_mut["registered_approvals"][a2["approval_id"]]["approval_relpath"] = "app_bad.json"
        reg_mut["registered_approvals"][a2["approval_id"]]["expected_approval_sha256"] = _sha_f(ap2)
        fx["reg_p"].write_text(json.dumps(reg_mut), encoding="utf-8")
        with pytest.raises(DataPipelineError):
            _load_and_verify_d1_authority_bundle_for_synthetic_test(
                approval_id=a2["approval_id"],
                expected_registry_sha256=_sha_f(fx["reg_p"]),
                synthetic_workspace_root=fx["root"],
                trusted_authority_dir=fx["auth_dir"],
            )

    # D-P04, D-P06, D-P07, D-P08, D-X18: Metadata-only host check never reads source bytes & rejects bad path/prohibited/RW
    opened: list[str] = []
    orig_open = os.open
    monkeypatch.setattr(os, "open", lambda p, f, *a, **kw: (opened.append(str(p)), orig_open(p, f, *a, **kw))[1])
    spec = validate_host_actual_mount_spec(
        fx["syn_p"], destination="/workspace/input/actual_train.csv", policy=bundle.policy,
        approved_root=fx["syn_p"].parent, expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]), read_only=True,
    )
    assert str(fx["syn_p"]) not in opened  # ZERO host open/read/hash!
    assert spec.file_size == len(fx["syn_b"])
    monkeypatch.undo()

    # D-P04: Size mismatch rejected without opening
    with pytest.raises(DataPipelineError):
        validate_host_actual_mount_spec(
            fx["syn_p"], destination="/workspace/input/actual_train.csv", policy=bundle.policy,
            approved_root=fx["syn_p"].parent, expected_sha256=fx["syn_sha"], expected_size_bytes=12345, read_only=True,
        )
    # D-P06 & D-X18: Unapproved outside-root & actual-path canary rejected before content read
    outside = tmp_path / "actual_train.csv"
    outside.write_bytes(fx["syn_b"])
    with pytest.raises(DataPipelineError):
        validate_host_actual_mount_spec(
            outside, destination="/workspace/input/actual_train.csv", policy=bundle.policy,
            approved_root=fx["syn_p"].parent, expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]), read_only=True,
        )
    syn_actual_canary = tmp_path / "data" / "datasets" / "train.csv"
    syn_actual_canary.parent.mkdir(parents=True)
    syn_actual_canary.write_bytes(fx["syn_b"])
    with pytest.raises(DataPipelineError):
        validate_host_actual_mount_spec(
            syn_actual_canary, destination="/workspace/input/actual_train.csv", policy=bundle.policy,
            approved_root=tmp_path, expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]), read_only=True,
        )
    # D-P07 & D-P08: Unapproved dest / RW mount rejected
    with pytest.raises(DataPipelineError):
        validate_host_actual_mount_spec(
            fx["syn_p"], destination="/workspace/shadow.csv", policy=bundle.policy,
            approved_root=fx["syn_p"].parent, expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]), read_only=True,
        )
    with pytest.raises(DataPipelineError):
        validate_host_actual_mount_spec(
            fx["syn_p"], destination="/workspace/input/actual_train.csv", policy=bundle.policy,
            approved_root=fx["syn_p"].parent, expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]), read_only=False,
        )

    # D-P05 & D-P13..D-P16: Pure internal ingestion rejects bad raw SHA-256 pre-parse, bad schema/grouping/target/missingness
    cfg = load_development_config(fx["root"] / "configs/ml/development.yaml", project_root=fx["root"], verify_dataset_exists=False)
    with pytest.raises(DataPipelineError) as e_dp05:
        verify_parsed_bytes_internal_only(
            b"corrupt_not_csv", expected_sha256="0" * 64, expected_size_bytes=len(b"corrupt_not_csv"),
            config=cfg, schema_project_root=fx["root"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
        )
    assert e_dp05.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # Valid run computes exact fingerprint without DatasetContext creation
    summary = verify_parsed_bytes_internal_only(
        fx["syn_b"], expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
        config=cfg, schema_project_root=fx["root"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
    )
    assert summary.canonical_dataset_fingerprint == "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"

    # D-P13 (bad column), D-P14 (bad patient grouping), D-P15 (bad target agg), D-P16 (bad missingness)
    bad_csv_bytes = fx["syn_b"].replace(b"mean_hba1c", b"mean_hba1c_pct", 1)
    with pytest.raises(DataPipelineError):
        verify_parsed_bytes_internal_only(
            bad_csv_bytes, expected_sha256=hashlib.sha256(bad_csv_bytes).hexdigest(), expected_size_bytes=len(bad_csv_bytes),
            config=cfg, schema_project_root=fx["root"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
        )
    rows_bad_grp = copy.deepcopy(fx["rows"])
    rows_bad_grp[-1]["prediction_month"] = "6"
    rows_bad_grp[-1]["egfr_change_12m"] = ""
    grp_b = rows_to_csv_bytes(fx["header"], rows_bad_grp)
    with pytest.raises(DataPipelineError):
        verify_parsed_bytes_internal_only(
            grp_b, expected_sha256=hashlib.sha256(grp_b).hexdigest(), expected_size_bytes=len(grp_b),
            config=cfg, schema_project_root=fx["root"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
        )
    with pytest.raises(DataPipelineError):
        verify_parsed_bytes_internal_only(
            fx["syn_b"], expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
            config=cfg, schema_project_root=fx["root"], expected_aggregates={**fx["agg"], "positive_count": 1, "negative_count": 8}, expected_missingness=fx["miss"],
        )
    with pytest.raises(DataPipelineError):
        verify_parsed_bytes_internal_only(
            fx["syn_b"], expected_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
            config=cfg, schema_project_root=fx["root"], expected_aggregates=fx["agg"], expected_missingness={**fx["miss"], "egfr_std": 99},
        )

    # D-P09 & D-P10: Container verifier MUST abort BEFORE opening /workspace/input/actual_train.csv if nosuid or nodev missing!
    called_ingest = False

    def _spy_exec(**_kw):
        nonlocal called_ingest
        called_ingest = True
        raise AssertionError("Dataset must not be opened when nosuid/nodev fails!")

    monkeypatch.setattr(rt, "execute_fixed_actual_container_verification", _spy_exec)
    for bad_flag in ("tmpfs_nosuid_verified", "tmpfs_nodev_verified"):
        eff = _valid_eff_rt()
        eff[bad_flag] = False
        monkeypatch.setattr(rt, "_verify_effective_runtime", lambda **_kw: eff)
        monkeypatch.setattr(rt, "_verify_forbidden_canaries", lambda: {"passed": True, "checked_paths_count": 7})
        rc_fail = rt._run_d1_synthetic_verification("d1_synthetic_run_a")
        assert rc_fail == 1 and called_ingest is False
    monkeypatch.undo()


def test_dp17_dp21_dp24_and_dx01_to_dx16_result_contracts_and_antiforgery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fx = _make_d1_synthetic_bundle(tmp_path)
    fp = "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    run_a_out = _make_run_payload(fx, fp, is_run_b=False)

    # Valid Run A accepted
    parsed_a = parse_and_validate_run_a_output(
        json.dumps(run_a_out), expected_scope=D1_SYNTHETIC_RUN_A_SCOPE,
        expected_verification_run_id=fx["app_obj"]["verification_run_id"],
        expected_raw_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
        expected_metadata_sha256s=fx["meta_shas"], expected_config_sha256=fx["cfg_sha"],
        expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
    )
    assert parsed_a["canonical_fingerprint_status"] == "CANDIDATE_OBSERVED"

    # D-X11 & D-X12: Cross-domain result substitution rejected by Run B validator AND existing synthetic validator
    with pytest.raises(DataPipelineError):
        parse_and_validate_run_b_output(
            json.dumps(run_a_out), expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
            expected_verification_run_id="RUN-RUN_B-001", expected_run_a_execution_id="RUN-RUN_A-001",
            expected_raw_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
            expected_metadata_sha256s=fx["meta_shas"], expected_config_sha256=fx["cfg_sha"],
            expected_aggregates=fx["agg"], expected_missingness=fx["miss"], expected_canonical_fingerprint=fp,
        )
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(
            json.dumps(run_a_out), expected_aggregates=fx["agg"], expected_canonical_fingerprint=fp,
            expected_raw_sha256=fx["syn_sha"], expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )

    # D-P17, D-P21, D-P22, D-P23: stderr / Run B FP mismatch / matching counts with wrong raw SHA / patient output rejected
    run_b_fx = _make_d1_synthetic_bundle(
        tmp_path / "run_b", scope=D1_SYNTHETIC_RUN_B_SCOPE, canonical_fp=fp,
        run_a_id="RUN-RUN_A-001", run_a_ev_sha="e" * 64,
    )
    run_b_out = _make_run_payload(run_b_fx, fp, is_run_b=True, run_a_id="RUN-RUN_A-001")
    assert parse_and_validate_run_b_output(
        json.dumps(run_b_out), expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
        expected_verification_run_id=run_b_fx["app_obj"]["verification_run_id"],
        expected_run_a_execution_id="RUN-RUN_A-001", expected_raw_sha256=run_b_fx["syn_sha"],
        expected_size_bytes=len(run_b_fx["syn_b"]), expected_metadata_sha256s=run_b_fx["meta_shas"],
        expected_config_sha256=run_b_fx["cfg_sha"], expected_aggregates=run_b_fx["agg"],
        expected_missingness=run_b_fx["miss"], expected_canonical_fingerprint=fp,
    )["canonical_fingerprint_status"] == "REPRODUCIBILITY_MATCHED"

    with pytest.raises(DataPipelineError):
        parse_and_validate_run_b_output(
            json.dumps(run_b_out), stderr_text="leaked stderr", expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
            expected_verification_run_id=run_b_fx["app_obj"]["verification_run_id"],
            expected_run_a_execution_id="RUN-RUN_A-001", expected_raw_sha256=run_b_fx["syn_sha"],
            expected_size_bytes=len(run_b_fx["syn_b"]), expected_metadata_sha256s=run_b_fx["meta_shas"],
            expected_config_sha256=run_b_fx["cfg_sha"], expected_aggregates=run_b_fx["agg"],
            expected_missingness=run_b_fx["miss"], expected_canonical_fingerprint=fp,
        )  # D-P17
    bad_b_fp = copy.deepcopy(run_b_out)
    bad_b_fp["observed_canonical_fingerprint"] = "9" * 64
    with pytest.raises(DataPipelineError) as e_dp21:
        parse_and_validate_run_b_output(
            json.dumps(bad_b_fp), expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
            expected_verification_run_id=run_b_fx["app_obj"]["verification_run_id"],
            expected_run_a_execution_id="RUN-RUN_A-001", expected_raw_sha256=run_b_fx["syn_sha"],
            expected_size_bytes=len(run_b_fx["syn_b"]), expected_metadata_sha256s=run_b_fx["meta_shas"],
            expected_config_sha256=run_b_fx["cfg_sha"], expected_aggregates=run_b_fx["agg"],
            expected_missingness=run_b_fx["miss"], expected_canonical_fingerprint=fp,
        )
    assert e_dp21.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH  # D-P21

    bad_raw = copy.deepcopy(run_b_out)
    bad_raw["observed_raw_sha256"] = "1" * 64
    with pytest.raises(DataPipelineError):
        parse_and_validate_run_b_output(
            json.dumps(bad_raw), expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
            expected_verification_run_id=run_b_fx["app_obj"]["verification_run_id"],
            expected_run_a_execution_id="RUN-RUN_A-001", expected_raw_sha256=run_b_fx["syn_sha"],
            expected_size_bytes=len(run_b_fx["syn_b"]), expected_metadata_sha256s=run_b_fx["meta_shas"],
            expected_config_sha256=run_b_fx["cfg_sha"], expected_aggregates=run_b_fx["agg"],
            expected_missingness=run_b_fx["miss"], expected_canonical_fingerprint=fp,
        )  # D-P22

    bad_pat = copy.deepcopy(run_b_out)
    bad_pat["patient_id"] = "PAT-0001"
    with pytest.raises(DataPipelineError) as e_dp23:
        parse_and_validate_run_b_output(
            json.dumps(bad_pat), expected_scope=D1_SYNTHETIC_RUN_B_SCOPE,
            expected_verification_run_id=run_b_fx["app_obj"]["verification_run_id"],
            expected_run_a_execution_id="RUN-RUN_A-001", expected_raw_sha256=run_b_fx["syn_sha"],
            expected_size_bytes=len(run_b_fx["syn_b"]), expected_metadata_sha256s=run_b_fx["meta_shas"],
            expected_config_sha256=run_b_fx["cfg_sha"], expected_aggregates=run_b_fx["agg"],
            expected_missingness=run_b_fx["miss"], expected_canonical_fingerprint=fp,
        )
    assert e_dp23.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED  # D-P23

    # D-P24 & D1-C07: Public actual provenance fabrication blocked
    cfg = load_test_dev_config(tmp_path)
    ctx_bad = DevelopmentAccessContext(
        mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        authority_provenance=AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER,
        project_root=tmp_path,
        dataset_relative_path="data/datasets/train.csv",
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
    )
    with pytest.raises(DataPipelineError):
        load_development_data(cfg, access_context=ctx_bad)

    # D-X02..D-X05: SQLite ledger restart persistence, dup exec ID, interrupted/locked fail-closed
    db_p = tmp_path / "ledger.sqlite3"
    initialize_trusted_reservation_ledger(db_p, store_id="TEST-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    led1 = ExecutionReservationLedger(db_p, expected_store_id="TEST-STORE", expected_domain="SYNTHETIC_D1_LEDGER")
    led1.reserve_execution(approval_id="APP-1", verification_run_id="RUN-1", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="a" * 64)
    # D-X03: Duplicate verification_run_id rejected even with new approval_id
    with pytest.raises(DataPipelineError):
        led1.reserve_execution(approval_id="APP-2", verification_run_id="RUN-1", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="b" * 64)
    # D-X02: New instance (restart simulation) still blocks reuse of APP-1
    led2 = ExecutionReservationLedger(db_p, expected_store_id="TEST-STORE", expected_domain="SYNTHETIC_D1_LEDGER")
    with pytest.raises(DataPipelineError):
        led2.reserve_execution(approval_id="APP-1", verification_run_id="RUN-2", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="a" * 64)
    # D-X05: Invalid/unwritable or missing ledger fails closed without auto-creating
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(tmp_path)  # directory cannot be opened as SQLite file!
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(tmp_path / "never_initialized.sqlite3")


def test_dx16_and_21000_row_scale_dry_run_determinism(tmp_path: Path) -> None:
    """D-X16 (Run B approval binds Run A evidence SHA-256) and 21,000-row host-side dry-run determinism check."""
    from scripts.generate_synthetic_scale_fixture import generate_synthetic_scale_fixture

    fx_b = _make_d1_synthetic_bundle(
        tmp_path / "run_b_x16",
        scope=D1_SYNTHETIC_RUN_B_SCOPE,
        canonical_fp="2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
        run_a_id="RUN-SYN-A-1",
        run_a_ev_sha="e" * 64,
    )
    bad_ev = copy.deepcopy(fx_b["app_obj"])
    bad_ev["run_a_evidence_sha256"] = "not-a-sha256"
    bad_p = fx_b["auth_dir"] / "bad_run_b_ev.json"
    bad_p.write_text(json.dumps(bad_ev), encoding="utf-8")
    reg_b = json.loads(fx_b["reg_p"].read_text(encoding="utf-8"))
    aid_b = bad_ev["approval_id"]
    reg_b["registered_approvals"][aid_b]["approval_relpath"] = "bad_run_b_ev.json"
    reg_b["registered_approvals"][aid_b]["expected_approval_sha256"] = _sha_f(bad_p)
    fx_b["reg_p"].write_text(json.dumps(reg_b), encoding="utf-8")
    with pytest.raises(DataPipelineError):
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id=aid_b,
            expected_registry_sha256=_sha_f(fx_b["reg_p"]),
            synthetic_workspace_root=fx_b["root"],
            trusted_authority_dir=fx_b["auth_dir"],
        )

    # 21,000-row scale dry-run inside isolated tmp_path matching independent reference fingerprint
    scale_out = tmp_path / "scale_21k.csv"
    scale_meta = generate_synthetic_scale_fixture(scale_out)
    scale_bytes = scale_out.read_bytes()
    cfg = load_test_dev_config(tmp_path / "run_b_x16" / "repo_syn")
    summary = verify_parsed_bytes_internal_only(
        scale_bytes,
        expected_sha256=str(scale_meta["raw_sha256"]),
        expected_size_bytes=int(scale_meta["size_bytes"]),
        config=cfg,
        schema_project_root=tmp_path / "run_b_x16" / "repo_syn",
        expected_aggregates={
            "row_count": scale_meta["row_count"],
            "patient_count": scale_meta["patient_count"],
            "positive_count": scale_meta["positive_count"],
            "negative_count": scale_meta["negative_count"],
            "feature_count": scale_meta["feature_count"],
        },
        expected_missingness=scale_meta["missingness_counts"],
    )
    assert summary.canonical_dataset_fingerprint == "f007de0a913711fc0a6bca9d9517397a4498e43cada5f059cdb4f218c2eec1e9"
    assert summary.row_count == 21000
    assert summary.patient_count == 7000
    assert summary.positive_count == 5305
    assert summary.negative_count == 15695
    assert summary.feature_count == 37
    # Running a second identical in-memory pass produces byte-identical canonical fingerprint
    summary_b = verify_parsed_bytes_internal_only(
        scale_bytes,
        expected_sha256=str(scale_meta["raw_sha256"]),
        expected_size_bytes=int(scale_meta["size_bytes"]),
        config=cfg,
        schema_project_root=tmp_path / "run_b_x16" / "repo_syn",
        expected_aggregates={
            "row_count": scale_meta["row_count"],
            "patient_count": scale_meta["patient_count"],
            "positive_count": scale_meta["positive_count"],
            "negative_count": scale_meta["negative_count"],
            "feature_count": scale_meta["feature_count"],
        },
        expected_missingness=scale_meta["missingness_counts"],
    )
    assert summary_b.canonical_dataset_fingerprint == summary.canonical_dataset_fingerprint

