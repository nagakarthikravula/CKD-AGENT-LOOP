"""Stage 4.2.D.1 actual-capable verification boundary, authority validation & Run A/B contracts.

Preserves all Stage C / V4 guarantees:
- Reuses `read_verified_file_snapshot_bounded` and `_parse_strict_json_snapshot` (M1-P4-024).
- Leaves `parse_and_validate_collector_output` untouched with mandatory canonical fingerprint (M1-P4-025).
- Adds separate strict `ActualRunAResultSchema` (CANDIDATE_OBSERVED) and
  `ActualRunBResultSchema` (mandatory canonical match against Run A) contracts.
- Implements metadata-only host mount spec validation (`validate_host_actual_mount_spec`,
  ZERO host file opens/reads/hashes) and container fixed-path ingestion (`execute_fixed_actual_container_ingestion`)
  with verification-only internal summary (NO public/forged actual `DatasetContext`, D1-C07).
"""

from __future__ import annotations

import csv
import datetime as dt
import errno
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ml.config import (
    EXPECTED_FEATURE_BUNDLE,
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_CATEGORICAL_PREDICTORS,
    VERIFIED_V2_NUMERIC_PREDICTORS,
    DevelopmentConfig,
    load_development_config,
)
from ml.config.errors import ConfigurationError
from ml.config.loader import (
    MAX_CONFIG_FILE_BYTES,
    _StrictSafeLoader,
    _inspect_yaml_events_and_structure,
    _normalize_lists_to_tuples_for_schema,
    _scan_for_forged_authorization_keys,
)
from ml.config.path_policy import resolve_artifact_root_path, resolve_development_dataset_path
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_access import MAX_SOURCE_FILE_BYTES, AccessMode
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import parse_verified_csv_bytes
from ml.data_validator import (
    EXPECTED_DEV_SPLIT_TOKEN,
    EXPECTED_PREDICTION_MONTHS,
    EXPECTED_SEX_CATEGORIES,
    validate_source_schemas_against_config,
)
from ml.dataset_fingerprint import (
    DATASET_FINGERPRINT_PROTOCOL_VERSION,
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
    TARGET_SCHEMA_IDENTITY,
    compute_canonical_digest_from_frames,
    validate_strict_float64_scalar,
    validate_strict_int64_scalar,
)
from ml.runtime_boundary import (
    MAX_AUTHORITY_DOC_BYTES,
    MAX_COLLECTOR_OUTPUT_BYTES,
    PINNED_BASE_IMAGE_DIGEST,
    ApprovedEnginePolicy,
    BaseImagePolicy,
    BuildContextManifestSchema,
    EffectiveRuntimeReport,
    ExecutionBudgetsPolicy,
    MountPolicy,
    RuntimeSecurityPolicy,
    ValidatedMountSpec,
    WorkloadSecurityPolicy,
    _check_reparse_or_symlink,
    _measure_depth_and_validate,
    _no_duplicate_keys_object_hook,
    _parse_strict_json_snapshot,
    _SHA256_RE,
    _IMG_ID_RE,
    compute_file_sha256_bounded,
    read_verified_file_snapshot_bounded,
    verify_inspected_container_against_policy,
)

CONTAINER_FIXED_ACTUAL_INPUT = Path("/workspace/input/actual_train.csv")
CONTAINER_FIXED_SCHEMA_ROOT = Path("/workspace/data/schema")
CONTAINER_FIXED_CONFIG_PATH = Path("/workspace/configs/ml/development.yaml")
TRUSTED_AUTHORITY_DIR_RELPATH = "runtime/development/trusted_authority"
TRUSTED_AUTHORITY_REGISTRY_FILENAME = "d1_authority_registry.json"
DEFAULT_OPERATOR_TRUST_ANCHOR_PATH: Path = (
    Path(r"C:\ProgramData\CKD_Agent_Loop\m1_dev\operator_trust_anchor.json")
    if os.name == "nt"
    else Path("/etc/ckd-agent-loop/m1_dev/operator_trust_anchor.json")
)
OPERATOR_TRUST_ANCHOR_PATH: Path = DEFAULT_OPERATOR_TRUST_ANCHOR_PATH
_WORKSPACE_REPO_ROOT = Path(__file__).resolve().parent.parent
_ASCII_INT_RE = re.compile(r"^[+-]?[0-9]+$", re.ASCII)

D1_SYNTHETIC_RUN_A_SCOPE = "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A"
D1_SYNTHETIC_RUN_B_SCOPE = "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B"
ACTUAL_RUN_A_SCOPE = "ACTUAL_V2_RUN_A_ESTABLISHMENT"
ACTUAL_RUN_B_SCOPE = "ACTUAL_V2_RUN_B_REPRODUCIBILITY"

ALL_D1_SCOPES = frozenset({
    D1_SYNTHETIC_RUN_A_SCOPE,
    D1_SYNTHETIC_RUN_B_SCOPE,
    ACTUAL_RUN_A_SCOPE,
    ACTUAL_RUN_B_SCOPE,
})
SYNTHETIC_D1_SCOPES = frozenset({D1_SYNTHETIC_RUN_A_SCOPE, D1_SYNTHETIC_RUN_B_SCOPE})
ACTUAL_D1_SCOPES = frozenset({ACTUAL_RUN_A_SCOPE, ACTUAL_RUN_B_SCOPE})


class _StrictD1Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


def _parse_iso_utc(ts: str) -> dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid ISO-8601 UTC timestamp.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include UTC timezone offset.")
    return parsed.astimezone(dt.timezone.utc)


class D1WorkloadSecurityPolicy(_StrictD1Model):
    """D.1 workload policy supporting synthetic actual-path or future actual modes."""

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
    def _validate_security(self) -> "D1WorkloadSecurityPolicy":
        WorkloadSecurityPolicy.model_validate(self.model_dump())
        return self


class D1RuntimePolicy(_StrictD1Model):
    policy_id: Literal["m1-dev-d1-restricted-runtime-policy"]
    policy_version: Literal["4.2.d1"]
    stage: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A",
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B",
        "ACTUAL_V2_RUN_A_ESTABLISHMENT",
        "ACTUAL_V2_RUN_B_REPRODUCIBILITY",
    ]
    approved_engine: ApprovedEnginePolicy
    base_image: BaseImagePolicy
    workload_security: D1WorkloadSecurityPolicy
    mount_policy: MountPolicy
    execution_budgets: ExecutionBudgetsPolicy
    actual_data_execution_enabled: bool

    @model_validator(mode="after")
    def _check_domain_flag(self) -> "D1RuntimePolicy":
        if self.stage in SYNTHETIC_D1_SCOPES and self.actual_data_execution_enabled is not False:
            raise ValueError("Synthetic D.1 scope must keep actual_data_execution_enabled=False.")
        return self


class D1SourceEntry(_StrictD1Model):
    role: Literal[
        "dataset_input",
        "schema_feature_json",
        "schema_feature_dict",
        "schema_target_json",
        "development_config",
    ]
    relative_path: str = Field(min_length=1, max_length=256)
    approved_root_relpath: str = Field(min_length=1, max_length=256)
    destination: str = Field(min_length=1, max_length=256)
    expected_sha256: str
    expected_size_bytes: int = Field(ge=1, le=MAX_SOURCE_FILE_BYTES)
    file_classification: Literal["SYNTHETIC_FIXTURE", "ACTUAL_V2_DEVELOPMENT", "NON_PATIENT_SCHEMA", "DEVELOPMENT_CONFIG"]

    @model_validator(mode="after")
    def _check_source(self) -> "D1SourceEntry":
        if not _SHA256_RE.fullmatch(self.expected_sha256):
            raise ValueError("Invalid expected_sha256.")
        low = self.relative_path.lower().replace("\\", "/")
        fname = Path(low).name
        if fname in {"validation.csv", "validation_optional_targets.csv", "train_optional_targets.csv", "final_test.csv"}:
            raise ValueError("Prohibited validation/optional/restricted dataset in D.1 inventory.")
        return self


class D1SourceInventory(_StrictD1Model):
    inventory_version: Literal["4.2.d1"]
    execution_scope: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A",
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B",
        "ACTUAL_V2_RUN_A_ESTABLISHMENT",
        "ACTUAL_V2_RUN_B_REPRODUCIBILITY",
    ]
    fixture_or_dataset_id: str = Field(min_length=1, max_length=128)
    input_classification: Literal["SYNTHETIC_FIXTURE", "ACTUAL_V2_DEVELOPMENT"]
    expected_aggregates: dict[str, int]
    expected_missingness: dict[str, int]
    expected_canonical_fingerprint: str | None = None
    sources: list[D1SourceEntry]

    @model_validator(mode="after")
    def _check_inv(self) -> "D1SourceInventory":
        if self.execution_scope in SYNTHETIC_D1_SCOPES and self.input_classification != "SYNTHETIC_FIXTURE":
            raise ValueError("Synthetic D.1 inventory cannot classify input as actual.")
        if self.execution_scope in ACTUAL_D1_SCOPES and self.input_classification != "ACTUAL_V2_DEVELOPMENT":
            raise ValueError("Actual D.1 inventory must use ACTUAL_V2_DEVELOPMENT classification.")
        req_agg = {"row_count", "patient_count", "positive_count", "negative_count", "feature_count"}
        if set(self.expected_aggregates.keys()) != req_agg:
            raise ValueError("Invalid expected_aggregates key set.")
        for k, v in self.expected_aggregates.items():
            if type(v) is not int or v < 0:
                raise ValueError(f"Non-int aggregate {k}.")
        if (
            self.expected_aggregates["positive_count"] + self.expected_aggregates["negative_count"]
            != self.expected_aggregates["row_count"]
        ):
            raise ValueError("Class counts mismatch row_count.")
        req_miss = set(NULLABLE_HISTORICAL_FLOAT_PREDICTORS)
        if set(self.expected_missingness.keys()) != req_miss:
            raise ValueError("Invalid expected_missingness key set.")
        for k, v in self.expected_missingness.items():
            if type(v) is not int or v < 0:
                raise ValueError(f"Non-int missingness {k}.")
        if self.expected_canonical_fingerprint is not None and not _SHA256_RE.fullmatch(self.expected_canonical_fingerprint):
            raise ValueError("Invalid expected_canonical_fingerprint.")
        roles = [s.role for s in self.sources]
        dests = [s.destination for s in self.sources]
        if len(roles) != 5 or len(set(roles)) != 5 or len(set(dests)) != 5:
            raise ValueError("D.1 source inventory must contain exact 5 unique mounts.")
        req_dests = {
            "/workspace/input/actual_train.csv",
            "/workspace/data/schema/feature_schema.json",
            "/workspace/data/schema/feature_dictionary.csv",
            "/workspace/data/schema/target_schema.json",
            "/workspace/configs/ml/development.yaml",
        }
        if set(dests) != req_dests:
            raise ValueError("Mount destination set mismatch.")
        return self


