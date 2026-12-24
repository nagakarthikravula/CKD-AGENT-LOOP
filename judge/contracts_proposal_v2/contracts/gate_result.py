"""Provisional integrity gate result contracts for the isolated Judge V2 proposal.

These types represent an isolated Judge-local integrity-gate subset and are
NOT authoritative shared V4 schemas. They do not evaluate gates, compute
empirical thresholds, or aggregate overall Judge verdicts.
"""

from typing import Literal

from pydantic import StrictBool, model_validator

from contracts.common import PortableId, StrictContract


GateOutcome = Literal[
    "PASS",
    "FAIL",
    "INCONCLUSIVE",
    "NOT_APPLICABLE",
]

IntegrityGateId = Literal[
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

GateFeedbackCode = Literal[
    "ALL_REQUIRED_GATES_PASSED",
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

AGGREGATE_FEEDBACK_CODE = "ALL_REQUIRED_GATES_PASSED"

GateContextKey = Literal[
    "evidence_status",
    "check_status",
]

GateContextValue = Literal[
    "AVAILABLE",
    "MISSING",
    "VERIFIED",
    "UNVERIFIED",
    "MATCHED",
    "MISMATCHED",
    "NOT_APPLICABLE",
]


class GateResultValidationError(ValueError):
    """Controlled structural validation error for GateResult boundaries."""


class GateContextEntry(StrictContract):
    """Restricted immutable key-value context entry for integrity gate results."""

    key: GateContextKey
    value: GateContextValue


class GateResult(StrictContract):
    """Provisional individual integrity gate result contract.

    ``feedback_code`` is provisionally nullable (``None``) for ``PASS`` and
    ``NOT_APPLICABLE`` outcomes pending full per-gate taxonomy coordination.
    """

    gate_id: IntegrityGateId
    outcome: GateOutcome
    blocking: StrictBool
    feedback_code: GateFeedbackCode | None = None
    safe_context: tuple[GateContextEntry, ...] = ()
    evidence_reference: PortableId | None = None

    @model_validator(mode="after")
    def _validate_outcome_feedback_and_context(self) -> "GateResult":
        if self.feedback_code == AGGREGATE_FEEDBACK_CODE:
            raise ValueError(
                "Aggregate feedback_code is not permitted on individual GateResult"
            )

        if self.outcome in ("PASS", "NOT_APPLICABLE"):
            if self.feedback_code is not None:
                raise ValueError(
                    "PASS and NOT_APPLICABLE outcomes must not carry a failure feedback_code"
                )
        elif self.feedback_code is None:
            raise ValueError(
                "FAIL and INCONCLUSIVE outcomes require a non-aggregate feedback_code"
            )

        seen_keys: set[str] = set()
        for entry in self.safe_context:
            if entry.key in seen_keys:
                raise ValueError("Duplicate safe_context keys are not permitted")
            seen_keys.add(entry.key)

        return self


def validate_gate_result(
    result: GateResult,
) -> GateResult:
    """Structurally revalidate a GateResult and its nested context entries."""
    if not isinstance(result, GateResult):
        raise GateResultValidationError(
            "GateResult validation failed: invalid result type"
        )
    return GateResult.model_validate(result)
