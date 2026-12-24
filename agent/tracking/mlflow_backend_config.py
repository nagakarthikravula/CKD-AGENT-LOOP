"""Isolated local SQLite synthetic MLflow backend configuration (Stage 12.3).

Enforces tracking disabled by default, strict workspace containment, symlink/junction
escape rejection, and explicit rejection of remote, default, or production tracking URIs.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from agent.tracking.errors import TrackingErrorCode, TrackingPrivacyError


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect symlinks and Windows junctions/reparse points safely."""
    try:
        if path.is_symlink():
            return True
        st = path.lstat()
        if getattr(st, "st_file_attributes", 0) & 0x0400:  # FILE_ATTRIBUTE_REPARSE_POINT
            return True
    except OSError:
        return False
    return False


def _validate_contained_path(candidate: Path, root: Path) -> Path:
    """Require candidate to be strictly inside root without symlink/junction escape."""
    root_resolved = root.resolve()
    if _is_reparse_or_symlink(root):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    # Check every existing prefix between root and candidate for reparse points
    cur = candidate
    while cur != cur.parent:
        if cur.exists() and _is_reparse_or_symlink(cur):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        if cur == root:
            break
        cur = cur.parent

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
    return resolved


class SyntheticMLflowConfig(BaseModel):
    """Explicit configuration for an isolated disposable local SQLite MLflow store."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: StrictBool = False
    synthetic_only: Literal[True] = True
    workspace_root: Path
    tracking_db_path: Path
    artifact_root: Path
    experiment_namespace: StrictStr = "ckd-agent-synthetic-stage12-3"
    run_owner: StrictStr = "ckd_agent_loop_m2"
    max_pages_per_lookup: StrictInt = 10
    max_items_per_page: StrictInt = 100
    allow_remote_uri: Literal[False] = False

    @field_validator("experiment_namespace")
    @classmethod
    def _check_namespace(cls, value: str) -> str:
        lower = value.lower()
        if not value or "prod" in lower or "official" in lower or "final" in lower:
            raise ValueError("experiment_namespace must be a non-empty synthetic namespace")
        if "synthetic" not in lower:
            raise ValueError("experiment_namespace must explicitly contain 'synthetic'")
        return value

    @field_validator("max_pages_per_lookup", "max_items_per_page")
    @classmethod
    def _check_positive_int(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Pagination caps must be >= 1")
        return value

    @model_validator(mode="after")
    def _check_paths(self) -> "SyntheticMLflowConfig":
        if not self.workspace_root.is_absolute():
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        if self.tracking_db_path.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        # Reject default project tracking stores explicitly
        db_str = str(self.tracking_db_path).lower()
        if "mlruns" in db_str or "ckd-agent-loop\\mlruns" in db_str:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

        _validate_contained_path(self.tracking_db_path, self.workspace_root)
        _validate_contained_path(self.artifact_root, self.workspace_root)
        return self

    @property
    def tracking_uri(self) -> str:
        return "sqlite:///" + self.tracking_db_path.resolve().as_posix()

    @property
    def artifact_location(self) -> str:
        return self.artifact_root.resolve().as_uri()

    def derive_backend_identity(self) -> str:
        """Stable backend identity derived from canonical store path & namespace."""
        material = f"local_sqlite_mlflow|{self.tracking_db_path.resolve().as_posix()}|{self.experiment_namespace}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
        return f"local_sqlite:{digest}"
