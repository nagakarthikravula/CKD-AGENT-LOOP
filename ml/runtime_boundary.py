"""Phase 4.2 Stage B.1 hardened runtime policy, mount boundary, output schema & synthetic ingestion.

Threat model & trust boundaries:
- Separates candidate image build metadata from independently controlled synthetic execution
  approval (`ApprovedSyntheticExecutionRecord`, M1-P4-011). Caller-supplied image_ref or
  arbitrary approval JSON paths cannot authorize execution.
- Enforces full canonical host mount source verification, pre-resolution AND post-resolution
  ancestor checks, hardlink rejection, alternate-data-stream rejection, exact basename
  allowlisting, and Docker-translated mount source matching (`ValidatedMountSpec`, M1-P4-012/018).
- Removes general-purpose file-reading from `execute_restricted_synthetic_snapshot_ingestion`
  (M1-P4-013): only fixed container-resident paths may be read inside the restricted runtime
  (`execute_fixed_container_synthetic_ingestion`), while host unit tests use pure in-memory
  byte parsing (`ingest_verified_synthetic_bytes`).
- Enforces strict recursive Pydantic v2 output schemas (`RestrictedRuntimeResultSchema`, M1-P4-014)
  with strict scalar types (`extra="forbid"`, `strict=True`), depth limit <= 16, duplicate key
  rejection, finite checks, sentinel bans, and cross-field arithmetic consistency.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ml.config import DevelopmentConfig, load_development_config
from ml.data_access import MAX_SOURCE_FILE_BYTES, AccessMode
from ml.data_context import DatasetContext, DatasetValidationReport
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import parse_verified_csv_bytes
from ml.data_validator import validate_parsed_dataset, validate_source_schemas_against_config
from ml.dataset_fingerprint import compute_dataset_fingerprint

MAX_COLLECTOR_OUTPUT_BYTES = 65536
MAX_COLLECTOR_STDERR_BYTES = 8192
MAX_COLLECTOR_STRING_LENGTH = 256
MAX_COLLECTOR_JSON_DEPTH = 16
MAX_COLLECTOR_ARRAY_LEN = 32
MAX_AUTHORITY_DOC_BYTES = 1048576

PINNED_BASE_IMAGE_DIGEST = "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"

CONTAINER_FIXED_SYNTHETIC_INPUT = Path("/workspace/input/synthetic_train.csv")
CONTAINER_FIXED_SCHEMA_ROOT = Path("/workspace/data/schema")
CONTAINER_FIXED_CONFIG_PATH = Path("/workspace/configs/ml/development.yaml")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_IMG_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:\\")

_PROHIBITED_NESTED_KEYS: frozenset[str] = frozenset(
    {
        "patient_id",
        "landmark_id",
        "raw_row",
        "raw_record",
        "feature_matrix",
        "preimage",
        "raw_bytes",
        "synthetic_patient_tag",
        "raw_ids",
    }
)

_PROHIBITED_SENTINEL_PREFIXES: tuple[str, ...] = ("PAT-", "LM-", "RAWROW-")


# ---------------------------------------------------------------------------
# Strict Pydantic v2 Schemas: Policy (M1-P4-016), Approval (M1-P4-011), Output (M1-P4-014)
# ---------------------------------------------------------------------------

class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ApprovedEnginePolicy(_StrictModel):
    context_name: Literal["desktop-linux"]
    endpoint: Literal["npipe:////./pipe/dockerDesktopLinuxEngine"]
    os_type: Literal["linux"]
    architecture: Literal["x86_64"]


class BaseImagePolicy(_StrictModel):
    repository: Literal["docker.io/library/python"]
    tag: Literal["3.11.9-slim-bookworm"]
    digest: Literal["python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"]


class WorkloadSecurityPolicy(_StrictModel):
    user: Literal["10001:10001"]
    working_dir: Literal["/app"]
    read_only_rootfs: Literal[True]
    network_mode: Literal["none"]
    cap_drop: list[Literal["ALL"]]
    cap_add: list[str]
    security_opt: list[Literal["no-new-privileges:true"]]
    seccomp_unconfined_forbidden: Literal[True]
    privileged: Literal[False]
    host_pid: Literal[False]
    host_ipc: Literal[False]
    allow_docker_socket: Literal[False]
    devices_forbidden: Literal[True]
    device_requests_forbidden: Literal[True]
    pids_limit: int = Field(ge=1, le=512)
    memory_limit: Literal["2g"]
    memory_bytes: Literal[2147483648]
    cpus_limit: Literal["2.0"]
    nano_cpus: Literal[2000000000]
    restart_policy: Literal["no"]
    allowed_log_drivers: list[str]
    tmpfs_mounts: dict[str, str]
    base_image_env_defaults: dict[str, str]
    allowed_env_keys: list[str]
    expected_env_values: dict[str, str]
    fixed_entrypoint: list[str]
    fixed_cmd: list[str]

    @model_validator(mode="after")
    def _validate_security_invariants(self) -> "WorkloadSecurityPolicy":
        if self.cap_drop != ["ALL"] or self.cap_add != []:
            raise ValueError("Capabilities must drop ALL with zero additions.")
        if self.security_opt != ["no-new-privileges:true"]:
            raise ValueError("security_opt must strictly equal ['no-new-privileges:true'].")
        if self.fixed_entrypoint != ["python", "/app/scripts/verify_development_runtime.py"]:
            raise ValueError("fixed_entrypoint must strictly match approved verifier.")
        if self.fixed_cmd != []:
            raise ValueError("fixed_cmd must remain empty.")
        if set(self.tmpfs_mounts.keys()) != {"/tmp"}:
            raise ValueError("Only /tmp tmpfs mount is permitted.")
        tmp_opts = _parse_mount_opt_set(self.tmpfs_mounts["/tmp"])
        if tmp_opts != {"rw", "noexec", "nosuid", "nodev", "size=256m"}:
            raise ValueError("/tmp tmpfs must enforce rw,noexec,nosuid,nodev,size=256m.")
        return self


class MountPolicy(_StrictModel):
    require_single_file_readonly: Literal[True]
    allow_directory_mounts: Literal[False]
    allow_writable_host_mounts: Literal[False]
    reject_hardlinks: Literal[True]
    allowed_mount_propagations: list[str]
    allowed_destinations: list[str]
    allowed_mount_basenames: dict[str, str]
    prohibited_host_substrings: list[str]

    @model_validator(mode="after")
    def _validate_mounts(self) -> "MountPolicy":
        if set(self.allowed_mount_basenames.keys()) != set(self.allowed_destinations):
            raise ValueError("allowed_mount_basenames keys must equal allowed_destinations.")
        if len(self.allowed_destinations) != len(set(self.allowed_destinations)):
            raise ValueError("Duplicate allowed_destinations entry.")
        return self


class ExecutionBudgetsPolicy(_StrictModel):
    max_stdout_bytes: int = Field(ge=1024, le=65536)
    max_stderr_bytes: int = Field(ge=256, le=8192)
    workload_timeout_seconds: float = Field(gt=0.0, le=300.0)
    inspect_timeout_seconds: float = Field(gt=0.0, le=60.0)
    cleanup_timeout_seconds: float = Field(gt=0.0, le=60.0)


class RuntimeSecurityPolicy(_StrictModel):
    policy_id: Literal["m1-dev-restricted-runtime-policy"]
    policy_version: Literal["4.2.3"]
    stage: Literal["STAGE_4_2B3_SYNTHETIC_VERIFICATION"]
    approved_engine: ApprovedEnginePolicy
    base_image: BaseImagePolicy
    workload_security: WorkloadSecurityPolicy
    mount_policy: MountPolicy
    execution_budgets: ExecutionBudgetsPolicy
    actual_data_execution_enabled: Literal[False]


class CleanupState(str, Enum):
    """Explicit lifecycle state returned by verified container cleanup (M1-P4-021)."""

    REMOVED_VERIFIED = "REMOVED_VERIFIED"
    STOPPED_NOT_REMOVED = "STOPPED_NOT_REMOVED"
    STILL_RUNNING = "STILL_RUNNING"
    CLEANUP_FAILED = "CLEANUP_FAILED"
    CLEANUP_STATE_UNKNOWN = "CLEANUP_STATE_UNKNOWN"


class ApprovedSyntheticSourceEntry(_StrictModel):
    role: str = Field(min_length=1, max_length=64)
    relative_path: str = Field(min_length=1, max_length=256)
    approved_root_relpath: str = Field(min_length=1, max_length=256)
    destination: str = Field(min_length=1, max_length=256)
    expected_sha256: str
    max_bytes: int = Field(ge=1, le=67108864)
    file_classification: Literal["SYNTHETIC_FIXTURE", "NON_PATIENT_SCHEMA", "DEVELOPMENT_CONFIG"]

    @model_validator(mode="after")
    def _check_entry(self) -> "ApprovedSyntheticSourceEntry":
        if not _SHA256_RE.fullmatch(self.expected_sha256):
            raise ValueError("Source entry expected_sha256 must be 64-hex.")
        low = self.relative_path.lower().replace("\\", "/")
        fname = Path(low).name
        if "data/datasets" in low or fname in {"train.csv", "validation.csv", "train_optional_targets.csv", "validation_optional_targets.csv", "final_test.csv"}:
            raise ValueError("Prohibited dataset path inside synthetic source inventory.")
        return self


class ApprovedSyntheticSourceInventory(_StrictModel):
    inventory_version: Literal["4.2.3"]
    execution_scope: Literal["STAGE_4_2B3_SYNTHETIC_VERIFICATION"]
    approved_fixture_id: Literal["syn-3pat-9row-v1"]
    file_classification: Literal["SYNTHETIC_FIXTURE"]
    expected_canonical_fingerprint: str
    expected_aggregates: dict[str, int]
    sources: list[ApprovedSyntheticSourceEntry]

    @model_validator(mode="after")
    def _check_inventory(self) -> "ApprovedSyntheticSourceInventory":
        if not _SHA256_RE.fullmatch(self.expected_canonical_fingerprint):
            raise ValueError("Invalid expected_canonical_fingerprint.")
        req_agg_keys = {"row_count", "patient_count", "positive_count", "negative_count", "feature_count"}
        if set(self.expected_aggregates.keys()) != req_agg_keys:
            raise ValueError("expected_aggregates must define exact aggregate key set.")
        for k, v in self.expected_aggregates.items():
            if type(v) is not int or v < 0:
                raise ValueError(f"expected_aggregates[{k}] must be a non-negative int.")
        if (
            self.expected_aggregates["positive_count"] + self.expected_aggregates["negative_count"]
            != self.expected_aggregates["row_count"]
        ):
            raise ValueError("expected_aggregates class counts must sum to row_count.")
        roles = [s.role for s in self.sources]
        dests = [s.destination for s in self.sources]
        if len(roles) != len(set(roles)) or len(dests) != len(set(dests)):
            raise ValueError("Duplicate role or destination in synthetic source inventory.")
        required_dests = {
            "/workspace/input/synthetic_train.csv",
            "/workspace/data/schema/feature_schema.json",
            "/workspace/data/schema/feature_dictionary.csv",
            "/workspace/data/schema/target_schema.json",
            "/workspace/configs/ml/development.yaml",
        }
        if set(dests) != required_dests:
            raise ValueError("Synthetic source inventory destinations mismatch required mount set.")
        return self


class BuildContextPayloadEntry(_StrictModel):
    relative_path: str = Field(min_length=1, max_length=256)
    size_bytes: int = Field(ge=0)
    sha256: str

    @model_validator(mode="after")
    def _check_sha(self) -> "BuildContextPayloadEntry":
        if not _SHA256_RE.fullmatch(self.sha256):
            raise ValueError("Invalid SHA-256 in build-context manifest payload.")
        return self


class BuildContextManifestSchema(_StrictModel):
    allowlist_version: Literal["4.2.0"]
    payload_count: int = Field(ge=0)
    prohibited_datasets_included: Literal[False]
    git_metadata_included: Literal[False]
    payloads: list[BuildContextPayloadEntry]


class ApprovedSyntheticExecutionRecord(_StrictModel):
    record_version: Literal["4.2.3"]
    assignment_id: Literal["M1-A09-ADD-04"]
    execution_scope: Literal["STAGE_4_2B3_SYNTHETIC_VERIFICATION"]
    lifecycle_status: Literal["ACTIVE"]
    superseded: Literal[False]
    actual_data_execution_enabled: Literal[False]
    approved_image_tag: Literal["ckd-m1-dev-runtime:stage4_2b3"]
    approved_image_id: str
    base_image_digest: Literal["python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"]
    runtime_policy_relpath: Literal["runtime/development/runtime_policy.json"]
    runtime_policy_sha256: str
    build_context_manifest_sha256: str
    source_inventory_relpath: Literal["runtime/development/approved_synthetic_sources.json"]
    approved_source_inventory_sha256: str
    entrypoint: list[Literal["python", "/app/scripts/verify_development_runtime.py"]]
    command: list[str]
    runtime_lockfile_sha256: str
    dev_lockfile_sha256: str

    @model_validator(mode="after")
    def _validate_hashes(self) -> "ApprovedSyntheticExecutionRecord":
        if not _IMG_ID_RE.fullmatch(self.approved_image_id):
            raise ValueError("approved_image_id must be an immutable sha256:<64hex> image ID.")
        for hname in (
            "runtime_policy_sha256",
            "build_context_manifest_sha256",
            "runtime_lockfile_sha256",
            "dev_lockfile_sha256",
            "approved_source_inventory_sha256",
        ):
            val = getattr(self, hname)
            if not _SHA256_RE.fullmatch(val):
                raise ValueError(f"{hname} must be a 64-char lowercase hex SHA-256.")
        if self.entrypoint != ["python", "/app/scripts/verify_development_runtime.py"]:
            raise ValueError("Unexpected entrypoint in approved execution record.")
        if self.command != []:
            raise ValueError("Approved command must be empty.")
        return self


class EffectiveRuntimeReport(_StrictModel):
    passed: bool
    uid: int
    gid: int
    cap_eff: str = Field(max_length=32)
    no_new_privs: Literal["1"]
    seccomp: Literal["2"]
    root_write_denied: bool
    root_mount_readonly: bool
    input_write_denied: bool
    input_mount_readonly: bool
    tmp_writable: bool
    tmpfs_mounted: bool
    tmpfs_noexec_verified: bool
    tmpfs_nosuid_verified: bool
    tmpfs_nodev_verified: bool
    network_isolated_local: bool
    local_net_interfaces: list[str] = Field(max_length=8)
    non_loopback_interfaces_absent: bool
    docker_socket_absent: bool
    cgroup_version: Literal["v1", "v2", "unknown"]
    pids_limit_observed: int = Field(ge=1, le=100000)
    memory_limit_observed_bytes: int = Field(ge=1)
    cpu_quota_observed: str = Field(max_length=64)

    @model_validator(mode="after")
    def _validate_effective(self) -> "EffectiveRuntimeReport":
        if self.passed:
            checks = (
                self.uid == 10001,
                self.gid == 10001,
                self.cap_eff == "0000000000000000",
                self.root_write_denied,
                self.root_mount_readonly,
                self.input_write_denied,
                self.input_mount_readonly,
                self.tmp_writable,
                self.tmpfs_mounted,
                self.tmpfs_noexec_verified,
                self.tmpfs_nosuid_verified,
                self.tmpfs_nodev_verified,
                self.network_isolated_local,
                self.non_loopback_interfaces_absent,
                self.docker_socket_absent,
            )
            if not all(checks):
                raise ValueError("effective_runtime.passed=True contradicted by failed control.")
        return self


class PermittedCanaryReport(_StrictModel):
    passed: bool
    byte_verified: bool
    raw_sha256: str

    @model_validator(mode="after")
    def _check_sha(self) -> "PermittedCanaryReport":
        if not _SHA256_RE.fullmatch(self.raw_sha256):
            raise ValueError("raw_sha256 invalid")
        if self.passed and not self.byte_verified:
            raise ValueError("permitted_canary.passed requires byte_verified=True")
        return self


class ForbiddenCanaryReport(_StrictModel):
    passed: bool
    checked_paths_count: int = Field(ge=1, le=32)


class SyntheticIngestionReport(_StrictModel):
    passed: bool
    row_count: int = Field(ge=1, le=1_000_000)
    patient_count: int = Field(ge=1, le=500_000)
    positive_count: int = Field(ge=0, le=1_000_000)
    negative_count: int = Field(ge=0, le=1_000_000)
    feature_count: Literal[37]
    source_category: Literal["SYNTHETIC_FIXTURE"]
    production_lineage_eligible: Literal[False]

    @model_validator(mode="after")
    def _check_arithmetic(self) -> "SyntheticIngestionReport":
        if self.positive_count + self.negative_count != self.row_count:
            raise ValueError("positive_count + negative_count must equal row_count.")
        if self.patient_count > self.row_count:
            raise ValueError("patient_count cannot exceed row_count.")
        return self


class FingerprintVerificationReport(_StrictModel):
    passed: bool
    protocol: Literal["m1-dataset-fingerprint-v1"]
    synthetic_canonical_fingerprint: str
    actual_v2_fingerprint_status: Literal["NOT_ESTABLISHED"]

    @model_validator(mode="after")
    def _check_fp(self) -> "FingerprintVerificationReport":
        if not _SHA256_RE.fullmatch(self.synthetic_canonical_fingerprint):
            raise ValueError("synthetic_canonical_fingerprint must be 64-hex SHA-256.")
        return self


class RestrictedRuntimeResultSchema(_StrictModel):
    status: Literal["PASS", "FAIL"]
    runtime_mode: Literal["synthetic_container_verify", "blocked"]
    effective_runtime: EffectiveRuntimeReport | None = None
    permitted_canary: PermittedCanaryReport | None = None
    forbidden_canary: ForbiddenCanaryReport | None = None
    synthetic_ingestion: SyntheticIngestionReport | None = None
    fingerprint_verification: FingerprintVerificationReport | None = None
    error_code: str | None = Field(default=None, max_length=64)
    message: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _check_cross_fields(self) -> "RestrictedRuntimeResultSchema":
        if self.status == "PASS":
            if self.runtime_mode != "synthetic_container_verify":
                raise ValueError("PASS requires runtime_mode='synthetic_container_verify'.")
            if self.error_code is not None or self.message is not None:
                raise ValueError("PASS payload cannot include error_code or message.")
            reqs = (
                self.effective_runtime,
                self.permitted_canary,
                self.forbidden_canary,
                self.synthetic_ingestion,
                self.fingerprint_verification,
            )
            if any(r is None or not r.passed for r in reqs):
                raise ValueError("PASS requires all 5 subreports present with passed=True.")
        else:
            if not self.error_code or not self.message:
                raise ValueError("FAIL requires bounded error_code and message.")
        return self


# ---------------------------------------------------------------------------
# Helpers: Opt Parsing, Policy Validation, Host Mount Verification (M1-P4-012 / 018)
# ---------------------------------------------------------------------------

def _parse_mount_opt_set(opt_str: str) -> set[str]:
    parts = [p.strip() for p in opt_str.split(",") if p.strip()]
    if len(parts) != len(set(parts)):
        raise ValueError("Duplicate mount option detected.")
    for contradictory in ("exec", "suid", "dev"):
        if contradictory in parts:
            raise ValueError(f"Forbidden contradictory tmpfs option '{contradictory}'.")
    return set(parts)


def _check_reparse_or_symlink(path: Path) -> None:
    if path.is_symlink():
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Symlink path is prohibited for runtime mount source.",
        )
    try:
        st = os.lstat(path)
    except OSError:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_FOUND,
            "Unable to lstat mount source path.",
        ) from None
    attrs = getattr(st, "st_file_attributes", 0)
    file_attr_reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    if attrs & file_attr_reparse:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Windows reparse point / junction is prohibited for mount source.",
        )


def _read_and_hash_bounded_snapshot(
    path: Path,
    *,
    max_bytes: int,
    reject_hardlinks: bool,
    retain_bytes: bool,
) -> tuple[str, bytes, int, os.stat_result]:
    """Read and SHA-256 hash ONE bounded regular-file snapshot on an open descriptor (M1-P4-022 / M1-P4-024)."""
    try:
        st_meta = os.lstat(path)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Unable to inspect file metadata.") from None

    attrs = getattr(st_meta, "st_file_attributes", 0)
    file_attr_reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    if stat.S_ISLNK(st_meta.st_mode) or (attrs & file_attr_reparse) or not stat.S_ISREG(st_meta.st_mode):
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Non-regular, symlink, or reparse path rejected pre-open.")
    if reject_hardlinks and getattr(st_meta, "st_nlink", 1) > 1:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Hard-linked alias mount source (st_nlink > 1) rejected before opening or reading.",
        )
    if st_meta.st_size <= 0 or st_meta.st_size > max_bytes:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Host file size invalid pre-open.")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Unable to open verified host path.") from None
    try:
        st_before = os.fstat(fd)
        if (
            not stat.S_ISREG(st_before.st_mode)
            or st_before.st_size <= 0
            or st_before.st_size > max_bytes
            or st_before.st_size != st_meta.st_size
            or (st_meta.st_ino and st_before.st_ino != st_meta.st_ino)
            or (st_meta.st_dev and st_before.st_dev != st_meta.st_dev)
        ):
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "Descriptor identity mismatch before reading.")
        if reject_hardlinks and getattr(st_before, "st_nlink", 1) > 1:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
                "Descriptor hard-link alias (st_nlink > 1) rejected before reading.",
            )
        h = hashlib.sha256()
        chunks: list[bytes] = []
        total = 0
        while total <= max_bytes:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            h.update(chunk)
            if retain_bytes:
                chunks.append(chunk)
            total += len(chunk)
        if total <= 0 or total > max_bytes:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Host file empty or exceeded size bound.")
        st_after = os.fstat(fd)
        if (
            st_after.st_size != st_before.st_size
            or st_after.st_size != total
            or st_after.st_mtime_ns != st_before.st_mtime_ns
            or (st_before.st_ino and st_after.st_ino != st_before.st_ino)
            or (reject_hardlinks and getattr(st_after, "st_nlink", 1) > 1)
        ):
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "Host file changed during snapshot read.")
        raw_b = b"".join(chunks) if retain_bytes else b""
        return h.hexdigest(), raw_b, total, st_after
    finally:
        os.close(fd)


def compute_file_sha256_bounded(
    path: Path,
    *,
    max_bytes: int = MAX_SOURCE_FILE_BYTES,
    reject_hardlinks: bool = True,
) -> tuple[str, int, os.stat_result]:
    """Verify metadata & hardlink restrictions BEFORE opening and BEFORE reading bytes (M1-P4-022)."""
    sha, _, total, st_after = _read_and_hash_bounded_snapshot(
        path,
        max_bytes=max_bytes,
        reject_hardlinks=reject_hardlinks,
        retain_bytes=False,
    )
    return sha, total, st_after


def read_verified_file_snapshot_bounded(
    path: Path,
    *,
    max_bytes: int = MAX_AUTHORITY_DOC_BYTES,
    reject_hardlinks: bool = True,
) -> tuple[str, bytes, os.stat_result]:
    """Verify descriptor metadata and return (sha256, exact_bytes, stat) from ONE bounded snapshot (M1-P4-024)."""
    sha, raw_b, _, st_after = _read_and_hash_bounded_snapshot(
        path,
        max_bytes=max_bytes,
        reject_hardlinks=reject_hardlinks,
        retain_bytes=True,
    )
    return sha, raw_b, st_after


def _reject_dup_keys_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Duplicate JSON key in authority document.")
        out[k] = v
    return out


def _reject_nonfinite_constant(token: str) -> Any:
    raise DataPipelineError(DataErrorCode.DATA_NONFINITE_VALUE, f"Non-finite JSON constant rejected: {token}.")


def _parse_strict_json_snapshot(raw_bytes: bytes, *, doc_label: str) -> dict[str, Any]:
    """Decode strict UTF-8 & parse a single JSON object strictly from verified bytes."""
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Invalid UTF-8 in {doc_label}.") from None
    stripped = text.strip()
    if not stripped:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Empty JSON in {doc_label}.")
    try:
        decoder = json.JSONDecoder(
            object_pairs_hook=_reject_dup_keys_pairs,
            parse_constant=_reject_nonfinite_constant,
        )
        obj, end_idx = decoder.raw_decode(stripped)
    except DataPipelineError:
        raise
    except Exception:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Malformed JSON in {doc_label}.") from None
    if end_idx != len(stripped) or not isinstance(obj, dict):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Trailing data or non-object JSON in {doc_label}.")
    return obj


def validate_runtime_policy(policy: dict[str, Any]) -> RuntimeSecurityPolicy:
    """Strictly validate Stage 4.2.B.3 runtime policy via Pydantic (`extra='forbid'`, `strict=True`)."""
    if not isinstance(policy, dict):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Runtime policy must be a JSON object.")
    if policy.get("actual_data_execution_enabled") is not False:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "actual_data_execution_enabled must remain False during Stage 4.2.B.3.",
        )
    try:
        return RuntimeSecurityPolicy.model_validate(policy)
    except ValidationError as exc:
        msg = str(exc)
        if "pids_limit" in msg or "execution_budgets" in msg:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid runtime policy resource/budget value.") from None
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Runtime policy failed strict security schema check.") from None


def load_and_verify_approved_execution_record(
    *,
    approval_record_path: Path,
    policy_path: Path,
    repo_root: Path,
    source_inventory_path: Path | None = None,
    build_context_manifest_path: Path | None = None,
) -> tuple[ApprovedSyntheticExecutionRecord, RuntimeSecurityPolicy, ApprovedSyntheticSourceInventory]:
    """Load operator-controlled approval record using SINGLE-SNAPSHOT verified reads (M1-P4-020 / M1-P4-024)."""
    eff_src_inv = source_inventory_path or (repo_root / "runtime" / "development" / "approved_synthetic_sources.json")
    eff_build_man = build_context_manifest_path or (repo_root / "runtime" / "development" / "approved_build_context_manifest.json")

    for p in (approval_record_path, policy_path, eff_src_inv, eff_build_man):
        if p.is_symlink():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Symlinked authority configuration file rejected.")

    # Single bounded snapshot reads (NO subsequent reopen or re-read anywhere!)
    _, rec_bytes, _ = read_verified_file_snapshot_bounded(
        approval_record_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    try:
        rec_obj = _parse_strict_json_snapshot(rec_bytes, doc_label="approved execution record")
        rec = ApprovedSyntheticExecutionRecord.model_validate(rec_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approved synthetic execution record is invalid or superseded.") from None
    except DataPipelineError:
        raise
    except Exception:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unable to parse approved synthetic execution record.") from None

    # Read policy snapshot, verify SHA-256 BEFORE parsing, then parse EXACT verified bytes
    policy_sha, policy_bytes, _ = read_verified_file_snapshot_bounded(
        policy_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if rec.runtime_policy_sha256 != policy_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Runtime policy SHA-256 mismatches approved execution record.")
    policy_obj = _parse_strict_json_snapshot(policy_bytes, doc_label="runtime policy")
    policy = validate_runtime_policy(policy_obj)

    if rec.execution_scope != policy.stage:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval execution_scope mismatches runtime policy stage.")
    if rec.base_image_digest != policy.base_image.digest:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval base_image_digest mismatches approved policy base image.")
    if rec.entrypoint != policy.workload_security.fixed_entrypoint:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval entrypoint mismatches policy fixed_entrypoint.")
    if rec.command != policy.workload_security.fixed_cmd:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval command mismatches policy fixed_cmd.")

    rt_lock_sha, _, _ = compute_file_sha256_bounded(
        repo_root / "requirements-container-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    dev_lock_sha, _, _ = compute_file_sha256_bounded(
        repo_root / "requirements-container-dev-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if rec.runtime_lockfile_sha256 != rt_lock_sha or rec.dev_lockfile_sha256 != dev_lock_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container dependency lockfile SHA-256 mismatches approval record.")

    # Read build-context manifest snapshot, verify SHA-256 BEFORE parsing, then parse EXACT verified bytes
    man_sha, man_bytes, _ = read_verified_file_snapshot_bounded(
        eff_build_man, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if rec.build_context_manifest_sha256 != man_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest SHA-256 mismatches approval record.")
    man_obj = _parse_strict_json_snapshot(man_bytes, doc_label="build-context manifest")
    try:
        BuildContextManifestSchema.model_validate(man_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest failed strict schema or prohibited-exclusion check.") from None

    # Read source inventory snapshot, verify SHA-256 BEFORE parsing, then parse EXACT verified bytes
    inv_sha, inv_bytes, _ = read_verified_file_snapshot_bounded(
        eff_src_inv, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if rec.approved_source_inventory_sha256 != inv_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory SHA-256 mismatches approval record.")
    inv_obj = _parse_strict_json_snapshot(inv_bytes, doc_label="approved source inventory")
    try:
        source_inv = ApprovedSyntheticSourceInventory.model_validate(inv_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approved synthetic source inventory failed schema check.") from None

    if source_inv.execution_scope != rec.execution_scope:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory scope mismatches execution approval scope.")

    return rec, policy, source_inv


@dataclass(frozen=True)
class ValidatedMountSpec:
    original_path: Path
    resolved_path: Path
    approved_root: Path | None
    destination: str
    expected_sha256: str
    file_size: int
    st_dev: int
    st_ino: int
    st_nlink: int


def validate_host_mount_source(
    host_path: Path,
    *,
    destination: str,
    policy: dict[str, Any] | RuntimeSecurityPolicy,
    approved_root: Path | None = None,
    expected_sha256: str | None = None,
    read_only: bool = True,
) -> ValidatedMountSpec:
    """Validate original path ancestors pre-resolution AND resolved path post-resolution (M1-P4-012 / 018)."""
    pol = policy if isinstance(policy, RuntimeSecurityPolicy) else validate_runtime_policy(policy)
    if not read_only:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Writable host bind mounts are prohibited.")
    if not isinstance(host_path, Path):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Mount source must be a pathlib.Path.")

    if destination not in pol.mount_policy.allowed_destinations:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount destination is not allowlisted.")

    expected_basename = pol.mount_policy.allowed_mount_basenames[destination]
    if host_path.name.lower() != expected_basename.lower():
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Mount source basename does not match destination policy allowlist.",
        )

    raw_s = str(host_path)
    # Reject device prefixes, UNC shares, extended prefixes, alternate data streams, relative/traversal paths
    if raw_s.startswith(("\\\\?\\", "\\\\.\\", "\\\\", "//")) or not host_path.is_absolute():
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Device, UNC, or non-absolute mount path prohibited.")
    # Check ADS colon after drive prefix
    tail = raw_s[2:] if len(raw_s) >= 2 and raw_s[1] == ":" else raw_s
    if ":" in tail:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "NTFS alternate data stream path is prohibited.")
    if ".." in host_path.parts:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Parent traversal '..' in mount path is prohibited.")

    lowered = raw_s.lower().replace("\\", "/")
    if len(host_path.parts) <= 1 or lowered in {"c:/", "e:/", "/"}:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Broad drive or root mounts are prohibited.")

    for bad_sub in pol.mount_policy.prohibited_host_substrings:
        if bad_sub.lower() in lowered:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
                "Prohibited path token rejected for container mount source.",
            )
    if lowered.endswith("/data/datasets") or lowered.endswith("/data/datasets/train.csv"):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual train.csv or data/datasets directory cannot be mounted during Stage 4.2.B.1.",
        )

    # Pre-resolution ancestor walk on original path components (M1-P4-018)
    for anc in (host_path, *host_path.parents):
        if len(anc.parts) <= 1:
            break
        if anc.exists() or anc.is_symlink():
            _check_reparse_or_symlink(anc)

    # Now resolve strictly and re-walk all resolved ancestors
    try:
        resolved = host_path.resolve(strict=True)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Host mount source does not exist.") from None

    for anc in (resolved, *resolved.parents):
        if len(anc.parts) <= 1:
            break
        _check_reparse_or_symlink(anc)

    if resolved.is_dir() or not resolved.is_file():
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Container mount source must be a regular single file.",
        )
    if os.path.normcase(str(resolved)) != os.path.normcase(os.path.normpath(raw_s)):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Mount source path differs after canonical resolution (alias detected).",
        )

    resolved_root: Path | None = None
    if approved_root is not None:
        if not isinstance(approved_root, Path) or not approved_root.is_absolute():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "approved_root must be an absolute Path.")
        for anc in (approved_root, *approved_root.parents):
            if len(anc.parts) <= 1:
                break
            _check_reparse_or_symlink(anc)
        resolved_root = approved_root.resolve(strict=True)
        try:
            resolved.relative_to(resolved_root)
        except ValueError:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
                "Mount source escapes explicit approved host root directory.",
            ) from None

    # Compute SHA-256 with pre-open & pre-read hardlink + descriptor checks (M1-P4-022)
    actual_sha, fsize, st = compute_file_sha256_bounded(resolved, reject_hardlinks=pol.mount_policy.reject_hardlinks)
    if expected_sha256 is not None:
        if not _SHA256_RE.fullmatch(expected_sha256) or actual_sha != expected_sha256:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                "Host mount source SHA-256 mismatches expected checksum.",
            )

    return ValidatedMountSpec(
        original_path=host_path,
        resolved_path=resolved,
        approved_root=resolved_root,
        destination=destination,
        expected_sha256=actual_sha,
        file_size=fsize,
        st_dev=int(getattr(st, "st_dev", 0)),
        st_ino=int(getattr(st, "st_ino", 0)),
        st_nlink=int(getattr(st, "st_nlink", 1)),
    )


def revalidate_mount_spec(spec: ValidatedMountSpec) -> None:
    """Re-verify stable file identity and SHA-256 immediately before container start (TOCTOU reduction)."""
    actual_sha, fsize, st = compute_file_sha256_bounded(spec.resolved_path)
    if (
        actual_sha != spec.expected_sha256
        or fsize != spec.file_size
        or int(getattr(st, "st_ino", 0)) != spec.st_ino
        or int(getattr(st, "st_nlink", 1)) > 1
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_CHANGED,
            "Host mount source identity mutated between validation and container start.",
        )


def expected_docker_mount_sources(resolved_path: Path) -> set[str]:
    """Return exact canonical Windows + documented WSL Desktop backend translated paths (never basename)."""
    canon = os.path.normcase(str(resolved_path))
    accepted = {canon}
    s = str(resolved_path)
    if _WINDOWS_DRIVE_RE.match(s):
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        accepted.add(f"/run/desktop/mnt/host/{drive}{rest}")
        accepted.add(f"/host_mnt/{drive}{rest}")
    return accepted


def verify_inspected_container_against_policy(
    inspect_obj: dict[str, Any],
    *,
    policy: dict[str, Any] | RuntimeSecurityPolicy,
    expected_image_id: str,
    expected_mounts: list[ValidatedMountSpec] | list[tuple[Path, str]],
    expected_dynamic_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compare live `docker inspect` configuration against strict policy & complete mount identities."""
    pol = policy if isinstance(policy, RuntimeSecurityPolicy) else validate_runtime_policy(policy)
    sec = pol.workload_security
    if not isinstance(inspect_obj, dict):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid container inspect payload.")

    if not _IMG_ID_RE.fullmatch(expected_image_id) or inspect_obj.get("Image") != expected_image_id:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container image ID mismatches independently approved image.")

    cfg = inspect_obj.get("Config") or {}
    if cfg.get("User") != sec.user:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container user mismatches non-root policy.")
    if cfg.get("WorkingDir") != sec.working_dir:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container WorkingDir mismatches approved '/app'.")
    if list(cfg.get("Entrypoint") or []) != sec.fixed_entrypoint:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container entrypoint mismatches approved entrypoint.")
    if list(cfg.get("Cmd") or []) != sec.fixed_cmd:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container Cmd must match approved empty command.")

    # Complete Env key & exact value check
    allowed_env: dict[str, str] = dict(sec.base_image_env_defaults)
    allowed_env.update(sec.expected_env_values)
    if expected_dynamic_env:
        allowed_env.update(expected_dynamic_env)
    allowed_keys_union = set(sec.base_image_env_defaults.keys()) | set(sec.allowed_env_keys)

    seen_env_keys: set[str] = set()
    for entry in (cfg.get("Env") or []):
        if "=" not in str(entry):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Malformed container Env entry.")
        k, v = str(entry).split("=", 1)
        if k in seen_env_keys or k not in allowed_keys_union:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Duplicate or unapproved container Env key.")
        seen_env_keys.add(k)
        if k in allowed_env and v != allowed_env[k]:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container Env value mismatches approved value.")
    for req_k, req_v in sec.expected_env_values.items():
        if req_k not in seen_env_keys:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Required container Env variable missing.")

    hc = inspect_obj.get("HostConfig") or {}
    if hc.get("Privileged") is not False:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Privileged container mode rejected.")
    if hc.get("ReadonlyRootfs") is not True:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container ReadonlyRootfs must be True.")
    if hc.get("NetworkMode") != sec.network_mode:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container NetworkMode must equal 'none'.")
    if hc.get("CapDrop") != ["ALL"] or (hc.get("CapAdd") or []):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Capabilities must drop ALL with zero additions.")

    sec_opts = hc.get("SecurityOpt")
    if not isinstance(sec_opts, list) or len(sec_opts) != len(set(sec_opts)):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid or duplicate container SecurityOpt.")
    if set(sec_opts) != set(sec.security_opt):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "SecurityOpt does not strictly match ['no-new-privileges:true'].")

    if (hc.get("PidMode") or "") != "":
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Host PID namespace rejected.")
    if (hc.get("IpcMode") or "") not in ("", "private"):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Non-private IPC namespace rejected.")
    if hc.get("Devices") or [] or hc.get("DeviceRequests") or []:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Host device mappings/requests rejected.")

    rp = hc.get("RestartPolicy") or {}
    if rp.get("Name") != "no" or rp.get("MaximumRetryCount", 0) != 0:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container restart policy must be 'no'.")

    log_cfg = hc.get("LogConfig") or {}
    if log_cfg.get("Type") not in sec.allowed_log_drivers:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unapproved container logging driver.")

    if hc.get("PidsLimit") != sec.pids_limit or hc.get("Memory") != sec.memory_bytes or hc.get("NanoCpus") != sec.nano_cpus:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container resource limits mismatch policy.")

    tmpfs_actual = hc.get("Tmpfs")
    if not isinstance(tmpfs_actual, dict) or set(tmpfs_actual.keys()) != {"/tmp"}:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container Tmpfs must configure '/tmp' only.")
    try:
        if _parse_mount_opt_set(str(tmpfs_actual["/tmp"])) != _parse_mount_opt_set(sec.tmpfs_mounts["/tmp"]):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container /tmp tmpfs flags mismatch policy.")
    except ValueError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Contradictory or duplicate /tmp tmpfs flags.") from None

    # Complete exact mount identity check (M1-P4-012)
    actual_mounts = inspect_obj.get("Mounts")
    if not isinstance(actual_mounts, list) or len(actual_mounts) != len(expected_mounts):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Container mount cardinality mismatch.")

    by_dest: dict[str, dict[str, Any]] = {}
    seen_srcs: set[str] = set()
    for m in actual_mounts:
        dst = str(m.get("Destination", ""))
        src = str(m.get("Source", ""))
        if dst in by_dest:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Duplicate mount destination detected.")
        norm_src = os.path.normcase(src) if _WINDOWS_DRIVE_RE.match(src) else src
        if norm_src in seen_srcs or "docker.sock" in src.lower():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Duplicate or prohibited mount source detected.")
        seen_srcs.add(norm_src)
        by_dest[dst] = m

    for em in expected_mounts:
        if isinstance(em, ValidatedMountSpec):
            resolved_src, dst = em.resolved_path, em.destination
        else:
            p, dst = em
            resolved_src = p.resolve(strict=False)

        if dst not in by_dest:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Required mount destination missing.")
        am = by_dest[dst]
        if am.get("Type") != "bind" or am.get("RW") is not False:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Mount must be a read-only bind mount.")
        prop = str(am.get("Propagation", ""))
        if prop not in pol.mount_policy.allowed_mount_propagations:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Unexpected mount propagation mode.")
        actual_src = str(am.get("Source", ""))
        actual_src_norm = os.path.normcase(actual_src) if _WINDOWS_DRIVE_RE.match(actual_src) else actual_src
        allowed_src_forms = expected_docker_mount_sources(resolved_src)
        if actual_src_norm not in allowed_src_forms:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Container mount source identity mismatches exact approved host path (same-basename substitution blocked).",
            )

    return {
        "verified": True,
        "container_id": inspect_obj.get("Id"),
        "image_id": inspect_obj.get("Image"),
        "user": cfg.get("User"),
        "working_dir": cfg.get("WorkingDir"),
        "network_mode": hc.get("NetworkMode"),
        "readonly_rootfs": hc.get("ReadonlyRootfs"),
        "mount_count": len(actual_mounts),
    }


