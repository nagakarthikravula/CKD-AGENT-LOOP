"""Stage 4.2.B.1 M1-P4-016 tests: strict runtime policy & complete inspect comparison (R41-R48)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import (
    validate_host_mount_source,
    validate_runtime_policy,
    verify_inspected_container_against_policy,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def _full_valid_inspect(policy: dict, spec, img_id: str) -> dict:
    sec = policy["workload_security"]
    envs = [f"{k}={v}" for k, v in sec["base_image_env_defaults"].items()]
    envs += [f"{k}={v}" for k, v in sec["expected_env_values"].items()]
    return {
        "Id": "f" * 64,
        "Image": img_id,
        "Config": {
            "User": sec["user"],
            "WorkingDir": sec["working_dir"],
            "Entrypoint": sec["fixed_entrypoint"],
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
            {
                "Type": "bind",
                "RW": False,
                "Propagation": "rprivate",
                "Source": str(spec.resolved_path),
                "Destination": "/workspace/input/synthetic_train.csv",
            }
        ],
    }


def test_r41_to_r48_complete_runtime_policy_enforcement(tmp_path: Path) -> None:
    policy = _load_policy()
    validate_runtime_policy(policy)

    syn = tmp_path / "synthetic_train.csv"
    syn.write_bytes(b"col\n1\n")
    spec = validate_host_mount_source(syn, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=tmp_path)
    img_id = "sha256:" + "1" * 64

    # R48: Exact approved configuration accepted
    base_insp = _full_valid_inspect(policy, spec, img_id)
    assert verify_inspected_container_against_policy(base_insp, policy=policy, expected_image_id=img_id, expected_mounts=[spec])["verified"] is True

    mutations = [
        # R41: Unexpected command
        lambda i: i["Config"].__setitem__("Cmd", ["-c", "print(1)"]),
        # R42: Unexpected entrypoint / WorkingDir
        lambda i: i["Config"].__setitem__("Entrypoint", ["bash"]),
        lambda i: i["Config"].__setitem__("WorkingDir", "/tmp"),
        # R43: Unexpected environment value
        lambda i: i["Config"]["Env"].__setitem__(i["Config"]["Env"].index("PYTHONHASHSEED=0"), "PYTHONHASHSEED=123"),
        # R44: Unexpected environment variable
        lambda i: i["Config"]["Env"].append("UNAPPROVED_VAR=1"),
        # R45: Missing or contradictory tmpfs security flag
        lambda i: i["HostConfig"].__setitem__("Tmpfs", {"/tmp": "rw,nosuid,nodev,size=256m"}),
        lambda i: i["HostConfig"].__setitem__("Tmpfs", {"/tmp": "rw,exec,nosuid,nodev,size=256m"}),
        # R46: Unexpected or duplicate security option (seccomp=unconfined)
        lambda i: i["HostConfig"].__setitem__("SecurityOpt", ["no-new-privileges:true", "seccomp=unconfined"]),
        lambda i: i["HostConfig"].__setitem__("SecurityOpt", ["no-new-privileges:true", "no-new-privileges:true"]),
        # R47: DeviceRequests, Devices, LogConfig, PidMode, RestartPolicy
        lambda i: i["HostConfig"].__setitem__("DeviceRequests", [{"Count": -1}]),
        lambda i: i["HostConfig"].__setitem__("LogConfig", {"Type": "syslog"}),
        lambda i: i["HostConfig"].__setitem__("PidMode", "host"),
    ]
    for mut in mutations:
        bad = copy.deepcopy(base_insp)
        mut(bad)
        with pytest.raises(DataPipelineError) as exc_info:
            verify_inspected_container_against_policy(bad, policy=policy, expected_image_id=img_id, expected_mounts=[spec])
        assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Contradictory tmpfs or extra unknown field in policy JSON rejected
    bad_pol = copy.deepcopy(policy)
    bad_pol["workload_security"]["unknown_field"] = 1
    with pytest.raises(DataPipelineError):
        validate_runtime_policy(bad_pol)
