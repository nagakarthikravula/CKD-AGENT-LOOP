"""Assignment-wide synchronized predictive fit accounting ledger & tripwire (P8-A15-01/02/03).

Resolves:
- P8-A15-01: Cross-process exclusive companion lockfile around full read-modify-write-verify transactions.
- P8-A15-02: Explicit allowance vs consumed arithmetic (H, C, A, U, E, V, T) rejecting negative/inconsistent state.
- P8-A15-03: Strict structural and runtime separation between genuine assignment ledgers and disposable simulation ledgers.

Trust model note:
Within locally supervised same-host Python execution, exclusive companion-lock transactions, policy
reconciliation, and scope separation prevent concurrent race losses, double-counted usage, and
accidental simulation bypasses. This does not defend against an unrestricted host administrator or
arbitrary malicious Python code running in the same privileged process.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ml.training_validation import TrainingErrorCode, TrainingPipelineError

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASSIGNMENT_LEDGER_PATH = REPO_ROOT / "runtime" / "phase8" / "assignment_fit_ledger.json"

LEDGER_VERSION = "m1-assignment-fit-ledger-v1"
ORIGINAL_ASSIGNMENT_ID = "M1-PHASE8-RESEARCH-TRACK"
ORIGINAL_ASSIGNMENT_CEILING = 60

GENUINE_LEDGER_SCOPE = "GENUINE_ASSIGNMENT_LEDGER"
SIMULATION_LEDGER_SCOPE = "SIMULATION_ONLY"

HISTORICAL_M1_A14_IMPORTED_BREAKDOWN: dict[str, int] = {
    "principal_synthetic_execution": 15,
    "deterministic_repeat_execution": 15,
    "phase8_pytest": 10,
    "phase6_factory_pytest": 7,
}
HISTORICAL_M1_A14_IMPORTED_TOTAL = 47
HISTORICAL_M1_A14_UNUSED_ALLOWANCE = ORIGINAL_ASSIGNMENT_CEILING - HISTORICAL_M1_A14_IMPORTED_TOTAL  # 13
HISTORICAL_IMPORT_PROVENANCE = "HISTORICAL_AGGREGATE_IMPORT_M1_Phase8_ABC_Evidence_V1"

M1_A15_AUTHORIZATION_REFERENCE = "M1-A15-FOCUSED-REMEDIATION-NO-PREDICTIVE-FIT-01"
M1_A16_AUTHORIZATION_REFERENCE = "M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01"
M1_A18_AUTHORIZATION_REFERENCE = "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01"
M1_A18_APPROVED_CEILING = 62
M1_A18_MAX_ADDITIONAL_ATTEMPTS = 15
M1_A20_AUTHORIZATION_REFERENCE = "M1-A20-STAGE8E-V2-DEVELOPMENT-15FIT-01"
M1_A20_APPROVED_CEILING = 77
M1_A20_MAX_ADDITIONAL_ATTEMPTS = 15
M1_A21_AUTHORIZATION_REFERENCE = "M1-A21-PHASE9-DEVELOPMENT-BASELINE-10FIT-01"
M1_A21_APPROVED_CEILING = 87
M1_A21_MAX_ADDITIONAL_ATTEMPTS = 10
M1_A21_R01_AUTHORIZATION_REFERENCE = "M1-A21-R01-DUMMY-FOLD0-REPLACEMENT-01"
M1_A21_R01_APPROVED_CEILING = 88
M1_A21_R01_MAX_ADDITIONAL_ATTEMPTS = 10
M1_A22_AUTHORIZATION_REFERENCE = "M1-A22-PHASE10-OPTIONC-18FIT-ARTIFACT-MLFLOW-01"
M1_A22_APPROVED_CEILING = 106
M1_A22_MAX_ADDITIONAL_ATTEMPTS = 18
SIMULATION_AUTH_REFERENCE_PREFIX = "SIMULATION_ONLY_"
SIMULATION_DEFAULT_AUTH_REFERENCE = "SIMULATION_ONLY_TEST_AUTH_01"

# Active genuine predictive fitting allowances by authorization reference.
AUTHORIZATION_PREDICTIVE_FIT_ALLOWANCES: dict[str, int] = {
    "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01": 0,  # Expired historical authorization; non-reusable
    M1_A15_AUTHORIZATION_REFERENCE: 0,  # Zero predictive fits authorized in M1-A15
    M1_A16_AUTHORIZATION_REFERENCE: 0,  # Zero predictive fits authorized in M1-A16/M1-A17.1
    M1_A18_AUTHORIZATION_REFERENCE: M1_A18_MAX_ADDITIONAL_ATTEMPTS,  # Up to 15 synthetic fits in M1-A18
    M1_A20_AUTHORIZATION_REFERENCE: M1_A20_MAX_ADDITIONAL_ATTEMPTS,  # Up to 15 actual V2 fits in M1-A20 Stage 8E
    M1_A21_AUTHORIZATION_REFERENCE: M1_A21_MAX_ADDITIONAL_ATTEMPTS,  # Up to 10 Phase 9 baseline fits in M1-A21
    M1_A21_R01_AUTHORIZATION_REFERENCE: M1_A21_R01_MAX_ADDITIONAL_ATTEMPTS,  # 9 unused + 1 approved replacement = 10 (ceiling 88)
    M1_A22_AUTHORIZATION_REFERENCE: M1_A22_MAX_ADDITIONAL_ATTEMPTS,  # 15 CV repro + 3 full-dev refits = 18 (ceiling 106)
}

GENUINE_AUTHORIZATION_CEILINGS: dict[str, int] = {
    M1_A15_AUTHORIZATION_REFERENCE: ORIGINAL_ASSIGNMENT_CEILING,
    M1_A16_AUTHORIZATION_REFERENCE: ORIGINAL_ASSIGNMENT_CEILING,
    M1_A18_AUTHORIZATION_REFERENCE: M1_A18_APPROVED_CEILING,
    M1_A20_AUTHORIZATION_REFERENCE: M1_A20_APPROVED_CEILING,
    M1_A21_AUTHORIZATION_REFERENCE: M1_A21_APPROVED_CEILING,
    M1_A21_R01_AUTHORIZATION_REFERENCE: M1_A21_R01_APPROVED_CEILING,
    M1_A22_AUTHORIZATION_REFERENCE: M1_A22_APPROVED_CEILING,
}

ACTIVE_GENUINE_AUTHORIZATION_REFERENCES: frozenset[str] = frozenset(
    {
        M1_A16_AUTHORIZATION_REFERENCE,
        M1_A18_AUTHORIZATION_REFERENCE,
        M1_A20_AUTHORIZATION_REFERENCE,
        M1_A21_AUTHORIZATION_REFERENCE,
        M1_A21_R01_AUTHORIZATION_REFERENCE,
        M1_A22_AUTHORIZATION_REFERENCE,
    }
)

COMPATIBLE_NO_FIT_GENUINE_LEDGER_REFS: frozenset[str] = frozenset(
    {
        M1_A15_AUTHORIZATION_REFERENCE,
        M1_A16_AUTHORIZATION_REFERENCE,
    }
)

ALLOWED_RESERVATION_STATES: frozenset[str] = frozenset(
    {"PENDING", "SUCCEEDED", "FAILED", "INTERRUPTED_UNRESOLVED"}
)
ALLOWED_AUTHORIZATION_STATES: frozenset[str] = frozenset({"ACTIVE", "CLOSED"})

DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS = 5.0


def resolve_authorization_fit_allowance(authorization_reference: str | None) -> int:
    """Return policy predictive fit allowance for authorization_reference."""
    if not isinstance(authorization_reference, str):
        return 0
    return int(AUTHORIZATION_PREDICTIVE_FIT_ALLOWANCES.get(authorization_reference, 0))


def resolve_authorization_ceiling(authorization_reference: str | None) -> int:
    """Return policy cumulative ceiling for authorization_reference."""
    if not isinstance(authorization_reference, str):
        return ORIGINAL_ASSIGNMENT_CEILING
    return int(GENUINE_AUTHORIZATION_CEILINGS.get(authorization_reference, ORIGINAL_ASSIGNMENT_CEILING))


def _is_strict_nonneg_int(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, int) and val >= 0


def _is_strict_pos_int(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, int) and val >= 1


def _lock_file_path_for(ledger_path: Path) -> Path:
    """Return dedicated companion lockfile path that is never unlinked/replaced by ledger writes."""
    return ledger_path.with_name(f"{ledger_path.name}.lock")


@contextmanager
def _exclusive_ledger_transaction(
    ledger_path: Path,
    *,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> Iterator[Path]:
    """Acquire an exclusive OS cross-process lock on companion `.lock` file around ledger transactions."""
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or float(timeout_seconds) <= 0.0
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid ledger lock timeout.",
            stage="ledger_validation",
        )
    target = Path(ledger_path)
    lock_path = _lock_file_path_for(target)
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Failed to open assignment ledger lockfile.",
            stage="ledger_validation",
        ) from None

    locked = False
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        deadline = time.monotonic() + float(timeout_seconds)
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TrainingPipelineError(
                        TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                        "Timed out waiting for exclusive assignment ledger lock.",
                        stage="ledger_validation",
                    ) from None
                time.sleep(0.01)
        yield target
    finally:
        if locked:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".ledger_tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _assert_not_genuine_ledger_target(path: Path) -> None:
    """Prevent simulation utilities from targeting or overwriting genuine assignment accounting state."""
    resolved = path.resolve(strict=False)
    if resolved == DEFAULT_ASSIGNMENT_LEDGER_PATH.resolve(strict=False):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Simulation ledger operations cannot target the genuine assignment ledger path.",
            stage="ledger_validation",
        )
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Existing non-simulation or unreadable file at target cannot be overwritten by simulation.",
                stage="ledger_validation",
            ) from None
        if not isinstance(existing, dict) or existing.get("ledger_scope") != SIMULATION_LEDGER_SCOPE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Genuine or unscoped ledger cannot be mutated via simulation interface.",
                stage="ledger_validation",
            )


@dataclass(frozen=True)
class AssignmentFitLedgerSnapshot:
    """Validated snapshot of assignment-wide or simulation predictive fit accounting state."""

    ledger_version: str
    ledger_scope: str
    assignment_id: str
    authorization_reference: str
    historical_imported_usage: int
    historical_imported_breakdown: dict[str, int]
    historical_import_provenance: str
    original_assignment_ceiling: int
    current_authorization_allowance: int
    total_current_attempts: int
    successful_attempts: int
    failed_attempts: int
    interrupted_unresolved_attempts: int
    active_pending_attempts: int
    reservations: dict[str, dict[str, Any]]
    state_classification: str
    authorization_state: str = "ACTIVE"

    @property
    def total_cumulative_used(self) -> int:
        return self.historical_imported_usage + self.total_current_attempts

    @property
    def remaining_assignment_ceiling(self) -> int:
        return self.original_assignment_ceiling - self.historical_imported_usage - self.total_current_attempts

    def consumed_for_authorization(self, auth_ref: str | None = None) -> int:
        target = self.authorization_reference if auth_ref is None else auth_ref
        return sum(
            1
            for r in self.reservations.values()
            if r.get("authorization_reference", self.authorization_reference) == target
        )

    def consumed_for_execution(self, execution_id: str) -> int:
        return sum(1 for r in self.reservations.values() if r.get("execution_id") == execution_id)

    def compute_allowance_breakdown(
        self,
        *,
        execution_id: str | None = None,
        execution_limit: int | None = None,
    ) -> dict[str, int]:
        """Exact P8-A15-02 allowance arithmetic separating total limits from remaining allowances.

        H: historical_imported_usage
        C: original_assignment_ceiling
        T: total_current_attempts
        A: current_authorization_allowance (verified against active policy on genuine ledgers)
        U: consumed attempts under current authorization
        E: execution_limit (optional)
        V: consumed attempts under execution_id
        """
        H = self.historical_imported_usage
        C = self.original_assignment_ceiling
        T = self.total_current_attempts
        U = self.consumed_for_authorization(self.authorization_reference)

        if self.ledger_scope == GENUINE_LEDGER_SCOPE:
            A = resolve_authorization_fit_allowance(self.authorization_reference)
            if A != self.current_authorization_allowance:
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Ledger current_authorization_allowance disagrees with active policy.",
                    stage="ledger_validation",
                )
        else:
            A = self.current_authorization_allowance

        if U > T:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Inconsistent authorization attempt count exceeds total attempts.",
                stage="ledger_validation",
            )

        remaining_assignment = C - H - T
        remaining_authorization = A - U
        if remaining_assignment < 0 or remaining_authorization < 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Negative remaining assignment or authorization allowance state rejected.",
                stage="ledger_validation",
            )

        remaining_execution: int | None = None
        if execution_limit is not None:
            if not _is_strict_nonneg_int(execution_limit):
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Execution limit must be a non-negative integer.",
                    stage="ledger_validation",
                )
            if not isinstance(execution_id, str) or not execution_id.strip():
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "execution_id is required when execution_limit is supplied.",
                    stage="ledger_validation",
                )
            E = int(execution_limit)
            V = self.consumed_for_execution(execution_id)
            if V > U:
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Inconsistent execution attempt count exceeds authorization usage.",
                    stage="ledger_validation",
                )
            remaining_execution = E - V
            if remaining_execution < 0:
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Negative remaining execution allowance rejected.",
                    stage="ledger_validation",
                )
            effective_remaining = min(remaining_assignment, remaining_authorization, remaining_execution)
        else:
            effective_remaining = min(remaining_assignment, remaining_authorization)
        if self.authorization_state == "CLOSED":
            effective_remaining = 0

        out = {
            "H": H,
            "C": C,
            "A": A,
            "U": U,
            "T": T,
            "remaining_assignment": remaining_assignment,
            "remaining_authorization": remaining_authorization,
            "effective_remaining": effective_remaining,
        }
        if remaining_execution is not None:
            out["E"] = int(execution_limit)  # type: ignore[arg-type]
            out["V"] = V  # type: ignore[possibly-undefined]
            out["remaining_execution"] = remaining_execution
        return out

    def effective_allowance(self, *, execution_limit: int | None = None, execution_id: str | None = None) -> int:
        return self.compute_allowance_breakdown(
            execution_id=execution_id,
            execution_limit=execution_limit,
        )["effective_remaining"]

    def to_sanitized_dict(self) -> dict[str, Any]:
        bk = self.compute_allowance_breakdown()
        return {
            "ledger_version": self.ledger_version,
            "ledger_scope": self.ledger_scope,
            "assignment_id": self.assignment_id,
            "authorization_reference": self.authorization_reference,
            "historical_imported_usage": self.historical_imported_usage,
            "historical_imported_breakdown": dict(self.historical_imported_breakdown),
            "historical_import_provenance": self.historical_import_provenance,
            "original_assignment_ceiling": self.original_assignment_ceiling,
            "historical_unused_allowance": self.original_assignment_ceiling - self.historical_imported_usage,
            "current_authorization_allowance": self.current_authorization_allowance,
            "total_current_attempts": self.total_current_attempts,
            "consumed_under_authorization": bk["U"],
            "successful_attempts": self.successful_attempts,
            "failed_attempts": self.failed_attempts,
            "interrupted_unresolved_attempts": self.interrupted_unresolved_attempts,
            "active_pending_attempts": self.active_pending_attempts,
            "total_cumulative_used": self.total_cumulative_used,
            "remaining_assignment_ceiling": bk["remaining_assignment"],
            "remaining_authorization_allowance": bk["remaining_authorization"],
            "effective_predictive_fit_allowance": bk["effective_remaining"],
            "authorization_state": self.authorization_state,
            "reservations": {k: dict(v) for k, v in self.reservations.items()},
            "state_classification": self.state_classification,
        }


def _validate_ledger_dict(
    data: Any,
    *,
    expected_assignment_id: str,
    expected_scope: str,
    expected_ceiling: int | None,
    state_classification: str,
) -> AssignmentFitLedgerSnapshot:
    if not isinstance(data, dict):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Assignment ledger must be a JSON object.",
            stage="ledger_validation",
        )
    required_keys = {
        "ledger_version",
        "ledger_scope",
        "assignment_id",
        "authorization_reference",
        "historical_imported_usage",
        "historical_imported_breakdown",
        "historical_import_provenance",
        "original_assignment_ceiling",
        "current_authorization_allowance",
        "total_current_attempts",
        "successful_attempts",
        "failed_attempts",
        "interrupted_unresolved_attempts",
        "active_pending_attempts",
        "reservations",
    }
    if not required_keys.issubset(data.keys()):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Assignment ledger missing required accounting fields.",
            stage="ledger_validation",
        )
    if data["ledger_version"] != LEDGER_VERSION:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Unsupported assignment ledger version.",
            stage="ledger_validation",
        )
    if data["ledger_scope"] != expected_scope:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Assignment ledger scope disagrees with caller interface.",
            stage="ledger_validation",
        )
    if data["assignment_id"] != expected_assignment_id:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Assignment ledger identity mismatch.",
            stage="ledger_validation",
        )
    auth_ref = data["authorization_reference"]
    if not isinstance(auth_ref, str) or not auth_ref.strip():
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Missing authorization_reference in ledger.",
            stage="ledger_validation",
        )
    if data["historical_import_provenance"] != HISTORICAL_IMPORT_PROVENANCE:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Historical import provenance mismatch.",
            stage="ledger_validation",
        )

    hist_total = data["historical_imported_usage"]
    ceiling = data["original_assignment_ceiling"]
    auth_allow = data["current_authorization_allowance"]
    tot_curr = data["total_current_attempts"]
    succ = data["successful_attempts"]
    fail = data["failed_attempts"]
    interr = data["interrupted_unresolved_attempts"]
    pend = data["active_pending_attempts"]

    for val in (hist_total, ceiling, auth_allow, tot_curr, succ, fail, interr, pend):
        if not _is_strict_nonneg_int(val):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Assignment ledger contains invalid, boolean, float, or negative counter.",
                stage="ledger_validation",
            )
    if expected_scope == GENUINE_LEDGER_SCOPE:
        if auth_ref not in ACTIVE_GENUINE_AUTHORIZATION_REFERENCES or auth_ref.startswith("SIMULATION_"):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Ledger authorization_reference is not active or is a simulation reference.",
                stage="ledger_validation",
            )
        policy_ceiling = resolve_authorization_ceiling(auth_ref)
        if expected_ceiling is not None and policy_ceiling != expected_ceiling:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Genuine assignment ceiling disagrees with policy.",
                stage="ledger_validation",
            )
        target_ceiling = policy_ceiling
        expected_policy_allow = resolve_authorization_fit_allowance(auth_ref)
        if auth_allow != expected_policy_allow:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Ledger authorization allowance disagrees with active genuine policy.",
                stage="ledger_validation",
            )
    else:
        if expected_ceiling is None:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Simulation ledger requires explicit expected_ceiling.",
                stage="ledger_validation",
            )
        target_ceiling = int(expected_ceiling)
        if not auth_ref.startswith(SIMULATION_AUTH_REFERENCE_PREFIX):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Simulation ledger must use a SIMULATION_ONLY_ authorization reference.",
                stage="ledger_validation",
            )

    if hist_total != HISTORICAL_M1_A14_IMPORTED_TOTAL or ceiling != target_ceiling:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Historical M1-A14 usage or approved cumulative ceiling disagrees with policy.",
            stage="ledger_validation",
        )
    auth_state = data.get("authorization_state", "ACTIVE")
    if not isinstance(auth_state, str) or auth_state not in ALLOWED_AUTHORIZATION_STATES:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid authorization_state in ledger.",
            stage="ledger_validation",
        )

    breakdown = data["historical_imported_breakdown"]
    if breakdown != HISTORICAL_M1_A14_IMPORTED_BREAKDOWN or sum(breakdown.values()) != hist_total:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Historical breakdown does not match authoritative M1-A14 import record.",
            stage="ledger_validation",
        )
    if succ + fail + interr + pend != tot_curr:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Current attempt counters do not reconcile with reservations.",
            stage="ledger_validation",
        )
    if hist_total + tot_curr > ceiling:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Ledger counters exceed assignment ceiling.",
            stage="ledger_validation",
            safe_context={"budget_used": hist_total + tot_curr, "budget_limit": ceiling},
        )
    if auth_allow - tot_curr < 0 and expected_scope == SIMULATION_LEDGER_SCOPE:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Consumed attempts exceed ledger authorization allowance.",
            stage="ledger_validation",
        )

    raw_res = data["reservations"]
    if not isinstance(raw_res, dict) or len(raw_res) != tot_curr:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Reservation count disagrees with total_current_attempts.",
            stage="ledger_validation",
        )
    counted = {"PENDING": 0, "SUCCEEDED": 0, "FAILED": 0, "INTERRUPTED_UNRESOLVED": 0}
    clean_res: dict[str, dict[str, Any]] = {}
    for rid, rinfo in raw_res.items():
        if not isinstance(rid, str) or not rid.strip() or not isinstance(rinfo, dict):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Malformed reservation entry in ledger.",
                stage="ledger_validation",
            )
        st = rinfo.get("status")
        if st not in ALLOWED_RESERVATION_STATES:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Unsupported reservation state in ledger.",
                stage="ledger_validation",
            )
        if not isinstance(rinfo.get("model_type"), str) or not rinfo.get("model_type"):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Reservation missing valid model_type.",
                stage="ledger_validation",
            )
        if not _is_strict_nonneg_int(rinfo.get("fold_id")):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Reservation missing valid fold_id.",
                stage="ledger_validation",
            )
        if not isinstance(rinfo.get("execution_id"), str) or not rinfo["execution_id"].strip():
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Reservation missing valid execution_id.",
                stage="ledger_validation",
            )
        counted[st] += 1
        clean_res[rid] = dict(rinfo)

    if (
        counted["PENDING"] != pend
        or counted["SUCCEEDED"] != succ
        or counted["FAILED"] != fail
        or counted["INTERRUPTED_UNRESOLVED"] != interr
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Reservation breakdown does not match summary counters.",
            stage="ledger_validation",
        )

    snap = AssignmentFitLedgerSnapshot(
        ledger_version=data["ledger_version"],
        ledger_scope=data["ledger_scope"],
        assignment_id=data["assignment_id"],
        authorization_reference=auth_ref,
        historical_imported_usage=hist_total,
        historical_imported_breakdown=dict(breakdown),
        historical_import_provenance=str(data["historical_import_provenance"]),
        original_assignment_ceiling=ceiling,
        current_authorization_allowance=auth_allow,
        total_current_attempts=tot_curr,
        successful_attempts=succ,
        failed_attempts=fail,
        interrupted_unresolved_attempts=interr,
        active_pending_attempts=pend,
        reservations=clean_res,
        state_classification=state_classification,
        authorization_state=auth_state,
    )
    snap.compute_allowance_breakdown()
    return snap


def _read_locked_ledger_raw(path: Path) -> dict[str, Any]:
    if not path.exists() or not path.is_file():
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Required assignment fit ledger is missing (fail closed).",
            stage="ledger_validation",
        )
    try:
        raw_text = path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except Exception:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Assignment fit ledger is unreadable or corrupted JSON.",
            stage="ledger_validation",
        ) from None
    if not isinstance(parsed, dict):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Assignment ledger must be a JSON object.",
            stage="ledger_validation",
        )
    return parsed


def _build_initial_payload(
    *,
    ledger_scope: str,
    authorization_reference: str,
    ceiling: int,
    auth_allowance: int,
) -> dict[str, Any]:
    return {
        "ledger_version": LEDGER_VERSION,
        "ledger_scope": ledger_scope,
        "assignment_id": ORIGINAL_ASSIGNMENT_ID,
        "authorization_reference": authorization_reference,
        "historical_imported_usage": HISTORICAL_M1_A14_IMPORTED_TOTAL,
        "historical_imported_breakdown": dict(HISTORICAL_M1_A14_IMPORTED_BREAKDOWN),
        "historical_import_provenance": HISTORICAL_IMPORT_PROVENANCE,
        "original_assignment_ceiling": ceiling,
        "current_authorization_allowance": auth_allowance,
        "total_current_attempts": 0,
        "successful_attempts": 0,
        "failed_attempts": 0,
        "interrupted_unresolved_attempts": 0,
        "active_pending_attempts": 0,
        "authorization_state": "ACTIVE",
        "reservations": {},
    }


def _reserve_in_locked_transaction(
    path: Path,
    *,
    expected_scope: str,
    expected_ceiling: int | None,
    reservation_id: str,
    execution_id: str,
    model_type: str,
    fold_id: int,
    caller_execution_limit: int | None,
    timeout_seconds: float,
) -> AssignmentFitLedgerSnapshot:
    if not isinstance(reservation_id, str) or not reservation_id.strip():
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "reservation_id must be a non-empty identifier.",
            stage="fit_budget",
        )
    if not isinstance(execution_id, str) or not execution_id.strip():
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "execution_id must be a non-empty identifier.",
            stage="fit_budget",
        )
    if not _is_strict_nonneg_int(fold_id):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "fold_id must be a non-negative integer.",
            stage="fit_budget",
        )

    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if snap.authorization_state != "ACTIVE":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Authorization is closed and permits no further reservations.",
                stage="fit_budget",
            )
        if reservation_id in snap.reservations:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Duplicate fit reservation identifier rejected.",
                stage="fit_budget",
            )

        bk = snap.compute_allowance_breakdown(
            execution_id=execution_id,
            execution_limit=caller_execution_limit,
        )
        if bk["effective_remaining"] < 1:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "No predictive fit allowance remains under active bounds.",
                stage="fit_budget",
                safe_context={
                    "model_type": model_type,
                    "fold_id": int(fold_id),
                    "budget_used": snap.total_cumulative_used,
                    "budget_limit": snap.original_assignment_ceiling,
                },
            )

        payload["reservations"][reservation_id] = {
            "model_type": model_type,
            "fold_id": int(fold_id),
            "execution_id": execution_id,
            "authorization_reference": snap.authorization_reference,
            "status": "PENDING",
        }
        payload["total_current_attempts"] += 1
        payload["active_pending_attempts"] += 1
        _atomic_write_json(path, payload)

        # Confirm successful persistence before releasing transaction ownership (P8-A15-01 step 8)
        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if reservation_id not in confirmed_snap.reservations or confirmed_snap.reservations[reservation_id]["status"] != "PENDING":
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Reservation persistence confirmation failed.",
                stage="fit_budget",
            )
        return confirmed_snap


def _finalize_in_locked_transaction(
    path: Path,
    *,
    expected_scope: str,
    expected_ceiling: int | None,
    reservation_id: str,
    final_status: str,
    timeout_seconds: float,
) -> AssignmentFitLedgerSnapshot:
    if final_status not in {"SUCCEEDED", "FAILED"}:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "final_status must be 'SUCCEEDED' or 'FAILED'.",
            stage="fit_budget",
        )
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if reservation_id not in snap.reservations or snap.reservations[reservation_id]["status"] != "PENDING":
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Reservation missing or not in PENDING state.",
                stage="fit_budget",
            )
        payload["reservations"][reservation_id]["status"] = final_status
        payload["active_pending_attempts"] -= 1
        if final_status == "SUCCEEDED":
            payload["successful_attempts"] += 1
        else:
            payload["failed_attempts"] += 1
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if confirmed_snap.reservations.get(reservation_id, {}).get("status") != final_status:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Finalization persistence confirmation failed.",
                stage="fit_budget",
            )
        return confirmed_snap


def _reconcile_in_locked_transaction(
    path: Path,
    *,
    expected_scope: str,
    expected_ceiling: int | None,
    timeout_seconds: float,
    execution_id: str | None = None,
    reservation_ids: tuple[str, ...] | list[str] | set[str] | None = None,
    require_explicit_ownership: bool = False,
) -> AssignmentFitLedgerSnapshot:
    if execution_id is not None and (not isinstance(execution_id, str) or not execution_id.strip()):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "execution_id filter must be a non-empty string when provided.",
            stage="ledger_validation",
        )
    normalized_res_ids: tuple[str, ...] | None = None
    if reservation_ids is not None:
        normalized_res_ids = tuple(str(rid) for rid in reservation_ids)
        if not normalized_res_ids or any(not rid.strip() for rid in normalized_res_ids):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "reservation_ids filter must be a non-empty collection of non-empty IDs.",
                stage="ledger_validation",
            )
    if require_explicit_ownership and execution_id is None and normalized_res_ids is None:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Unrestricted collective pending reconciliation is prohibited without explicit ownership scope.",
            stage="ledger_validation",
        )

    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        reservations = payload["reservations"]
        if normalized_res_ids is not None:
            for rid in normalized_res_ids:
                if rid not in reservations:
                    raise TrainingPipelineError(
                        TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                        "Unknown reservation_id supplied for interruption reconciliation.",
                        stage="ledger_validation",
                    )
                if execution_id is not None and reservations[rid].get("execution_id") != execution_id:
                    raise TrainingPipelineError(
                        TrainingErrorCode.AUTHORIZATION_DENIED,
                        "Reservation execution_id ownership mismatch during interruption reconciliation.",
                        stage="ledger_validation",
                    )

        if execution_id is None and normalized_res_ids is None:
            pending_owners = {
                str(rinfo.get("execution_id"))
                for rinfo in reservations.values()
                if rinfo.get("status") == "PENDING"
            }
            if len(pending_owners) > 1:
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Collective pending reconciliation rejected across multiple distinct executions.",
                    stage="ledger_validation",
                )

        if snap.active_pending_attempts == 0:
            return snap
        converted = 0
        target_res_set = set(normalized_res_ids) if normalized_res_ids is not None else None
        for rid, rinfo in reservations.items():
            if rinfo["status"] != "PENDING":
                continue
            if target_res_set is not None and rid not in target_res_set:
                continue
            if execution_id is not None and rinfo.get("execution_id") != execution_id:
                continue
            rinfo["status"] = "INTERRUPTED_UNRESOLVED"
            converted += 1
        if converted == 0:
            return snap
        payload["active_pending_attempts"] -= converted
        payload["interrupted_unresolved_attempts"] += converted
        _atomic_write_json(path, payload)
        confirmed_raw = _read_locked_ledger_raw(path)
        return _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=expected_scope,
            expected_ceiling=expected_ceiling,
            state_classification="EXISTING_LEDGER_LOADED",
        )


# ---------------------------------------------------------------------------
# Genuine Assignment Accounting Public API (P8-A15-03 isolated; 0 fits under M1-A16)
# ---------------------------------------------------------------------------


def initialize_genuine_assignment_ledger(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    authorization_reference: str = M1_A16_AUTHORIZATION_REFERENCE,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Controlled first initialization of a genuine assignment ledger (never overwrites existing ledger)."""
    if authorization_reference not in ACTIVE_GENUINE_AUTHORIZATION_REFERENCES:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Genuine ledger initialization requires an active genuine authorization reference.",
            stage="ledger_validation",
        )
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        if path.exists():
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Existing assignment ledger cannot be overwritten or reinitialized.",
                stage="ledger_validation",
            )
        auth_allow = resolve_authorization_fit_allowance(authorization_reference)
        auth_ceiling = resolve_authorization_ceiling(authorization_reference)
        payload = _build_initial_payload(
            ledger_scope=GENUINE_LEDGER_SCOPE,
            authorization_reference=authorization_reference,
            ceiling=auth_ceiling,
            auth_allowance=auth_allow,
        )
        _atomic_write_json(path, payload)
        confirmed = _read_locked_ledger_raw(path)
        return _validate_ledger_dict(
            confirmed,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=auth_ceiling,
            state_classification="FIRST_AUTHORIZED_INIT",
        )