# ---------------------------------------------------------------------------
# Strict Recursive JSON Output Parser & Schema Check (M1-P4-014)
# ---------------------------------------------------------------------------

def _measure_depth_and_validate(obj: Any, *, depth: int = 1) -> None:
    if depth > MAX_COLLECTOR_JSON_DEPTH:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Workload output exceeded max JSON nesting depth.")
    if isinstance(obj, dict):
        if len(obj) > 64:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Workload JSON object exceeded max key bound.")
        for k, v in obj.items():
            _measure_depth_and_validate(v, depth=depth + 1)
    elif isinstance(obj, list):
        if len(obj) > MAX_COLLECTOR_ARRAY_LEN:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Workload JSON array exceeded length bound.")
        for item in obj:
            _measure_depth_and_validate(item, depth=depth + 1)
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            raise DataPipelineError(DataErrorCode.DATA_NONFINITE_VALUE, "Non-finite float in workload output.")
    elif isinstance(obj, str):
        if len(obj) > MAX_COLLECTOR_STRING_LENGTH or _CONTROL_CHAR_RE.search(obj):
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Oversized or control-char string in output.")
        if obj.startswith(_PROHIBITED_SENTINEL_PREFIXES):
            raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Prohibited sentinel identifier emitted in output.")


def _no_duplicate_keys_object_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise DataPipelineError(DataErrorCode.DATA_CSV_INVALID, "Duplicate JSON key in runtime output.")
        if k.lower() in _PROHIBITED_NESTED_KEYS:
            raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Prohibited raw data key emitted in workload output.")
        out[k] = v
    return out


