"""Conservative P12-A17-003 outcome classifier for local synthetic MLflow operations.

Maps exceptions strictly into the accepted six-class TrackingOutcome taxonomy.
No exception, timeout, or HTTP status after dispatch is assumed to prove zero side effects.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent.tracking.errors import TrackingErrorCode, TrackingOutcome, TrackingPrivacyError


@dataclass(frozen=True)
class ClassifiedMLflowOutcome:
    """Result of classifying an MLflow backend exception or boundary event."""

    outcome: TrackingOutcome
    error_code: TrackingErrorCode
    retryable: bool
    reconciliation_required: bool


def classify_mlflow_outcome(
    exc: BaseException | None,
    *,
    dispatched: bool,
    operation: str,
) -> ClassifiedMLflowOutcome:
    """Classify an MLflow failure conservatively without exposing raw exception strings.

    Rule:
    - Privacy/validation failures prior to backend dispatch -> NOT_SUBMITTED.
    - Parameter value immutability conflict -> CONFLICT (never overwrite).
    - Post-dispatch Timeout / OperationalError / MlflowException / unknown -> UNKNOWN_OUTCOME.
    - Zero automatic create_run retry is authorized after uncertain dispatch.
    """
    if exc is None:
        return ClassifiedMLflowOutcome(
            outcome=TrackingOutcome.CONFIRMED_SUCCESS,
            error_code=TrackingErrorCode.TRK_INTERNAL_ERROR,
            retryable=False,
            reconciliation_required=False,
        )

    if isinstance(exc, TrackingPrivacyError):
        return ClassifiedMLflowOutcome(
            outcome=TrackingOutcome.NOT_SUBMITTED if not dispatched else TrackingOutcome.PERMANENT_FAILURE,
            error_code=exc.diagnostic.diag_code,
            retryable=False,
            reconciliation_required=False,
        )

    msg_lower = str(exc).lower()
    err_name = type(exc).__name__.lower()

    # Parameter immutability conflict or explicit identity conflict
    if "changing param values is not allowed" in msg_lower or "invalid_parameter_value" in msg_lower:
        if operation in ("log_param", "log_batch"):
            return ClassifiedMLflowOutcome(
                outcome=TrackingOutcome.CONFLICT,
                error_code=TrackingErrorCode.TRK_PARAM_CONFLICT,
                retryable=False,
                reconciliation_required=True,
            )

    if not dispatched:
        return ClassifiedMLflowOutcome(
            outcome=TrackingOutcome.NOT_SUBMITTED,
            error_code=TrackingErrorCode.TRK_CONFIG_INVALID,
            retryable=False,
            reconciliation_required=False,
        )

    # Post-dispatch timeout, lock, connection drop, or generic MlflowException -> UNKNOWN_OUTCOME
    if any(tok in err_name or tok in msg_lower for tok in ("timeout", "locked", "busy", "connection", "broken", "operational")):
        return ClassifiedMLflowOutcome(
            outcome=TrackingOutcome.UNKNOWN_OUTCOME,
            error_code=TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
            retryable=False,
            reconciliation_required=True,
        )

    return ClassifiedMLflowOutcome(
        outcome=TrackingOutcome.UNKNOWN_OUTCOME,
        error_code=TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
        retryable=False,
        reconciliation_required=True,
    )
