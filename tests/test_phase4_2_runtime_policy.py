"""Phase 4.2 Stage B runtime policy, Dockerfile, and build-context allowlist tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import validate_runtime_policy

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
ALLOWLIST_PATH = REPO_ROOT / "runtime" / "development" / "build_context_allowlist.json"
DOCKERFILE_PATH = REPO_ROOT / "runtime" / "development" / "Dockerfile"
PINNED_BASE_DIGEST = "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def test_real_stage42b_runtime_policy_is_valid() -> None:
    policy = _load_policy()
    validate_runtime_policy(policy)
    assert policy["actual_data_execution_enabled"] is False
    assert policy["base_image"]["digest"] == PINNED_BASE_DIGEST
    assert policy["workload_security"]["user"] == "10001:10001"
    assert policy["workload_security"]["network_mode"] == "none"
    assert policy["workload_security"]["read_only_rootfs"] is True
    assert policy["workload_security"]["cap_drop"] == ["ALL"]


def test_real_dockerfile_pins_immutable_digest_and_hardening() -> None:
    df_text = DOCKERFILE_PATH.read_text(encoding="utf-8")
    assert f"FROM {PINNED_BASE_DIGEST}" in df_text
    assert ":3.11.9-slim-bookworm" not in df_text.splitlines()[0]
    assert "--require-hashes" in df_text
    assert "--only-binary=:all:" in df_text
    assert "requirements-container-dev-lock.txt" in df_text
    assert "python -m pip check" in df_text
    assert "USER 10001:10001" in df_text
    assert "PYTHONNOUSERSITE=1" in df_text
    assert "PYTHONHASHSEED=0" in df_text
    assert 'ENTRYPOINT ["python", "/app/scripts/verify_development_runtime.py"]' in df_text


def test_real_build_context_allowlist_contains_no_patient_datasets_or_secrets() -> None:
    allowlist = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    files = allowlist["files"]
    assert len(files) == len(set(files))
    for rel in files:
        norm = rel.lower().replace("\\", "/")
        assert "data/datasets" not in norm
        assert "train.csv" not in norm
        assert "validation.csv" not in norm
        assert "optional_targets" not in norm
        assert ".git" not in norm
        assert ".venv" not in norm
        assert "restricted" not in norm
        assert (REPO_ROOT / rel).is_file(), f"Missing allowlisted file: {rel}"


@pytest.mark.parametrize(
    ("mutator", "expected_code"),
    [
        (lambda p: p.__setitem__("actual_data_execution_enabled", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["approved_engine"].__setitem__("context_name", "remote-prod"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["approved_engine"].__setitem__("endpoint", "tcp://10.0.0.5:2376"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["approved_engine"].__setitem__("os_type", "windows"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["base_image"].__setitem__("digest", "python:3.11.9-slim-bookworm"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("user", "0:0"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("read_only_rootfs", False), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("network_mode", "bridge"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("cap_drop", []), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("cap_add", ["NET_RAW"]), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("security_opt", []), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("privileged", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("host_pid", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("host_ipc", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("allow_docker_socket", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("restart_policy", "always"), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["workload_security"].__setitem__("pids_limit", True), DataErrorCode.DATA_ACCESS_CONTEXT_INVALID),
        (lambda p: p["workload_security"].__setitem__("tmpfs_mounts", {"/tmp": "rw,size=256m"}), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["mount_policy"].__setitem__("allow_directory_mounts", True), DataErrorCode.DATA_ACCESS_DENIED),
        (lambda p: p["mount_policy"].__setitem__("allow_writable_host_mounts", True), DataErrorCode.DATA_ACCESS_DENIED),
    ],
)
def test_runtime_policy_rejects_weakened_controls(mutator, expected_code: DataErrorCode) -> None:
    policy = copy.deepcopy(_load_policy())
    mutator(policy)
    with pytest.raises(DataPipelineError) as exc_info:
        validate_runtime_policy(policy)
    assert exc_info.value.code == expected_code