def parse_and_validate_collector_output(
    stdout_text: str | bytes,
    stderr_text: str | bytes = "",
    *,
    max_bytes: int = MAX_COLLECTOR_OUTPUT_BYTES,
    expected_aggregates: dict[str, int] | None = None,
    expected_canonical_fingerprint: str | None = None,
    expected_raw_sha256: str | None = None,
    expected_fingerprint_protocol: str | None = None,
) -> dict[str, Any]:
    """Strictly parse, schema-check, and identity-bind bounded container JSON output (M1-P4-014 / M1-P4-025)."""
    if isinstance(stderr_text, bytes):
        stderr_str = stderr_text.decode("utf-8", errors="replace")
    else:
        stderr_str = stderr_text
    if stderr_str and stderr_str.strip():
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Unexpected non-empty stderr emitted by restricted workload.")

    if isinstance(stdout_text, bytes):
        if len(stdout_text) > max_bytes:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Workload stdout exceeded collector byte bound.")
        try:
            stdout_str = stdout_text.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid UTF-8 bytes in workload stdout.") from None
    else:
        stdout_str = stdout_text
        raw_b = stdout_str.encode("utf-8", errors="strict")
        if len(raw_b) > max_bytes:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Workload stdout exceeded collector byte bound.")

    if not stdout_str.strip():
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Empty workload stdout rejected.")

    stripped = stdout_str.strip()
    try:
        decoder = json.JSONDecoder(object_pairs_hook=_no_duplicate_keys_object_hook)
        obj, end_idx = decoder.raw_decode(stripped)
    except DataPipelineError:
        raise
    except Exception:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Malformed JSON in workload stdout.") from None

    if end_idx != len(stripped) or not isinstance(obj, dict):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Trailing content or non-object JSON in stdout.")

    _measure_depth_and_validate(obj)

    try:
        validated = RestrictedRuntimeResultSchema.model_validate(obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Workload JSON failed strict recursive result schema.") from None

    if validated.status == "PASS":
        if (
            not isinstance(expected_aggregates, dict)
            or expected_canonical_fingerprint is None
            or expected_raw_sha256 is None
            or expected_fingerprint_protocol is None
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "PASS validation requires independent expected_aggregates, canonical fingerprint, raw_sha256, and protocol.",
            )
        if not _SHA256_RE.fullmatch(expected_canonical_fingerprint) or not _SHA256_RE.fullmatch(expected_raw_sha256):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Invalid expected canonical fingerprint or raw SHA-256 format.",
            )
        if not isinstance(expected_fingerprint_protocol, str) or not expected_fingerprint_protocol.strip():
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid expected fingerprint protocol.")

        si = validated.synthetic_ingestion
        fp = validated.fingerprint_verification
        pc = validated.permitted_canary
        assert si is not None and fp is not None and pc is not None

        req_keys = ("row_count", "patient_count", "positive_count", "negative_count", "feature_count")
        for rk in req_keys:
            if rk not in expected_aggregates or type(expected_aggregates[rk]) is not int:
                raise DataPipelineError(
                    DataErrorCode.DATA_CONTEXT_INVALID,
                    f"Missing or non-int expected_aggregates[{rk}] for PASS validation.",
                )
        if (
            si.row_count != expected_aggregates["row_count"]
            or si.patient_count != expected_aggregates["patient_count"]
            or si.positive_count != expected_aggregates["positive_count"]
            or si.negative_count != expected_aggregates["negative_count"]
            or si.feature_count != expected_aggregates["feature_count"]
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Workload aggregate counts or feature_count mismatch independently expected synthetic fixture counts.",
            )
        if fp.protocol != expected_fingerprint_protocol:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                "Workload fingerprint protocol mismatches expected protocol.",
            )
        if fp.synthetic_canonical_fingerprint != expected_canonical_fingerprint:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                "Workload canonical dataset fingerprint mismatches independently expected fingerprint.",
            )
        if pc.raw_sha256 != expected_raw_sha256:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                "Workload permitted canary raw SHA-256 mismatches independently expected raw SHA-256.",
            )

    return validated.model_dump()


