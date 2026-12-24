"""Phase 3 tests for development dataset and artifact path policy safeguards."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from ml.config import (
    AUTHORIZED_DEV_DATASET_RELPATH,
    ConfigErrorCode,
    ConfigurationError,
    resolve_development_dataset_path,
    validate_authorized_relative_subpath,
)


def _create_dummy_dev_dataset(root: Path) -> Path:
    target = root / "data" / "datasets" / "train.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("patient_id,landmark_id\n", encoding="utf-8")
    return target


def test_authorized_relative_dataset_path_accepted(tmp_path: Path) -> None:
    expected = _create_dummy_dev_dataset(tmp_path)
    resolved = resolve_development_dataset_path(
        AUTHORIZED_DEV_DATASET_RELPATH,
        project_root=tmp_path,
        must_exist=True,
    )
    assert resolved == expected.resolve()


@pytest.mark.parametrize(
    "bad_path",
    [
        "data/datasets/validation.csv",
        "data/datasets/validation_optional_targets.csv",
        "data/datasets/train_optional_targets.csv",
        "restricted/final_test.csv",
        "data/datasets/other_train.csv",
        "../data/datasets/train.csv",
        "data/datasets/../../train.csv",
        "data\\datasets\\train.csv",
        "data/datasets\\../validation.csv",
        "/data/datasets/train.csv",
        "C:\\CKD_AGENT_LOOP\\data\\datasets\\train.csv",
        "C:data/datasets/train.csv",
        "\\\\server\\share\\train.csv",
        "//server/share/train.csv",
        "\\\\?\\E:\\CKD_AGENT_LOOP\\data\\datasets\\train.csv",
        "data/datasets/train.csv:hidden_ads",
        "data/datasets/train.csv\x00.txt",
        "data/datasets/\x07train.csv",
        "CON/train.csv",
        "data/datasets/NUL.csv",
        "data/datasets/train.csv.",
        " data/datasets/train.csv",
    ],
)
def test_prohibited_and_malformed_dataset_paths_rejected(tmp_path: Path, bad_path: str) -> None:
    with pytest.raises(ConfigurationError) as exc:
        resolve_development_dataset_path(bad_path, project_root=tmp_path, must_exist=False)
    assert exc.value.code in {
        ConfigErrorCode.CONFIG_DATASET_NOT_ALLOWED,
        ConfigErrorCode.CONFIG_PATH_INVALID,
        ConfigErrorCode.CONFIG_PATH_ESCAPE,
    }


def test_prefix_confusion_escape_rejected(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    sibling = tmp_path / "proj_evil"
    root.mkdir()
    sibling.mkdir()
    with pytest.raises(ConfigurationError) as exc:
        validate_authorized_relative_subpath(
            "../proj_evil/artifacts",
            root_dir=root,
            field_name="artifacts.local_root",
        )
    assert exc.value.code == ConfigErrorCode.CONFIG_PATH_ESCAPE


def test_case_insensitive_collision_rejected_when_applicable(tmp_path: Path) -> None:
    # Create 'Artifacts' on disk, then request 'artifacts'
    (tmp_path / "Artifacts").mkdir()
    if (tmp_path / "artifacts").exists():
        # Case-insensitive filesystem (Windows NTFS)
        with pytest.raises(ConfigurationError) as exc:
            validate_authorized_relative_subpath(
                "artifacts",
                root_dir=tmp_path,
                field_name="artifacts.local_root",
            )
        assert exc.value.code == ConfigErrorCode.CONFIG_PATH_INVALID
    else:
        pytest.skip("Case-sensitive filesystem does not trigger NTFS collision.")


def test_symlink_escape_rejected_where_supported(tmp_path: Path) -> None:
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "train.csv").write_text("x\n", encoding="utf-8")

    proj = tmp_path / "proj"
    (proj / "data").mkdir(parents=True)
    link_path = proj / "data" / "datasets"
    try:
        os.symlink(outside, link_path, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"OS/privilege does not permit symlink creation: {exc}")

    with pytest.raises(ConfigurationError) as exc:
        resolve_development_dataset_path(
            AUTHORIZED_DEV_DATASET_RELPATH,
            project_root=proj,
            must_exist=False,
        )
    assert exc.value.code == ConfigErrorCode.CONFIG_PATH_ESCAPE


def test_windows_junction_reparse_point_rejected(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows NTFS junction test is Windows-only.")
    outside = tmp_path / "outside_junction_target"
    outside.mkdir()
    (outside / "train.csv").write_text("x\n", encoding="utf-8")

    proj = tmp_path / "proj"
    (proj / "data").mkdir(parents=True)
    junction_path = proj / "data" / "datasets"
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction_path), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip(f"NTFS junction creation unsupported in current environment: {proc.stderr}")

    with pytest.raises(ConfigurationError) as exc:
        resolve_development_dataset_path(
            AUTHORIZED_DEV_DATASET_RELPATH,
            project_root=proj,
            must_exist=False,
        )
    assert exc.value.code == ConfigErrorCode.CONFIG_PATH_ESCAPE
