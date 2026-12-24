"""Security tests for allowlisted field-schema privacy & static AST auth boundaries (M3-A17.1)."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from judge_foundation.errors import (
    FoundationErrorCode,
    FoundationInputError,
    FoundationPrivacyError,
)
from judge_foundation.privacy import (
    MAX_RULE_DISPOSITIONS,
    sanitize_exception_message,
    sanitize_synthetic_summary,
    serialize_sanitized_summary,
)
from judge_foundation.synthetic_fixtures import fixture_privacy_leakage_attempt

FOUNDATION_DIR = Path(__file__).resolve().parents[2] / "judge_foundation"

PROHIBITED_IMPORT_ROOTS = {
    "shared",
    "ml",
    "agent",
    "contracts",
    "mlflow",
    "joblib",
    "pickle",
    "sklearn",
}

PROHIBITED_CALL_NAMES = {
    "joblib.load",
    "pickle.load",
    "pickle.loads",
}


def test_allowlisted_summary_preserved_and_serialized_deterministically() -> None:
    raw = {
        "notice": "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY",
        "synthetic_only": True,
        "operation_id": "syn_op_1",
        "policy_id": "syn_pol",
        "policy_version": "1.0.0-synthetic",
        "overall_outcome": "SYNTHETIC_PASS",
        "ledger_state": "COMPLETED",
        "integrity_verified": True,
        "consistency_passed": True,
        "observation_count": 10,
        "rule_dispositions": ["r1:SYNTHETIC_PASS"],
    }
    clean = sanitize_synthetic_summary(raw)
    assert clean["overall_outcome"] == "SYNTHETIC_PASS"
    assert serialize_sanitized_summary(clean) == serialize_sanitized_summary(raw)


def test_valid_nested_schemas_and_bss_domain() -> None:
    raw = {
        "notice": "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY",
        "synthetic_only": True,
        "observation_count": 25,
        "summary_metrics": {
            "auroc": 0.91,
            "average_precision": None,
            "brier_score": 0.12,
            "brier_skill_score": -0.35,  # Negative BSS is mathematically valid (<= 1.0)
            "ece": 0.04,
        },
        "verification_metadata": {
            "policy_evaluated": True,
            "rule_count": 4,
            "baseline_checked": True,
        },
    }
    clean = sanitize_synthetic_summary(raw)
    assert clean["summary_metrics"]["brier_skill_score"] == -0.35
    assert clean["verification_metadata"]["rule_count"] == 4


@pytest.mark.parametrize(
    "bad_count",
    [
        [0.1, 0.9],
        {"count": 5},
        True,
        -1,
        10.0,
        "10",
    ],
)
def test_a17_f01_observation_count_rejects_non_int_and_invalid(bad_count: object) -> None:
    with pytest.raises(FoundationPrivacyError) as exc_info:
        sanitize_synthetic_summary({"observation_count": bad_count})
    assert exc_info.value.code == FoundationErrorCode.JF_PRIVACY_VIOLATION


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"overall_outcome": "OFFICIAL_APPROVED"},
        {"overall_outcome": "arbitrary diagnostic text"},
        {"summary_metrics": {"auroc": math.nan}},
        {"summary_metrics": {"auroc": math.inf}},
        {"summary_metrics": {"auroc": 1.05}},
        {"summary_metrics": {"brier_skill_score": 1.2}},  # Exceeds 1.0 upper bound
        {"summary_metrics": {"auroc": True}},
        {"observation_count": None},  # Unsupported null value
        {"verification_metadata": {"rule_count": 2, "unexpected_meta": "secret"}},
        {"summary_metrics": {"auroc": 0.8, "y_true": [0, 1]}},
        {"verification_metadata": {"arbitrary": {"deep": [1, 2]}}},
        {"rule_dispositions": [f"r{i}:SYNTHETIC_PASS" for i in range(MAX_RULE_DISPOSITIONS + 1)]},
        {"rule_dispositions": ["free_form_non_enum_string"]},
        {"rule_dispositions": [[0, 1, 0]]},
        {"operation_id": r"C:\Users\private\op"},
        {"operation_id": "SYNTHETIC_SECRET_TOKEN_XYZ"},
        {"unknown_field": 1},
    ],
)
def test_a17_f01_adversarial_privacy_schema_rejections(bad_payload: dict) -> None:
    with pytest.raises(FoundationPrivacyError) as exc_info:
        sanitize_synthetic_summary(bad_payload, reject_unknown_keys=True)
    assert exc_info.value.code == FoundationErrorCode.JF_PRIVACY_VIOLATION


def test_privacy_rejects_raw_leakage_fixture_and_sanitizes_exceptions() -> None:
    with pytest.raises(FoundationPrivacyError):
        sanitize_synthetic_summary(fixture_privacy_leakage_attempt(), reject_unknown_keys=True)

    omitted = sanitize_synthetic_summary(
        {
            "notice": "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY",
            "y_true": [0, 1],
            "ledger_state": "COMPLETED",
        },
        reject_unknown_keys=False,
    )
    assert "y_true" not in omitted
    assert omitted["ledger_state"] == "COMPLETED"

    leaky_exc = FoundationInputError(r"Failed reading C:\Users\private\foo.parquet secret=ABC")
    san = sanitize_exception_message(leaky_exc)
    assert "C:\\Users" not in san["message"]
    assert "secret=ABC" not in san["message"]
    assert san["error_code"] == FoundationErrorCode.JF_INVALID_INPUT.value


def test_static_ast_authorization_boundary_across_foundation_modules() -> None:
    """Verify isolated package imports zero external project/ML/fitting/deserialization modules."""
    py_files = sorted(FOUNDATION_DIR.glob("*.py"))
    assert len(py_files) == 12
    for fp in py_files:
        text = fp.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=fp.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in PROHIBITED_IMPORT_ROOTS, f"Prohibited import {alias.name} in {fp.name}"
            elif isinstance(node, ast.ImportFrom):
                top = (node.module or "").split(".")[0]
                assert top not in PROHIBITED_IMPORT_ROOTS, f"Prohibited import-from {node.module} in {fp.name}"
            elif isinstance(node, ast.Call):
                cname = ast.unparse(node.func)
                assert cname not in PROHIBITED_CALL_NAMES, f"Prohibited call {cname} in {fp.name}"
                assert not cname.endswith(".fit"), f"Prohibited .fit() call in {fp.name}"
        assert "M3_Judge_Contract_Proposal_V2" not in text
        assert "CKD-AGENT-LOOP" not in text
