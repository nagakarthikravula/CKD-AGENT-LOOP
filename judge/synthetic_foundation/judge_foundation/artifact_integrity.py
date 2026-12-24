"""Hardened synthetic artifact integrity, canonical path validation, and fail-closed fs checks (M3-A17.1).

Corrects A17-F02 (strict canonical path rules rejecting ADS/colons/schemes, fail-closed lstat,
FD-based bounded snapshot reads with pre/post identity check) and A17-F03 (strict fullmatch SHA-256).
Explicitly distinguishes byte-level integrity from producer origin authentication
and safe deserialization. Never loads or deserializes model artifacts.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from judge_foundation.errors import FoundationIntegrityError, FoundationPathError

# Strict full-string 64 lowercase ASCII hex digits (A17-F03: fullmatch avoids trailing-\n bug of $)
SHA256_HEX_RE = re.compile(r"\A[a-f0-9]{64}\Z")
CANONICAL_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
CONTROL_OR_WHITESPACE_RE = re.compile(r"[\x00-\x1f\x7f]")
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

WINDOWS_RESERVED_DEVICE_STEMS: frozenset[str] = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


@dataclass(frozen=True)
class TrustedArtifactMetadata:
    """Expected synthetic metadata supplied independently by a trusted authority."""

    relative_path: str
    expected_sha256: str
    expected_size_bytes: int
    trusted_source_tag: str = "synthetic_trusted_manifest"


@dataclass(frozen=True)
class ArtifactVerificationResult:
    """Verification outcome explicitly separating integrity from origin and deserialization."""

    relative_path: str
    verified_size_bytes: int
    computed_sha256: str
    integrity_verified: bool
    origin_authenticated: bool
    deserialization_authorized: bool
    toctou_note: str


def is_link_or_reparse_point(path: Path) -> bool:
    """Inspect path via os.lstat() fail-closed; never return False when lstat fails."""
    try:
        st = os.lstat(path)
    except FileNotFoundError as exc:
        raise FoundationIntegrityError(
            "Filesystem path component missing during link/reparse inspection",
            field_id="path",
        ) from exc
    except PermissionError as exc:
        raise FoundationPathError(
            "Permission denied during filesystem link/reparse inspection",
            field_id="path",
        ) from exc
    except OSError as exc:
        raise FoundationPathError(
            f"Filesystem inspection failed ({type(exc).__name__})",
            field_id="path",
        ) from exc

    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise FoundationPathError(
            "Unsupported special filesystem entry type detected",
            field_id="path",
        )
    return False


def validate_sha256_hex(digest: Any, *, field_id: str = "expected_sha256") -> str:
    """Validate strict lowercase 64-character ASCII SHA-256 hex string via fullmatch."""
    if type(digest) is not str or not digest.isascii() or SHA256_HEX_RE.fullmatch(digest) is None:
        raise FoundationIntegrityError(
            "Malformed SHA-256 digest syntax (expected exactly 64 lowercase ASCII hex chars)",
            field_id=field_id,
        )
    return digest


def validate_safe_relative_path(rel_path: Any, *, field_id: str = "relative_path") -> str:
    """Enforce conservative canonical ASCII relative POSIX path rules (A17-F02).

    Rejects Windows ADS/colons, schemes, drive letters, UNC/extended namespaces,
    percent-encoding, non-ASCII ambiguity, backslashes, traversal, reserved Windows
    device names (with or without extensions), trailing dots/spaces, and control chars.
    """
    if type(rel_path) is not str or not rel_path:
        raise FoundationPathError("Relative path must be a non-empty string", field_id=field_id)
    if not rel_path.isascii():
        raise FoundationPathError("Non-ASCII characters are prohibited in canonical relative path", field_id=field_id)
    if "\x00" in rel_path or CONTROL_OR_WHITESPACE_RE.search(rel_path):
        raise FoundationPathError("Null byte or control character prohibited in path", field_id=field_id)
    if "\\" in rel_path or rel_path.startswith("/") or rel_path.endswith("/"):
        raise FoundationPathError("Path must be relative POSIX without backslashes or leading/trailing slashes", field_id=field_id)
    if ":" in rel_path or "%" in rel_path or "//" in rel_path:
        raise FoundationPathError("Colons (drives/schemes/ADS), percent-encoding, and empty segments are prohibited", field_id=field_id)

    segments = rel_path.split("/")
    for seg in segments:
        if seg in ("", ".", ".."):
            raise FoundationPathError("Empty path segment or traversal ('.', '..') is prohibited", field_id=field_id)
        if seg != seg.strip() or seg.endswith("."):
            raise FoundationPathError("Leading/trailing spaces or trailing dots prohibited in path segments", field_id=field_id)
        if CANONICAL_SEGMENT_RE.fullmatch(seg) is None:
            raise FoundationPathError("Path segment violates conservative canonical ASCII path grammar", field_id=field_id)
        stem = seg.split(".")[0].casefold()
        if stem in WINDOWS_RESERVED_DEVICE_STEMS:
            raise FoundationPathError("Windows reserved device name prohibited in path segment", field_id=field_id)
    return rel_path


def resolve_contained_path(root: Path, rel_path: str) -> Path:
    """Safely resolve a canonical relative path inside root with fail-closed component inspection."""
    validate_safe_relative_path(rel_path)
    if is_link_or_reparse_point(root):
        raise FoundationPathError("Configured synthetic root must not be a symlink or reparse point", field_id="root")
    if not root.is_dir():
        raise FoundationPathError("Configured synthetic root must be a directory", field_id="root")

    resolved_root = root.resolve()
    cur = resolved_root
    for seg in rel_path.split("/"):
        cur = cur / seg
        if is_link_or_reparse_point(cur):
            raise FoundationPathError(f"Symlink or reparse point encountered at segment '{seg}'", field_id="relative_path")

    resolved_target = cur.resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise FoundationPathError("Resolved target escapes configured synthetic root", field_id="relative_path") from exc
    if resolved_target == resolved_root:
        raise FoundationPathError("Resolved target cannot equal root directory itself", field_id="relative_path")
    return resolved_target


def read_bounded_file_snapshot(
    path: Path,
    *,
    max_size_bytes: int = 10 * 1024 * 1024,
) -> tuple[bytes, int, str]:
    """Read bounded regular file via FD with pre/post identity check and size/digest verification."""
    if isinstance(max_size_bytes, bool) or not isinstance(max_size_bytes, int) or max_size_bytes < 0:
        raise FoundationIntegrityError("max_size_bytes must be a non-negative integer", field_id="max_size_bytes")
    if is_link_or_reparse_point(path):
        raise FoundationPathError("Refusing symlink or reparse point target", field_id="path")

    try:
        pre_lstat = os.lstat(path)
    except OSError as exc:
        raise FoundationPathError(f"Pre-open inspection failed ({type(exc).__name__})", field_id="path") from exc
    if not stat.S_ISREG(pre_lstat.st_mode):
        raise FoundationIntegrityError("Target path is not a regular file", field_id="path")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags | nofollow)
    except PermissionError as exc:
        raise FoundationPathError("Permission denied opening target file descriptor", field_id="path") from exc
    except OSError as exc:
        raise FoundationIntegrityError(f"Failed opening file descriptor ({type(exc).__name__})", field_id="path") from exc

    try:
        pre_fd_stat = os.fstat(fd)
        if not stat.S_ISREG(pre_fd_stat.st_mode):
            raise FoundationIntegrityError("Opened descriptor is not a regular file", field_id="path")
        if (pre_lstat.st_dev, pre_lstat.st_ino) != (pre_fd_stat.st_dev, pre_fd_stat.st_ino):
            raise FoundationIntegrityError("File identity changed between lstat and open", field_id="path")

        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(max_size_bytes + 1)

        if len(data) > max_size_bytes:
            raise FoundationIntegrityError(
                f"File exceeds maximum allowed size of {max_size_bytes} bytes",
                field_id="max_size_bytes",
            )

        post_fd_stat = os.fstat(fd)
        try:
            post_lstat = os.lstat(path)
        except OSError as exc:
            raise FoundationIntegrityError(f"Post-read inspection failed ({type(exc).__name__})", field_id="path") from exc

        if (
            (post_fd_stat.st_dev, post_fd_stat.st_ino, post_fd_stat.st_size)
            != (pre_fd_stat.st_dev, pre_fd_stat.st_ino, len(data))
            or (post_lstat.st_dev, post_lstat.st_ino) != (pre_fd_stat.st_dev, pre_fd_stat.st_ino)
        ):
            raise FoundationIntegrityError("Detectable file identity or size mutation during bounded read", field_id="path")
    finally:
        os.close(fd)

    digest = hashlib.sha256(data).hexdigest().lower()
    return data, len(data), digest


def verify_synthetic_file_identity(
    root: Path,
    trusted_meta: TrustedArtifactMetadata,
    *,
    max_size_bytes: int = 10 * 1024 * 1024,
) -> ArtifactVerificationResult:
    """Verify synthetic file size and SHA-256 on bounded FD snapshot against trusted metadata."""
    if not isinstance(trusted_meta, TrustedArtifactMetadata) or not trusted_meta.trusted_source_tag:
        raise FoundationIntegrityError("TrustedArtifactMetadata with trusted_source_tag is required", field_id="trusted_meta")
    if isinstance(trusted_meta.expected_size_bytes, bool) or not isinstance(trusted_meta.expected_size_bytes, int) or trusted_meta.expected_size_bytes < 0:
        raise FoundationIntegrityError("expected_size_bytes must be non-negative int", field_id="expected_size_bytes")
    expected_sha = validate_sha256_hex(trusted_meta.expected_sha256)

    target = resolve_contained_path(root, trusted_meta.relative_path)
    _, actual_size, actual_sha = read_bounded_file_snapshot(target, max_size_bytes=max_size_bytes)

    if actual_size != trusted_meta.expected_size_bytes:
        raise FoundationIntegrityError(
            f"Byte size mismatch for '{trusted_meta.relative_path}': actual={actual_size}, expected={trusted_meta.expected_size_bytes}",
            field_id="expected_size_bytes",
        )
    if actual_sha != expected_sha:
        raise FoundationIntegrityError(
            f"SHA-256 digest mismatch for '{trusted_meta.relative_path}'",
            field_id="expected_sha256",
        )

    return ArtifactVerificationResult(
        relative_path=trusted_meta.relative_path,
        verified_size_bytes=actual_size,
        computed_sha256=actual_sha,
        integrity_verified=True,
        origin_authenticated=False,
        deserialization_authorized=False,
        toctou_note="Verified via bounded file-descriptor snapshot with pre/post lstat-fstat identity checks; external post-verification TOCTOU outside OS locking remains.",
    )


def verify_synthetic_manifest(
    root: Path,
    trusted_entries: list[TrustedArtifactMetadata] | tuple[TrustedArtifactMetadata, ...],
    *,
    max_size_bytes: int = 10 * 1024 * 1024,
    reject_unexpected_files: bool = True,
) -> list[ArtifactVerificationResult]:
    """Verify manifest completeness (duplicates, case collisions, missing, unexpected, hashes)."""
    if is_link_or_reparse_point(root):
        raise FoundationPathError("Configured root is an unsafe link/reparse point", field_id="root")
    if not root.is_dir():
        raise FoundationPathError("Configured synthetic root must be a directory", field_id="root")

    seen_exact: set[str] = set()
    seen_casefold: dict[str, str] = {}
    results: list[ArtifactVerificationResult] = []

    for entry in trusted_entries:
        rel = validate_safe_relative_path(entry.relative_path)
        if rel in seen_exact:
            raise FoundationIntegrityError(f"Duplicate manifest entry: '{rel}'", field_id="manifest")
        seen_exact.add(rel)
        low = rel.casefold()
        if low in seen_casefold:
            raise FoundationIntegrityError(
                f"Case-insensitive path collision in manifest: '{rel}' vs '{seen_casefold[low]}'",
                field_id="manifest",
            )
        seen_casefold[low] = rel
        results.append(verify_synthetic_file_identity(root, entry, max_size_bytes=max_size_bytes))

    if reject_unexpected_files:
        actual_files: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            cur = Path(dirpath)
            kept = []
            for d in sorted(dirnames):
                dp = cur / d
                if is_link_or_reparse_point(dp):
                    raise FoundationPathError(f"Unsafe symlink/reparse directory inside root: '{d}'", field_id="root")
                kept.append(d)
            dirnames[:] = kept
            for fn in sorted(filenames):
                fp = cur / fn
                if is_link_or_reparse_point(fp):
                    raise FoundationPathError(f"Unsafe symlink/reparse file inside root: '{fn}'", field_id="root")
                actual_files.append(fp.relative_to(root).as_posix())

        unexpected = sorted(set(actual_files) - seen_exact)
        if unexpected:
            raise FoundationIntegrityError(
                f"Unexpected unmanifested file(s) found inside synthetic root (count={len(unexpected)})",
                field_id="manifest",
            )

    return results
