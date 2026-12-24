"""ADD-02 focused residual remediation probes G02-G32 (M1-P4-032, M1-P4-033, M1-P4-034)."""

from __future__ import annotations

import builtins
import datetime as dt
import errno
import hashlib
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ml import actual_verification as av
from ml.actual_verification import (
    ACTUAL_RUN_A_SCOPE,
    D1_SYNTHETIC_RUN_A_SCOPE,
    _load_and_verify_d1_authority_bundle_for_synthetic_test,
    execute_fixed_actual_container_verification,
    load_and_verify_d1_authority_bundle,
    probe_non_mutating_input_write_denial,
    verify_effective_runtime_controls_with_probe_evidence,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.execution_reservation import ExecutionReservationLedger, initialize_trusted_reservation_ledger
from ml.runtime_boundary import CleanupState
from scripts import launch_development_verification as launcher
from tests.phase4_fixtures import load_test_dev_config
from tests.test_phase4_2d1_lifecycle import _setup_mocked_d1_docker
from tests.test_phase4_2d1_preflight import _make_d1_synthetic_bundle

REPO_ROOT = Path(__file__).resolve().parent.parent


def _provision_synthetic_operator_anchor(
    tmp_dir: Path,
    fx: dict[str, Any],
    *,
    pinned_registry_sha256: str | None = None,
    expected_ledger_store_id: str | None = None,
) -> Path:
    """Create an isolated operator trust anchor outside untrusted registry/caller parameters (synthetic tests only)."""
    auth_out = tmp_dir / "operator_provisioned_auth"
    auth_out.mkdir(parents=True, exist_ok=True)
    for item in fx["auth_dir"].iterdir():
        (auth_out / item.name).write_bytes(item.read_bytes())
    reg_sha = pinned_registry_sha256 or hashlib.sha256((auth_out / "d1_authority_registry.json").read_bytes()).hexdigest()
    reg_id = json.loads((auth_out / "d1_authority_registry.json").read_text(encoding="utf-8"))["registry_id"]
    anchor = {
        "trust_anchor_schema_version": "4.2.d1-add02",
        "trusted_authority_root": str(auth_out.resolve()),
        "trusted_workspace_root": str(fx["root"].resolve()),
        "pinned_registry_sha256": reg_sha,
        "expected_registry_id": reg_id,
        "expected_ledger_store_id": expected_ledger_store_id or fx["store_id"],
        "expected_ledger_domain": "SYNTHETIC_D1_LEDGER",
        "operator_provisioner_ref": "test-synthetic-operator",
        "provisioned_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    anchor_p = tmp_dir / "operator_trust_anchor.json"
    anchor_p.write_text(json.dumps(anchor, indent=2), encoding="utf-8")
    return anchor_p


def test_g02_to_g12_independent_trust_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G02-G12 (M1-P4-032): Supported launcher hides root/digest args & enforces external operator anchor."""
    fx_trusted = _make_d1_synthetic_bundle(tmp_path / "trusted", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    fx_alt = _make_d1_synthetic_bundle(tmp_path / "alt_caller", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    alt_in_repo_auth = fx_alt["root"] / "runtime" / "development" / "trusted_authority"
    alt_in_repo_auth.mkdir(parents=True, exist_ok=True)
    for item in fx_alt["auth_dir"].iterdir():
        (alt_in_repo_auth / item.name).write_bytes(item.read_bytes())
    alt_reg_sha = hashlib.sha256((alt_in_repo_auth / "d1_authority_registry.json").read_bytes()).hexdigest()

    anchor_p = _provision_synthetic_operator_anchor(tmp_path / "op_anchor", fx_trusted)
    dispatched: list[str] = []
    monkeypatch.setattr(launcher, "_execute_d1_with_trusted_bundle", lambda *, bundle: dispatched.append(str(bundle.trusted_ledger_path)) or {"dispatched": True, "store_id": bundle.registry.trusted_ledger_store_id})

    # G08 & G09: Supported signatures expose NO trust root or expected_registry_sha256 parameter; env vars ignored
    assert set(inspect.signature(launcher.run_restricted_d1_verification).parameters.keys()) == {"approval_id"}
    assert set(inspect.signature(load_and_verify_d1_authority_bundle).parameters.keys()) == {"approval_id", "now_utc"}
    monkeypatch.setenv("CKD_OPERATOR_TRUST_ANCHOR", str(alt_in_repo_auth))

    # G02 & G03: Attempting to supply alternative repo_root or caller-computed digest raises TypeError cleanly
    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(approval_id=fx_alt["app_obj"]["approval_id"], repo_root=fx_alt["root"])  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(approval_id=fx_alt["app_obj"]["approval_id"], repo_root=fx_alt["root"], expected_registry_sha256=alt_reg_sha)  # type: ignore[call-arg]
    assert dispatched == []

    # G04: Missing independently provisioned operator trust configuration fails closed
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", tmp_path / "nonexistent_anchor.json")
    with pytest.raises(DataPipelineError) as e_g04:
        launcher.run_restricted_d1_verification(approval_id=fx_trusted["app_obj"]["approval_id"])
    assert e_g04.value.code == DataErrorCode.DATA_ACCESS_DENIED and dispatched == []

    # G05: Missing or invalid mandatory registry identity fails closed BEFORE JSON parse
    bad_anchor_p = tmp_path / "missing_reg_sha_anchor.json"
    bad_anchor_obj = json.loads(anchor_p.read_text(encoding="utf-8"))
    bad_anchor_obj["pinned_registry_sha256"] = ""
    bad_anchor_p.write_text(json.dumps(bad_anchor_obj), encoding="utf-8")
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", bad_anchor_p)
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(approval_id=fx_trusted["app_obj"]["approval_id"])
    with pytest.raises(DataPipelineError):
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id=fx_trusted["app_obj"]["approval_id"],
            trusted_authority_dir=fx_trusted["auth_dir"],
            synthetic_workspace_root=fx_trusted["root"],
            expected_registry_sha256="",
        )
    assert dispatched == []

    # G06 & G07: Mismatched registry SHA-256 rejected BEFORE registry parse; mismatched approval SHA-256 rejected BEFORE approval parse
    parsed_docs: list[str] = []
    orig_parse = av._parse_strict_json_snapshot
    monkeypatch.setattr(av, "_parse_strict_json_snapshot", lambda rb, *, doc_label: (parsed_docs.append(doc_label), orig_parse(rb, doc_label=doc_label))[1])

    wrong_reg_anchor = _provision_synthetic_operator_anchor(tmp_path / "wrong_reg", fx_trusted, pinned_registry_sha256="1" * 64)
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", wrong_reg_anchor)
    parsed_docs.clear()
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(approval_id=fx_trusted["app_obj"]["approval_id"])
    assert "D.1 trusted authority registry" not in parsed_docs

    bad_app_dir = tmp_path / "bad_app_dir"
    bad_app_fx = _make_d1_synthetic_bundle(bad_app_dir, scope=D1_SYNTHETIC_RUN_A_SCOPE)
    reg_mut = json.loads(bad_app_fx["reg_p"].read_text(encoding="utf-8"))
    reg_mut["registered_approvals"][bad_app_fx["app_obj"]["approval_id"]]["expected_approval_sha256"] = "2" * 64
    bad_app_fx["reg_p"].write_text(json.dumps(reg_mut), encoding="utf-8")
    anchor_bad_app = _provision_synthetic_operator_anchor(tmp_path / "bad_app_anc", bad_app_fx)
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", anchor_bad_app)
    parsed_docs.clear()
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(approval_id=bad_app_fx["app_obj"]["approval_id"])
    assert "D.1 approval record" not in parsed_docs
    monkeypatch.setattr(av, "_parse_strict_json_snapshot", orig_parse)

    # G10: Synthetic authority domain cannot authorize actual execution scope
    act_fx = _make_d1_synthetic_bundle(tmp_path / "syn_act_blk", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    reg_a = json.loads(act_fx["reg_p"].read_text(encoding="utf-8"))
    reg_a["registered_approvals"]["APP-ACT-FORBID"] = {
        **reg_a["registered_approvals"][act_fx["app_obj"]["approval_id"]],
        "approval_id": "APP-ACT-FORBID",
        "execution_scope": ACTUAL_RUN_A_SCOPE,
    }
    act_fx["reg_p"].write_text(json.dumps(reg_a), encoding="utf-8")
    anchor_act = _provision_synthetic_operator_anchor(tmp_path / "act_anc", act_fx)
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", anchor_act)
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(approval_id="APP-ACT-FORBID")

    # G12: Store ID mismatch between operator trust anchor & registry fails closed
    bad_store_anc = _provision_synthetic_operator_anchor(tmp_path / "bad_store", fx_trusted, expected_ledger_store_id="OTHER-STORE-99")
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", bad_store_anc)
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(approval_id=fx_trusted["app_obj"]["approval_id"])
    assert dispatched == []

    # G11: Valid independently provisioned synthetic trust anchor reaches intercepted dispatch cleanly
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", anchor_p)
    res_ok = launcher.run_restricted_d1_verification(approval_id=fx_trusted["app_obj"]["approval_id"])
    assert res_ok == {"dispatched": True, "store_id": fx_trusted["store_id"]}
    assert len(dispatched) == 1


def test_g13_to_g18_reservation_and_lifecycle_preservation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G13-G18 (M1-P4-028 / M1-P4-029 preservation): Cross-authority non-mutation, concurrency & lifecycle invariants."""
    # G15: Consume approval A in trusted anchor; attempted alt-root/alt-ledger call leaves alt ledger empty & A consumed
    fx_a = _make_d1_synthetic_bundle(tmp_path / "g15_trusted", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    fx_alt = _make_d1_synthetic_bundle(tmp_path / "g15_alt", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    anchor_p = _provision_synthetic_operator_anchor(tmp_path / "g15_anc", fx_a)
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", anchor_p)

    # Consume inside isolated trusted provisioned store via mocked Docker
    # Build matching fx_prov pointed at operator_provisioned_auth ledger
    op_auth = (tmp_path / "g15_anc" / "operator_provisioned_auth")
    fx_prov_mock = {**fx_a, "ledger_p": op_auth / "d1_ledger.sqlite3"}
    _setup_mocked_d1_docker(monkeypatch, fx_prov_mock)
    res_win = launcher.run_restricted_d1_verification(approval_id=fx_a["app_obj"]["approval_id"])
    assert res_win["final_reservation"]["state"] == "COMPLETED"

    # Attempt alternative authority root / ledger override -> fails at supported interface, alt ledger has 0 records, A stays COMPLETED
    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(approval_id=fx_alt["app_obj"]["approval_id"], repo_root=fx_alt["root"])  # type: ignore[call-arg]
    assert ExecutionReservationLedger(fx_alt["ledger_p"]).get_record(fx_alt["app_obj"]["approval_id"]) is None
    assert ExecutionReservationLedger(op_auth / "d1_ledger.sqlite3").get_record(fx_a["app_obj"]["approval_id"])["state"] == "COMPLETED"

    # G13 & G14: Separate-process contention (1 WIN, 1 DENIED) followed by restart process denial
    race_db = tmp_path / "g14_race.sqlite3"
    initialize_trusted_reservation_ledger(race_db, store_id="G14-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    worker = (
        "import sys; from pathlib import Path\n"
        "from ml.execution_reservation import ExecutionReservationLedger\n"
        "from ml.data_errors import DataPipelineError\n"
        "led = ExecutionReservationLedger(Path(sys.argv[1]), expected_store_id='G14-STORE', expected_domain='SYNTHETIC_D1_LEDGER')\n"
        "try:\n"
        "    led.reserve_execution(approval_id='G14-APP', verification_run_id='G14-R-' + sys.argv[2], execution_scope='STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A', approval_sha256='a'*64)\n"
        "    print('WIN')\n"
        "except DataPipelineError:\n"
        "    print('DENIED')\n"
    )
    p1 = subprocess.Popen([sys.executable, "-c", worker, str(race_db), "1"], cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, "-c", worker, str(race_db), "2"], cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    o1, e1 = p1.communicate(timeout=15)
    o2, e2 = p2.communicate(timeout=15)
    assert p1.returncode == 0 and p2.returncode == 0, (e1, e2)
    assert sorted([o1.strip(), o2.strip()]) == ["DENIED", "WIN"]
    p3 = subprocess.run([sys.executable, "-c", worker, str(race_db), "3"], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=15)
    assert p3.returncode == 0 and p3.stdout.strip() == "DENIED"

    # G16, G17, G18: Mocked bind failure skips docker start; outage keeps CLEANUP_STATE_UNKNOWN; positive absence retains consumption
    fx_g16 = _make_d1_synthetic_bundle(tmp_path / "g16_bind", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_g16)
    base_sub = launcher.run_bounded_subprocess
    seen_start: list[bool] = []
    monkeypatch.setattr(launcher, "run_bounded_subprocess", lambda cmd, **kw: (seen_start.append(True) if cmd[:2] == ["docker", "start"] else None, base_sub(cmd, **kw))[1])
    monkeypatch.setattr(ExecutionReservationLedger, "bind_container", lambda self, **kw: (_ for _ in ()).throw(DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "bind failed")))
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_g16["app_obj"]["approval_id"], trusted_authority_dir=fx_g16["auth_dir"], repo_root=fx_g16["root"], expected_registry_sha256=fx_g16["reg_sha"]
        )
    assert seen_start == [] and ExecutionReservationLedger(fx_g16["ledger_p"]).get_record(fx_g16["app_obj"]["approval_id"])["state"] in ("FAILED", "INTERRUPTED_OR_UNKNOWN")
    monkeypatch.undo()

    # G17 explicit outage
    monkeypatch.setattr(launcher, "run_bounded_subprocess", lambda cmd, **_kw: (1, b"", b"daemon unreachable"))
    out_res = launcher.reconcile_container_by_execution_identity(container_name="ckd-m1-d1-g17", expected_run_id="R17", expected_image_id="sha256:" + "a" * 64)
    assert out_res["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value
    monkeypatch.undo()

    # G18 positive absence never restores consumed approval
    fx_g18 = _make_d1_synthetic_bundle(tmp_path / "g18_abs", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_g18)
    b18 = launcher.run_bounded_subprocess
    monkeypatch.setattr(launcher, "run_bounded_subprocess", lambda cmd, **kw: (_ for _ in ()).throw(DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "create err")) if cmd[:2] == ["docker", "create"] else b18(cmd, **kw))
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_g18["app_obj"]["approval_id"], trusted_authority_dir=fx_g18["auth_dir"], repo_root=fx_g18["root"], expected_registry_sha256=fx_g18["reg_sha"]
        )
    assert ExecutionReservationLedger(fx_g18["ledger_p"]).get_record(fx_g18["app_obj"]["approval_id"])["cleanup_state"] == "NO_CONTAINER_CREATED"
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_g18["app_obj"]["approval_id"], trusted_authority_dir=fx_g18["auth_dir"], repo_root=fx_g18["root"], expected_registry_sha256=fx_g18["reg_sha"]
        )


