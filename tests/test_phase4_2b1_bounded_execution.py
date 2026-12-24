"""Stage 4.2.B.1 M1-P4-015 tests: bounded streaming collection, timeouts & R36/R37/R39/R40 behaviors."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import CleanupState
from scripts import launch_development_verification as launcher
from tests.test_phase4_2b2_residual_remediation import _make_full_fixtures, _valid_output_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
SOURCES_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_sources.json"


def _setup_mocked_launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start_resp_fn):
    fx = _make_full_fixtures(tmp_path)
    monkeypatch.setattr(launcher, "FIXED_POLICY_PATH", fx["pol_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_APPROVAL_PATH", fx["app_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_SOURCE_INVENTORY_PATH", fx["src_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_BUILD_MANIFEST_PATH", fx["man_p"])  # type: ignore[arg-type]
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)

    pol_obj = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    src_obj = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    syn_sha = next(s["expected_sha256"] for s in src_obj["sources"] if s["role"] == "synthetic_input")
    sec = pol_obj["workload_security"]
    envs = [f"{k}={v}" for k, v in sec["base_image_env_defaults"].items()] + [
        "PYTHONNOUSERSITE=1", "PYTHONDONTWRITEBYTECODE=1", "PYTHONHASHSEED=0",
        "CKD_RUNTIME_MODE=synthetic_container_verify", f"CKD_EXPECTED_SYNTHETIC_SHA256={syn_sha}",
    ]
    mounts_insp = [
        {"Type": "bind", "RW": False, "Propagation": "rprivate", "Source": str((REPO_ROOT / s["relative_path"]).resolve()), "Destination": s["destination"]}
        for s in src_obj["sources"]
    ]
    cid = "cid_r36_40_" + "a" * 53
    insp_obj = {
        "Id": cid, "Image": fx["img_id"],
        "Config": {"User": sec["user"], "WorkingDir": "/app", "Entrypoint": sec["fixed_entrypoint"], "Cmd": None, "Env": envs},
        "HostConfig": {
            "Privileged": False, "ReadonlyRootfs": True, "NetworkMode": "none", "CapDrop": ["ALL"], "CapAdd": [],
            "SecurityOpt": ["no-new-privileges:true"], "PidMode": "", "IpcMode": "private",
            "Devices": [], "DeviceRequests": [], "RestartPolicy": {"Name": "no", "MaximumRetryCount": 0},
            "LogConfig": {"Type": "local", "Config": {}}, "PidsLimit": 128, "Memory": 2147483648,
            "NanoCpus": 2000000000, "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=256m"},
        },
        "Mounts": mounts_insp,
    }
    cleanup_cmds: list[list[str]] = []

    def fake_bounded(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"desktop-linux\n", b"")
        if cmd[:3] == ["docker", "context", "inspect"]:
            return (0, json.dumps([{"Endpoints": {"docker": {"Host": "npipe:////./pipe/dockerDesktopLinuxEngine"}}}]).encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == fx["img_id"]:
            return (0, json.dumps([{"Id": fx["img_id"]}]).encode(), b"")
        if cmd[:2] == ["docker", "create"]:
            return (0, (cid + "\n").encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == cid:
            return (0, json.dumps([insp_obj]).encode(), b"")
        if cmd[:2] == ["docker", "start"]:
            return start_resp_fn(cmd)
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            cleanup_cmds.append(cmd)
            return (0, b"", b"")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", b"")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_bounded)
    return cid, cleanup_cmds


def test_r33_to_r40_bounded_subprocess_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    # R33: Oversized stdout rejected during streaming collection
    with pytest.raises(DataPipelineError) as e_r33:
        launcher.run_bounded_subprocess(
            [sys.executable, "-c", "import sys; sys.stdout.write('A' * 70000); sys.stdout.flush()"],
            max_stdout_bytes=65536,
            timeout_seconds=10.0,
        )
    assert e_r33.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE

    # R34: Oversized stderr rejected during collection
    with pytest.raises(DataPipelineError) as e_r34:
        launcher.run_bounded_subprocess(
            [sys.executable, "-c", "import sys; sys.stderr.write('E' * 9000); sys.stderr.flush()"],
            max_stderr_bytes=8192,
            timeout_seconds=10.0,
        )
    assert e_r34.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE

    # R35: Execution timeout enforced
    with pytest.raises(DataPipelineError) as e_r35:
        launcher.run_bounded_subprocess(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout_seconds=0.25,
        )
    assert e_r35.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R38: Concurrent stdout/stderr draining without deadlock (-I isolates host env warnings without suppressing child stderr)
    rc, out_b, err_b = launcher.run_bounded_subprocess(
        [sys.executable, "-I", "-c", "import sys; sys.stdout.write('ok'); sys.stderr.write('')"],
        max_stdout_bytes=65536,
        max_stderr_bytes=8192,
        timeout_seconds=10.0,
    )
    assert rc == 0 and out_b == b"ok" and err_b == b""


def test_r36_nonzero_exit_with_valid_json_rejected_and_r39_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dedicated R36 + R39 verification: nonzero exit with PASS JSON rejected and container cleaned."""
    cid, cleanup_cmds = _setup_mocked_launcher(
        tmp_path, monkeypatch, lambda _c: (2, _valid_output_bytes(), b"")
    )
    with pytest.raises(DataPipelineError) as exc_info:
        launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert any(cmd[:2] == ["docker", "rm"] and cmd[3] == cid for cmd in cleanup_cmds)


def test_r37_incomplete_output_rejected_and_r39_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dedicated R37 verification: truncated/incomplete JSON rejected and container cleaned."""
    cid, cleanup_cmds = _setup_mocked_launcher(
        tmp_path, monkeypatch, lambda _c: (0, b'{"status":"PASS","runtime_mode":', b"")
    )
    with pytest.raises(DataPipelineError) as exc_info:
        launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert exc_info.value.code == DataErrorCode.DATA_CONTEXT_INVALID
    assert any(cmd[:2] == ["docker", "rm"] and cmd[3] == cid for cmd in cleanup_cmds)


def test_r40_bounded_complete_execution_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dedicated R40 verification: bounded successful execution accepted with REMOVED_VERIFIED cleanup."""
    _cid, _cmds = _setup_mocked_launcher(
        tmp_path, monkeypatch, lambda _c: (0, _valid_output_bytes(), b"")
    )
    res = launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert res["container_exit_code"] == 0
    assert res["collector_result"]["status"] == "PASS"
    assert res["cleanup_verification"]["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value
