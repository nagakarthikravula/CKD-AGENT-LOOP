"""Synthetic regression tests for provisional integrity GateResult contracts (Step 2.5.4).

Characterization tests document that structural GateResult validity does not
establish evidence checking, mandatory-gate override permission, applicability,
or overall Judge verdicts.
"""

import json

import pytest
from pydantic import ValidationError

from contracts.gate_result import (
    AGGREGATE_FEEDBACK_CODE,
    GateContextEntry,
    GateResult,
    GateResultValidationError,
    validate_gate_result,
)


ALL_INTEGRITY_GATE_IDS = [
    "G01_SCHEMA",
    "G02_LINEAGE",
    "G03_ARTIFACT",
    "G04_PROVENANCE",
    "G05_ORIGIN",
    "G06_FEATURES",
    "G07_DATASET",
    "G08_PROTOCOL",
    "G09_CONFIGURATION",
    "G10_PROBABILITIES",
    "G11_AUTHORIZATION",
    "G12_LEAKAGE",
    "G13_REPRODUCIBILITY",
    "G14_METRIC_CONSISTENCY",
]

NON_AGGREGATE_FEEDBACK_CODES = [
    "INVALID_JUDGE_REQUEST",
    "UNSUPPORTED_SCHEMA_VERSION",
    "CANDIDATE_NOT_SUCCESSFUL",
    "ARTIFACT_NOT_FOUND",
    "ARTIFACT_INTEGRITY_FAILED",
    "ARTIFACT_ORIGIN_UNTRUSTED",
    "PROVENANCE_MISMATCH",
    "PROVENANCE_INCOMPLETE",
    "DATASET_MISMATCH",
    "FEATURE_SCHEMA_MISMATCH",
    "CONFIGURATION_POLICY_VIOLATION",
    "UNSUPPORTED_EVALUATION_PROTOCOL",
    "LEAKAGE_DETECTED",
    "LEAKAGE_EVIDENCE_INCOMPLETE",
    "INVALID_PROBABILITIES",
    "UNDEFINED_REQUIRED_METRIC",
    "METRIC_MISMATCH",
    "GATE_CONFIGURATION_INCOMPLETE",
    "VALIDATION_NOT_AUTHORIZED",
    "REPRODUCIBILITY_EVIDENCE_INCOMPLETE",
]

ALL_CONTEXT_VALUES = [
    "AVAILABLE",
    "MISSING",
    "VERIFIED",
    "UNVERIFIED",
    "MATCHED",
    "MISMATCHED",
    "NOT_APPLICABLE",
]


# ---------------------------------------------------------------------------
# Gate IDs, outcomes, blocking, and feedback codes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("gate_id", ALL_INTEGRITY_GATE_IDS)
def test_all_14_integrity_gate_ids_accepted(gate_id):
    res = GateResult(gate_id=gate_id, outcome="PASS", blocking=True)
    assert res.gate_id == gate_id
    assert res.feedback_code is None


@pytest.mark.parametrize("outcome", ["PASS", "NOT_APPLICABLE"])
def test_pass_and_not_applicable_outcomes_accepted_without_feedback_code(outcome):
    res = GateResult(gate_id="G01_SCHEMA", outcome=outcome, blocking=True)
    assert res.outcome == outcome
    assert res.feedback_code is None


@pytest.mark.parametrize("outcome", ["FAIL", "INCONCLUSIVE"])
@pytest.mark.parametrize("feedback_code", NON_AGGREGATE_FEEDBACK_CODES)
def test_fail_and_inconclusive_accept_all_recognized_non_aggregate_codes(outcome, feedback_code):
    res = GateResult(
        gate_id="G03_ARTIFACT",
        outcome=outcome,
        blocking=True,
        feedback_code=feedback_code,
    )
    assert res.outcome == outcome
    assert res.feedback_code == feedback_code


@pytest.mark.parametrize("bad_gate_id", ["G00_UNKNOWN", "G15_EMPIRICAL", "g01_schema", "", None])
def test_invalid_gate_identifiers_rejected(bad_gate_id):
    with pytest.raises(ValidationError):
        GateResult(gate_id=bad_gate_id, outcome="PASS", blocking=True)


