"""Trusted host-side launcher enforcing independent approval, trusted source inventory, bounded subprocess & verified cleanup.

Addresses Stage 4.2.B.2 findings:
- M1-P4-019: Synthetic mount inventory is loaded exclusively from operator-controlled
  `runtime/development/approved_synthetic_sources.json`; caller-supplied `synthetic_input_file`,
  `approved_synthetic_root`, or `expected_synthetic_sha256` fail closed BEFORE opening/hashing.
- M1-P4-020: Enforces every mandatory binding in `approved_synthetic_execution.json`
  (assignment, execution_scope, lifecycle_status, superseded, base_image_digest, entrypoint,
  command, runtime_policy_sha256, build_context_manifest_sha256, approved_source_inventory_sha256,
  runtime/dev lockfiles).
- M1-P4-021: Replaces `insp_rc != 0` inference with explicit `CleanupState` (`REMOVED_VERIFIED`,
  `STOPPED_NOT_REMOVED`, `STILL_RUNNING`, `CLEANUP_FAILED`, `CLEANUP_STATE_UNKNOWN`) backed by
  verified engine connectivity + structured `docker ps -a --no-trunc` confirmation.
- M1-P4-023: Requires explicit non-None integer return code, confirmed reader thread termination
  (`not is_alive()`), and zero reader exceptions.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.actual_verification import (  # noqa: E402
    ACTUAL_D1_SCOPES,
    D1_SYNTHETIC_RUN_B_SCOPE,
    SYNTHETIC_D1_SCOPES,
    D1AuthorityBundle,
    D1RuntimePolicy,
    _load_and_verify_d1_authority_bundle_for_synthetic_test,
    load_and_verify_d1_authority_bundle,
    parse_and_validate_run_a_output,
    parse_and_validate_run_b_output,
    revalidate_mount_metadata_only,
    validate_host_actual_mount_spec,
    verify_d1_inspected_container_against_policy,
)
from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.execution_reservation import ExecutionReservationLedger  # noqa: E402
from ml.runtime_boundary import (  # noqa: E402
    CleanupState,
    RuntimeSecurityPolicy,
    ValidatedMountSpec,
    load_and_verify_approved_execution_record,
    parse_and_validate_collector_output,
    revalidate_mount_spec,
    validate_host_mount_source,
    validate_runtime_policy,
    verify_inspected_container_against_policy,
)

FIXED_POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
FIXED_APPROVAL_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_execution.json"
FIXED_SOURCE_INVENTORY_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_sources.json"
FIXED_BUILD_MANIFEST_PATH = REPO_ROOT / "runtime" / "development" / "approved_build_context_manifest.json"


def _drain_stream_bounded(pipe: Any, max_bytes: int, bucket: dict[str, Any]) -> None:
    buf = bytearray()
    exceeded = False
    err_msg: str | None = None
    try:
        while True:
            chunk = pipe.read(4096)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                exceeded = True
                break
            buf.extend(chunk)
    except Exception as exc:
        err_msg = f"Stream reader failed ({type(exc).__name__})."
    finally:
        try:
            pipe.close()
        except Exception:
            pass
        bucket["data"] = bytes(buf)
        bucket["exceeded"] = exceeded
        bucket["error"] = err_msg
        bucket["finished"] = True


def run_bounded_subprocess(
    cmd: list[str],
    *,
    max_stdout_bytes: int = 65536,
    max_stderr_bytes: int = 8192,
    timeout_seconds: float = 120.0,
) -> tuple[int, bytes, bytes]:
    """Execute subprocess verifying reader completion, zero reader errors, and strict integer return code (M1-P4-023)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_bucket: dict[str, Any] = {"data": b"", "exceeded": False, "error": None, "finished": False}
    err_bucket: dict[str, Any] = {"data": b"", "exceeded": False, "error": None, "finished": False}

    t_out = threading.Thread(target=_drain_stream_bounded, args=(proc.stdout, max_stdout_bytes, out_bucket), daemon=True)
    t_err = threading.Thread(target=_drain_stream_bounded, args=(proc.stderr, max_stderr_bytes, err_bucket), daemon=True)
    t_out.start()
    t_err.start()

    deadline = time.monotonic() + timeout_seconds
    timed_out = False
    overflowed = False

    while proc.poll() is None:
        if out_bucket["exceeded"] or err_bucket["exceeded"]:
            overflowed = True
            proc.kill()
            break
        if out_bucket["error"] or err_bucket["error"]:
            proc.kill()
            break
        if time.monotonic() > deadline:
            timed_out = True
            proc.kill()
            break
        time.sleep(0.02)

    if timed_out or overflowed or out_bucket["error"] or err_bucket["error"]:
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()

    t_out.join(timeout=1.5)
    t_err.join(timeout=1.5)

    if timed_out:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Docker subprocess exceeded execution deadline.")
    if overflowed or out_bucket["exceeded"]:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Docker subprocess stdout exceeded byte budget.")
    if err_bucket["exceeded"]:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Docker subprocess stderr exceeded byte budget.")
    if out_bucket["error"] or err_bucket["error"]:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Subprocess stream reader raised an unexpected I/O error.")
    if t_out.is_alive() or t_err.is_alive() or not out_bucket["finished"] or not err_bucket["finished"]:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Subprocess stream reader thread failed to terminate completely.")

    rc = proc.returncode
    if rc is None or isinstance(rc, bool) or not isinstance(rc, int):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Subprocess terminated without explicit integer return code.")

    return rc, out_bucket["data"], err_bucket["data"]


