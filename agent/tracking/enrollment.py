"""Stage 12.2 synthetic tracking enrollment, trusted storage containment, and 11-state classifier.

Zero import-time filesystem, database, MLflow, or network side effects.
All runtime paths must reside inside an explicitly authorized disposable synthetic root.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from typing import Any, Callable, Final, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, ValidationError, field_validator

from agent.tracking.errors import (
    TrackingDiagnostic,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
)
from shared.validators import validate_identifier, validate_sha256

ENROLLMENT_SCHEMA_VERSION: Final[str] = "1.0.0"
ENROLLMENT_MANIFEST_FILENAME: Final[str] = "tracking_enrollment.json"
SIDECAR_DB_FILENAME: Final[str] = "tracking_ledger.db"
EXPECTED_SIDECAR_SCHEMA_VERSION: Final[str] = "1.0.0"
EXPECTED_EXECUTION_SCOPE: Final[str] = "synthetic_mock"
EXPECTED_MOCK_NAMESPACE: Final[str] = "CKD_AGENT_LOOP_V2_MOCK"
MAX_ENROLLMENT_MANIFEST_BYTES: Final[int] = 16 * 1024

_ISO_UTC_PATTERN: Final[re.Pattern[str]] = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_BACKEND_IDENTITY_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{2,127}$")
_NAMESPACE_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CREDENTIAL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]*@|bearer\s+[a-z0-9._~+/=-]+|sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,})"
)
_WINDOWS_REPARSE_ATTR: Final[int] = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


class EnrollmentState(str, Enum):
    """Exact 11-state mutually exclusive enrollment and restoration taxonomy (M2-A21)."""

    HISTORICAL_OR_UNENROLLED = "HISTORICAL_OR_UNENROLLED"
    EXPLICITLY_DISABLED = "EXPLICITLY_DISABLED"
    ENROLLED_HEALTHY = "ENROLLED_HEALTHY"
    MISSING_MANIFEST = "MISSING_MANIFEST"
    CORRUPTED_MANIFEST = "CORRUPTED_MANIFEST"
    SIDECAR_MISSING = "SIDECAR_MISSING"
    SIDECAR_CORRUPTED = "SIDECAR_CORRUPTED"
    RESTORED_OLDER_SIDECAR = "RESTORED_OLDER_SIDECAR"
    REGISTRY_SIDECAR_SKEW = "REGISTRY_SIDECAR_SKEW"
    ENROLLMENT_MISMATCH = "ENROLLMENT_MISMATCH"
    ENROLLMENT_PROVENANCE_UNVERIFIED = "ENROLLMENT_PROVENANCE_UNVERIFIED"


class EnrollmentManifest(BaseModel):
    """Exact 8-field immutable enrollment manifest contract (M2-A21 / D-12.2-01)."""

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )

    enrollment_schema_version: Literal["1.0.0"]
    campaign_id: StrictStr
    registry_config_sha256: StrictStr
    tracking_mode: Literal["ENABLED_MOCK", "DISABLED"]
    backend_identity: StrictStr
    experiment_namespace: StrictStr
    enrolled_at_utc: StrictStr
    enrollment_digest: StrictStr

    @field_validator("campaign_id")
    @classmethod
    def _check_campaign_id(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("registry_config_sha256", "enrollment_digest")
    @classmethod
    def _check_digests(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("backend_identity")
    @classmethod
    def _check_backend_id(cls, value: str) -> str:
        if _CREDENTIAL_PATTERN.search(value) or _BACKEND_IDENTITY_PATTERN.fullmatch(value) is None:
            raise ValueError("Invalid backend_identity")
        return value

    @field_validator("experiment_namespace")
    @classmethod
    def _check_namespace(cls, value: str) -> str:
        if _CREDENTIAL_PATTERN.search(value) or _NAMESPACE_PATTERN.fullmatch(value) is None:
            raise ValueError("Invalid experiment_namespace")
        return value

    @field_validator("enrolled_at_utc")
    @classmethod
    def _check_timestamp(cls, value: str) -> str:
        if _ISO_UTC_PATTERN.fullmatch(value) is None:
            raise ValueError("enrolled_at_utc must be ISO-8601 UTC YYYY-MM-DDTHH:MM:SSZ")
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return value


class CampaignCorrespondenceEvidence(BaseModel):
    """Trusted synthetic correspondence fixture replacing direct authoritative registry DB reads.

    Note: Stage 12.2 must NOT open, copy, inspect, or migrate existing authoritative registry DBs.
    """

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=False,
        frozen=True,
    )

    campaign_id: StrictStr
    registry_config_sha256: StrictStr
    registry_high_water_seq: StrictInt = 0
    prior_enrollment_marker_present: StrictBool = False
    verify_provenance: StrictBool = False
    provenance_verified: StrictBool = True
    correspondence_available: StrictBool = True
    backup_identity: StrictStr | None = None
    expected_backup_identity: StrictStr | None = None

    @field_validator("campaign_id")
    @classmethod
    def _check_cid(cls, value: str) -> str:
        return validate_identifier(value)

    @field_validator("registry_config_sha256")
    @classmethod
    def _check_cfg_sha(cls, value: str) -> str:
        return validate_sha256(value)

    @field_validator("registry_high_water_seq")
    @classmethod
    def _check_hwm(cls, value: int) -> int:
        if type(value) is not int or value < 0:
            raise ValueError("registry_high_water_seq must be a strict non-negative int")
        return value


class RecoveryDecision(BaseModel):
    """Exact row of the M2-A21 11-state recovery decision matrix."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enrollment_state: EnrollmentState
    inspection_allowed: StrictBool
    initialization_allowed: StrictBool
    intention_reconstruction_allowed: StrictBool
    new_submission_allowed: StrictBool
    reconciliation_allowed: Literal["YES", "NO", "READ_ONLY_CHECK"]
    mapping_adoption_allowed: StrictBool
    operator_required: StrictBool
    tracking_status: Literal["DISABLED", "ACTIVE", "BLOCKED"]
    diagnostic_code: TrackingErrorCode | None