def test_g19_to_g27_non_mutating_input_write_denial_probe(tmp_path: Path) -> None:
    """G19-G27 (M1-P4-033): Non-mutating O_WRONLY probe, descriptor closure, no write/truncate/append/creat, & byte preservation."""
    syn_f = tmp_path / "syn_protected.csv"
    orig_bytes = b"patient_id,prediction_month\nSYN100,0\nSYN100,6\nSYN100,12\n"
    syn_f.write_bytes(orig_bytes)
    orig_sha = hashlib.sha256(orig_bytes).hexdigest()

    # G19 source check: input probe NEVER opens with mode="a"/"w" or calls fh.write
    src_av = inspect.getsource(probe_non_mutating_input_write_denial)
    assert 'open("a"' not in src_av and ".write(" not in src_av and ".truncate(" not in src_av

    # G20: Missing RO mount flag prevents ANY os.open write-capable call
    open_calls: list[tuple[str, int]] = []

    class _NoOpenOS:
        O_WRONLY = os.O_WRONLY
        O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
        O_CREAT = os.O_CREAT
        O_TRUNC = os.O_TRUNC
        O_APPEND = os.O_APPEND

        @staticmethod
        def open(p: str, fl: int) -> int:
            open_calls.append((p, fl))
            raise AssertionError("os.open must NOT be called when input_mount_ro is False!")

        @staticmethod
        def close(_fd: int) -> None:
            raise AssertionError("os.close unexpected!")

    r_g20 = probe_non_mutating_input_write_denial(input_path=syn_f, input_mount_ro=False, os_mod=_NoOpenOS)
    assert open_calls == [] and r_g20["probe_not_executed_prerequisites_failed"] is True and r_g20["write_open_denied"] is False

    # G21, G24, G25, G27: Expected EROFS/EACCES/EPERM denial produces protection evidence, zero mutating flags, zero writes
    for expected_err, exp_status in (
        (errno.EROFS, "DENIED_EROFS_READONLY_FS"),
        (errno.EACCES, "DENIED_EACCES_PERMISSION"),
        (errno.EPERM, "DENIED_EPERM_OPERATION"),
    ):
        flags_seen: list[int] = []

        class _DenyOS:
            O_WRONLY = os.O_WRONLY
            O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
            O_CREAT = os.O_CREAT
            O_TRUNC = os.O_TRUNC
            O_APPEND = os.O_APPEND

            @staticmethod
            def open(_p: str, fl: int) -> int:
                flags_seen.append(fl)
                raise OSError(expected_err, f"denial_{expected_err}")

            @staticmethod
            def close(_fd: int) -> None:
                return None

        r_deny = probe_non_mutating_input_write_denial(input_path=syn_f, input_mount_ro=True, os_mod=_DenyOS)
        assert r_deny["write_open_denied"] is True and r_deny["status"] == exp_status
        assert r_deny["observed_errno"] == expected_err and r_deny["mutating_flags_absent"] is True
        assert flags_seen and not (flags_seen[0] & (os.O_CREAT | os.O_TRUNC | os.O_APPEND))

    # G22, G23, G24, G25, G27: Harmless real writable file unexpectedly permits O_WRONLY open -> immediately closed, rejected, UNCHANGED bytes!
    closed_fds: list[int] = []
    real_open = os.open
    real_close = os.close
    seen_real_flags: list[int] = []

    class _SpyRealOS:
        O_WRONLY = os.O_WRONLY
        O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
        O_CREAT = os.O_CREAT
        O_TRUNC = os.O_TRUNC
        O_APPEND = os.O_APPEND
        getuid = staticmethod(lambda: 10001)
        getgid = staticmethod(lambda: 10001)
        chmod = staticmethod(lambda *_a, **_kw: None)

        @staticmethod
        def open(p: str, fl: int) -> int:
            seen_real_flags.append(fl)
            return real_open(p, fl)

        @staticmethod
        def close(fd: int) -> None:
            closed_fds.append(fd)
            real_close(fd)

    # Run BOTH probe helper AND full verify_effective_runtime_controls_with_probe_evidence against writable syn_f
    r_g22 = probe_non_mutating_input_write_denial(input_path=syn_f, input_mount_ro=True, os_mod=_SpyRealOS)
    assert r_g22["write_open_unexpectedly_succeeded"] is True
    assert r_g22["write_open_denied"] is False
    assert r_g22["descriptor_closed"] is True
    assert len(closed_fds) == 1
    assert not (seen_real_flags[0] & (os.O_CREAT | os.O_TRUNC | os.O_APPEND))
    assert syn_f.read_bytes() == orig_bytes and hashlib.sha256(syn_f.read_bytes()).hexdigest() == orig_sha

    # Verify full runtime report rejects when write open succeeds unexpectedly (plus descriptor close-failure fail-closed check)
    sim = tmp_path / "g22_sim"
    sim.mkdir()
    ps = sim / "status"
    ps.write_text("Uid:\t10001\t10001\nCapEff:\t0000000000000000\nNoNewPrivs:\t1\nSeccomp:\t2\n", encoding="utf-8")
    mi = sim / "mountinfo"
    mi.write_text(
        f"10 1 0:1 / / ro,relatime - overlay overlay rw\n"
        f"11 10 8:0 /syn.csv {syn_f} ro,nosuid - ext4 /dev/sda ro\n"
        f"12 10 0:20 / /tmp rw,nosuid,nodev,noexec,relatime - tmpfs tmpfs rw,size=262144k\n",
        encoding="utf-8",
    )
    cg = sim / "cgroup"
    cg.mkdir()
    (cg / "cgroup.controllers").write_text("cpu memory pids\n", encoding="utf-8")
    (cg / "pids.max").write_text("128\n", encoding="utf-8")
    (cg / "memory.max").write_text("2147483648\n", encoding="utf-8")
    (cg / "cpu.max").write_text("200000 100000\n", encoding="utf-8")
    nd = sim / "net"
    (nd / "lo").mkdir(parents=True)
    rf = sim / "route"
    rf.write_text("Iface\tDestination\nlo\t00000000\n", encoding="utf-8")
    tf = sim / "tcp"
    tf.write_text("  sl  local_address\n", encoding="utf-8")

    class _ROProbe:
        def write_text(self, *_a: Any, **_kw: Any) -> None:
            raise PermissionError(errno.EROFS, "ro")

    ov_map = {
        "/proc/self/status": ps,
        "/proc/self/mountinfo": mi,
        "/sys/fs/cgroup": cg,
        "/sys/class/net": nd,
        "/proc/net/route": rf,
        "/proc/net/tcp": tf,
        "/proc/net/tcp6": tf,
        "/var/run/docker.sock": sim / "no_sock",
    }
    orig_path = Path

    class _SimPath:
        def __new__(cls, p_arg: Any) -> Any:
            s = str(p_arg).replace("\\", "/")
            if s == "/app/.write_probe":
                return _ROProbe()
            return ov_map[s] if s in ov_map else orig_path(p_arg)

    class _SimTmp:
        NamedTemporaryFile = staticmethod(lambda **_kw: open(sim / "p.sh", "w+", encoding="utf-8"))

    class _SimSub:
        run = staticmethod(lambda *_a, **_kw: (_ for _ in ()).throw(PermissionError("noexec")))

    eff_full, ev_full = verify_effective_runtime_controls_with_probe_evidence(
        input_mount_path=syn_f, path_cls=_SimPath, os_mod=_SpyRealOS, tempfile_mod=_SimTmp, subprocess_mod=_SimSub
    )
    assert eff_full["input_mount_readonly"] is True
    assert eff_full["input_write_denied"] is False
    assert eff_full["passed"] is False
    assert ev_full["write_open_unexpectedly_succeeded"] is True and ev_full["descriptor_closed"] is True
    assert syn_f.read_bytes() == orig_bytes and hashlib.sha256(syn_f.read_bytes()).hexdigest() == orig_sha

    # Also unlink works cleanly confirming no leaked descriptor handle on Windows
    syn_f.unlink()
    assert not syn_f.exists()

    # G26: Unexpected OSError (ENOENT, EINVAL, EISDIR, EOPNOTSUPP) MUST NOT succeed as protection
    for bad_errno in (errno.ENOENT, errno.EINVAL, errno.EISDIR, errno.ENOTDIR, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)):
        class _UnexpectedErrOS:
            O_WRONLY = os.O_WRONLY
            O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
            O_CREAT = os.O_CREAT
            O_TRUNC = os.O_TRUNC
            O_APPEND = os.O_APPEND

            @staticmethod
            def open(_p: str, _fl: int) -> int:
                raise OSError(bad_errno, f"unexpected_{bad_errno}")

        r_unexp = probe_non_mutating_input_write_denial(input_path=tmp_path / "ghost.csv", input_mount_ro=True, os_mod=_UnexpectedErrOS)
        assert r_unexp["write_open_denied"] is False and r_unexp["unexpected_os_error"] is True


