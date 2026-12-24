"""Security tests for hardened artifact integrity, strict SHA-256, and path safety (M3-A17.1)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from judge_foundation.artifact_integrity import (
    FILE_ATTRIBUTE_REPARSE_POINT,
    TrustedArtifactMetadata,
    is_link_or_reparse_point,
    read_bounded_file_snapshot,
    resolve_contained_path,
    validate_safe_relative_path,
    validate_sha256_hex,
    verify_synthetic_file_identity,
    verify_synthetic_manifest,
)
from judge_foundation.errors import (
    FoundationErrorCode,
    FoundationIntegrityError,
    FoundationPathError,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def test_valid_file_and_manifest_verification(tmp_path: Path) -> None:
    root = tmp_path / "syn_root"
    (root / "sub").mkdir(parents=True)
    b1 = b"harmless synthetic binary payload\n"
    b2 = b'{"synthetic": true}\n'
    (root / "sub" / "model_meta.bin").write_bytes(b1)
    (root / "info.json").write_bytes(b2)

    m1 = TrustedArtifactMetadata("sub/model_meta.bin", _sha256(b1), len(b1))
    m2 = TrustedArtifactMetadata("info.json", _sha256(b2), len(b2))

    res = verify_synthetic_file_identity(root, m1)
    assert res.integrity_verified is True
    assert res.origin_authenticated is False
    assert res.deserialization_authorized is False

    manifest_res = verify_synthetic_manifest(root, [m1, m2])
    assert len(manifest_res) == 2


def test_wrong_digest_size_missing_unexpected_oversized_and_replacement(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    payload = b"abc123"
    fp = root / "artifact.txt"
    fp.write_bytes(payload)

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_file_identity(
            root, TrustedArtifactMetadata("artifact.txt", "0" * 64, len(payload))
        )

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_file_identity(
            root, TrustedArtifactMetadata("artifact.txt", _sha256(payload), len(payload) + 1)
        )

    for bad_hex in ("0" * 63, "A" * 64, "z" * 64):
        with pytest.raises(FoundationIntegrityError):
            validate_sha256_hex(bad_hex)

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_file_identity(
            root,
            TrustedArtifactMetadata("artifact.txt", _sha256(payload), len(payload)),
            max_size_bytes=3,
        )

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_file_identity(
            root, TrustedArtifactMetadata("missing.bin", _sha256(payload), len(payload))
        )

    (root / "extra.txt").write_bytes(b"unmanifested")
    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_manifest(
            root, [TrustedArtifactMetadata("artifact.txt", _sha256(payload), len(payload))]
        )
    (root / "extra.txt").unlink()

    fp.write_bytes(b"XYZ999")
    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_file_identity(
            root, TrustedArtifactMetadata("artifact.txt", _sha256(payload), len(payload))
        )


def test_manifest_duplicates_and_case_collisions(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    b = b"hello"
    (root / "data.bin").write_bytes(b)
    h = _sha256(b)

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_manifest(
            root,
            [TrustedArtifactMetadata("data.bin", h, len(b)), TrustedArtifactMetadata("data.bin", h, len(b))],
        )

    with pytest.raises(FoundationIntegrityError):
        verify_synthetic_manifest(
            root,
            [TrustedArtifactMetadata("data.bin", h, len(b)), TrustedArtifactMetadata("Data.bin", h, len(b))],
        )


@pytest.mark.parametrize(
    "unsafe_path",
    [
        "",
        "/etc/passwd",
        "../escape.txt",
        "a/../b.txt",
        "a/./b.txt",
        "C:\\temp\\file.txt",
        "C:/temp/file.txt",
        "\\\\server\\share\\file.txt",
        "a\\b.txt",
        "file:///C:/temp/x",
        "a//b.txt",
        "a/b/",
        "bad\x00.txt",
        "con",
        "dir/PRN.txt",
        "dir/lpt1.bin",
        "trailing_space /x.txt",
        "dir/trailing_dot.",
        # M3-A17.1 A17-F02 additions:
        "C:relative.txt",
        "C:/absolute.txt",
        "file:example.txt",
        "https:example.txt",
        "sample.txt:stream",
        "folder/sample.txt:stream",
        r"\\?\C:\temp\ext.txt",
        "CON.txt",
        "NUL.json",
        "COM1.bin",
        "LPT1.txt",
        "folder/sample%20encoded.txt",
        "folder/caf\u00e9.txt",
    ],
)
def test_path_safety_rejects_unsafe_relative_paths(unsafe_path: str) -> None:
    with pytest.raises(FoundationPathError) as exc_info:
        validate_safe_relative_path(unsafe_path)
    assert exc_info.value.code == FoundationErrorCode.JF_PATH_SAFETY_FAILURE


@pytest.mark.parametrize(
    "bad_digest",
    [
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        " " + "a" * 63,
        "a" * 64 + " ",
        "a" * 64 + "\n",
        "a" * 64 + "\r",
        "a" * 32 + "\n" + "a" * 31,
        "\u00e9" + "a" * 63,
        12345,
        None,
    ],
)
def test_a17_f03_strict_sha256_syntax(bad_digest: object) -> None:
    with pytest.raises(FoundationIntegrityError) as exc_info:
        validate_sha256_hex(bad_digest)
    assert exc_info.value.code == FoundationErrorCode.JF_INTEGRITY_FAILURE


def test_a17_f03_accepts_exact_64_lowercase_hex() -> None:
    d = "0123456789abcdef" * 4
    assert validate_sha256_hex(d) == d


def test_a17_f02_simulated_fail_closed_lstat_and_fd_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    p = tmp_path / "sample.bin"
    p.write_bytes(b"hello")

    # 1. os.lstat() permission error fails closed
    def perm_err(_path: object) -> object:
        raise PermissionError("simulated denied")

    monkeypatch.setattr(os, "lstat", perm_err)
    with pytest.raises(FoundationPathError):
        is_link_or_reparse_point(p)

    # 2. Missing file fails closed as FoundationIntegrityError
    def missing_err(_path: object) -> object:
        raise FileNotFoundError("simulated missing")

    monkeypatch.setattr(os, "lstat", missing_err)
    with pytest.raises(FoundationIntegrityError):
        is_link_or_reparse_point(p)

    # 3. Unexpected OSError fails closed
    def os_err(_path: object) -> object:
        raise OSError("simulated io error")

    monkeypatch.setattr(os, "lstat", os_err)
    with pytest.raises(FoundationPathError):
        is_link_or_reparse_point(p)

    # 4. Symlink mode
    monkeypatch.setattr(os, "lstat", lambda _p: SimpleNamespace(st_mode=0o120777, st_file_attributes=0))
    assert is_link_or_reparse_point(p) is True

    # 5. Reparse attribute
    monkeypatch.setattr(os, "lstat", lambda _p: SimpleNamespace(st_mode=0o100644, st_file_attributes=FILE_ATTRIBUTE_REPARSE_POINT))
    assert is_link_or_reparse_point(p) is True

    # 6. Unsupported file type (FIFO) rejected
    monkeypatch.setattr(os, "lstat", lambda _p: SimpleNamespace(st_mode=0o010644, st_file_attributes=0))
    with pytest.raises(FoundationPathError):
        is_link_or_reparse_point(p)

    # 7. Detectable file identity swap during bounded read
    monkeypatch.undo()
    real_fstat = os.fstat

    def swapped_fstat(fd: int) -> SimpleNamespace:
        real = real_fstat(fd)
        return SimpleNamespace(st_mode=real.st_mode, st_dev=real.st_dev, st_ino=real.st_ino + 99999, st_size=real.st_size)

    monkeypatch.setattr(os, "fstat", swapped_fstat)
    with pytest.raises(FoundationIntegrityError):
        read_bounded_file_snapshot(p)


def test_symlink_escape_rejected_if_platform_permits_symlink(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret_target = outside / "outside.txt"
    secret_target.write_bytes(b"outside")

    root = tmp_path / "root"
    root.mkdir()
    link_path = root / "escape.txt"
    try:
        link_path.symlink_to(secret_target)
    except OSError as exc:
        pytest.skip(f"Platform symlink creation not permitted without elevation/DevMode: {exc}")

    with pytest.raises(FoundationPathError):
        resolve_contained_path(root, "escape.txt")