RECOVERY_DECISION_MATRIX: Final[dict[EnrollmentState, RecoveryDecision]] = {
    EnrollmentState.HISTORICAL_OR_UNENROLLED: RecoveryDecision(
        enrollment_state=EnrollmentState.HISTORICAL_OR_UNENROLLED,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=False,
        tracking_status="DISABLED",
        diagnostic_code=TrackingErrorCode.TRK_ENROLLMENT_MISSING,
    ),
    EnrollmentState.EXPLICITLY_DISABLED: RecoveryDecision(
        enrollment_state=EnrollmentState.EXPLICITLY_DISABLED,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=False,
        tracking_status="DISABLED",
        diagnostic_code=None,
    ),
    EnrollmentState.ENROLLED_HEALTHY: RecoveryDecision(
        enrollment_state=EnrollmentState.ENROLLED_HEALTHY,
        inspection_allowed=True,
        initialization_allowed=True,
        intention_reconstruction_allowed=True,
        new_submission_allowed=True,
        reconciliation_allowed="YES",
        mapping_adoption_allowed=True,
        operator_required=False,
        tracking_status="ACTIVE",
        diagnostic_code=None,
    ),
    EnrollmentState.MISSING_MANIFEST: RecoveryDecision(
        enrollment_state=EnrollmentState.MISSING_MANIFEST,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="READ_ONLY_CHECK",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_ENROLLMENT_MISSING,
    ),
    EnrollmentState.CORRUPTED_MANIFEST: RecoveryDecision(
        enrollment_state=EnrollmentState.CORRUPTED_MANIFEST,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_ENROLLMENT_CORRUPT,
    ),
    EnrollmentState.SIDECAR_MISSING: RecoveryDecision(
        enrollment_state=EnrollmentState.SIDECAR_MISSING,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_SIDECAR_UNAVAILABLE,
    ),
    EnrollmentState.SIDECAR_CORRUPTED: RecoveryDecision(
        enrollment_state=EnrollmentState.SIDECAR_CORRUPTED,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_SIDECAR_CORRUPT,
    ),
    EnrollmentState.RESTORED_OLDER_SIDECAR: RecoveryDecision(
        enrollment_state=EnrollmentState.RESTORED_OLDER_SIDECAR,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="READ_ONLY_CHECK",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_RESTORATION_SUSPECTED,
    ),
    EnrollmentState.REGISTRY_SIDECAR_SKEW: RecoveryDecision(
        enrollment_state=EnrollmentState.REGISTRY_SIDECAR_SKEW,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_IDENTITY_CONFLICT,
    ),
    EnrollmentState.ENROLLMENT_MISMATCH: RecoveryDecision(
        enrollment_state=EnrollmentState.ENROLLMENT_MISMATCH,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_IDENTITY_CONFLICT,
    ),
    EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED: RecoveryDecision(
        enrollment_state=EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED,
        inspection_allowed=True,
        initialization_allowed=False,
        intention_reconstruction_allowed=False,
        new_submission_allowed=False,
        reconciliation_allowed="NO",
        mapping_adoption_allowed=False,
        operator_required=True,
        tracking_status="BLOCKED",
        diagnostic_code=TrackingErrorCode.TRK_ENROLLMENT_MISSING,
    ),
}


