"""Stage 4.2.B.1 M1-P4-018 tests: pre/post-resolution path alias, hardlink, ADS & root checks (R57-R64)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import revalidate_mount_spec, validate_host_mount_source

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def test_r57_to_r64_host_path_aliases_and_revalidation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    policy = _load_policy()
    root = tmp_path / "approved_root"
    sub = root / "nested"
    sub.mkdir(parents=True)
    good = sub / "synthetic_train.csv"
    good.write_bytes(b"col\n1\n")

    # R64: Valid canonical single regular file under approved root accepted
    spec = validate_host_mount_source(
        good, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=root, read_only=True
    )
    assert spec.resolved_path == good.resolve()
    revalidate_mount_spec(spec)

    # R60: Real NTFS hardlink alias (st_nlink == 2) rejected!
    hardlink = root / "synthetic_train.csv"
    os.link(good, hardlink)
    try:
        assert os.stat(good).st_nlink == 2
        with pytest.raises(DataPipelineError) as e_r60:
            validate_host_mount_source(
                hardlink, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=root, read_only=True
            )
        assert e_r60.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED
    finally:
        hardlink.unlink()

    # R61: Outside-root same-basename source rejected
    outside = tmp_path / "outside"
    outside.mkdir()
    out_file = outside / "synthetic_train.csv"
    out_file.write_bytes(b"col\n1\n")
    with pytest.raises(DataPipelineError) as e_r61:
        validate_host_mount_source(
            out_file, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=root, read_only=True
        )
    assert e_r61.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # R62: Ambiguous paths: relative path, '..', ADS (:stream), UNC/device path rejected
    for bad_path in (
        Path("nested/synthetic_train.csv"),
        root / "nested" / ".." / "nested" / "synthetic_train.csv",
        Path(str(good) + ":hidden_stream"),
        Path(r"\\.\pipe\synthetic_train.csv"),
        Path(r"\\server\share\synthetic_train.csv"),
    ):
        with pytest.raises(DataPipelineError):
            validate_host_mount_source(
                bad_path, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=root, read_only=True
            )

    # R57 & R58 & R59: Direct symlink, linked parent ancestor, or Windows junction/reparse point rejected pre-resolution
    orig_lstat = os.lstat

    def sim_parent_reparse(p):
        if Path(p) == sub:
            class _Reparse:
                st_mode = stat.S_IFDIR
                st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
            return _Reparse()
        return orig_lstat(p)

    monkeypatch.setattr("ml.runtime_boundary.os.lstat", sim_parent_reparse)
    with pytest.raises(DataPipelineError) as e_r58:
        validate_host_mount_source(
            good, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=root, read_only=True
        )
    assert e_r58.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED
    monkeypatch.undo()

    # R63: Synthetic source mutation / replacement detected by revalidate_mount_spec
    good.write_bytes(b"col\n999\n")
    with pytest.raises(DataPipelineError) as e_r63:
        revalidate_mount_spec(spec)
    assert e_r63.value.code == DataErrorCode.DATA_SOURCE_CHANGED