# ---------------------------------------------------------------------------
# Pure Synthetic Byte Core & Fixed Container Reader (M1-P4-013)
# ---------------------------------------------------------------------------

def ingest_verified_synthetic_bytes(
    raw_bytes: bytes,
    *,
    expected_synthetic_sha256: str,
    config: DevelopmentConfig,
    project_root: Path,
    source_label: str = "synthetic_fixture://in_memory",
) -> tuple[DatasetValidationReport, DatasetContext]:
    """Pure byte-level verification, schema check, DatasetContext construction & fingerprint (no file I/O on input)."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "raw_bytes must be bytes.")
    if not _SHA256_RE.fullmatch(expected_synthetic_sha256):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected synthetic SHA-256 format.")

    raw_b = bytes(raw_bytes)
    if len(raw_b) == 0 or len(raw_b) > MAX_SOURCE_FILE_BYTES:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Synthetic snapshot bytes invalid/oversized.")

    actual_sha = hashlib.sha256(raw_b).hexdigest()
    if actual_sha != expected_synthetic_sha256:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Synthetic snapshot SHA-256 mismatch against expected checksum.",
        )

    validate_source_schemas_against_config(config, project_root=project_root)

    parsed = parse_verified_csv_bytes(
        raw_b,
        raw_sha256=actual_sha,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        source_label=source_label,
    )
    report, ctx = validate_parsed_dataset(
        parsed,
        config=config,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        enforce_v2_release_counts=False,
        enforce_v2_landmark_missingness=True,
        require_3_landmarks_per_patient=True,
        access_context=None,
    )
    fp = compute_dataset_fingerprint(ctx)
    if fp != ctx.canonical_dataset_fingerprint:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Recomputed synthetic fingerprint mismatch.")
    return report, ctx


def execute_restricted_synthetic_snapshot_ingestion(*_args: Any, **_kwargs: Any) -> Any:
    """Removed arbitrary-path reader (M1-P4-013): unconditionally fail closed before opening any file."""
    raise DataPipelineError(
        DataErrorCode.DATA_ACCESS_DENIED,
        "Arbitrary-path synthetic snapshot ingestion was removed (M1-P4-013); use fixed container entrypoint or ingest_verified_synthetic_bytes.",
    )


def execute_fixed_container_synthetic_ingestion(*, expected_synthetic_sha256: str) -> tuple[DatasetValidationReport, DatasetContext]:
    """Read ONLY the fixed container mount paths under `/workspace` in restricted Linux runtime."""
    if not _SHA256_RE.fullmatch(expected_synthetic_sha256):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected synthetic SHA-256.")

    for p in (CONTAINER_FIXED_SYNTHETIC_INPUT, CONTAINER_FIXED_CONFIG_PATH, CONTAINER_FIXED_SCHEMA_ROOT):
        if p.is_symlink() or not p.exists():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Fixed container workspace paths are absent or symlinked.")

    config: DevelopmentConfig = load_development_config(
        CONTAINER_FIXED_CONFIG_PATH,
        project_root=Path("/workspace"),
        verify_dataset_exists=False,
    )

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(CONTAINER_FIXED_SYNTHETIC_INPUT), flags)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Unable to open fixed container synthetic input.") from None

    try:
        st_before = os.fstat(fd)
        if not stat.S_ISREG(st_before.st_mode) or st_before.st_size <= 0 or st_before.st_size > MAX_SOURCE_FILE_BYTES:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Container synthetic input size/type invalid.")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_SOURCE_FILE_BYTES:
            c = os.read(fd, min(65536, MAX_SOURCE_FILE_BYTES + 1 - total))
            if not c:
                break
            chunks.append(c)
            total += len(c)
        if total > MAX_SOURCE_FILE_BYTES:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "Container synthetic input exceeded size limit.")
        st_after = os.fstat(fd)
        if st_after.st_size != st_before.st_size or st_after.st_mtime_ns != st_before.st_mtime_ns:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "Container synthetic input mutated during read.")
    finally:
        os.close(fd)

    return ingest_verified_synthetic_bytes(
        b"".join(chunks),
        expected_synthetic_sha256=expected_synthetic_sha256,
        config=config,
        project_root=Path("/workspace"),
        source_label="restricted_container://fixed_synthetic_input",
    )