class EnrollmentAssessment(BaseModel):
    """Result of classifying a synthetic campaign's tracking enrollment & restoration state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    state: EnrollmentState
    decision: RecoveryDecision
    diagnostic: TrackingDiagnostic | None = None
    manifest: EnrollmentManifest | None = None


def get_recovery_decision(state: EnrollmentState | Any) -> RecoveryDecision:
    """Return the exact recovery decision; fail closed on any unrecognized state."""

    if type(state) is not EnrollmentState or state not in RECOVERY_DECISION_MATRIX:
        return RecoveryDecision(
            enrollment_state=EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED,
            inspection_allowed=True,
            initialization_allowed=False,
            intention_reconstruction_allowed=False,
            new_submission_allowed=False,
            reconciliation_allowed="NO",
            mapping_adoption_allowed=False,
            operator_required=True,
            tracking_status="BLOCKED",
            diagnostic_code=TrackingErrorCode.TRK_INTERNAL_ERROR,
        )
    return RECOVERY_DECISION_MATRIX[state]


def canonical_json_bytes(obj: Any) -> bytes:
    """Encode an object as canonical UTF-8 JSON (strict finite values, sorted keys, compact)."""

    try:
        text = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
    return text.encode("utf-8")


def loads_strict_json_no_duplicates(raw_bytes: bytes) -> Any:
    """Parse strict UTF-8 JSON rejecting BOM, duplicate keys, NaN/Infinity, and trailing garbage."""

    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError("UTF-8 BOM rejected")
    text = raw_bytes.decode("utf-8", errors="strict")

    def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("Duplicate JSON key rejected")
            result[k] = v
        return result

    def _reject_const(token: str) -> None:
        raise ValueError(f"Non-finite JSON constant rejected: {token}")

    decoder = json.JSONDecoder(object_pairs_hook=_no_dup_pairs, parse_constant=_reject_const)
    obj, end = decoder.raw_decode(text)
    if text[end:].strip() != "":
        raise ValueError("Trailing data after JSON document rejected")
    return obj


def compute_enrollment_digest(
    *,
    enrollment_schema_version: str,
    campaign_id: str,
    registry_config_sha256: str,
    tracking_mode: str,
    backend_identity: str,
    experiment_namespace: str,
    enrolled_at_utc: str,
) -> str:
    """Compute the exact canonical SHA-256 digest over the 7 unsigned manifest fields."""

    payload = {
        "enrollment_schema_version": enrollment_schema_version,
        "campaign_id": campaign_id,
        "registry_config_sha256": registry_config_sha256,
        "tracking_mode": tracking_mode,
        "backend_identity": backend_identity,
        "experiment_namespace": experiment_namespace,
        "enrolled_at_utc": enrolled_at_utc,
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _is_symlink_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    if file_attrs & _WINDOWS_REPARSE_ATTR:
        return True
    return False


def _validate_campaign_id_strict(campaign_id: Any) -> str:
    if type(campaign_id) is not str:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    if (
        not campaign_id
        or "/" in campaign_id
        or "\\" in campaign_id
        or ".." in campaign_id
        or ":" in campaign_id
        or "\x00" in campaign_id
    ):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    try:
        return validate_identifier(campaign_id)
    except Exception as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID) from exc


class SyntheticStatePaths(BaseModel):
    """Derived contained paths inside an explicitly authorized disposable synthetic root."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    state_root: Path
    campaign_dir: Path
    manifest_path: Path
    sidecar_path: Path


