"""Strengthened ADD-01 remediation probes F02-F40 for M1-P4-027 through M1-P4-031 and M1-P4-034."""

from __future__ import annotations

import builtins
import copy
import hashlib
import json
import os
import sqlite3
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
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.execution_reservation import (
    ExecutionReservationLedger,
    initialize_trusted_reservation_ledger,
)
from ml.runtime_boundary import CleanupState
from scripts import launch_development_verification as launcher
from tests.test_phase4_2d1_lifecycle import _setup_mocked_d1_docker
from tests.test_phase4_2d1_preflight import _make_d1_synthetic_bundle, _make_run_payload, _valid_eff_rt

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_f01_to_f08_independent_operator_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F02-F08 (M1-P4-027 / M1-P4-034): Independent registry, parser/dispatch guards & synthetic/actual separation."""
    fx = _make_d1_synthetic_bundle(tmp_path / "auth_ok", scope=D1_SYNTHETIC_RUN_A_SCOPE)

    # F02: Supported resolver & launcher refuse caller-supplied approval/repo_root/registry overrides at API level
    with pytest.raises(TypeError):
        load_and_verify_d1_authority_bundle(  # type: ignore[call-arg]
            approval_record_path=fx["app_p"],
            policy_path=fx["pol_p"],
            source_inventory_path=fx["inv_p"],
            build_context_manifest_path=fx["man_p"],
            repo_root=fx["root"],
        )

    # F03 (strengthened): Alternative authority root, unregistered approval, & matching caller digest rejected with ZERO reserve/dispatch
    reserve_calls: list[str] = []
    dispatch_calls: list[str] = []
    orig_reserve = ExecutionReservationLedger.reserve_execution
    monkeypatch.setattr(
        ExecutionReservationLedger,
        "reserve_execution",
        lambda self, **kw: (reserve_calls.append(str(kw.get("approval_id"))), orig_reserve(self, **kw))[1],
    )
    monkeypatch.setattr(
        launcher,
        "_execute_d1_with_trusted_bundle",
        lambda *, bundle: dispatch_calls.append(bundle.approval.approval_id) or {},
    )

    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(  # type: ignore[call-arg]
            approval_id=fx["app_obj"]["approval_id"],
            repo_root=fx["root"],
            expected_registry_sha256=fx["reg_sha"],
        )
    with pytest.raises(DataPipelineError):
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id="APP-UNREGISTERED",
            expected_registry_sha256=fx["reg_sha"],
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=fx["auth_dir"],
        )
    assert reserve_calls == [] and dispatch_calls == []

    # F04: Missing operator trust anchor on supported entrypoint fails closed BEFORE any reservation or dispatch
    monkeypatch.setattr(av, "OPERATOR_TRUST_ANCHOR_PATH", tmp_path / "missing_operator_anchor.json")
    with pytest.raises(DataPipelineError) as e_f04:
        launcher.run_restricted_d1_verification(approval_id=fx["app_obj"]["approval_id"])
    assert e_f04.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert reserve_calls == [] and dispatch_calls == []

    # F05 (strengthened): Wrong registry digest fails BEFORE registry parsing; wrong approval digest fails BEFORE approval parsing
    parsed_labels: list[str] = []
    orig_parse_json = av._parse_strict_json_snapshot

    def _spy_parse_json(raw_bytes: bytes, *, doc_label: str):
        parsed_labels.append(doc_label)
        return orig_parse_json(raw_bytes, doc_label=doc_label)

    monkeypatch.setattr(av, "_parse_strict_json_snapshot", _spy_parse_json)

    # Bad registry SHA-256 -> D.1 trusted authority registry NEVER parsed
    with pytest.raises(DataPipelineError) as e_reg_sha:
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id=fx["app_obj"]["approval_id"],
            expected_registry_sha256="0" * 64,
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=fx["auth_dir"],
        )
    assert e_reg_sha.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert "D.1 trusted authority registry" not in parsed_labels

    # Bad approval SHA-256 in registry -> registry parsed once, D.1 approval record NEVER parsed
    parsed_labels.clear()
    reg_bad = json.loads(fx["reg_p"].read_text(encoding="utf-8"))
    reg_bad["registered_approvals"][fx["app_obj"]["approval_id"]]["expected_approval_sha256"] = "0" * 64
    bad_reg_dir = tmp_path / "bad_reg_auth"
    bad_reg_dir.mkdir()
    for item in fx["auth_dir"].iterdir():
        (bad_reg_dir / item.name).write_bytes(item.read_bytes())
    (bad_reg_dir / "d1_authority_registry.json").write_text(json.dumps(reg_bad), encoding="utf-8")
    bad_reg_sha = hashlib.sha256((bad_reg_dir / "d1_authority_registry.json").read_bytes()).hexdigest()
    with pytest.raises(DataPipelineError) as e_app_sha:
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id=fx["app_obj"]["approval_id"],
            expected_registry_sha256=bad_reg_sha,
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=bad_reg_dir,
        )
    assert e_app_sha.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert parsed_labels == ["D.1 trusted authority registry"]
    assert "D.1 approval record" not in parsed_labels
    assert reserve_calls == [] and dispatch_calls == []

    # F06: Verified approval bytes remain parsed bytes even if disk changes post-snapshot read
    monkeypatch.undo()
    orig_read = av.read_verified_file_snapshot_bounded
    mutated_after_snap = False

    def _spy_snap(path: Path, **kw: Any):
        nonlocal mutated_after_snap
        sha, b, sz = orig_read(path, **kw)
        if path.name == "d1_app.json" and not mutated_after_snap:
            mutated_after_snap = True
            path.write_text('{"corrupted_post_snapshot": true}', encoding="utf-8")
        return sha, b, sz

    fx_snap = _make_d1_synthetic_bundle(tmp_path / "snap_keep", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    monkeypatch.setattr(av, "read_verified_file_snapshot_bounded", _spy_snap)
    bundle_snap = _load_and_verify_d1_authority_bundle_for_synthetic_test(
        approval_id=fx_snap["app_obj"]["approval_id"],
        expected_registry_sha256=fx_snap["reg_sha"],
        synthetic_workspace_root=fx_snap["root"],
        trusted_authority_dir=fx_snap["auth_dir"],
    )
    assert bundle_snap.approval.approval_id == fx_snap["app_obj"]["approval_id"]
    monkeypatch.undo()

    # F07: Synthetic authority cannot register or authorize ACTUAL_V2_RUN_A_ESTABLISHMENT
    reg_act = json.loads(fx["reg_p"].read_text(encoding="utf-8"))
    reg_act["registered_approvals"]["APP-ACT-1"] = {
        **reg_act["registered_approvals"][fx["app_obj"]["approval_id"]],
        "approval_id": "APP-ACT-1",
        "execution_scope": ACTUAL_RUN_A_SCOPE,
    }
    act_auth_dir = tmp_path / "act_in_syn"
    act_auth_dir.mkdir()
    for item in fx["auth_dir"].iterdir():
        (act_auth_dir / item.name).write_bytes(item.read_bytes())
    (act_auth_dir / "d1_authority_registry.json").write_text(json.dumps(reg_act), encoding="utf-8")
    act_reg_sha = hashlib.sha256((act_auth_dir / "d1_authority_registry.json").read_bytes()).hexdigest()
    with pytest.raises(DataPipelineError):
        _load_and_verify_d1_authority_bundle_for_synthetic_test(
            approval_id="APP-ACT-1",
            expected_registry_sha256=act_reg_sha,
            synthetic_workspace_root=fx["root"],
            trusted_authority_dir=act_auth_dir,
        )

    # F08: Valid independently pinned synthetic approval resolves cleanly
    ok_bundle = _load_and_verify_d1_authority_bundle_for_synthetic_test(
        approval_id=fx["app_obj"]["approval_id"],
        expected_registry_sha256=fx["reg_sha"],
        synthetic_workspace_root=fx["root"],
        trusted_authority_dir=fx["auth_dir"],
    )
    assert ok_bundle.registry.trusted_ledger_store_id == fx["store_id"]


def test_f09_to_f16_trusted_ledger_and_concurrent_reservation(tmp_path: Path) -> None:
    """F10-F16 (M1-P4-028 / M1-P4-034): Ledger binding, fail-closed missing/corrupt DB, race & separate-process restart denial."""
    fx = _make_d1_synthetic_bundle(tmp_path / "led_ok", scope=D1_SYNTHETIC_RUN_A_SCOPE)

    # F10: Alternate caller-selected ledger_db_path rejected on supported launcher signature
    alt_led = tmp_path / "alternate.sqlite3"
    initialize_trusted_reservation_ledger(alt_led, store_id="ALT-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(  # type: ignore[call-arg]
            approval_id=fx["app_obj"]["approval_id"],
            repo_root=fx["root"],
            ledger_db_path=alt_led,
        )

    # F11: Uninitialized or empty SQLite DB rejected without auto-initialization
    uninit_db = tmp_path / "fresh_uninit.sqlite3"
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(uninit_db)
    empty_sqlite = tmp_path / "empty_file.sqlite3"
    sqlite3.connect(str(empty_sqlite)).close()
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(empty_sqlite)

    # F12: Missing trusted ledger fails closed
    fx["ledger_p"].unlink()
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx["app_obj"]["approval_id"],
            trusted_authority_dir=fx["auth_dir"],
            repo_root=fx["root"],
            expected_registry_sha256=fx["reg_sha"],
        )

    # F13: Corrupted trusted ledger fails closed & bytes remain untouched
    fx["ledger_p"].write_bytes(b"corrupted-not-sqlite-header-data-0000")
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(fx["ledger_p"], expected_store_id=fx["store_id"], expected_domain="SYNTHETIC_D1_LEDGER")
    assert fx["ledger_p"].read_bytes() == b"corrupted-not-sqlite-header-data-0000"

    bad_store_p = tmp_path / "wrong_store.sqlite3"
    initialize_trusted_reservation_ledger(bad_store_p, store_id="OTHER-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(bad_store_p, expected_store_id=fx["store_id"], expected_domain="SYNTHETIC_D1_LEDGER")
    with pytest.raises(DataPipelineError):
        ExecutionReservationLedger(bad_store_p, expected_store_id="OTHER-STORE", expected_domain="ACTUAL_D1_LEDGER")

    # F14: Real multi-process contention on initialized store -> exactly 1 WIN & 1 DENIED
    race_db = tmp_path / "f14_race.sqlite3"
    initialize_trusted_reservation_ledger(race_db, store_id="F14-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    worker = (
        "import sys; from pathlib import Path\n"
        "from ml.execution_reservation import ExecutionReservationLedger\n"
        "from ml.data_errors import DataPipelineError\n"
        "led = ExecutionReservationLedger(Path(sys.argv[1]), expected_store_id='F14-STORE', expected_domain='SYNTHETIC_D1_LEDGER')\n"
        "try:\n"
        "    led.reserve_execution(approval_id='F14-APP', verification_run_id='F14-RUN-' + sys.argv[2], execution_scope='STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A', approval_sha256='a'*64)\n"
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

    # F15 (strengthened): Separate OS subprocess restart targeting consumed store denies reuse with zero execution dispatch
    restart_worker = (
        "import sys; from pathlib import Path\n"
        "from ml.execution_reservation import ExecutionReservationLedger\n"
        "from ml.data_errors import DataPipelineError\n"
        "led = ExecutionReservationLedger(Path(sys.argv[1]), expected_store_id='F14-STORE', expected_domain='SYNTHETIC_D1_LEDGER')\n"
        "dispatched = False\n"
        "try:\n"
        "    led.reserve_execution(approval_id='F14-APP', verification_run_id='F14-RUN-RESTART', execution_scope='STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A', approval_sha256='a'*64)\n"
        "    dispatched = True\n"
        "    print('UNEXPECTED_ALLOW')\n"
        "except DataPipelineError as exc:\n"
        "    assert not dispatched\n"
        "    print(f'RESTART_DENIED:{exc.code.value}')\n"
    )
    pr = subprocess.run([sys.executable, "-c", restart_worker, str(race_db)], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=15)
    assert pr.returncode == 0 and "RESTART_DENIED:DATA_ACCESS_DENIED" in pr.stdout

    # F16: Distinct approval F16-APP reserves independently on durable store
    reopened = ExecutionReservationLedger(race_db, expected_store_id="F14-STORE", expected_domain="SYNTHETIC_D1_LEDGER")
    res_16 = reopened.reserve_execution(approval_id="F16-APP", verification_run_id="F16-RUN-1", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="b" * 64)
    assert res_16["state"] == "RESERVED"
    assert reopened.get_record("F14-APP")["state"] == "RESERVED"


def test_f17_to_f24_creation_interruption_and_reconciliation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F18-F24 (M1-P4-029 / M1-P4-034, mocked Docker): Full trace creation-intent, engine outage, and positive absence lifecycle."""
    db_p = tmp_path / "f17_24.sqlite3"
    initialize_trusted_reservation_ledger(db_p, store_id="INT-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    led = ExecutionReservationLedger(db_p, expected_store_id="INT-STORE", expected_domain="SYNTHETIC_D1_LEDGER")
    img_id = "sha256:" + "d" * 64

    # F21: CREATION_PENDING with missing stored ID reconciles matched container cleanly
    led.reserve_execution(approval_id="APP-CP-1", verification_run_id="RUN-CP-1", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="a" * 64, expected_image_id=img_id)
    led.mark_creation_pending(approval_id="APP-CP-1", verification_run_id="RUN-CP-1", container_name="ckd-m1-d1-cp1", expected_image_id=img_id)
    matched_cid = "e" * 64
    rec21 = led.reconcile_interrupted(
        approval_id="APP-CP-1",
        container_cleanup_fn=lambda cid: {"cleanup_state": CleanupState.REMOVED_VERIFIED.value, "container_id": cid},
        container_reconcile_fn=lambda rec: {"cleanup_state": CleanupState.REMOVED_VERIFIED.value, "container_id": matched_cid},
    )
    assert rec21["state"] == "INTERRUPTED_OR_UNKNOWN" and rec21["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value and rec21["container_id"] == matched_cid

    # F22 (strengthened): Explicit engine outage via reconcile_container_by_execution_identity keeps CLEANUP_STATE_UNKNOWN (no false absence, no stop/rm, no retry)
    outage_cmds: list[list[str]] = []

    def _engine_outage_sub(cmd: list[str], **_kw: Any):
        outage_cmds.append(cmd)
        if cmd[:2] == ["docker", "info"]:
            return (1, b"", b"Cannot connect to Docker daemon")
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            raise AssertionError("Must not issue cleanup commands during engine outage!")
        return (1, b"", b"engine down")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", _engine_outage_sub)
    outage_rec = led.reserve_execution(approval_id="APP-OUTAGE-22", verification_run_id="RUN-OUTAGE-22", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="a" * 64, expected_image_id=img_id)
    assert outage_rec["state"] == "RESERVED"
    led.mark_creation_pending(approval_id="APP-OUTAGE-22", verification_run_id="RUN-OUTAGE-22", container_name="ckd-m1-d1-out22", expected_image_id=img_id)
    rec22 = led.reconcile_interrupted(
        approval_id="APP-OUTAGE-22",
        container_cleanup_fn=lambda cid: {"cleanup_state": CleanupState.REMOVED_VERIFIED.value},
        container_reconcile_fn=lambda rec: launcher.reconcile_container_by_execution_identity(
            container_name=rec["container_name"],
            expected_run_id=rec["verification_run_id"],
            expected_image_id=img_id,
        ),
    )
    assert rec22["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value and rec22["state"] == "INTERRUPTED_OR_UNKNOWN"
    assert outage_cmds == [["docker", "info", "--format", "{{.OSType}}"]]
    monkeypatch.undo()

    # F18 & F19: CREATION_PENDING persisted strictly BEFORE docker create; lost create response recovers cid by run label
    fx_lost = _make_d1_synthetic_bundle(tmp_path / "lost_create", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_lost)
    orig_subprocess = launcher.run_bounded_subprocess
    lost_cid = "f" * 64
    order_log: list[str] = []
    orig_mark_cp = ExecutionReservationLedger.mark_creation_pending
    monkeypatch.setattr(ExecutionReservationLedger, "mark_creation_pending", lambda self, **kw: (order_log.append("mark_creation_pending"), orig_mark_cp(self, **kw))[1])

    def _lost_create_sub(cmd: list[str], **kw: Any):
        if cmd[:2] == ["docker", "create"]:
            order_log.append("docker_create")
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "simulated lost docker create response")
        if cmd[:2] == ["docker", "ps"]:
            return (0, json.dumps({"ID": lost_cid}).encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == lost_cid:
            c_rec = ExecutionReservationLedger(fx_lost["ledger_p"]).get_record(fx_lost["app_obj"]["approval_id"])
            assert c_rec is not None and c_rec["state"] == "CREATION_PENDING"
            return (0, json.dumps([{"Id": lost_cid, "Name": f"/{c_rec['container_name']}", "Image": fx_lost["app_obj"]["approved_image_id"], "Config": {"Labels": {"ckd_d1_run_id": fx_lost["app_obj"]["verification_run_id"]}}}]).encode(), b"")
        if cmd[:2] == ["docker", "start"]:
            raise AssertionError("Container MUST NOT start if create/bind failed!")
        return orig_subprocess(cmd, **kw)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", _lost_create_sub)
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_lost["app_obj"]["approval_id"],
            trusted_authority_dir=fx_lost["auth_dir"],
            repo_root=fx_lost["root"],
            expected_registry_sha256=fx_lost["reg_sha"],
        )
    assert order_log[:2] == ["mark_creation_pending", "docker_create"]
    saved_lost = ExecutionReservationLedger(fx_lost["ledger_p"]).get_record(fx_lost["app_obj"]["approval_id"])
    assert saved_lost is not None and saved_lost["container_id"] == lost_cid
    monkeypatch.undo()

    # F20 (strengthened): Inject bind_container failure & assert complete mocked Docker command trace (NO start, consumption preserved)
    fx_bind = _make_d1_synthetic_bundle(tmp_path / "bind_fail", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_bind)
    base_sub_f20 = launcher.run_bounded_subprocess
    bind_cmds: list[list[str]] = []

    def _trace_f20_sub(cmd: list[str], **kw: Any):
        bind_cmds.append(cmd)
        if cmd[:2] == ["docker", "start"]:
            raise AssertionError("docker start must NEVER execute when bind_container fails!")
        return base_sub_f20(cmd, **kw)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", _trace_f20_sub)
    monkeypatch.setattr(ExecutionReservationLedger, "bind_container", lambda self, **kw: (_ for _ in ()).throw(DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "db bind error")))
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_bind["app_obj"]["approval_id"],
            trusted_authority_dir=fx_bind["auth_dir"],
            repo_root=fx_bind["root"],
            expected_registry_sha256=fx_bind["reg_sha"],
        )
    cmd_prefixes = [c[:2] for c in bind_cmds]
    assert ["docker", "create"] in cmd_prefixes and ["docker", "start"] not in cmd_prefixes
    assert ["docker", "ps"] in cmd_prefixes
    bind_rec = ExecutionReservationLedger(fx_bind["ledger_p"]).get_record(fx_bind["app_obj"]["approval_id"])
    assert bind_rec is not None and bind_rec["state"] in ("FAILED", "INTERRUPTED_OR_UNKNOWN")
    monkeypatch.undo()

    # F23: Conflicting container identity in docker ps does NOT stop/remove unrelated container
    stopped_or_removed: list[list[str]] = []

    def _conflict_sub(cmd: list[str], **kw: Any):
        if cmd[:2] == ["docker", "info"]:
            return (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, json.dumps({"ID": "c" * 64}).encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == "c" * 64:
            return (0, json.dumps([{"Id": "c" * 64, "Name": "/unrelated", "Image": "sha256:" + "0" * 64, "Config": {"Labels": {"ckd_d1_run_id": "OTHER"}}}]).encode(), b"")
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            stopped_or_removed.append(cmd)
        return (0, b"", b"")

    monkeypatch.setattr(launcher, "run_bounded_subprocess", _conflict_sub)
    res_conf = launcher.reconcile_container_by_execution_identity(container_name="ckd-m1-d1-mine", expected_run_id="RUN-MINE", expected_image_id=img_id)
    assert res_conf["cleanup_state"] == CleanupState.CLEANUP_STATE_UNKNOWN.value and stopped_or_removed == []
    monkeypatch.undo()

    # F24 (strengthened): Positive absence exercised through full launcher lifecycle leaves approval consumed
    fx_abs = _make_d1_synthetic_bundle(tmp_path / "f24_absent_lifecycle", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_abs)
    base_abs_sub = launcher.run_bounded_subprocess
    abs_trace: list[list[str]] = []

    def _abs_lifecycle_sub(cmd: list[str], **kw: Any):
        abs_trace.append(cmd)
        if cmd[:2] == ["docker", "create"]:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "daemon did not create container")
        return base_abs_sub(cmd, **kw)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", _abs_lifecycle_sub)
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_abs["app_obj"]["approval_id"],
            trusted_authority_dir=fx_abs["auth_dir"],
            repo_root=fx_abs["root"],
            expected_registry_sha256=fx_abs["reg_sha"],
        )
    abs_rec = ExecutionReservationLedger(fx_abs["ledger_p"]).get_record(fx_abs["app_obj"]["approval_id"])
    assert abs_rec is not None and abs_rec["cleanup_state"] == "NO_CONTAINER_CREATED" and abs_rec["state"] == "FAILED"
    assert any(c[:2] == ["docker", "ps"] for c in abs_trace)
    assert any(c[:2] == ["docker", "inspect"] and str(c[2]).startswith("ckd-m1-d1-") for c in abs_trace)
    # Subsequent reuse attempt fails closed
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_abs["app_obj"]["approval_id"],
            trusted_authority_dir=fx_abs["auth_dir"],
            repo_root=fx_abs["root"],
            expected_registry_sha256=fx_abs["reg_sha"],
        )