def initialize_assignment_ledger(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    authorization_reference: str = M1_A16_AUTHORIZATION_REFERENCE,
) -> AssignmentFitLedgerSnapshot:
    """Backward-named wrapper strictly delegating to non-overwriting genuine initialization (no simulation args)."""
    return initialize_genuine_assignment_ledger(
        ledger_path=ledger_path,
        authorization_reference=authorization_reference,
    )


def load_assignment_ledger(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    expected_assignment_id: str = ORIGINAL_ASSIGNMENT_ID,
    expected_authorization_reference: str | None = None,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized fail-closed loader for genuine assignment ledgers (rejects simulation ledgers)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        parsed = _read_locked_ledger_raw(path)
        snap = _validate_ledger_dict(
            parsed,
            expected_assignment_id=expected_assignment_id,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=None,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if expected_authorization_reference is not None and snap.authorization_reference != expected_authorization_reference:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Assignment ledger authorization reference disagrees with execution context.",
                stage="ledger_validation",
            )
        return snap


def reserve_fit_in_ledger(
    ledger_path: Path,
    *,
    reservation_id: str,
    model_type: str,
    fold_id: int,
    execution_id: str = "genuine_exec",
    caller_execution_limit: int | None = None,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized genuine reservation transaction governed by active genuine policy ceiling & allowance."""
    return _reserve_in_locked_transaction(
        Path(ledger_path),
        expected_scope=GENUINE_LEDGER_SCOPE,
        expected_ceiling=None,
        reservation_id=reservation_id,
        execution_id=execution_id,
        model_type=model_type,
        fold_id=fold_id,
        caller_execution_limit=caller_execution_limit,
        timeout_seconds=timeout_seconds,
    )


def finalize_ledger_reservation(
    ledger_path: Path,
    *,
    reservation_id: str,
    final_status: str,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized genuine reservation finalization (SUCCEEDED or FAILED; failed fits never refunded)."""
    return _finalize_in_locked_transaction(
        Path(ledger_path),
        expected_scope=GENUINE_LEDGER_SCOPE,
        expected_ceiling=None,
        reservation_id=reservation_id,
        final_status=final_status,
        timeout_seconds=timeout_seconds,
    )


def reconcile_interrupted_reservations(
    ledger_path: Path,
    *,
    execution_id: str | None = None,
    reservation_ids: tuple[str, ...] | list[str] | set[str] | None = None,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized genuine interruption reconciliation scoped strictly to owned PENDING reservations."""
    return _reconcile_in_locked_transaction(
        Path(ledger_path),
        expected_scope=GENUINE_LEDGER_SCOPE,
        expected_ceiling=None,
        timeout_seconds=timeout_seconds,
        execution_id=execution_id,
        reservation_ids=reservation_ids,
        require_explicit_ownership=True,
    )


def activate_m1_a18_synthetic_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    approved_execution_identities: tuple[str, ...] = (
        "cmp_m1a18_syn__trial_logreg_balanced__principal",
        "cmp_m1a18_syn__trial_rf_balanced_sub__principal",
        "cmp_m1a18_syn__trial_xgb_fixed_spw2__principal",
    ),
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Fail-closed persistent policy transition activating M1-A18 (ceiling 60->62, allowance 0->15)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=ORIGINAL_ASSIGNMENT_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A16_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "ACTIVE"
            or current_snap.historical_imported_usage != HISTORICAL_M1_A14_IMPORTED_TOTAL
            or current_snap.original_assignment_ceiling != ORIGINAL_ASSIGNMENT_CEILING
            or current_snap.current_authorization_allowance != 0
            or current_snap.total_current_attempts != 0
            or current_snap.active_pending_attempts != 0
            or bool(current_snap.reservations)
            or "policy_transition" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Baseline genuine ledger state does not match M1-A16 preconditions for M1-A18 activation.",
                stage="ledger_validation",
            )

        transition_record = {
            "previous_authorization_reference": M1_A16_AUTHORIZATION_REFERENCE,
            "previous_cumulative_ceiling": ORIGINAL_ASSIGNMENT_CEILING,
            "previous_additional_allowance": 0,
            "new_authorization_reference": M1_A18_AUTHORIZATION_REFERENCE,
            "new_cumulative_ceiling": M1_A18_APPROVED_CEILING,
            "new_maximum_additional_attempts": M1_A18_MAX_ADDITIONAL_ATTEMPTS,
            "historical_imported_usage": HISTORICAL_M1_A14_IMPORTED_TOTAL,
            "approved_scope": "DEVELOPMENT_TRAINING_SYNTHETIC_ONLY",
            "approved_execution_identities": list(approved_execution_identities),
        }
        payload["authorization_reference"] = M1_A18_AUTHORIZATION_REFERENCE
        payload["original_assignment_ceiling"] = M1_A18_APPROVED_CEILING
        payload["current_authorization_allowance"] = M1_A18_MAX_ADDITIONAL_ATTEMPTS
        payload["authorization_state"] = "ACTIVE"
        payload["policy_transition"] = transition_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A18_APPROVED_CEILING,
            state_classification="M1_A18_AUTHORIZED_ACTIVE",
        )
        return confirmed_snap, transition_record


def close_m1_a18_synthetic_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    closure_reason: str = "M1_A18_CAMPAIGN_TERMINATED",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Close active M1-A18 authorization permanently so no further attempts can initiate (even if stopped early)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A18_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if current_snap.authorization_reference != M1_A18_AUTHORIZATION_REFERENCE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Only active M1-A18 authorization can be closed by close_m1_a18_synthetic_authorization.",
                stage="ledger_validation",
            )
        if current_snap.active_pending_attempts != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Cannot close M1-A18 authorization while PENDING reservations exist; reconcile first.",
                stage="ledger_validation",
            )
        if current_snap.authorization_state == "CLOSED":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "M1-A18 authorization is already CLOSED.",
                stage="ledger_validation",
            )

        bk = current_snap.compute_allowance_breakdown()
        closure_record = {
            "authorization_reference": M1_A18_AUTHORIZATION_REFERENCE,
            "previous_state": current_snap.authorization_state,
            "new_state": "CLOSED",
            "closure_reason": str(closure_reason),
            "historical_imported_usage": current_snap.historical_imported_usage,
            "consumed_m1_a18_attempts": current_snap.total_current_attempts,
            "final_cumulative_consumed": current_snap.total_cumulative_used,
            "approved_ceiling": current_snap.original_assignment_ceiling,
            "unused_capacity_rendered_inactive": bk["remaining_authorization"],
            "effective_remaining_after_closure": 0,
        }
        payload["authorization_state"] = "CLOSED"
        payload["closure_record"] = closure_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A18_APPROVED_CEILING,
            state_classification="M1_A18_AUTHORIZATION_CLOSED",
        )
        return confirmed_snap, closure_record


def activate_m1_a20_stage8e_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    approved_model_config_fingerprints: dict[str, str],
    approved_execution_identities: tuple[str, ...] = (
        "cmp_m1a20_stage8e__trial_logreg_balanced__principal",
        "cmp_m1a20_stage8e__trial_rf_balanced_sub__principal",
        "cmp_m1a20_stage8e__trial_xgb_fixed_spw2__principal",
    ),
    allowed_folds: tuple[int, ...] = (0, 1, 2, 3, 4),
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Fail-closed persistent policy transition activating M1-A20 Stage 8E (ceiling 62->77, allowance 0->15)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A18_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A18_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.historical_imported_usage != HISTORICAL_M1_A14_IMPORTED_TOTAL
            or current_snap.original_assignment_ceiling != M1_A18_APPROVED_CEILING
            or current_snap.total_current_attempts != M1_A18_MAX_ADDITIONAL_ATTEMPTS
            or current_snap.successful_attempts != M1_A18_MAX_ADDITIONAL_ATTEMPTS
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or current_snap.total_cumulative_used != M1_A18_APPROVED_CEILING
            or len(current_snap.reservations) != M1_A18_MAX_ADDITIONAL_ATTEMPTS
            or "stage8e_policy_transition" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Baseline genuine ledger state does not match closed M1-A18 62/62 preconditions for Stage 8E activation.",
                stage="ledger_validation",
            )

        transition_record = {
            "previous_authorization_reference": M1_A18_AUTHORIZATION_REFERENCE,
            "previous_authorization_state": current_snap.authorization_state,
            "previous_cumulative_ceiling": M1_A18_APPROVED_CEILING,
            "historical_imported_usage": HISTORICAL_M1_A14_IMPORTED_TOTAL,
            "completed_m1_a18_usage": M1_A18_MAX_ADDITIONAL_ATTEMPTS,
            "previous_cumulative_consumed": current_snap.total_cumulative_used,
            "new_authorization_reference": M1_A20_AUTHORIZATION_REFERENCE,
            "new_cumulative_ceiling": M1_A20_APPROVED_CEILING,
            "new_maximum_additional_attempts": M1_A20_MAX_ADDITIONAL_ATTEMPTS,
            "approved_scope": "RESEARCH_V2_TRAINING_ONLY",
            "approved_dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "approved_split_fingerprint": split_fingerprint,
            "approved_model_config_fingerprints": dict(approved_model_config_fingerprints),
            "approved_execution_identities": list(approved_execution_identities),
            "allowed_folds": list(allowed_folds),
        }
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a18_policy_transition"] = payload.get("policy_transition")
        prior_records["m1_a18_closure_record"] = payload.get("closure_record")
        payload["prior_authorization_records"] = prior_records
        payload["authorization_reference"] = M1_A20_AUTHORIZATION_REFERENCE
        payload["original_assignment_ceiling"] = M1_A20_APPROVED_CEILING
        payload["current_authorization_allowance"] = M1_A20_MAX_ADDITIONAL_ATTEMPTS
        payload["authorization_state"] = "ACTIVE"
        payload["policy_transition"] = transition_record
        payload["stage8e_policy_transition"] = transition_record
        payload.pop("closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A20_APPROVED_CEILING,
            state_classification="M1_A20_STAGE8E_AUTHORIZED_ACTIVE",
        )
        return confirmed_snap, transition_record


def close_m1_a20_stage8e_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    closure_reason: str = "M1_A20_STAGE8E_CAMPAIGN_COMPLETED",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Close active M1-A20 Stage 8E authorization permanently so no further attempts can initiate."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A20_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if current_snap.authorization_reference != M1_A20_AUTHORIZATION_REFERENCE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Only active M1-A20 Stage 8E authorization can be closed by close_m1_a20_stage8e_authorization.",
                stage="ledger_validation",
            )
        if current_snap.active_pending_attempts != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Cannot close M1-A20 authorization while PENDING reservations exist; reconcile first.",
                stage="ledger_validation",
            )
        if current_snap.authorization_state == "CLOSED":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "M1-A20 Stage 8E authorization is already CLOSED.",
                stage="ledger_validation",
            )

        bk = current_snap.compute_allowance_breakdown()
        consumed_m1_a20 = current_snap.consumed_for_authorization(M1_A20_AUTHORIZATION_REFERENCE)
        closure_record = {
            "authorization_reference": M1_A20_AUTHORIZATION_REFERENCE,
            "previous_state": current_snap.authorization_state,
            "new_state": "CLOSED",
            "closure_reason": str(closure_reason),
            "historical_imported_usage": current_snap.historical_imported_usage,
            "consumed_m1_a18_attempts": current_snap.consumed_for_authorization(M1_A18_AUTHORIZATION_REFERENCE),
            "consumed_m1_a20_attempts": consumed_m1_a20,
            "final_cumulative_consumed": current_snap.total_cumulative_used,
            "approved_ceiling": current_snap.original_assignment_ceiling,
            "unused_capacity_rendered_inactive": bk["remaining_authorization"],
            "effective_remaining_after_closure": 0,
        }
        payload["authorization_state"] = "CLOSED"
        payload["closure_record"] = closure_record
        payload["stage8e_closure_record"] = closure_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A20_APPROVED_CEILING,
            state_classification="M1_A20_STAGE8E_AUTHORIZATION_CLOSED",
        )
        return confirmed_snap, closure_record


def activate_m1_a21_phase9_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    approved_baseline_config_fingerprints: dict[str, str],
    approved_execution_identities: tuple[str, ...] = (
        "cmp_m1a21_p9__trial_p9_dummy_prior__principal",
        "cmp_m1a21_p9__trial_p9_egfr_lr_bal__principal",
    ),
    allowed_folds: tuple[int, ...] = (0, 1, 2, 3, 4),
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Fail-closed persistent policy transition activating M1-A21 Phase 9 baselines (ceiling 77->87, allowance 0->10)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A20_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        expected_prior_total = M1_A18_MAX_ADDITIONAL_ATTEMPTS + M1_A20_MAX_ADDITIONAL_ATTEMPTS
        if (
            current_snap.authorization_reference != M1_A20_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.historical_imported_usage != HISTORICAL_M1_A14_IMPORTED_TOTAL
            or current_snap.original_assignment_ceiling != M1_A20_APPROVED_CEILING
            or current_snap.total_current_attempts != expected_prior_total
            or current_snap.successful_attempts != expected_prior_total
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or current_snap.total_cumulative_used != M1_A20_APPROVED_CEILING
            or len(current_snap.reservations) != expected_prior_total
            or "phase9_policy_transition" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Baseline genuine ledger state does not match closed M1-A20 77/77 preconditions for Phase 9 activation.",
                stage="ledger_validation",
            )
        if sorted(approved_baseline_config_fingerprints.keys()) != [
            "dummy_prior",
            "egfr_only_logistic_regression",
        ]:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Phase 9 activation requires exact approved baseline config fingerprints for both baselines only.",
                stage="ledger_validation",
            )

        transition_record = {
            "previous_authorization_reference": M1_A20_AUTHORIZATION_REFERENCE,
            "previous_authorization_state": current_snap.authorization_state,
            "previous_cumulative_ceiling": M1_A20_APPROVED_CEILING,
            "historical_imported_usage": HISTORICAL_M1_A14_IMPORTED_TOTAL,
            "completed_m1_a18_usage": current_snap.consumed_for_authorization(M1_A18_AUTHORIZATION_REFERENCE),
            "completed_m1_a20_usage": current_snap.consumed_for_authorization(M1_A20_AUTHORIZATION_REFERENCE),
            "previous_cumulative_consumed": current_snap.total_cumulative_used,
            "new_authorization_reference": M1_A21_AUTHORIZATION_REFERENCE,
            "new_cumulative_ceiling": M1_A21_APPROVED_CEILING,
            "new_maximum_additional_attempts": M1_A21_MAX_ADDITIONAL_ATTEMPTS,
            "max_attempts_per_baseline": 5,
            "approved_scope": "PHASE9_DEVELOPMENT_BASELINES_ONLY",
            "approved_dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "approved_split_fingerprint": split_fingerprint,
            "approved_baseline_config_fingerprints": dict(approved_baseline_config_fingerprints),
            "approved_execution_identities": list(approved_execution_identities),
            "allowed_folds": list(allowed_folds),
        }
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a20_stage8e_policy_transition"] = payload.get("stage8e_policy_transition")
        prior_records["m1_a20_stage8e_closure_record"] = payload.get("stage8e_closure_record")
        payload["prior_authorization_records"] = prior_records
        payload["authorization_reference"] = M1_A21_AUTHORIZATION_REFERENCE
        payload["original_assignment_ceiling"] = M1_A21_APPROVED_CEILING
        payload["current_authorization_allowance"] = M1_A21_MAX_ADDITIONAL_ATTEMPTS
        payload["authorization_state"] = "ACTIVE"
        payload["policy_transition"] = transition_record
        payload["phase9_policy_transition"] = transition_record
        payload.pop("closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="M1_A21_PHASE9_AUTHORIZED_ACTIVE",
        )
        return confirmed_snap, transition_record


def close_m1_a21_phase9_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    closure_reason: str = "M1_A21_PHASE9_BASELINE_CAMPAIGN_COMPLETED",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Close active M1-A21 Phase 9 authorization permanently so no further baseline attempts can initiate."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if current_snap.authorization_reference != M1_A21_AUTHORIZATION_REFERENCE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Only active M1-A21 Phase 9 authorization can be closed by close_m1_a21_phase9_authorization.",
                stage="ledger_validation",
            )
        if current_snap.active_pending_attempts != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Cannot close M1-A21 authorization while PENDING reservations exist; reconcile first.",
                stage="ledger_validation",
            )
        if current_snap.authorization_state == "CLOSED":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "M1-A21 Phase 9 authorization is already CLOSED.",
                stage="ledger_validation",
            )

        bk = current_snap.compute_allowance_breakdown()
        closure_record = {
            "authorization_reference": M1_A21_AUTHORIZATION_REFERENCE,
            "previous_state": current_snap.authorization_state,
            "new_state": "CLOSED",
            "closure_reason": str(closure_reason),
            "historical_imported_usage": current_snap.historical_imported_usage,
            "consumed_m1_a18_attempts": current_snap.consumed_for_authorization(M1_A18_AUTHORIZATION_REFERENCE),
            "consumed_m1_a20_attempts": current_snap.consumed_for_authorization(M1_A20_AUTHORIZATION_REFERENCE),
            "consumed_m1_a21_attempts": current_snap.consumed_for_authorization(M1_A21_AUTHORIZATION_REFERENCE),
            "final_cumulative_consumed": current_snap.total_cumulative_used,
            "approved_ceiling": current_snap.original_assignment_ceiling,
            "unused_capacity_rendered_inactive": bk["remaining_authorization"],
            "effective_remaining_after_closure": 0,
        }
        payload["authorization_state"] = "CLOSED"
        payload["closure_record"] = closure_record
        payload["phase9_closure_record"] = closure_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="M1_A21_PHASE9_AUTHORIZATION_CLOSED",
        )
        return confirmed_snap, closure_record


def resume_unused_m1_a21_phase9_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    reason: str = "RESUME_AFTER_PREFLIGHT_ZERO_FIT_DEFECT_FIX",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Audited one-time reactivation strictly when M1-A21 closed with zero fits consumed at 77/87."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        expected_prior_total = M1_A18_MAX_ADDITIONAL_ATTEMPTS + M1_A20_MAX_ADDITIONAL_ATTEMPTS
        if (
            current_snap.authorization_reference != M1_A21_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.original_assignment_ceiling != M1_A21_APPROVED_CEILING
            or current_snap.current_authorization_allowance != M1_A21_MAX_ADDITIONAL_ATTEMPTS
            or current_snap.total_cumulative_used != M1_A20_APPROVED_CEILING
            or current_snap.total_current_attempts != expected_prior_total
            or current_snap.consumed_for_authorization(M1_A21_AUTHORIZATION_REFERENCE) != 0
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or "phase9_preflight_resumption_record" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Cannot resume M1-A21 authorization: ledger is not in untouched zero-fit preflight closure state.",
                stage="ledger_validation",
            )
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a21_preflight_zero_fit_closure"] = payload.get("phase9_closure_record")
        payload["prior_authorization_records"] = prior_records
        resumption_record = {
            "authorization_reference": M1_A21_AUTHORIZATION_REFERENCE,
            "previous_state": "CLOSED",
            "new_state": "ACTIVE",
            "reason": str(reason),
            "prior_m1_a21_consumed_attempts": 0,
            "cumulative_consumed_at_resumption": current_snap.total_cumulative_used,
            "approved_ceiling_unchanged": M1_A21_APPROVED_CEILING,
            "available_allowance_after_resumption": M1_A21_MAX_ADDITIONAL_ATTEMPTS,
            "prior_preflight_closure_preserved": True,
        }
        payload["authorization_state"] = "ACTIVE"
        payload["phase9_preflight_resumption_record"] = resumption_record
        payload.pop("closure_record", None)
        payload.pop("phase9_closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="M1_A21_PHASE9_RESUMED_ACTIVE_AFTER_ZERO_FIT_PREFLIGHT",
        )
        return confirmed_snap, resumption_record


def activate_m1_a21_r01_replacement_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    approved_baseline_config_fingerprints: dict[str, str],
    original_consumed_reservation_id: str = "cmp_m1a21_p9__trial_p9_dummy_prior__principal__fold0",
    approved_execution_identities: tuple[str, ...] = (
        "cmp_m1a21_p9r01__trial_p9_dummy_prior__principal",
        "cmp_m1a21_p9__trial_p9_egfr_lr_bal__principal",
    ),
    allowed_folds: tuple[int, ...] = (0, 1, 2, 3, 4),
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Fail-closed persistent transition from closed M1-A21 (78/87) to M1-A21-R01 (78/88, +10 remaining)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A21_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.original_assignment_ceiling != M1_A21_APPROVED_CEILING
            or current_snap.total_cumulative_used != 78
            or current_snap.consumed_for_authorization(M1_A21_AUTHORIZATION_REFERENCE) != 1
            or original_consumed_reservation_id not in current_snap.reservations
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or "phase9_r01_policy_transition" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Ledger does not match closed M1-A21 78/87 baseline preconditions for M1-A21-R01 replacement.",
                stage="ledger_validation",
            )
        transition_record = {
            "previous_authorization_reference": M1_A21_AUTHORIZATION_REFERENCE,
            "previous_authorization_state": "CLOSED",
            "previous_cumulative_ceiling": M1_A21_APPROVED_CEILING,
            "previous_cumulative_consumed": 78,
            "original_consumed_reservation_preserved": original_consumed_reservation_id,
            "previous_unused_capacity_absorbed": 9,
            "newly_authorized_replacement_attempts": 1,
            "new_authorization_reference": M1_A21_R01_AUTHORIZATION_REFERENCE,
            "new_cumulative_ceiling": M1_A21_R01_APPROVED_CEILING,
            "new_maximum_additional_attempts": M1_A21_R01_MAX_ADDITIONAL_ATTEMPTS,
            "approved_scope": "PHASE9_DEVELOPMENT_BASELINES_R01_REPLACEMENT",
            "approved_dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "approved_split_fingerprint": split_fingerprint,
            "approved_baseline_config_fingerprints": dict(approved_baseline_config_fingerprints),
            "approved_execution_identities": list(approved_execution_identities),
            "allowed_folds": list(allowed_folds),
        }
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a21_original_policy_transition"] = payload.get("phase9_policy_transition")
        prior_records["m1_a21_original_closure_record"] = payload.get("phase9_closure_record")
        payload["prior_authorization_records"] = prior_records
        payload["authorization_reference"] = M1_A21_R01_AUTHORIZATION_REFERENCE
        payload["original_assignment_ceiling"] = M1_A21_R01_APPROVED_CEILING
        payload["current_authorization_allowance"] = M1_A21_R01_MAX_ADDITIONAL_ATTEMPTS
        payload["authorization_state"] = "ACTIVE"
        payload["policy_transition"] = transition_record
        payload["phase9_r01_policy_transition"] = transition_record
        payload.pop("closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_R01_APPROVED_CEILING,
            state_classification="M1_A21_R01_AUTHORIZED_ACTIVE",
        )
        return confirmed_snap, transition_record


def close_m1_a21_r01_replacement_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    closure_reason: str = "M1_A21_R01_PHASE9_BASELINE_CAMPAIGN_COMPLETED",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Close active M1-A21-R01 authorization permanently so no further attempts can initiate."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_R01_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if current_snap.authorization_reference != M1_A21_R01_AUTHORIZATION_REFERENCE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Only active M1-A21-R01 authorization can be closed by close_m1_a21_r01_replacement_authorization.",
                stage="ledger_validation",
            )
        if current_snap.active_pending_attempts != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Cannot close M1-A21-R01 authorization while PENDING reservations exist; reconcile first.",
                stage="ledger_validation",
            )
        if current_snap.authorization_state == "CLOSED":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "M1-A21-R01 authorization is already CLOSED.",
                stage="ledger_validation",
            )
        bk = current_snap.compute_allowance_breakdown()
        closure_record = {
            "authorization_reference": M1_A21_R01_AUTHORIZATION_REFERENCE,
            "previous_state": current_snap.authorization_state,
            "new_state": "CLOSED",
            "closure_reason": str(closure_reason),
            "historical_imported_usage": current_snap.historical_imported_usage,
            "consumed_m1_a18_attempts": current_snap.consumed_for_authorization(M1_A18_AUTHORIZATION_REFERENCE),
            "consumed_m1_a20_attempts": current_snap.consumed_for_authorization(M1_A20_AUTHORIZATION_REFERENCE),
            "consumed_m1_a21_original_attempts": current_snap.consumed_for_authorization(M1_A21_AUTHORIZATION_REFERENCE),
            "consumed_m1_a21_r01_attempts": current_snap.consumed_for_authorization(M1_A21_R01_AUTHORIZATION_REFERENCE),
            "final_cumulative_consumed": current_snap.total_cumulative_used,
            "approved_ceiling": current_snap.original_assignment_ceiling,
            "unused_capacity_rendered_inactive": bk["remaining_authorization"],
            "effective_remaining_after_closure": 0,
        }
        payload["authorization_state"] = "CLOSED"
        payload["closure_record"] = closure_record
        payload["phase9_r01_closure_record"] = closure_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_R01_APPROVED_CEILING,
            state_classification="M1_A21_R01_AUTHORIZATION_CLOSED",
        )
        return confirmed_snap, closure_record


def activate_m1_a22_phase10_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    approved_model_config_fingerprints: dict[str, str],
    approved_execution_identities: tuple[str, ...],
    allowed_folds: tuple[int, ...] = (0, 1, 2, 3, 4),
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Fail-closed persistent transition from closed M1-A21-R01 (88/88) to M1-A22 Phase 10 (88/106, +18)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A21_R01_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A21_R01_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.original_assignment_ceiling != M1_A21_R01_APPROVED_CEILING
            or current_snap.total_cumulative_used != 88
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or "cmp_m1a21_p9__trial_p9_dummy_prior__principal__fold0" not in current_snap.reservations
            or "phase10_policy_transition" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Ledger does not match closed M1-A21-R01 88/88 preconditions for Phase 10 activation.",
                stage="ledger_validation",
            )
        if sorted(approved_model_config_fingerprints.keys()) != [
            "logistic_regression",
            "random_forest",
            "xgboost",
        ]:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Phase 10 activation requires exact primary model config fingerprints only (no baselines).",
                stage="ledger_validation",
            )
        transition_record = {
            "previous_authorization_reference": M1_A21_R01_AUTHORIZATION_REFERENCE,
            "previous_authorization_state": "CLOSED",
            "previous_cumulative_ceiling": M1_A21_R01_APPROVED_CEILING,
            "previous_cumulative_consumed": 88,
            "original_dummy_fold0_preserved": "cmp_m1a21_p9__trial_p9_dummy_prior__principal__fold0",
            "new_authorization_reference": M1_A22_AUTHORIZATION_REFERENCE,
            "new_cumulative_ceiling": M1_A22_APPROVED_CEILING,
            "new_maximum_additional_attempts": M1_A22_MAX_ADDITIONAL_ATTEMPTS,
            "cv_reproduction_attempts": 15,
            "full_development_refit_attempts": 3,
            "max_attempts_per_model_family": 6,
            "approved_execution_purposes": ["CV_REPRODUCTION", "FULL_DEVELOPMENT_REFIT"],
            "approved_scope": "PHASE10_OPTIONC_PRIMARY_MODELS_ONLY",
            "approved_dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "approved_split_fingerprint": split_fingerprint,
            "approved_model_config_fingerprints": dict(approved_model_config_fingerprints),
            "approved_execution_identities": list(approved_execution_identities),
            "allowed_folds": list(allowed_folds),
        }
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a21_r01_policy_transition"] = payload.get("phase9_r01_policy_transition")
        prior_records["m1_a21_r01_closure_record"] = payload.get("phase9_r01_closure_record")
        payload["prior_authorization_records"] = prior_records
        payload["authorization_reference"] = M1_A22_AUTHORIZATION_REFERENCE
        payload["original_assignment_ceiling"] = M1_A22_APPROVED_CEILING
        payload["current_authorization_allowance"] = M1_A22_MAX_ADDITIONAL_ATTEMPTS
        payload["authorization_state"] = "ACTIVE"
        payload["policy_transition"] = transition_record
        payload["phase10_policy_transition"] = transition_record
        payload.pop("closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="M1_A22_PHASE10_AUTHORIZED_ACTIVE",
        )
        return confirmed_snap, transition_record


def close_m1_a22_phase10_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    closure_reason: str = "M1_A22_PHASE10_CAMPAIGN_COMPLETED",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Close active M1-A22 Phase 10 authorization permanently so no further attempts can initiate."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if current_snap.authorization_reference != M1_A22_AUTHORIZATION_REFERENCE:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Only active M1-A22 Phase 10 authorization can be closed by close_m1_a22_phase10_authorization.",
                stage="ledger_validation",
            )
        if current_snap.active_pending_attempts != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Cannot close M1-A22 authorization while PENDING reservations exist; reconcile first.",
                stage="ledger_validation",
            )
        if current_snap.authorization_state == "CLOSED":
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "M1-A22 Phase 10 authorization is already CLOSED.",
                stage="ledger_validation",
            )
        bk = current_snap.compute_allowance_breakdown()
        closure_record = {
            "authorization_reference": M1_A22_AUTHORIZATION_REFERENCE,
            "previous_state": current_snap.authorization_state,
            "new_state": "CLOSED",
            "closure_reason": str(closure_reason),
            "historical_imported_usage": current_snap.historical_imported_usage,
            "consumed_m1_a18_attempts": current_snap.consumed_for_authorization(M1_A18_AUTHORIZATION_REFERENCE),
            "consumed_m1_a20_attempts": current_snap.consumed_for_authorization(M1_A20_AUTHORIZATION_REFERENCE),
            "consumed_m1_a21_original_attempts": current_snap.consumed_for_authorization(M1_A21_AUTHORIZATION_REFERENCE),
            "consumed_m1_a21_r01_attempts": current_snap.consumed_for_authorization(M1_A21_R01_AUTHORIZATION_REFERENCE),
            "consumed_m1_a22_attempts": current_snap.consumed_for_authorization(M1_A22_AUTHORIZATION_REFERENCE),
            "final_cumulative_consumed": current_snap.total_cumulative_used,
            "approved_ceiling": current_snap.original_assignment_ceiling,
            "unused_capacity_rendered_inactive": bk["remaining_authorization"],
            "effective_remaining_after_closure": 0,
        }
        payload["authorization_state"] = "CLOSED"
        payload["closure_record"] = closure_record
        payload["phase10_closure_record"] = closure_record
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="M1_A22_PHASE10_AUTHORIZATION_CLOSED",
        )
        return confirmed_snap, closure_record


def resume_partial_m1_a22_phase10_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    reason: str = "RESUME_REMAINING_13_UNUSED_FITS_AFTER_LR_CV_DICT_KEY_FIX",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Audited resumption of remaining unused M1-A22 allowance (ceiling 106 unchanged, 0 retries/refunds)."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A22_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.original_assignment_ceiling != M1_A22_APPROVED_CEILING
            or current_snap.total_cumulative_used != 93
            or current_snap.consumed_for_authorization(M1_A22_AUTHORIZATION_REFERENCE) != 5
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or "phase10_partial_resumption_record" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Cannot resume remaining M1-A22 allowance: unexpected ledger state.",
                stage="ledger_validation",
            )
        bk = current_snap.compute_allowance_breakdown()
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a22_partial_closure_at_93"] = payload.get("phase10_closure_record")
        payload["prior_authorization_records"] = prior_records
        resumption_record = {
            "authorization_reference": M1_A22_AUTHORIZATION_REFERENCE,
            "previous_state": "CLOSED",
            "new_state": "ACTIVE",
            "reason": str(reason),
            "prior_m1_a22_consumed_attempts_preserved": 5,
            "cumulative_consumed_at_resumption": 93,
            "approved_ceiling_unchanged": M1_A22_APPROVED_CEILING,
            "remaining_unused_allowance": bk["remaining_authorization"],
            "retries_or_refunds_granted": 0,
        }
        payload["authorization_state"] = "ACTIVE"
        payload["phase10_partial_resumption_record"] = resumption_record
        payload.pop("closure_record", None)
        payload.pop("phase10_closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="M1_A22_PHASE10_RESUMED_REMAINING_UNUSED",
        )
        return confirmed_snap, resumption_record


def resume_unused_m1_a22_phase10_authorization(
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    *,
    reason: str = "RESUME_AFTER_ZERO_FIT_MLFLOW_ENV_HOME_FIX",
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> tuple[AssignmentFitLedgerSnapshot, dict[str, Any]]:
    """Audited one-time reactivation strictly when M1-A22 closed with zero fits consumed at 88/106."""
    path = Path(ledger_path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        payload = _read_locked_ledger_raw(path)
        current_snap = _validate_ledger_dict(
            payload,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="EXISTING_LEDGER_LOADED",
        )
        if (
            current_snap.authorization_reference != M1_A22_AUTHORIZATION_REFERENCE
            or current_snap.authorization_state != "CLOSED"
            or current_snap.original_assignment_ceiling != M1_A22_APPROVED_CEILING
            or current_snap.current_authorization_allowance != M1_A22_MAX_ADDITIONAL_ATTEMPTS
            or current_snap.total_cumulative_used != 88
            or current_snap.consumed_for_authorization(M1_A22_AUTHORIZATION_REFERENCE) != 0
            or current_snap.failed_attempts != 0
            or current_snap.interrupted_unresolved_attempts != 0
            or current_snap.active_pending_attempts != 0
            or "phase10_preflight_resumption_record" in payload
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Cannot resume M1-A22: ledger is not in untouched zero-fit preflight closure state at 88/106.",
                stage="ledger_validation",
            )
        prior_records = dict(payload.get("prior_authorization_records", {}))
        prior_records["m1_a22_preflight_zero_fit_closure"] = payload.get("phase10_closure_record")
        payload["prior_authorization_records"] = prior_records
        resumption_record = {
            "authorization_reference": M1_A22_AUTHORIZATION_REFERENCE,
            "previous_state": "CLOSED",
            "new_state": "ACTIVE",
            "reason": str(reason),
            "prior_m1_a22_consumed_attempts": 0,
            "cumulative_consumed_at_resumption": 88,
            "approved_ceiling_unchanged": M1_A22_APPROVED_CEILING,
            "available_allowance_after_resumption": M1_A22_MAX_ADDITIONAL_ATTEMPTS,
            "prior_preflight_closure_preserved": True,
        }
        payload["authorization_state"] = "ACTIVE"
        payload["phase10_preflight_resumption_record"] = resumption_record
        payload.pop("closure_record", None)
        payload.pop("phase10_closure_record", None)
        _atomic_write_json(path, payload)

        confirmed_raw = _read_locked_ledger_raw(path)
        confirmed_snap = _validate_ledger_dict(
            confirmed_raw,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=GENUINE_LEDGER_SCOPE,
            expected_ceiling=M1_A22_APPROVED_CEILING,
            state_classification="M1_A22_PHASE10_RESUMED_ACTIVE_AFTER_ZERO_FIT_ENV_FIX",
        )
        return confirmed_snap, resumption_record


# ---------------------------------------------------------------------------
# Disposable Simulation Ledger API (Isolated from Genuine Accounting)
# ---------------------------------------------------------------------------


def initialize_simulation_ledger(
    ledger_path: Path,
    *,
    simulated_authorization_allowance: int,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    simulation_authorization_reference: str = SIMULATION_DEFAULT_AUTH_REFERENCE,
    overwrite_existing: bool = False,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Initialize an isolated SIMULATION_ONLY ledger in a disposable workspace (never touches genuine ledger)."""
    path = Path(ledger_path)
    _assert_not_genuine_ledger_target(path)
    if not _is_strict_nonneg_int(simulated_authorization_allowance):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid simulated authorization allowance.",
            stage="ledger_validation",
        )
    if not _is_strict_pos_int(simulated_cumulative_ceiling) or int(simulated_cumulative_ceiling) < HISTORICAL_M1_A14_IMPORTED_TOTAL:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid simulated cumulative ceiling.",
            stage="ledger_validation",
        )
    if not isinstance(simulation_authorization_reference, str) or not simulation_authorization_reference.startswith(
        SIMULATION_AUTH_REFERENCE_PREFIX
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Simulation ledger requires a SIMULATION_ONLY_ authorization reference.",
            stage="ledger_validation",
        )

    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        _assert_not_genuine_ledger_target(path)
        if path.exists() and not overwrite_existing:
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Existing simulation ledger cannot be silently overwritten.",
                stage="ledger_validation",
            )
        payload = _build_initial_payload(
            ledger_scope=SIMULATION_LEDGER_SCOPE,
            authorization_reference=simulation_authorization_reference,
            ceiling=int(simulated_cumulative_ceiling),
            auth_allowance=int(simulated_authorization_allowance),
        )
        _atomic_write_json(path, payload)
        confirmed = _read_locked_ledger_raw(path)
        return _validate_ledger_dict(
            confirmed,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=SIMULATION_LEDGER_SCOPE,
            expected_ceiling=int(simulated_cumulative_ceiling),
            state_classification="FIRST_AUTHORIZED_INIT",
        )


