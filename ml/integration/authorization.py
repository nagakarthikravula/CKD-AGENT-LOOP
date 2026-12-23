"""Read-only authorization propagation & closed-budget enforcement for Phase 11.

Never trusts caller-supplied authorized=True booleans, simulation ledgers, or expired tokens.
Never mutates the genuine assignment ledger and never issues execution capabilities.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    GENUINE_LEDGER_SCOPE,
    M1_A15_AUTHORIZATION_REFERENCE,
    M1_A16_AUTHORIZATION_REFERENCE,
    M1_A18_AUTHORIZATION_REFERENCE,
    M1_A20_AUTHORIZATION_REFERENCE,
    M1_A21_AUTHORIZATION_REFERENCE,
    M1_A21_R01_AUTHORIZATION_REFERENCE,
    M1_A22_AUTHORIZATION_REFERENCE,
    load_assignment_ledger,
    resolve_authorization_fit_allowance,
)

PHASE11_NONFITTING_AUTH_REFERENCE = "M1-A23-PHASE11-NONFITTING-INTEGRATION-01"

EXPIRED_OR_NON_EXECUTABLE_REFS: frozenset[str] = frozenset(
    {
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A12-SYNTHETIC-ONLY-01",
        "M1-A13-SYNTHETIC-METRICS-ONLY-01",
        "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01",
        M1_A15_AUTHORIZATION_REFERENCE,
        M1_A16_AUTHORIZATION_REFERENCE,
        M1_A18_AUTHORIZATION_REFERENCE,
        "M1-A19-STAGE8D-V2-DEVELOPMENT-PREPROCESSING-ONLY-01",
        M1_A20_AUTHORIZATION_REFERENCE,
        M1_A21_AUTHORIZATION_REFERENCE,
        M1_A21_R01_AUTHORIZATION_REFERENCE,
        M1_A22_AUTHORIZATION_REFERENCE,
        PHASE11_NONFITTING_AUTH_REFERENCE,  # Authorizes integration work ONLY, 0 predictive fits
    }
)


def inspect_genuine_execution_readiness(
    *,
    authorization_reference: str | None,
    ledger_path: Path | None = None,
    caller_authorized_flag: bool = False,
    ledger_path_override: str | None = None,
) -> dict[str, Any]:
    """Read-only check against live genuine ledger state (never modifies ledger, never authorizes fitting)."""
    if ledger_path_override is not None:
        return {
            "execution_authorized": False,
            "error_code": IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE.value,
            "reasons": ("Caller-supplied ledger_path_override cannot substitute for the genuine assignment ledger.",),
            "effective_predictive_allowance": 0,
            "ledger_state": "REJECTED_BEFORE_ACCESS",
            "caller_authorized_flag_ignored": bool(caller_authorized_flag),
        }

    target = DEFAULT_ASSIGNMENT_LEDGER_PATH if ledger_path is None else Path(ledger_path)
    if target.resolve(strict=False) != DEFAULT_ASSIGNMENT_LEDGER_PATH.resolve(strict=False):
        # Prevent simulation ledgers from acting as genuine execution authority
        return {
            "execution_authorized": False,
            "error_code": IntegrationErrorCode.AUTHORIZATION_REQUIRED.value,
            "reasons": ("Non-genuine or simulation ledger cannot establish genuine predictive authority.",),
            "effective_predictive_allowance": 0,
            "ledger_state": "REJECTED_NON_GENUINE_LEDGER",
            "caller_authorized_flag_ignored": bool(caller_authorized_flag),
        }

    reasons: list[str] = []
    if not isinstance(authorization_reference, str) or not authorization_reference.strip():
        reasons.append("Missing explicit predictive authorization_reference.")
    elif authorization_reference.startswith("SIMULATION_"):
        reasons.append("Simulation authorization reference cannot establish genuine execution authority.")
    elif authorization_reference == PHASE11_NONFITTING_AUTH_REFERENCE:
        reasons.append("Phase 11 authorization (M1-A23) permits non-fitting integration ONLY (0 predictive fits).")
    elif authorization_reference in EXPIRED_OR_NON_EXECUTABLE_REFS:
        reasons.append("Historical or closed authorization reference cannot be reactivated.")

    try:
        snap = load_assignment_ledger(target)
    except Exception:
        return {
            "execution_authorized": False,
            "error_code": IntegrationErrorCode.INTERNAL_INTEGRATION_FAILURE.value,
            "reasons": ("Genuine assignment ledger could not be verified.",),
            "effective_predictive_allowance": 0,
            "ledger_state": "UNVERIFIED",
            "caller_authorized_flag_ignored": bool(caller_authorized_flag),
        }

    if snap.ledger_scope != GENUINE_LEDGER_SCOPE:
        return {
            "execution_authorized": False,
            "error_code": IntegrationErrorCode.AUTHORIZATION_REQUIRED.value,
            "reasons": ("Target ledger is not GENUINE_ASSIGNMENT_LEDGER scope.",),
            "effective_predictive_allowance": 0,
            "ledger_state": "WRONG_SCOPE",
            "caller_authorized_flag_ignored": bool(caller_authorized_flag),
        }

    bk = snap.compute_allowance_breakdown()
    eff_rem = int(bk["effective_remaining"])
    if snap.authorization_state != "ACTIVE":
        reasons.append(f"Genuine assignment ledger authorization is {snap.authorization_state} ({snap.total_cumulative_used}/{snap.original_assignment_ceiling}).")
    if eff_rem < 1:
        reasons.append(f"Remaining predictive allowance is 0 ({snap.total_cumulative_used}/{snap.original_assignment_ceiling}).")
    if isinstance(authorization_reference, str) and resolve_authorization_fit_allowance(authorization_reference) < 1:
        reasons.append("Authorization reference grants 0 predictive fits under active policy.")

    err_code = None
    if snap.authorization_state != "ACTIVE":
        err_code = IntegrationErrorCode.AUTHORIZATION_CLOSED.value
    elif eff_rem < 1:
        err_code = IntegrationErrorCode.PREDICTIVE_BUDGET_EXHAUSTED.value
    elif reasons:
        err_code = IntegrationErrorCode.AUTHORIZATION_REQUIRED.value

    return {
        "execution_authorized": False if reasons else False,  # Phase 11 hard ceiling: never authorizes fitting
        "error_code": err_code or IntegrationErrorCode.AUTHORIZATION_CLOSED.value,
        "reasons": tuple(reasons) if reasons else ("Phase 11 forbids predictive execution.",),
        "effective_predictive_allowance": 0 if snap.authorization_state != "ACTIVE" else eff_rem,
        "ledger_authorization_state": snap.authorization_state,
        "budget_used": int(snap.total_cumulative_used),
        "budget_limit": int(snap.original_assignment_ceiling),
        "active_pending_attempts": int(snap.active_pending_attempts),
        "caller_authorized_flag_ignored": bool(caller_authorized_flag),
    }


def require_genuine_predictive_authorization(
    *,
    authorization_reference: str | None,
    ledger_path: Path | None = None,
    caller_authorized_flag: bool = False,
    ledger_path_override: str | None = None,
    execution_identity: str | None = None,
) -> None:
    """Fail-closed guard raising sanitized IntegrationError before dataset access or fitting."""
    diag = inspect_genuine_execution_readiness(
        authorization_reference=authorization_reference,
        ledger_path=ledger_path,
        caller_authorized_flag=caller_authorized_flag,
        ledger_path_override=ledger_path_override,
    )
    code_str = str(diag["error_code"])
    code = IntegrationErrorCode(code_str)
    raise IntegrationError(
        code,
        stage="authorization",
        retryable=False,
        execution_identity=execution_identity,
        safe_context={
            "budget_used": diag.get("budget_used", 0),
            "budget_limit": diag.get("budget_limit", 0),
        },
        internal_diagnostic="; ".join(diag["reasons"]),
    )