def inspect_cleanup_state(container_id: str, *, timeout_seconds: float = 30.0) -> dict[str, Any]:
    """Perform stop/rm and positively verify absence via reachable local Docker engine (M1-P4-021)."""
    if not container_id or not container_id.strip():
        return {"container_id": container_id, "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "removed_verified": False}

    stop_rc: int | None = None
    rm_rc: int | None = None
    try:
        stop_rc, _, _ = run_bounded_subprocess(["docker", "stop", "-t", "2", container_id], timeout_seconds=timeout_seconds)
    except DataPipelineError:
        stop_rc = None

    try:
        rm_rc, _, _ = run_bounded_subprocess(["docker", "rm", "-f", container_id], timeout_seconds=timeout_seconds)
    except DataPipelineError:
        rm_rc = None

    # Confirm approved local engine is genuinely reachable before checking container absence
    try:
        ping_rc, ping_out, _ = run_bounded_subprocess(["docker", "info", "--format", "{{.OSType}}"], timeout_seconds=timeout_seconds)
    except DataPipelineError:
        return {
            "container_id": container_id,
            "rm_exit_code": rm_rc,
            "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
            "removed_verified": False,
            "reason": "Docker engine reachability check failed or timed out during cleanup verification.",
        }

    if ping_rc != 0 or ping_out.decode("utf-8", errors="replace").strip().lower() != "linux":
        return {
            "container_id": container_id,
            "rm_exit_code": rm_rc,
            "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
            "removed_verified": False,
            "reason": "Docker engine unavailable during cleanup verification.",
        }

    try:
        ps_rc, ps_out, _ = run_bounded_subprocess(
            ["docker", "ps", "-a", "--no-trunc", "--filter", f"id={container_id}", "--format", "{{json .}}"],
            timeout_seconds=timeout_seconds,
        )
    except DataPipelineError:
        return {
            "container_id": container_id,
            "rm_exit_code": rm_rc,
            "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
            "removed_verified": False,
            "reason": "Container listing timed out during cleanup verification.",
        }

    if ps_rc != 0:
        return {
            "container_id": container_id,
            "rm_exit_code": rm_rc,
            "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
            "removed_verified": False,
            "reason": "Container listing command returned non-zero status.",
        }

    ps_lines = [ln.strip() for ln in ps_out.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    matched_rows: list[dict[str, Any]] = []
    for ln in ps_lines:
        try:
            row = json.loads(ln)
            if not isinstance(row, dict):
                raise ValueError("not dict")
        except Exception:
            return {
                "container_id": container_id,
                "rm_exit_code": rm_rc,
                "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
                "removed_verified": False,
                "reason": "Malformed structured response from docker ps.",
            }
        rid = str(row.get("ID", ""))
        if rid == container_id or (len(rid) >= 12 and container_id.startswith(rid)):
            matched_rows.append(row)

    if matched_rows:
        st_str = str(matched_rows[0].get("State", "")).lower()
        state = CleanupState.STILL_RUNNING if st_str == "running" else CleanupState.STOPPED_NOT_REMOVED
        return {
            "container_id": container_id,
            "stop_exit_code": stop_rc,
            "rm_exit_code": rm_rc,
            "cleanup_state": state.value,
            "removed_verified": False,
            "reason": f"Container still present in engine state={st_str}.",
        }

    return {
        "container_id": container_id,
        "stop_exit_code": stop_rc,
        "rm_exit_code": rm_rc,
        "cleanup_state": CleanupState.REMOVED_VERIFIED.value,
        "removed_verified": True,
    }


def _cleanup_container_verified(container_id: str, *, timeout_seconds: float = 30.0) -> dict[str, Any]:
    info = inspect_cleanup_state(container_id, timeout_seconds=timeout_seconds)
    if info["cleanup_state"] != CleanupState.REMOVED_VERIFIED.value or info["removed_verified"] is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            f"Container cleanup failed or state unknown ({info['cleanup_state']}).",
        )
    return info


def verify_approved_local_docker_engine(policy: dict[str, Any] | RuntimeSecurityPolicy | D1RuntimePolicy) -> dict[str, str]:
    pol = policy if isinstance(policy, (RuntimeSecurityPolicy, D1RuntimePolicy)) else validate_runtime_policy(policy)
    if os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT"):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Unapproved DOCKER_HOST or DOCKER_CONTEXT environment override prohibited.",
        )
    rc_ctx, out_ctx, _ = run_bounded_subprocess(["docker", "context", "show"], timeout_seconds=pol.execution_budgets.inspect_timeout_seconds)
    active_ctx = out_ctx.decode("utf-8", errors="replace").strip()
    if rc_ctx != 0 or active_ctx != pol.approved_engine.context_name:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Active Docker context mismatches local desktop-linux.")

    rc_insp, out_insp, _ = run_bounded_subprocess(
        ["docker", "context", "inspect", active_ctx],
        timeout_seconds=pol.execution_budgets.inspect_timeout_seconds,
    )
    if rc_insp != 0:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to inspect active Docker context.")
    ctx_info = json.loads(out_insp.decode("utf-8", errors="strict"))[0]
    ep = ctx_info["Endpoints"]["docker"]["Host"]
    if ep != pol.approved_engine.endpoint:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Docker context endpoint mismatches local approved endpoint.")
    return {"context_name": active_ctx, "endpoint": ep}