class OperatorExecutionApprovalRecord(_StrictD1Model):
    """Complete 24+ field independently governed execution approval schema (Section 22)."""

    approval_schema_version: Literal["4.2.d1"]
    approval_id: str = Field(min_length=3, max_length=128)
    assignment_id: Literal["M1-A10-D1", "M1-A10-RUN-A", "M1-A10-RUN-B"]
    execution_scope: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A",
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B",
        "ACTUAL_V2_RUN_A_ESTABLISHMENT",
        "ACTUAL_V2_RUN_B_REPRODUCIBILITY",
    ]
    verification_run_id: str = Field(min_length=3, max_length=128)
    implementation_manifest_sha256: str
    approved_image_tag: str = Field(min_length=3, max_length=128)
    approved_image_id: str
    base_image_digest: Literal[PINNED_BASE_IMAGE_DIGEST]
    build_context_manifest_sha256: str
    approved_source_inventory_sha256: str
    runtime_policy_sha256: str
    runtime_lockfile_sha256: str
    dev_lockfile_sha256: str
    config_sha256: str
    metadata_sha256s: dict[str, str]
    expected_dataset_relpath: str = Field(min_length=1, max_length=256)
    expected_dataset_size_bytes: int = Field(ge=1, le=MAX_SOURCE_FILE_BYTES)
    expected_raw_sha256: str
    exact_mount_destinations: list[str]
    entrypoint: list[Literal["python", "/app/scripts/verify_development_runtime.py"]]
    command: list[str]
    fingerprint_protocol: Literal["m1-dataset-fingerprint-v1"]
    lifecycle_status: Literal["APPROVED"]
    superseded: Literal[False]
    actual_data_execution_enabled: bool
    validity_not_before_utc: str
    validity_not_after_utc: str
    operator_identity_ref: str = Field(min_length=3, max_length=128)
    # Run B reproducibility mandatory bindings (must be None for Run A establishment)
    run_a_execution_id: str | None = None
    run_a_evidence_sha256: str | None = None
    expected_canonical_fingerprint: str | None = None

    @model_validator(mode="after")
    def _validate_record(self) -> "OperatorExecutionApprovalRecord":
        if not _IMG_ID_RE.fullmatch(self.approved_image_id):
            raise ValueError("approved_image_id must be sha256:<64hex>.")
        for fn in (
            "implementation_manifest_sha256",
            "build_context_manifest_sha256",
            "approved_source_inventory_sha256",
            "runtime_policy_sha256",
            "runtime_lockfile_sha256",
            "dev_lockfile_sha256",
            "config_sha256",
            "expected_raw_sha256",
        ):
            if not _SHA256_RE.fullmatch(getattr(self, fn)):
                raise ValueError(f"Invalid SHA-256 in {fn}.")
        req_meta = {"feature_schema.json", "feature_dictionary.csv", "target_schema.json"}
        if set(self.metadata_sha256s.keys()) != req_meta:
            raise ValueError("metadata_sha256s must match 3 approved schema files.")
        for mk, mv in self.metadata_sha256s.items():
            if not _SHA256_RE.fullmatch(mv):
                raise ValueError(f"Invalid metadata SHA-256 for {mk}.")
        if self.command != []:
            raise ValueError("Approved command must be empty.")
        nb = _parse_iso_utc(self.validity_not_before_utc)
        na = _parse_iso_utc(self.validity_not_after_utc)
        if na <= nb:
            raise ValueError("validity_not_after_utc must be after validity_not_before_utc.")

        if self.execution_scope in SYNTHETIC_D1_SCOPES and self.actual_data_execution_enabled is not False:
            raise ValueError("Synthetic D.1 approval cannot enable actual_data_execution_enabled.")
        if self.execution_scope in ACTUAL_D1_SCOPES and self.actual_data_execution_enabled is not True:
            raise ValueError("Actual scope requires explicit actual_data_execution_enabled=True (blocked in D.1 runtime).")

        if self.execution_scope in {D1_SYNTHETIC_RUN_A_SCOPE, ACTUAL_RUN_A_SCOPE}:
            if (
                self.run_a_execution_id is not None
                or self.run_a_evidence_sha256 is not None
                or self.expected_canonical_fingerprint is not None
            ):
                raise ValueError("Run A establishment approval must not carry Run B reference fields.")
        else:
            if not self.run_a_execution_id or not self.run_a_evidence_sha256 or not self.expected_canonical_fingerprint:
                raise ValueError("Run B approval requires run_a_execution_id, run_a_evidence_sha256, and expected_canonical_fingerprint.")
            if not _SHA256_RE.fullmatch(self.run_a_evidence_sha256) or not _SHA256_RE.fullmatch(self.expected_canonical_fingerprint):
                raise ValueError("Run B reference digests must be 64-hex SHA-256.")
        return self


class VerificationStageTimings(_StrictD1Model):
    snapshot_read_seconds: float = Field(ge=0.0)
    raw_checksum_seconds: float = Field(ge=0.0)
    csv_parse_seconds: float = Field(ge=0.0)
    validation_seconds: float = Field(ge=0.0)
    fingerprint_seconds: float = Field(ge=0.0)
    total_workload_seconds: float = Field(ge=0.0)
    peak_rss_bytes: int | None = Field(default=None, ge=0)


class ActualVerificationAggregates(_StrictD1Model):
    passed: Literal[True]
    row_count: int = Field(ge=1)
    patient_count: int = Field(ge=1)
    positive_count: int = Field(ge=0)
    negative_count: int = Field(ge=0)
    feature_count: Literal[37]
    missingness_counts: dict[str, int]
    dataset_version: Literal["V2"]
    feature_schema_version: Literal["2.0"]
    feature_bundle: Literal["full_v2"]
    target_column: Literal["simulated_decline_5pct_12m"]
    production_lineage_eligible: Literal[False]

    @model_validator(mode="after")
    def _check_counts(self) -> "ActualVerificationAggregates":
        for f in ("row_count", "patient_count", "positive_count", "negative_count"):
            if type(getattr(self, f)) is not int:
                raise ValueError(f"Bool invalid for {f}.")
        if self.positive_count + self.negative_count != self.row_count:
            raise ValueError("positive_count + negative_count must equal row_count.")
        if set(self.missingness_counts.keys()) != set(NULLABLE_HISTORICAL_FLOAT_PREDICTORS):
            raise ValueError("Invalid missingness_counts key set.")
        for k, v in self.missingness_counts.items():
            if type(v) is not int or v < 0:
                raise ValueError(f"Invalid missingness count for {k}.")
        return self


class ActualRunAResultSchema(_StrictD1Model):
    """Run A first-run establishment result contract (CANDIDATE_OBSERVED, synthetic or future Run A)."""

    result_schema_version: Literal["4.2.d1"]
    status: Literal["PASS", "FAIL"]
    verification_scope: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A",
        "ACTUAL_V2_RUN_A_ESTABLISHMENT",
    ]
    verification_run_id: str = Field(min_length=3, max_length=128)
    canonical_fingerprint_status: Literal["CANDIDATE_OBSERVED", "FAILED"]
    fingerprint_protocol: Literal["m1-dataset-fingerprint-v1"]
    observed_raw_sha256: str | None = None
    observed_size_bytes: int | None = Field(default=None, ge=1)
    observed_canonical_fingerprint: str | None = None
    metadata_sha256s: dict[str, str] | None = None
    config_sha256: str | None = None
    effective_runtime: EffectiveRuntimeReport | None = None
    aggregates: ActualVerificationAggregates | None = None
    timings: VerificationStageTimings | None = None
    production_lineage_eligible: Literal[False]
    error_code: str | None = Field(default=None, max_length=64)
    message: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _check_run_a(self) -> "ActualRunAResultSchema":
        if self.status == "PASS":
            if (
                self.canonical_fingerprint_status != "CANDIDATE_OBSERVED"
                or self.error_code is not None
                or self.message is not None
                or not self.observed_raw_sha256
                or not _SHA256_RE.fullmatch(self.observed_raw_sha256)
                or not self.observed_canonical_fingerprint
                or not _SHA256_RE.fullmatch(self.observed_canonical_fingerprint)
                or not self.config_sha256
                or not _SHA256_RE.fullmatch(self.config_sha256)
                or not self.metadata_sha256s
                or set(self.metadata_sha256s.keys()) != {"feature_schema.json", "feature_dictionary.csv", "target_schema.json"}
                or any(not _SHA256_RE.fullmatch(v) for v in self.metadata_sha256s.values())
                or self.effective_runtime is None
                or not self.effective_runtime.passed
                or not self.effective_runtime.tmpfs_nosuid_verified
                or not self.effective_runtime.tmpfs_nodev_verified
                or self.aggregates is None
            ):
                raise ValueError("Run A PASS invariant unsatisfied.")
        else:
            if not self.error_code or not self.message or self.canonical_fingerprint_status != "FAILED":
                raise ValueError("Run A FAIL requires error_code, message, and FAILED status.")
        return self