def test_f25_to_f40_preopen_boundary_and_snapshot_ordering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F26-F40 (M1-P4-030, M1-P4-031, M1-P4-034): Multi-mechanism dataset open spies & per-schema pre-parse guards."""
    fx = _make_d1_synthetic_bundle(tmp_path / "f25_40", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    dataset_events: list[str] = []
    syn_resolved = str(fx["syn_p"].resolve(strict=False))

    def _is_target_dataset(p: Any) -> bool:
        try:
            ps = str(Path(p).resolve(strict=False))
            return ps == syn_resolved or "actual_train.csv" in str(p)
        except Exception:
            return "actual_train.csv" in str(p)

    orig_os_open = os.open
    orig_builtin_open = builtins.open
    orig_path_open = Path.open
    orig_read_bytes = Path.read_bytes
    orig_read_text = Path.read_text
    parse_calls: list[str] = []
    orig_verify_parsed = av.verify_parsed_bytes_internal_only

    monkeypatch.setattr(os, "open", lambda p, f, *a, **kw: (dataset_events.append(f"os.open:{p}") if _is_target_dataset(p) else None, orig_os_open(p, f, *a, **kw))[1])
    monkeypatch.setattr(builtins, "open", lambda p, *a, **kw: (dataset_events.append(f"open:{p}") if _is_target_dataset(p) else None, orig_builtin_open(p, *a, **kw))[1])
    monkeypatch.setattr(Path, "open", lambda self, *a, **kw: (dataset_events.append(f"Path.open:{self}") if _is_target_dataset(self) else None, orig_path_open(self, *a, **kw))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda self: (dataset_events.append(f"Path.read_bytes:{self}") if _is_target_dataset(self) else None, orig_read_bytes(self))[1])
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **kw: (dataset_events.append(f"Path.read_text:{self}") if _is_target_dataset(self) else None, orig_read_text(self, *a, **kw))[1])
    monkeypatch.setattr(av, "verify_parsed_bytes_internal_only", lambda *a, **kw: (parse_calls.append("called"), orig_verify_parsed(*a, **kw))[1])

    monkeypatch.setattr(av, "CONTAINER_FIXED_ACTUAL_INPUT", fx["syn_p"])
    monkeypatch.setattr(av, "CONTAINER_FIXED_CONFIG_PATH", fx["root"] / "configs/ml/development.yaml")
    monkeypatch.setattr(av, "CONTAINER_FIXED_SCHEMA_ROOT", fx["root"] / "data/schema")
    orig_path_cls = av.Path
    monkeypatch.setattr(av, "Path", lambda p_arg: fx["root"] if str(p_arg) == "/workspace" else orig_path_cls(p_arg))

    # F26/F27 (strengthened): Host invocation rejected BEFORE any dataset open/read/parse/fingerprint
    with pytest.raises(DataPipelineError) as e_f26:
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s=fx["meta_shas"],
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert e_f26.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert dataset_events == [] and parse_calls == []

    # F29: Caller-supplied forged effective_runtime rejected BEFORE open/parse
    with pytest.raises(DataPipelineError):
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s=fx["meta_shas"],
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
            effective_runtime=_valid_eff_rt(),
        )
    assert dataset_events == [] and parse_calls == []

    # F30: Actual execution scope rejected BEFORE open even when runtime checks mocked
    monkeypatch.setattr(av, "verify_effective_runtime_controls", lambda **_kw: _valid_eff_rt())
    monkeypatch.setattr(av, "verify_forbidden_canaries", lambda: {"passed": True, "checked_paths_count": 7})
    with pytest.raises(DataPipelineError):
        execute_fixed_actual_container_verification(
            execution_scope=ACTUAL_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s=fx["meta_shas"],
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert dataset_events == [] and parse_calls == []

    # F28 & F31 (strengthened): Failed effective runtime or missing nosuid/nodev aborts with 0 dataset reads/parses
    for bad_key in ("passed", "tmpfs_nosuid_verified", "tmpfs_nodev_verified"):
        bad_eff = _valid_eff_rt()
        bad_eff[bad_key] = False
        monkeypatch.setattr(av, "verify_effective_runtime_controls", lambda _e=bad_eff, **_kw: _e)
        with pytest.raises(DataPipelineError):
            execute_fixed_actual_container_verification(
                execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
                expected_raw_sha256=fx["syn_sha"],
                expected_size_bytes=len(fx["syn_b"]),
                expected_config_sha256=fx["cfg_sha"],
                expected_metadata_sha256s=fx["meta_shas"],
                expected_aggregates=fx["agg"],
                expected_missingness=fx["miss"],
            )
        assert dataset_events == [] and parse_calls == []

    # F34: Incorrect config digest rejected BEFORE YAML parser invoked and BEFORE dataset open
    monkeypatch.setattr(av, "verify_effective_runtime_controls", lambda **_kw: _valid_eff_rt())
    yaml_calls: list[bool] = []
    monkeypatch.setattr(av.yaml, "load", lambda *_a, **_kw: (yaml_calls.append(True), None)[1])
    with pytest.raises(DataPipelineError) as e_cfg:
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256="9" * 64,
            expected_metadata_sha256s=fx["meta_shas"],
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert e_cfg.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
    assert yaml_calls == [] and dataset_events == [] and parse_calls == []

    # F35, F36, F37 (strengthened): Each metadata doc mismatch fails BEFORE its specific parser is invoked & BEFORE dataset open
    monkeypatch.undo()
    monkeypatch.setattr(os, "open", lambda p, f, *a, **kw: (dataset_events.append(f"os.open:{p}") if _is_target_dataset(p) else None, orig_os_open(p, f, *a, **kw))[1])
    monkeypatch.setattr(av, "CONTAINER_FIXED_ACTUAL_INPUT", fx["syn_p"])
    monkeypatch.setattr(av, "CONTAINER_FIXED_CONFIG_PATH", fx["root"] / "configs/ml/development.yaml")
    monkeypatch.setattr(av, "CONTAINER_FIXED_SCHEMA_ROOT", fx["root"] / "data/schema")
    monkeypatch.setattr(av, "Path", lambda p_arg: fx["root"] if str(p_arg) == "/workspace" else orig_path_cls(p_arg))
    monkeypatch.setattr(av, "verify_effective_runtime_controls", lambda **_kw: _valid_eff_rt())
    monkeypatch.setattr(av, "verify_forbidden_canaries", lambda: {"passed": True, "checked_paths_count": 7})
    monkeypatch.setattr(av, "verify_parsed_bytes_internal_only", lambda *a, **kw: (parse_calls.append("called"), orig_verify_parsed(*a, **kw))[1])

    orig_json_loads = av.json.loads
    orig_dict_reader = av.csv.DictReader
    parsed_meta_calls: list[str] = []

    def _spy_json_loads(s: Any, *a: Any, **kw: Any) -> Any:
        parsed_meta_calls.append("json.loads:" + str(s)[:40])
        return orig_json_loads(s, *a, **kw)

    def _spy_dict_reader(f: Any, *a: Any, **kw: Any) -> Any:
        parsed_meta_calls.append("csv.DictReader")
        return orig_dict_reader(f, *a, **kw)

    monkeypatch.setattr(av.json, "loads", _spy_json_loads)
    monkeypatch.setattr(av.csv, "DictReader", _spy_dict_reader)

    # F35: Wrong feature_schema.json digest -> json.loads NEVER called on feature_schema or target_schema, csv.DictReader NEVER called
    parsed_meta_calls.clear()
    with pytest.raises(DataPipelineError) as e_fs:
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s={**fx["meta_shas"], "feature_schema.json": "7" * 64},
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert e_fs.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
    assert parsed_meta_calls == [] and dataset_events == [] and parse_calls == []

    # F36: Wrong feature_dictionary.csv digest -> csv.DictReader NEVER called
    parsed_meta_calls.clear()
    with pytest.raises(DataPipelineError) as e_fd:
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s={**fx["meta_shas"], "feature_dictionary.csv": "7" * 64},
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert e_fd.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
    assert "csv.DictReader" not in parsed_meta_calls and dataset_events == [] and parse_calls == []

    # F37: Wrong target_schema.json digest -> target_schema never parsed via json.loads (only earlier feature_schema parsed), 0 dataset reads
    parsed_meta_calls.clear()
    with pytest.raises(DataPipelineError) as e_ts:
        execute_fixed_actual_container_verification(
            execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
            expected_raw_sha256=fx["syn_sha"],
            expected_size_bytes=len(fx["syn_b"]),
            expected_config_sha256=fx["cfg_sha"],
            expected_metadata_sha256s={**fx["meta_shas"], "target_schema.json": "7" * 64},
            expected_aggregates=fx["agg"],
            expected_missingness=fx["miss"],
        )
    assert e_ts.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH
    assert not any("primary_target" in call for call in parsed_meta_calls) and dataset_events == [] and parse_calls == []

    # F38 & F39: Disk mutation AFTER snapshot verification cannot alter parsed bytes; F32 & F40 match exact canonical fingerprint
    monkeypatch.setattr(av.json, "loads", orig_json_loads)
    monkeypatch.setattr(av.csv, "DictReader", orig_dict_reader)
    orig_snap_fn = av.read_verified_file_snapshot_bounded

    def _mutate_post_snap(path: Path, **kw: Any):
        sha, raw, sz = orig_snap_fn(path, **kw)
        if path.name in ("development.yaml", "feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
            path.write_text("CORRUPTED_POST_SNAPSHOT", encoding="utf-8")
        return sha, raw, sz

    monkeypatch.setattr(av, "read_verified_file_snapshot_bounded", _mutate_post_snap)
    summary, eff_out, meta_out, cfg_out = execute_fixed_actual_container_verification(
        execution_scope=D1_SYNTHETIC_RUN_A_SCOPE,
        expected_raw_sha256=fx["syn_sha"],
        expected_size_bytes=len(fx["syn_b"]),
        expected_config_sha256=fx["cfg_sha"],
        expected_metadata_sha256s=fx["meta_shas"],
        expected_aggregates=fx["agg"],
        expected_missingness=fx["miss"],
    )
    assert summary.canonical_dataset_fingerprint == "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    assert meta_out == fx["meta_shas"] and cfg_out == fx["cfg_sha"] and eff_out["passed"] is True
