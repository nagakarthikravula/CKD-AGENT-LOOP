"""Provisional independent final evaluation contracts for the isolated Judge V2 proposal.

These types define strict structural contracts, immutable taxonomies, and pure
boundary validators for Phase 2 — Step 2.5.8 (under M3-DEV-010 and amendment
M3-DEV-010-A01). They are NOT authoritative shared V4 schemas.

Structural validation or correspondence checking in this module does NOT
verify optimization closure, confirm operator authorization, access restricted
datasets, load model artifacts, compute empirical metrics, reserve final
evaluation allowance, or publish terminal results.
"""

from types import MappingProxyType
from typing import Any, Literal, get_args

from pydantic import (
    ModelWrapValidatorHandler,
    StrictBool,
    ValidationInfo,
    model_validator,
)

from contracts.common import (
    NonNegativeFloat,
    PortableId,
    SchemaVersion,
    Sha256Hex,
    StrictContract,
)
from contracts.frozen_candidates import (
    FrozenBaseline,
    FrozenChampion,
    InitialCampaignFrozenBaseline,
    InitialCampaignFrozenChampion,
    validate_frozen_baseline,
    validate_frozen_candidate_pair,
    validate_frozen_champion,
    validate_initial_campaign_frozen_baseline,
    validate_initial_campaign_frozen_candidate_pair,
    validate_initial_campaign_frozen_champion,
)
from contracts.gate_result import GateContextEntry, GateOutcome
from contracts.judge_feedback import JudgeExecutionStatus, JudgeVerdict


FinalEvaluationScope = Literal["FINAL"]

FinalCampaignTerminalStatus = Literal[
    "FINAL_APPROVED",
    "FINAL_REJECTED",
    "FINAL_INCONCLUSIVE",
    "FINAL_FAILED_OR_UNKNOWN",
]

FinalGateId = Literal[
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
    "F01_OPTIMIZATION_CLOSURE",
    "F02_FROZEN_CHAMPION",
    "F03_FROZEN_BASELINE",
    "F04_PERFORMANCE",
    "F05_BASELINE_COMPARISON",
    "F06_GENERALIZATION",
    "F07_CALIBRATION",
    "F08_GATE_CONFIGURATION",
]

FinalGateFeedbackCode = Literal[
    "INVALID_FINAL_REQUEST",
    "UNSUPPORTED_SCHEMA_VERSION",
    "CHAMPION_NOT_FROZEN",
    "FROZEN_CHAMPION_MISMATCH",
    "FROZEN_BASELINE_MISMATCH",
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
    "PERFORMANCE_GATE_FAILED",
    "BASELINE_COMPARISON_FAILED",
    "GENERALIZATION_GATE_FAILED",
    "CALIBRATION_GATE_FAILED",
    "GATE_CONFIGURATION_INCOMPLETE",
    "OPTIMIZATION_NOT_CLOSED",
    "REPRODUCIBILITY_EVIDENCE_INCOMPLETE",
    "FINAL_EVALUATION_NOT_AUTHORIZED",
]

FinalFeedbackCode = Literal[
    "INVALID_FINAL_REQUEST",
    "UNSUPPORTED_SCHEMA_VERSION",
    "CHAMPION_NOT_FROZEN",
    "FROZEN_CHAMPION_MISMATCH",
    "FROZEN_BASELINE_MISMATCH",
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
    "PERFORMANCE_GATE_FAILED",
    "BASELINE_COMPARISON_FAILED",
    "GENERALIZATION_GATE_FAILED",
    "CALIBRATION_GATE_FAILED",
    "GATE_CONFIGURATION_INCOMPLETE",
    "OPTIMIZATION_NOT_CLOSED",
    "REPRODUCIBILITY_EVIDENCE_INCOMPLETE",
    "FINAL_EVALUATION_NOT_AUTHORIZED",
    "FINAL_EVALUATION_ALREADY_RESERVED",
    "FINAL_EVALUATION_ALREADY_CONSUMED",
    "FINAL_EVALUATION_IDENTITY_CONFLICT",
    "FINAL_EVALUATION_INTERRUPTED",
    "FINAL_EVALUATION_FAILED",
    "FINAL_RECONCILIATION_REQUIRED",
    "TRACKING_FAILED",
    "FINAL_APPROVED",
    "FINAL_REJECTED",
    "FINAL_INCONCLUSIVE",
    "FINAL_FAILED_OR_UNKNOWN",
]

PublicFinalFeedbackCode = Literal[
    "FINAL_APPROVED",
    "FINAL_REJECTED",
    "FINAL_INCONCLUSIVE",
    "FINAL_FAILED_OR_UNKNOWN",
]

