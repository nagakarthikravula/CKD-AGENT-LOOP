"""Phase 4.1 hardened development data access boundary and raw source verification.

Threat model & security architecture:
- Separates synthetic in-memory fixture ingestion (`ml.data_loader.load_synthetic_development_data`)
  from actual V2 development data ingestion (`ml.data_loader.load_development_data`).
- No general-purpose public synthetic loader accepting arbitrary filesystem roots,
  relative paths, or caller checksums is exposed (`M1-P4-003`).
- `verify_development_os_isolation()` separates filesystem layout observations from
  independent runtime isolation evidence (`M1-P4-002`): an ordinary directory
  (empty, nonexistent, or missing prohibited sibling filenames) is NEVER classified
  as `isolated=True`.
- In Phase 4.1, actual-data ingestion ALWAYS fails closed before path resolution or
  `os.open()` because `FailClosedPhase41AuthorityVerifier` has no Phase 4.2
  independent runtime isolation boundary (`M1-P4-001`, `M1-P4-004`).
- Note: Application-level Python checks cannot prevent arbitrary Python code running
  under an unrestricted workstation OS account from calling `os.open` directly.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from ml.config import (
    AUTHORIZED_DEV_DATASET_RELPATH,
    EXPECTED_RAW_TRAIN_SHA256,
    DevelopmentConfig,
)
from ml.data_errors import DataErrorCode, DataPipelineError

MAX_SOURCE_FILE_BYTES = 64 * 1024 * 1024  # 64 MiB defensive upper bound
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_PROHIBITED_FILES_SIBLINGS: tuple[str, ...] = (
    "data/datasets/validation.csv",
    "data/datasets/validation_optional_targets.csv",
    "data/datasets/train_optional_targets.csv",
)

_PROHIBITED_FILENAMES: frozenset[str] = frozenset(
    {
        "validation.csv",
        "validation_optional_targets.csv",
        "train_optional_targets.csv",
        "final_test.csv",
        "restricted.csv",
    }
)


class AccessMode(str, Enum):
    """Execution track category for Phase 4 data contexts."""

    SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
    AUTHORIZED_V2_DEVELOPMENT = "AUTHORIZED_V2_DEVELOPMENT"


class AuthorityProvenance(str, Enum):
    """Declared provenance label (policy metadata only; never sufficient for access)."""

    INDEPENDENT_ISOLATED_LAUNCHER = "INDEPENDENT_ISOLATED_LAUNCHER"
    SYNTHETIC_TEST_HARNESS = "SYNTHETIC_TEST_HARNESS"


class OSIsolationVerificationState(str, Enum):
    """Explicit verification lifecycle states for OS runtime isolation."""

    NOT_CONFIGURED = "NOT_CONFIGURED"
    UNVERIFIED = "UNVERIFIED"
    VERIFIED_ISOLATED = "VERIFIED_ISOLATED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class OSIsolationStatus:
    """Result of non-invasive filesystem layout observation + runtime verification check.

    Invariant:
    - `isolated=True` is permitted ONLY when `verification_state == VERIFIED_ISOLATED`,
      `verified_evidence_present is True`, and `actual_data_authorized is True`.
    - Neither empty directories, absent prohibited siblings, nor caller env vars can
      satisfy `VERIFIED_ISOLATED`.
    """

    isolated: bool
    verification_state: OSIsolationVerificationState
    actual_data_authorized: bool
    verified_evidence_present: bool
    layout_prohibited_siblings_absent: bool
    os_user: str
    isolation_mechanism: str
    prohibited_siblings_present: tuple[str, ...]
    acl_summary: str
    runtime_capabilities: dict[str, str] = field(default_factory=dict)
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.verification_state, OSIsolationVerificationState):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "verification_state must be a valid OSIsolationVerificationState.",
            )
        if not isinstance(self.isolated, bool) or not isinstance(self.actual_data_authorized, bool) or not isinstance(self.verified_evidence_present, bool):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "Isolation flags must be strict booleans.",
            )
        # Fail-closed invariant in Phase 4.1.1 (M1-P4-008): no Phase 4.2 verifier exists yet,
        # so isolated=True / VERIFIED_ISOLATED / verified_evidence_present=True / actual_data_authorized=True
        # cannot be asserted by any caller or test object.
        if (
            self.isolated
            or self.verified_evidence_present
            or self.actual_data_authorized
            or self.verification_state == OSIsolationVerificationState.VERIFIED_ISOLATED
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Verified OS isolation status cannot be constructed or asserted in Phase 4.1.1 (Phase 4.2 required).",
            )
        # Copy dict defensively
        object.__setattr__(self, "runtime_capabilities", dict(self.runtime_capabilities))


@dataclass(frozen=True)
class VerifiedSourceSnapshot:
    """Immutable byte snapshot verified against an independently expected SHA-256."""

    source_relative_path: str
    raw_bytes: bytes
    raw_sha256: str
    byte_size: int
    link_count: int
    access_mode: AccessMode
    source_category: str = "ACTUAL_V2_DEVELOPMENT"


@dataclass(frozen=True)
class DevelopmentAccessContext:
    """Policy descriptor for actual development ingestion requests.

    SECURITY INVARIANT (M1-P4-004):
    - Existence of a `DevelopmentAccessContext` (even with `INDEPENDENT_ISOLATED_LAUNCHER`
      provenance and matching SHA-256) NEVER authorizes filesystem reads by itself.
    - Actual-data access additionally requires the active `Phase42AuthorityVerifier` to
      establish `OSIsolationVerificationState.VERIFIED_ISOLATED`, which unconditionally fails
      closed in Phase 4.1 (`FailClosedPhase41AuthorityVerifier`).
    """

    mode: AccessMode
    authority_provenance: AuthorityProvenance
    project_root: Path
    dataset_relative_path: str
    expected_raw_sha256: str
    operation_scope: str = "DEVELOPMENT_TRAINING"
    dataset_version: str = "V2"
    feature_schema_version: str = "2.0"
    target_column: str = "simulated_decline_5pct_12m"
    enforce_v2_release_counts: bool = True
    enforce_v2_landmark_missingness: bool = True
    allow_synthetic_v2_schema_only: bool = False
    max_source_bytes: int = MAX_SOURCE_FILE_BYTES

    def __post_init__(self) -> None:
        if not isinstance(self.mode, AccessMode):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "DevelopmentAccessContext.mode must be a valid AccessMode.",
            )
        if not isinstance(self.authority_provenance, AuthorityProvenance):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "DevelopmentAccessContext.authority_provenance must be valid.",
            )
        if not isinstance(self.project_root, Path):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "DevelopmentAccessContext.project_root must be a pathlib.Path.",
            )
        if self.operation_scope != "DEVELOPMENT_TRAINING":
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Unsupported operation_scope; only DEVELOPMENT_TRAINING is permitted.",
            )
        if not isinstance(self.expected_raw_sha256, str) or not _SHA256_RE.fullmatch(self.expected_raw_sha256):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "expected_raw_sha256 must be a lowercase 64-character hex SHA-256 digest.",
            )
        if isinstance(self.max_source_bytes, bool) or not isinstance(self.max_source_bytes, int):
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "max_source_bytes must be a strict positive integer.",
            )
        if self.max_source_bytes <= 0 or self.max_source_bytes > MAX_SOURCE_FILE_BYTES:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                "max_source_bytes is outside allowed structural bounds.",
                safe_context={"max_source_bytes": MAX_SOURCE_FILE_BYTES},
            )

        if self.mode == AccessMode.AUTHORIZED_V2_DEVELOPMENT:
            if self.authority_provenance != AuthorityProvenance.INDEPENDENT_ISOLATED_LAUNCHER:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                    "AUTHORIZED_V2_DEVELOPMENT requires INDEPENDENT_ISOLATED_LAUNCHER provenance.",
                )
            if self.dataset_relative_path != AUTHORIZED_DEV_DATASET_RELPATH:
                raise DataPipelineError(
                    DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
                    "AUTHORIZED_V2_DEVELOPMENT permits only the approved development dataset relative path.",
                )
            if self.expected_raw_sha256 != EXPECTED_RAW_TRAIN_SHA256:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                    "Cannot override verified V2 expected_raw_sha256 for AUTHORIZED_V2_DEVELOPMENT.",
                )
            if (
                not self.enforce_v2_release_counts
                or not self.enforce_v2_landmark_missingness
                or self.allow_synthetic_v2_schema_only
            ):
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                    "Mandatory V2 release verification cannot be disabled in AUTHORIZED_V2_DEVELOPMENT.",
                )
        elif self.mode == AccessMode.SYNTHETIC_FIXTURE:
            if self.authority_provenance != AuthorityProvenance.SYNTHETIC_TEST_HARNESS:
                raise DataPipelineError(
                    DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
                    "SYNTHETIC_FIXTURE requires SYNTHETIC_TEST_HARNESS provenance.",
                )


class Phase42AuthorityVerifier(ABC):
    """Future Phase 4.2 independent runtime authority verification interface.

    Contract specification for Phase 4.2:
    - Owner: Host / Infrastructure operator outside M1 caller code.
    - Evidence source: Host-mounted isolation descriptor / OS privilege token / container
      cgroup & mount inspection established externally prior to process launch.
    - Runtime identity binding: Verifies executing OS UID/SID and mount namespace.
    - Source policy binding: Verifies `config.dataset_identity` and `EXPECTED_RAW_TRAIN_SHA256`.
    - Failure behavior: Always fails closed (`DATA_ACCESS_DENIED`) before any `os.open()`.
    - Residual limitation: Cannot prevent arbitrary privileged OS processes sharing the
      host user outside the isolated runtime from reading host disk files directly.
    """

    @abstractmethod
    def verify_isolation_and_authority(
        self,
        *,
        config: DevelopmentConfig,
        project_root: Path,
    ) -> OSIsolationStatus:
        """Independently verify OS runtime isolation and actual-data authorization."""


class FailClosedPhase41AuthorityVerifier(Phase42AuthorityVerifier):
    """Phase 4.1 default verifier: always fails closed because Phase 4.2 setup is unestablished."""

    def verify_isolation_and_authority(
        self,
        *,
        config: DevelopmentConfig,
        project_root: Path,
    ) -> OSIsolationStatus:
        return verify_development_os_isolation(project_root)


_ACTIVE_PHASE42_VERIFIER: Phase42AuthorityVerifier = FailClosedPhase41AuthorityVerifier()


def _current_os_user() -> str:
    try:
        proc = subprocess.run(["whoami"], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except OSError:
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


def verify_development_os_isolation(project_root: Path) -> OSIsolationStatus:
    """Inspect layout & ACL metadata non-invasively while failing closed in Phase 4.1.

    CRITICAL SECURITY INVARIANT (M1-P4-002):
    - Never classifies an ordinary directory (empty, nonexistent, or absent prohibited
      sibling filenames) as OS-isolated (`isolated` is ALWAYS False in Phase 4.1).
    - Never honors environment variables asserting container or isolated status.
    - Never opens, parses, hashes, or reads `train.csv`, `validation.csv`, or `*_optional_targets.csv`.
    """
    os_user = _current_os_user()
    if not isinstance(project_root, Path):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "project_root must be a pathlib.Path.",
        )

    present_prohibited: list[str] = []
    if project_root.exists():
        for rel in _PROHIBITED_FILES_SIBLINGS:
            candidate = project_root / rel
            if candidate.exists():
                present_prohibited.append(rel)

    datasets_dir = project_root / "data" / "datasets"
    acl_summary = "directory_absent"
    if os.name == "nt" and datasets_dir.is_dir():
        proc = subprocess.run(
            ["icacls", str(datasets_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        acl_summary = " ".join(proc.stdout.split()) if proc.returncode == 0 else "icacls_unavailable"
    elif datasets_dir.is_dir():
        mode_oct = oct(datasets_dir.stat().st_mode & 0o777)
        acl_summary = f"posix_mode={mode_oct}"

    capabilities = {
        "platform": platform.system(),
        "datasets_dir_exists": str(datasets_dir.is_dir()),
        "phase4_2_verifier_configured": "False",
    }

    if present_prohibited:
        return OSIsolationStatus(
            isolated=False,
            verification_state=OSIsolationVerificationState.VERIFICATION_FAILED,
            actual_data_authorized=False,
            verified_evidence_present=False,
            layout_prohibited_siblings_absent=False,
            os_user=os_user,
            isolation_mechanism="NONE_SHARED_WORKSTATION_USER",
            prohibited_siblings_present=tuple(present_prohibited),
            acl_summary=acl_summary,
            runtime_capabilities=capabilities,
            reason=(
                "Prohibited dataset files coexist in data/datasets/ under the same OS user "
                "without an isolated mount or least-privilege OS boundary."
            ),
        )

    # Even when no prohibited siblings are observed, an ordinary directory has NO
    # verified Phase 4.2 runtime isolation evidence -> fail closed (UNVERIFIED).
    return OSIsolationStatus(
        isolated=False,
        verification_state=OSIsolationVerificationState.UNVERIFIED,
        actual_data_authorized=False,
        verified_evidence_present=False,
        layout_prohibited_siblings_absent=True,
        os_user=os_user,
        isolation_mechanism="UNVERIFIED_ORDINARY_FILESYSTEM_NO_ISOLATION_EVIDENCE",
        prohibited_siblings_present=(),
        acl_summary=acl_summary,
        runtime_capabilities=capabilities,
        reason=(
            "Filesystem layout lacks known prohibited sibling names, but absence of filenames "
            "is NOT OS isolation and Phase 4.2 independent runtime verification is unavailable."
        ),
    )


def _verify_config_matches_v2_access(config: DevelopmentConfig) -> None:
    if not isinstance(config, DevelopmentConfig):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "config must be a validated DevelopmentConfig instance.",
        )
    if config.execution_policy.operation_scope != "DEVELOPMENT_TRAINING":
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Configuration operation_scope is not DEVELOPMENT_TRAINING.",
        )
    if config.dataset_identity.dataset_version != "V2":
        raise DataPipelineError(
            DataErrorCode.DATA_SCHEMA_MISMATCH,
            "Configuration dataset_version must be V2.",
        )
    if config.dataset_identity.raw_training_file_sha256 != EXPECTED_RAW_TRAIN_SHA256:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "Configuration raw_training_file_sha256 does not match verified V2 checksum.",
        )
    if config.dataset_identity.development_relative_path != AUTHORIZED_DEV_DATASET_RELPATH:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Configuration development_relative_path must match approved development dataset path.",
        )


def _assert_independent_isolation_verified(
    config: DevelopmentConfig,
    *,
    project_root: Path,
) -> OSIsolationStatus:
    """Enforce unconditional fail-closed Phase 4.1.1 block BEFORE any path resolution or file open."""
    status = verify_development_os_isolation(project_root)
    raise DataPipelineError(
        DataErrorCode.DATA_ACCESS_DENIED,
        "Real V2 development data access is unconditionally blocked in Phase 4.1.1: Phase 4.2 independent runtime isolation is not implemented.",
        safe_context={
            "isolation_state": status.verification_state.value,
            "isolation_mechanism": status.isolation_mechanism,
            "prohibited_siblings_count": len(status.prohibited_siblings_present),
        },
    )


def issue_authorized_v2_access_context(
    config: DevelopmentConfig,
    *,
    project_root: Path,
) -> DevelopmentAccessContext:
    """Fail-closed actual V2 policy issuer; unconditionally rejects in Phase 4.1.1."""
    _verify_config_matches_v2_access(config)
    _assert_independent_isolation_verified(config, project_root=project_root)
    raise AssertionError("Unreachable")


def _read_regular_file_snapshot_checked(
    resolved_path: Path,
    *,
    source_relative_path: str,
    expected_sha256: str,
    max_source_bytes: int,
    access_mode: AccessMode,
    isolation_evidence: OSIsolationStatus,
) -> VerifiedSourceSnapshot:
    """Explicitly blocked actual-data file-reading stub in Phase 4.1.1 (M1-P4-008).

    Unconditionally denies execution prior to any filesystem resolution or `os.open()`
    until Phase 4.2 independently enforced runtime isolation is implemented and authorized.
    """
    del resolved_path, source_relative_path, expected_sha256, max_source_bytes, access_mode, isolation_evidence
    raise DataPipelineError(
        DataErrorCode.DATA_ACCESS_DENIED,
        "Internal actual-data file snapshot reader is unconditionally disabled in Phase 4.1.1 (Phase 4.2 required).",
    )


def resolve_and_verify_source_snapshot(
    config: DevelopmentConfig,
    access_context: DevelopmentAccessContext,
) -> VerifiedSourceSnapshot:
    """Actual-data access gate (unconditionally fail-closed in Phase 4.1.1 per M1-P4-008).

    Rejects all requests (including synthetic contexts, caller-constructed contexts, and
    fabricated isolation objects) prior to any path resolution or `os.open()`.
    """
    if not isinstance(access_context, DevelopmentAccessContext):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "access_context must be a DevelopmentAccessContext instance.",
        )
    _verify_config_matches_v2_access(config)

    if access_context.mode != AccessMode.AUTHORIZED_V2_DEVELOPMENT:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Filesystem snapshot loader rejects synthetic contexts; use load_synthetic_development_data().",
        )

    _assert_independent_isolation_verified(
        config,
        project_root=access_context.project_root,
    )
    raise AssertionError("Unreachable")