@pytest.mark.parametrize("bad_outcome", ["pass", "Pass", "fail", "inconclusive", "not_applicable", "ERROR", None])
def test_invalid_outcome_capitalization_and_values_rejected(bad_outcome):
    with pytest.raises(ValidationError):
        GateResult(gate_id="G01_SCHEMA", outcome=bad_outcome, blocking=True)


@pytest.mark.parametrize("bad_blocking", [1, 0, "true", "false", None])
def test_strict_boolean_blocking_validation(bad_blocking):
    with pytest.raises(ValidationError):
        GateResult(gate_id="G01_SCHEMA", outcome="PASS", blocking=bad_blocking)


@pytest.mark.parametrize("missing_field", ["gate_id", "outcome", "blocking"])
def test_missing_required_fields_rejected(missing_field):
    payload = {"gate_id": "G01_SCHEMA", "outcome": "PASS", "blocking": True}
    del payload[missing_field]

    with pytest.raises(ValidationError):
        GateResult(**payload)


def test_unexpected_fields_and_raw_exception_strings_rejected():
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            raw_error="/restricted/holdout.parquet leaked",
        )


# ---------------------------------------------------------------------------
# Outcome/feedback structural consistency rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_code", ["UNKNOWN_CODE", "", 123])
def test_unknown_feedback_codes_rejected(bad_code):
    with pytest.raises(ValidationError):
        GateResult(gate_id="G01_SCHEMA", outcome="FAIL", blocking=True, feedback_code=bad_code)


@pytest.mark.parametrize("outcome", ["PASS", "FAIL", "INCONCLUSIVE", "NOT_APPLICABLE"])
def test_aggregate_success_code_rejected_on_individual_gate_results(outcome):
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome=outcome,
            blocking=True,
            feedback_code=AGGREGATE_FEEDBACK_CODE,
        )


@pytest.mark.parametrize("outcome", ["FAIL", "INCONCLUSIVE"])
def test_fail_and_inconclusive_without_feedback_code_rejected(outcome):
    with pytest.raises(ValidationError):
        GateResult(gate_id="G01_SCHEMA", outcome=outcome, blocking=True)

    with pytest.raises(ValidationError):
        GateResult(gate_id="G01_SCHEMA", outcome=outcome, blocking=True, feedback_code=None)


@pytest.mark.parametrize("outcome", ["PASS", "NOT_APPLICABLE"])
def test_pass_and_not_applicable_with_failure_feedback_code_rejected(outcome):
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome=outcome,
            blocking=True,
            feedback_code="ARTIFACT_INTEGRITY_FAILED",
        )


# ---------------------------------------------------------------------------
# Safe context, evidence reference, immutability, and boundary revalidation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["evidence_status", "check_status"])
@pytest.mark.parametrize("value", ALL_CONTEXT_VALUES)
def test_valid_safe_context_entries_accepted(key, value):
    entry = GateContextEntry(key=key, value=value)
    res = GateResult(
        gate_id="G02_LINEAGE",
        outcome="PASS",
        blocking=True,
        safe_context=(entry,),
        evidence_reference="ev-001",
    )
    assert res.safe_context == (entry,)
    assert res.evidence_reference == "ev-001"


@pytest.mark.parametrize("bad_key", ["path", "patient_id", "raw_error", "secret", ""])
def test_unknown_context_keys_rejected(bad_key):
    with pytest.raises(ValidationError):
        GateContextEntry(key=bad_key, value="AVAILABLE")


@pytest.mark.parametrize("bad_value", ["C:/secret/path", "Traceback...", "OK", "available", ""])
def test_unknown_context_values_rejected(bad_value):
    with pytest.raises(ValidationError):
        GateContextEntry(key="check_status", value=bad_value)


def test_duplicate_context_keys_rejected():
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            safe_context=(
                GateContextEntry(key="check_status", value="VERIFIED"),
                GateContextEntry(key="check_status", value="MATCHED"),
            ),
        )


@pytest.mark.parametrize(
    "bad_ref",
    ["", "con", "EV-001", "campaign-001/pipeline.joblib", r"C:\secret\file.txt", "raw error msg"],
)
def test_invalid_evidence_reference_and_raw_paths_rejected(bad_ref):
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G03_ARTIFACT",
            outcome="PASS",
            blocking=True,
            evidence_reference=bad_ref,
        )