_FINAL_TERMINAL_STATUS_VALUES: frozenset[str] = frozenset(
    get_args(FinalCampaignTerminalStatus)
)

_FINAL_DECISION_MATRIX: frozenset[
    tuple[JudgeExecutionStatus, JudgeVerdict, FinalCampaignTerminalStatus]
] = frozenset(
    {
        ("COMPLETED", "PASS", "FINAL_APPROVED"),
        ("COMPLETED", "FAIL", "FINAL_REJECTED"),
        ("COMPLETED", "INCONCLUSIVE", "FINAL_INCONCLUSIVE"),
        ("REJECTED", "FAIL", "FINAL_REJECTED"),
        ("REJECTED", "INCONCLUSIVE", "FINAL_INCONCLUSIVE"),
        ("FAILED", "INCONCLUSIVE", "FINAL_FAILED_OR_UNKNOWN"),
    }
)

_EMPIRICAL_FINAL_GATE_IDS: frozenset[str] = frozenset(
    {
        "F04_PERFORMANCE",
        "F05_BASELINE_COMPARISON",
        "F06_GENERALIZATION",
        "F07_CALIBRATION",
    }
)

FINAL_GATE_FEEDBACK_COMPATIBILITY: MappingProxyType[
    FinalGateId, frozenset[FinalGateFeedbackCode]
] = MappingProxyType(
    {
        "G01_SCHEMA": frozenset(
            {"INVALID_FINAL_REQUEST", "UNSUPPORTED_SCHEMA_VERSION"}
        ),
        "G02_LINEAGE": frozenset(
            {
                "FROZEN_CHAMPION_MISMATCH",
                "FROZEN_BASELINE_MISMATCH",
                "PROVENANCE_MISMATCH",
            }
        ),
        "G03_ARTIFACT": frozenset(
            {"ARTIFACT_NOT_FOUND", "ARTIFACT_INTEGRITY_FAILED"}
        ),
        "G04_PROVENANCE": frozenset(
            {"PROVENANCE_MISMATCH", "PROVENANCE_INCOMPLETE"}
        ),
        "G05_ORIGIN": frozenset({"ARTIFACT_ORIGIN_UNTRUSTED"}),
        "G06_FEATURES": frozenset({"FEATURE_SCHEMA_MISMATCH"}),
        "G07_DATASET": frozenset({"DATASET_MISMATCH"}),
        "G08_PROTOCOL": frozenset({"UNSUPPORTED_EVALUATION_PROTOCOL"}),
        "G09_CONFIGURATION": frozenset({"CONFIGURATION_POLICY_VIOLATION"}),
        "G10_PROBABILITIES": frozenset({"INVALID_PROBABILITIES"}),
        "G11_AUTHORIZATION": frozenset({"FINAL_EVALUATION_NOT_AUTHORIZED"}),
        "G12_LEAKAGE": frozenset(
            {"LEAKAGE_DETECTED", "LEAKAGE_EVIDENCE_INCOMPLETE"}
        ),
        "G13_REPRODUCIBILITY": frozenset({"REPRODUCIBILITY_EVIDENCE_INCOMPLETE"}),
        "G14_METRIC_CONSISTENCY": frozenset(
            {"METRIC_MISMATCH", "UNDEFINED_REQUIRED_METRIC"}
        ),
        "F01_OPTIMIZATION_CLOSURE": frozenset({"OPTIMIZATION_NOT_CLOSED"}),
        "F02_FROZEN_CHAMPION": frozenset(
            {"CHAMPION_NOT_FROZEN", "FROZEN_CHAMPION_MISMATCH"}
        ),
        "F03_FROZEN_BASELINE": frozenset({"FROZEN_BASELINE_MISMATCH"}),
        "F04_PERFORMANCE": frozenset(
            {"PERFORMANCE_GATE_FAILED", "UNDEFINED_REQUIRED_METRIC"}
        ),
        "F05_BASELINE_COMPARISON": frozenset(
            {"BASELINE_COMPARISON_FAILED", "UNDEFINED_REQUIRED_METRIC"}
        ),
        "F06_GENERALIZATION": frozenset(
            {"GENERALIZATION_GATE_FAILED", "UNDEFINED_REQUIRED_METRIC"}
        ),
        "F07_CALIBRATION": frozenset(
            {"CALIBRATION_GATE_FAILED", "UNDEFINED_REQUIRED_METRIC"}
        ),
        "F08_GATE_CONFIGURATION": frozenset({"GATE_CONFIGURATION_INCOMPLETE"}),
    }
)