class ActualRunBResultSchema(_StrictD1Model):
    """Run B reproducibility result contract requiring exact canonical match against Run A."""

    result_schema_version: Literal["4.2.d1"]
    status: Literal["PASS", "FAIL"]
    verification_scope: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B",
        "ACTUAL_V2_RUN_B_REPRODUCIBILITY",
    ]
    verification_run_id: str = Field(min_length=3, max_length=128)
    run_a_execution_id: str = Field(min_length=3, max_length=128)
    canonical_fingerprint_status: Literal["REPRODUCIBILITY_MATCHED", "FAILED"]
    fingerprint_protocol: Literal["m1-dataset-fingerprint-v1"]
    observed_raw_sha256: str | None = None
    observed_size_bytes: int | None = Field(default=None, ge=1)
    observed_canonical_fingerprint: str | None = None
    metadata_sha256s: dict[str, str] | None = None
    config_sha256: str | None = None
    effective_runtime: EffectiveRuntimeReport | None = None
    aggregates: ActualVerificationAggregates | None = None
    timings: VerificationStageTimings | None = None
    production_lineage_eligible: Literal[False]
    error_code: str | None = Field(default=None, max_length=64)
    message: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _check_run_b(self) -> "ActualRunBResultSchema":
        if self.status == "PASS":
            if (
                self.canonical_fingerprint_status != "REPRODUCIBILITY_MATCHED"
                or self.error_code is not None
                or self.message is not None
                or not self.observed_raw_sha256
                or not _SHA256_RE.fullmatch(self.observed_raw_sha256)
                or not self.observed_canonical_fingerprint
                or not _SHA256_RE.fullmatch(self.observed_canonical_fingerprint)
                or not self.config_sha256
                or not _SHA256_RE.fullmatch(self.config_sha256)
                or not self.metadata_sha256s
                or set(self.metadata_sha256s.keys()) != {"feature_schema.json", "feature_dictionary.csv", "target_schema.json"}
                or any(not _SHA256_RE.fullmatch(v) for v in self.metadata_sha256s.values())
                or self.effective_runtime is None
                or not self.effective_runtime.passed
                or not self.effective_runtime.tmpfs_nosuid_verified
                or not self.effective_runtime.tmpfs_nodev_verified
                or self.aggregates is None
            ):
                raise ValueError("Run B PASS invariant unsatisfied.")
        else:
            if not self.error_code or not self.message or self.canonical_fingerprint_status != "FAILED":
                raise ValueError("Run B FAIL requires error_code, message, and FAILED status.")
        return self


def _confine_relative_file(base_dir: Path, relpath: str, *, label: str) -> Path:
    if not isinstance(relpath, str) or not relpath.strip() or relpath.startswith("/") or ":" in relpath or "\\" in relpath:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Unsafe relative path in {label}.")
    if ".." in Path(relpath).parts:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Parent traversal prohibited in {label}.")
    _check_reparse_or_symlink(base_dir)
    base_res = base_dir.resolve(strict=True)
    cand = base_dir / relpath
    for anc in (cand, *cand.parents):
        if len(anc.parts) <= 1:
            break
        if anc == base_dir or anc == base_res:
            break
        if anc.exists() or anc.is_symlink():
            _check_reparse_or_symlink(anc)
    try:
        cand_res = cand.resolve(strict=True)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Missing target in {label}.") from None
    _check_reparse_or_symlink(cand_res)
    try:
        cand_res.relative_to(base_res)
    except ValueError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Resolved path escapes {label}.") from None
    return cand_res


class TrustedRegisteredApprovalEntry(_StrictD1Model):
    """Independently controlled registry entry pinning an approved execution record and authority artifacts (M1-P4-027)."""

    approval_id: str = Field(min_length=3, max_length=128)
    execution_scope: Literal[
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_A",
        "STAGE_4_2D1_SYNTHETIC_ACTUAL_PATH_RUN_B",
        "ACTUAL_V2_RUN_A_ESTABLISHMENT",
        "ACTUAL_V2_RUN_B_REPRODUCIBILITY",
    ]
    approval_relpath: str = Field(min_length=1, max_length=256)
    expected_approval_sha256: str
    expected_policy_relpath: str = Field(min_length=1, max_length=256)
    expected_policy_sha256: str
    expected_source_inventory_relpath: str = Field(min_length=1, max_length=256)
    expected_source_inventory_sha256: str
    expected_build_context_manifest_relpath: str = Field(min_length=1, max_length=256)
    expected_build_context_manifest_sha256: str

    @model_validator(mode="after")
    def _check_digests(self) -> "TrustedRegisteredApprovalEntry":
        for fn in (
            "expected_approval_sha256",
            "expected_policy_sha256",
            "expected_source_inventory_sha256",
            "expected_build_context_manifest_sha256",
        ):
            if not _SHA256_RE.fullmatch(getattr(self, fn)):
                raise ValueError(f"Invalid SHA-256 in {fn}.")
        return self


class TrustedAuthorityRegistry(_StrictD1Model):
    """Independently governed registry pinning trusted authority root, approval digests, and reservation ledger identity."""

    registry_version: Literal["4.2.d1-add01"]
    registry_id: str = Field(min_length=3, max_length=128)
    trusted_ledger_relpath: str = Field(min_length=1, max_length=256)
    trusted_ledger_store_id: str = Field(min_length=3, max_length=128)
    trusted_ledger_domain: Literal["SYNTHETIC_D1_LEDGER", "ACTUAL_D1_LEDGER"]
    registered_approvals: dict[str, TrustedRegisteredApprovalEntry]


class OperatorTrustAnchorConfig(_StrictD1Model):
    """Independently provisioned operator trust anchor external to callers and untrusted registries (M1-P4-032)."""

    trust_anchor_schema_version: Literal["4.2.d1-add02"]
    trusted_authority_root: str = Field(min_length=3, max_length=512)
    trusted_workspace_root: str = Field(min_length=3, max_length=512)
    pinned_registry_sha256: str
    expected_registry_id: str = Field(min_length=3, max_length=128)
    expected_ledger_store_id: str = Field(min_length=3, max_length=128)
    expected_ledger_domain: Literal["SYNTHETIC_D1_LEDGER", "ACTUAL_D1_LEDGER"]
    operator_provisioner_ref: str = Field(min_length=3, max_length=128)
    provisioned_at_utc: str

    @model_validator(mode="after")
    def _validate_anchor(self) -> "OperatorTrustAnchorConfig":
        if not _SHA256_RE.fullmatch(self.pinned_registry_sha256):
            raise ValueError("pinned_registry_sha256 must be a valid 64-hex SHA-256.")
        _parse_iso_utc(self.provisioned_at_utc)
        for field_name in ("trusted_authority_root", "trusted_workspace_root"):
            raw = getattr(self, field_name)
            if raw.startswith(("\\\\", "//")) or ".." in Path(raw).parts:
                raise ValueError(f"Unsafe path in {field_name}.")
            tail = raw[2:] if len(raw) >= 2 and raw[1] == ":" else raw
            if ":" in tail or not Path(raw).is_absolute():
                raise ValueError(f"{field_name} must be a clean absolute host path.")
        if os.path.normcase(os.path.normpath(self.trusted_authority_root)) == os.path.normcase(
            os.path.normpath(self.trusted_workspace_root)
        ):
            raise ValueError("trusted_authority_root must be distinct from trusted_workspace_root.")
        return self


@dataclass(frozen=True)
class D1AuthorityBundle:
    approval: OperatorExecutionApprovalRecord
    approval_sha256: str
    policy: D1RuntimePolicy
    source_inventory: D1SourceInventory
    build_manifest: BuildContextManifestSchema
    registry: TrustedAuthorityRegistry
    registry_sha256: str
    trusted_ledger_path: Path
    workspace_root: Path


def _resolve_verified_dir_no_symlink(dir_path: Path, *, label: str) -> Path:
    if not isinstance(dir_path, Path) or not dir_path.is_absolute():
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"{label} must be an absolute path.")
    for anc in (dir_path, *dir_path.parents):
        if len(anc.parts) <= 1:
            break
        if anc.exists() or anc.is_symlink():
            _check_reparse_or_symlink(anc)
    try:
        resolved = dir_path.resolve(strict=True)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Missing or inaccessible {label}.") from None
    _check_reparse_or_symlink(resolved)
    if not resolved.is_dir():
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"{label} must be a directory.")
    if os.path.normcase(str(resolved)) != os.path.normcase(os.path.normpath(str(dir_path))):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Path alias detected for {label}.")
    return resolved


def load_and_verify_operator_trust_anchor(
    anchor_path: Path,
) -> tuple[OperatorTrustAnchorConfig, str, Path, Path]:
    """Read, snapshot-hash, and validate independently provisioned operator trust configuration (M1-P4-032)."""
    if not isinstance(anchor_path, Path) or not anchor_path.is_absolute():
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Operator trust anchor path must be absolute.")
    for anc in (anchor_path, *anchor_path.parents):
        if len(anc.parts) <= 1:
            break
        if anc.exists() or anc.is_symlink():
            _check_reparse_or_symlink(anc)
    if not anchor_path.exists():
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Independently provisioned operator trust anchor is missing (fail-closed).",
        )
    anchor_sha, anchor_bytes, _ = read_verified_file_snapshot_bounded(
        anchor_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    anchor_obj = _parse_strict_json_snapshot(anchor_bytes, doc_label="D.1 operator trust anchor")
    try:
        anchor = OperatorTrustAnchorConfig.model_validate(anchor_obj)
    except ValidationError:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED, "Operator trust anchor failed strict schema validation."
        ) from None
    auth_dir = _resolve_verified_dir_no_symlink(Path(anchor.trusted_authority_root), label="trusted_authority_root")
    workspace_root = _resolve_verified_dir_no_symlink(
        Path(anchor.trusted_workspace_root), label="trusted_workspace_root"
    )
    return anchor, anchor_sha, auth_dir, workspace_root


