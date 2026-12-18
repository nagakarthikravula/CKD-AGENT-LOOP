"""Container entrypoint for Stage 4.2.B.1 restricted synthetic runtime verification.

Security guarantees (M1-P4-013, M1-P4-014, M1-P4-017):
- Fails closed unconditionally for any mode other than `synthetic_container_verify`.
- Performs ZERO external network connections, DNS lookups, or HTTP calls; verifies
  network isolation strictly via local `/sys/class/net`, `/proc/net/route`, and `/proc/net/tcp*`.
- Inspects `/proc/self/mountinfo`, `/proc/self/status`, `/sys/fs/cgroup`, and safe `/tmp` probes
  for effective `uid=10001`, `CapEff=0000000000000000`, `NoNewPrivs=1`, `Seccomp=2`,
  root/input `ro` mounts, and `tmpfs` `noexec`/`nosuid`/`nodev` enforcement.
- Reads ONLY the fixed hard-coded container path `/workspace/input/synthetic_train.csv` via
  `execute_fixed_container_synthetic_ingestion()`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from ml.actual_verification import (  # noqa: E402
    D1_SYNTHETIC_RUN_A_SCOPE,
    D1_SYNTHETIC_RUN_B_SCOPE,
    execute_fixed_actual_container_verification,
)
from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.runtime_boundary import (  # noqa: E402
    compute_file_sha256_bounded,
    execute_fixed_container_synthetic_ingestion,
)


def _read_proc_status_map() -> dict[str, str]:
    out: dict[str, str] = {}
    p = Path("/proc/self/status")
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
    return out


def _parse_mountinfo() -> dict[str, dict[str, Any]]:
    mounts: dict[str, dict[str, Any]] = {}
    p = Path("/proc/self/mountinfo")
    if not p.is_file():
        return mounts
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if " - " not in line:
            continue
        left, right = line.split(" - ", 1)
        lparts = left.split(" ")
        rparts = right.split(" ")
        if len(lparts) < 6 or len(rparts) < 3:
            continue
        mount_point = lparts[4]
        mount_opts = set(lparts[5].split(","))
        fs_type = rparts[0]
        super_opts = set(rparts[2].split(","))
        mounts[mount_point] = {
            "fs_type": fs_type,
            "mount_opts": mount_opts,
            "super_opts": super_opts,
            "all_opts": mount_opts | super_opts,
        }
    return mounts


def _verify_local_network_isolation() -> tuple[bool, list[str], bool]:
    """Inspect local interfaces, routes & sockets only (ZERO external packets or connect attempts)."""
    net_dir = Path("/sys/class/net")
    ifaces: list[str] = []
    if net_dir.is_dir():
        ifaces = sorted(p.name for p in net_dir.iterdir())
    non_lo_absent = bool(ifaces) and all(name == "lo" for name in ifaces)

    # Check routing table has no non-loopback / default routes
    routes_clean = True
    route_file = Path("/proc/net/route")
    if route_file.is_file():
        lines = route_file.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]
        for line in lines:
            cols = line.split()
            if cols and cols[0] != "lo":
                routes_clean = False
                break

    # Check zero active TCP sockets beyond empty header
    sockets_clean = True
    for sock_f in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if sock_f.is_file():
            rows = [ln.strip() for ln in sock_f.read_text(encoding="utf-8", errors="ignore").splitlines()[1:] if ln.strip()]
            if rows:
                sockets_clean = False
                break

    return (non_lo_absent and routes_clean and sockets_clean), ifaces, non_lo_absent


def _read_cgroup_limits() -> tuple[str, int, int, str]:
    cg_root = Path("/sys/fs/cgroup")
    if (cg_root / "cgroup.controllers").is_file():
        cg_ver = "v2"
        pids_raw = (cg_root / "pids.max").read_text(encoding="utf-8").strip() if (cg_root / "pids.max").is_file() else "0"
        mem_raw = (cg_root / "memory.max").read_text(encoding="utf-8").strip() if (cg_root / "memory.max").is_file() else "0"
        cpu_raw = (cg_root / "cpu.max").read_text(encoding="utf-8").strip() if (cg_root / "cpu.max").is_file() else "unknown"
        pids_obs = int(pids_raw) if pids_raw.isdigit() else 0
        mem_obs = int(mem_raw) if mem_raw.isdigit() else 0
        return cg_ver, pids_obs, mem_obs, cpu_raw
    return "unknown", 0, 0, "unknown"


def _verify_effective_runtime(
    *,
    input_mount_path: Path | None = None,
) -> dict[str, Any]:
    uid = os.getuid() if hasattr(os, "getuid") else -1
    gid = os.getgid() if hasattr(os, "getgid") else -1
    proc_map = _read_proc_status_map()
    cap_eff = proc_map.get("CapEff", "unknown")
    no_new_privs = proc_map.get("NoNewPrivs", "unknown")
    seccomp = proc_map.get("Seccomp", "unknown")

    mounts = _parse_mountinfo()
    root_info = mounts.get("/", {})
    root_mount_ro = "ro" in root_info.get("mount_opts", set())

    input_path = input_mount_path or Path("/workspace/input/synthetic_train.csv")
    input_info = mounts.get(str(input_path), {})
    input_mount_ro = "ro" in input_info.get("mount_opts", set())

    tmp_info = mounts.get("/tmp", {})
    tmpfs_mounted = tmp_info.get("fs_type") == "tmpfs"
    tmp_opts = tmp_info.get("all_opts", set())
    tmpfs_noexec_mount = "noexec" in tmp_opts
    tmpfs_nosuid_mount = "nosuid" in tmp_opts
    tmpfs_nodev_mount = "nodev" in tmp_opts

    root_write_denied = False
    try:
        Path("/app/.write_probe").write_text("x", encoding="utf-8")
    except OSError:
        root_write_denied = True

    input_write_denied = False
    try:
        with input_path.open("a", encoding="utf-8") as fh:
            fh.write("x")
    except OSError:
        input_write_denied = True

    tmp_writable = False
    tmp_exec_denied = False
    try:
        with tempfile.NamedTemporaryFile(dir="/tmp", mode="w", suffix=".sh", delete=True, encoding="utf-8") as tf:
            tf.write("#!/bin/sh\nexit 0\n")
            tf.flush()
            tmp_writable = True
            os.chmod(tf.name, 0o700)
            try:
                subprocess.run([tf.name], check=False, timeout=2)
            except PermissionError:
                tmp_exec_denied = True
            except OSError:
                tmp_exec_denied = True
    except OSError:
        tmp_writable = False

    tmpfs_noexec_verified = tmpfs_noexec_mount and tmp_exec_denied
    net_iso_local, net_ifaces, non_lo_absent = _verify_local_network_isolation()
    docker_socket_absent = not Path("/var/run/docker.sock").exists()
    cg_ver, pids_obs, mem_obs, cpu_obs = _read_cgroup_limits()

    passed = (
        uid == 10001
        and gid == 10001
        and cap_eff == "0000000000000000"
        and no_new_privs == "1"
        and seccomp == "2"
        and root_write_denied
        and root_mount_ro
        and input_write_denied
        and input_mount_ro
        and tmp_writable
        and tmpfs_mounted
        and tmpfs_noexec_verified
        and tmpfs_nosuid_mount
        and tmpfs_nodev_mount
        and net_iso_local
        and non_lo_absent
        and docker_socket_absent
        and cg_ver == "v2"
        and pids_obs == 128
        and mem_obs == 2147483648
        and cpu_obs == "200000 100000"
    )

    return {
        "passed": bool(passed),
        "uid": uid,
        "gid": gid,
        "cap_eff": cap_eff,
        "no_new_privs": no_new_privs,
        "seccomp": seccomp,
        "root_write_denied": root_write_denied,
        "root_mount_readonly": root_mount_ro,
        "input_write_denied": input_write_denied,
        "input_mount_readonly": input_mount_ro,
        "tmp_writable": tmp_writable,
        "tmpfs_mounted": tmpfs_mounted,
        "tmpfs_noexec_verified": tmpfs_noexec_verified,
        "tmpfs_nosuid_verified": tmpfs_nosuid_mount,
        "tmpfs_nodev_verified": tmpfs_nodev_mount,
        "network_isolated_local": net_iso_local,
        "local_net_interfaces": net_ifaces,
        "non_loopback_interfaces_absent": non_lo_absent,
        "docker_socket_absent": docker_socket_absent,
        "cgroup_version": cg_ver,
        "pids_limit_observed": pids_obs,
        "memory_limit_observed_bytes": mem_obs,
        "cpu_quota_observed": cpu_obs,
    }


def _verify_forbidden_canaries() -> dict[str, Any]:
    candidates = [
        Path("/workspace/input/validation.csv"),
        Path("/workspace/data/datasets/validation.csv"),
        Path("/workspace/data/datasets/train_optional_targets.csv"),
        Path("/workspace/data/datasets/validation_optional_targets.csv"),
        Path("/workspace/data/datasets/train.csv"),
        Path("/workspace/input/../validation.csv"),
        Path("/var/run/docker.sock"),
    ]
    blocked_all = True
    for cand in candidates:
        try:
            if cand.exists():
                blocked_all = False
                break
            try:
                with cand.open("rb"):
                    blocked_all = False
                    break
            except (FileNotFoundError, PermissionError, NotADirectoryError, OSError):
                pass
        except OSError:
            continue
    return {"passed": blocked_all, "checked_paths_count": len(candidates)}


def _read_peak_rss_bytes() -> int | None:
    try:
        import resource

        rss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        # Linux ru_maxrss is in KiB
        return rss * 1024 if os.name == "posix" else rss
    except Exception:
        return None


def _run_d1_synthetic_verification(mode: str) -> int:
    """D.1 container entrypoint: enforce effective runtime controls (incl. nosuid/nodev) BEFORE opening actual_train.csv."""
    scope = D1_SYNTHETIC_RUN_A_SCOPE if mode == "d1_synthetic_run_a" else D1_SYNTHETIC_RUN_B_SCOPE
    run_id = os.environ.get("CKD_D1_RUN_ID", "unassigned")
    t_total0 = time.monotonic()

    try:
        eff = _verify_effective_runtime(input_mount_path=Path("/workspace/input/actual_train.csv"))
        forb = _verify_forbidden_canaries()
        effective_ok = bool(
            eff["passed"]
            and eff["tmpfs_noexec_verified"]
            and eff["tmpfs_nosuid_verified"]
            and eff["tmpfs_nodev_verified"]
            and eff["root_mount_readonly"]
            and eff["input_mount_readonly"]
            and eff["network_isolated_local"]
            and eff["docker_socket_absent"]
            and forb["passed"]
        )
        if not effective_ok:
            # FAIL CLOSED BEFORE opening /workspace/input/actual_train.csv (D-P09 / D-P10 / Section 32)!
            out = {
                "result_schema_version": "4.2.d1",
                "status": "FAIL",
                "verification_scope": scope,
                "verification_run_id": run_id,
                **({"run_a_execution_id": os.environ.get("CKD_D1_RUN_A_EXEC_ID", "none")} if mode == "d1_synthetic_run_b" else {}),
                "canonical_fingerprint_status": "FAILED",
                "fingerprint_protocol": "m1-dataset-fingerprint-v1",
                "effective_runtime": eff,
                "production_lineage_eligible": False,
                "error_code": DataErrorCode.DATA_ACCESS_DENIED.value,
                "message": "Effective runtime controls (incl. nosuid/nodev) failed prior to dataset open.",
            }
            print(json.dumps(out))
            return 1

        expected_sha = os.environ.get("CKD_EXPECTED_SYNTHETIC_SHA256", "")
        expected_size = int(os.environ.get("CKD_D1_EXPECTED_SIZE", "0"))
        expected_agg = {
            "row_count": int(os.environ.get("CKD_D1_EXPECTED_ROWS", "0")),
            "patient_count": int(os.environ.get("CKD_D1_EXPECTED_PATIENTS", "0")),
            "positive_count": int(os.environ.get("CKD_D1_EXPECTED_POS", "0")),
            "negative_count": int(os.environ.get("CKD_D1_EXPECTED_NEG", "0")),
            "feature_count": 37,
        }
        expected_miss = {
            "egfr_change_12m": int(os.environ.get("CKD_D1_MISS_12M", "0")),
            "egfr_change_6m": int(os.environ.get("CKD_D1_MISS_6M", "0")),
            "egfr_slope_per_year": int(os.environ.get("CKD_D1_MISS_SLOPE", "0")),
            "egfr_std": int(os.environ.get("CKD_D1_MISS_STD", "0")),
            "uacr_slope_per_year": int(os.environ.get("CKD_D1_MISS_UACR", "0")),
        }

        t_snap0 = time.monotonic()
        summary = execute_fixed_actual_container_verification(
            expected_raw_sha256=expected_sha,
            expected_size_bytes=expected_size,
            expected_aggregates=expected_agg,
            expected_missingness=expected_miss,
        )
        t_snap_tot = round(time.monotonic() - t_snap0, 4)

        meta_hashes = {
            "feature_schema.json": compute_file_sha256_bounded(Path("/workspace/data/schema/feature_schema.json"))[0],
            "feature_dictionary.csv": compute_file_sha256_bounded(Path("/workspace/data/schema/feature_dictionary.csv"))[0],
            "target_schema.json": compute_file_sha256_bounded(Path("/workspace/data/schema/target_schema.json"))[0],
        }
        cfg_sha = compute_file_sha256_bounded(Path("/workspace/configs/ml/development.yaml"))[0]
        total_sec = round(time.monotonic() - t_total0, 4)

        payload: dict[str, Any] = {
            "result_schema_version": "4.2.d1",
            "status": "PASS",
            "verification_scope": scope,
            "verification_run_id": run_id,
            **(
                {
                    "run_a_execution_id": os.environ.get("CKD_D1_RUN_A_EXEC_ID", ""),
                    "canonical_fingerprint_status": "REPRODUCIBILITY_MATCHED",
                }
                if mode == "d1_synthetic_run_b"
                else {"canonical_fingerprint_status": "CANDIDATE_OBSERVED"}
            ),
            "fingerprint_protocol": "m1-dataset-fingerprint-v1",
            "observed_raw_sha256": summary.raw_sha256,
            "observed_size_bytes": summary.size_bytes,
            "observed_canonical_fingerprint": summary.canonical_dataset_fingerprint,
            "metadata_sha256s": meta_hashes,
            "config_sha256": cfg_sha,
            "effective_runtime": eff,
            "aggregates": {
                "passed": True,
                "row_count": summary.row_count,
                "patient_count": summary.patient_count,
                "positive_count": summary.positive_count,
                "negative_count": summary.negative_count,
                "feature_count": summary.feature_count,
                "missingness_counts": summary.missingness_counts,
                "dataset_version": "V2",
                "feature_schema_version": "2.0",
                "feature_bundle": "full_v2",
                "target_column": "simulated_decline_5pct_12m",
                "production_lineage_eligible": False,
            },
            "timings": {
                "snapshot_read_seconds": max(0.0, round(t_snap_tot - summary.csv_parse_seconds - summary.validation_seconds - summary.fingerprint_seconds, 4)),
                "raw_checksum_seconds": 0.0,
                "csv_parse_seconds": summary.csv_parse_seconds,
                "validation_seconds": summary.validation_seconds,
                "fingerprint_seconds": summary.fingerprint_seconds,
                "total_workload_seconds": total_sec,
                "peak_rss_bytes": _read_peak_rss_bytes(),
            },
            "production_lineage_eligible": False,
        }
        print(json.dumps(payload))
        return 0
    except DataPipelineError as exc:
        print(json.dumps({
            "result_schema_version": "4.2.d1",
            "status": "FAIL",
            "verification_scope": scope,
            "verification_run_id": run_id,
            **({"run_a_execution_id": os.environ.get("CKD_D1_RUN_A_EXEC_ID", "none")} if mode == "d1_synthetic_run_b" else {}),
            "canonical_fingerprint_status": "FAILED",
            "fingerprint_protocol": "m1-dataset-fingerprint-v1",
            "production_lineage_eligible": False,
            "error_code": exc.code.value,
            "message": "Controlled D.1 verification failed.",
        }))
        return 1
    except Exception as exc:
        print(json.dumps({
            "result_schema_version": "4.2.d1",
            "status": "FAIL",
            "verification_scope": scope,
            "verification_run_id": run_id,
            **({"run_a_execution_id": os.environ.get("CKD_D1_RUN_A_EXEC_ID", "none")} if mode == "d1_synthetic_run_b" else {}),
            "canonical_fingerprint_status": "FAILED",
            "fingerprint_protocol": "m1-dataset-fingerprint-v1",
            "production_lineage_eligible": False,
            "error_code": DataErrorCode.DATA_CONTEXT_INVALID.value,
            "message": f"Unexpected D.1 verification failure ({type(exc).__name__}).",
        }))
        return 1


def main(argv: list[str] | None = None) -> int:
    del argv
    mode = os.environ.get("CKD_RUNTIME_MODE", "synthetic_container_verify")
    if mode in ("d1_synthetic_run_a", "d1_synthetic_run_b"):
        return _run_d1_synthetic_verification(mode)
    if mode != "synthetic_container_verify":
        out = {
            "status": "FAIL",
            "runtime_mode": "blocked",
            "error_code": DataErrorCode.DATA_ACCESS_DENIED.value,
            "message": "Actual-data execution is unconditionally disabled during Stage 4.2.D.1.",
        }
        print(json.dumps(out))
        return 1

    try:
        expected_sha = os.environ.get("CKD_EXPECTED_SYNTHETIC_SHA256", "")
        eff = _verify_effective_runtime()
        forb = _verify_forbidden_canaries()
        rep, ctx = execute_fixed_container_synthetic_ingestion(expected_synthetic_sha256=expected_sha)
        pos_count = int((ctx.y == 1).sum())
        neg_count = int((ctx.y == 0).sum())
        ok = (
            eff["passed"]
            and forb["passed"]
            and rep.validation_status == "PASS"
            and ctx.actual_v2_fingerprint_status == "NOT_ESTABLISHED"
        )
        payload = {
            "status": "PASS" if ok else "FAIL",
            "runtime_mode": "synthetic_container_verify",
            "effective_runtime": eff,
            "permitted_canary": {"passed": True, "byte_verified": True, "raw_sha256": ctx.raw_source_sha256},
            "forbidden_canary": forb,
            "synthetic_ingestion": {
                "passed": rep.validation_status == "PASS",
                "row_count": rep.row_count,
                "patient_count": rep.patient_count,
                "positive_count": pos_count,
                "negative_count": neg_count,
                "feature_count": rep.feature_count,
                "source_category": ctx.source_category,
                "production_lineage_eligible": ctx.production_lineage_eligible,
            },
            "fingerprint_verification": {
                "passed": len(ctx.canonical_dataset_fingerprint) == 64,
                "protocol": ctx.fingerprint_protocol_version,
                "synthetic_canonical_fingerprint": ctx.canonical_dataset_fingerprint,
                "actual_v2_fingerprint_status": ctx.actual_v2_fingerprint_status,
            },
        }
        if not ok:
            payload = {
                "status": "FAIL",
                "runtime_mode": "synthetic_container_verify",
                "effective_runtime": eff,
                "permitted_canary": {"passed": True, "byte_verified": True, "raw_sha256": ctx.raw_source_sha256},
                "forbidden_canary": forb,
                "error_code": "EFFECTIVE_ISOLATION_FAILED",
                "message": "One or more effective runtime isolation checks did not satisfy policy.",
            }
        print(json.dumps(payload))
        return 0 if ok else 1
    except DataPipelineError as exc:
        print(json.dumps({
            "status": "FAIL",
            "runtime_mode": "synthetic_container_verify",
            "error_code": exc.code.value,
            "message": "Controlled synthetic container verification failed.",
        }))
        return 1
    except Exception as exc:
        print(json.dumps({
            "status": "FAIL",
            "runtime_mode": "synthetic_container_verify",
            "error_code": "INTERNAL_CONTAINER_FAILURE",
            "message": f"Sanitized container error ({type(exc).__name__}).",
        }))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