def run_restricted_synthetic_verification(
    *,
    fixture_id: str = "syn-3pat-9row-v1",
    mode: str = "synthetic_container_verify",
    image_ref: str | None = None,
    # Deprecated authority-injection parameters rejected fail-closed before reading/opening (M1-P4-019)
    synthetic_input_file: Path | None = None,
    approved_synthetic_root: Path | None = None,
    expected_synthetic_sha256: str | None = None,
    schema_dir: Path | None = None,
    config_file: Path | None = None,
    policy_path: Path | None = None,
    approval_record_path: Path | None = None,
    source_inventory_path: Path | None = None,
    build_context_manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Enforce operator-controlled approval record & trusted synthetic inventory -> create -> inspect -> start -> verify."""
    if mode != "synthetic_container_verify":
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 4.2.B.3 launcher only authorizes synthetic_container_verify mode.",
        )

    # M1-P4-019: Reject caller-supplied source path, root, or checksum BEFORE opening or hashing anything!
    if (
        synthetic_input_file is not None
        or approved_synthetic_root is not None
        or expected_synthetic_sha256 is not None
        or schema_dir is not None
        or config_file is not None
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Caller-supplied synthetic path, root, or checksum overrides are prohibited (M1-P4-019); select only approved fixture_id.",
        )

    eff_policy_path = policy_path if policy_path is not None else FIXED_POLICY_PATH
    eff_approval_path = approval_record_path if approval_record_path is not None else FIXED_APPROVAL_PATH
    eff_src_inv_path = source_inventory_path if source_inventory_path is not None else FIXED_SOURCE_INVENTORY_PATH
    eff_man_path = build_context_manifest_path if build_context_manifest_path is not None else FIXED_BUILD_MANIFEST_PATH

    for passed_p, fixed_p, label in (
        (eff_policy_path, FIXED_POLICY_PATH, "runtime_policy"),
        (eff_approval_path, FIXED_APPROVAL_PATH, "approval_record"),
        (eff_src_inv_path, FIXED_SOURCE_INVENTORY_PATH, "source_inventory"),
        (eff_man_path, FIXED_BUILD_MANIFEST_PATH, "build_context_manifest"),
    ):
        if os.path.normcase(str(passed_p.resolve(strict=False))) != os.path.normcase(str(fixed_p.resolve(strict=False))):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Caller-supplied {label} path outside operator config rejected.")

    approval_rec, policy, source_inv = load_and_verify_approved_execution_record(
        approval_record_path=eff_approval_path,
        policy_path=eff_policy_path,
        repo_root=REPO_ROOT,
        source_inventory_path=eff_src_inv_path,
        build_context_manifest_path=eff_man_path,
    )
    if fixture_id != source_inv.approved_fixture_id:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Requested fixture_id is not in independently approved inventory.")

    approved_image_id = approval_rec.approved_image_id
    if image_ref is not None and image_ref != approved_image_id and image_ref != approval_rec.approved_image_tag:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Caller-supplied image_ref mismatches independently approved execution record.",
        )

    engine_info = verify_approved_local_docker_engine(policy)

    rc_img, out_img, _ = run_bounded_subprocess(
        ["docker", "inspect", approved_image_id],
        timeout_seconds=policy.execution_budgets.inspect_timeout_seconds,
    )
    if rc_img != 0:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Independently approved image ID not found locally.")
    local_img_id = json.loads(out_img.decode("utf-8", errors="strict"))[0]["Id"]
    if local_img_id != approved_image_id:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Local Docker image ID mismatches approved execution record.")

    # Resolve & verify ONLY mounts declared in operator-controlled ApprovedSyntheticSourceInventory
    mount_specs: list[ValidatedMountSpec] = []
    syn_sha = ""
    for src_entry in source_inv.sources:
        host_src = REPO_ROOT / src_entry.relative_path
        root_dir = REPO_ROOT / src_entry.approved_root_relpath
        spec = validate_host_mount_source(
            host_src,
            destination=src_entry.destination,
            policy=policy,
            approved_root=root_dir,
            expected_sha256=src_entry.expected_sha256,
            read_only=True,
        )
        mount_specs.append(spec)
        if src_entry.role == "synthetic_input":
            syn_sha = src_entry.expected_sha256

    sec = policy.workload_security
    budgets = policy.execution_budgets
    cname = f"ckd-m1-stage42b3-{uuid.uuid4().hex[:10]}"
    create_cmd: list[str] = [
        "docker", "create",
        "--name", cname,
        "--label", "ckd_stage=4_2b3",
        "--user", sec.user,
        "--read-only",
        "--network", sec.network_mode,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--pids-limit", str(sec.pids_limit),
        "--memory", sec.memory_limit,
        "--cpus", sec.cpus_limit,
        "--restart", sec.restart_policy,
        "--tmpfs", f"/tmp:{sec.tmpfs_mounts['/tmp']}",
        "-e", "PYTHONNOUSERSITE=1",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "PYTHONHASHSEED=0",
        "-e", "CKD_RUNTIME_MODE=synthetic_container_verify",
        "-e", f"CKD_EXPECTED_SYNTHETIC_SHA256={syn_sha}",
    ]
    for m in mount_specs:
        create_cmd.extend(["--mount", f"type=bind,src={m.resolved_path},dst={m.destination},readonly"])
    create_cmd.append(approved_image_id)

    for m in mount_specs:
        revalidate_mount_spec(m)

    cid = ""
    container_created = False
    try:
        cr_rc, cr_out, _ = run_bounded_subprocess(create_cmd, timeout_seconds=budgets.inspect_timeout_seconds)
        if cr_rc != 0:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed creating restricted container.")
        container_created = True
        cid = cr_out.decode("utf-8", errors="strict").strip()

        insp_rc, insp_out, _ = run_bounded_subprocess(["docker", "inspect", cid], timeout_seconds=budgets.inspect_timeout_seconds)
        if insp_rc != 0:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed inspecting created container.")
        inspect_obj = json.loads(insp_out.decode("utf-8", errors="strict"))[0]

        inspected_summary = verify_inspected_container_against_policy(
            inspect_obj,
            policy=policy,
            expected_image_id=approved_image_id,
            expected_mounts=mount_specs,
            expected_dynamic_env={"CKD_EXPECTED_SYNTHETIC_SHA256": syn_sha},
        )

        for m in mount_specs:
            revalidate_mount_spec(m)

        st_rc, st_out, st_err = run_bounded_subprocess(
            ["docker", "start", "-a", cid],
            max_stdout_bytes=budgets.max_stdout_bytes,
            max_stderr_bytes=budgets.max_stderr_bytes,
            timeout_seconds=budgets.workload_timeout_seconds,
        )
        if st_rc != 0:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                f"Restricted container exited non-zero (exit_code={st_rc}); output rejected.",
            )

        collector_result = parse_and_validate_collector_output(
            st_out,
            st_err,
            max_bytes=budgets.max_stdout_bytes,
            expected_aggregates=source_inv.expected_aggregates,
            expected_canonical_fingerprint=source_inv.expected_canonical_fingerprint,
            expected_raw_sha256=syn_sha,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
        cleanup_info = _cleanup_container_verified(cid, timeout_seconds=budgets.cleanup_timeout_seconds)
        container_created = False

        return {
            "engine": engine_info,
            "approved_image_id": approved_image_id,
            "approved_fixture_id": source_inv.approved_fixture_id,
            "container_id": cid,
            "container_name": cname,
            "container_exit_code": st_rc,
            "inspect_summary": inspected_summary,
            "cleanup_verification": cleanup_info,
            "raw_inspect_sanitized": {
                "Id": inspect_obj.get("Id"),
                "Image": inspect_obj.get("Image"),
                "Config": {
                    "User": inspect_obj["Config"].get("User"),
                    "WorkingDir": inspect_obj["Config"].get("WorkingDir"),
                    "Entrypoint": inspect_obj["Config"].get("Entrypoint"),
                    "Cmd": inspect_obj["Config"].get("Cmd"),
                },
                "HostConfig": {
                    "NetworkMode": inspect_obj["HostConfig"].get("NetworkMode"),
                    "ReadonlyRootfs": inspect_obj["HostConfig"].get("ReadonlyRootfs"),
                    "Privileged": inspect_obj["HostConfig"].get("Privileged"),
                    "CapDrop": inspect_obj["HostConfig"].get("CapDrop"),
                    "CapAdd": inspect_obj["HostConfig"].get("CapAdd"),
                    "SecurityOpt": inspect_obj["HostConfig"].get("SecurityOpt"),
                    "PidMode": inspect_obj["HostConfig"].get("PidMode"),
                    "IpcMode": inspect_obj["HostConfig"].get("IpcMode"),
                    "Devices": inspect_obj["HostConfig"].get("Devices"),
                    "DeviceRequests": inspect_obj["HostConfig"].get("DeviceRequests"),
                    "LogConfig": inspect_obj["HostConfig"].get("LogConfig"),
                    "PidsLimit": inspect_obj["HostConfig"].get("PidsLimit"),
                    "Memory": inspect_obj["HostConfig"].get("Memory"),
                    "NanoCpus": inspect_obj["HostConfig"].get("NanoCpus"),
                    "RestartPolicy": inspect_obj["HostConfig"].get("RestartPolicy"),
                    "Tmpfs": inspect_obj["HostConfig"].get("Tmpfs"),
                },
                "Mounts": [
                    {
                        "Type": m.get("Type"),
                        "Destination": m.get("Destination"),
                        "RW": m.get("RW"),
                        "Propagation": m.get("Propagation"),
                    }
                    for m in inspect_obj.get("Mounts", [])
                ],
            },
            "collector_result": collector_result,
        }
    finally:
        if container_created and cid:
            _cleanup_container_verified(cid, timeout_seconds=budgets.cleanup_timeout_seconds)


def reconcile_container_by_execution_identity(
    *,
    container_name: str | None,
    expected_run_id: str,
    expected_image_id: str,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Reconcile CREATION_PENDING / missing container_id using verified daemon & correlation metadata (M1-P4-029)."""
    try:
        ping_rc, ping_out, _ = run_bounded_subprocess(
            ["docker", "info", "--format", "{{.OSType}}"], timeout_seconds=timeout_seconds
        )
    except DataPipelineError:
        return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}
    if ping_rc != 0 or ping_out.decode("utf-8", errors="replace").strip().lower() != "linux":
        return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}

    candidate_ids: set[str] = set()
    filters: list[str] = [f"label=ckd_d1_run_id={expected_run_id}"]
    if container_name:
        filters.append(f"name=^/{container_name}$")

    for flt in filters:
        try:
            ps_rc, ps_out, _ = run_bounded_subprocess(
                ["docker", "ps", "-a", "--no-trunc", "--filter", flt, "--format", "{{json .}}"],
                timeout_seconds=timeout_seconds,
            )
        except DataPipelineError:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}
        if ps_rc != 0:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}
        for ln in ps_out.decode("utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                entry = json.loads(ln)
            except Exception:
                return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}
            cid = str(entry.get("ID", "")).strip()
            if cid:
                candidate_ids.add(cid)

    if len(candidate_ids) > 1:
        return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}

    if len(candidate_ids) == 1:
        cid = next(iter(candidate_ids))
        try:
            i_rc, i_out, _ = run_bounded_subprocess(["docker", "inspect", cid], timeout_seconds=timeout_seconds)
        except DataPipelineError:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": cid}
        if i_rc != 0:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": cid}
        try:
            insp = json.loads(i_out.decode("utf-8", errors="strict"))[0]
        except Exception:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": cid}
        labels = ((insp.get("Config") or {}).get("Labels") or {})
        if (
            insp.get("Image") != expected_image_id
            or labels.get("ckd_d1_run_id") != expected_run_id
            or (container_name and str(insp.get("Name", "")).lstrip("/") != container_name)
        ):
            # Conflicting identity: DO NOT stop or remove unrelated container!
            return {
                "cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value,
                "container_id": cid,
                "error_code": "CONTAINER_IDENTITY_CONFLICT",
            }
        cinfo = inspect_cleanup_state(cid, timeout_seconds=timeout_seconds)
        return {**cinfo, "container_id": cid}

    # Zero matching containers found by ps filters on verified engine; confirm negative lookup by name
    if container_name:
        try:
            ni_rc, _, ni_err = run_bounded_subprocess(
                ["docker", "inspect", container_name], timeout_seconds=timeout_seconds
            )
        except DataPipelineError:
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}
        if ni_rc == 0 or "no such container" not in ni_err.decode("utf-8", errors="replace").lower():
            return {"cleanup_state": CleanupState.CLEANUP_STATE_UNKNOWN.value, "container_id": None}

    return {"cleanup_state": "NO_CONTAINER_CREATED", "container_id": None}