def resolve_synthetic_campaign_paths(
    *,
    authorized_state_root: Path | str,
    campaign_id: str,
    require_root_exists: bool = True,
) -> SyntheticStatePaths:
    """Validate trusted disposable root and derive strictly contained campaign paths.

    Residual trust assumption: does not protect against an unrestricted hostile local OS
    administrator modifying directories between validation and filesystem access (TOCTOU).
    """

    safe_cid = _validate_campaign_id_strict(campaign_id)
    if isinstance(authorized_state_root, str):
        if "\x00" in authorized_state_root or not authorized_state_root.strip():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        root_raw = Path(authorized_state_root)
    elif isinstance(authorized_state_root, Path):
        root_raw = authorized_state_root
    else:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    if not root_raw.is_absolute():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    if ".." in root_raw.parts:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    if _is_symlink_or_reparse(root_raw):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    if require_root_exists:
        if not root_raw.exists() or not root_raw.is_dir():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    root_resolved = root_raw.resolve(strict=False)
    campaign_dir_raw = root_raw / safe_cid
    if _is_symlink_or_reparse(campaign_dir_raw):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    if campaign_dir_raw.exists() and not campaign_dir_raw.is_dir():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    campaign_dir_resolved = campaign_dir_raw.resolve(strict=False)
    try:
        campaign_dir_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID) from exc
    if campaign_dir_resolved.parent != root_resolved:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    manifest_raw = campaign_dir_raw / ENROLLMENT_MANIFEST_FILENAME
    sidecar_raw = campaign_dir_raw / SIDECAR_DB_FILENAME
    for child_path in (manifest_raw, sidecar_raw):
        if _is_symlink_or_reparse(child_path):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        if child_path.exists() and not child_path.is_file():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        child_resolved = child_path.resolve(strict=False)
        try:
            child_resolved.relative_to(campaign_dir_resolved)
        except ValueError as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID) from exc

    return SyntheticStatePaths(
        state_root=root_resolved,
        campaign_dir=campaign_dir_resolved,
        manifest_path=campaign_dir_resolved / ENROLLMENT_MANIFEST_FILENAME,
        sidecar_path=campaign_dir_resolved / SIDECAR_DB_FILENAME,
    )


def load_enrollment_manifest(manifest_path: Path) -> EnrollmentManifest:
    """Read, strictly parse, validate, and digest-verify tracking_enrollment.json."""

    if _is_symlink_or_reparse(manifest_path):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_CORRUPT)
    if not manifest_path.exists() or not manifest_path.is_file():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_MISSING)
    size = manifest_path.stat().st_size
    if size <= 0 or size > MAX_ENROLLMENT_MANIFEST_BYTES:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_CORRUPT)
    try:
        raw = manifest_path.read_bytes()
        obj = loads_strict_json_no_duplicates(raw)
        if type(obj) is not dict:
            raise ValueError("Manifest must be a JSON object")
        manifest = EnrollmentManifest.model_validate(obj)
    except (OSError, UnicodeDecodeError, ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_CORRUPT) from exc

    expected_digest = compute_enrollment_digest(
        enrollment_schema_version=manifest.enrollment_schema_version,
        campaign_id=manifest.campaign_id,
        registry_config_sha256=manifest.registry_config_sha256,
        tracking_mode=manifest.tracking_mode,
        backend_identity=manifest.backend_identity,
        experiment_namespace=manifest.experiment_namespace,
        enrolled_at_utc=manifest.enrolled_at_utc,
    )
    if manifest.enrollment_digest != expected_digest:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_CORRUPT)
    if manifest.tracking_mode == "ENABLED_MOCK" and manifest.experiment_namespace != EXPECTED_MOCK_NAMESPACE:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_CORRUPT)
    return manifest


