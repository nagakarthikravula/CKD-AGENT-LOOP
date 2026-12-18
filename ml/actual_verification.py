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

import datetime as dt
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ml.config import (
    EXPECTED_FEATURE_BUNDLE,
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_NUMERIC_PREDICTORS,
    DevelopmentConfig,
    load_development_config,
)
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


@dataclass(frozen=True)
class D1AuthorityBundle:
    approval: OperatorExecutionApprovalRecord
    approval_sha256: str
    policy: D1RuntimePolicy
    source_inventory: D1SourceInventory
    build_manifest: BuildContextManifestSchema


def load_and_verify_d1_authority_bundle(
    *,
    approval_record_path: Path,
    policy_path: Path,
    repo_root: Path,
    source_inventory_path: Path,
    build_context_manifest_path: Path,
    now_utc: dt.datetime | None = None,
) -> D1AuthorityBundle:
    """Single-snapshot read & verify all D.1 operator authority documents BEFORE parsing (M1-P4-024)."""
    for p in (approval_record_path, policy_path, source_inventory_path, build_context_manifest_path):
        if p.is_symlink():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Symlinked D.1 authority document rejected.")

    app_sha, app_bytes, _ = read_verified_file_snapshot_bounded(
        approval_record_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    app_obj = _parse_strict_json_snapshot(app_bytes, doc_label="D.1 approval record")
    try:
        approval = OperatorExecutionApprovalRecord.model_validate(app_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 approval record failed strict validation.") from None

    eff_now = now_utc or dt.datetime.now(dt.timezone.utc)
    nb = _parse_iso_utc(approval.validity_not_before_utc)
    na = _parse_iso_utc(approval.validity_not_after_utc)
    if eff_now < nb or eff_now > na:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Operator execution approval is outside its validity interval.")

    pol_sha, pol_bytes, _ = read_verified_file_snapshot_bounded(policy_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True)
    if approval.runtime_policy_sha256 != pol_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Runtime policy SHA-256 mismatches D.1 approval.")
    pol_obj = _parse_strict_json_snapshot(pol_bytes, doc_label="D.1 runtime policy")
    try:
        policy = D1RuntimePolicy.model_validate(pol_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 runtime policy failed schema validation.") from None

    if policy.stage != approval.execution_scope or policy.base_image.digest != approval.base_image_digest:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 policy stage or base image mismatches approval.")
    if approval.entrypoint != policy.workload_security.fixed_entrypoint or approval.command != policy.workload_security.fixed_cmd:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 entrypoint/cmd mismatches policy.")

    rt_sha, _, _ = compute_file_sha256_bounded(repo_root / "requirements-container-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES)
    dev_sha, _, _ = compute_file_sha256_bounded(repo_root / "requirements-container-dev-lock.txt", max_bytes=MAX_AUTHORITY_DOC_BYTES)
    if approval.runtime_lockfile_sha256 != rt_sha or approval.dev_lockfile_sha256 != dev_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Lockfile digests mismatch D.1 approval.")

    man_sha, man_bytes, _ = read_verified_file_snapshot_bounded(
        build_context_manifest_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if approval.build_context_manifest_sha256 != man_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest SHA-256 mismatches approval.")
    man_obj = _parse_strict_json_snapshot(man_bytes, doc_label="build-context manifest")
    try:
        build_man = BuildContextManifestSchema.model_validate(man_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Build-context manifest failed strict validation.") from None

    inv_sha, inv_bytes, _ = read_verified_file_snapshot_bounded(
        source_inventory_path, max_bytes=MAX_AUTHORITY_DOC_BYTES, reject_hardlinks=True
    )
    if approval.approved_source_inventory_sha256 != inv_sha:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory SHA-256 mismatches D.1 approval.")
    inv_obj = _parse_strict_json_snapshot(inv_bytes, doc_label="D.1 source inventory")
    try:
        source_inv = D1SourceInventory.model_validate(inv_obj)
    except ValidationError:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "D.1 source inventory failed strict validation.") from None

    if source_inv.execution_scope != approval.execution_scope:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Source inventory scope mismatches approval scope.")
    if sorted(s.destination for s in source_inv.sources) != sorted(approval.exact_mount_destinations):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Mount destinations mismatch approval.")

    # Verify config & metadata SHA-256s pinned in approval match source inventory & disk files
    ds_entry = next(s for s in source_inv.sources if s.role == "dataset_input")
    if (
        ds_entry.relative_path != approval.expected_dataset_relpath
        or ds_entry.expected_size_bytes != approval.expected_dataset_size_bytes
        or ds_entry.expected_sha256 != approval.expected_raw_sha256
    ):
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Dataset entry in inventory mismatches approval.")

    cfg_entry = next(s for s in source_inv.sources if s.role == "development_config")
    cfg_sha, _, _ = compute_file_sha256_bounded(repo_root / cfg_entry.relative_path, max_bytes=MAX_AUTHORITY_DOC_BYTES)
    if cfg_entry.expected_sha256 != approval.config_sha256 or cfg_sha != approval.config_sha256:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "development.yaml SHA-256 mismatches pinned approval.")

    meta_role_map = {
        "schema_feature_json": "feature_schema.json",
        "schema_feature_dict": "feature_dictionary.csv",
        "schema_target_json": "target_schema.json",
    }
    for srole, fname in meta_role_map.items():
        me = next(s for s in source_inv.sources if s.role == srole)
        disk_sha, _, _ = compute_file_sha256_bounded(repo_root / me.relative_path, max_bytes=MAX_AUTHORITY_DOC_BYTES)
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
    expected_raw_sha256: str,
    expected_size_bytes: int,
    expected_aggregates: dict[str, int],
    expected_missingness: dict[str, int],
) -> InternalVerificationOnlySummary:
    """Inside restricted container ONLY: single-snapshot read on /workspace/input/actual_train.csv after effective runtime checks."""
    for p in (CONTAINER_FIXED_ACTUAL_INPUT, CONTAINER_FIXED_CONFIG_PATH, CONTAINER_FIXED_SCHEMA_ROOT):
        if p.is_symlink() or not p.exists():
            raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Fixed D.1 container workspace path missing or symlinked.")

    config = load_development_config(CONTAINER_FIXED_CONFIG_PATH, project_root=Path("/workspace"), verify_dataset_exists=False)
    _, raw_bytes, _ = read_verified_file_snapshot_bounded(
        CONTAINER_FIXED_ACTUAL_INPUT, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    return verify_parsed_bytes_internal_only(
        raw_bytes,
        expected_sha256=expected_raw_sha256,
        expected_size_bytes=expected_size_bytes,
        config=config,
        schema_project_root=Path("/workspace"),
        expected_aggregates=expected_aggregates,
        expected_missingness=expected_missingness,
        enforce_v2_landmark_missingness=True,
    )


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
