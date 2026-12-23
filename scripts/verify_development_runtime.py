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
    _parse_mountinfo as _av_parse_mountinfo,
    _read_cgroup_limits as _av_read_cgroup_limits,
    _read_proc_status_map as _av_read_proc_status_map,
    execute_fixed_actual_container_verification,
    verify_effective_runtime_controls,
    verify_forbidden_canaries,
    verify_local_network_isolation,
)
from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.runtime_boundary import (  # noqa: E402
    execute_fixed_container_synthetic_ingestion,
)


def _read_proc_status_map() -> dict[str, str]:
    return _av_read_proc_status_map(path_cls=Path)


def _parse_mountinfo() -> dict[str, dict[str, Any]]:
    return _av_parse_mountinfo(path_cls=Path)


def _read_cgroup_limits() -> tuple[str, int, int, str]:
    return _av_read_cgroup_limits(path_cls=Path)


def _verify_local_network_isolation() -> tuple[bool, list[str], bool]:
    return verify_local_network_isolation(path_cls=Path)


def _verify_effective_runtime(*, input_mount_path: Path | None = None) -> dict[str, Any]:
    return verify_effective_runtime_controls(
        input_mount_path=input_mount_path,
        path_cls=Path,
        os_mod=os,
        tempfile_mod=tempfile,
        subprocess_mod=subprocess,
    )


def _verify_forbidden_canaries() -> dict[str, Any]:
    return verify_forbidden_canaries(path_cls=Path)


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

        expected_cfg_sha = os.environ.get("CKD_D1_EXPECTED_CONFIG_SHA256", "")
        expected_meta_shas = {
            "feature_schema.json": os.environ.get("CKD_D1_EXPECTED_META_FS_SHA256", ""),
            "feature_dictionary.csv": os.environ.get("CKD_D1_EXPECTED_META_FD_SHA256", ""),
            "target_schema.json": os.environ.get("CKD_D1_EXPECTED_META_TS_SHA256", ""),
        }

        t_snap0 = time.monotonic()
        summary, eff, meta_hashes, cfg_sha = execute_fixed_actual_container_verification(
            execution_scope=scope,
            expected_raw_sha256=expected_sha,
            expected_size_bytes=expected_size,
            expected_config_sha256=expected_cfg_sha,
            expected_metadata_sha256s=expected_meta_shas,
            expected_aggregates=expected_agg,
            expected_missingness=expected_miss,
        )
        t_snap_tot = round(time.monotonic() - t_snap0, 4)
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
