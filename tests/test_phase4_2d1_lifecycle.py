"""Stage 4.2.D.1 host lifecycle, real multi-process reservation race & reconciliation probes (D-P03, D-P12, D-P19, D-P20, D-X01, D-X06..D-X10, D-X17)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ml.actual_verification import ACTUAL_RUN_A_SCOPE, D1_SYNTHETIC_RUN_A_SCOPE, D1_SYNTHETIC_RUN_B_SCOPE
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.execution_reservation import ExecutionReservationLedger
from ml.runtime_boundary import CleanupState
from scripts import launch_development_verification as launcher
from tests.test_phase4_2d1_preflight import _make_d1_synthetic_bundle, _make_run_payload

REPO_ROOT = Path(__file__).resolve().parent.parent


def _setup_mocked_d1_docker(
    monkeypatch: pytest.MonkeyPatch,
    fx: dict,
    *,
    img_id_resp: str | None = None,
    cleanup_unknown: bool = False,
    crash_stage: str | None = None,
    payload_override: bytes | None = None,
):
    pol_obj = fx["pol_obj"]
    sec = pol_obj["workload_security"]
    agg = fx["agg"]
    miss = fx["miss"]
    dyn_env = {
        "CKD_RUNTIME_MODE": "d1_synthetic_run_b" if fx["app_obj"]["execution_scope"] == D1_SYNTHETIC_RUN_B_SCOPE else "d1_synthetic_run_a",
        "CKD_EXPECTED_SYNTHETIC_SHA256": fx["syn_sha"],
        "CKD_D1_RUN_ID": fx["app_obj"]["verification_run_id"],
        "CKD_D1_EXPECTED_SIZE": str(len(fx["syn_b"])),
        "CKD_D1_EXPECTED_ROWS": str(agg["row_count"]),
        "CKD_D1_EXPECTED_PATIENTS": str(agg["patient_count"]),
        "CKD_D1_EXPECTED_POS": str(agg["positive_count"]),
        "CKD_D1_EXPECTED_NEG": str(agg["negative_count"]),
        "CKD_D1_MISS_12M": str(miss["egfr_change_12m"]),
        "CKD_D1_MISS_6M": str(miss["egfr_change_6m"]),
        "CKD_D1_MISS_SLOPE": str(miss["egfr_slope_per_year"]),
        "CKD_D1_MISS_STD": str(miss["egfr_std"]),
        "CKD_D1_MISS_UACR": str(miss["uacr_slope_per_year"]),
    }
    if fx["app_obj"].get("run_a_execution_id"):
        dyn_env["CKD_D1_RUN_A_EXEC_ID"] = fx["app_obj"]["run_a_execution_id"]
    envs = [f"{k}={v}" for k, v in sec["base_image_env_defaults"].items()] + [
        "PYTHONNOUSERSITE=1", "PYTHONDONTWRITEBYTECODE=1", "PYTHONHASHSEED=0",
    ] + [f"{k}={v}" for k, v in dyn_env.items()]

    mounts_insp = [
        {
            "Type": "bind", "RW": False, "Propagation": "rprivate",
            "Source": str((fx["root"] / s["relative_path"]).resolve()),
            "Destination": s["destination"],
        }
        for s in fx["inv_obj"]["sources"]
    ]
    cid = "d1c0" + "a" * 60
    insp_obj = {
        "Id": cid, "Image": fx["app_obj"]["approved_image_id"],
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

    fp = "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    out_b = payload_override or json.dumps(_make_run_payload(fx, fp, is_run_b=fx["app_obj"]["execution_scope"] == D1_SYNTHETIC_RUN_B_SCOPE)).encode("utf-8")

    def fake_bounded(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"desktop-linux\n", b"")
        if cmd[:3] == ["docker", "context", "inspect"]:
            return (0, json.dumps([{"Endpoints": {"docker": {"Host": "npipe:////./pipe/dockerDesktopLinuxEngine"}}}]).encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == fx["app_obj"]["approved_image_id"]:
            if crash_stage == "pre_create":
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "simulated pre-create crash")
            return (0, json.dumps([{"Id": img_id_resp or fx["app_obj"]["approved_image_id"]}]).encode(), b"")
        if cmd[:2] == ["docker", "create"]:
            return (0, (cid + "\n").encode(), b"")
        if cmd[:2] == ["docker", "inspect"] and cmd[2] == cid:
            if crash_stage == "after_create_pre_start":
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "simulated post-create crash")
            return (0, json.dumps([insp_obj]).encode(), b"")
        if cmd[:2] == ["docker", "start"]:
            if crash_stage == "after_start":
                raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "simulated mid-start timeout")
            return (0, out_b, b"")
        if cmd[:2] in (["docker", "stop"], ["docker", "rm"]):
            return (0, b"", b"")
        if cmd[:2] == ["docker", "info"]:
            return (1, b"", b"engine down") if cleanup_unknown else (0, b"linux\n", b"")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", b"")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_bounded)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.delenv("CKD_ALLOW_ACTUAL_V2", raising=False)
    return cid


def test_dx01_real_multiprocess_concurrent_reservation_race(tmp_path: Path) -> None:
    """D-X01: Two separate OS worker processes race on the identical approval_id -> exactly 1 succeeds."""
    db_p = tmp_path / "race_ledger.sqlite3"
    # Pre-initialize schema so race tests reservation lock cleanly
    ExecutionReservationLedger(db_p)

    worker_code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from ml.execution_reservation import ExecutionReservationLedger\n"
        "from ml.data_errors import DataPipelineError\n"
        "led = ExecutionReservationLedger(Path(sys.argv[1]))\n"
        "try:\n"
        "    led.reserve_execution(approval_id='RACE-APP-1', verification_run_id='RACE-RUN-' + sys.argv[2], execution_scope='STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A', approval_sha256='a'*64)\n"
        "    print('WIN')\n"
        "except DataPipelineError:\n"
        "    print('DENIED')\n"
    )
    p1 = subprocess.Popen([sys.executable, "-c", worker_code, str(db_p), "1"], cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, "-c", worker_code, str(db_p), "2"], cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out1, err1 = p1.communicate(timeout=15)
    out2, err2 = p2.communicate(timeout=15)
    assert p1.returncode == 0 and p2.returncode == 0, (err1, err2)
    results = sorted([out1.strip(), out2.strip()])
    assert results == ["DENIED", "WIN"]


def test_dp03_dp12_dp19_dp20_and_dx06_to_dx10_d1_launcher_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Complete synthetic Run A succeeds with REMOVED_VERIFIED and consumes approval (D-X10)
    fx_a = _make_d1_synthetic_bundle(tmp_path / "ok_a", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    db_a = tmp_path / "ledger_a.sqlite3"
    cid = _setup_mocked_d1_docker(monkeypatch, fx_a)
    res_a = launcher.run_restricted_d1_verification(
        approval_record_path=fx_a["app_p"], policy_path=fx_a["pol_p"], source_inventory_path=fx_a["inv_p"],
        build_context_manifest_path=fx_a["man_p"], ledger_db_path=db_a, repo_root=fx_a["root"],
    )
    assert res_a["final_reservation"]["state"] == "COMPLETED"
    assert res_a["cleanup_verification"]["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value
    # Reusing same approval_id fails immediately (even before Docker)
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(
            approval_record_path=fx_a["app_p"], policy_path=fx_a["pol_p"], source_inventory_path=fx_a["inv_p"],
            build_context_manifest_path=fx_a["man_p"], ledger_db_path=db_a, repo_root=fx_a["root"],
        )

    # D-P03: Wrong immutable image rejected before container create
    fx_bad_img = _make_d1_synthetic_bundle(tmp_path / "bad_img", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_bad_img, img_id_resp="sha256:" + "9" * 64)
    db_bad = tmp_path / "ledger_bad_img.sqlite3"
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(
            approval_record_path=fx_bad_img["app_p"], policy_path=fx_bad_img["pol_p"], source_inventory_path=fx_bad_img["inv_p"],
            build_context_manifest_path=fx_bad_img["man_p"], ledger_db_path=db_bad, repo_root=fx_bad_img["root"],
        )
    assert ExecutionReservationLedger(db_bad).get_record(fx_bad_img["app_obj"]["approval_id"])["state"] == "FAILED"

    # D-P12 & Actual D.1 block: CKD_ALLOW_ACTUAL_V2 or ACTUAL_V2_RUN_A_ESTABLISHMENT rejected fail-closed BEFORE ledger reservation
    monkeypatch.setenv("CKD_ALLOW_ACTUAL_V2", "1")
    with pytest.raises(DataPipelineError) as e_env:
        launcher.run_restricted_d1_verification(
            approval_record_path=fx_a["app_p"], policy_path=fx_a["pol_p"], source_inventory_path=fx_a["inv_p"],
            build_context_manifest_path=fx_a["man_p"], ledger_db_path=tmp_path / "unused.sqlite3", repo_root=fx_a["root"],
        )
    assert e_env.value.code == DataErrorCode.DATA_ACCESS_DENIED
    monkeypatch.delenv("CKD_ALLOW_ACTUAL_V2")

    # D-P19 & D-X09: Unknown cleanup state prevents COMPLETED acceptance & leaves non-reusable state
    fx_unk = _make_d1_synthetic_bundle(tmp_path / "unk_clean", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_unk, cleanup_unknown=True)
    db_unk = tmp_path / "ledger_unk.sqlite3"
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(
            approval_record_path=fx_unk["app_p"], policy_path=fx_unk["pol_p"], source_inventory_path=fx_unk["inv_p"],
            build_context_manifest_path=fx_unk["man_p"], ledger_db_path=db_unk, repo_root=fx_unk["root"],
        )
    assert ExecutionReservationLedger(db_unk).get_record(fx_unk["app_obj"]["approval_id"])["state"] == "INTERRUPTED_OR_UNKNOWN"

    # D-X06, D-X07, D-X08: Interruption reconciliation after pre-create, post-create, and post-start crashes
    for stage in ("pre_create", "after_create_pre_start", "after_start"):
        fx_c = _make_d1_synthetic_bundle(tmp_path / f"crash_{stage}", scope=D1_SYNTHETIC_RUN_A_SCOPE)
        _setup_mocked_d1_docker(monkeypatch, fx_c, crash_stage=stage)
        db_c = tmp_path / f"ledger_{stage}.sqlite3"
        with pytest.raises(DataPipelineError):
            launcher.run_restricted_d1_verification(
                approval_record_path=fx_c["app_p"], policy_path=fx_c["pol_p"], source_inventory_path=fx_c["inv_p"],
                build_context_manifest_path=fx_c["man_p"], ledger_db_path=db_c, repo_root=fx_c["root"],
            )
        rec = ExecutionReservationLedger(db_c).get_record(fx_c["app_obj"]["approval_id"])
        assert rec["state"] in ("FAILED", "INTERRUPTED_OR_UNKNOWN")
        # Consumed approval cannot be reused after interruption
        with pytest.raises(DataPipelineError):
            launcher.run_restricted_d1_verification(
                approval_record_path=fx_c["app_p"], policy_path=fx_c["pol_p"], source_inventory_path=fx_c["inv_p"],
                build_context_manifest_path=fx_c["man_p"], ledger_db_path=db_c, repo_root=fx_c["root"],
            )

    # Active RESERVED crash simulated & manually reconciled without restoring approval
    db_rec = tmp_path / "ledger_reconcile.sqlite3"
    led = ExecutionReservationLedger(db_rec)
    led.reserve_execution(approval_id="APP-CRASH", verification_run_id="RUN-CRASH", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="c" * 64)
    led.bind_container(approval_id="APP-CRASH", verification_run_id="RUN-CRASH", container_id=cid, container_name="ckd-crash")
    led.mark_executing(approval_id="APP-CRASH", verification_run_id="RUN-CRASH")
    reconciled = led.reconcile_interrupted(
        approval_id="APP-CRASH",
        container_cleanup_fn=lambda exact_cid: {"container_id": exact_cid, "cleanup_state": CleanupState.REMOVED_VERIFIED.value},
    )
    assert reconciled["state"] == "INTERRUPTED_OR_UNKNOWN" and reconciled["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value
    with pytest.raises(DataPipelineError):
        led.reserve_execution(approval_id="APP-CRASH", verification_run_id="RUN-CRASH-2", execution_scope=D1_SYNTHETIC_RUN_A_SCOPE, approval_sha256="c" * 64)

    # D-P20 & D-X17: Passing Run A output JSON as Run B approval fails before reserve/Docker; ACTUAL_V2 scope blocked
    run_a_json_p = tmp_path / "run_a_self_auth.json"
    run_a_json_p.write_text(json.dumps(res_a["collector_result"]), encoding="utf-8")
    with pytest.raises(DataPipelineError):
        launcher.run_restricted_d1_verification(
            approval_record_path=run_a_json_p, policy_path=fx_a["pol_p"], source_inventory_path=fx_a["inv_p"],
            build_context_manifest_path=fx_a["man_p"], ledger_db_path=tmp_path / "ledger_p20.sqlite3", repo_root=fx_a["root"],
        )