def _verify_d1_authority_from_resolved_roots(
    *,
    approval_id: str,
    auth_dir: Path,
    workspace_root: Path,
    expected_registry_sha256: str,
    expected_registry_id: str | None = None,
    expected_ledger_store_id: str | None = None,
    expected_ledger_domain: str | None = None,
    is_synthetic_test_harness: bool = False,
    now_utc: dt.datetime | None = None,
) -> D1AuthorityBundle:
    """Resolve and verify authority bundle using mandatory external registry SHA-256 BEFORE parsing (M1-P4-032)."""
    if not isinstance(approval_id, str) or not approval_id.strip():
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Valid approval_id is required.")
    if not isinstance(expected_registry_sha256, str) or not _SHA256_RE.fullmatch(expected_registry_sha256):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Mandatory independently pinned expected_registry_sha256 is missing or invalid (M1-P4-032).",
        )

    _check_reparse_or_symlink(workspace_root)
    _check_reparse_or_symlink(auth_dir)

    reg_path = _confine_relative_file(auth_dir, TRUSTED_AUTHORITY_REGISTRY_FILENAME, label="trusted_authority_registry")
    reg_sha, reg_bytes, _ = read_verified_file_snapshot_bounded(
        reg_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if reg_sha != expected_registry_sha256:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Trusted authority registry SHA-256 mismatches independently pinned identity before parse (M1-P4-032).",
        )
    reg_obj = _parse_strict_json_snapshot(reg_bytes, doc_label="D.1 trusted authority registry")
    try:
        registry = TrustedAuthorityRegistry.model_validate(reg_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Trusted authority registry failed strict validation.") from None

    if expected_registry_id is not None and registry.registry_id != expected_registry_id:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Registry ID mismatches operator trust anchor.")
    if expected_ledger_store_id is not None and registry.trusted_ledger_store_id != expected_ledger_store_id:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Ledger store ID mismatches operator trust anchor.")
    if expected_ledger_domain is not None and registry.trusted_ledger_domain != expected_ledger_domain:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Ledger domain mismatches operator trust anchor.")

    if approval_id not in registry.registered_approvals:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "approval_id is not independently registered in trusted authority.")
    reg_entry = registry.registered_approvals[approval_id]
    if reg_entry.approval_id != approval_id:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Registry entry approval_id key mismatch.")

    if is_synthetic_test_harness and (
        reg_entry.execution_scope in ACTUAL_D1_SCOPES or registry.trusted_ledger_domain != "SYNTHETIC_D1_LEDGER"
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Synthetic authority test harness cannot register or resolve actual execution scopes.",
        )
    if registry.trusted_ledger_domain == "SYNTHETIC_D1_LEDGER" and reg_entry.execution_scope in ACTUAL_D1_SCOPES:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Synthetic ledger domain cannot authorize actual execution scope.")
    if registry.trusted_ledger_domain == "ACTUAL_D1_LEDGER" and reg_entry.execution_scope in SYNTHETIC_D1_SCOPES:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Actual ledger domain cannot process synthetic scope.")

    resolved_ledger_path = _confine_relative_file(auth_dir, registry.trusted_ledger_relpath, label="trusted_reservation_ledger")
    resolved_app_path = _confine_relative_file(auth_dir, reg_entry.approval_relpath, label="registered_approval_record")
    resolved_pol_path = _confine_relative_file(workspace_root, reg_entry.expected_policy_relpath, label="registered_runtime_policy")
    resolved_man_path = _confine_relative_file(
        workspace_root, reg_entry.expected_build_context_manifest_relpath, label="registered_build_manifest"
    )
    resolved_inv_path = _confine_relative_file(
        workspace_root, reg_entry.expected_source_inventory_relpath, label="registered_source_inventory"
    )

    app_sha, app_bytes, _ = read_verified_file_snapshot_bounded(
        resolved_app_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if app_sha != reg_entry.expected_approval_sha256:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval SHA-256 mismatches independent trusted registry.")
    app_obj = _parse_strict_json_snapshot(app_bytes, doc_label="D.1 approval record")
    try:
        approval = OperatorExecutionApprovalRecord.model_validate(app_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 approval record failed strict validation.") from None

    if approval.approval_id != approval_id or approval.execution_scope != reg_entry.execution_scope:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Approval ID or scope mismatches trusted registry.")

    eff_now = now_utc or dt.datetime.now(dt.timezone.utc)
    nb = _parse_iso_utc(approval.validity_not_before_utc)
    na = _parse_iso_utc(approval.validity_not_after_utc)
    if eff_now < nb or eff_now > na:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Operator execution approval is outside its validity interval.")

    pol_sha, pol_bytes, _ = read_verified_file_snapshot_bounded(resolved_pol_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True)
    if pol_sha != reg_entry.expected_policy_sha256 or approval.runtime_policy_sha256 != pol_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Runtime policy SHA-256 mismatches trusted registry or approval.")
    pol_obj = _parse_strict_json_snapshot(pol_bytes, doc_label="D.1 runtime policy")
    try:
        policy = D1RuntimePolicy.model_validate(pol_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 runtime policy failed schema validation.") from None

    if policy.stage != approval.execution_scope or policy.base_image.digest != approval.base_image_digest:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 policy stage or base image mismatches approval.")
    if approval.entrypoint != policy.workload_security.fixed_entrypoint or approval.command != policy.workload_security.fixed_cmd:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 entrypoint/cmd mismatches policy.")

    rt_sha, _, _ = compute_file_sha256_bounded(workspace_root / "requirements-container-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES)
    dev_sha, _, _ = compute_file_sha256_bounded(workspace_root / "requirements-container-dev-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES)
    if approval.runtime_lockfile_sha256 != rt_sha or approval.dev_lockfile_sha256 != dev_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Lockfile digests mismatch D.1 approval.")

    man_sha, man_bytes, _ = read_verified_file_snapshot_bounded(
        resolved_man_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if man_sha != reg_entry.expected_build_context_manifest_sha256 or approval.build_context_manifest_sha256 != man_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest SHA-256 mismatches trusted registry or approval.")
    man_obj = _parse_strict_json_snapshot(man_bytes, doc_label="build-context manifest")
    try:
        build_man = BuildContextManifestSchema.model_validate(man_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest failed strict validation.") from None

    inv_sha, inv_bytes, _ = read_verified_file_snapshot_bounded(
        resolved_inv_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if inv_sha != reg_entry.expected_source_inventory_sha256 or approval.approved_source_inventory_sha256 != inv_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory SHA-256 mismatches trusted registry or approval.")
    inv_obj = _parse_strict_json_snapshot(inv_bytes, doc_label="D.1 source inventory")
    try:
        source_inv = D1SourceInventory.model_validate(inv_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 source inventory failed strict validation.") from None

    if source_inv.execution_scope != approval.execution_scope:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory scope mismatches approval scope.")
    if sorted(s.destination for s in source_inv.sources) != sorted(approval.exact_mount_destinations):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Mount destinations mismatch approval.")

    ds_entry = next(s for s in source_inv.sources if s.role == "dataset_input")
    if (
        ds_entry.relative_path != approval.expected_dataset_relpath
        or ds_entry.expected_size_bytes != approval.expected_dataset_size_bytes
        or ds_entry.expected_sha256 != approval.expected_raw_sha256
    ):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Dataset entry in inventory mismatches approval.")

    cfg_entry = next(s for s in source_inv.sources if s.role == "development_config")
    cfg_sha, _, _ = compute_file_sha256_bounded(workspace_root / cfg_entry.relative_path, max_bytes=MAX_AUTHORITY_DOC_BYTES)
    if cfg_entry.expected_sha256 != approval.config_sha256 or cfg_sha != approval.config_sha256:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "development.yaml SHA-256 mismatches pinned approval.")

    meta_role_map = {
        "schema_feature_json": "feature_schema.json",
        "schema_feature_dict": "feature_dictionary.csv",
        "schema_target_json": "target_schema.json",
    }
    for srole, fname in meta_role_map.items():
        me = next(s for s in source_inv.sources if s.role == srole)
        disk_sha, _, _ = compute_file_sha256_bounded(workspace_root / me.relative_path, max_bytes=MAX_AUTHORITY_DOC_BYTES)
        if me.expected_sha256 != approval.metadata_sha256s[fname] or disk_sha != approval.metadata_sha256s[fname]:
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Metadata {fname} SHA-256 mismatches approval.")

    if approval.run_a_execution_id is not None and source_inv.expected_canonical_fingerprint != approval.expected_canonical_fingerprint:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Run B expected_canonical_fingerprint mismatches inventory.")

    return D1AuthorityBundle(
        approval=approval,
        approval_sha256=app_sha,
        policy=policy,
        source_inventory=source_inv,
        build_manifest=build_man,
        registry=registry,
        registry_sha256=reg_sha,
        trusted_ledger_path=resolved_ledger_path,
        workspace_root=workspace_root,
    )


def load_and_verify_d1_authority_bundle(
    *,
    approval_id: str,
    now_utc: dt.datetime | None = None,
) -> D1AuthorityBundle:
    """Supported authority resolver: trust root & mandatory registry digest come strictly from operator provisioning (M1-P4-032)."""
    anchor, _, auth_dir, workspace_root = load_and_verify_operator_trust_anchor(OPERATOR_TRUST_ANCHOR_PATH)
    return _verify_d1_authority_from_resolved_roots(
        approval_id=approval_id,
        auth_dir=auth_dir,
        workspace_root=workspace_root,
        expected_registry_sha256=anchor.pinned_registry_sha256,
        expected_registry_id=anchor.expected_registry_id,
        expected_ledger_store_id=anchor.expected_ledger_store_id,
        expected_ledger_domain=anchor.expected_ledger_domain,
        is_synthetic_test_harness=False,
        now_utc=now_utc,
    )


def _load_and_verify_d1_authority_bundle_for_synthetic_test(
    *,
    approval_id: str,
    trusted_authority_dir: Path,
    synthetic_workspace_root: Path,
    expected_registry_sha256: str,
    expected_ledger_store_id: str | None = None,
    now_utc: dt.datetime | None = None,
) -> D1AuthorityBundle:
    """Test-only synthetic authority resolver isolated from primary workspace & actual scopes."""
    if synthetic_workspace_root.resolve(strict=False) == _WORKSPACE_REPO_ROOT.resolve(strict=False):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED, "Synthetic test authority resolver cannot target primary workspace."
        )
    auth_dir = _resolve_verified_dir_no_symlink(trusted_authority_dir, label="synthetic_trusted_authority_dir")
    ws_root = _resolve_verified_dir_no_symlink(synthetic_workspace_root, label="synthetic_workspace_root")
    return _verify_d1_authority_from_resolved_roots(
        approval_id=approval_id,
        auth_dir=auth_dir,
        workspace_root=ws_root,
        expected_registry_sha256=expected_registry_sha256,
        expected_ledger_store_id=expected_ledger_store_id,
        expected_ledger_domain="SYNTHETIC_D1_LEDGER",
        is_synthetic_test_harness=True,
        now_utc=now_utc,
    )


def validate_host_actual_mount_spec(
    host_path: Path,
    *,
    destination: str,
    policy: D1RuntimePolicy,
    approved_root: Path,
    expected_sha256: str,
    expected_size_bytes: int,
    read_only: bool = True,
) -> ValidatedMountSpec:
    """Metadata-only host mount validation (ZERO host file open/read/hash on dataset files per D1-CHG-02)."""
    if not read_only:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Writable host bind mounts prohibited.")
    if not isinstance(host_path, Path) or not host_path.is_absolute():
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount source must be an absolute Path.")
    if destination not in policy.mount_policy.allowed_destinations:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount destination not in policy allowlist.")

    expected_basename = policy.mount_policy.allowed_mount_basenames[destination]
    if host_path.name.lower() != expected_basename.lower():
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount source basename mismatches policy allowlist.")

    raw_s = str(host_path)
    if raw_s.startswith(("\\\\?\\", "\\\\.\\", "\\\\", "//")):
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Device or UNC mount path prohibited.")
    tail = raw_s[2:] if len(raw_s) >= 2 and raw_s[1] == ":" else raw_s
    if ":" in tail or ".." in host_path.parts:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "ADS or parent traversal prohibited.")

    lowered = raw_s.lower().replace("\\", "/")
    if len(host_path.parts) <= 1 or lowered in {"c:/", "e:/", "/"}:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Root or drive mount prohibited.")

    # Never permit prohibited sibling or dataset files in D.1 synthetic scopes
    for bad_sub in policy.mount_policy.prohibited_host_substrings:
        if bad_sub.lower() in lowered:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Prohibited path token rejected.")
    if policy.stage in SYNTHETIC_D1_SCOPES and ("/data/datasets" in lowered or lowered.endswith("/train.csv")):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual train.csv cannot be mounted during Stage 4.2.D.1 synthetic verification.",
        )

    for anc in (host_path, *host_path.parents):
        if len(anc.parts) <= 1:
            break
        if anc.exists() or anc.is_symlink():
            _check_reparse_or_symlink(anc)

    try:
        resolved = host_path.resolve(strict=True)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Host mount source does not exist.") from None

    for anc in (resolved, *resolved.parents):
        if len(anc.parts) <= 1:
            break
        _check_reparse_or_symlink(anc)

    if os.path.normcase(str(resolved)) != os.path.normcase(os.path.normpath(raw_s)):
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount alias detected post-resolution.")

    for anc in (approved_root, *approved_root.parents):
        if len(anc.parts) <= 1:
            break
        _check_reparse_or_symlink(anc)
    resolved_root = approved_root.resolve(strict=True)
    try:
        resolved.relative_to(resolved_root)
    except ValueError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Mount source escapes approved root.") from None

    # Metadata-only os.lstat (NO os.open or read of host bytes!)
    try:
        st = os.lstat(resolved)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_FOUND, "Unable to inspect mount source lstat.") from None

    attrs = getattr(st, "st_file_attributes", 0)
    if (
        stat.S_ISLNK(st.st_mode)
        or (attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
        or not stat.S_ISREG(st.st_mode)
    ):
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Non-regular, symlink, or reparse source rejected.")
    if policy.mount_policy.reject_hardlinks and getattr(st, "st_nlink", 1) > 1:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Hard-linked source rejected.")
    if int(st.st_size) != expected_size_bytes:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Host file size mismatches expected source size.")

    return ValidatedMountSpec(
        original_path=host_path,
        resolved_path=resolved,
        approved_root=resolved_root,
        destination=destination,
        expected_sha256=expected_sha256,
        file_size=int(st.st_size),
        st_dev=int(getattr(st, "st_dev", 0)),
        st_ino=int(getattr(st, "st_ino", 0)),
        st_nlink=int(getattr(st, "st_nlink", 1)),
    )


def revalidate_mount_metadata_only(spec: ValidatedMountSpec) -> None:
    """Re-verify inode/size/hardlink metadata immediately before container start without reading bytes."""
    try:
        st = os.lstat(spec.resolved_path)
    except OSError:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "Mount source vanished pre-start.") from None
    if (
        not stat.S_ISREG(st.st_mode)
        or int(st.st_size) != spec.file_size
        or (spec.st_ino and int(getattr(st, "st_ino", 0)) != spec.st_ino)
        or int(getattr(st, "st_nlink", 1)) > 1
    ):
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "Host mount metadata mutated before container start.")


@dataclass(frozen=True)
class InternalVerificationOnlySummary:
    """Internal non-exportable structural & canonical verification result (never a DatasetContext, D1-C07)."""

    raw_sha256: str
    size_bytes: int
    canonical_dataset_fingerprint: str
    row_count: int
    patient_count: int
    positive_count: int
    negative_count: int
    feature_count: int
    missingness_counts: dict[str, int]
    csv_parse_seconds: float
    validation_seconds: float
    fingerprint_seconds: float


@dataclass(frozen=True)
class VerifiedConfigAndSchemas:
    """Same-snapshot verified and parsed configuration & schema bundle (M1-P4-031)."""

    config: DevelopmentConfig
    config_sha256: str
    metadata_sha256s: dict[str, str]


def load_and_verify_config_and_schemas_snapshots(
    *,
    config_path: Path,
    expected_config_sha256: str,
    schema_dir: Path,
    expected_metadata_sha256s: dict[str, str],
    project_root: Path,
) -> VerifiedConfigAndSchemas:
    """Read config & metadata once, verify SHA-256 BEFORE YAML/JSON/CSV parsing, and parse exact verified bytes."""
    if not _SHA256_RE.fullmatch(expected_config_sha256):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected_config_sha256.")
    req_meta = {"feature_schema.json", "feature_dictionary.csv", "target_schema.json"}
    if not isinstance(expected_metadata_sha256s, dict) or set(expected_metadata_sha256s.keys()) != req_meta:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "expected_metadata_sha256s must match 3 schema files.")
    for mk, mv in expected_metadata_sha256s.items():
        if not isinstance(mv, str) or not _SHA256_RE.fullmatch(mv):
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Invalid expected metadata SHA-256 for {mk}.")

    for p in (config_path, schema_dir):
        _check_reparse_or_symlink(p)

    # 1. Config YAML: single snapshot -> digest check BEFORE YAML parse -> parse same bytes
    cfg_sha, cfg_bytes, _ = read_verified_file_snapshot_bounded(
        config_path, max_bytes=MAX_CONFIG_FILE_BYTES, reject_hardlinks=True
    )
    if cfg_sha != expected_config_sha256:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Configuration YAML SHA-256 mismatches expected digest before parsing (M1-P4-031).",
        )
    try:
        cfg_text = cfg_bytes.decode("utf-8", errors="strict")
        _inspect_yaml_events_and_structure(cfg_text)
        parsed_yaml = yaml.load(cfg_text, Loader=_StrictSafeLoader)
        if not isinstance(parsed_yaml, dict):
            raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Configuration YAML must decode to a mapping.")
        _scan_for_forged_authorization_keys(parsed_yaml)
        _normalize_lists_to_tuples_for_schema(parsed_yaml)
        config = DevelopmentConfig.model_validate(parsed_yaml)
        resolve_development_dataset_path(config.dataset_identity.development_relative_path, project_root=project_root, must_exist=False)
        resolve_artifact_root_path(config.artifacts.local_root, project_root=project_root)
    except DataPipelineError:
        raise
    except (ConfigurationError, UnicodeDecodeError, yaml.YAMLError, ValidationError, RecursionError):
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Verified configuration YAML failed strict validation.") from None

    # 2. Schemas: single snapshot -> digest checks BEFORE JSON/CSV parse -> validate exact bytes
    meta_paths = {fname: _confine_relative_file(schema_dir, fname, label=f"schema:{fname}") for fname in req_meta}
    meta_snaps: dict[str, tuple[str, bytes]] = {}
    for fname, mp in meta_paths.items():
        m_sha, m_bytes, _ = read_verified_file_snapshot_bounded(mp, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True)
        if m_sha != expected_metadata_sha256s[fname]:
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                f"Schema file {fname} SHA-256 mismatches expected digest before parsing (M1-P4-031).",
            )
        meta_snaps[fname] = (m_sha, m_bytes)

    feature_schema = _parse_strict_json_snapshot(meta_snaps["feature_schema.json"][1], doc_label="feature_schema.json")
    target_schema = _parse_strict_json_snapshot(meta_snaps["target_schema.json"][1], doc_label="target_schema.json")

    if feature_schema.get("version") != config.feature_target_policy.feature_schema_version:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "feature_schema.json version mismatches config.")
    if feature_schema.get("feature_count") != 37:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "feature_schema.json feature_count must equal 37.")
    pred_cols = feature_schema.get("predictor_columns")
    if pred_cols != list(ORDERED_V2_PREDICTORS) or "mean_hba1c_pct" in (pred_cols or []):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "feature_schema.json predictor_columns invalid.")
    if feature_schema.get("categorical_columns") != list(VERIFIED_V2_CATEGORICAL_PREDICTORS):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "feature_schema.json categorical_columns invalid.")
    if feature_schema.get("numeric_columns") != list(VERIFIED_V2_NUMERIC_PREDICTORS):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "feature_schema.json numeric_columns invalid.")
    if feature_schema.get("metadata_columns") != list(METADATA_EXCLUSIONS):
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "feature_schema.json metadata_columns invalid.")
    excluded = set(feature_schema.get("excluded_from_model", []))
    if not (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)) <= excluded or (set(pred_cols) & excluded):
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "feature_schema.json leakage exclusions invalid.")

    try:
        fd_text = meta_snaps["feature_dictionary.csv"][1].decode("utf-8", errors="strict")
        reader = csv.reader(io.StringIO(fd_text, newline=""), strict=True)
        fd_header = next(reader, None)
        if fd_header != ["column", "role", "dtype", "train_missing_count"]:
            raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "feature_dictionary.csv header mismatch.")
        dict_map: dict[str, tuple[str, str, int]] = {}
        for row in reader:
            if len(row) != 4:
                raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Malformed row in feature_dictionary.csv.")
            col, role, dtype, miss_s = row
            if col in dict_map:
                raise DataPipelineError(DataErrorCode.DATA_DUPLICATE_COLUMNS, "Duplicate column in feature_dictionary.csv.")
            if not _ASCII_INT_RE.fullmatch(miss_s) or len(miss_s) > 16:
                raise DataPipelineError(DataErrorCode.DATA_TYPE_INVALID, "Invalid integer in feature_dictionary.csv.")
            dict_map[col] = (role, dtype, int(miss_s))
    except DataPipelineError:
        raise
    except (UnicodeDecodeError, csv.Error):
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Failed parsing verified feature_dictionary.csv bytes.") from None

    if set(dict_map.keys()) != set(ORDERED_V2_PREDICTORS):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "feature_dictionary.csv columns mismatch 37 V2 predictors.")
    for col, (role, dtype, miss_cnt) in dict_map.items():
        if role != "predictor":
            raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "feature_dictionary.csv non-predictor role.")
        expected_dtype = "str" if col == "sex" else ("int64" if col in (set(VERIFIED_V2_BINARY_INDICATORS) | {"visit_count"}) else "float64")
        if dtype != expected_dtype:
            raise DataPipelineError(DataErrorCode.DATA_TYPE_INVALID, "feature_dictionary.csv dtype mismatch.")
        expected_miss = 14000 if col == "egfr_change_12m" else (7000 if col in (NULLABLE_HISTORICAL_FLOAT_PREDICTORS - {"egfr_change_12m"}) else 0)
        if miss_cnt != expected_miss:
            raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "feature_dictionary.csv missing count mismatch.")

    if (
        target_schema.get("primary_target") != PRIMARY_TARGET_COLUMN
        or target_schema.get("task") != "binary_classification"
        or target_schema.get("prediction_horizon_months") != 12
        or target_schema.get("positive_class") != 1
        or target_schema.get("negative_class") != 0
        or target_schema.get("clinical_validation") is not False
        or set(target_schema.get("optional_targets", [])) != set(TARGET_EXCLUSIONS)
    ):
        raise DataPipelineError(DataErrorCode.DATA_TARGET_INVALID, "target_schema.json definition mismatch.")

    return VerifiedConfigAndSchemas(
        config=config,
        config_sha256=cfg_sha,
        metadata_sha256s={k: v[0] for k, v in meta_snaps.items()},
    )