def _fsync_file_and_replace(target_path: Path, data: bytes) -> None:
    """Create manifest exclusively (O_CREAT | O_EXCL), fsync, and set read-only (no overwrite).

    Uses OS-level exclusive creation so concurrent enrollment attempts cannot silently overwrite
    an existing manifest (P12-A23-NEW-001). Raises TrackingPrivacyError(TRK_IDENTITY_CONFLICT)
    if target_path already exists.
    """

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(target_path), flags, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    except FileExistsError as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT) from exc
    except PermissionError as exc:
        # On Windows NTFS, a concurrent O_CREAT|O_EXCL open against a just-created read-only file
        # may raise PermissionError instead of FileExistsError.
        if target_path.exists():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT) from exc
        raise
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        # Leave partial manifest only if non-empty (fail closed as CORRUPTED_MANIFEST);
        # remove only zero-byte stubs created during interrupted open/write.
        try:
            if target_path.exists() and target_path.stat().st_size == 0:
                target_path.unlink()
        except OSError:
            pass
        raise
    try:
        os.chmod(target_path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        # Best-effort read-only flag; OS permissions vary on Windows.
        pass


def build_enrollment_manifest(
    *,
    campaign_id: str,
    registry_config_sha256: str,
    tracking_mode: Literal["ENABLED_MOCK", "DISABLED"],
    backend_identity: str,
    experiment_namespace: str,
    enrolled_at_utc: str,
) -> EnrollmentManifest:
    """Construct and digest-sign a valid EnrollmentManifest in memory."""

    digest = compute_enrollment_digest(
        enrollment_schema_version=ENROLLMENT_SCHEMA_VERSION,
        campaign_id=campaign_id,
        registry_config_sha256=registry_config_sha256,
        tracking_mode=tracking_mode,
        backend_identity=backend_identity,
        experiment_namespace=experiment_namespace,
        enrolled_at_utc=enrolled_at_utc,
    )
    try:
        manifest = EnrollmentManifest(
            enrollment_schema_version=ENROLLMENT_SCHEMA_VERSION,
            campaign_id=campaign_id,
            registry_config_sha256=registry_config_sha256,
            tracking_mode=tracking_mode,
            backend_identity=backend_identity,
            experiment_namespace=experiment_namespace,
            enrolled_at_utc=enrolled_at_utc,
            enrollment_digest=digest,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID) from exc
    if manifest.tracking_mode == "ENABLED_MOCK" and manifest.experiment_namespace != EXPECTED_MOCK_NAMESPACE:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    return manifest


def create_synthetic_campaign_enrollment(
    *,
    authorized_state_root: Path | str,
    correspondence: CampaignCorrespondenceEvidence,
    tracking_enabled: bool,
    tracking_mode: Literal["ENABLED_MOCK", "DISABLED"],
    backend_identity: str,
    experiment_namespace: str = EXPECTED_MOCK_NAMESPACE,
    enrolled_at_utc: str,
    sidecar_initializer: Callable[[Path, EnrollmentManifest, int], None] | None = None,
    fault_before_manifest_write: Callable[[], None] | None = None,
) -> EnrollmentManifest | None:
    """Create disposable synthetic enrollment following fail-safe M2-A21 ordering.

    Ordering for ENABLED_MOCK:
      1. Validate trusted root, campaign identity, and correspondence.
      2. Ensure campaign dir exists; refuse to overwrite existing manifest or sidecar.
      3. Initialize tracking_ledger.db with enrollment mirror row (fsynced).
      4. Optional crash hook (leaves sidecar without manifest -> MISSING_MANIFEST).
      5. Atomically write tracking_enrollment.json via temp file + fsync + os.replace.

    When tracking_enabled is False: creates NO directories, NO sidecar, and NO manifest.
    """

    if not tracking_enabled:
        return None
    if type(correspondence) is not CampaignCorrespondenceEvidence:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    if not correspondence.correspondence_available:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_ENROLLMENT_MISSING)

    paths = resolve_synthetic_campaign_paths(
        authorized_state_root=authorized_state_root,
        campaign_id=correspondence.campaign_id,
        require_root_exists=True,
    )

    # Refuse to overwrite existing manifest or replace a corrupted manifest.
    if paths.manifest_path.exists():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    manifest = build_enrollment_manifest(
        campaign_id=correspondence.campaign_id,
        registry_config_sha256=correspondence.registry_config_sha256,
        tracking_mode=tracking_mode,
        backend_identity=backend_identity,
        experiment_namespace=experiment_namespace,
        enrolled_at_utc=enrolled_at_utc,
    )

    if tracking_mode == "DISABLED":
        # Explicit DISABLED manifest records intent without creating sidecar DB.
        if paths.sidecar_path.exists():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)
        paths.campaign_dir.mkdir(parents=False, exist_ok=True)
        _fsync_file_and_replace(paths.manifest_path, canonical_json_bytes(manifest.model_dump(mode="python")))
        return manifest

    if paths.sidecar_path.exists():
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    if sidecar_initializer is None:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    paths.campaign_dir.mkdir(parents=False, exist_ok=True)
    # Step 3: Initialize sidecar BEFORE manifest (crash between 3 and 5 -> MISSING_MANIFEST).
    sidecar_initializer(paths.sidecar_path, manifest, correspondence.registry_high_water_seq)

    # Step 4: Optional deterministic crash hook for testing partial enrollment.
    if fault_before_manifest_write is not None:
        fault_before_manifest_write()

    # Step 5: Atomic manifest write (note: cross-file atomicity is NOT claimed).
    _fsync_file_and_replace(paths.manifest_path, canonical_json_bytes(manifest.model_dump(mode="python")))
    return manifest


