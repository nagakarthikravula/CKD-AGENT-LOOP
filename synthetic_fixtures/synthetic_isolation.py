"""WP02 hardened single-process synthetic execution guard and fresh-campaign isolation.

Fail-closed guarantees:
- Validates an independently trusted synthetic workspace root (absolute, no reparse/symlink,
  rejects protected repo / mlruns / production / official / holdout path markers).
- Generates fresh unique campaign_id, session run_id, and disposable workspace (exist_ok=False).
- Rejects existing or unauthorized campaign destinations and non-synthetic tracking URIs.
- Acquires an atomic OS-level exclusive lock (O_CREAT | O_EXCL); never auto-takes over stale locks.
- Refuses release when lock ownership metadata does not match the acquiring owner_id.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid

_FORBIDDEN_PATH_TOKENS = (
    "ckd-agent-loop",
    "mlruns",
    "production",
    "official_eval",
    "restricted_eval",
    "holdout",
    "patient",
    "final_deliverables_v4_r2",
    "final_deliverables_v6",
)


class SyntheticIsolationError(RuntimeError):
    """Raised when synthetic workspace isolation or exclusive ownership cannot be guaranteed."""


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = path.lstat()
        if getattr(st, "st_file_attributes", 0) & 0x0400:  # Windows FILE_ATTRIBUTE_REPARSE_POINT
            return True
    except OSError:
        return False
    return False


def validate_trusted_synthetic_root(approved_root: Path | str) -> Path:
    """Validate that approved_root is an absolute, non-reparse, non-protected directory root."""
    raw = Path(approved_root)
    if not raw.is_absolute():
        raise SyntheticIsolationError(f"Trusted synthetic root must be absolute: {raw}")
    if _is_reparse_or_symlink(raw):
        raise SyntheticIsolationError(f"Trusted synthetic root cannot be a symlink/reparse point: {raw}")
    resolved = raw.resolve()
    low = str(resolved).lower()
    for tok in _FORBIDDEN_PATH_TOKENS:
        if tok in low:
            raise SyntheticIsolationError(
                f"Trusted synthetic root {resolved} contains forbidden protected token {tok!r}"
            )
    return resolved


def validate_synthetic_destination(workspace: Path | str, *, approved_root: Path | str) -> Path:
    """Require workspace to live strictly inside the validated trusted synthetic root."""
    root = validate_trusted_synthetic_root(approved_root)
    raw = Path(workspace)
    if not raw.is_absolute():
        raise SyntheticIsolationError(f"Campaign workspace must be absolute: {raw}")
    cur = raw
    while cur != cur.parent:
        if cur.exists() and _is_reparse_or_symlink(cur):
            raise SyntheticIsolationError(f"Path contains symlink/reparse point: {cur}")
        if cur == root:
            break
        cur = cur.parent
    resolved = raw.resolve()
    if resolved == root:
        raise SyntheticIsolationError("Campaign workspace cannot be the approved root itself")
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise SyntheticIsolationError(
            f"Workspace {resolved} escapes approved synthetic root {root}"
        ) from exc
    low = str(resolved).lower()
    for tok in _FORBIDDEN_PATH_TOKENS:
        if tok in low:
            raise SyntheticIsolationError(
                f"Campaign workspace {resolved} contains forbidden protected token {tok!r}"
            )
    return resolved


def validate_synthetic_tracking_uri(tracking_uri: str, *, workspace: Path) -> str:
    """Allow only local SQLite tracking URIs strictly contained inside workspace; zero fallback."""
    uri = (tracking_uri or "").strip()
    if not uri.startswith("sqlite:///"):
        raise SyntheticIsolationError(f"Rejected non-local/non-sqlite tracking URI: {uri!r}")
    db_path = Path(uri[len("sqlite:///"):]).resolve()
    ws_resolved = workspace.resolve()
    try:
        db_path.relative_to(ws_resolved)
    except ValueError as exc:
        raise SyntheticIsolationError(
            f"Tracking DB {db_path} escapes synthetic workspace {ws_resolved}"
        ) from exc
    low = str(db_path).lower()
    for tok in _FORBIDDEN_PATH_TOKENS:
        if tok in low:
            raise SyntheticIsolationError(
                f"Tracking DB path contains forbidden protected token {tok!r}: {db_path}"
            )
    if db_path.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise SyntheticIsolationError(f"Tracking DB must use sqlite suffix: {db_path}")
    return uri


@dataclass(frozen=True)
class FreshSyntheticCampaignContext:
    approved_root: Path
    workspace: Path
    campaign_id: str
    run_id: str
    experiment_namespace: str
    owner_id: str


def create_fresh_synthetic_campaign_workspace(
    approved_root: Path | str,
    *,
    prefix: str = "m2-a34-synth",
    explicit_destination: Path | str | None = None,
) -> FreshSyntheticCampaignContext:
    """Create a brand-new unique synthetic workspace; fail closed if destination already exists."""
    root = validate_trusted_synthetic_root(approved_root)
    root.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%Sz").lower()
    campaign_id = f"camp-{prefix}-{stamp}-{token}".lower()
    run_id = f"run-{prefix}-{token}".lower()
    namespace = f"ckd-agent-synthetic-{prefix}-{token}".lower()
    owner_id = f"owner-{os.getpid()}-{token}"
    dest = Path(explicit_destination) if explicit_destination is not None else (root / campaign_id)
    ws = validate_synthetic_destination(dest, approved_root=root)
    try:
        ws.mkdir(parents=False, exist_ok=False)
    except FileExistsError as exc:
        raise SyntheticIsolationError(
            f"Refusing to reuse existing campaign destination: {ws}"
        ) from exc
    except FileNotFoundError as exc:
        raise SyntheticIsolationError(
            f"Parent directory missing for destination {ws}; refusing implicit creation"
        ) from exc
    marker = {
        "execution_scope": "synthetic_mock",
        "synthetic_only": True,
        "campaign_id": campaign_id,
        "run_id": run_id,
        "experiment_namespace": namespace,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    (ws / ".synthetic_campaign_marker.json").write_text(json.dumps(marker, indent=2), encoding="utf-8")
    return FreshSyntheticCampaignContext(
        approved_root=root,
        workspace=ws,
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_namespace=namespace,
        owner_id=owner_id,
    )


class SyntheticExecutionLock:
    """Atomic OS-level exclusive guard (O_CREAT | O_EXCL); fail closed on ambiguity."""

    def __init__(self, workspace: Path | str, *, owner_id: str, approved_root: Path | str) -> None:
        if not owner_id or not owner_id.strip():
            raise SyntheticIsolationError("owner_id must be a non-empty string")
        self.approved_root = validate_trusted_synthetic_root(approved_root)
        self.workspace = validate_synthetic_destination(workspace, approved_root=self.approved_root)
        self.owner_id = owner_id.strip()
        self.lock_path = self.workspace / ".synthetic_execution.lock"
        self._acquired = False

    def acquire(self) -> None:
        self.workspace.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "owner_id": self.owner_id,
            "pid": os.getpid(),
            "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
            "execution_scope": "synthetic_mock",
        }, sort_keys=True)
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            existing_info = "unreadable"
            try:
                existing_info = self.lock_path.read_text(encoding="utf-8")
            except OSError:
                pass
            raise SyntheticIsolationError(
                f"Exclusive synthetic lock already held at {self.lock_path} (fail-closed, no automatic takeover). Holder={existing_info}"
            ) from exc
        try:
            os.write(fd, payload.encode("utf-8"))
        finally:
            os.close(fd)
        self._acquired = True

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            if not self.lock_path.exists():
                raise SyntheticIsolationError("Lock file vanished unexpectedly before release")
            data = json.loads(self.lock_path.read_text(encoding="utf-8"))
            if data.get("owner_id") != self.owner_id:
                raise SyntheticIsolationError(
                    f"Lock ownership mismatch on release (expected {self.owner_id!r}, got {data.get('owner_id')!r}); refusing removal"
                )
            self.lock_path.unlink()
        finally:
            self._acquired = False

    def __enter__(self) -> "SyntheticExecutionLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