def _read_proc_status_map(path_cls: Any = Path) -> dict[str, str]:
    out: dict[str, str] = {}
    p = path_cls("/proc/self/status")
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
    return out


def _parse_mountinfo(path_cls: Any = Path) -> dict[str, dict[str, Any]]:
    mounts: dict[str, dict[str, Any]] = {}
    p = path_cls("/proc/self/mountinfo")
    if not p.is_file():
        return mounts
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if " - " not in line:
            continue
        left, right = line.split(" - ", 1)
        lparts, rparts = left.split(" "), right.split(" ")
        if len(lparts) < 6 or len(rparts) < 3:
            continue
        mount_opts = set(lparts[5].split(","))
        super_opts = set(rparts[2].split(","))
        mounts[lparts[4]] = {
            "fs_type": rparts[0],
            "mount_opts": mount_opts,
            "super_opts": super_opts,
            "all_opts": mount_opts | super_opts,
        }
    return mounts


def verify_local_network_isolation(*, path_cls: Any = Path) -> tuple[bool, list[str], bool]:
    net_dir = path_cls("/sys/class/net")
    ifaces = sorted(p.name for p in net_dir.iterdir()) if net_dir.is_dir() else []
    non_lo_absent = bool(ifaces) and all(name == "lo" for name in ifaces)
    routes_clean = True
    route_file = path_cls("/proc/net/route")
    if route_file.is_file():
        for line in route_file.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
            cols = line.split()
            if cols and cols[0] != "lo":
                routes_clean = False
                break
    sockets_clean = True
    for sock_f in (path_cls("/proc/net/tcp"), path_cls("/proc/net/tcp6")):
        if sock_f.is_file():
            rows = [ln.strip() for ln in sock_f.read_text(encoding="utf-8", errors="ignore").splitlines()[1:] if ln.strip()]
            if rows:
                sockets_clean = False
                break
    return (non_lo_absent and routes_clean and sockets_clean), ifaces, non_lo_absent


