"""Stage 4.2.B.1 M1-P4-012 tests: complete mount-source identity & cardinality (R09-R16)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import (
    validate_host_mount_source,
    verify_inspected_container_against_policy,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def _valid_inspect(policy: dict, mounts_list: list[dict], expected_img: str) -> dict:
    sec = policy["workload_security"]
    envs = [f"{k}={v}" for k, v in sec["base_image_env_defaults"].items()]
    envs += [f"{k}={v}" for k, v in sec["expected_env_values"].items()]
    return {
        "Id": "c" * 64,
        "Image": expected_img,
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
            "DeviceRequests": None,
            "RestartPolicy": {"Name": "no", "MaximumRetryCount": 0},
            "LogConfig": {"Type": "local", "Config": {}},
            "PidsLimit": 128,
            "Memory": 2147483648,
            "NanoCpus": 2000000000,
            "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=256m"},
        },
        "Mounts": mounts_list,
    }


def test_r09_to_r16_exact_mount_identity(tmp_path: Path) -> None:
    policy = _load_policy()
    expected_img = "sha256:" + "d" * 64

    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    dir_a.mkdir()
    dir_b.mkdir()
    file_a = dir_a / "synthetic_train.csv"
    file_b = dir_b / "synthetic_train.csv"
    file_a.write_bytes(b"col\n1\n")
    file_b.write_bytes(b"col\n2\n")

    spec_a = validate_host_mount_source(
        file_a,
        destination="/workspace/input/synthetic_train.csv",
        policy=policy,
        approved_root=dir_a,
        read_only=True,
    )

    mount_a = {
        "Type": "bind",
        "RW": False,
        "Propagation": "rprivate",
        "Source": str(spec_a.resolved_path),
        "Destination": "/workspace/input/synthetic_train.csv",
    }

    # R16: Exact approved mount inventory accepted (Windows path AND documented WSL desktop translated path)
    res_ok = verify_inspected_container_against_policy(
        _valid_inspect(policy, [mount_a], expected_img),
        policy=policy,
        expected_image_id=expected_img,
        expected_mounts=[spec_a],
    )
    assert res_ok["verified"] is True

    # R09: Same-basename source substitution (dir_b/synthetic_train.csv) rejected!
    mount_b = copy.deepcopy(mount_a)
    mount_b["Source"] = str(file_b.resolve())
    with pytest.raises(DataPipelineError) as e_r09:
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_b], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )
    assert e_r09.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R10: Unexpected additional mount rejected
    extra_mount = {"Type": "bind", "RW": False, "Propagation": "rprivate", "Source": str(file_b), "Destination": "/app/shadow"}
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_a, extra_mount], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )

    # R11: Missing required mount rejected
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )

    # R12: Duplicate destination rejected
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_a, copy.deepcopy(mount_a)], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a, spec_a],
        )

    # R13: Writable input mount rejected
    mount_rw = copy.deepcopy(mount_a)
    mount_rw["RW"] = True
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_rw], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )

    # R14: Incorrect translated host source / unsupported translation / shared propagation rejected
    mount_bad_tr = copy.deepcopy(mount_a)
    mount_bad_tr["Source"] = "/unapproved_prefix/dir_a/synthetic_train.csv"
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_bad_tr], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )
    mount_shared = copy.deepcopy(mount_a)
    mount_shared["Propagation"] = "rshared"
    with pytest.raises(DataPipelineError):
        verify_inspected_container_against_policy(
            _valid_inspect(policy, [mount_shared], expected_img),
            policy=policy, expected_image_id=expected_img, expected_mounts=[spec_a],
        )

    # R15: Directory substituted for file rejected
    with pytest.raises(DataPipelineError):
        validate_host_mount_source(
            dir_a, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=dir_a, read_only=True
        )