def _execute_d1_with_trusted_bundle(
    *,
    bundle: D1AuthorityBundle,
) -> dict[str, Any]:
    app = bundle.approval
    pol = bundle.policy
    inv = bundle.source_inventory
    workspace_root = bundle.workspace_root

    if (
        app.execution_scope in ACTUAL_D1_SCOPES
        or app.execution_scope not in SYNTHETIC_D1_SCOPES
        or app.actual_data_execution_enabled is not False
        or pol.actual_data_execution_enabled is not False
        or bundle.registry.trusted_ledger_domain != "SYNTHETIC_D1_LEDGER"
        or "data/datasets" in app.expected_dataset_relpath.lower().replace("\\", "/")
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual V2 execution is prohibited during Stage 4.2.D.1 ADD-01 (synthetic verification only).",
        )

    ledger = ExecutionReservationLedger(
        bundle.trusted_ledger_path,
        expected_store_id=bundle.registry.trusted_ledger_store_id,
        expected_domain=bundle.registry.trusted_ledger_domain,
    )
    reservation = ledger.reserve_execution(
        approval_id=app.approval_id,
        verification_run_id=app.verification_run_id,
        execution_scope=app.execution_scope,
        approval_sha256=bundle.approval_sha256,
        expected_image_id=app.approved_image_id,
    )

    cid = ""
    cname = ""
    creation_attempted = False
    cleanup_done = False
    try:
        engine_info = verify_approved_local_docker_engine(pol)
        rc_img, out_img, _ = run_bounded_subprocess(
            ["docker", "inspect", app.approved_image_id],
            timeout_seconds=pol.execution_budgets.inspect_timeout_seconds,
        )
        if rc_img != 0 or json.loads(out_img.decode("utf-8", errors="strict"))[0]["Id"] != app.approved_image_id:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Candidate or approved immutable image mismatch.")

        mount_specs: list[ValidatedMountSpec] = []
        for s in inv.sources:
            spec = validate_host_actual_mount_spec(
                workspace_root / s.relative_path,
                destination=s.destination,
                policy=pol,
                approved_root=workspace_root / s.approved_root_relpath,
                expected_sha256=s.expected_sha256,
                expected_size_bytes=s.expected_size_bytes,
                read_only=True,
            )
            mount_specs.append(spec)

        sec = pol.workload_security
        budgets = pol.execution_budgets
        mode_str = "d1_synthetic_run_b" if app.execution_scope == D1_SYNTHETIC_RUN_B_SCOPE else "d1_synthetic_run_a"
        agg = inv.expected_aggregates
        miss = inv.expected_missingness
        dyn_env = {
            "CKD_RUNTIME_MODE": mode_str,
            "CKD_EXPECTED_SYNTHETIC_SHA256": app.expected_raw_sha256,
            "CKD_D1_RUN_ID": app.verification_run_id,
            "CKD_D1_EXPECTED_SIZE": str(app.expected_dataset_size_bytes),
            "CKD_D1_EXPECTED_ROWS": str(agg["row_count"]),
            "CKD_D1_EXPECTED_PATIENTS": str(agg["patient_count"]),
            "CKD_D1_EXPECTED_POS": str(agg["positive_count"]),
            "CKD_D1_EXPECTED_NEG": str(agg["negative_count"]),
            "CKD_D1_MISS_12M": str(miss["egfr_change_12m"]),
            "CKD_D1_MISS_6M": str(miss["egfr_change_6m"]),
            "CKD_D1_MISS_SLOPE": str(miss["egfr_slope_per_year"]),
            "CKD_D1_MISS_STD": str(miss["egfr_std"]),
            "CKD_D1_MISS_UACR": str(miss["uacr_slope_per_year"]),
            "CKD_D1_EXPECTED_CONFIG_SHA256": app.config_sha256,
            "CKD_D1_EXPECTED_META_FS_SHA256": app.metadata_sha256s["feature_schema.json"],
            "CKD_D1_EXPECTED_META_FD_SHA256": app.metadata_sha256s["feature_dictionary.csv"],
            "CKD_D1_EXPECTED_META_TS_SHA256": app.metadata_sha256s["target_schema.json"],
        }
        if app.run_a_execution_id is not None:
            dyn_env["CKD_D1_RUN_A_EXEC_ID"] = app.run_a_execution_id

        cname = f"ckd-m1-d1-{uuid.uuid4().hex[:10]}"
        create_cmd = [
            "docker", "create", "--name", cname,
            "--label", "ckd_stage=4_2d1",
            "--label", f"ckd_d1_run_id={app.verification_run_id}",
            "--label", f"ckd_d1_approval_id={app.approval_id}",
            "--user", sec.user, "--read-only", "--network", sec.network_mode,
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--pids-limit", str(sec.pids_limit), "--memory", sec.memory_limit,
            "--cpus", sec.cpus_limit, "--restart", sec.restart_policy,
            "--tmpfs", f"/tmp:{sec.tmpfs_mounts['/tmp']}",
            "-e", "PYTHONNOUSERSITE=1", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONHASHSEED=0",
        ]
        for ek, ev in dyn_env.items():
            create_cmd.extend(["-e", f"{ek}={ev}"])
        for m in mount_specs:
            create_cmd.extend(["--mount", f"type=bind,src={m.resolved_path},dst={m.destination},readonly"])
        create_cmd.append(app.approved_image_id)

        for m in mount_specs:
            revalidate_mount_metadata_only(m)

        # M1-P4-029: Persist CREATION_PENDING intent & correlation identity BEFORE calling docker create
        ledger.mark_creation_pending(
            approval_id=app.approval_id,
            verification_run_id=app.verification_run_id,
            container_name=cname,
            expected_image_id=app.approved_image_id,
        )
        creation_attempted = True

        cr_rc, cr_out, _ = run_bounded_subprocess(create_cmd, timeout_seconds=budgets.inspect_timeout_seconds)
        if cr_rc != 0:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed creating D.1 container.")
        cid = cr_out.decode("utf-8", errors="strict").strip()
        ledger.bind_container(approval_id=app.approval_id, verification_run_id=app.verification_run_id, container_id=cid, container_name=cname)

        insp_rc, insp_out, _ = run_bounded_subprocess(["docker", "inspect", cid], timeout_seconds=budgets.inspect_timeout_seconds)
        if insp_rc != 0:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Failed inspecting created D.1 container.")
        inspect_obj = json.loads(insp_out.decode("utf-8", errors="strict"))[0]
        inspected_summary = verify_d1_inspected_container_against_policy(
            inspect_obj,
            policy=pol,
            expected_image_id=app.approved_image_id,
            expected_mounts=mount_specs,
            expected_dynamic_env=dyn_env,
        )

        for m in mount_specs:
            revalidate_mount_metadata_only(m)
        ledger.mark_executing(approval_id=app.approval_id, verification_run_id=app.verification_run_id)

        st_rc, st_out, st_err = run_bounded_subprocess(
            ["docker", "start", "-a", cid],
            max_stdout_bytes=budgets.max_stdout_bytes,
            max_stderr_bytes=budgets.max_stderr_bytes,
            timeout_seconds=budgets.workload_timeout_seconds,
        )
        if st_rc != 0:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"D.1 container exited non-zero ({st_rc}).")

        if app.execution_scope == D1_SYNTHETIC_RUN_B_SCOPE:
            assert app.run_a_execution_id is not None and app.expected_canonical_fingerprint is not None
            collector_result = parse_and_validate_run_b_output(
                st_out, st_err, max_bytes=budgets.max_stdout_bytes,
                expected_scope=app.execution_scope, expected_verification_run_id=app.verification_run_id,
                expected_run_a_execution_id=app.run_a_execution_id, expected_raw_sha256=app.expected_raw_sha256,
                expected_size_bytes=app.expected_dataset_size_bytes, expected_metadata_sha256s=app.metadata_sha256s,
                expected_config_sha256=app.config_sha256, expected_aggregates=agg,
                expected_missingness=miss, expected_canonical_fingerprint=app.expected_canonical_fingerprint,
            )
        else:
            collector_result = parse_and_validate_run_a_output(
                st_out, st_err, max_bytes=budgets.max_stdout_bytes,
                expected_scope=app.execution_scope, expected_verification_run_id=app.verification_run_id,
                expected_raw_sha256=app.expected_raw_sha256, expected_size_bytes=app.expected_dataset_size_bytes,
                expected_metadata_sha256s=app.metadata_sha256s, expected_config_sha256=app.config_sha256,
                expected_aggregates=agg, expected_missingness=miss,
            )

        cleanup_info = _cleanup_container_verified(cid, timeout_seconds=budgets.cleanup_timeout_seconds)
        cleanup_done = True
        import hashlib
        res_sha = hashlib.sha256(json.dumps(collector_result, sort_keys=True).encode("utf-8")).hexdigest()
        final_rec = ledger.finalize_execution(
            approval_id=app.approval_id,
            verification_run_id=app.verification_run_id,
            terminal_state="COMPLETED",
            cleanup_state=cleanup_info["cleanup_state"],
            result_sha256=res_sha,
        )
        return {
            "engine": engine_info,
            "reservation": reservation,
            "final_reservation": final_rec,
            "inspect_summary": inspected_summary,
            "cleanup_verification": cleanup_info,
            "collector_result": collector_result,
        }
    except Exception as exc:
        recovered_cid: str | None = cid or None
        if cleanup_done:
            cstate = CleanupState.REMOVED_VERIFIED.value
        elif creation_attempted and cid:
            try:
                cinfo = inspect_cleanup_state(cid, timeout_seconds=pol.execution_budgets.cleanup_timeout_seconds)
                cstate = cinfo["cleanup_state"]
            except Exception:
                cstate = CleanupState.CLEANUP_STATE_UNKNOWN.value
        elif creation_attempted:
            rec_info = reconcile_container_by_execution_identity(
                container_name=cname or None,
                expected_run_id=app.verification_run_id,
                expected_image_id=app.approved_image_id,
                timeout_seconds=pol.execution_budgets.cleanup_timeout_seconds,
            )
            cstate = str(rec_info.get("cleanup_state", CleanupState.CLEANUP_STATE_UNKNOWN.value))
            if rec_info.get("container_id"):
                recovered_cid = str(rec_info["container_id"])
        else:
            cstate = "NO_CONTAINER_CREATED"

        term = "FAILED" if cstate in (CleanupState.REMOVED_VERIFIED.value, "NO_CONTAINER_CREATED") else "INTERRUPTED_OR_UNKNOWN"
        ecode = exc.code.value if isinstance(exc, DataPipelineError) else type(exc).__name__
        try:
            ledger.finalize_execution(
                approval_id=app.approval_id,
                verification_run_id=app.verification_run_id,
                terminal_state=term,
                cleanup_state=cstate,
                error_code=ecode,
                container_id=recovered_cid,
            )
        except Exception:
            pass
        raise