class FinalEvaluationContractValidationError(ValueError):
    """Controlled validation error raised on independent final evaluation contract failures."""


def _normalize_gate_dict_for_json(data: Any) -> Any:
    """Normalize JSON list containers for FinalGateResult.safe_context in JSON mode only."""
    if isinstance(data, dict) and isinstance(data.get("safe_context"), list):
        return {**data, "safe_context": tuple(data["safe_context"])}
    return data


def _verify_policy_and_candidate_pair(
    judge_policy_version: PortableId,
    frozen_champion: FrozenChampion,
    frozen_baseline: FrozenBaseline | None,
) -> None:
    """Validate frozen champion/baseline contracts, Judge policy alignment, and pair consistency."""
    validated_champion = validate_frozen_champion(frozen_champion)
    if judge_policy_version != validated_champion.judge_policy_version:
        raise ValueError(
            "judge_policy_version must match frozen_champion.judge_policy_version"
        )
    if frozen_baseline is not None:
        validated_baseline = validate_frozen_baseline(frozen_baseline)
        if judge_policy_version != validated_baseline.judge_policy_version:
            raise ValueError(
                "judge_policy_version must match frozen_baseline.judge_policy_version"
            )
        validate_frozen_candidate_pair(validated_champion, validated_baseline)


def _verify_frozen_candidate_fields_equal(
    left: FrozenChampion | FrozenBaseline,
    right: FrozenChampion | FrozenBaseline,
    specific_fields: tuple[str, ...],
    error_prefix: str,
) -> None:
    """Compare all declared top-level and candidate_reference fields across two frozen records."""
    for field_name in specific_fields:
        if getattr(left, field_name) != getattr(right, field_name):
            raise FinalEvaluationContractValidationError(
                f"{error_prefix}: {field_name}"
            )

    left_ref = left.candidate_reference
    right_ref = right.candidate_reference
    for ident_field in ("campaign_id", "run_id", "experiment_id", "attempt"):
        if getattr(left_ref.identity, ident_field) != getattr(
            right_ref.identity, ident_field
        ):
            raise FinalEvaluationContractValidationError(
                f"{error_prefix}: {ident_field}"
            )

    for ref_field in (
        "artifact_id",
        "artifact_uri",
        "artifact_sha256",
        "provenance_sha256",
        "split_manifest_id",
    ):
        if getattr(left_ref, ref_field) != getattr(right_ref, ref_field):
            raise FinalEvaluationContractValidationError(
                f"{error_prefix}: {ref_field}"
            )


_CHAMPION_DECLARED_FIELDS: tuple[str, ...] = (
    "schema_version",
    "freeze_id",
    "dataset_fingerprint",
    "training_protocol_version",
    "development_protocol_version",
    "validation_protocol_version",
    "validation_evaluation_id",
    "judge_policy_version",
    "selection_policy_version",
    "decision_threshold",
    "frozen_at_utc",
)

_BASELINE_DECLARED_FIELDS: tuple[str, ...] = (
    "schema_version",
    "baseline_freeze_id",
    "dataset_fingerprint",
    "training_protocol_version",
    "development_protocol_version",
    "validation_protocol_version",
    "validation_evaluation_id",
    "judge_policy_version",
    "decision_threshold",
    "frozen_at_utc",
)


class FinalGateResult(StrictContract):
    """Provisional Judge-private integrity and empirical final evaluation gate result."""

    gate_id: FinalGateId
    outcome: GateOutcome
    blocking: StrictBool
    feedback_code: FinalGateFeedbackCode | None = None
    safe_context: tuple[GateContextEntry, ...] = ()
    evidence_reference: PortableId | None = None

    @model_validator(mode="wrap")
    @classmethod
    def _normalize_json_context_tuple(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["FinalGateResult"],
        info: ValidationInfo,
    ) -> "FinalGateResult":
        """Normalize JSON arrays to tuples in JSON mode while keeping Python mode strict."""
        if info.mode == "json":
            return handler(_normalize_gate_dict_for_json(data))
        return handler(data)

    @model_validator(mode="after")
    def _validate_gate_outcome_compatibility_and_context(self) -> "FinalGateResult":
        if self.outcome in ("PASS", "NOT_APPLICABLE"):
            if self.feedback_code is not None:
                raise ValueError(
                    "PASS and NOT_APPLICABLE final gate outcomes must not carry a feedback_code"
                )
        else:
            if self.feedback_code is None:
                raise ValueError(
                    "FAIL and INCONCLUSIVE final gate outcomes require a non-null feedback_code"
                )
            permitted_codes = FINAL_GATE_FEEDBACK_COMPATIBILITY[self.gate_id]
            if self.feedback_code not in permitted_codes:
                raise ValueError(
                    "FinalGateResult feedback_code is not permitted for the specified gate_id"
                )

        seen_keys: set[str] = set()
        for entry in self.safe_context:
            if entry.key in seen_keys:
                raise ValueError("Duplicate safe_context keys are not permitted")
            seen_keys.add(entry.key)

        return self


