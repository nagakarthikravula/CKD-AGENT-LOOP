"""Phase 4.2 Stage B host launcher, docker inspect policy matcher, and bounded collector tests (Stage 4.2.B.1 updated)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import (
    parse_and_validate_collector_output,
    verify_inspected_container_against_policy,
)
from scripts import launch_development_verification as launcher
from scripts.launch_development_verification import (
    run_restricted_synthetic_verification,
    verify_approved_local_docker_engine,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def _make_valid_inspect(policy: dict, expected_mounts: list[tuple[Path, str]]) -> dict:
    sec = policy["workload_security"]
    envs = [f"{k}={v}" for k, v in sec["base_image_env_defaults"].items()]
    envs += [
        "PYTHONNOUSERSITE=1",
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONHASHSEED=0",
        "CKD_RUNTIME_MODE=synthetic_container_verify",
        f"CKD_EXPECTED_SYNTHETIC_SHA256={'0' * 64}",
    ]
    return {
        "Id": "a" * 64,
        "Image": "sha256:" + "b" * 64,
        "Config": {
            "User": "10001:10001",
            "WorkingDir": "/app",
            "Entrypoint": ["python", "/app/scripts/verify_development_runtime.py"],
            "Cmd": None,
            "Env": envs,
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
            "DeviceRequests": [],
            "RestartPolicy": {"Name": "no", "MaximumRetryCount": 0},
            "LogConfig": {"Type": "local", "Config": {}},
            "PidsLimit": 128,
            "Memory": 2147483648,
            "NanoCpus": 2000000000,
            "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=256m"},
        },
        "Mounts": [
            {"Type": "bind", "RW": False, "Propagation": "rprivate", "Source": str(src), "Destination": dst}
            for src, dst in expected_mounts
        ],
    }


def _valid_collector_payload() -> dict:
    return {
        "status": "PASS",
        "runtime_mode": "synthetic_container_verify",
        "effective_runtime": {
            "passed": True,
            "uid": 10001,
            "gid": 10001,
            "cap_eff": "0000000000000000",
            "no_new_privs": "1",
            "seccomp": "2",
            "root_write_denied": True,
            "root_mount_readonly": True,
            "input_write_denied": True,
            "input_mount_readonly": True,
            "tmp_writable": True,
            "tmpfs_mounted": True,
            "tmpfs_noexec_verified": True,
            "tmpfs_nosuid_verified": True,
            "tmpfs_nodev_verified": True,
            "network_isolated_local": True,
            "local_net_interfaces": ["lo"],
            "non_loopback_interfaces_absent": True,
            "docker_socket_absent": True,
            "cgroup_version": "v2",
            "pids_limit_observed": 128,
            "memory_limit_observed_bytes": 2147483648,
            "cpu_quota_observed": "200000 100000",
        },
        "permitted_canary": {"passed": True, "byte_verified": True, "raw_sha256": "a" * 64},
        "forbidden_canary": {"passed": True, "checked_paths_count": 7},
        "synthetic_ingestion": {
            "passed": True,
            "row_count": 9,
            "patient_count": 3,
            "positive_count": 5,
            "negative_count": 4,
            "feature_count": 37,
            "source_category": "SYNTHETIC_FIXTURE",
            "production_lineage_eligible": False,
        },
        "fingerprint_verification": {
            "passed": True,
            "protocol": "m1-dataset-fingerprint-v1",
            "synthetic_canonical_fingerprint": "f" * 64,
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
        },
    }


def test_launcher_blocks_env_override_and_unapproved_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    policy = _load_policy()
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:2375")
    with pytest.raises(DataPipelineError) as exc_info:
        verify_approved_local_docker_engine(policy)
    assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED
    monkeypatch.delenv("DOCKER_HOST")

    monkeypatch.setenv("DOCKER_CONTEXT", "default")
    with pytest.raises(DataPipelineError) as exc_info2:
        verify_approved_local_docker_engine(policy)
    assert exc_info2.value.code == DataErrorCode.DATA_ACCESS_DENIED
    monkeypatch.delenv("DOCKER_CONTEXT")

    def fake_bounded(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"remote-cloud\n", b"")
        return (1, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_bounded)
    with pytest.raises(DataPipelineError) as exc_info3:
        verify_approved_local_docker_engine(policy)
    assert exc_info3.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_launcher_rejects_actual_data_mode_before_docker_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def fail_if_called(*_a, **_kw):
        nonlocal called
        called = True
        raise AssertionError("Docker must not be called for non-synthetic mode")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fail_if_called)
    with pytest.raises(DataPipelineError) as exc_info:
        run_restricted_synthetic_verification(
            synthetic_input_file=tmp_path / "syn.csv",
            approved_synthetic_root=tmp_path,
            expected_synthetic_sha256="0" * 64,
            schema_dir=tmp_path,
            config_file=tmp_path / "dev.yaml",
            mode="real",
        )
    assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert called is False


def test_inspect_verification_passes_exact_policy_and_rejects_deviations(tmp_path: Path) -> None:
    policy = _load_policy()
    syn = tmp_path / "synthetic_train.csv"
    mounts = [(syn.resolve(), "/workspace/input/synthetic_train.csv")]
    expected_img = "sha256:" + "b" * 64
    base_insp = _make_valid_inspect(policy, mounts)

    summary = verify_inspected_container_against_policy(
        base_insp, policy=policy, expected_image_id=expected_img, expected_mounts=mounts
    )
    assert summary["verified"] is True
    assert summary["network_mode"] == "none"

    mutations = [
        lambda i: i.__setitem__("Image", "sha256:" + "c" * 64),
        lambda i: i["Config"].__setitem__("User", "0:0"),
        lambda i: i["Config"].__setitem__("Entrypoint", ["sh"]),
        lambda i: i["Config"]["Env"].append("AWS_SECRET_ACCESS_KEY=leak"),
        lambda i: i["HostConfig"].__setitem__("Privileged", True),
        lambda i: i["HostConfig"].__setitem__("ReadonlyRootfs", False),
        lambda i: i["HostConfig"].__setitem__("NetworkMode", "bridge"),
        lambda i: i["HostConfig"].__setitem__("CapDrop", []),
        lambda i: i["HostConfig"].__setitem__("CapAdd", ["SYS_ADMIN"]),
        lambda i: i["HostConfig"].__setitem__("SecurityOpt", []),
        lambda i: i["HostConfig"].__setitem__("PidMode", "host"),
        lambda i: i["HostConfig"].__setitem__("IpcMode", "host"),
        lambda i: i["HostConfig"].__setitem__("Devices", [{"PathOnHost": "/dev/sda"}]),
        lambda i: i["HostConfig"].__setitem__("RestartPolicy", {"Name": "always"}),
        lambda i: i["HostConfig"].__setitem__("Memory", 999999),
        lambda i: i["Mounts"][0].__setitem__("RW", True),
        lambda i: i["Mounts"][0].__setitem__("Type", "volume"),
        lambda i: i["Mounts"][0].__setitem__("Source", "/var/run/docker.sock"),
        lambda i: i["Mounts"].append({"Type": "bind", "RW": False, "Propagation": "rprivate", "Source": "/etc/passwd", "Destination": "/extra"}),
    ]
    for mut in mutations:
        bad = copy.deepcopy(base_insp)
        mut(bad)
        with pytest.raises(DataPipelineError) as exc_info:
            verify_inspected_container_against_policy(
                bad, policy=policy, expected_image_id=expected_img, expected_mounts=mounts
            )
        assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED


def test_collector_accepts_valid_payload_and_rejects_malicious_stdout() -> None:
    valid_text = json.dumps(_valid_collector_payload())
    parsed = parse_and_validate_collector_output(
        valid_text,
        expected_aggregates={"row_count": 9, "patient_count": 3, "positive_count": 5, "negative_count": 4, "feature_count": 37},
        expected_canonical_fingerprint="f" * 64,
        expected_raw_sha256="a" * 64,
        expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
    )
    assert parsed["status"] == "PASS"

    with pytest.raises(DataPipelineError) as e_stderr:
        parse_and_validate_collector_output(valid_text, stderr_text="warning: unexpected")
    assert e_stderr.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as e_big:
        parse_and_validate_collector_output('{"a":"' + ("x" * 70000) + '"}')
    assert e_big.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE

    with pytest.raises(DataPipelineError) as e_dup:
        parse_and_validate_collector_output('{"status":"PASS","status":"FAIL"}')
    assert e_dup.value.code == DataErrorCode.DATA_CSV_INVALID

    with pytest.raises(DataPipelineError) as e_leak:
        parse_and_validate_collector_output('{"status":"FAIL","runtime_mode":"blocked","error_code":"E","message":"bad","patient_id":"PAT-001"}')
    assert e_leak.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output('{"status":"FAIL","runtime_mode":"blocked","error_code":"E","message":"x","val":NaN}')
    with pytest.raises(DataPipelineError):
        bad_fp = _valid_collector_payload()
        bad_fp["fingerprint_verification"]["actual_v2_fingerprint_status"] = "VERIFIED"
        parse_and_validate_collector_output(json.dumps(bad_fp))