def run_restricted_d1_verification(*, approval_id: str) -> dict[str, Any]:
    """Supported D.1 launcher accepting ONLY registered approval_id; trust root & digest come from operator anchor (M1-P4-032)."""
    if os.environ.get("CKD_ALLOW_ACTUAL_V2"):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Environment override cannot enable actual execution.")
    bundle = load_and_verify_d1_authority_bundle(approval_id=approval_id)
    return _execute_d1_with_trusted_bundle(bundle=bundle)


def _run_restricted_d1_verification_synthetic_harness(
    *,
    approval_id: str,
    trusted_authority_dir: Path,
    repo_root: Path,
    expected_registry_sha256: str,
    expected_ledger_store_id: str | None = None,
) -> dict[str, Any]:
    """Test-only synthetic harness bound strictly to isolated temp workspace & SYNTHETIC_D1_LEDGER domain."""
    if os.environ.get("CKD_ALLOW_ACTUAL_V2"):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Environment override cannot enable actual execution.")
    if repo_root.resolve(strict=False) == REPO_ROOT.resolve(strict=False):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Test harness cannot target primary workspace root.")
    bundle = _load_and_verify_d1_authority_bundle_for_synthetic_test(
        approval_id=approval_id,
        trusted_authority_dir=trusted_authority_dir,
        synthetic_workspace_root=repo_root,
        expected_registry_sha256=expected_registry_sha256,
        expected_ledger_store_id=expected_ledger_store_id,
    )
    if bundle.approval.execution_scope not in SYNTHETIC_D1_SCOPES or bundle.registry.trusted_ledger_domain != "SYNTHETIC_D1_LEDGER":
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Synthetic harness restricted strictly to synthetic D.1 scopes.")
    return _execute_d1_with_trusted_bundle(bundle=bundle)