class FinalEvaluationRequest(StrictContract):
    """Provisional independent final evaluation request envelope (FINAL scope only)."""

    schema_version: SchemaVersion = "1.0.0"
    final_evaluation_id: PortableId
    frozen_champion: FrozenChampion
    frozen_baseline: FrozenBaseline | None = None
    evaluation_scope: FinalEvaluationScope
    final_evaluation_protocol_version: PortableId
    judge_policy_version: PortableId
    authorization_id: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_request_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["FinalEvaluationRequest"],
    ) -> "FinalEvaluationRequest":
        """Preserve subclass restrictions when initial final requests cross general boundaries."""
        if cls is FinalEvaluationRequest and isinstance(
            data, InitialCampaignFinalEvaluationRequest
        ):
            InitialCampaignFinalEvaluationRequest.model_validate(data)
        return handler(data)

    @model_validator(mode="after")
    def _validate_request_policy_and_pair(self) -> "FinalEvaluationRequest":
        _verify_policy_and_candidate_pair(
            self.judge_policy_version,
            self.frozen_champion,
            self.frozen_baseline,
        )
        return self


class InitialCampaignFinalEvaluationRequest(FinalEvaluationRequest):
    """Strict specialization requiring non-null initial baseline and attempt 1-2 / threshold 0.5."""

    frozen_champion: InitialCampaignFrozenChampion
    frozen_baseline: InitialCampaignFrozenBaseline

    @model_validator(mode="before")
    @classmethod
    def _validate_general_request_under_initial_policy(cls, data: Any) -> Any:
        """Fully validate general requests before converting to initial-campaign policy."""
        if type(data) is FinalEvaluationRequest:
            validated = validate_final_evaluation_request(data)
            return validated.model_dump()
        return data


