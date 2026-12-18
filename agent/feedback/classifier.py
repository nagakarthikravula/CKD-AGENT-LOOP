"""Deterministic feedback classifier with strict isolation from Judge/restricted metrics."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import re
from typing import Any

from agent.budget import (
    APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES,
    classify_prior_attempt_for_retry,
    is_approved_transient_training_error,
)
from agent.feedback.models import (
    ClassificationOutcome,
    FeedbackCategory,
    FeedbackInput,
    FeedbackSource,
)
from agent.mock_contracts import ExecutionOutcomeStatus, MockJudgeFeedback, MockJudgeRequest
from agent.registry_models import ExecutionAttemptRecord, RetryClassification
from shared.schemas import (
    CandidateExecutionStatus,
    ErrorCode,
    ErrorStage,
    revalidate_candidate_result,
    validate_complete_candidate_lineage,
    validate_production_candidate_acceptance,
    validate_request_result_binding,
)
from shared.validators import validate_identifier

_FORBIDDEN_EMPIRICAL_KEYS: frozenset[str] = frozenset({
    "validation_metrics",
    "judge_verdict",
    "mock_judge_feedback",
    "mock_judge_verdict",
    "judge_invocation_count",
    "restricted_metrics",
    "final_evaluation",
    "final_evaluation_performed",
    "holdout_auroc",
    "holdout_metrics",
    "independent_judge",
    "acceptance_gate",
    "empirical_feedback",
    "validation_auroc",
    "restricted_final_auroc",
    "test_metrics",
    "independent_production_approval",
    "production_approved",
})

_INTEGRITY_ERROR_CODES: frozenset[ErrorCode] = frozenset({
    ErrorCode.ARTIFACT_FAILED,
    ErrorCode.DATASET_MISMATCH,
    ErrorCode.SPLIT_VALIDATION_FAILED,
    ErrorCode.DATA_VALIDATION_FAILED,
    ErrorCode.UNSUPPORTED_SCHEMA_VERSION,
})

_CONFIG_ERROR_CODES: frozenset[ErrorCode] = frozenset({
    ErrorCode.INVALID_REQUEST,
    ErrorCode.INVALID_HYPERPARAMETERS,
    ErrorCode.PREPROCESSING_FAILED,
})

_SAFE_REASON_TOKEN_RE = re.compile(r"^[A-Z0-9_]{3,80}$")


def _contains_forbidden_empirical_data(obj: Any, *, _depth: int = 0) -> str | None:
    """Recursively detect empirical validation, Judge verdicts, or restricted final keys."""

    if _depth > 8 or obj is None:
        return None
    if isinstance(obj, (MockJudgeFeedback, MockJudgeRequest)):
        return type(obj).__name__
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            key_cf = str(k).strip().casefold()
            if key_cf in _FORBIDDEN_EMPIRICAL_KEYS and v is not None:
                return key_cf
            nested = _contains_forbidden_empirical_data(v, _depth=_depth + 1)
            if nested is not None:
                return nested
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for item in obj:
            nested = _contains_forbidden_empirical_data(item, _depth=_depth + 1)
            if nested is not None:
                return nested
    return None


def compute_feedback_evidence_digest(feedback_input: FeedbackInput) -> str:
    """Compute canonical SHA-256 digest of a FeedbackInput excluding transient timing/logging noise."""

    payload = {
        "campaign_id": feedback_input.campaign_id,
        "source": feedback_input.source.value,
        "evidence_key": feedback_input.evidence_key,
        "experiment_id": feedback_input.experiment_id,
        "attempt": feedback_input.attempt,
        "optuna_trial_number": feedback_input.optuna_trial_number,
        "reservation_id": feedback_input.reservation_id,
        "operator_signal": feedback_input.operator_signal,
        "timing_incident": feedback_input.timing_incident,
        "clock_anomaly": feedback_input.clock_anomaly,
        "clock_expired": feedback_input.clock_expired,
        "integrity_incident_reason_code": feedback_input.integrity_incident_reason_code,
        "unknown_category_hint": feedback_input.unknown_category_hint,
        "request": feedback_input.request.model_dump(mode="json") if feedback_input.request is not None else None,
        "execution_result": (
            feedback_input.execution_result.model_dump(mode="json")
            if feedback_input.execution_result is not None
            else None
        ),
        "step_result": (
            feedback_input.step_result.model_dump(mode="json")
            if feedback_input.step_result is not None
            else None
        ),
        "recovery_assessment": (
            feedback_input.recovery_assessment.model_dump(mode="json")
            if feedback_input.recovery_assessment is not None
            else None
        ),
        "candidate_result": (
            feedback_input.candidate_result.model_dump(mode="json")
            if feedback_input.candidate_result is not None
            else None
        ),
        "provenance": (
            feedback_input.provenance.model_dump(mode="json")
            if feedback_input.provenance is not None
            else None
        ),
        "external_payload": feedback_input.external_payload,
    }
    encoded = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _resolve_effective_identity(feedback_input: FeedbackInput) -> tuple[str | None, int | None, int | None]:
    exp_id = feedback_input.experiment_id
    attempt = feedback_input.attempt
    trial_num = feedback_input.optuna_trial_number

    if exp_id is None and feedback_input.step_result is not None:
        exp_id = feedback_input.step_result.experiment_id
    if exp_id is None and feedback_input.execution_result is not None:
        exp_id = feedback_input.execution_result.experiment_id
    if exp_id is None and feedback_input.request is not None:
        exp_id = feedback_input.request.experiment_id
    if exp_id is None and feedback_input.candidate_result is not None:
        exp_id = feedback_input.candidate_result.experiment_id

    if attempt is None and feedback_input.step_result is not None:
        attempt = feedback_input.step_result.attempt
    if attempt is None and feedback_input.execution_result is not None:
        attempt = feedback_input.execution_result.attempt
    if attempt is None and feedback_input.request is not None:
        attempt = feedback_input.request.attempt
    if attempt is None and feedback_input.candidate_result is not None:
        attempt = feedback_input.candidate_result.attempt

    if trial_num is None and feedback_input.step_result is not None:
        trial_num = feedback_input.step_result.optuna_trial_number
    if trial_num is None and feedback_input.candidate_result is not None:
        trial_num = feedback_input.candidate_result.optuna_trial_number

    if exp_id is not None:
        exp_id = validate_identifier(exp_id)
    return exp_id, attempt, trial_num


def classify_feedback_input(
    feedback_input: FeedbackInput,
    *,
    attempt_record: ExecutionAttemptRecord | None = None,
    has_pending_tell: bool = False,
    has_unresolved_attempts: bool = False,
    campaign_blocked_integrity: bool = False,
) -> ClassificationOutcome:
    """Classify operational feedback deterministically without calling Trainer or Judge."""

    eff_eid, eff_attempt, eff_tnum = _resolve_effective_identity(feedback_input)
    flags: list[str] = []
    if has_pending_tell:
        flags.append("pending_tell_sync")
    if has_unresolved_attempts:
        flags.append("unresolved_attempts")
    if campaign_blocked_integrity:
        flags.append("campaign_blocked_integrity")

    # 1. Unauthorized empirical / Judge / final evaluation isolation (highest priority)
    cand = feedback_input.candidate_result
    exec_res = feedback_input.execution_result
    step_res = feedback_input.step_result

    if feedback_input.source == FeedbackSource.EXTERNAL_EVALUATION_FEEDBACK:
        return ClassificationOutcome(
            category=FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK,
            reason_code="EXTERNAL_EVALUATION_FEEDBACK_BLOCKED",
            safe_detail="External empirical Judge/evaluation feedback cannot enter scientific optimization.",
            detected_flags=tuple(flags + ["unauthorized_evaluation"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )
    if cand is not None and getattr(cand, "validation_metrics", None) is not None:
        return ClassificationOutcome(
            category=FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK,
            reason_code="VALIDATION_METRICS_IN_OPTIMIZATION_LOOP",
            safe_detail="Candidate validation_metrics blocked from scientific optimization loop.",
            detected_flags=tuple(flags + ["unauthorized_evaluation"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )
    if exec_res is not None and (
        exec_res.mock_judge_verdict is not None or exec_res.judge_invocation_count > 0
    ):
        return ClassificationOutcome(
            category=FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK,
            reason_code="JUDGE_VERDICT_IN_OPTIMIZATION_FEEDBACK",
            safe_detail="Empirical/Mock Judge feedback cannot influence scientific optimization.",
            detected_flags=tuple(flags + ["unauthorized_evaluation"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )
    if step_res is not None and step_res.judge_invocation_count > 0:
        return ClassificationOutcome(
            category=FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK,
            reason_code="JUDGE_INVOCATION_DETECTED_IN_OPTUNA_STEP",
            safe_detail="Optuna step reported non-zero Judge invocation.",
            detected_flags=tuple(flags + ["unauthorized_evaluation"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )
    if feedback_input.external_payload is not None:
        forbidden_hit = _contains_forbidden_empirical_data(feedback_input.external_payload)
        if forbidden_hit is not None:
            return ClassificationOutcome(
                category=FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK,
                reason_code="UNAUTHORIZED_EMPIRICAL_PAYLOAD_BLOCKED",
                safe_detail="Unauthorized empirical/Judge/restricted field blocked at feedback boundary.",
                detected_flags=tuple(flags + ["unauthorized_evaluation"]),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )

    # 2. Cross-field identity & contract integrity checks
    for label, sub_obj in (
        ("request", feedback_input.request),
        ("execution_result", exec_res),
        ("step_result", step_res),
        ("recovery_assessment", feedback_input.recovery_assessment),
        ("candidate_result", cand),
        ("provenance", feedback_input.provenance),
    ):
        if sub_obj is not None and getattr(sub_obj, "campaign_id", None) != feedback_input.campaign_id:
            return ClassificationOutcome(
                category=FeedbackCategory.INTEGRITY_INCIDENT,
                reason_code="CAMPAIGN_IDENTITY_MISMATCH",
                safe_detail=f"Feedback {label} campaign_id does not match target campaign.",
                detected_flags=tuple(flags + ["integrity"]),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )

    if exec_res is not None and step_res is not None:
        if (
            exec_res.experiment_id is not None
            and step_res.experiment_id is not None
            and exec_res.experiment_id != step_res.experiment_id
        ) or (
            exec_res.attempt is not None
            and step_res.attempt is not None
            and exec_res.attempt != step_res.attempt
        ):
            return ClassificationOutcome(
                category=FeedbackCategory.INTEGRITY_INCIDENT,
                reason_code="EXECUTION_STEP_IDENTITY_MISMATCH",
                safe_detail="Execution result and optimization step disagree on experiment identity.",
                detected_flags=tuple(flags + ["integrity"]),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )

    if feedback_input.unknown_category_hint is not None:
        return ClassificationOutcome(
            category=FeedbackCategory.INTEGRITY_INCIDENT,
            reason_code="UNKNOWN_FEEDBACK_SIGNAL_BLOCKED",
            safe_detail="Unrecognized feedback signal rejected conservatively (fail closed).",
            detected_flags=tuple(flags + ["integrity"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if feedback_input.integrity_incident_reason_code is not None:
        raw_rc = feedback_input.integrity_incident_reason_code.strip().upper()
        safe_rc = raw_rc if _SAFE_REASON_TOKEN_RE.fullmatch(raw_rc) else "EXPLICIT_INTEGRITY_INCIDENT"
        return ClassificationOutcome(
            category=FeedbackCategory.INTEGRITY_INCIDENT,
            reason_code=safe_rc,
            safe_detail="Explicit operational integrity incident reported.",
            detected_flags=tuple(flags + ["integrity"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if feedback_input.clock_anomaly:
        return ClassificationOutcome(
            category=FeedbackCategory.TIMING_OR_CLOCK_INCIDENT,
            reason_code="CLOCK_ANOMALY_DETECTED",
            safe_detail="Backwards or corrupted persisted campaign clock detected.",
            detected_flags=tuple(flags + ["clock_anomaly", "integrity"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if cand is not None:
        try:
            checked_cand = revalidate_candidate_result(cand)
        except Exception:
            return ClassificationOutcome(
                category=FeedbackCategory.INTEGRITY_INCIDENT,
                reason_code="CANDIDATE_CONTRACT_REVALIDATION_FAILED",
                safe_detail="CandidateResult failed authoritative shared-contract revalidation.",
                detected_flags=tuple(flags + ["integrity"]),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )
        if feedback_input.request is not None:
            try:
                if (
                    feedback_input.runtime_facts is not None
                    and checked_cand.status == CandidateExecutionStatus.SUCCESS
                ):
                    if feedback_input.runtime_facts.trusted_n_jobs is None:
                        raise ValueError("runtime_facts.trusted_n_jobs required for production acceptance check")
                    validate_production_candidate_acceptance(
                        feedback_input.request,
                        checked_cand,
                        provenance=feedback_input.provenance,
                        trusted_n_jobs=feedback_input.runtime_facts.trusted_n_jobs,
                        trusted_development_patient_count=feedback_input.runtime_facts.expected_development_patient_count,
                        allow_validation_holdout_scoring=False,
                    )
                elif feedback_input.provenance is not None:
                    validate_complete_candidate_lineage(
                        feedback_input.request,
                        checked_cand,
                        provenance=feedback_input.provenance,
                    )
                else:
                    validate_request_result_binding(
                        feedback_input.request,
                        checked_cand,
                        provenance=None,
                        require_provenance=False,
                    )
            except Exception:
                return ClassificationOutcome(
                    category=FeedbackCategory.INTEGRITY_INCIDENT,
                    reason_code="REQUEST_CANDIDATE_BINDING_FAILED",
                    safe_detail="Request, candidate result, or provenance binding verification failed.",
                    detected_flags=tuple(flags + ["integrity"]),
                    effective_experiment_id=eff_eid,
                    effective_attempt=eff_attempt,
                    effective_trial_number=eff_tnum,
                )

    # 3. Tracking & execution uncertainty (before timing expiry / closure / retries)
    err = (
        exec_res.error_details
        if exec_res is not None and exec_res.error_details is not None
        else (
            cand.error_details
            if cand is not None and cand.error_details is not None
            else (attempt_record.error_details if attempt_record is not None else None)
        )
    )
    if err is not None and (
        err.error_code == ErrorCode.TRACKING_FAILED
        or err.stage == ErrorStage.MLFLOW_TRACKING
    ):
        return ClassificationOutcome(
            category=FeedbackCategory.TRACKING_UNCERTAINTY,
            reason_code="TRACKING_FAILED_RECONCILIATION_REQUIRED",
            safe_detail="Tracking failure classified as uncertain execution requiring reconciliation.",
            detected_flags=tuple(flags + ["tracking_uncertainty"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if (
        (feedback_input.recovery_assessment is not None and feedback_input.recovery_assessment.requires_explicit_operator_recovery)
        or has_unresolved_attempts
        or (exec_res is not None and (exec_res.reconciliation_required or exec_res.execution_status == "PERSISTENCE_FAILED"))
        or (step_res is not None and (step_res.reconciliation_required or step_res.status == "RECONCILIATION_REQUIRED"))
    ):
        return ClassificationOutcome(
            category=FeedbackCategory.UNRESOLVED_EXECUTION_UNCERTAINTY,
            reason_code="UNRESOLVED_EXECUTION_RECONCILIATION_REQUIRED",
            safe_detail="Unresolved execution reservation or cross-DB uncertainty requires reconciliation.",
            detected_flags=tuple(flags + ["unresolved_uncertainty"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 4. Pending Optuna tell sync
    if has_pending_tell:
        flags.append("pending_tell_sync")
        # If no stronger event triggered yet and this came from registry/recovery sync
        if step_res is None and exec_res is None and cand is None and not feedback_input.clock_expired and feedback_input.operator_signal is None:
            return ClassificationOutcome(
                category=FeedbackCategory.PENDING_OPTUNA_TELL_SYNC,
                reason_code="PENDING_OPTUNA_TELL_SYNC_REQUIRED",
                safe_detail="Completed registry execution awaits Optuna study tell synchronization.",
                detected_flags=tuple(flags),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )

    # 5. Clock expired / timing limit
    if feedback_input.clock_expired or feedback_input.timing_incident:
        return ClassificationOutcome(
            category=FeedbackCategory.TIMING_OR_CLOCK_INCIDENT,
            reason_code="CAMPAIGN_DEADLINE_EXPIRED",
            safe_detail="Persisted campaign timing deadline reached or expired.",
            detected_flags=tuple(flags + ["clock_expired"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 6. Operator pause or permanent stop
    if feedback_input.operator_signal == "PERMANENT_STOP":
        return ClassificationOutcome(
            category=FeedbackCategory.OPERATOR_PAUSE_OR_STOP,
            reason_code="OPERATOR_PERMANENT_STOP_REQUESTED",
            safe_detail="Operator requested permanent optimization closure.",
            detected_flags=tuple(flags + ["operator_stop"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )
    if feedback_input.operator_signal == "PAUSE":
        return ClassificationOutcome(
            category=FeedbackCategory.OPERATOR_PAUSE_OR_STOP,
            reason_code="OPERATOR_PAUSE_REQUESTED",
            safe_detail="Operator requested bounded campaign pause.",
            detected_flags=tuple(flags + ["operator_pause"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 7. Integrity-level error codes inside candidate/attempt failure
    if err is not None and err.error_code in _INTEGRITY_ERROR_CODES:
        return ClassificationOutcome(
            category=FeedbackCategory.INTEGRITY_INCIDENT,
            reason_code=f"INTEGRITY_{err.error_code.value}",
            safe_detail="Critical pipeline/data/split/artifact integrity failure reported.",
            detected_flags=tuple(flags + ["integrity"]),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 8. Invalid / contract failure from Trainer or controller
    if (
        (err is not None and err.error_code in _CONFIG_ERROR_CODES)
        or (
            exec_res is not None
            and exec_res.execution_status in (
                ExecutionOutcomeStatus.INVALID_REQUEST,
                ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE,
                ExecutionOutcomeStatus.UNSUPPORTED_PRODUCTION_MODE,
            )
        )
    ):
        rc = (
            err.error_code.value
            if err is not None
            else str(
                exec_res.execution_status.value
                if isinstance(exec_res.execution_status, ExecutionOutcomeStatus)
                else exec_res.execution_status
            )
        )
        return ClassificationOutcome(
            category=FeedbackCategory.CONFIGURATION_OR_CONTRACT_FAILURE,
            reason_code=f"CONTRACT_OR_CONFIG_{rc}",
            safe_detail="Deterministic configuration, hyperparameter, or contract failure is non-retryable.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 9. Retryable vs non-retryable training failure
    if step_res is not None and step_res.status == "RETRY_PENDING":
        return ClassificationOutcome(
            category=FeedbackCategory.RETRYABLE_TRANSIENT_FAILURE,
            reason_code="AUTHORIZED_TRANSIENT_TRAINING_FAILURE",
            safe_detail="Approved synthetic transient training failure eligible for authorized retry.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if err is not None and err.error_code in (
        ErrorCode.TRAINING_FAILED,
        ErrorCode.EVALUATION_FAILED,
        ErrorCode.INTERNAL_ERROR,
    ):
        if attempt_record is not None:
            retry_cls = classify_prior_attempt_for_retry(attempt_record)
            is_transient = retry_cls == RetryClassification.RETRY_ELIGIBLE_FAILURE
        else:
            is_transient = (
                is_approved_transient_training_error(err)
                and (eff_attempt is None or eff_attempt == 1)
            )
        if is_transient:
            return ClassificationOutcome(
                category=FeedbackCategory.RETRYABLE_TRANSIENT_FAILURE,
                reason_code="APPROVED_TRANSIENT_TRAINING_FAILURE",
                safe_detail="Approved synthetic transient training failure eligible for retry review.",
                detected_flags=tuple(flags),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )
        detail_code = str(err.safe_context.get("error_detail_code", ""))
        if err.error_code == ErrorCode.TRAINING_FAILED and detail_code not in APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES:
            reason_code = "NON_RETRYABLE_TRAINING_OR_UNAPPROVED_TRANSIENT"
        else:
            reason_code = f"NON_RETRYABLE_{err.error_code.value}"
        return ClassificationOutcome(
            category=FeedbackCategory.NON_RETRYABLE_TRAINING_FAILURE,
            reason_code=reason_code,
            safe_detail="Training/evaluation failure does not qualify for retry.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if (
        (step_res is not None and step_res.status in ("TRIAL_FAILED", "RETRY_FAILED"))
        or (exec_res is not None and exec_res.execution_status == ExecutionOutcomeStatus.TRAINER_FAILED)
        or (cand is not None and cand.status == CandidateExecutionStatus.FAILED)
    ):
        return ClassificationOutcome(
            category=FeedbackCategory.NON_RETRYABLE_TRAINING_FAILURE,
            reason_code="NON_RETRYABLE_EXECUTION_FAILURE",
            safe_detail="Candidate execution failed without approved transient classification.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 10. Budget / duplicate / optimization closed
    if (
        (step_res is not None and step_res.status in ("OPTIMIZATION_CLOSED", "DUPLICATE_REJECTED"))
        or (exec_res is not None and exec_res.execution_status in ("BUDGET_REJECTED", "DUPLICATE_REJECTED"))
    ):
        rc = (
            "DUPLICATE_PROPOSAL_REJECTED"
            if (
                (step_res is not None and step_res.status == "DUPLICATE_REJECTED")
                or (exec_res is not None and exec_res.execution_status == "DUPLICATE_REJECTED")
            )
            else "BUDGET_OR_POLICY_LIMIT_REACHED"
        )
        return ClassificationOutcome(
            category=FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION,
            reason_code=rc,
            safe_detail="Campaign duplicate limit, budget limit, or optimization closure reported.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 11. Valid terminal development result
    if (
        (step_res is not None and step_res.status in ("BASELINE_COMPLETED", "TRIAL_COMPLETED", "RETRY_COMPLETED"))
        or (cand is not None and cand.status == CandidateExecutionStatus.SUCCESS)
        or (exec_res is not None and exec_res.execution_status == ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED)
    ):
        return ClassificationOutcome(
            category=FeedbackCategory.TERMINAL_VALID_DEVELOPMENT_RESULT,
            reason_code="VALID_DEVELOPMENT_RESULT_ACCEPTED",
            safe_detail="Valid development evaluation result verified under development-only policy.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # 12. Reconciled clean recovery assessment or registry-state evaluation
    if (
        feedback_input.source == FeedbackSource.RECOVERY_ASSESSMENT
        and feedback_input.recovery_assessment is not None
    ):
        if feedback_input.recovery_assessment.safe_to_execute_new_work:
            return ClassificationOutcome(
                category=FeedbackCategory.TERMINAL_VALID_DEVELOPMENT_RESULT,
                reason_code="RECOVERY_RECONCILED_SAFE_TO_CONTINUE",
                safe_detail="Unresolved work reconciled; campaign is safe to continue optimization.",
                detected_flags=tuple(flags),
                effective_experiment_id=eff_eid,
                effective_attempt=eff_attempt,
                effective_trial_number=eff_tnum,
            )
        return ClassificationOutcome(
            category=FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION,
            reason_code="RECOVERY_RECONCILED_CAMPAIGN_STOPPED",
            safe_detail="Recovery completed on stopped campaign; optimization remains closed.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    if feedback_input.source == FeedbackSource.REGISTRY_STATE:
        return ClassificationOutcome(
            category=FeedbackCategory.BUDGET_OR_POLICY_EXHAUSTION,
            reason_code="REGISTRY_POLICY_STATE_EVALUATION",
            safe_detail="Evaluating current durable registry state.",
            detected_flags=tuple(flags),
            effective_experiment_id=eff_eid,
            effective_attempt=eff_attempt,
            effective_trial_number=eff_tnum,
        )

    # Fail closed on unrecognized feedback
    return ClassificationOutcome(
        category=FeedbackCategory.INTEGRITY_INCIDENT,
        reason_code="UNRECOGNIZED_FEEDBACK_PAYLOAD",
        safe_detail="Unrecognized feedback input rejected conservatively (fail closed).",
        detected_flags=tuple(flags + ["integrity"]),
        effective_experiment_id=eff_eid,
        effective_attempt=eff_attempt,
        effective_trial_number=eff_tnum,
    )
