"""Stage 4.2.B.2 focused residual remediation tests for M1-P4-019..023 (S01-S25)."""

from __future__ import annotations

import builtins
import copy
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from unittest import mock

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import (
    CleanupState,
    load_and_verify_approved_execution_record,
    parse_and_validate_collector_output,
    revalidate_mount_spec,
    validate_host_mount_source,
)
from scripts import launch_development_verification as launcher

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
SOURCES_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_sources.json"


def _make_full_fixtures(tmp_path: Path) -> dict[str, Path | str]:
    pol_bytes = POLICY_PATH.read_bytes()
    pol_sha = hashlib.sha256(pol_bytes).hexdigest()
    rt_sha = hashlib.sha256((REPO_ROOT / "requirements-container-lock.txt").read_bytes()).hexdigest()
    dev_sha = hashlib.sha256((REPO_ROOT / "requirements-container-dev-lock.txt").read_bytes()).hexdigest()
    src_bytes = SOURCES_PATH.read_bytes()
    src_sha = hashlib.sha256(src_bytes).hexdigest()

    man_obj = {
        "allowlist_version": "4.2.0",
        "payload_count": 1,
        "prohibited_datasets_included": False,
        "git_metadata_included": False,
        "payloads": [],
    }
    man_p = tmp_path / "approved_build_context_manifest.json"
    man_p.write_text(json.dumps(man_obj), encoding="utf-8")
    man_sha = hashlib.sha256(man_p.read_bytes()).hexdigest()

    src_p = tmp_path / "approved_synthetic_sources.json"
    src_p.write_bytes(src_bytes)

    pol_p = tmp_path / "runtime_policy.json"
    pol_p.write_bytes(pol_bytes)

    img_id = "sha256:" + "a" * 64
    app_obj = {
        "record_version": "4.2.3",
        "assignment_id": "M1-A09-ADD-04",
        "execution_scope": "STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        "lifecycle_status": "ACTIVE",
        "superseded": False,
        "actual_data_execution_enabled": False,
        "approved_image_tag": "ckd-m1-dev-runtime:stage4_2b3",
        "approved_image_id": img_id,
        "base_image_digest": "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317",
        "runtime_policy_relpath": "runtime/development/runtime_policy.json",
        "runtime_policy_sha256": pol_sha,
        "build_context_manifest_sha256": man_sha,
        "source_inventory_relpath": "runtime/development/approved_synthetic_sources.json",
        "approved_source_inventory_sha256": src_sha,
        "entrypoint": ["python", "/app/scripts/verify_development_runtime.py"],
        "command": [],
        "runtime_lockfile_sha256": rt_sha,
        "dev_lockfile_sha256": dev_sha,
    }
    app_p = tmp_path / "approved_synthetic_execution.json"
    app_p.write_text(json.dumps(app_obj), encoding="utf-8")

    return {
        "pol_p": pol_p,
        "app_p": app_p,
        "src_p": src_p,
        "man_p": man_p,
        "img_id": img_id,
        "app_obj": json.dumps(app_obj),
        "man_obj": json.dumps(man_obj),
    }