def _inspect_sidecar_readonly(sidecar_path: Path) -> tuple[bool, dict[str, Any] | None]:
    """Open an existing sidecar read-only and extract metadata + enrollment mirror row."""

    uri = f"file:{sidecar_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        chk = conn.execute("PRAGMA quick_check(1)").fetchone()
        if chk is None or chk[0] != "ok":
            return False, None
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = {
            "tracking_schema_metadata",
            "tracking_enrollment",
            "tracking_operations",
            "tracking_submission_claims",
            "campaign_run_mappings",
            "attempt_run_mappings",
            "tracking_diagnostics",
            "tracking_observations",
        }
        if not required.issubset(tables):
            return False, None
        meta_rows = conn.execute("SELECT * FROM tracking_schema_metadata").fetchall()
        if len(meta_rows) != 1:
            return False, None
        meta = dict(meta_rows[0])
        if meta.get("schema_version") != EXPECTED_SIDECAR_SCHEMA_VERSION:
            return False, None
        if meta.get("execution_scope") != EXPECTED_EXECUTION_SCOPE:
            return False, None
        enr_rows = conn.execute("SELECT * FROM tracking_enrollment").fetchall()
        if len(enr_rows) != 1:
            return False, None
        return True, {"metadata": meta, "enrollment": dict(enr_rows[0])}
    except (sqlite3.Error, OSError):
        return False, None
    finally:
        if conn is not None:
            conn.close()


def _make_assessment(state: EnrollmentState, manifest: EnrollmentManifest | None = None) -> EnrollmentAssessment:
    decision = get_recovery_decision(state)
    diag: TrackingDiagnostic | None = None
    if decision.diagnostic_code is not None:
        severity = (
            TrackingSeverity.INFO
            if state == EnrollmentState.HISTORICAL_OR_UNENROLLED
            else TrackingSeverity.ERROR
        )
        retry_class = (
            TrackingOutcome.NOT_SUBMITTED
            if state in (EnrollmentState.HISTORICAL_OR_UNENROLLED, EnrollmentState.EXPLICITLY_DISABLED)
            else TrackingOutcome.UNKNOWN_OUTCOME
        )
        diag = build_safe_diagnostic(decision.diagnostic_code, severity=severity, retry_class=retry_class)
    return EnrollmentAssessment(state=state, decision=decision, diagnostic=diag, manifest=manifest)


