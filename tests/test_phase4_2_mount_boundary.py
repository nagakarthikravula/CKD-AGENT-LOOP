"""Phase 4.2 Stage B host mount boundary and minimal build-context staging tests."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import validate_host_mount_source
from scripts.prepare_development_build_context import prepare_build_context

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"


def _load_policy() -> dict:
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def test_host_mount_boundary_accepts_synthetic_file_and_rejects_prohibited_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = _load_policy()
    syn = tmp_path / "synthetic_train.csv"
    syn.write_text("a,b\n1,2\n", encoding="utf-8")

    spec = validate_host_mount_source(
        syn, destination="/workspace/input/synthetic_train.csv", policy=policy, approved_root=tmp_path, read_only=True
    )
    assert spec.resolved_path == syn.resolve()

    # Writable mount rejected
    with pytest.raises(DataPipelineError) as e_rw:
        validate_host_mount_source(
            syn, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=False
        )
    assert e_rw.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Non-allowlisted destination rejected
    with pytest.raises(DataPipelineError) as e_dst:
        validate_host_mount_source(
            syn, destination="/workspace/input/anything.csv", policy=policy, read_only=True
        )
    assert e_dst.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # Directory mount rejected
    with pytest.raises(DataPipelineError) as e_dir:
        validate_host_mount_source(
            tmp_path, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True
        )
    assert e_dir.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # Broad drive root rejected
    with pytest.raises(DataPipelineError) as e_drive:
        validate_host_mount_source(
            Path("E:/"), destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True
        )
    assert e_drive.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED

    # Prohibited datasets paths rejected even when targeting temp dir path string
    for bad_rel in (
        tmp_path / "data" / "datasets" / "train.csv",
        tmp_path / "validation.csv",
        tmp_path / "train_optional_targets.csv",
        tmp_path / "validation_optional_targets.csv",
        tmp_path / "final_test.csv",
        tmp_path / "isolated_area" / "restricted" / "data.csv",
        tmp_path / "var" / "run" / "docker.sock",
    ):
        with pytest.raises(DataPipelineError) as e_bad:
            validate_host_mount_source(
                bad_rel, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True
            )
        assert e_bad.value.code in {DataErrorCode.DATA_SOURCE_NOT_ALLOWED, DataErrorCode.DATA_ACCESS_DENIED}

    # Simulated Windows junction / reparse point rejected
    class _FakeStat:
        st_mode = stat.S_IFREG
        st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)

    monkeypatch.setattr("ml.runtime_boundary.os.lstat", lambda _p: _FakeStat())
    with pytest.raises(DataPipelineError) as e_rep:
        validate_host_mount_source(
            syn, destination="/workspace/input/synthetic_train.csv", policy=policy, read_only=True
        )
    assert e_rep.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED


def test_prepare_build_context_stages_only_allowlisted_files(tmp_path: Path) -> None:
    fake_repo = tmp_path / "repo"
    (fake_repo / "runtime" / "development").mkdir(parents=True)
    (fake_repo / "ml").mkdir(parents=True)
    (fake_repo / "data" / "datasets").mkdir(parents=True)
    (fake_repo / ".git").mkdir(parents=True)

    (fake_repo / "ml" / "__init__.py").write_text('"""ml"""\n', encoding="utf-8")
    (fake_repo / "runtime" / "development" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    # Unlisted patient CSVs & .git must NEVER be copied into build context
    (fake_repo / "data" / "datasets" / "train.csv").write_text("secret\n", encoding="utf-8")
    (fake_repo / "data" / "datasets" / "validation.csv").write_text("secret\n", encoding="utf-8")
    (fake_repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    (fake_repo / "runtime" / "development" / "build_context_allowlist.json").write_text(
        json.dumps({"allowlist_version": "4.2.0", "files": ["ml/__init__.py", "runtime/development/Dockerfile"]}),
        encoding="utf-8",
    )

    out_ctx = tmp_path / "staged_ctx"
    manifest = prepare_build_context(project_root=fake_repo, output_dir=out_ctx)
    assert manifest["payload_count"] == 2
    assert (out_ctx / "ml" / "__init__.py").is_file()
    assert not (out_ctx / "data" / "datasets" / "train.csv").exists()
    assert not (out_ctx / ".git").exists()