def load_simulation_ledger(
    ledger_path: Path,
    *,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized loader strictly restricted to SIMULATION_ONLY ledgers."""
    path = Path(ledger_path)
    _assert_not_genuine_ledger_target(path)
    with _exclusive_ledger_transaction(path, timeout_seconds=timeout_seconds):
        parsed = _read_locked_ledger_raw(path)
        return _validate_ledger_dict(
            parsed,
            expected_assignment_id=ORIGINAL_ASSIGNMENT_ID,
            expected_scope=SIMULATION_LEDGER_SCOPE,
            expected_ceiling=int(simulated_cumulative_ceiling),
            state_classification="EXISTING_LEDGER_LOADED",
        )


def reserve_simulated_fit_in_ledger(
    ledger_path: Path,
    *,
    reservation_id: str,
    model_type: str,
    fold_id: int,
    execution_id: str = "sim_exec_01",
    caller_execution_limit: int | None = None,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized reservation test helper operating strictly on SIMULATION_ONLY ledgers."""
    path = Path(ledger_path)
    _assert_not_genuine_ledger_target(path)
    return _reserve_in_locked_transaction(
        path,
        expected_scope=SIMULATION_LEDGER_SCOPE,
        expected_ceiling=int(simulated_cumulative_ceiling),
        reservation_id=reservation_id,
        execution_id=execution_id,
        model_type=model_type,
        fold_id=fold_id,
        caller_execution_limit=caller_execution_limit,
        timeout_seconds=timeout_seconds,
    )


def finalize_simulated_ledger_reservation(
    ledger_path: Path,
    *,
    reservation_id: str,
    final_status: str,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized finalization helper strictly on SIMULATION_ONLY ledgers."""
    path = Path(ledger_path)
    _assert_not_genuine_ledger_target(path)
    return _finalize_in_locked_transaction(
        path,
        expected_scope=SIMULATION_LEDGER_SCOPE,
        expected_ceiling=int(simulated_cumulative_ceiling),
        reservation_id=reservation_id,
        final_status=final_status,
        timeout_seconds=timeout_seconds,
    )


def reconcile_simulated_interrupted_reservations(
    ledger_path: Path,
    *,
    execution_id: str | None = None,
    reservation_ids: tuple[str, ...] | list[str] | set[str] | None = None,
    require_explicit_ownership: bool = False,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    timeout_seconds: float = DEFAULT_LEDGER_LOCK_TIMEOUT_SECONDS,
) -> AssignmentFitLedgerSnapshot:
    """Synchronized interruption reconciliation strictly on SIMULATION_ONLY ledgers with ownership scoping."""
    path = Path(ledger_path)
    _assert_not_genuine_ledger_target(path)
    return _reconcile_in_locked_transaction(
        path,
        expected_scope=SIMULATION_LEDGER_SCOPE,
        expected_ceiling=int(simulated_cumulative_ceiling),
        timeout_seconds=timeout_seconds,
        execution_id=execution_id,
        reservation_ids=reservation_ids,
        require_explicit_ownership=require_explicit_ownership,
    )


# ---------------------------------------------------------------------------
# Predictive-Fit Prohibition Tripwire
# ---------------------------------------------------------------------------


@dataclass
class PredictiveFitTripwireTelemetry:
    """Records intercepted prohibited predictive fit invocations without incrementing underlying fit count."""

    blocked_invocations: int = 0
    blocked_targets: list[str] = None  # type: ignore[assignment]
    actual_underlying_predictive_fits: int = 0

    def __post_init__(self) -> None:
        if self.blocked_targets is None:
            self.blocked_targets = []


def _pipeline_contains_predictive_estimator(pipe_obj: Any, est_classes: tuple[type[Any], ...]) -> str | None:
    for _, step_obj in getattr(pipe_obj, "steps", []):
        if isinstance(step_obj, est_classes):
            return type(step_obj).__name__
        if hasattr(step_obj, "steps"):
            nested = _pipeline_contains_predictive_estimator(step_obj, est_classes)
            if nested is not None:
                return nested
    return None


@contextmanager
def predictive_fit_tripwire() -> Iterator[PredictiveFitTripwireTelemetry]:
    """Runtime guard blocking LogisticRegression/RandomForestClassifier/XGBClassifier/DummyClassifier .fit() calls."""
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from xgboost import XGBClassifier

    telem = PredictiveFitTripwireTelemetry()

    orig_lr_fit = LogisticRegression.fit
    orig_rf_fit = RandomForestClassifier.fit
    orig_xgb_fit = XGBClassifier.fit
    orig_dummy_fit = DummyClassifier.fit
    orig_pipe_fit = Pipeline.fit

    def _deny(label: str) -> Any:
        telem.blocked_invocations += 1
        telem.blocked_targets.append(label)
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Predictive estimator fitting is strictly blocked under active no-fit policy.",
            stage="predictive_fit_tripwire",
        )

    def _guarded_lr_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        return _deny("LogisticRegression.fit")

    def _guarded_rf_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        return _deny("RandomForestClassifier.fit")

    def _guarded_xgb_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        return _deny("XGBClassifier.fit")

    def _guarded_dummy_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        return _deny("DummyClassifier.fit")

    def _guarded_pipe_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        found = _pipeline_contains_predictive_estimator(
            self, (LogisticRegression, RandomForestClassifier, XGBClassifier, DummyClassifier)
        )
        if found is not None:
            return _deny(f"Pipeline.fit({found})")
        return orig_pipe_fit(self, *args, **kwargs)

    LogisticRegression.fit = _guarded_lr_fit  # type: ignore[method-assign]
    RandomForestClassifier.fit = _guarded_rf_fit  # type: ignore[method-assign]
    XGBClassifier.fit = _guarded_xgb_fit  # type: ignore[method-assign]
    DummyClassifier.fit = _guarded_dummy_fit  # type: ignore[method-assign]
    Pipeline.fit = _guarded_pipe_fit  # type: ignore[method-assign]
    try:
        yield telem
    finally:
        LogisticRegression.fit = orig_lr_fit  # type: ignore[method-assign]
        RandomForestClassifier.fit = orig_rf_fit  # type: ignore[method-assign]
        XGBClassifier.fit = orig_xgb_fit  # type: ignore[method-assign]
        DummyClassifier.fit = orig_dummy_fit  # type: ignore[method-assign]
        Pipeline.fit = orig_pipe_fit  # type: ignore[method-assign]


@dataclass
class PredictiveFitObserverTelemetry:
    """Authorized non-blocking fit instrumentation preventing Pipeline/estimator double counting (M1-A18 Section 17)."""

    max_permitted_predictive_fits: int
    underlying_predictive_estimator_fits: int = 0
    predictive_pipeline_outer_fits: int = 0
    preprocessing_only_pipeline_fits: int = 0
    observed_estimator_targets: list[str] = None  # type: ignore[assignment]
    double_counting_prevented: bool = True

    def __post_init__(self) -> None:
        if self.observed_estimator_targets is None:
            self.observed_estimator_targets = []

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_permitted_predictive_fits": int(self.max_permitted_predictive_fits),
            "underlying_predictive_estimator_fits": int(self.underlying_predictive_estimator_fits),
            "predictive_pipeline_outer_fits": int(self.predictive_pipeline_outer_fits),
            "preprocessing_only_pipeline_fits": int(self.preprocessing_only_pipeline_fits),
            "observed_estimator_targets": list(self.observed_estimator_targets),
            "double_counting_prevented": bool(self.double_counting_prevented),
        }


@contextmanager
def predictive_fit_observer(*, max_permitted_predictive_fits: int) -> Iterator[PredictiveFitObserverTelemetry]:
    """Observe genuine predictive fit entries without blocking authorized fits or double-counting Pipeline.fit."""
    if isinstance(max_permitted_predictive_fits, bool) or not isinstance(max_permitted_predictive_fits, int) or max_permitted_predictive_fits < 0:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid max_permitted_predictive_fits for predictive_fit_observer.",
            stage="authorization",
        )

    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from xgboost import XGBClassifier

    telem = PredictiveFitObserverTelemetry(max_permitted_predictive_fits=int(max_permitted_predictive_fits))
    _tls = threading.local()

    orig_lr_fit = LogisticRegression.fit
    orig_rf_fit = RandomForestClassifier.fit
    orig_xgb_fit = XGBClassifier.fit
    orig_dummy_fit = DummyClassifier.fit
    orig_pipe_fit = Pipeline.fit

    def _record_estimator_entry(label: str) -> None:
        if telem.underlying_predictive_estimator_fits >= telem.max_permitted_predictive_fits:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Underlying predictive fit invocation exceeded authorized cap.",
                stage="predictive_fit_tripwire",
            )
        telem.underlying_predictive_estimator_fits += 1
        telem.observed_estimator_targets.append(label)

    def _obs_lr_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        _record_estimator_entry("LogisticRegression.fit")
        return orig_lr_fit(self, *args, **kwargs)

    def _obs_rf_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        _record_estimator_entry("RandomForestClassifier.fit")
        return orig_rf_fit(self, *args, **kwargs)

    def _obs_xgb_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        _record_estimator_entry("XGBClassifier.fit")
        return orig_xgb_fit(self, *args, **kwargs)

    def _obs_dummy_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        _record_estimator_entry("DummyClassifier.fit")
        return orig_dummy_fit(self, *args, **kwargs)

    def _obs_pipe_fit(self: Any, *args: Any, **kwargs: Any) -> Any:
        depth = getattr(_tls, "pipe_depth", 0)
        found = _pipeline_contains_predictive_estimator(
            self, (LogisticRegression, RandomForestClassifier, XGBClassifier, DummyClassifier)
        )
        if depth == 0:
            if found is not None:
                telem.predictive_pipeline_outer_fits += 1
            else:
                telem.preprocessing_only_pipeline_fits += 1
        _tls.pipe_depth = depth + 1
        try:
            return orig_pipe_fit(self, *args, **kwargs)
        finally:
            _tls.pipe_depth = depth

    LogisticRegression.fit = _obs_lr_fit  # type: ignore[method-assign]
    RandomForestClassifier.fit = _obs_rf_fit  # type: ignore[method-assign]
    XGBClassifier.fit = _obs_xgb_fit  # type: ignore[method-assign]
    DummyClassifier.fit = _obs_dummy_fit  # type: ignore[method-assign]
    Pipeline.fit = _obs_pipe_fit  # type: ignore[method-assign]
    try:
        yield telem
    finally:
        LogisticRegression.fit = orig_lr_fit  # type: ignore[method-assign]
        RandomForestClassifier.fit = orig_rf_fit  # type: ignore[method-assign]
        XGBClassifier.fit = orig_xgb_fit  # type: ignore[method-assign]
        DummyClassifier.fit = orig_dummy_fit  # type: ignore[method-assign]
        Pipeline.fit = orig_pipe_fit  # type: ignore[method-assign]