def _read_cgroup_limits(path_cls: Any = Path) -> tuple[str, int, int, str]:
    cg_root = path_cls("/sys/fs/cgroup")
    if (cg_root / "cgroup.controllers").is_file():
        pids_raw = (cg_root / "pids.max").read_text(encoding="utf-8").strip() if (cg_root / "pids.max").is_file() else "0"
        mem_raw = (cg_root / "memory.max").read_text(encoding="utf-8").strip() if (cg_root / "memory.max").is_file() else "0"
        cpu_raw = (cg_root / "cpu.max").read_text(encoding="utf-8").strip() if (cg_root / "cpu.max").is_file() else "unknown"
        return "v2", (int(pids_raw) if pids_raw.isdigit() else 0), (int(mem_raw) if mem_raw.isdigit() else 0), cpu_raw
    return "unknown", 0, 0, "unknown"


def probe_non_mutating_input_write_denial(
    *,
    input_path: Any,
    input_mount_ro: bool,
    os_mod: Any = os,
) -> dict[str, Any]:
    """Non-mutating protected-input write-open denial probe (M1-P4-033).

    NEVER sets O_CREAT, O_TRUNC, or O_APPEND, NEVER calls write()/truncate(), and closes
    any unexpectedly opened descriptor immediately before returning failure.
    """
    if not input_mount_ro:
        return {
            "effective_ro_mount_flag_observed": False,
            "write_open_denied": False,
            "write_open_unexpectedly_succeeded": False,
            "unexpected_os_error": False,
            "descriptor_closure_failure": False,
            "probe_not_executed_prerequisites_failed": True,
            "status": "NOT_PROBED_PREREQUISITES_FAILED",
            "observed_errno": None,
            "observed_error_type": None,
            "open_flags_used": None,
            "mutating_flags_absent": True,
            "descriptor_closed": None,
        }

    wronly_flag = int(getattr(os_mod, "O_WRONLY", os.O_WRONLY))
    nofollow_flag = int(getattr(os_mod, "O_NOFOLLOW", 0))
    probe_flags = wronly_flag | nofollow_flag
    for bad_flag_name in ("O_CREAT", "O_TRUNC", "O_APPEND"):
        bad_val = int(getattr(os_mod, bad_flag_name, 0))
        if bad_val and (probe_flags & bad_val):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                f"Prohibited mutating open flag {bad_flag_name} detected in write-denial probe.",
            )

    fd: int | None = None
    descriptor_closed: bool | None = None
    descriptor_closure_failure = False
    try:
        fd = os_mod.open(str(input_path), probe_flags)
        return_state = {
            "effective_ro_mount_flag_observed": True,
            "write_open_denied": False,
            "write_open_unexpectedly_succeeded": True,
            "unexpected_os_error": False,
            "descriptor_closure_failure": False,
            "probe_not_executed_prerequisites_failed": False,
            "status": "UNEXPECTED_WRITE_OPEN_SUCCESS",
            "observed_errno": None,
            "observed_error_type": None,
            "open_flags_used": probe_flags,
            "mutating_flags_absent": True,
            "descriptor_closed": None,
        }
    except OSError as exc:
        err_no = getattr(exc, "errno", None)
        err_name = type(exc).__name__
        if err_no == errno.EROFS:
            denied, unexpected, status = True, False, "DENIED_EROFS_READONLY_FS"
        elif err_no == errno.EACCES:
            denied, unexpected, status = True, False, "DENIED_EACCES_PERMISSION"
        elif err_no == errno.EPERM:
            denied, unexpected, status = True, False, "DENIED_EPERM_OPERATION"
        elif err_no is None and isinstance(exc, PermissionError):
            denied, unexpected, status = True, False, "DENIED_PERMISSION_ERROR"
        else:
            # ENOENT, EINVAL, EISDIR, ENOTDIR, EOPNOTSUPP, ENXIO, unknown OSError -> NOT proof of RO protection!
            denied, unexpected, status = False, True, f"UNEXPECTED_OSERROR_{err_no if err_no is not None else err_name}"
        return {
            "effective_ro_mount_flag_observed": True,
            "write_open_denied": denied,
            "write_open_unexpectedly_succeeded": False,
            "unexpected_os_error": unexpected,
            "descriptor_closure_failure": False,
            "probe_not_executed_prerequisites_failed": False,
            "status": status,
            "observed_errno": err_no,
            "observed_error_type": err_name,
            "open_flags_used": probe_flags,
            "mutating_flags_absent": True,
            "descriptor_closed": None,
        }
    finally:
        if fd is not None:
            try:
                os_mod.close(fd)
                descriptor_closed = True
            except OSError:
                descriptor_closed = False
                descriptor_closure_failure = True

    return_state["descriptor_closed"] = descriptor_closed
    return_state["descriptor_closure_failure"] = descriptor_closure_failure
    if descriptor_closure_failure:
        return_state["status"] = "DESCRIPTOR_CLOSE_FAILURE"
    return return_state