def test_g28_to_g32_assertion_and_metadata_preservation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G28-G32 (M1-P4-034): Multi-mechanism pre-open guards, per-schema parser order & exact fixture determinism."""
    fx = _make_d1_synthetic_bundle(tmp_path / "g28_32", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    ds_events: list[str] = []
    syn_res = str(fx["syn_p"].resolve(strict=False))

    def _hit(p: Any) -> bool:
        try:
            return str(Path(p).resolve(strict=False)) == syn_res or "actual_train.csv" in str(p)
        except Exception:
            return "actual_train.csv" in str(p)

    o_os_open, o_open, o_p_open, o_rb, o_rt = os.open, builtins.open, Path.open, Path.read_bytes, Path.read_text
    monkeypatch.setattr(os, "open", lambda p, f, *a, **kw: (ds_events.append("os.open") if _hit(p) else None, o_os_open(p, f, *a, **kw))[1])
    monkeypatch.setattr(builtins, "open", lambda p, *a, **kw: (ds_events.append("open") if _hit(p) else None, o_open(p, *a, **kw))[1])
    monkeypatch.setattr(Path, "open", lambda self, *a, **kw: (ds_events.append("Path.open") if _hit(self) else None, o_p_open(self, *a, **kw))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda self: (ds_events.append("Path.read_bytes") if _hit(self) else None, o_rb(self))[1])
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **kw: (ds_events.append("Path.read_text") if _hit(self) else None, o_rt(self, *a, **kw))[1])

    monkeypatch.setattr(av, "CONTAINER_FIXED_ACTUAL_INPUT", fx["syn_p"])
    monkeypatch.setattr(av, "CONTAINER_FIXED_CONFIG_PATH", fx["root"] / "configs/ml/development.yaml")
    monkeypatch.setattr(av, "CONTAINER_FIXED_SCHEMA_ROOT", fx["root"] / "data/schema")
    orig_path = av.Path
    monkeypatch.setattr(av, "Path", lambda pa: fx["root"] if str(pa) == "/workspace" else orig_path(pa))

    # G28 & G29: Missing/failed runtime controls prevent dataset open/read/parse
    with pytest.raises(DataPipelineError):
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, expected_raw_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"], expected_metadata_sha256s=fx["meta_shas"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
        )
    assert ds_events == []

    # G30: Per-metadata mismatch fails before its parser & before dataset read
    from tests.test_phase4_2d1_preflight import _valid_eff_rt

    monkeypatch.setattr(av, "verify_effective_runtime_controls", lambda **_kw: _valid_eff_rt())
    monkeypatch.setattr(av, "verify_forbidden_canaries", lambda: {"passed": True, "checked_paths_count": 7})
    orig_loads = av.json.loads
    monkeypatch.setattr(av.json, "loads", lambda s, *a, **kw: (_ for _ in ()).throw(AssertionError("json parsed bad schema")) if "features" in str(s) else orig_loads(s, *a, **kw))
    with pytest.raises(DataPipelineError):
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, expected_raw_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"], expected_metadata_sha256s={**fx["meta_shas"], "feature_schema.json": "0" * 64},
            expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
        )
    assert ds_events == []

    # G31 & G32: Post-snapshot tampering ignored; exact synthetic fingerprint & aggregates preserved
    monkeypatch.setattr(av.json, "loads", orig_loads)
    o_snap = av.read_verified_file_snapshot_bounded
    monkeypatch.setattr(av, "read_verified_file_snapshot_bounded", lambda p, **kw: ((lambda r: (p.write_text("TAMPERED", encoding="utf-8") if p.name == "feature_schema.json" else None, r)[1])(o_snap(p, **kw))))
    summary, _, meta_out, cfg_out = execute_fixed_actual_container_verification(
        execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, expected_raw_sha256=fx["syn_sha"], expected_size_bytes=len(fx["syn_b"]),
        expected_config_sha256=fx["cfg_sha"], expected_metadata_sha256s=fx["meta_shas"], expected_aggregates=fx["agg"], expected_missingness=fx["miss"],
    )
    assert summary.canonical_dataset_fingerprint == "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    assert summary.row_count == 9 and summary.patient_count == 3 and meta_out == fx["meta_shas"] and cfg_out == fx["cfg_sha"]