class PrivateFinalEvaluationRecord(StrictContract):
    """Provisional Judge-private independent final evaluation outcome and evidence references."""

    schema_version: SchemaVersion = "1.0.0"
    final_evaluation_id: PortableId
    frozen_champion: FrozenChampion
    frozen_baseline: FrozenBaseline | None = None
    evaluation_scope: FinalEvaluationScope
    final_evaluation_protocol_version: PortableId
    judge_policy_version: PortableId

    execution_status: JudgeExecutionStatus
    verdict: JudgeVerdict
    campaign_terminal_status: FinalCampaignTerminalStatus

    final_dataset_identity: Sha256Hex | None = None
    champion_metrics_report_sha256: Sha256Hex | None = None
    baseline_metrics_report_sha256: Sha256Hex | None = None

    gate_results: tuple[FinalGateResult, ...] = ()
    feedback_codes: tuple[FinalFeedbackCode, ...]

    audit_reference: PortableId
    mlflow_run_id: PortableId | None = None
    duration_seconds: NonNegativeFloat | None = None

    @model_validator(mode="wrap")
    @classmethod
    def _prevent_unsafe_private_record_widening(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["PrivateFinalEvaluationRecord"],
        info: ValidationInfo,
    ) -> "PrivateFinalEvaluationRecord":
        """Preserve subclass limits and normalize JSON arrays in JSON mode only."""
        if cls is PrivateFinalEvaluationRecord and isinstance(
            data, InitialCampaignPrivateFinalEvaluationRecord
        ):
            InitialCampaignPrivateFinalEvaluationRecord.model_validate(data)
        if info.mode == "json" and isinstance(data, dict):
            normalized = dict(data)
            if isinstance(normalized.get("feedback_codes"), list):
                normalized["feedback_codes"] = tuple(normalized["feedback_codes"])
            if isinstance(normalized.get("gate_results"), list):
                normalized["gate_results"] = tuple(
                    _normalize_gate_dict_for_json(gate)
                    for gate in normalized["gate_results"]
                )
            return handler(normalized)
        return handler(data)

    @model_validator(mode="after")
    def _validate_private_record_consistency(self) -> "PrivateFinalEvaluationRecord":
        _verify_policy_and_candidate_pair(
            self.judge_policy_version,
            self.frozen_champion,
            self.frozen_baseline,
        )

        if (
            self.execution_status,
            self.verdict,
            self.campaign_terminal_status,
        ) not in _FINAL_DECISION_MATRIX:
            raise ValueError(
                "Invalid final decision combination of execution_status, verdict, and campaign_terminal_status"
            )

        self._validate_evidence_references()
        self._validate_gates_and_feedback()
        return self

    def _validate_evidence_references(self) -> None:
        if (
            self.champion_metrics_report_sha256 is not None
            or self.baseline_metrics_report_sha256 is not None
        ) and self.final_dataset_identity is None:
            raise ValueError(
                "final_dataset_identity is required whenever a metrics report hash is present"
            )

        if (
            self.frozen_baseline is None
            and self.baseline_metrics_report_sha256 is not None
        ):
            raise ValueError(
                "baseline_metrics_report_sha256 is not permitted when frozen_baseline is absent"
            )

        if self.execution_status == "COMPLETED":
            if self.final_dataset_identity is None:
                raise ValueError(
                    "COMPLETED final record requires final_dataset_identity"
                )
            if self.champion_metrics_report_sha256 is None:
                raise ValueError(
                    "COMPLETED final record requires champion_metrics_report_sha256"
                )
            if (
                self.frozen_baseline is not None
                and self.baseline_metrics_report_sha256 is None
            ):
                raise ValueError(
                    "COMPLETED final record with frozen_baseline requires baseline_metrics_report_sha256"
                )
        elif self.execution_status == "REJECTED":
            if (
                self.final_dataset_identity is not None
                or self.champion_metrics_report_sha256 is not None
                or self.baseline_metrics_report_sha256 is not None
            ):
                raise ValueError(
                    "REJECTED final record must not include final dataset identity or empirical report hashes"
                )

    def _validate_gates_and_feedback(self) -> None:
        if not self.feedback_codes:
            raise ValueError("feedback_codes must not be empty")
        if len(set(self.feedback_codes)) != len(self.feedback_codes):
            raise ValueError("Duplicate feedback_codes are not permitted")

        terminal_codes = [
            code
            for code in self.feedback_codes
            if code in _FINAL_TERMINAL_STATUS_VALUES
        ]
        if terminal_codes != [self.campaign_terminal_status]:
            raise ValueError(
                "feedback_codes must contain exactly one terminal code matching campaign_terminal_status"
            )

        seen_gate_ids: set[str] = set()
        has_blocking_pass = False
        has_blocking_fail = False
        has_blocking_inconclusive = False
        has_blocking_not_applicable = False

        for gate in self.gate_results:
            if gate.gate_id in seen_gate_ids:
                raise ValueError("Duplicate gate_results gate_id values are not permitted")
            seen_gate_ids.add(gate.gate_id)

            if self.execution_status == "REJECTED" and gate.gate_id in _EMPIRICAL_FINAL_GATE_IDS:
                raise ValueError(
                    "REJECTED final record must not contain empirical final gate entries"
                )

            if (
                self.execution_status == "COMPLETED"
                and gate.gate_id == "F05_BASELINE_COMPARISON"
                and gate.outcome in ("PASS", "FAIL")
                and (
                    self.frozen_baseline is None
                    or self.baseline_metrics_report_sha256 is None
                )
            ):
                raise ValueError(
                    "COMPLETED F05_BASELINE_COMPARISON PASS or FAIL requires frozen_baseline and baseline_metrics_report_sha256"
                )

            if gate.feedback_code is not None and gate.feedback_code not in self.feedback_codes:
                raise ValueError(
                    "Non-null FinalGateResult feedback_code must appear in feedback_codes"
                )

            if gate.blocking:
                if gate.outcome == "PASS":
                    has_blocking_pass = True
                elif gate.outcome == "FAIL":
                    has_blocking_fail = True
                elif gate.outcome == "INCONCLUSIVE":
                    has_blocking_inconclusive = True
                elif gate.outcome == "NOT_APPLICABLE":
                    has_blocking_not_applicable = True

        if self.campaign_terminal_status == "FINAL_APPROVED":
            if not self.gate_results:
                raise ValueError("FINAL_APPROVED requires non-empty gate_results")
            if not has_blocking_pass:
                raise ValueError("FINAL_APPROVED requires at least one blocking PASS gate")
            if (
                has_blocking_fail
                or has_blocking_inconclusive
                or has_blocking_not_applicable
            ):
                raise ValueError(
                    "FINAL_APPROVED must not contain blocking FAIL, INCONCLUSIVE, or NOT_APPLICABLE gates"
                )
            if self.feedback_codes != ("FINAL_APPROVED",):
                raise ValueError(
                    "FINAL_APPROVED requires feedback_codes to equal ('FINAL_APPROVED',)"
                )
        elif self.campaign_terminal_status == "FINAL_REJECTED":
            if not has_blocking_fail:
                raise ValueError(
                    "FINAL_REJECTED requires at least one recorded blocking FAIL gate"
                )
        elif self.campaign_terminal_status == "FINAL_INCONCLUSIVE":
            if has_blocking_fail:
                raise ValueError(
                    "FINAL_INCONCLUSIVE must not hide a recorded blocking FAIL gate"
                )