def verify_effective_runtime_controls_with_probe_evidence(
    *,
    input_mount_path: Path | None = None,
    path_cls: Any = Path,
    os_mod: Any = os,
    tempfile_mod: Any = tempfile,
    subprocess_mod: Any = subprocess,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run canonical container runtime verifier returning both EffectiveRuntimeReport dict and detailed probe evidence."""
    uid = os_mod.getuid() if hasattr(os_mod, "getuid") else -1
    gid = os_mod.getgid() if hasattr(os_mod, "getgid") else -1
    proc_map = _read_proc_status_map(path_cls=path_cls)
    cap_eff = proc_map.get("CapEff", "unknown")
    no_new_privs = proc_map.get("NoNewPrivs", "unknown")
    seccomp = proc_map.get("Seccomp", "unknown")

    mounts = _parse_mountinfo(path_cls=path_cls)
    root_mount_ro = "ro" in mounts.get("/", {}).get("mount_opts", set())
    input_path = path_cls(str(input_mount_path)) if input_mount_path is not None else path_cls("/workspace/input/synthetic_train.csv")
    input_mount_ro = "ro" in mounts.get(str(input_path), {}).get("mount_opts", set())

    tmp_info = mounts.get("/tmp", {})
    tmpfs_mounted = tmp_info.get("fs_type") == "tmpfs"
    tmp_opts = tmp_info.get("all_opts", set())
    tmpfs_noexec_mount = "noexec" in tmp_opts
    tmpfs_nosuid_mount = "nosuid" in tmp_opts
    tmpfs_nodev_mount = "nodev" in tmp_opts

    root_write_denied = False
    if root_mount_ro:
        try:
            path_cls("/app/.write_probe").write_text("x", encoding="utf-8")
        except OSError:
            root_write_denied = True

    input_probe_evidence = probe_non_mutating_input_write_denial(
        input_path=input_path,
        input_mount_ro=input_mount_ro,
        os_mod=os_mod,
    )
    input_write_denied = bool(
        input_probe_evidence["write_open_denied"]
        and not input_probe_evidence["write_open_unexpectedly_succeeded"]
        and not input_probe_evidence["unexpected_os_error"]
        and not input_probe_evidence["descriptor_closure_failure"]
    )

    tmp_writable = False
    tmp_exec_denied = False
    if tmpfs_mounted:
        try:
            with tempfile_mod.NamedTemporaryFile(dir="/tmp", mode="w", suffix=".sh", delete=True, encoding="utf-8") as tf:
                tf.write("#!/bin/sh\nexit 0\n")
                tf.flush()
                tmp_writable = True
                os_mod.chmod(tf.name, 0o700)
                try:
                    subprocess_mod.run([tf.name], check=False, timeout=2)
                except OSError:
                    tmp_exec_denied = True
        except OSError:
            tmp_writable = False

    tmpfs_noexec_verified = tmpfs_noexec_mount and tmp_exec_denied
    net_iso_local, net_ifaces, non_lo_absent = verify_local_network_isolation(path_cls=path_cls)
    docker_socket_absent = not path_cls("/var/run/docker.sock").exists()
    cg_ver, pids_obs, mem_obs, cpu_obs = _read_cgroup_limits(path_cls=path_cls)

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
    report = {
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
    return report, input_probe_evidence


def verify_effective_runtime_controls(
    *,
    input_mount_path: Path | None = None,
    path_cls: Any = Path,
    os_mod: Any = os,
    tempfile_mod: Any = tempfile,
    subprocess_mod: Any = subprocess,
) -> dict[str, Any]:
    """Canonical kernel/filesystem/cgroup runtime verifier invoked inside container before opening dataset files."""
    report, _ = verify_effective_runtime_controls_with_probe_evidence(
        input_mount_path=input_mount_path,
        path_cls=path_cls,
        os_mod=os_mod,
        tempfile_mod=tempfile_mod,
        subprocess_mod=subprocess_mod,
    )
    return report


def verify_forbidden_canaries(*, path_cls: Any = Path) -> dict[str, Any]:
    candidates = [
        path_cls("/workspace/input/validation.csv"),
        path_cls("/workspace/data/datasets/validation.csv"),
        path_cls("/workspace/data/datasets/train_optional_targets.csv"),
        path_cls("/workspace/data/datasets/validation_optional_targets.csv"),
        path_cls("/workspace/data/datasets/train.csv"),
        path_cls("/workspace/input/../validation.csv"),
        path_cls("/var/run/docker.sock"),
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
            except OSError:
                pass
        except OSError:
            pass
    return {"passed": blocked_all, "checked_paths_count": len(candidates)}


def verify_parsed_bytes_internal_only(
    raw_bytes: bytes,
    *,
    expected_sha256: str,
    expected_size_bytes: int,
    config: DevelopmentConfig,
    schema_project_root: Path,
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
    enforce_v2_landmark_missingness: bool = True,
    skip_disk_schema_reload: bool = False,
) -> InternalVerificationOnlySummary:
    """Verify bytes -> checksum -> schemas -> parse -> V2 invariants -> canonical fingerprint (NO DatasetContext)."""
    import time

    if not _SHA256_RE.fullmatch(expected_sha256):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Invalid expected_sha256.")
    if len(raw_bytes) != expected_size_bytes or len(raw_bytes) > MAX_SOURCE_FILE_BYTES:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Snapshot size mismatches expected size.")
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != expected_sha256:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Raw SHA-256 mismatches expected checksum before parse.")

    if not skip_disk_schema_reload:
        validate_source_schemas_against_config(config, project_root=schema_project_root)

    t_parse0 = time.monotonic()
    parsed = parse_verified_csv_bytes(
        raw_bytes,
        raw_sha256=actual_sha,
        access_mode=AccessMode.SYNTHETIC_FIXTURE,
        source_label="restricted_container://verified_snapshot",
    )
    csv_parse_seconds = round(time.monotonic() - t_parse0, 4)

    t_val0 = time.monotonic()
    if parsed.duplicate_row_count > 0:
        raise DataPipelineError(DataErrorCode.DATA_CSV_INVALID, "Duplicate rows detected.")
    X, y, groups, metadata = parsed.X, parsed.y, parsed.groups, parsed.metadata
    n = len(X)
    if n == 0 or tuple(X.columns) != ORDERED_V2_PREDICTORS or "mean_hba1c" not in X.columns or "mean_hba1c_pct" in X.columns:
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Feature schema or mean_hba1c check failed.")
    if set(X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)):
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Leakage columns found in X.")

    splits = metadata["split"].tolist()
    if any(sp != EXPECTED_DEV_SPLIT_TOKEN for sp in splits):
        raise DataPipelineError(DataErrorCode.DATA_PARTITION_INVALID, "Unexpected split token.")

    landmarks = metadata["landmark_id"].tolist()
    if len(set(landmarks)) != n:
        raise DataPipelineError(DataErrorCode.DATA_CSV_INVALID, "Duplicate landmark_id detected.")
    patients = metadata["patient_id"].tolist()
    months = [validate_strict_int64_scalar(pm, col_name="prediction_month") for pm in metadata["prediction_month"].tolist()]

    patient_months: dict[str, set[int]] = {}
    for pid, pm in zip(patients, months):
        if pm not in EXPECTED_PREDICTION_MONTHS:
            raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Invalid prediction_month.")
        s = patient_months.setdefault(pid, set())
        if pm in s:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Duplicate (patient_id, prediction_month).")
        s.add(pm)

    if any(ms != EXPECTED_PREDICTION_MONTHS for ms in patient_months.values()):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Patients lack complete {0, 6, 12} triplets.")

    y_vals = [validate_strict_int64_scalar(v, col_name=PRIMARY_TARGET_COLUMN, min_value=0, max_value=1, is_target=True) for v in y.tolist()]
    pos_count = sum(1 for v in y_vals if v == 1)
    neg_count = n - pos_count
    patient_count = len(patient_months)

    if (
        n != expected_aggregates["row_count"]
        or patient_count != expected_aggregates["patient_count"]
        or pos_count != expected_aggregates["positive_count"]
        or neg_count != expected_aggregates["negative_count"]
        or len(ORDERED_V2_PREDICTORS) != expected_aggregates["feature_count"]
    ):
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Observed structural/target counts mismatch expected aggregates.")

    sex_vals = X["sex"].tolist()
    if any(not isinstance(v, str) or v not in EXPECTED_SEX_CATEGORIES for v in sex_vals):
        raise DataPipelineError(DataErrorCode.DATA_TYPE_INVALID, "Invalid 'sex' category.")
    for bcol in VERIFIED_V2_BINARY_INDICATORS:
        for v in X[bcol].tolist():
            validate_strict_int64_scalar(v, col_name=bcol, min_value=0, max_value=1)
    for v in X["visit_count"].tolist():
        validate_strict_int64_scalar(v, col_name="visit_count", min_value=0, max_value=(2**63 - 1))

    month_arr = np.asarray(months, dtype=np.int64)
    missingness_counts: dict[str, int] = {}
    for col in VERIFIED_V2_NUMERIC_PREDICTORS:
        allow_null = col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS
        arr = np.asarray([validate_strict_float64_scalar(nv, col_name=col, allow_missing=allow_null) for nv in X[col].tolist()], dtype=np.float64)
        is_nan = np.isnan(arr)
        miss = int(np.sum(is_nan))
        if col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS:
            missingness_counts[col] = miss
            if enforce_v2_landmark_missingness:
                for m in (0, 6, 12):
                    mask = month_arr == m
                    m_tot = int(np.sum(mask))
                    m_miss = int(np.sum(is_nan[mask]))
                    if m == 0 and m_miss != m_tot:
                        raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Month 0 missingness violation.")
                    if m == 6 and ((col == "egfr_change_12m" and m_miss != m_tot) or (col != "egfr_change_12m" and m_miss != 0)):
                        raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Month 6 missingness violation.")
                    if m == 12 and m_miss != 0:
                        raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Month 12 missingness violation.")
        elif miss > 0:
            raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, f"Unexpected missing value in {col}.")

    if missingness_counts != expected_missingness:
        raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Observed missingness counts mismatch expected missingness.")

    validation_seconds = round(time.monotonic() - t_val0, 4)

    t_fp0 = time.monotonic()
    order_idx = sorted(range(n), key=lambda i: landmarks[i])
    x_canon = X.iloc[order_idx].reset_index(drop=True)
    y_canon = y.iloc[order_idx].reset_index(drop=True)
    g_canon = groups.iloc[order_idx].reset_index(drop=True)
    m_canon = metadata.iloc[order_idx].reset_index(drop=True)
    canon_fp = compute_canonical_digest_from_frames(
        X=x_canon,
        y=y_canon,
        groups=g_canon,
        metadata=m_canon,
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=EXPECTED_FEATURE_BUNDLE,
        ordered_predictors=ORDERED_V2_PREDICTORS,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
    )
    fingerprint_seconds = round(time.monotonic() - t_fp0, 4)

    return InternalVerificationOnlySummary(
        raw_sha256=actual_sha,
        size_bytes=len(raw_bytes),
        canonical_dataset_fingerprint=canon_fp,
        row_count=n,
        patient_count=patient_count,
        positive_count=pos_count,
        negative_count=neg_count,
        feature_count=len(ORDERED_V2_PREDICTORS),
        missingness_counts=missingness_counts,
        csv_parse_seconds=csv_parse_seconds,
        validation_seconds=validation_seconds,
        fingerprint_seconds=fingerprint_seconds,
    )


def execute_fixed_actual_container_verification(
    *,
    execution_scope: str,
    expected_raw_sha256: str,
    expected_size_bytes: int,
    expected_config_sha256: str,
    expected_metadata_sha256s: dict[str, str],
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
    effective_runtime: Any = None,
) -> tuple[InternalVerificationOnlySummary, dict[str, Any], dict[str, str], str]:
    """Inside restricted container ONLY: enforce runtime checks & verified config/schema snapshots BEFORE opening input."""
    if effective_runtime is not None:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Caller-supplied effective_runtime cannot bypass live runtime isolation verification (M1-P4-030).",
        )
    if execution_scope in ACTUAL_D1_SCOPES:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual V2 execution scope is blocked during Stage 4.2.D.1 ADD-01.",
        )
    if execution_scope not in SYNTHETIC_D1_SCOPES:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Unsupported execution_scope for D.1 container verifier.",
        )

    eff = verify_effective_runtime_controls(input_mount_path=CONTAINER_FIXED_ACTUAL_INPUT)
    forb = verify_forbidden_canaries()
    if (
        not eff.get("passed")
        or not eff.get("tmpfs_nosuid_verified")
        or not eff.get("tmpfs_nodev_verified")
        or not eff.get("tmpfs_noexec_verified")
        or not eff.get("root_mount_readonly")
        or not eff.get("input_mount_readonly")
        or not eff.get("network_isolated_local")
        or not eff.get("docker_socket_absent")
        or not forb.get("passed")
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Mandatory effective container isolation checks failed BEFORE opening dataset (M1-P4-030).",
        )

    for p in (CONTAINER_FIXED_ACTUAL_INPUT, CONTAINER_FIXED_CONFIG_PATH, CONTAINER_FIXED_SCHEMA_ROOT):
        if p.is_symlink() or not p.exists():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Fixed D.1 container workspace path missing or symlinked.")

    # M1-P4-031: Verify & parse exact snapshot bytes of config + schemas BEFORE opening dataset
    verified_cfg = load_and_verify_config_and_schemas_snapshots(
        config_path=CONTAINER_FIXED_CONFIG_PATH,
        expected_config_sha256=expected_config_sha256,
        schema_dir=CONTAINER_FIXED_SCHEMA_ROOT,
        expected_metadata_sha256s=expected_metadata_sha256s,
        project_root=Path("/workspace"),
    )

    _, raw_bytes, _ = read_verified_file_snapshot_bounded(
        CONTAINER_FIXED_ACTUAL_INPUT, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    summary = verify_parsed_bytes_internal_only(
        raw_bytes,
        expected_sha256=expected_raw_sha256,
        expected_size_bytes=expected_size_bytes,
        config=verified_cfg.config,
        schema_project_root=Path("/workspace"),
        expected_aggregates=expected_aggregates,
        expected_missingness=expected_missingness,
        enforce_v2_landmark_missingness=True,
        skip_disk_schema_reload=True,
    )
    return summary, eff, verified_cfg.metadata_sha256s, verified_cfg.config_sha256


def _decode_and_check_common_output(
    stdout_text: str | bytes,
    stderr_text: str | bytes = "",
    *,
    max_bytes: int = MAX_COLLECTOR_OUTPUT_BYTES,
) -> dict[str, Any]:
    import json

    stderr_str = stderr_text.decode("utf-8", errors="replace") if isinstance(stderr_text, bytes) else stderr_text
    if stderr_str and stderr_str.strip():
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Unexpected non-empty stderr emitted by D.1 workload.")
    if isinstance(stdout_text, bytes):
        if len(stdout_text) > max_bytes:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "D.1 workload stdout exceeded byte bound.")
        try:
            stdout_str = stdout_text.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid UTF-8 in D.1 workload stdout.") from None
    else:
        stdout_str = stdout_text
        if len(stdout_str.encode("utf-8", errors="strict")) > max_bytes:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_TOO_LARGE, "D.1 workload stdout exceeded byte bound.")
    stripped = stdout_str.strip()
    if not stripped:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Empty D.1 workload stdout rejected.")
    try:
        dec = json.JSONDecoder(object_pairs_hook=_no_duplicate_keys_object_hook)
        obj, end_idx = dec.raw_decode(stripped)
    except DataPipelineError:
        raise
    except Exception:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Malformed JSON in D.1 workload stdout.") from None
    if end_idx != len(stripped) or not isinstance(obj, dict):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Trailing content or non-object JSON in D.1 stdout.")
    _measure_depth_and_validate(obj)
    return obj


def _assert_common_identity_bindings(
    validated: ActualRunAResultSchema | ActualRunBResultSchema,
    *,
    expected_verification_run_id: str,
    expected_scope: str,
    expected_raw_sha256: str,
    expected_size_bytes: int,
    expected_metadata_sha256s: dict[str, str],
    expected_config_sha256: str,
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
) -> None:
    if validated.verification_scope != expected_scope or validated.verification_run_id != expected_verification_run_id:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Result verification scope or run ID mismatch.")
    if validated.observed_raw_sha256 != expected_raw_sha256 or validated.observed_size_bytes != expected_size_bytes:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Observed raw SHA-256 or size mismatches expected.")
    if validated.metadata_sha256s != expected_metadata_sha256s or validated.config_sha256 != expected_config_sha256:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Observed metadata or config digests mismatch expected.")
    agg = validated.aggregates
    assert agg is not None
    if (
        agg.row_count != expected_aggregates["row_count"]
        or agg.patient_count != expected_aggregates["patient_count"]
        or agg.positive_count != expected_aggregates["positive_count"]
        or agg.negative_count != expected_aggregates["negative_count"]
        or agg.feature_count != expected_aggregates["feature_count"]
        or agg.missingness_counts != expected_missingness
    ):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Observed structural aggregates or missingness mismatch expected.")


def parse_and_validate_run_a_output(
    stdout_text: str | bytes,
    stderr_text: str | bytes = "",
    *,
    max_bytes: int = MAX_COLLECTOR_OUTPUT_BYTES,
    expected_scope: str,
    expected_verification_run_id: str,
    expected_raw_sha256: str,
    expected_size_bytes: int,
    expected_metadata_sha256s: dict[str, str],
    expected_config_sha256: str,
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
) -> dict[str, Any]:
    """Validate Run A first-run establishment result (CANDIDATE_OBSERVED, no fabricated expected digest)."""
    obj = _decode_and_check_common_output(stdout_text, stderr_text, max_bytes=max_bytes)
    try:
        validated = ActualRunAResultSchema.model_validate(obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Run A output failed strict schema validation.") from None
    if validated.status != "PASS":
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Run A workload reported FAIL ({validated.error_code}).")
    _assert_common_identity_bindings(
        validated,
        expected_verification_run_id=expected_verification_run_id,
        expected_scope=expected_scope,
        expected_raw_sha256=expected_raw_sha256,
        expected_size_bytes=expected_size_bytes,
        expected_metadata_sha256s=expected_metadata_sha256s,
        expected_config_sha256=expected_config_sha256,
        expected_aggregates=expected_aggregates,
        expected_missingness=expected_missingness,
    )
    return validated.model_dump()


def verify_d1_inspected_container_against_policy(
    inspect_obj: dict[str, Any],
    *,
    policy: D1RuntimePolicy,
    expected_image_id: str,
    expected_mounts: list[ValidatedMountSpec],
    expected_dynamic_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate created D.1 container inspect output against strict D1RuntimePolicy via RuntimeSecurityPolicy verifier."""
    if not isinstance(policy, D1RuntimePolicy):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Expected validated D1RuntimePolicy.")
    ws = WorkloadSecurityPolicy.model_validate(policy.workload_security.model_dump())
    adapted = RuntimeSecurityPolicy.model_construct(
        policy_id="m1-dev-restricted-runtime-policy",
        policy_version="4.2.3",
        stage="STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        approved_engine=policy.approved_engine,
        base_image=policy.base_image,
        workload_security=ws,
        mount_policy=policy.mount_policy,
        execution_budgets=policy.execution_budgets,
        actual_data_execution_enabled=False,
    )
    return verify_inspected_container_against_policy(
        inspect_obj,
        policy=adapted,
        expected_image_id=expected_image_id,
        expected_mounts=expected_mounts,
        expected_dynamic_env=expected_dynamic_env,
    )


def parse_and_validate_run_b_output(
    stdout_text: str | bytes,
    stderr_text: str | bytes = "",
    *,
    max_bytes: int = MAX_COLLECTOR_OUTPUT_BYTES,
    expected_scope: str,
    expected_verification_run_id: str,
    expected_run_a_execution_id: str,
    expected_raw_sha256: str,
    expected_size_bytes: int,
    expected_metadata_sha256s: dict[str, str],
    expected_config_sha256: str,
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
    expected_canonical_fingerprint: str,
) -> dict[str, Any]:
    """Validate Run B reproducibility result requiring exact equality with Run A canonical fingerprint."""
    if not _SHA256_RE.fullmatch(expected_canonical_fingerprint):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid expected_canonical_fingerprint for Run B.")
    obj = _decode_and_check_common_output(stdout_text, stderr_text, max_bytes=max_bytes)
    try:
        validated = ActualRunBResultSchema.model_validate(obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Run B output failed strict schema validation.") from None
    if validated.status != "PASS":
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, f"Run B workload reported FAIL ({validated.error_code}).")
    if validated.run_a_execution_id != expected_run_a_execution_id:
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Run B run_a_execution_id mismatches approval binding.")
    _assert_common_identity_bindings(
        validated,
        expected_verification_run_id=expected_verification_run_id,
        expected_scope=expected_scope,
        expected_raw_sha256=expected_raw_sha256,
        expected_size_bytes=expected_size_bytes,
        expected_metadata_sha256s=expected_metadata_sha256s,
        expected_config_sha256=expected_config_sha256,
        expected_aggregates=expected_aggregates,
        expected_missingness=expected_missingness,
    )
    if validated.observed_canonical_fingerprint != expected_canonical_fingerprint:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Run B canonical fingerprint mismatches Run A expected canonical fingerprint.",
        )
    return validated.model_dump()


def verify_d1_inspected_container_against_policy(
    inspect_obj: dict[str, Any],
    *,
    policy: D1RuntimePolicy,
    expected_image_id: str,
    expected_mounts: list[ValidatedMountSpec],
    expected_dynamic_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate created D.1 container inspect output against strict D1RuntimePolicy via RuntimeSecurityPolicy verifier."""
    if not isinstance(policy, D1RuntimePolicy):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, "Expected validated D1RuntimePolicy.")
    ws = WorkloadSecurityPolicy.model_validate(policy.workload_security.model_dump())
    adapted = RuntimeSecurityPolicy.model_construct(
        policy_id="m1-dev-restricted-runtime-policy",
        policy_version="4.2.3",
        stage="STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        approved_engine=policy.approved_engine,
        base_image=policy.base_image,
        workload_security=ws,
        mount_policy=policy.mount_policy,
        execution_budgets=policy.execution_budgets,
        actual_data_execution_enabled=False,
    )
    return verify_inspected_container_against_policy(
        inspect_obj,
        policy=adapted,
        expected_image_id=expected_image_id,
        expected_mounts=expected_mounts,
        expected_dynamic_env=expected_dynamic_env,
    )
