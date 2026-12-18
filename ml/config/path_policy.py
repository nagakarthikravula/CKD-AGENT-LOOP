"""Configuration-level development path safeguards (Phase 3 defense-in-depth).

Important: Configuration path validation is application-level defense in depth,
NOT an operating-system security boundary. Residual limitations (TOCTOU races,
hard links, shared OS user permissions, and runtime authorization) remain and
must be addressed with Phase 4 data access and Phase 8 trusted runtime controls.
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from ml.config.errors import ConfigErrorCode, ConfigurationError

AUTHORIZED_DEV_DATASET_RELPATH = "data/datasets/train.csv"
AUTHORIZED_ARTIFACT_ROOT_NAMESPACE = "artifacts"
PROTECTED_PROJECT_NAMESPACES: tuple[str, ...] = (
    "data",
    "ml",
    "tests",
    "docs",
    "scripts",
    "reports",
    "configs",
    "shared",
    "restricted",
    "final_test",
    "judge",
    "mlruns",
    "mlartifacts",
    ".git",
    ".venv",
    "venv",
    "env",
)

_WINDOWS_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_PROHIBITED_DATASET_NAMES: frozenset[str] = frozenset(
    {
        "validation.csv",
        "validation_optional_targets.csv",
        "train_optional_targets.csv",
        "final_test.csv",
        "restricted.csv",
        "judge_eval.csv",
    }
)
_PROHIBITED_PATH_SEGMENTS: frozenset[str] = frozenset(
    {
        "restricted",
        "final_test",
        "judge",
        "official_validation",
    }
)


def _check_raw_relative_path_syntax(raw_path: str, *, field_name: str) -> list[str]:
    """Validate raw relative path string before OS normalization and return segments."""
    if not isinstance(raw_path, str) or not raw_path:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must be a non-empty relative path string.",
            safe_context={"field": field_name},
        )

    # Reject NUL bytes and ASCII control characters (0x00..0x1f, 0x7f)
    if "\x00" in raw_path or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} contains null bytes or control characters.",
            safe_context={"field": field_name},
        )

    # Reject Windows device paths, UNC paths, leading slashes, drive prefixes, ADS colons
    if raw_path.startswith(("\\\\", "//", "\\", "/")):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must be a relative path (UNC, device, and rooted paths are prohibited).",
            safe_context={"field": field_name},
        )
    if _WINDOWS_DRIVE_PREFIX_RE.match(raw_path):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must not contain a Windows drive prefix or drive-relative path.",
            safe_context={"field": field_name},
        )
    if ":" in raw_path:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} contains prohibited colon/alternate-data-stream syntax.",
            safe_context={"field": field_name},
        )
    if "\\" in raw_path:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must use forward slashes ('/'); backslashes are prohibited.",
            safe_context={"field": field_name},
        )

    # Also check both PurePosixPath and PureWindowsPath interpretations
    if PurePosixPath(raw_path).is_absolute() or PureWindowsPath(raw_path).is_absolute():
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must be strictly relative.",
            safe_context={"field": field_name},
        )

    if raw_path != raw_path.strip():
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must not have leading or trailing whitespace.",
            safe_context={"field": field_name},
        )

    parts = raw_path.split("/")
    for part in parts:
        if part == "" or part == "." or part == "..":
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_ESCAPE
                if part == ".."
                else ConfigErrorCode.CONFIG_PATH_INVALID,
                f"{field_name} contains empty, '.', or '..' traversal segment.",
                safe_context={"field": field_name},
            )
        if part.endswith((".", " ")):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_INVALID,
                f"{field_name} contains unsafe Windows trailing period or space in segment.",
                safe_context={"field": field_name},
            )
        stem = part.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_INVALID,
                f"{field_name} contains reserved Windows device identifier.",
                safe_context={"field": field_name, "segment": part},
            )
    return parts


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect symlinks and Windows junctions/reparse points where supported."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            return True
    if os.name == "nt":
        try:
            st = os.lstat(path)
            # FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
            file_attrs = getattr(st, "st_file_attributes", 0)
            if file_attrs & 0x0400:
                return True
        except FileNotFoundError:
            return False
        except OSError:
            return True
    return False


def _validate_ancestor_chain_no_reparse(root: Path, relative_parts: list[str]) -> Path:
    """Walk each ancestor from root toward target without creating directories."""
    current = root
    for part in relative_parts:
        current = current / part
        if current.exists() or current.is_symlink():
            if _is_reparse_or_symlink(current):
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_PATH_ESCAPE,
                    "Symlink, junction, or reparse-point traversal is prohibited.",
                    safe_context={"segment": part},
                )
    return current


def _verify_containment(resolved_target: Path, resolved_root: Path, *, field_name: str) -> None:
    """Enforce canonical containment inside resolved_root (no prefix-confusion)."""
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_ESCAPE,
            f"{field_name} escapes the authorized root directory.",
            safe_context={"field": field_name},
        ) from exc
    if resolved_target == resolved_root:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"{field_name} must point inside the authorized root, not the root itself.",
            safe_context={"field": field_name},
        )


def _verify_case_exact_on_disk(root: Path, relative_parts: list[str], *, field_name: str) -> None:
    """Detect case-insensitive collisions on case-insensitive filesystems (e.g., Windows NTFS)."""
    current = root
    for part in relative_parts:
        if not current.is_dir():
            break
        try:
            entries = [entry.name for entry in current.iterdir()]
        except OSError:
            break
        exact_match = part in entries
        if not exact_match:
            ci_matches = [name for name in entries if name.lower() == part.lower()]
            if ci_matches:
                raise ConfigurationError(
                    ConfigErrorCode.CONFIG_PATH_INVALID,
                    f"{field_name} has a case-insensitive filename collision with existing entry.",
                    safe_context={"field": field_name, "expected": part},
                )
            break
        current = current / part


def validate_authorized_relative_subpath(
    raw_path: str,
    *,
    root_dir: Path,
    field_name: str,
    must_exist: bool = False,
) -> Path:
    """Validate and resolve a safe relative subpath inside root_dir without creating files."""
    if not isinstance(root_dir, Path):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            "root_dir must be a pathlib.Path instance.",
            safe_context={"field": field_name},
        )
    if _is_reparse_or_symlink(root_dir):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_ESCAPE,
            "Authorized root directory must not be a symlink or reparse point.",
            safe_context={"field": field_name},
        )
    parts = _check_raw_relative_path_syntax(raw_path, field_name=field_name)
    resolved_root = root_dir.resolve(strict=False)
    candidate = _validate_ancestor_chain_no_reparse(resolved_root, parts)
    _verify_case_exact_on_disk(resolved_root, parts, field_name=field_name)
    resolved_target = candidate.resolve(strict=False)
    _verify_containment(resolved_target, resolved_root, field_name=field_name)

    if must_exist and not resolved_target.is_file():
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_FILE_NOT_FOUND,
            f"Authorized file for {field_name} does not exist at expected relative location.",
            safe_context={"field": field_name, "relative_path": raw_path},
        )
    return resolved_target


def resolve_development_dataset_path(
    raw_dataset_path: str,
    *,
    project_root: Path,
    must_exist: bool = False,
) -> Path:
    """Resolve and validate the sole authorized V2 development dataset path.

    Rejects validation paths, restricted paths, optional target paths, arbitrary
    filename overrides, traversal, UNC/device/drive-relative/ADS syntax,
    symlinks/junctions, case-insensitive collisions, and root escapes.
    Does NOT open or parse the dataset file.
    """
    parts = _check_raw_relative_path_syntax(
        raw_dataset_path, field_name="dataset_identity.development_relative_path"
    )
    lowered_parts = [p.lower() for p in parts]
    if any(seg in _PROHIBITED_PATH_SEGMENTS for seg in lowered_parts):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
            "Prohibited validation or restricted dataset path segment is not allowed in DEVELOPMENT_TRAINING.",
            safe_context={"relative_path": raw_dataset_path},
        )
    if lowered_parts[-1] in _PROHIBITED_DATASET_NAMES:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
            f"Dataset {parts[-1]!r} is prohibited in DEVELOPMENT_TRAINING configuration.",
            safe_context={"relative_path": raw_dataset_path},
        )

    if raw_dataset_path != AUTHORIZED_DEV_DATASET_RELPATH:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
            f"Only authorized development dataset path {AUTHORIZED_DEV_DATASET_RELPATH!r} is permitted.",
            safe_context={"relative_path": raw_dataset_path},
        )

    return validate_authorized_relative_subpath(
        raw_dataset_path,
        root_dir=project_root,
        field_name="dataset_identity.development_relative_path",
        must_exist=must_exist,
    )


def resolve_artifact_root_path(
    raw_artifact_root: str,
    *,
    project_root: Path,
) -> Path:
    """Resolve and validate the development artifact root without creating directories.

    Enforces:
    - Safe relative path syntax (no traversal, UNC/device, ADS, control chars, or reserved names).
    - Strict binding to the authorized `artifacts` namespace (`artifacts` or `artifacts/<subpath>`).
    - Explicit rejection of overlap (ancestor, equal, or descendant) with protected
      dataset, schema, source, test, config, git, and restricted namespaces.
    - Reparse-point/symlink and case-insensitive collision protection.
    """
    parts = _check_raw_relative_path_syntax(
        raw_artifact_root, field_name="artifacts.local_root"
    )
    lowered_parts = [p.lower() for p in parts]

    if lowered_parts[0] in PROTECTED_PROJECT_NAMESPACES or any(
        seg in _PROHIBITED_PATH_SEGMENTS for seg in lowered_parts
    ):
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_ESCAPE,
            f"artifacts.local_root {raw_artifact_root!r} overlaps a protected project or dataset namespace.",
            safe_context={"field": "artifacts.local_root", "relative_path": raw_artifact_root},
        )

    if parts[0] != AUTHORIZED_ARTIFACT_ROOT_NAMESPACE:
        raise ConfigurationError(
            ConfigErrorCode.CONFIG_PATH_INVALID,
            f"artifacts.local_root must reside inside the {AUTHORIZED_ARTIFACT_ROOT_NAMESPACE!r} namespace.",
            safe_context={"field": "artifacts.local_root", "relative_path": raw_artifact_root},
        )

    # Validate syntax/containment/reparse/case-collision on artifacts root itself and target
    resolved_root = project_root.resolve(strict=False)
    resolved_artifacts_ns = validate_authorized_relative_subpath(
        AUTHORIZED_ARTIFACT_ROOT_NAMESPACE,
        root_dir=project_root,
        field_name="artifacts.local_root",
        must_exist=False,
    )
    resolved_target = validate_authorized_relative_subpath(
        raw_artifact_root,
        root_dir=project_root,
        field_name="artifacts.local_root",
        must_exist=False,
    )

    if resolved_target != resolved_artifacts_ns:
        try:
            resolved_target.relative_to(resolved_artifacts_ns)
        except ValueError as exc:
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_ESCAPE,
                "artifacts.local_root escapes the authorized artifacts namespace.",
                safe_context={"field": "artifacts.local_root"},
            ) from exc

    # Explicit ancestor/descendant overlap check against resolved protected namespaces
    for protected_ns in PROTECTED_PROJECT_NAMESPACES:
        protected_path = (resolved_root / protected_ns).resolve(strict=False)
        if (
            resolved_target == protected_path
            or resolved_target.is_relative_to(protected_path)
            or protected_path.is_relative_to(resolved_target)
        ):
            raise ConfigurationError(
                ConfigErrorCode.CONFIG_PATH_ESCAPE,
                f"artifacts.local_root overlaps protected resource {protected_ns!r}.",
                safe_context={"field": "artifacts.local_root", "protected": protected_ns},
            )

    return resolved_target