class InitialCampaignPrivateFinalEvaluationRecord(PrivateFinalEvaluationRecord):
    """Strict specialization requiring non-null initial baseline and attempt 1-2 / threshold 0.5."""

    frozen_champion: InitialCampaignFrozenChampion
    frozen_baseline: InitialCampaignFrozenBaseline

    @model_validator(mode="before")
    @classmethod
    def _validate_general_private_record_under_initial_policy(cls, data: Any) -> Any:
        """Fully validate general private records before converting to initial-campaign policy."""
        if type(data) is PrivateFinalEvaluationRecord:
            validated = validate_private_final_evaluation_record(data)
            return validated.model_dump()
        return data


class PublicFinalEvaluationResult(StrictContract):
    """Strictly allowlisted Agent-facing terminal projection of final evaluation outcome."""

    schema_version: SchemaVersion = "1.0.0"
    campaign_id: PortableId
    freeze_id: PortableId
    final_evaluation_id: PortableId
    artifact_id: PortableId
    artifact_sha256: Sha256Hex
    final_evaluation_protocol_version: PortableId
    execution_status: JudgeExecutionStatus
    verdict: JudgeVerdict
    campaign_terminal_status: FinalCampaignTerminalStatus
    feedback_codes: tuple[PublicFinalFeedbackCode, ...]
    audit_reference: PortableId

    @model_validator(mode="wrap")
    @classmethod
    def _normalize_json_feedback_codes(
        cls,
        data: Any,
        handler: ModelWrapValidatorHandler["PublicFinalEvaluationResult"],
        info: ValidationInfo,
    ) -> "PublicFinalEvaluationResult":
        """Normalize JSON arrays to tuples in JSON mode while keeping Python mode strict."""
        if (
            info.mode == "json"
            and isinstance(data, dict)
            and isinstance(data.get("feedback_codes"), list)
        ):
            return handler({**data, "feedback_codes": tuple(data["feedback_codes"])})
        return handler(data)

    @model_validator(mode="after")
    def _validate_public_decision_consistency(self) -> "PublicFinalEvaluationResult":
        if (
            self.execution_status,
            self.verdict,
            self.campaign_terminal_status,
        ) not in _FINAL_DECISION_MATRIX:
            raise ValueError(
                "Invalid public final decision combination of execution_status, verdict, and campaign_terminal_status"
            )
        if (
            len(self.feedback_codes) != 1
            or self.feedback_codes[0] != self.campaign_terminal_status
        ):
            raise ValueError(
                "Public feedback_codes must contain exactly one code matching campaign_terminal_status"
            )
        return self


# ---------------------------------------------------------------------------
# Standalone boundary revalidation helpers
# ---------------------------------------------------------------------------


def validate_final_gate_result(gate: FinalGateResult) -> FinalGateResult:
    """Structurally revalidate FinalGateResult and nested GateContextEntry items."""
    if not isinstance(gate, FinalGateResult):
        raise FinalEvaluationContractValidationError(
            "FinalGateResult validation failed: invalid gate type"
        )
    validated = FinalGateResult.model_validate(gate)
    for entry in validated.safe_context:
        GateContextEntry.model_validate(entry)
    return validated


def validate_final_evaluation_request(
    request: FinalEvaluationRequest,
) -> FinalEvaluationRequest:
    """Structurally revalidate FinalEvaluationRequest while preserving initial-campaign specialization."""
    if not isinstance(request, FinalEvaluationRequest):
        raise FinalEvaluationContractValidationError(
            "FinalEvaluationRequest validation failed: invalid request type"
        )
    request_model = (
        InitialCampaignFinalEvaluationRequest
        if isinstance(request, InitialCampaignFinalEvaluationRequest)
        else FinalEvaluationRequest
    )
    validated = request_model.model_validate(request)
    validate_frozen_champion(validated.frozen_champion)
    if validated.frozen_baseline is not None:
        validate_frozen_baseline(validated.frozen_baseline)
        validate_frozen_candidate_pair(
            validated.frozen_champion,
            validated.frozen_baseline,
        )
    return validated


