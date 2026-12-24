"""Stage 4.2.B.3 launcher identity binding probe T15 (M1-P4-025 end-to-end host launcher)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import CleanupState
from scripts import launch_development_verification as launcher
from tests.test_phase4_2b2_residual_remediation import _make_full_fixtures, _valid_output_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
SOURCES_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_sources.json"


def test_t15_launcher_passes_verified_identities_and_rejects_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    cid = "cid_t15_" + "0" * 56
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

    current_stdout: list[bytes] = [_valid_output_bytes()]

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
            return (0, current_stdout[0], b"")
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            return (0, b"", b"")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", b"")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_bounded)

    ok_res = launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert ok_res["collector_result"]["status"] == "PASS"
    assert ok_res["cleanup_verification"]["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value

    bad_fp_obj = copy.deepcopy(json.loads(_valid_output_bytes().decode("utf-8")))
    bad_fp_obj["fingerprint_verification"]["synthetic_canonical_fingerprint"] = "2" * 64
    current_stdout[0] = json.dumps(bad_fp_obj).encode("utf-8")
    with pytest.raises(DataPipelineError) as e_fp:
        launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert e_fp.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    bad_sha_obj = copy.deepcopy(json.loads(_valid_output_bytes().decode("utf-8")))
    bad_sha_obj["permitted_canary"]["raw_sha256"] = "1" * 64
    current_stdout[0] = json.dumps(bad_sha_obj).encode("utf-8")
    with pytest.raises(DataPipelineError) as e_raw:
        launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert e_raw.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