def _valid_output_bytes() -> bytes:
    src_obj = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    agg = src_obj["expected_aggregates"]
    syn_sha = next(s["expected_sha256"] for s in src_obj["sources"] if s["role"] == "synthetic_input")
    return json.dumps({
        "status": "PASS",
        "runtime_mode": "synthetic_container_verify",
        "effective_runtime": {
            "passed": True, "uid": 10001, "gid": 10001, "cap_eff": "0000000000000000",
            "no_new_privs": "1", "seccomp": "2", "root_write_denied": True, "root_mount_readonly": True,
            "input_write_denied": True, "input_mount_readonly": True, "tmp_writable": True,
            "tmpfs_mounted": True, "tmpfs_noexec_verified": True, "tmpfs_nosuid_verified": True,
            "tmpfs_nodev_verified": True, "network_isolated_local": True, "local_net_interfaces": ["lo"],
            "non_loopback_interfaces_absent": True, "docker_socket_absent": True,
            "cgroup_version": "v2", "pids_limit_observed": 128,
            "memory_limit_observed_bytes": 2147483648, "cpu_quota_observed": "200000 100000",
        },
        "permitted_canary": {"passed": True, "byte_verified": True, "raw_sha256": syn_sha},
        "forbidden_canary": {"passed": True, "checked_paths_count": 7},
        "synthetic_ingestion": {
            "passed": True,
            "row_count": agg["row_count"],
            "patient_count": agg["patient_count"],
            "positive_count": agg["positive_count"],
            "negative_count": agg["negative_count"],
            "feature_count": 37,
            "source_category": "SYNTHETIC_FIXTURE",
            "production_lineage_eligible": False,
        },
        "fingerprint_verification": {
            "passed": True,
            "protocol": "m1-dataset-fingerprint-v1",
            "synthetic_canonical_fingerprint": src_obj["expected_canonical_fingerprint"],
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
        },
    }).encode("utf-8")


# ---------------------------------------------------------------------------
# P4-019 (S01-S05): Trusted synthetic source authorization
# ---------------------------------------------------------------------------

