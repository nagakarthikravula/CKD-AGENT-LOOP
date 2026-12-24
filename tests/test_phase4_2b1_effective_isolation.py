"""Stage 4.2.B.1 / B.3 M1-P4-017 / M1-P4-026 tests: real assertion coverage for R49-R56."""

from __future__ import annotations

import errno
import inspect
import os
import subprocess
from pathlib import Path

import pytest

from scripts import verify_development_runtime as rt


def _make_fake_path_router(orig_path, overrides: dict[str, Path]):
    class _MockPath:
        def __new__(cls, p):
            s = str(p).replace("\\", "/")
            if s in overrides:
                return overrides[s]
            return orig_path(p)

    return _MockPath


def test_r49_to_r56_local_effective_isolation_source_and_parsers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # R49: Zero external network probes in runtime verifier source
    src = inspect.getsource(rt)
    assert "1.1.1.1" not in src
    assert "socket.socket" not in src

    # R50: Actually invoke rt._verify_local_network_isolation() with clean lo-only vs eth0/route/tcp
    orig_path = rt.Path
    net_dir = tmp_path / "sys_class_net"
    (net_dir / "lo").mkdir(parents=True)
    route_f = tmp_path / "route"
    route_f.write_text("Iface\tDestination\nlo\t00000000\n", encoding="utf-8")
    tcp_f = tmp_path / "tcp"
    tcp_f.write_text("  sl  local_address\n", encoding="utf-8")
    tcp6_f = tmp_path / "tcp6"
    tcp6_f.write_text("  sl  local_address\n", encoding="utf-8")

    overrides_net = {
        "/sys/class/net": net_dir,
        "/proc/net/route": route_f,
        "/proc/net/tcp": tcp_f,
        "/proc/net/tcp6": tcp6_f,
    }
    monkeypatch.setattr(rt, "Path", _make_fake_path_router(orig_path, overrides_net))
    ok_clean, ifaces_clean, non_lo_absent_clean = rt._verify_local_network_isolation()
    assert ok_clean is True and ifaces_clean == ["lo"] and non_lo_absent_clean is True

    # R50 negative 1: Unexpected eth0 interface fails local network isolation
    (net_dir / "eth0").mkdir()
    ok_eth, ifaces_eth, non_lo_absent_eth = rt._verify_local_network_isolation()
    assert ok_eth is False and "eth0" in ifaces_eth and non_lo_absent_eth is False
    (net_dir / "eth0").rmdir()

    # R50 negative 2: Unexpected non-lo default route fails even if interface dir only lists lo
    route_f.write_text("Iface\tDestination\nlo\t00000000\neth0\t00000000\n", encoding="utf-8")
    ok_route, _, _ = rt._verify_local_network_isolation()
    assert ok_route is False
    route_f.write_text("Iface\tDestination\nlo\t00000000\n", encoding="utf-8")

    # R50 negative 3: Active TCP socket row fails
    tcp_f.write_text("  sl  local_address\n   0: 0100007F:1F90 00000000:0000 0A\n", encoding="utf-8")
    ok_sock, _, _ = rt._verify_local_network_isolation()
    assert ok_sock is False
    tcp_f.write_text("  sl  local_address\n", encoding="utf-8")
    monkeypatch.setattr(rt, "Path", orig_path)

    # R51/R52/R53: Parse mountinfo for /, /workspace/input/synthetic_train.csv, and /tmp flags
    mountinfo_f = tmp_path / "mountinfo"
    mountinfo_f.write_text(
        "10 1 0:1 / / ro,relatime - overlay overlay rw\n"
        "11 10 8:0 /syn.csv /workspace/input/synthetic_train.csv ro,nosuid - ext4 /dev/sda ro\n"
        "12 10 0:20 / /tmp rw,nosuid,nodev,noexec,relatime - tmpfs tmpfs rw,size=262144k\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(rt, "Path", _make_fake_path_router(orig_path, {"/proc/self/mountinfo": mountinfo_f}))
    parsed_mounts = rt._parse_mountinfo()
    assert "ro" in parsed_mounts["/"]["mount_opts"]
    assert "ro" in parsed_mounts["/workspace/input/synthetic_train.csv"]["mount_opts"]
    assert parsed_mounts["/tmp"]["fs_type"] == "tmpfs"
    assert {"noexec", "nosuid", "nodev"} <= parsed_mounts["/tmp"]["all_opts"]
    monkeypatch.setattr(rt, "Path", orig_path)


def test_r52_r53_r54_r55_r56_effective_runtime_cgroup_ro_and_canaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit R52-R56 unit verification: tmpfs exec denial, cgroup limits, RO denial & every canary path."""
    orig_path = rt.Path

    # Simulate complete container runtime filesystem layout in tmp_path
    root_probe = tmp_path / "app" / ".write_probe"
    input_file = tmp_path / "synthetic_train.csv"
    input_bytes = b"patient_id,landmark_month,target_progress_to_stage3_4_within_36m\nP1,0,0\n"
    input_file.write_bytes(input_bytes)
    tmp_dir = tmp_path / "tmp_exec"
    tmp_dir.mkdir()

    proc_status = tmp_path / "proc_status"
    proc_status.write_text("Uid:\t10001\t10001\nCapEff:\t0000000000000000\nNoNewPrivs:\t1\nSeccomp:\t2\n", encoding="utf-8")
    mountinfo_f = tmp_path / "mountinfo"
    mountinfo_f.write_text(
        "10 1 0:1 / / ro,relatime - overlay overlay rw\n"
        "11 10 8:0 /syn.csv /workspace/input/synthetic_train.csv ro,nosuid - ext4 /dev/sda ro\n"
        "12 10 0:20 / /tmp rw,nosuid,nodev,noexec,relatime - tmpfs tmpfs rw,size=262144k\n",
        encoding="utf-8",
    )
    cg_dir = tmp_path / "cgroup"
    cg_dir.mkdir()
    (cg_dir / "cgroup.controllers").write_text("cpu memory pids\n", encoding="utf-8")
    (cg_dir / "pids.max").write_text("128\n", encoding="utf-8")
    (cg_dir / "memory.max").write_text("2147483648\n", encoding="utf-8")
    (cg_dir / "cpu.max").write_text("200000 100000\n", encoding="utf-8")

    net_dir = tmp_path / "net"
    (net_dir / "lo").mkdir(parents=True)
    route_f = tmp_path / "route"
    route_f.write_text("Iface\tDestination\nlo\t00000000\n", encoding="utf-8")
    tcp_f = tmp_path / "tcp"
    tcp_f.write_text("  sl  local_address\n", encoding="utf-8")
    docker_sock = tmp_path / "absent_docker.sock"

    class _ReadOnlyInputPath:
        def __str__(self) -> str:
            return "/workspace/input/synthetic_train.csv"

        def open(self, *_a, **_kw):
            raise PermissionError("EROFS simulated read-only mount")

    class _ReadOnlyProbePath:
        def __str__(self) -> str:
            return "/app/.write_probe"

        def write_text(self, *_a, **_kw):
            raise PermissionError("EROFS simulated read-only rootfs")

    overrides = {
        "/proc/self/status": proc_status,
        "/proc/self/mountinfo": mountinfo_f,
        "/sys/fs/cgroup": cg_dir,
        "/sys/class/net": net_dir,
        "/proc/net/route": route_f,
        "/proc/net/tcp": tcp_f,
        "/proc/net/tcp6": tcp_f,
        "/var/run/docker.sock": docker_sock,
        "/app/.write_probe": _ReadOnlyProbePath(),
        "/workspace/input/synthetic_train.csv": _ReadOnlyInputPath(),
    }
    monkeypatch.setattr(rt, "Path", _make_fake_path_router(orig_path, overrides))
    monkeypatch.setattr(rt.os, "getuid", lambda: 10001, raising=False)
    monkeypatch.setattr(rt.os, "getgid", lambda: 10001, raising=False)
    orig_os_open = os.open

    def _mock_os_open(path_arg, flags, *a, **kw):
        if str(path_arg).replace("\\", "/") == "/workspace/input/synthetic_train.csv":
            assert not (flags & (getattr(os, "O_CREAT", 0) | getattr(os, "O_TRUNC", 0) | getattr(os, "O_APPEND", 0)))
            raise PermissionError(errno.EROFS, "EROFS simulated read-only mount")
        return orig_os_open(path_arg, flags, *a, **kw)

    monkeypatch.setattr(rt.os, "open", _mock_os_open)
    monkeypatch.setattr(rt.tempfile, "NamedTemporaryFile", lambda **_kw: open(tmp_dir / "probe.sh", "w+", encoding="utf-8"))
    monkeypatch.setattr(rt.os, "chmod", lambda *_a, **_kw: None)

    def _deny_exec(*_a, **_kw):
        raise PermissionError("EACCES noexec enforced")

    monkeypatch.setattr(rt.subprocess, "run", _deny_exec)

    # R52/R53/R54/R55 PASS when mount opts, noexec EACCES, cgroup v2 limits & RO denials all hold
    eff_ok = rt._verify_effective_runtime()
    assert eff_ok["passed"] is True
    assert eff_ok["cgroup_version"] == "v2"
    assert eff_ok["pids_limit_observed"] == 128
    assert eff_ok["memory_limit_observed_bytes"] == 2147483648
    assert eff_ok["cpu_quota_observed"] == "200000 100000"
    assert eff_ok["tmpfs_noexec_verified"] is True
    assert eff_ok["tmpfs_nosuid_verified"] is True
    assert eff_ok["tmpfs_nodev_verified"] is True
    assert eff_ok["root_write_denied"] is True
    assert eff_ok["input_write_denied"] is True
    assert not root_probe.exists()
    assert input_file.read_bytes() == input_bytes  # R55: Input bytes unchanged!

    # R52 negative: If /tmp script executes without PermissionError (even with mountinfo noexec), fails
    monkeypatch.setattr(rt.subprocess, "run", lambda *_a, **_kw: subprocess.CompletedProcess([], 0))
    eff_exec_allowed = rt._verify_effective_runtime()
    assert eff_exec_allowed["tmpfs_noexec_verified"] is False and eff_exec_allowed["passed"] is False
    monkeypatch.setattr(rt.subprocess, "run", _deny_exec)

    # R54 negative: Incorrect cpu.max or pids.max fails _verify_effective_runtime()
    (cg_dir / "cpu.max").write_text("max 100000\n", encoding="utf-8")
    assert rt._verify_effective_runtime()["passed"] is False
    (cg_dir / "cpu.max").write_text("200000 100000\n", encoding="utf-8")

    # R56: Individually verify all 7 forbidden candidate paths fail exists() and open(), and existing canary fails
    monkeypatch.setattr(rt, "Path", orig_path)
    expected_candidates = [
        orig_path("/workspace/input/validation.csv"),
        orig_path("/workspace/data/datasets/validation.csv"),
        orig_path("/workspace/data/datasets/train_optional_targets.csv"),
        orig_path("/workspace/data/datasets/validation_optional_targets.csv"),
        orig_path("/workspace/data/datasets/train.csv"),
        orig_path("/workspace/input/../validation.csv"),
        orig_path("/var/run/docker.sock"),
    ]
    if os.name == "posix":
        for cand in expected_candidates:
            assert not cand.exists()
            with pytest.raises(OSError):
                cand.open("rb")
    forb_clean = rt._verify_forbidden_canaries()
    assert forb_clean["passed"] is True and forb_clean["checked_paths_count"] == len(expected_candidates)

    # R56 negative: If ANY forbidden canary path exists & is readable, _verify_forbidden_canaries fails
    canary_hit = tmp_path / "unexpected_validation.csv"
    canary_hit.write_text("secret\n", encoding="utf-8")
    monkeypatch.setattr(rt, "Path", _make_fake_path_router(orig_path, {"/workspace/input/validation.csv": canary_hit}))
    forb_exposed = rt._verify_forbidden_canaries()
    assert forb_exposed["passed"] is False