def test_context_immutability_and_strict_tuple_enforcement():
    entry = GateContextEntry(key="evidence_status", value="AVAILABLE")
    res = GateResult(
        gate_id="G01_SCHEMA",
        outcome="PASS",
        blocking=True,
        safe_context=(entry,),
    )

    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            safe_context=[entry],  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        res.outcome = "FAIL"

    with pytest.raises(ValidationError):
        res.safe_context[0].value = "MISSING"

    with pytest.raises(AttributeError):
        res.safe_context.append(entry)  # type: ignore[attr-defined]


def test_boundary_revalidation_rejects_corrupted_construct_copy_and_non_model_inputs():
    corrupted_ctx = GateContextEntry.model_construct(key="bad_key", value="bad_val")
    corrupted_res = GateResult.model_construct(
        gate_id="G01_SCHEMA",
        outcome="PASS",
        blocking=True,
        safe_context=(corrupted_ctx,),
    )
    with pytest.raises(ValidationError):
        validate_gate_result(corrupted_res)

    valid_res = GateResult(gate_id="G01_SCHEMA", outcome="PASS", blocking=True)
    copied_bad = valid_res.model_copy(update={"outcome": "FAIL", "feedback_code": None})
    with pytest.raises(ValidationError):
        validate_gate_result(copied_bad)

    with pytest.raises(GateResultValidationError) as exc_info:
        validate_gate_result({"gate_id": "G01_SCHEMA", "secret": "/holdout.csv"})  # type: ignore[arg-type]
    assert "/holdout.csv" not in str(exc_info.value)

    assert validate_gate_result(valid_res) == valid_res


def test_gate_result_json_round_trip():
    res = GateResult(
        gate_id="G07_DATASET",
        outcome="FAIL",
        blocking=True,
        feedback_code="DATASET_MISMATCH",
        safe_context=(
            GateContextEntry(key="evidence_status", value="AVAILABLE"),
            GateContextEntry(key="check_status", value="MISMATCHED"),
        ),
        evidence_reference="ev-dataset-001",
    )
    serialized = res.model_dump_json()
    rehydrated = GateResult.model_validate_json(serialized)
    assert rehydrated == res
    assert isinstance(rehydrated.safe_context, tuple)

    bad_json_dict = json.loads(serialized)
    bad_json_dict["feedback_code"] = AGGREGATE_FEEDBACK_CODE
    with pytest.raises(ValidationError):
        GateResult.model_validate_json(json.dumps(bad_json_dict))


# ---------------------------------------------------------------------------
# Characterization tests (structural validity != runtime governance)
# ---------------------------------------------------------------------------


def test_characterization_pass_gate_does_not_prove_evidence_checked():
    """Characterization: PASS without context or evidence_reference is structurally valid."""
    res = validate_gate_result(
        GateResult(gate_id="G03_ARTIFACT", outcome="PASS", blocking=True)
    )
    assert res.outcome == "PASS"
    assert res.safe_context == ()
    assert res.evidence_reference is None


def test_characterization_blocking_false_is_not_permission_to_disable_mandatory_gate():
    """Characterization: blocking=False is structurally accepted; trusted policy must enforce mandatory gates."""
    res = validate_gate_result(
        GateResult(
            gate_id="G11_AUTHORIZATION",
            outcome="FAIL",
            blocking=False,
            feedback_code="VALIDATION_NOT_AUTHORIZED",
        )
    )
    assert res.blocking is False


def test_characterization_not_applicable_does_not_prove_trusted_applicability():
    """Characterization: NOT_APPLICABLE is structurally accepted; trusted policy determines applicability."""
    res = validate_gate_result(
        GateResult(gate_id="G12_LEAKAGE", outcome="NOT_APPLICABLE", blocking=True)
    )
    assert res.outcome == "NOT_APPLICABLE"


def test_characterization_gate_result_does_not_establish_overall_verdict():
    """Characterization: individual GateResult carries no aggregate verdict or ALL_REQUIRED_GATES_PASSED."""
    res = validate_gate_result(
        GateResult(gate_id="G01_SCHEMA", outcome="PASS", blocking=True)
    )
    assert not hasattr(res, "verdict")
    assert res.feedback_code != AGGREGATE_FEEDBACK_CODE
