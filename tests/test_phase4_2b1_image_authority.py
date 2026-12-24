"""Stage 4.2.B.1 M1-P4-011 tests: independently controlled immutable image authority (R01-R08, Stage 4.2.B.2 updated)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import load_and_verify_approved_execution_record
from scripts import launch_development_verification as launcher

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
SOURCES_PATH = REPO_ROOT / "runtime" / "development" / "approved_synthetic_sources.json"
PINNED_BASE = "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"


def _hashes_and_manifest(tmp_path: Path) -> tuple[str, str, str, str, str, Path]:
    pol_sha = hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest()
    rt_sha = hashlib.sha256((REPO_ROOT / "requirements-container-lock.txt").read_bytes()).hexdigest()
    dev_sha = hashlib.sha256((REPO_ROOT / "requirements-container-dev-lock.txt").read_bytes()).hexdigest()
    src_sha = hashlib.sha256(SOURCES_PATH.read_bytes()).hexdigest()
    man_p = tmp_path / "approved_build_context_manifest.json"
    man_p.write_text(json.dumps({"allowlist_version": "4.2.0", "payload_count": 1, "prohibited_datasets_included": False, "git_metadata_included": False, "payloads": []}), encoding="utf-8")
    man_sha = hashlib.sha256(man_p.read_bytes()).hexdigest()
    return pol_sha, rt_sha, dev_sha, src_sha, man_sha, man_p


def _make_approval_dict(image_id: str, pol_sha: str, rt_sha: str, dev_sha: str, src_sha: str, man_sha: str, **overrides) -> dict:
    d = {
        "record_version": "4.2.3",
        "assignment_id": "M1-A09-ADD-04",
        "execution_scope": "STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        "lifecycle_status": "ACTIVE",
        "superseded": False,
        "actual_data_execution_enabled": False,
        "approved_image_tag": "ckd-m1-dev-runtime:stage4_2b3",
        "approved_image_id": image_id,
        "base_image_digest": PINNED_BASE,
        "runtime_policy_relpath": "runtime/development/runtime_policy.json",
        "runtime_policy_sha256": pol_sha,
        "build_context_manifest_sha256": man_sha,
        "source_inventory_relpath": "runtime/development/approved_synthetic_sources.json",
        "approved_source_inventory_sha256": src_sha,
        "entrypoint": ["python", "/app/scripts/verify_development_runtime.py"],
        "command": [],
        "runtime_lockfile_sha256": rt_sha,
        "dev_lockfile_sha256": dev_sha,
    }
    d.update(overrides)
    return d


def _write_approval(tmp_path: Path, obj: dict) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = tmp_path / "approved_synthetic_execution.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


def test_r01_to_r08_independent_image_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pol_sha, rt_sha, dev_sha, src_sha, man_sha, man_p = _hashes_and_manifest(tmp_path)
    img_a = "sha256:" + "a" * 64
    img_b = "sha256:" + "b" * 64
    app_p = _write_approval(tmp_path, _make_approval_dict(img_a, pol_sha, rt_sha, dev_sha, src_sha, man_sha))

    monkeypatch.setattr(launcher, "FIXED_APPROVAL_PATH", app_p)
    monkeypatch.setattr(launcher, "FIXED_BUILD_MANIFEST_PATH", man_p)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)

    # R01: Caller-selected unapproved image_ref B cannot establish authority
    with pytest.raises(DataPipelineError) as e_r01:
        launcher.run_restricted_synthetic_verification(image_ref=img_b, approval_record_path=app_p)
    assert e_r01.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # Caller cannot pass an external approval record path
    other_app = _write_approval(tmp_path / "atk", _make_approval_dict(img_b, pol_sha, rt_sha, dev_sha, src_sha, man_sha))
    with pytest.raises(DataPipelineError) as e_caller_app:
        launcher.run_restricted_synthetic_verification(approval_record_path=other_app)
    assert e_caller_app.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R02: Unknown immutable image rejected when local docker inspect returns nonzero
    def fake_unknown(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"desktop-linux\n", b"")
        if cmd[:3] == ["docker", "context", "inspect"]:
            return (0, json.dumps([{"Endpoints": {"docker": {"Host": "npipe:////./pipe/dockerDesktopLinuxEngine"}}}]).encode(), b"")
        if cmd[:2] == ["docker", "inspect"]:
            return (1, b"", b"No such object")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_unknown)
    with pytest.raises(DataPipelineError) as e_r02:
        launcher.run_restricted_synthetic_verification()
    assert e_r02.value.code == DataErrorCode.DATA_ACCESS_CONTEXT_INVALID

    # R03: Mutable tag in approved_image_id rejected
    bad_tag = _write_approval(tmp_path / "m3", _make_approval_dict("ckd-m1:latest", pol_sha, rt_sha, dev_sha, src_sha, man_sha))
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=bad_tag, policy_path=POLICY_PATH, repo_root=REPO_ROOT, build_context_manifest_path=man_p
        )

    # R04: Local inspect image ID mismatch vs approved_image_id rejected
    def fake_mismatch(cmd, **_kw):
        if cmd[:3] == ["docker", "context", "show"]:
            return (0, b"desktop-linux\n", b"")
        if cmd[:3] == ["docker", "context", "inspect"]:
            return (0, json.dumps([{"Endpoints": {"docker": {"Host": "npipe:////./pipe/dockerDesktopLinuxEngine"}}}]).encode(), b"")
        if cmd[:2] == ["docker", "inspect"]:
            return (0, json.dumps([{"Id": img_b}]).encode(), b"")
        raise AssertionError(cmd)

    monkeypatch.setattr(launcher, "run_bounded_subprocess", fake_mismatch)
    with pytest.raises(DataPipelineError) as e_r04:
        launcher.run_restricted_synthetic_verification()
    assert e_r04.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R05: Runtime policy digest mismatch rejected
    bad_pol = _write_approval(tmp_path / "m5", _make_approval_dict(img_a, "f" * 64, rt_sha, dev_sha, src_sha, man_sha))
    with pytest.raises(DataPipelineError) as e_r05:
        load_and_verify_approved_execution_record(
            approval_record_path=bad_pol, policy_path=POLICY_PATH, repo_root=REPO_ROOT, build_context_manifest_path=man_p
        )
    assert e_r05.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # R06: Wrong execution scope rejected
    bad_scope = _write_approval(tmp_path / "m6", _make_approval_dict(img_a, pol_sha, rt_sha, dev_sha, src_sha, man_sha, execution_scope="ACTUAL_STAGE_4_2D"))
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=bad_scope, policy_path=POLICY_PATH, repo_root=REPO_ROOT, build_context_manifest_path=man_p
        )

    # R07: Stale lockfile hash rejected
    bad_stale = _write_approval(tmp_path / "m7", _make_approval_dict(img_a, pol_sha, "0" * 64, dev_sha, src_sha, man_sha))
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=bad_stale, policy_path=POLICY_PATH, repo_root=REPO_ROOT, build_context_manifest_path=man_p
        )

    # R08: Valid approval record passes strict validation
    loaded_rec, loaded_pol, loaded_inv = load_and_verify_approved_execution_record(
        approval_record_path=app_p, policy_path=POLICY_PATH, repo_root=REPO_ROOT, build_context_manifest_path=man_p
    )
    assert loaded_rec.approved_image_id == img_a
    assert loaded_pol.actual_data_execution_enabled is False
    assert loaded_inv.approved_fixture_id == "syn-3pat-9row-v1"