def classify_campaign_enrollment(
    *,
    authorized_state_root: Path | str,
    correspondence: CampaignCorrespondenceEvidence,
) -> EnrollmentAssessment:
    """Classify a synthetic campaign into the exact 11-state mutually exclusive taxonomy.

    Follows exact deterministic M2-A21 precedence. Never creates or modifies any file or DB.
    """

    if type(correspondence) is not CampaignCorrespondenceEvidence:
        return _make_assessment(EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED)

    try:
        paths = resolve_synthetic_campaign_paths(
            authorized_state_root=authorized_state_root,
            campaign_id=correspondence.campaign_id,
            require_root_exists=True,
        )
    except TrackingPrivacyError:
        return _make_assessment(EnrollmentState.CORRUPTED_MANIFEST)

    manifest_exists = paths.manifest_path.exists()
    sidecar_exists = paths.sidecar_path.exists()

    # 1. If manifest exists, it must parse cleanly and verify digest.
    manifest: EnrollmentManifest | None = None
    if manifest_exists:
        try:
            manifest = load_enrollment_manifest(paths.manifest_path)
        except TrackingPrivacyError:
            return _make_assessment(EnrollmentState.CORRUPTED_MANIFEST)

        # 2. Explicit DISABLED mode.
        if manifest.tracking_mode == "DISABLED":
            if manifest.campaign_id != correspondence.campaign_id:
                return _make_assessment(EnrollmentState.REGISTRY_SIDECAR_SKEW, manifest=manifest)
            return _make_assessment(EnrollmentState.EXPLICITLY_DISABLED, manifest=manifest)

    # 3. Manifest missing AND sidecar absent AND no prior enrollment marker -> HISTORICAL_OR_UNENROLLED.
    if not manifest_exists and not sidecar_exists and not correspondence.prior_enrollment_marker_present:
        return _make_assessment(EnrollmentState.HISTORICAL_OR_UNENROLLED)

    # 4. Manifest missing AND (sidecar exists OR prior enrollment marker) -> MISSING_MANIFEST.
    if not manifest_exists:
        return _make_assessment(EnrollmentState.MISSING_MANIFEST)

    assert manifest is not None

    # 5. Sidecar file missing while manifest says ENABLED_MOCK.
    if not sidecar_exists:
        return _make_assessment(EnrollmentState.SIDECAR_MISSING, manifest=manifest)

    # 6. Sidecar integrity & schema check (strictly read-only; never creates or repairs).
    ok, sidecar_info = _inspect_sidecar_readonly(paths.sidecar_path)
    if not ok or sidecar_info is None:
        return _make_assessment(EnrollmentState.SIDECAR_CORRUPTED, manifest=manifest)

    mirror = sidecar_info["enrollment"]

    # 7. Manifest fields must exactly match sidecar tracking_enrollment mirror row.
    mirror_fields_match = (
        mirror.get("campaign_id") == manifest.campaign_id
        and mirror.get("enrollment_schema_version") == manifest.enrollment_schema_version
        and mirror.get("registry_config_sha256") == manifest.registry_config_sha256
        and mirror.get("tracking_mode") == manifest.tracking_mode
        and mirror.get("backend_identity") == manifest.backend_identity
        and mirror.get("experiment_namespace") == manifest.experiment_namespace
        and mirror.get("enrolled_at_utc") == manifest.enrolled_at_utc
        and mirror.get("enrollment_digest") == manifest.enrollment_digest
    )
    if not mirror_fields_match:
        return _make_assessment(EnrollmentState.ENROLLMENT_MISMATCH, manifest=manifest)

    # 8. Correspondence checks against trusted synthetic correspondence evidence.
    if not correspondence.correspondence_available:
        return _make_assessment(EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED, manifest=manifest)
    if (
        manifest.campaign_id != correspondence.campaign_id
        or manifest.registry_config_sha256 != correspondence.registry_config_sha256
    ):
        return _make_assessment(EnrollmentState.REGISTRY_SIDECAR_SKEW, manifest=manifest)
    if (
        correspondence.expected_backup_identity is not None
        and correspondence.backup_identity != correspondence.expected_backup_identity
    ):
        return _make_assessment(EnrollmentState.REGISTRY_SIDECAR_SKEW, manifest=manifest)

    # 9. Older restored sidecar detection via monotonic high-water sequence.
    sidecar_hwm = mirror.get("max_observed_registry_seq", 0)
    if type(sidecar_hwm) is not int or sidecar_hwm < correspondence.registry_high_water_seq:
        return _make_assessment(EnrollmentState.RESTORED_OLDER_SIDECAR, manifest=manifest)

    # 10. Optional provenance verification gate.
    if correspondence.verify_provenance and not correspondence.provenance_verified:
        return _make_assessment(EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED, manifest=manifest)

    # 11. Healthy.
    return _make_assessment(EnrollmentState.ENROLLED_HEALTHY, manifest=manifest)
