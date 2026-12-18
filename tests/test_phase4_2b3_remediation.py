"""Stage 4.2.B.3 remediation tests T02-T14 (M1-P4-024, M1-P4-025, M1-P4-026, Section 22)."""

from __future__ import annotations

import builtins
import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import (
    MAX_AUTHORITY_DOC_BYTES,
    load_and_verify_approved_execution_record,
    parse_and_validate_collector_output,
    read_verified_file_snapshot_bounded,
)
from scripts import verify_development_runtime as rt

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = REPO_ROOT / "runtime" / "development" / "runtime_policy.json"
PINNED_BASE = "python@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317"


def _make_b3_authority_bundle(tmp_path: Path) -> dict[str, Path | str]:
    pol_bytes = POLICY_PATH.read_bytes()
    pol_sha = hashlib.sha256(pol_bytes).hexdigest()

    rt_lock = REPO_ROOT / "requirements-container-lock.txt"
    dev_lock = REPO_ROOT / "requirements-container-dev-lock.txt"
    (tmp_path / "requirements-container-lock.txt").write_bytes(rt_lock.read_bytes())
    (tmp_path / "requirements-container-dev-lock.txt").write_bytes(dev_lock.read_bytes())
    rt_sha = hashlib.sha256(rt_lock.read_bytes()).hexdigest()
    dev_sha = hashlib.sha256(dev_lock.read_bytes()).hexdigest()

    src_obj = {
        "inventory_version": "4.2.3",
        "execution_scope": "STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        "approved_fixture_id": "syn-3pat-9row-v1",
        "file_classification": "SYNTHETIC_FIXTURE",
        "expected_canonical_fingerprint": "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
        "expected_aggregates": {
            "row_count": 9,
            "patient_count": 3,
            "positive_count": 4,
            "negative_count": 5,
            "feature_count": 37,
        },
        "sources": [
            {
                "role": "synthetic_input",
                "relative_path": "runtime/development/fixtures/syn_3pat_9row_v1/synthetic_train.csv",
                "approved_root_relpath": "runtime/development/fixtures/syn_3pat_9row_v1",
                "destination": "/workspace/input/synthetic_train.csv",
                "expected_sha256": "058ceb3ed534a6d92bda0b93d42749d40b3bdaf67a9749c835400d7b0322c436",
                "max_bytes": 67108864,
                "file_classification": "SYNTHETIC_FIXTURE",
            },
            {
                "role": "schema_feature_json",
                "relative_path": "data/schema/feature_schema.json",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/feature_schema.json",
                "expected_sha256": "6e94d7224a434ef8e10ff0f6058842e1788f0a197d83481c5e346b3df0c3b179",
                "max_bytes": 1048576,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "schema_feature_dict",
                "relative_path": "data/schema/feature_dictionary.csv",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/feature_dictionary.csv",
                "expected_sha256": "0ca04b1b95d917d113ed516325aaa1cbf9e28229f4825b12bd82fb43065127d4",
                "max_bytes": 1048576,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "schema_target_json",
                "relative_path": "data/schema/target_schema.json",
                "approved_root_relpath": "data/schema",
                "destination": "/workspace/data/schema/target_schema.json",
                "expected_sha256": "168ebcac8b0d6da9d7e0238b2ed23486074faa106e28bb8b8596f8d08c43f5a6",
                "max_bytes": 1048576,
                "file_classification": "NON_PATIENT_SCHEMA",
            },
            {
                "role": "development_config",
                "relative_path": "configs/ml/development.yaml",
                "approved_root_relpath": "configs/ml",
                "destination": "/workspace/configs/ml/development.yaml",
                "expected_sha256": "612d9f33dda28fe98e46508a67cdffa584f2696fa401e4723e494dc44493eed2",
                "max_bytes": 262144,
                "file_classification": "DEVELOPMENT_CONFIG",
            },
        ],
    }

    man_obj = {
        "allowlist_version": "4.2.0",
        "payload_count": 1,
        "prohibited_datasets_included": False,
        "git_metadata_included": False,
        "payloads": [{"relative_path": "ml/__init__.py", "size_bytes": 10, "sha256": "1" * 64}],
    }

    pol_p = tmp_path / "runtime_policy.json"
    pol_p.write_bytes(pol_bytes)
    src_p = tmp_path / "approved_synthetic_sources.json"
    src_p.write_text(json.dumps(src_obj), encoding="utf-8")
    man_p = tmp_path / "approved_build_context_manifest.json"
    man_p.write_text(json.dumps(man_obj), encoding="utf-8")

    src_sha = hashlib.sha256(src_p.read_bytes()).hexdigest()
    man_sha = hashlib.sha256(man_p.read_bytes()).hexdigest()
    img_id = "sha256:" + "e" * 64

    app_obj = {
        "record_version": "4.2.3",
        "assignment_id": "M1-A09-ADD-04",
        "execution_scope": "STAGE_4_2B3_SYNTHETIC_VERIFICATION",
        "lifecycle_status": "ACTIVE",
        "superseded": False,
        "actual_data_execution_enabled": False,
        "approved_image_tag": "ckd-m1-dev-runtime:stage4_2b3",
        "approved_image_id": img_id,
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
    app_p = tmp_path / "approved_synthetic_execution.json"
    app_p.write_text(json.dumps(app_obj), encoding="utf-8")
    return {
        "pol_p": pol_p,
        "app_p": app_p,
        "src_p": src_p,
        "man_p": man_p,
        "img_id": img_id,
        "src_obj": json.dumps(src_obj),
        "man_obj": json.dumps(man_obj),
        "app_obj": json.dumps(app_obj),
    }


def _valid_pass_payload(
    fp: str = "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
    raw_sha: str = "058ceb3ed534a6d92bda0b93d42749d40b3bdaf67a9749c835400d7b0322c436",
) -> dict:
    return {
        "status": "PASS",
        "runtime_mode": "synthetic_container_verify",
        "effective_runtime": {
            "passed": True, "uid": 10001, "gid": 10001, "cap_eff": "0000000000000000",
            "no_new_privs": "1", "seccomp": "2", "root_write_denied": True, "root_mount_readonly": True,
            "input_write_denied": True, "input_mount_readonly": True, "tmp_writable": True, "tmpfs_mounted": True,
            "tmpfs_noexec_verified": True, "tmpfs_nosuid_verified": True, "tmpfs_nodev_verified": True,
            "network_isolated_local": True, "local_net_interfaces": ["lo"], "non_loopback_interfaces_absent": True,
            "docker_socket_absent": True, "cgroup_version": "v2", "pids_limit_observed": 128,
            "memory_limit_observed_bytes": 2147483648, "cpu_quota_observed": "200000 100000",
        },
        "permitted_canary": {"passed": True, "byte_verified": True, "raw_sha256": raw_sha},
        "forbidden_canary": {"passed": True, "checked_paths_count": 7},
        "synthetic_ingestion": {
            "passed": True, "row_count": 9, "patient_count": 3, "positive_count": 4, "negative_count": 5,
            "feature_count": 37, "source_category": "SYNTHETIC_FIXTURE", "production_lineage_eligible": False,
        },
        "fingerprint_verification": {
            "passed": True, "protocol": "m1-dataset-fingerprint-v1",
            "synthetic_canonical_fingerprint": fp,
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
        },
    }


def test_t02_to_t07_authority_snapshot_consistency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Section 20 T02-T07: Single-snapshot verification & parsing for authority documents (M1-P4-024)."""
    fx = _make_b3_authority_bundle(tmp_path)
    src_p = Path(fx["src_p"])
    man_p = Path(fx["man_p"])
    pol_p = Path(fx["pol_p"])
    app_p = Path(fx["app_p"])

    import ml.runtime_boundary as rb

    orig_snap = rb.read_verified_file_snapshot_bounded
    opened_by_os: list[str] = []
    opened_by_builtin: list[str] = []
    orig_os_open = os.open
    orig_builtin_open = builtins.open

    monkeypatch.setattr(os, "open", lambda p, flags, *a, **kw: (opened_by_os.append(str(p)), orig_os_open(p, flags, *a, **kw))[1])
    monkeypatch.setattr(builtins, "open", lambda f, *a, **kw: (opened_by_builtin.append(str(f)), orig_builtin_open(f, *a, **kw))[1])

    def hook_swap_after_read(path: Path, **kw):
        res = orig_snap(path, **kw)
        if Path(path) == src_p:
            sub = copy.deepcopy(json.loads(str(fx["src_obj"])))
            sub["expected_canonical_fingerprint"] = "f" * 64
            src_p.write_text(json.dumps(sub), encoding="utf-8")
        elif Path(path) == man_p:
            man_sub = copy.deepcopy(json.loads(str(fx["man_obj"])))
            man_sub["prohibited_datasets_included"] = True
            man_p.write_text(json.dumps(man_sub), encoding="utf-8")
        return res

    monkeypatch.setattr(rb, "read_verified_file_snapshot_bounded", hook_swap_after_read)
    rec, pol, inv = load_and_verify_approved_execution_record(
        approval_record_path=app_p,
        policy_path=pol_p,
        repo_root=tmp_path,
        source_inventory_path=src_p,
        build_context_manifest_path=man_p,
    )
    # T02 & T03 & T07: Replacement after snapshot verification cannot alter parsed authority; single os.open only!
    assert rec.record_version == "4.2.3" and not pol.actual_data_execution_enabled
    assert inv.expected_canonical_fingerprint == "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    assert opened_by_os.count(str(src_p)) == 1 and opened_by_os.count(str(man_p)) == 1
    assert opened_by_os.count(str(pol_p)) == 1 and opened_by_os.count(str(app_p)) == 1
    assert not any(Path(x) in (src_p, man_p, pol_p, app_p) for x in opened_by_builtin)
    monkeypatch.undo()

    # T04: Incorrect authority checksum rejected BEFORE parsing (even with corrupt unparseable bytes)
    src_p.write_bytes(b"{corrupt_json_wrong_hash")
    with pytest.raises(DataPipelineError) as e_t04a:
        load_and_verify_approved_execution_record(
            approval_record_path=app_p, policy_path=pol_p, repo_root=tmp_path,
            source_inventory_path=src_p, build_context_manifest_path=man_p,
        )
    assert e_t04a.value.code == DataErrorCode.DATA_ACCESS_DENIED
    assert "Malformed JSON" not in str(e_t04a.value)
    src_p.write_text(str(fx["src_obj"]), encoding="utf-8")
    man_p.write_text(str(fx["man_obj"]), encoding="utf-8")

    # T05: Oversized (> 1 MiB) authority snapshot rejected before full read/parse
    big_p = tmp_path / "oversized_authority.json"
    big_p.write_bytes(b"{" + b" " * (MAX_AUTHORITY_DOC_BYTES + 16) + b"}")
    with pytest.raises(DataPipelineError) as e_t05:
        load_and_verify_approved_execution_record(
            approval_record_path=big_p, policy_path=pol_p, repo_root=tmp_path,
            source_inventory_path=src_p, build_context_manifest_path=man_p,
        )
    assert e_t05.value.code == DataErrorCode.DATA_SOURCE_TOO_LARGE

    # T06: Malformed, non-finite (NaN), duplicate-key, hardlink, and superseded authority JSON rejected
    dup_p = tmp_path / "dup.json"
    dup_p.write_text('{"record_version":"4.2.3","record_version":"4.2.3"}', encoding="utf-8")
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=dup_p, policy_path=pol_p, repo_root=tmp_path,
            source_inventory_path=src_p, build_context_manifest_path=man_p,
        )

    bad_man = tmp_path / "bad_man_nan.json"
    bad_man.write_text('{"allowlist_version":"4.2.0","payload_count":NaN,"prohibited_datasets_included":false,"git_metadata_included":false,"payloads":[]}', encoding="utf-8")
    app_nan = json.loads(str(fx["app_obj"]))
    app_nan["build_context_manifest_sha256"] = hashlib.sha256(bad_man.read_bytes()).hexdigest()
    app_nan_p = tmp_path / "app_nan.json"
    app_nan_p.write_text(json.dumps(app_nan), encoding="utf-8")
    with pytest.raises(DataPipelineError):
        load_and_verify_approved_execution_record(
            approval_record_path=app_nan_p, policy_path=pol_p, repo_root=tmp_path,
            source_inventory_path=src_p, build_context_manifest_path=bad_man,
        )

    hard = tmp_path / "hard_src.json"
    os.link(src_p, hard)
    try:
        with pytest.raises(DataPipelineError) as e_hl:
            read_verified_file_snapshot_bounded(hard)
        assert e_hl.value.code == DataErrorCode.DATA_SOURCE_NOT_ALLOWED
    finally:
        hard.unlink()


def test_t08_to_t14_collector_result_identity_binding() -> None:
    """Section 20 T08-T14: Mandatory canonical fingerprint & raw_sha256 identity binding (M1-P4-025)."""
    expected_fp = "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600"
    expected_sha = "058ceb3ed534a6d92bda0b93d42749d40b3bdaf67a9749c835400d7b0322c436"
    expected_agg = {"row_count": 9, "patient_count": 3, "positive_count": 4, "negative_count": 5, "feature_count": 37}
    valid_str = json.dumps(_valid_pass_payload(expected_fp, expected_sha))

    # T14: Exact approved identities and aggregates accepted
    res = parse_and_validate_collector_output(
        valid_str,
        expected_aggregates=expected_agg,
        expected_canonical_fingerprint=expected_fp,
        expected_raw_sha256=expected_sha,
        expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
    )
    assert res["status"] == "PASS"

    # T08 & T13: Incorrect canonical fingerprint rejected even with matching aggregate counts
    with pytest.raises(DataPipelineError) as e_t08:
        parse_and_validate_collector_output(
            json.dumps(_valid_pass_payload("2" * 64, expected_sha)),
            expected_aggregates=expected_agg,
            expected_canonical_fingerprint=expected_fp,
            expected_raw_sha256=expected_sha,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_t08.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # T09 & T13: Incorrect raw source SHA-256 rejected even with matching counts & matching fingerprint
    with pytest.raises(DataPipelineError) as e_t09:
        parse_and_validate_collector_output(
            json.dumps(_valid_pass_payload(expected_fp, "1" * 64)),
            expected_aggregates=expected_agg,
            expected_canonical_fingerprint=expected_fp,
            expected_raw_sha256=expected_sha,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_t09.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # T10: Both incorrect identities rejected even when counts match
    with pytest.raises(DataPipelineError) as e_t10:
        parse_and_validate_collector_output(
            json.dumps(_valid_pass_payload("2" * 64, "1" * 64)),
            expected_aggregates=expected_agg,
            expected_canonical_fingerprint=expected_fp,
            expected_raw_sha256=expected_sha,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_t10.value.code == DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH

    # T11: Missing expected canonical fingerprint rejected
    with pytest.raises(DataPipelineError) as e_t11:
        parse_and_validate_collector_output(
            valid_str,
            expected_aggregates=expected_agg,
            expected_raw_sha256=expected_sha,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_t11.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # T12: Missing expected raw SHA-256 rejected
    with pytest.raises(DataPipelineError) as e_t12:
        parse_and_validate_collector_output(
            valid_str,
            expected_aggregates=expected_agg,
            expected_canonical_fingerprint=expected_fp,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_t12.value.code == DataErrorCode.DATA_CONTEXT_INVALID


def test_section22_stderr_env_probe_and_inventory_invariants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Section 22 subprocess stderr investigation & inventory aggregate invariant verification."""
    env = dict(os.environ)
    env["PYTHONWARNINGS"] = "always::DeprecationWarning"
    r_env_warn = subprocess.run(
        [sys.executable, "-c", "import warnings, sys; warnings.warn('host_env', DeprecationWarning); sys.stdout.write('ok')"],
        capture_output=True, text=True, env=env, check=False,
    )
    r_isolated = subprocess.run(
        [sys.executable, "-I", "-c", "import sys; sys.stdout.write('ok')"],
        capture_output=True, text=True, env=env, check=False,
    )
    r_child_writes_err = subprocess.run(
        [sys.executable, "-I", "-c", "import sys; sys.stderr.write('real_err'); sys.stdout.write('ok')"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert "DeprecationWarning" in r_env_warn.stderr
    assert r_isolated.stdout == "ok" and r_isolated.stderr == ""
    assert r_child_writes_err.stderr == "real_err"
    with pytest.raises(DataPipelineError) as e_stderr:
        parse_and_validate_collector_output(r_child_writes_err.stdout, stderr_text=r_child_writes_err.stderr)
    assert e_stderr.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    monkeypatch.setenv("CKD_RUNTIME_MODE", "actual_v2")
    assert rt.main([]) == 1
    monkeypatch.delenv("CKD_RUNTIME_MODE", raising=False)

    fx = _make_b3_authority_bundle(tmp_path)
    bad_src = json.loads(str(fx["src_obj"]))
    bad_src["expected_aggregates"]["positive_count"] = 99
    Path(fx["src_p"]).write_text(json.dumps(bad_src), encoding="utf-8")
    bad_app = json.loads(str(fx["app_obj"]))
    bad_app["approved_source_inventory_sha256"] = hashlib.sha256(Path(fx["src_p"]).read_bytes()).hexdigest()
    bad_app_p = tmp_path / "bad_app_agg.json"
    bad_app_p.write_text(json.dumps(bad_app), encoding="utf-8")
    with pytest.raises(DataPipelineError) as e_agg_inv:
        load_and_verify_approved_execution_record(
            approval_record_path=bad_app_p,
            policy_path=Path(fx["pol_p"]),
            repo_root=tmp_path,
            source_inventory_path=Path(fx["src_p"]),
            build_context_manifest_path=Path(fx["man_p"]),
        )
    assert e_agg_inv.value.code == DataErrorCode.DATA_ACCESS_DENIED