def validate_initial_campaign_final_evaluation_request(
    request: FinalEvaluationRequest,
) -> InitialCampaignFinalEvaluationRequest:
    """Structurally revalidate FinalEvaluationRequest under initial-campaign policy bounds."""
    if not isinstance(request, FinalEvaluationRequest):
        raise FinalEvaluationContractValidationError(
            "InitialCampaignFinalEvaluationRequest validation failed: invalid request type"
        )
    validated = InitialCampaignFinalEvaluationRequest.model_validate(request)
    validate_initial_campaign_frozen_champion(validated.frozen_champion)
    validate_initial_campaign_frozen_baseline(validated.frozen_baseline)
    validate_initial_campaign_frozen_candidate_pair(
        validated.frozen_champion,
        validated.frozen_baseline,
    )
    return validated


def validate_private_final_evaluation_record(
    record: PrivateFinalEvaluationRecord,
) -> PrivateFinalEvaluationRecord:
    """Structurally revalidate PrivateFinalEvaluationRecord while preserving initial-campaign specialization."""
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "PrivateFinalEvaluationRecord validation failed: invalid record type"
        )
    record_model = (
        InitialCampaignPrivateFinalEvaluationRecord
        if isinstance(record, InitialCampaignPrivateFinalEvaluationRecord)
        else PrivateFinalEvaluationRecord
    )
    validated = record_model.model_validate(record)
    validate_frozen_champion(validated.frozen_champion)
    if validated.frozen_baseline is not None:
        validate_frozen_baseline(validated.frozen_baseline)
        validate_frozen_candidate_pair(
            validated.frozen_champion,
            validated.frozen_baseline,
        )
    for gate in validated.gate_results:
        validate_final_gate_result(gate)
    return validated


def validate_initial_campaign_private_final_evaluation_record(
    record: PrivateFinalEvaluationRecord,
) -> InitialCampaignPrivateFinalEvaluationRecord:
    """Structurally revalidate PrivateFinalEvaluationRecord under initial-campaign policy bounds."""
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "InitialCampaignPrivateFinalEvaluationRecord validation failed: invalid record type"
        )
    validated = InitialCampaignPrivateFinalEvaluationRecord.model_validate(record)
    validate_initial_campaign_frozen_champion(validated.frozen_champion)
    validate_initial_campaign_frozen_baseline(validated.frozen_baseline)
    validate_initial_campaign_frozen_candidate_pair(
        validated.frozen_champion,
        validated.frozen_baseline,
    )
    for gate in validated.gate_results:
        validate_final_gate_result(gate)
    return validated


def validate_public_final_evaluation_result(
    result: PublicFinalEvaluationResult,
) -> PublicFinalEvaluationResult:
    """Structurally revalidate PublicFinalEvaluationResult terminal projection."""
    if not isinstance(result, PublicFinalEvaluationResult):
        raise FinalEvaluationContractValidationError(
            "PublicFinalEvaluationResult validation failed: invalid result type"
        )
    return PublicFinalEvaluationResult.model_validate(result)


# ---------------------------------------------------------------------------
# Cross-contract correspondence helpers
# ---------------------------------------------------------------------------


def _verify_request_private_record_correspondence(
    validated_request: FinalEvaluationRequest,
    validated_record: PrivateFinalEvaluationRecord,
    error_prefix: str,
) -> None:
    """Verify exact correspondence across envelope, champion (20 fields), and baseline (19 fields)."""
    for field_name in (
        "schema_version",
        "final_evaluation_id",
        "evaluation_scope",
        "final_evaluation_protocol_version",
        "judge_policy_version",
    ):
        if getattr(validated_request, field_name) != getattr(
            validated_record, field_name
        ):
            raise FinalEvaluationContractValidationError(
                f"{error_prefix}: {field_name}"
            )

    _verify_frozen_candidate_fields_equal(
        validated_request.frozen_champion,
        validated_record.frozen_champion,
        _CHAMPION_DECLARED_FIELDS,
        f"{error_prefix} (frozen_champion)",
    )

    if (validated_request.frozen_baseline is None) != (
        validated_record.frozen_baseline is None
    ):
        raise FinalEvaluationContractValidationError(
            f"{error_prefix}: frozen_baseline presence mismatch"
        )

    if (
        validated_request.frozen_baseline is not None
        and validated_record.frozen_baseline is not None
    ):
        _verify_frozen_candidate_fields_equal(
            validated_request.frozen_baseline,
            validated_record.frozen_baseline,
            _BASELINE_DECLARED_FIELDS,
            f"{error_prefix} (frozen_baseline)",
        )


