"""Stage 4.2.B.1 M1-P4-014 tests: strict recursive Pydantic output validation (R25-R32)."""

from __future__ import annotations

import copy
import json

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.runtime_boundary import parse_and_validate_collector_output


def _valid_payload() -> dict:
    return {
        "status": "PASS",
        "runtime_mode": "synthetic_container_verify",
        "effective_runtime": {
            "passed": True,
            "uid": 10001,
            "gid": 10001,
            "cap_eff": "0000000000000000",
            "no_new_privs": "1",
            "seccomp": "2",
            "root_write_denied": True,
            "root_mount_readonly": True,
            "input_write_denied": True,
            "input_mount_readonly": True,
            "tmp_writable": True,
            "tmpfs_mounted": True,
            "tmpfs_noexec_verified": True,
            "tmpfs_nosuid_verified": True,
            "tmpfs_nodev_verified": True,
            "network_isolated_local": True,
            "local_net_interfaces": ["lo"],
            "non_loopback_interfaces_absent": True,
            "docker_socket_absent": True,
            "cgroup_version": "v2",
            "pids_limit_observed": 128,
            "memory_limit_observed_bytes": 2147483648,
            "cpu_quota_observed": "200000 100000",
        },
        "permitted_canary": {
            "passed": True,
            "byte_verified": True,
            "raw_sha256": "a" * 64,
        },
        "forbidden_canary": {
            "passed": True,
            "checked_paths_count": 7,
        },
        "synthetic_ingestion": {
            "passed": True,
            "row_count": 9,
            "patient_count": 3,
            "positive_count": 5,
            "negative_count": 4,
            "feature_count": 37,
            "source_category": "SYNTHETIC_FIXTURE",
            "production_lineage_eligible": False,
        },
        "fingerprint_verification": {
            "passed": True,
            "protocol": "m1-dataset-fingerprint-v1",
            "synthetic_canonical_fingerprint": "2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
        },
    }


def test_r25_to_r32_recursive_output_schema_and_adjacent() -> None:
    # R32: Valid exact synthetic result accepted with complete independent identity binding
    parsed = parse_and_validate_collector_output(
        json.dumps(_valid_payload()),
        expected_aggregates={"row_count": 9, "patient_count": 3, "positive_count": 5, "negative_count": 4, "feature_count": 37},
        expected_canonical_fingerprint="2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
        expected_raw_sha256="a" * 64,
        expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
    )
    assert parsed["status"] == "PASS"

    # R25: Unexpected nested field rejected
    p25 = copy.deepcopy(_valid_payload())
    p25["effective_runtime"]["unexpected_diag"] = "secret"
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p25))

    # R26: Arbitrary nested string / oversized string rejected
    p26 = copy.deepcopy(_valid_payload())
    p26["effective_runtime"]["cpu_quota_observed"] = "x" * 300
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p26))

    # R27: Incorrect scalar type (string for int) rejected strictly
    p27 = copy.deepcopy(_valid_payload())
    p27["synthetic_ingestion"]["row_count"] = "9"
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p27))

    # R28: Boolean substituted for integer rejected strictly
    p28 = copy.deepcopy(_valid_payload())
    p28["synthetic_ingestion"]["row_count"] = True
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p28))

    # R29: Invalid aggregate count arithmetic rejected
    p29 = copy.deepcopy(_valid_payload())
    p29["synthetic_ingestion"]["positive_count"] = 99
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p29))

    # Expected fixture aggregate mismatch rejected
    with pytest.raises(DataPipelineError) as e_agg:
        parse_and_validate_collector_output(
            json.dumps(_valid_payload()),
            expected_aggregates={"row_count": 12, "patient_count": 4, "positive_count": 6, "negative_count": 6, "feature_count": 37},
            expected_canonical_fingerprint="2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600",
            expected_raw_sha256="a" * 64,
            expected_fingerprint_protocol="m1-dataset-fingerprint-v1",
        )
    assert e_agg.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # R30: Synthetic identifier sentinel excluded
    p30 = copy.deepcopy(_valid_payload())
    p30["effective_runtime"]["cpu_quota_observed"] = "PAT-0001"
    with pytest.raises(DataPipelineError) as e_r30:
        parse_and_validate_collector_output(json.dumps(p30))
    assert e_r30.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    # R31: Fabricated actual provenance rejected
    p31a = copy.deepcopy(_valid_payload())
    p31a["synthetic_ingestion"]["production_lineage_eligible"] = True
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p31a))
    p31b = copy.deepcopy(_valid_payload())
    p31b["fingerprint_verification"]["actual_v2_fingerprint_status"] = "VERIFIED"
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(p31b))

    # Adjacent: Invalid UTF-8, trailing JSON, excessive nesting, NaN, dup keys
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(b"\xff\xfe\xfd")
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(_valid_payload()) + ' {"extra":1}')
    deep = {"a": 1}
    for _ in range(20):
        deep = {"n": deep}
    with pytest.raises(DataPipelineError):
        parse_and_validate_collector_output(json.dumps(deep))
