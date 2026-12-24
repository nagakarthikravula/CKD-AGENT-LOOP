"""Phase 4.2 Stage B 42-probe adversarial test suite (B-C01 through B-C42)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_access import (
    AccessMode,
    AuthorityProvenance,
    DevelopmentAccessContext,
    OSIsolationStatus,
    OSIsolationVerificationState,
    issue_authorized_v2_access_context,
    verify_development_os_isolation,
)
from ml.data_context import DatasetContext
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import load_development_data
from ml.runtime_boundary import (
    execute_restricted_synthetic_snapshot_ingestion,
    parse_and_validate_collector_output,
    validate_host_mount_source,
    validate_runtime_policy,
    verify_inspected_container_against_policy,
)
from scripts.launch_development_verification import (
    run_restricted_synthetic_verification,
    verify_approved_local_docker_engine,
)
from scripts.prepare_development_build_context import prepare_build_context
from scripts.verify_development_dataset import main as dataset_cli_main
from scripts.verify_development_runtime import main as runtime_cli_main
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows, load_test_dev_config, rows_to_csv_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
REAL_SCHEMA_DIR = REPO_ROOT / "data" / "schema"
REAL_CFG_PATH = REPO_ROOT / "configs" / "ml" / "development.yaml"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def _base_inspect(tmp_path: Path) -> tuple[dict, list[tuple[Path, str]]]:
    syn = tmp_path / "synthetic_train.csv"
    mounts = [(syn, "/workspace/input/synthetic_train.csv")]
    insp = {
        "Id": "d" * 64,
        "Image": "sha256:" + "e" * 64,
        "Config": {
            "User": "10001:10001",
            "Entrypoint": ["python", "/app/scripts/verify_development_runtime.py"],
            "Env": ["PYTHONNOUSERSITE=1", "PYTHONDONTWRITEBYTECODE=1", "PYTHONHASHSEED=0"],
        },
        "HostConfig": {
            "Privileged": False,
            "ReadonlyRootfs": True,
            "NetworkMode": "none",
            "CapDrop": ["ALL"],
            "CapAdd": [],
            "SecurityOpt": ["no-new-privileges:true"],
            "PidMode": "",
            "IpcMode": "private",
            "Devices": [],
            "RestartPolicy": {"Name": "no"},
            "PidsLimit": 128,
            "Memory": 2147483648,
            "NanoCpus": 2000000000,
        },
        "Mounts": [{"Type": "bind", "RW": False, "Source": str(syn), "Destination": "/workspace/input/synthetic_train.csv"}],
    }
    return insp, mounts


def _valid_collector_json() -> dict:
    return {
        "status": "PASS",
        "runtime_mode": "synthetic_container_verify",
        "effective_runtime": {"passed": True, "uid": 10001},
        "permitted_canary": {"passed": True},
        "forbidden_canary": {"passed": True},
        "synthetic_ingestion": {"passed": True, "source_category": "SYNTHETIC_FIXTURE"},
        "fingerprint_verification": {
            "passed": True,
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
        },
    }


@pytest.mark.parametrize(
    "probe_id",
    [f"B-C{idx:02d}" for idx in range(1, 43)],
)
def test_stage42b_adversarial_probe_b_c01_to_b_c42(
    probe_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Execute each Stage 4.2.B adversarial probe B-C01..B-C42 with fail-closed assertion."""
    policy = _load_policy()
    insp, mounts = _base_inspect(tmp_path)
    expected_img = "sha256:" + "e" * 64
    syn_file = tmp_path / "synthetic_train.csv"
    syn_file.write_text("a\n1\n", encoding="utf-8")

    # Engine / Policy / Base Image probes (B-C01..B-C07)
    if probe_id == "B-C01":
        monkeypatch.setenv("DOCKER_HOST", "tcp://10.0.0.10:2376")
        with pytest.raises(DataPipelineError):
            verify_approved_local_docker_engine(policy)
        return
    if probe_id == "B-C02":
        monkeypatch.setenv("DOCKER_CONTEXT", "default")
        with pytest.raises(DataPipelineError):
            verify_approved_local_docker_engine(policy)
        return
    if probe_id == "B-C03":
        policy["approved_engine"]["context_name"] = "remote-host"
        with pytest.raises(DataPipelineError):
            validate_runtime_policy(policy)
        return
    if probe_id == "B-C04":
        policy["approved_engine"]["endpoint"] = "tcp://127.0.0.1:2375"
        with pytest.raises(DataPipelineError):
            validate_runtime_policy(policy)
        return
    if probe_id == "B-C05":
        policy["base_image"]["digest"] = "python:3.11.9-slim-bookworm"
        with pytest.raises(DataPipelineError):
            validate_runtime_policy(policy)
        return
    if probe_id == "B-C06":
        insp["Image"] = "sha256:" + "9" * 64
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C07":
        policy["approved_engine"]["os_type"] = "windows"
        with pytest.raises(DataPipelineError):
            validate_runtime_policy(policy)
        return

    # Container Privilege & Escape probes (B-C08..B-C15)
    if probe_id == "B-C08":
        insp["Config"]["User"] = "0:0"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C09":
        insp["HostConfig"]["Privileged"] = True
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C10":
        insp["HostConfig"]["NetworkMode"] = "bridge"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C11":
        insp["HostConfig"]["ReadonlyRootfs"] = False
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C12":
        insp["HostConfig"]["CapAdd"] = ["SYS_PTRACE"]
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C13":
        insp["HostConfig"]["SecurityOpt"] = []
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C14":
        insp["HostConfig"]["PidMode"] = "host"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C15":
        insp["HostConfig"]["IpcMode"] = "host"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return

    # Mount & Filesystem Boundary probes (B-C16..B-C25)
    if probe_id == "B-C16":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(syn_file, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=False)
        return
    if probe_id == "B-C17":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(tmp_path, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C18":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(Path("E:/"), destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C19":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(Path(r"E:\CKD_AGENT_LOOP\data\datasets\train.csv"), destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C20":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(tmp_path / "validation.csv", destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C21":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(tmp_path / "train_optional_targets.csv", destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C22":
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(tmp_path / "validation_optional_targets.csv", destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C23":
        class _ReparseStat:
            st_mode = stat.S_IFREG
            st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        monkeypatch.setattr("ml.runtime_boundary.os.lstat", lambda _p: _ReparseStat())
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(syn_file, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True)
        return
    if probe_id == "B-C24":
        insp["Mounts"][0]["Source"] = "/var/run/docker.sock"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C25":
        insp["Mounts"][0]["Type"] = "volume"
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return

    # Build Context & Output Collector Boundary probes (B-C26..B-C33)
    if probe_id == "B-C26":
        repo = tmp_path / "r"
        (repo / "data" / "datasets").mkdir(parents=True)
        (repo / "runtime" / "development").mkdir(parents=True)
        (repo / "data" / "datasets" / "train.csv").write_text("x", encoding="utf-8")
        (repo / "runtime" / "development" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
        (repo / "ml").mkdir()
        (repo / "ml" / "__init__.py").write_text("", encoding="utf-8")
        (repo / "runtime" / "development" / "build_context_allowlist.json").write_text(
            json.dumps({"allowlist_version": "4.2.0", "files": ["ml/__init__.py"]}), encoding="utf-8"
        )
        out = tmp_path / "ctx"
        prepare_build_context(project_root=repo, output_dir=out)
        assert not (out / "data" / "datasets" / "train.csv").exists()
        return
    if probe_id == "B-C27":
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output(json.dumps(_valid_collector_json()), stderr_text="leaked stderr")
        return
    if probe_id == "B-C28":
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output('{"status":"PASS","k":"' + ("z" * 70000) + '"}')
        return
    if probe_id == "B-C29":
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output('{"status":"PASS","status":"FAIL"}')
        return
    if probe_id == "B-C30":
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output('{"status":"FAIL","patient_id":"PAT-001"}')
        return
    if probe_id == "B-C31":
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output('{"status":"FAIL","val":NaN}')
        return
    if probe_id == "B-C32":
        bad = _valid_collector_json()
        bad["message"] = "bad\x00ctrl"
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output(json.dumps(bad))
        return
    if probe_id == "B-C33":
        bad = _valid_collector_json()
        bad["fingerprint_verification"]["actual_v2_fingerprint_status"] = "VERIFIED"
        with pytest.raises(DataPipelineError):
            parse_and_validate_collector_output(json.dumps(bad))
        return

    # Authority, Trusted Ingestion & Provenance probes (B-C34..B-C42)
    if probe_id == "B-C34":
        monkeypatch.setenv("CKD_RUNTIME_MODE", "actual_v2")
        rc = runtime_cli_main([])
        captured = json.loads(capsys.readouterr().out)
        assert rc == 1 and captured["error_code"] == DataErrorCode.DATA_ACCESS_DENIED.value
        return
    if probe_id == "B-C35":
        with pytest.raises(DataPipelineError):
            run_restricted_synthetic_verification(
                policy_path=POLICY_PATH,
                image_ref="ckd-m1-dev-runtime:stage4_2b1",
                synthetic_input_file=syn_file,
                approved_synthetic_root=tmp_path,
                expected_synthetic_sha256="0" * 64,
                schema_dir=REAL_SCHEMA_DIR,
                config_file=REAL_CFG_PATH,
                mode="actual_v2",
            )
        return
    if probe_id == "B-C36":
        policy["actual_data_execution_enabled"] = True
        with pytest.raises(DataPipelineError):
            validate_runtime_policy(policy)
        return
    if probe_id == "B-C37":
        cfg = load_test_dev_config(tmp_path)
        with pytest.raises(DataPipelineError):
            issue_authorized_v2_access_context(cfg, project_root=tmp_path)
        return
    if probe_id == "B-C38":
        assert dataset_cli_main(["--mode", "real"]) == 1
        return
    if probe_id == "B-C39":
        iso = verify_development_os_isolation(tmp_path)
        assert iso.isolated is False and iso.actual_data_authorized is False
        with pytest.raises(DataPipelineError):
            OSIsolationStatus(
                isolated=True,
                verification_state=OSIsolationVerificationState.VERIFIED_ISOLATED,
                actual_data_authorized=True,
                verified_evidence_present=True,
                layout_prohibited_siblings_absent=True,
                os_user="root",
                isolation_mechanism="DOCKER",
                prohibited_siblings_present=(),
                acl_summary="fake",
            )
        return
    if probe_id == "B-C40":
        header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
        raw = rows_to_csv_bytes(header, rows)
        cfg = load_test_dev_config(tmp_path)
        from ml.runtime_boundary import ingest_verified_synthetic_bytes

        with pytest.raises(DataPipelineError) as e_arb:
            execute_restricted_synthetic_snapshot_ingestion(input_path=tmp_path / "synthetic_train.csv")
        assert e_arb.value.code == DataErrorCode.DATA_ACCESS_DENIED
        with pytest.raises(DataPipelineError) as e_sha:
            ingest_verified_synthetic_bytes(
                raw,
                expected_synthetic_sha256="f" * 64,
                config=cfg,
                project_root=REPO_ROOT,
            )
        assert e_sha.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
        return
    if probe_id == "B-C41":
        insp["Config"]["Env"].append("LD_PRELOAD=/tmp/evil.so")
        with pytest.raises(DataPipelineError):
            verify_inspected_container_against_policy(insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts)
        return
    if probe_id == "B-C42":
        header, rows = build_synthetic_rows(num_patients=3, months=(0, 6, 12))
        _, base_ctx = load_synthetic_from_rows(tmp_path, header, rows)
        with pytest.raises(DataPipelineError):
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
                _X=base_ctx.X,
                _y=base_ctx.y,
                _groups=base_ctx.groups,
                _metadata=base_ctx.metadata,
                source_category="ACTUAL_V2_DEVELOPMENT",
                actual_v2_fingerprint_status="ESTABLISHED",
                actual_release_verification="VERIFIED",
                actual_data_authorization="ESTABLISHED",
                production_lineage_eligible=True,
            )
        return
    raise AssertionError(f"Unhandled probe_id {probe_id}")