def test_s01_to_s05_source_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fx = _make_full_fixtures(tmp_path)
    unapproved = tmp_path / "unapproved"
    unapproved.mkdir()
    arb = unapproved / "synthetic_train.csv"
    arb.write_bytes(b"col\n1\n")
    arb_sha = hashlib.sha256(b"col\n1\n").hexdigest()

    opened: list[str] = []
    orig_os_open = os.open

    def spy_open(p, flags, *a, **kw):
        opened.append(str(p))
        return orig_os_open(p, flags, *a, **kw)

    monkeypatch.setattr(os, "open", spy_open)

    # S01: Caller-selected unapproved synthetic_input_file rejected BEFORE opening
    with pytest.raises(DataPipelineError) as e_s01:
        launcher.run_restricted_synthetic_verification(synthetic_input_file=arb)
    assert e_s01.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert str(arb) not in opened

    # S02: Caller-selected root rejected BEFORE opening
    with pytest.raises(DataPipelineError) as e_s02:
        launcher.run_restricted_synthetic_verification(approved_synthetic_root=unapproved)
    assert e_s02.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S03: Caller-selected checksum rejected; unknown fixture_id rejected
    with pytest.raises(DataPipelineError) as e_s03a:
        launcher.run_restricted_synthetic_verification(expected_synthetic_sha256=arb_sha)
    assert e_s03a.value.code == DataErrorCode.DATA_ACCESS_DENIED

    monkeypatch.setattr(launcher, "FIXED_POLICY_PATH", fx["pol_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_APPROVAL_PATH", fx["app_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_SOURCE_INVENTORY_PATH", fx["src_p"])  # type: ignore[arg-type]
    monkeypatch.setattr(launcher, "FIXED_BUILD_MANIFEST_PATH", fx["man_p"])  # type: ignore[arg-type]

    with pytest.raises(DataPipelineError) as e_s03b:
        launcher.run_restricted_synthetic_verification(fixture_id="unknown-caller-fixture")
    assert e_s03b.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # S04: Modified/substituted source inventory rejected via approval hash mismatch
    bad_src = copy.deepcopy(json.loads(SOURCES_PATH.read_text(encoding="utf-8")))
    bad_src["expected_aggregates"]["row_count"] = 999
    Path(fx["src_p"]).write_text(json.dumps(bad_src), encoding="utf-8")
    with pytest.raises(DataPipelineError) as e_s04:
        launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert e_s04.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S05: Restore approved inventory & run full mocked launcher with positive cleanup -> PASS
    Path(fx["src_p"]).write_bytes(SOURCES_PATH.read_bytes())
    monkeypatch.undo()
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
    cid_full = "cid_s05_" + "0" * 56
    insp_obj = {
        "Id": cid_full, "Image": fx["img_id"],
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

    def fake_bounded_s05(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"desktop-linux\n", b"")
        if cmd[:3] == ["docker", "context", "inspect"]:
            return (0, json.dumps([{"Endpoints": {"docker": {"Host": "npipe:////./pipe/dockerDesktopLinuxEngine"}}}]).encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == fx["img_id"]:
            return (0, json.dumps([{"Id": fx["img_id"]}]).encode(), b"")
        if cmd[:2] == ["docker", "create"]:
            return (0, (cid_full + "\n").encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == cid_full:
            return (0, json.dumps([insp_obj]).encode(), b"")
        if cmd[:2] == ["docker", "start"]:
            return (0, _valid_output_bytes(), b"")
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            return (0, b"", b"")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", b"")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_bounded_s05)
    res_ok = launcher.run_restricted_synthetic_verification(fixture_id="syn-3pat-9row-v1")
    assert res_ok["collector_result"]["status"] == "PASS"
    assert res_ok["cleanup_verification"]["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value


# ---------------------------------------------------------------------------
# P4-020 (S06-S10): Complete mandatory approval-record bindings
# ---------------------------------------------------------------------------

def test_s06_to_s10_complete_approval_bindings(tmp_path: Path) -> None:
    fx = _make_full_fixtures(tmp_path)
    base_app = json.loads(str(fx["app_obj"]))

    for overrides in (
        {"base_image_digest": "python@sha256:" + "0" * 64},  # S06
        {"build_context_manifest_sha256": "9" * 64},        # S07
        {"approved_source_inventory_sha256": "8" * 64},     # S08
        {"entrypoint": ["sh"]},                             # S09 entrypoint
        {"command": ["-c", "id"]},                          # S09 command
        {"lifecycle_status": "REVOKED"},                    # lifecycle
        {"superseded": True},                               # superseded
    ):
        bad = copy.deepcopy(base_app)
        bad.update(overrides)
        bad_p = tmp_path / "bad_app.json"
        bad_p.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(DataPipelineError) as exc_info:
            load_and_verify_approved_execution_record(
                approval_record_path=bad_p,
                policy_path=Path(fx["pol_p"]),
                repo_root=REPO_ROOT,
                source_inventory_path=Path(fx["src_p"]),
                build_context_manifest_path=Path(fx["man_p"]),
            )
        assert exc_info.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S07b: Manifest claiming prohibited_datasets_included=True rejected even if SHA matches
    man_bad = json.loads(str(fx["man_obj"]))
    man_bad["prohibited_datasets_included"] = True
    Path(fx["man_p"]).write_text(json.dumps(man_bad), encoding="utf-8")
    man_bad_sha = hashlib.sha256(Path(fx["man_p"]).read_bytes()).hexdigest()
    app_man = copy.deepcopy(base_app)
    app_man["build_context_manifest_sha256"] = man_bad_sha
    app_man_p = tmp_path / "app_man_bad.json"
    app_man_p.write_text(json.dumps(app_man), encoding="utf-8")
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=app_man_p,
            policy_path=Path(fx["pol_p"]),
            repo_root=REPO_ROOT,
            source_inventory_path=Path(fx["src_p"]),
            build_context_manifest_path=Path(fx["man_p"]),
        )
    Path(fx["man_p"]).write_text(str(fx["man_obj"]), encoding="utf-8")

    # S10: Valid record passes all bindings
    rec, pol, inv = load_and_verify_approved_execution_record(
        approval_record_path=Path(fx["app_p"]),
        policy_path=Path(fx["pol_p"]),
        repo_root=REPO_ROOT,
        source_inventory_path=Path(fx["src_p"]),
        build_context_manifest_path=Path(fx["man_p"]),
    )
    assert rec.lifecycle_status == "ACTIVE" and inv.approved_fixture_id == "syn-3pat-9row-v1" and not pol.actual_data_execution_enabled


# ---------------------------------------------------------------------------
# P4-021 (S11-S15): Positive container cleanup state verification
# ---------------------------------------------------------------------------

def test_s11_to_s15_cleanup_state_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    cid = "cid-cleanup-test-" + "1" * 47

    # S11: Engine unavailable -> CLEANUP_STATE_UNKNOWN (cannot report removal success)
    monkeypatch.setattr(
        launcher,
        "run_bounded_subprocess",
        lambda cmd, **_kw: (1, b"", b"Cannot connect to Docker daemon"),
    )
    st11 = launcher.inspect_cleanup_state(cid)
    assert st11["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value and st11["removed_verified"] is False
    with pytest.raises(DataPipelineError):
        launcher._cleanup_container_verified(cid)

    # S12: Inspection timeout during docker ps -> CLEANUP_STATE_UNKNOWN
    def fake_timeout_ps(cmd, **_kw):
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "timeout")
        return (0, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_timeout_ps)
    st12 = launcher.inspect_cleanup_state(cid)
    assert st12["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value

    # S13: Transport/permission error on ps (rc=125) -> CLEANUP_STATE_UNKNOWN
    def fake_err_ps(cmd, **_kw):
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (125, b"", b"permission denied")
        return (0, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_err_ps)
    assert launcher.inspect_cleanup_state(cid)["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value

    # S14: Existing container correctly identified as STILL_RUNNING or STOPPED_NOT_REMOVED
    def fake_still_running(cmd, **_kw):
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, json.dumps({"ID": cid, "State": "running"}).encode(), b"")
        return (0, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_still_running)
    st14 = launcher.inspect_cleanup_state(cid)
    assert st14["cleanup_state"] == CleanupState.STILL_RUNNING.value and st14["removed_verified"] is False
    with pytest.raises(DataPipelineError):
        launcher._cleanup_container_verified(cid)

    # S15: Engine reachable & zero matching rows in docker ps -> REMOVED_VERIFIED
    def fake_removed_ok(cmd, **_kw):
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", b"")
        return (0, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_removed_ok)
    st15 = launcher.inspect_cleanup_state(cid)
    assert st15["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value and st15["removed_verified"] is True


# ---------------------------------------------------------------------------
# P4-022 (S16-S20): Pre-read file identity & hardlink rejection BEFORE opening/reading
# ---------------------------------------------------------------------------

def test_s16_to_s20_pre_read_file_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pol = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    root = tmp_path / "r"
    root.mkdir()
    src = root / "orig.csv"
    src.write_bytes(b"SECRET_BYTES\n")
    hl = root / "synthetic_train.csv"
    os.link(src, hl)

    reads: list[int] = []
    opens: list[str] = []
    orig_read = os.read
    orig_open = os.open

    def spy_read(fd, n):
        reads.append(n)
        return orig_read(fd, n)

    def spy_open(p, f, *a, **kw):
        opens.append(str(p))
        return orig_open(p, f, *a, **kw)

    try:
        # S16: Hard-link alias rejected BEFORE os.open and BEFORE os.read!
        with mock.patch("os.read", side_effect=spy_read), mock.patch("os.open", side_effect=spy_open):
            with pytest.raises(DataPipelineError) as e_s16:
                validate_host_mount_source(hl, destination="/workspace/input/synthetic_train.csv", policy=pol, approved_root=root)
        assert e_s16.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED
        assert len(opens) == 0 and len(reads) == 0
    finally:
        hl.unlink()

    # S17: Ancestor symlink/reparse rejected BEFORE opening/reading
    good = root / "synthetic_train.csv"
    good.write_bytes(b"col\n1\n")
    opens.clear()
    reads.clear()
    monkeypatch.setattr("ml.runtime_boundary._check_reparse_or_symlink", lambda _p: (_ for _ in ()).throw(DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "symlink")))
    with mock.patch("os.read", side_effect=spy_read), mock.patch("os.open", side_effect=spy_open):
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(good, destination="/workspace/input/synthetic_train.csv", policy=pol, approved_root=root)
    assert len(opens) == 0 and len(reads) == 0
    monkeypatch.undo()

    # S18: Descriptor identity mismatch between lstat and fstat rejected BEFORE reading
    orig_fstat = os.fstat

    def bad_fstat(fd):
        st = orig_fstat(fd)
        class _BadFd:
            st_mode = st.st_mode
            st_size = st.st_size
            st_ino = st.st_ino + 9999
            st_dev = st.st_dev
            st_nlink = 1
        return _BadFd()

    reads.clear()
    with mock.patch("ml.runtime_boundary.os.fstat", side_effect=bad_fstat), mock.patch("os.read", side_effect=spy_read):
        with pytest.raises(DataPipelineError) as e_s18:
            validate_host_mount_source(good, destination="/workspace/input/synthetic_train.csv", policy=pol, approved_root=root)
    assert e_s18.value.code == DataErrorCode.DATA_SOURCE_CHANGED
    assert len(reads) == 0

    # S19 & S20: Approved regular file succeeds; source replacement detected
    spec = validate_host_mount_source(good, destination="/workspace/input/synthetic_train.csv", policy=pol, approved_root=root)
    assert spec.st_nlink == 1
    good.write_bytes(b"col\n2\n")
    with pytest.raises(DataPipelineError) as e_s19:
        revalidate_mount_spec(spec)
    assert e_s19.value.code == DataErrorCode.DATA_SOURCE_CHANGED


# ---------------------------------------------------------------------------
# P4-023 (S21-S25): Subprocess completion guarantees
# ---------------------------------------------------------------------------

def test_s21_to_s25_subprocess_completion_guarantees(monkeypatch: pytest.MonkeyPatch) -> None:
    # S21: Unfinished reader thread alive after join -> fails closed
    class _HangPipe:
        def read(self, _n):
            time.sleep(3.0)
            return b""
        def close(self):
            pass

    class _OkPipe:
        def read(self, _n):
            return b""
        def close(self):
            pass

    class _ProcHang:
        def __init__(self):
            self.stdout = _HangPipe()
            self.stderr = _OkPipe()
            self.returncode = 0
        def poll(self):
            return 0
        def kill(self):
            pass
        def wait(self, **_kw):
            pass

    with mock.patch.object(launcher.subprocess, "Popen", return_value=_ProcHang()):
        with pytest.raises(DataPipelineError) as e_s21:
            launcher.run_bounded_subprocess(["dummy"], timeout_seconds=5.0)
    assert e_s21.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S22: Reader exception -> fails closed
    class _ErrPipe:
        def read(self, _n):
            raise OSError("broken pipe read")
        def close(self):
            pass

    class _ProcErr:
        def __init__(self):
            self.stdout = _ErrPipe()
            self.stderr = _OkPipe()
            self.returncode = 0
        def poll(self):
            return 0
        def kill(self):
            pass
        def wait(self, **_kw):
            pass

    with mock.patch.object(launcher.subprocess, "Popen", return_value=_ProcErr()):
        with pytest.raises(DataPipelineError) as e_s22:
            launcher.run_bounded_subprocess(["dummy"], timeout_seconds=5.0)
    assert e_s22.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S23: Unknown / None returncode -> fails closed (never coerced to 0)
    class _ProcNone:
        def __init__(self):
            self.stdout = _OkPipe()
            self.stderr = _OkPipe()
            self.returncode = None
        def poll(self):
            return 0
        def kill(self):
            pass
        def wait(self, **_kw):
            pass

    with mock.patch.object(launcher.subprocess, "Popen", return_value=_ProcNone()):
        with pytest.raises(DataPipelineError) as e_s23:
            launcher.run_bounded_subprocess(["dummy"], timeout_seconds=5.0)
    assert e_s23.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # S24: Incomplete JSON rejected
    with pytest.raises(DataPipelineError) as e_s24:
        parse_and_validate_collector_output(b'{"status":"PASS"')
    assert e_s24.value.code == DataErrorCode.DATA_CONTEXT_INVALID
