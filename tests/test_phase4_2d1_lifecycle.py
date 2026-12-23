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
from ml.execution_reservation import ExecutionReservationLedger, initialize_trusted_reservation_ledger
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
        "CKD_D1_EXPECTED_CONFIG_SHA256": fx["cfg_sha"],
        "CKD_D1_EXPECTED_META_FS_SHA256": fx["meta_shas"]["feature_schema.json"],
        "CKD_D1_EXPECTED_META_FD_SHA256": fx["meta_shas"]["feature_dictionary.csv"],
        "CKD_D1_EXPECTED_META_TS_SHA256": fx["meta_shas"]["target_schema.json"],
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
        if cmd[:2] == ["docker", "inspect"] and str(cmd[2]).startswith("ckd-m1-d1-"):
            return (1, b"", b"Error: No such container")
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
    """D-X01 & F14: Two separate OS worker processes race on identical approval_id -> exactly 1 succeeds."""
    db_p = tmp_path / "race_ledger.sqlite3"
    initialize_trusted_reservation_ledger(db_p, store_id="RACE-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")

    worker_code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from ml.execution_reservation import ExecutionReservationLedger\n"
        "from ml.data_errors import DataPipelineError\n"
        "led = ExecutionReservationLedger(Path(sys.argv[1]), expected_store_id='RACE-STORE', expected_domain='SYNTHETIC_D1_LEDGER')\n"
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
    # Supported entrypoint refuses caller-supplied approval/repo_root/ledger arguments at signature level (M1-P4-032)
    fx_a = _make_d1_synthetic_bundle(tmp_path / "ok_a", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    with pytest.raises(TypeError):
        launcher.run_restricted_d1_verification(  # type: ignore[call-arg]
            approval_record_path=fx_a["app_p"], policy_path=fx_a["pol_p"], source_inventory_path=fx_a["inv_p"],
            build_context_manifest_path=fx_a["man_p"], ledger_db_path=fx_a["ledger_p"], repo_root=fx_a["root"],
        )

    # Complete synthetic Run A succeeds with REMOVED_VERIFIED and consumes approval (D-X10)
    cid = _setup_mocked_d1_docker(monkeypatch, fx_a)
    res_a = launcher._run_restricted_d1_verification_synthetic_harness(
        approval_id=fx_a["app_obj"]["approval_id"],
        trusted_authority_dir=fx_a["auth_dir"],
        repo_root=fx_a["root"],
        expected_registry_sha256=fx_a["reg_sha"],
    )
    assert res_a["final_reservation"]["state"] == "COMPLETED"
    assert res_a["cleanup_verification"]["cleanup_state"] == CleanupState.REMOVED_VERIFIED.value
    # Reusing same approval_id fails immediately
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_a["app_obj"]["approval_id"],
            trusted_authority_dir=fx_a["auth_dir"],
            repo_root=fx_a["root"],
            expected_registry_sha256=fx_a["reg_sha"],
        )

    # D-P03: Wrong immutable image rejected before container create
    fx_bad_img = _make_d1_synthetic_bundle(tmp_path / "bad_img", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_bad_img, img_id_resp="sha256:" + "9" * 64)
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_bad_img["app_obj"]["approval_id"],
            trusted_authority_dir=fx_bad_img["auth_dir"],
            repo_root=fx_bad_img["root"],
            expected_registry_sha256=fx_bad_img["reg_sha"],
        )
    assert ExecutionReservationLedger(fx_bad_img["ledger_p"]).get_record(fx_bad_img["app_obj"]["approval_id"])["state"] == "FAILED"

    # D-P12 & Actual D.1 block: CKD_ALLOW_ACTUAL_V2 rejected fail-closed BEFORE trust or ledger resolution
    monkeypatch.setenv("CKD_ALLOW_ACTUAL_V2", "1")
    with pytest.raises(DataPipelineError) as e_env:
        launcher.run_restricted_d1_verification(approval_id=fx_a["app_obj"]["approval_id"])
    assert e_env.value.code == DataErrorCode.DATA_ACCESS_DENIED
    monkeypatch.delenv("CKD_ALLOW_ACTUAL_V2")

    # D-P19 & D-X09: Unknown cleanup state prevents COMPLETED acceptance & leaves non-reusable state
    fx_unk = _make_d1_synthetic_bundle(tmp_path / "unk_clean", scope=D1_SYNTHETIC_RUN_A_SCOPE)
    _setup_mocked_d1_docker(monkeypatch, fx_unk, cleanup_unknown=True)
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id=fx_unk["app_obj"]["approval_id"],
            trusted_authority_dir=fx_unk["auth_dir"],
            repo_root=fx_unk["root"],
            expected_registry_sha256=fx_unk["reg_sha"],
        )
    assert ExecutionReservationLedger(fx_unk["ledger_p"]).get_record(fx_unk["app_obj"]["approval_id"])["state"] == "INTERRUPTED_OR_UNKNOWN"

    # D-X06, D-X07, D-X08: Interruption reconciliation after pre-create, post-create, and post-start crashes
    for stage in ("pre_create", "after_create_pre_start", "after_start"):
        fx_c = _make_d1_synthetic_bundle(tmp_path / f"crash_{stage}", scope=D1_SYNTHETIC_RUN_A_SCOPE)
        _setup_mocked_d1_docker(monkeypatch, fx_c, crash_stage=stage)
        with pytest.raises(DataPipelineError):
            launcher._run_restricted_d1_verification_synthetic_harness(
                approval_id=fx_c["app_obj"]["approval_id"],
                trusted_authority_dir=fx_c["auth_dir"],
                repo_root=fx_c["root"],
                expected_registry_sha256=fx_c["reg_sha"],
            )
        rec = ExecutionReservationLedger(fx_c["ledger_p"]).get_record(fx_c["app_obj"]["approval_id"])
        assert rec["state"] in ("FAILED", "INTERRUPTED_OR_UNKNOWN")
        # Consumed approval cannot be reused after interruption
        with pytest.raises(DataPipelineError):
            launcher._run_restricted_d1_verification_synthetic_harness(
                approval_id=fx_c["app_obj"]["approval_id"],
                trusted_authority_dir=fx_c["auth_dir"],
                repo_root=fx_c["root"],
                expected_registry_sha256=fx_c["reg_sha"],
            )

    # Active EXECUTING crash simulated & manually reconciled without restoring approval
    db_rec = tmp_path / "ledger_reconcile.sqlite3"
    initialize_trusted_reservation_ledger(db_rec, store_id="REC-STORE", ledger_domain="SYNTHETIC_D1_LEDGER")
    led = ExecutionReservationLedger(db_rec, expected_store_id="REC-STORE", expected_domain="SYNTHETIC_D1_LEDGER")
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

    # D-P20 & D-X17: Passing Run A output JSON as registered approval fails schema check before Docker
    run_a_json_p = fx_a["auth_dir"] / "run_a_self_auth.json"
    run_a_json_p.write_text(json.dumps(res_a["collector_result"]), encoding="utf-8")
    with pytest.raises(DataPipelineError):
        launcher._run_restricted_d1_verification_synthetic_harness(
            approval_id="RUN-A-SELF",
            trusted_authority_dir=fx_a["auth_dir"],
            repo_root=fx_a["root"],
            expected_registry_sha256=fx_a["reg_sha"],
        )