def validate_final_request_private_record_binding(
    request: FinalEvaluationRequest,
    record: PrivateFinalEvaluationRecord,
) -> None:
    """Revalidate and verify exact correspondence between final request and private record."""
    if not isinstance(request, FinalEvaluationRequest):
        raise FinalEvaluationContractValidationError(
            "Final request-to-private binding failed: invalid request type"
        )
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "Final request-to-private binding failed: invalid private record type"
        )

    validated_request = validate_final_evaluation_request(request)
    validated_record = validate_private_final_evaluation_record(record)
    _verify_request_private_record_correspondence(
        validated_request,
        validated_record,
        "Final request-to-private binding mismatch",
    )


def validate_initial_campaign_final_request_private_record_binding(
    request: FinalEvaluationRequest,
    record: PrivateFinalEvaluationRecord,
) -> None:
    """Enforce initial-campaign bounds and verify final request-to-private correspondence."""
    if not isinstance(request, FinalEvaluationRequest):
        raise FinalEvaluationContractValidationError(
            "Initial campaign final request-to-private binding failed: invalid request type"
        )
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "Initial campaign final request-to-private binding failed: invalid private record type"
        )

    validated_request = validate_initial_campaign_final_evaluation_request(request)
    validated_record = validate_initial_campaign_private_final_evaluation_record(
        record
    )
    _verify_request_private_record_correspondence(
        validated_request,
        validated_record,
        "Final request-to-private binding mismatch",
    )


def _verify_private_public_correspondence(
    validated_record: PrivateFinalEvaluationRecord,
    validated_public: PublicFinalEvaluationResult,
    error_prefix: str,
) -> None:
    """Verify exact projection correspondence across all 12 PublicFinalEvaluationResult fields."""
    champ_ref = validated_record.frozen_champion.candidate_reference

    checks: tuple[tuple[str, Any, Any], ...] = (
        ("schema_version", validated_public.schema_version, validated_record.schema_version),
        ("campaign_id", validated_public.campaign_id, champ_ref.identity.campaign_id),
        ("freeze_id", validated_public.freeze_id, validated_record.frozen_champion.freeze_id),
        ("final_evaluation_id", validated_public.final_evaluation_id, validated_record.final_evaluation_id),
        ("artifact_id", validated_public.artifact_id, champ_ref.artifact_id),
        ("artifact_sha256", validated_public.artifact_sha256, champ_ref.artifact_sha256),
        (
            "final_evaluation_protocol_version",
            validated_public.final_evaluation_protocol_version,
            validated_record.final_evaluation_protocol_version,
        ),
        ("execution_status", validated_public.execution_status, validated_record.execution_status),
        ("verdict", validated_public.verdict, validated_record.verdict),
        (
            "campaign_terminal_status",
            validated_public.campaign_terminal_status,
            validated_record.campaign_terminal_status,
        ),
        (
            "feedback_codes",
            validated_public.feedback_codes,
            (validated_record.campaign_terminal_status,),
        ),
        ("audit_reference", validated_public.audit_reference, validated_record.audit_reference),
    )

    for field_name, public_val, expected_val in checks:
        if public_val != expected_val:
            raise FinalEvaluationContractValidationError(
                f"{error_prefix}: {field_name}"
            )


def validate_private_public_final_result_binding(
    record: PrivateFinalEvaluationRecord,
    public_result: PublicFinalEvaluationResult,
) -> None:
    """Revalidate and verify structural correspondence between private record and public result."""
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "Private-to-public final binding failed: invalid private record type"
        )
    if not isinstance(public_result, PublicFinalEvaluationResult):
        raise FinalEvaluationContractValidationError(
            "Private-to-public final binding failed: invalid public result type"
        )

    validated_record = validate_private_final_evaluation_record(record)
    validated_public = validate_public_final_evaluation_result(public_result)
    _verify_private_public_correspondence(
        validated_record,
        validated_public,
        "Private-to-public final binding mismatch",
    )


def validate_initial_campaign_private_public_final_result_binding(
    record: PrivateFinalEvaluationRecord,
    public_result: PublicFinalEvaluationResult,
) -> None:
    """Enforce initial-campaign bounds on private record and verify private-to-public correspondence."""
    if not isinstance(record, PrivateFinalEvaluationRecord):
        raise FinalEvaluationContractValidationError(
            "Initial campaign private-to-public final binding failed: invalid private record type"
        )
    if not isinstance(public_result, PublicFinalEvaluationResult):
        raise FinalEvaluationContractValidationError(
            "Initial campaign private-to-public final binding failed: invalid public result type"
        )

    validated_record = validate_initial_campaign_private_final_evaluation_record(
        record
    )
    validated_public = validate_public_final_evaluation_result(public_result)
    _verify_private_public_correspondence(
        validated_record,
        validated_public,
        "Private-to-public final binding mismatch",
    )
